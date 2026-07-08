"""whisperflow-local — a local Wispr Flow clone.

Hold the hotkey (default Ctrl+Shift+Space) to dictate; release to transcribe,
clean up with a local LLM via Ollama, and inject the text into the active app.
A Wispr-style pill overlay at bottom-center shows recording/processing state.

Run:  run.bat            (background, overlay only, logs to whisperflow.log)
      run_console.bat    (with console, for debugging)
      app.py --demo      (cycle overlay states without models/mic)
"""
import json
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import keyboard

try:
    import winsound
except ImportError:  # non-Windows fallback
    winsound = None

from whisperflow.audio import Recorder
from whisperflow.cleanup import Cleaner
from whisperflow.inject import inject_text
from whisperflow.overlay import PillOverlay
from whisperflow.stt import Transcriber

BASE = Path(__file__).parent
CONFIG_PATH = BASE / "config.json"

log = logging.getLogger("whisperflow")


def setup_logging() -> None:
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(message)s", datefmt="%H:%M:%S")
    fh = RotatingFileHandler(BASE / "whisperflow.log", maxBytes=1_000_000,
                             backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if sys.stdout is not None:  # pythonw has no console
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def beep(enabled: bool, freq: int, ms: int = 90) -> None:
    if enabled and winsound is not None:
        threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()


class App:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.recorder = Recorder()
        log.info(f"[init] loading whisper '{cfg['whisper_model']}' "
                 f"({cfg['device']}/{cfg['compute_type']}) ...")
        t0 = time.monotonic()
        self.stt = Transcriber(
            model_size=cfg["whisper_model"],
            device=cfg["device"],
            compute_type=cfg["compute_type"],
            language=cfg.get("language"),
        )
        log.info(f"[init] whisper ready in {time.monotonic() - t0:.1f}s")
        c = cfg["cleanup"]
        self.cleaner = Cleaner(
            ollama_url=c["ollama_url"],
            model=c["model"],
            keep_alive=c["keep_alive"],
            timeout_seconds=c["timeout_seconds"],
            num_ctx=c.get("num_ctx", 2048),
        )
        self.cleanup_enabled = bool(c["enabled"])
        if self.cleanup_enabled:
            log.info(f"[init] warming up Ollama model '{c['model']}' ...")
            ok = self.cleaner.warm_up()
            log.info("[init] Ollama ready" if ok
                     else "[init] WARNING: Ollama unreachable — will inject raw transcripts")
        self.recording = False
        self.busy = False
        self.beeps = bool(cfg.get("beeps", True))
        self.overlay: PillOverlay | None = None

    # --- push-to-talk handlers -------------------------------------------
    def on_hotkey_press(self) -> None:
        if self.recording or self.busy:
            return
        self.recording = True
        beep(self.beeps, 880)
        self.recorder.start()
        if self.overlay:
            self.overlay.post("recording")
        log.info("[rec] recording... (release to transcribe)")

    def on_trigger_release(self, _event) -> None:
        if not self.recording:
            return
        self.recording = False
        audio = self.recorder.stop()
        beep(self.beeps, 440)
        if self.overlay:
            self.overlay.post("processing")
        threading.Thread(target=self.process, args=(audio,), daemon=True).start()

    def toggle_cleanup(self) -> None:
        self.cleanup_enabled = not self.cleanup_enabled
        state = "ON" if self.cleanup_enabled else "OFF"
        log.info(f"[cfg] LLM cleanup {state}")
        beep(self.beeps, 1200 if self.cleanup_enabled else 300)

    # --- pipeline ---------------------------------------------------------
    def process(self, audio) -> None:
        self.busy = True
        try:
            dur = self.recorder.duration_of(audio)
            if dur < 0.3:
                log.info("[skip] recording too short")
                if self.overlay:
                    self.overlay.post("hide")
                return
            t0 = time.monotonic()
            raw = self.stt.transcribe(audio)
            t_stt = time.monotonic() - t0
            if not raw:
                log.info(f"[skip] no speech detected ({dur:.1f}s audio)")
                if self.overlay:
                    self.overlay.post("hide")
                return
            log.info(f"[stt {t_stt:.2f}s] {raw}")
            text, cleaned = (raw, False)
            if self.cleanup_enabled:
                t1 = time.monotonic()
                text, cleaned = self.cleaner.clean_or_raw(raw)
                t_llm = time.monotonic() - t1
                if cleaned:
                    log.info(f"[llm {t_llm:.2f}s] {text}")
                else:
                    log.info(f"[llm] cleanup failed after {t_llm:.2f}s — using raw transcript")
            inject_text(text, mode=self.cfg.get("injection", "paste"))
            log.info(f"[done] injected {len(text)} chars "
                     f"(total {time.monotonic() - t0:.2f}s)")
            if self.overlay:
                self.overlay.post("done", chars=len(text))
        except Exception as exc:  # keep the app alive on any pipeline error
            log.error(f"[error] {exc}")
            if self.overlay:
                self.overlay.post("error")
        finally:
            self.busy = False

    # --- main loop ----------------------------------------------------------
    def register_hotkeys(self) -> None:
        hotkey = self.cfg["hotkey"]
        trigger_key = hotkey.split("+")[-1]
        keyboard.add_hotkey(hotkey, self.on_hotkey_press, suppress=False)
        keyboard.on_release_key(trigger_key, self.on_trigger_release)
        toggle = self.cfg.get("cleanup_toggle_hotkey")
        if toggle:
            keyboard.add_hotkey(toggle, self.toggle_cleanup, suppress=False)
        log.info("=== whisperflow-local ready ===")
        log.info(f"  hold [{hotkey}] to dictate, release to insert")
        if toggle:
            log.info(f"  [{toggle}] toggles LLM cleanup (currently "
                     f"{'ON' if self.cleanup_enabled else 'OFF'})")

    def run(self) -> None:
        self.register_hotkeys()
        ov_cfg = self.cfg.get("overlay", {})
        if ov_cfg.get("enabled", True):
            self.overlay = PillOverlay(
                offset_y=ov_cfg.get("offset_y", 72),
                get_level=lambda: self.recorder.level,
                on_toggle_cleanup=self.toggle_cleanup,
                on_quit=lambda: keyboard.unhook_all(),
                cleanup_enabled=lambda: self.cleanup_enabled,
                theme=ov_cfg.get("theme", "auto"),
            )
            self.overlay.run()  # blocks (tk mainloop, main thread)
        else:
            keyboard.wait()  # legacy console-only mode


def demo(theme: str = "auto") -> None:
    """Cycle overlay states with synthetic mic levels — no models, no mic."""
    import math

    class FakeLevel:
        """Ramps quiet -> loud -> quiet so the bar color gradient is visible."""
        def __init__(self):
            self.t = 0.0
        def __call__(self):
            self.t += 0.05
            envelope = 0.5 + 0.5 * math.sin(self.t * 0.5)  # slow quiet<->loud sweep
            return 0.01 + 0.06 * envelope * abs(math.sin(self.t * 3.7))

    overlay = PillOverlay(get_level=FakeLevel(), theme=theme)

    def script():
        seq = [("recording", 6.0), ("processing", 2.5), ("done", 2.0),
               ("recording", 4.0), ("error", 2.0)]
        time.sleep(1.0)
        for state, hold in seq:
            overlay.post(state)
            print(f"demo state: {state}")
            time.sleep(hold)
        time.sleep(1.0)
        overlay.root.after(0, overlay.root.destroy)

    threading.Thread(target=script, daemon=True).start()
    overlay.run()


if __name__ == "__main__":
    setup_logging()
    if "--demo" in sys.argv:
        demo_theme = "auto"
        if "--theme" in sys.argv:
            demo_theme = sys.argv[sys.argv.index("--theme") + 1]
        demo(demo_theme)
        sys.exit(0)
    try:
        App(load_config()).run()
    except KeyboardInterrupt:
        sys.exit(0)
