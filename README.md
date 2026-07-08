# vocalocal

A local, privacy-first voice dictation tool for Windows: hold a hotkey, speak, release —
clean, punctuated text appears in whatever app has focus. 100% local: audio never leaves
the machine. Inspired by Wispr Flow, built on `faster-whisper` + a local LLM via Ollama.

```
🎤 hold Ctrl+Shift+Space → faster-whisper (CPU) → raw text → Ollama LLM cleanup → ⌨️ pasted into active app
```

## Run it

```powershell
cd C:\Projects\ClaudeCode\Desktop\whisperflow-local
.\run.bat            # background app: no console, pill overlay is the UI
.\run_console.bat    # debug mode: console window with live logs
```

- **Hold `Ctrl+Shift+Space`** — record. Release — transcribe + clean + insert.
- **`Ctrl+Alt+F9`** — toggle LLM cleanup on/off (off = raw Whisper text, faster).
- High beep = recording started, low beep = stopped.
- Logs (transcripts, timings, errors) → `whisperflow.log` next to `app.py`.

Requires [Ollama](https://ollama.com) running (it auto-starts on demand on Windows).

## The Island overlay

A tiny capsule (120×34, Dynamic-Island style) appears at bottom-center,
always on top, hidden when idle:

| State | Shown as |
|---|---|
| Recording | 5 bars dancing with your live mic level; color eases indigo → cyan as you speak louder |
| Processing (STT + LLM) | three pulsing micro-dots |
| Inserted | small green tick, then fades out |
| Error | red X, then fades out |

**Two themes, auto-switching:**

| Theme | Capsule | When |
|---|---|---|
| **M** (dark) | near-black `#0B0B0C`, hairline border | Windows is in dark mode |
| **M_Light** (light) | near-white `#F5F5F7`, hairline border | Windows is in light mode |

Detected from the Windows registry at startup and re-checked every 4s, so the
pill follows a live theme switch — no restart needed. Pin it in `config.json`
→ `overlay.theme`: `"auto"` (default) / `"dark"` / `"light"`.

Preview any theme without a mic: `.venv\Scripts\python.exe app.py --demo --theme dark`
(or `light`).

**Right-click the pill** for a menu: toggle LLM cleanup / **Quit** (this is how
you exit the background app). Preview the overlay without models or a mic:
`.venv\Scripts\python.exe app.py --demo`.

Overlay config in `config.json` → `overlay`: `enabled`, `offset_y` (px above
screen bottom, default 72).

## Measured performance (this machine: Ryzen + RX 7600 8GB, July 2026)

| Stage | Time |
|---|---|
| Whisper `small` int8 load (once, at startup) | ~4 s |
| STT for a 7 s dictation (CPU) | ~4 s |
| LLM cleanup, `qwen2.5:7b` (100% GPU) | **~0.7 s** |
| End-to-end after key release | ~2–5 s |

### Why the cleanup model is Qwen and not Gemma (benchmarked)

The original plan called for Gemma 4 12B. Measured on this 8 GB RX 7600:

| Model | Cleanup latency | Quality |
|---|---|---|
| `gemma4:12b` | **timed out (300 s+)** — 9.1 GB doesn't fit 8 GB VRAM, thrashes 44%/56% CPU/GPU | n/a |
| `gemma3:4b` | ~9 s (100% GPU but slow on ROCm) | good |
| `gemma3:1b` | 0.7 s | **bad — rewrites/corrupts meaning** |
| `qwen2.5:7b-instruct-q4_K_M` | **0.7 s** | **perfect** (filler removal + self-corrections) |

To use Gemma anyway, edit `config.json` → `cleanup.model`. `gemma4:12b` becomes
viable with a 12 GB+ GPU or if a smaller quant (e.g. a QAT/int4 build that fits 8 GB)
is released — pull it and change the one config line.

## Configuration (`config.json`)

| Key | Default | Notes |
|---|---|---|
| `hotkey` | `ctrl+shift+space` | push-to-talk (hold) |
| `cleanup_toggle_hotkey` | `ctrl+alt+f9` | flip LLM cleanup at runtime |
| `whisper_model` | `small` | `base`/`small`/`medium`/`large-v3`; bigger = better + slower on CPU |
| `device` / `compute_type` | `cpu` / `int8` | CTranslate2 has no ROCm backend, so Whisper stays on CPU; the GPU is reserved for the LLM |
| `language` | `null` (auto) | set `"en"` to skip language detection (faster) |
| `injection` | `paste` | `paste` = clipboard+Ctrl+V (clipboard restored); `type` = simulated keystrokes for apps that block paste |
| `cleanup.model` | `qwen2.5:7b-instruct-q4_K_M` | any Ollama model tag |
| `cleanup.num_ctx` | `2048` | small ctx = less VRAM = fast; plenty for dictation |
| `cleanup.keep_alive` | `30m` | keeps the LLM warm between dictations |

## Testing without a microphone

```powershell
# generate speech with Windows TTS, then run the pipeline on it
.venv\Scripts\python.exe smoke_test.py path\to\16khz-mono.wav
```

## Troubleshooting

- **Text doesn't appear in elevated (admin) apps** — Windows blocks input injection
  into elevated windows from non-elevated processes. Run `app.py` as admin.
- **Paste doesn't work in some terminal** — set `"injection": "type"`.
- **First dictation after a long idle is slow** — the LLM unloaded; `keep_alive`
  controls this (`"30m"` default, `-1` = keep forever).
- **Cleanup changed my words** — toggle it off (`Ctrl+Alt+F9`) or use a bigger model.

## Files

```
app.py                  entry point: hotkeys + pipeline + overlay wiring (--demo mode)
whisperflow/audio.py    mic capture (sounddevice, 16 kHz mono) + live RMS level
whisperflow/stt.py      faster-whisper wrapper (int8, VAD, greedy decode)
whisperflow/cleanup.py  Ollama /api/chat client + dictation-cleanup prompt
whisperflow/inject.py   clipboard-paste / keystroke injection (clipboard restored)
whisperflow/overlay.py  Wispr-style tkinter pill overlay (waveform/dots/check)
smoke_test.py           end-to-end test from a WAV file
config.json             all settings
run.bat / run_console.bat   background launch / debug launch
```

## v2 ideas (from LOCAL_WHISPERFLOW_PLAN.md)

- Command Mode: speak an instruction while text is selected → LLM rewrites it
- Per-app tone profiles (casual in Slack/WhatsApp, formal in email)
- System-tray icon (pystray) alongside the pill
- Custom vocabulary via Whisper `initial_prompt`
