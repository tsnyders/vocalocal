"""Island overlay: a tiny status capsule (Dynamic-Island style).

Two themes:
  M       — dark, matches Windows dark mode (near-black capsule)
  M_Light — light, matches Windows light mode (near-white capsule)
Auto-detected from the Windows registry ("auto", default) and re-checked
periodically so the pill follows a live theme switch. Can be pinned via
config.json -> overlay.theme = "dark" | "light".

Runs on the MAIN thread (tkinter requirement). Other threads communicate via
post()/set_level(), which are thread-safe; all drawing happens in _tick().
"""
import ctypes
import math
import queue
import tkinter as tk

try:
    import winreg
except ImportError:  # non-Windows fallback
    winreg = None

MAGIC = "#010203"  # transparent-color key (never drawn otherwise)

# --- theme palettes -----------------------------------------------------------
# Sound-wave color is a live gradient, not a fixed hue: bars ease from "idle"
# (quiet) toward "peak" (loud) as the smoothed mic level rises — the color
# itself is one of the "animations dependent on the sound waves".
THEMES = {
    "dark": {  # "M"
        "bg": "#0B0B0C",
        "border": "#2A2A2D",
        "bar_idle": "#4F6BF0",     # indigo
        "bar_peak": "#22D3EE",     # cyan
        "proc_dot": "#4F6BF0",
        "done": "#22C55E",
        "error": "#EF4444",
    },
    "light": {  # "M_Light"
        "bg": "#F5F5F7",
        "border": "#E3E3E7",
        "bar_idle": "#4338CA",     # indigo-700 (contrast on white)
        "bar_peak": "#0891B2",     # cyan-700
        "proc_dot": "#4338CA",
        "done": "#16A34A",
        "error": "#DC2626",
    },
}

PILL_W, PILL_H = 120, 34
OFFSET_Y = 72              # px above screen bottom (overridable via config)
ALPHA = 1.0
N_BARS = 5
BAR_WIDTH = 4              # round-cap line width
BAR_GAP = 13               # center-to-center spacing
BAR_MAX = 16               # tallest bar height
BAR_MIN = 4
FPS_MS = 33                # ~30 fps
THEME_POLL_MS = 4000       # how often to re-check the OS theme in "auto" mode
DONE_HOLD_MS = 700         # how long the tick/X stays before fade
FADE_STEP = 0.10           # alpha per tick during fade-out


def detect_windows_theme() -> str:
    """Reads AppsUseLightTheme from the registry. Defaults to 'dark' on any failure."""
    if winreg is None:
        return "dark"
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return "light" if value == 1 else "dark"
    except OSError:
        return "dark"


def _lerp_color(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = round(r1 + (r2 - r1) * t)
    g = round(g1 + (g2 - g1) * t)
    b = round(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


class PillOverlay:
    def __init__(self, offset_y: int = OFFSET_Y, get_level=None,
                 on_toggle_cleanup=None, on_quit=None, cleanup_enabled=lambda: True,
                 theme: str = "auto"):
        self._events: queue.Queue = queue.Queue()
        self._get_level = get_level or (lambda: 0.0)
        self._on_toggle_cleanup = on_toggle_cleanup
        self._on_quit = on_quit
        self._cleanup_enabled = cleanup_enabled

        self._theme_mode = theme  # "auto" | "dark" | "light"
        self._theme_name = theme if theme in ("dark", "light") else detect_windows_theme()
        self.theme = THEMES[self._theme_name]

        self.state = "hidden"
        self._bars = [BAR_MIN] * N_BARS
        self._phase = 0.0
        self._color_level = 0.0   # slow-eased level driving the bar color gradient
        self._hold_until = 0      # ticks remaining in done/error hold
        self._alpha = ALPHA

        try:  # crisp rendering on scaled displays
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", ALPHA)
        self.root.attributes("-transparentcolor", MAGIC)
        self.root.configure(bg=MAGIC)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - PILL_W) // 2
        y = sh - offset_y - PILL_H
        self.root.geometry(f"{PILL_W}x{PILL_H}+{x}+{y}")

        self.canvas = tk.Canvas(self.root, width=PILL_W, height=PILL_H,
                                bg=MAGIC, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.canvas.bind("<Button-3>", self._show_menu)

        self._draw_pill_base()
        self.root.after(FPS_MS, self._tick)
        if self._theme_mode == "auto":
            self.root.after(THEME_POLL_MS, self._poll_theme)

    # --- thread-safe API ------------------------------------------------------
    def post(self, state: str, **data) -> None:
        """States: recording | processing | done | error | hide."""
        self._events.put((state, data))

    def run(self) -> None:
        """Blocks: hand the main thread to tkinter."""
        self.root.mainloop()

    # --- theme ------------------------------------------------------------------
    def _poll_theme(self) -> None:
        detected = detect_windows_theme()
        if detected != self._theme_name:
            self._theme_name = detected
            self.theme = THEMES[detected]
            self.canvas.delete("pill")
            self._draw_pill_base()
        self.root.after(THEME_POLL_MS, self._poll_theme)

    # --- internals (tk thread only) -------------------------------------------
    def _show_menu(self, event) -> None:
        menu = tk.Menu(self.root, tearoff=0)
        label = ("LLM cleanup: ON" if self._cleanup_enabled() else "LLM cleanup: OFF")
        if self._on_toggle_cleanup:
            menu.add_command(label=label, command=self._on_toggle_cleanup)
            menu.add_separator()
        menu.add_command(label="Quit", command=self._quit)
        menu.tk_popup(event.x_root, event.y_root)

    def _quit(self) -> None:
        if self._on_quit:
            try:
                self._on_quit()
            except Exception:
                pass
        self.root.destroy()

    def _set_state(self, state: str, data: dict) -> None:
        self.state = state
        if state == "hide":
            self.state = "hidden"
            self.root.withdraw()
            return
        if state in ("done", "error"):
            self._hold_until = DONE_HOLD_MS // FPS_MS
        self._alpha = ALPHA
        self.root.attributes("-alpha", self._alpha)
        self.root.deiconify()
        self.root.attributes("-topmost", True)  # re-assert over new windows

    def _tick(self) -> None:
        try:
            while True:
                state, data = self._events.get_nowait()
                self._set_state(state, data)
        except queue.Empty:
            pass

        if self.state != "hidden":
            self._phase += 0.25
            self._redraw()

        self.root.after(FPS_MS, self._tick)

    def _redraw(self) -> None:
        c = self.canvas
        c.delete("dyn")
        if self.state == "recording":
            self._draw_recording(c)
        elif self.state == "processing":
            self._draw_processing(c)
        elif self.state in ("done", "error"):
            self._draw_result(c, self.state == "done")
            self._hold_until -= 1
            if self._hold_until <= 0:
                # fade out, then hide
                self._alpha -= FADE_STEP
                if self._alpha <= 0:
                    self.state = "hidden"
                    self.root.withdraw()
                else:
                    self.root.attributes("-alpha", max(self._alpha, 0.0))

    def _draw_pill_base(self) -> None:
        """Static rounded capsule (drawn once per theme, tag 'pill')."""
        c, r = self.canvas, PILL_H // 2
        bg, border = self.theme["bg"], self.theme["border"]
        c.create_oval(0, 0, PILL_H, PILL_H, fill=bg, outline=bg, tags="pill")
        c.create_oval(PILL_W - PILL_H, 0, PILL_W, PILL_H,
                      fill=bg, outline=bg, tags="pill")
        c.create_rectangle(r, 0, PILL_W - r, PILL_H, fill=bg, outline=bg, tags="pill")
        # hairline border for definition against light/dark desktops
        c.create_arc(1, 1, PILL_H - 1, PILL_H - 1, start=90, extent=180,
                     style=tk.ARC, outline=border, tags="pill")
        c.create_arc(PILL_W - PILL_H + 1, 1, PILL_W - 1, PILL_H - 1,
                     start=-90, extent=180, style=tk.ARC, outline=border, tags="pill")
        c.create_line(r, 1, PILL_W - r, 1, fill=border, tags="pill")
        c.create_line(r, PILL_H - 1, PILL_W - r, PILL_H - 1, fill=border, tags="pill")
        c.tag_lower("pill")

    def _draw_recording(self, c: tk.Canvas) -> None:
        """N bars easing toward the live mic level; color eases indigo->cyan with loudness."""
        cy = PILL_H // 2
        level = min(self._get_level() * 14.0, 1.0)  # RMS ~0..0.07 speech -> 0..1
        self._color_level += (level - self._color_level) * 0.15
        bar_color = _lerp_color(self.theme["bar_idle"], self.theme["bar_peak"],
                                self._color_level)
        x0 = (PILL_W - (N_BARS - 1) * BAR_GAP) // 2
        for i in range(N_BARS):
            wobble = 0.55 + 0.45 * math.sin(self._phase * 1.2 + i * 1.7)
            target = BAR_MIN + (BAR_MAX - BAR_MIN) * level * wobble
            self._bars[i] += (target - self._bars[i]) * 0.45  # ease
            h = max(self._bars[i], BAR_MIN)
            x = x0 + i * BAR_GAP
            c.create_line(x, cy - h / 2, x, cy + h / 2, fill=bar_color,
                          width=BAR_WIDTH, capstyle=tk.ROUND, tags="dyn")

    def _draw_processing(self, c: tk.Canvas) -> None:
        cy = PILL_H // 2
        cx = PILL_W // 2
        dot_color = self.theme["proc_dot"]
        for i, dx in enumerate((-14, 0, 14)):
            pulse = 0.5 + 0.5 * math.sin(self._phase - i * 0.9)
            r = 2.0 + 1.8 * pulse
            c.create_oval(cx + dx - r, cy - r, cx + dx + r, cy + r,
                          fill=dot_color, outline=dot_color, tags="dyn")

    def _draw_result(self, c: tk.Canvas, ok: bool) -> None:
        cy = PILL_H // 2
        cx = PILL_W // 2
        if ok:  # tick
            color = self.theme["done"]
            c.create_line(cx - 8, cy + 1, cx - 2, cy + 6, cx + 9, cy - 6,
                          fill=color, width=3, capstyle=tk.ROUND,
                          joinstyle=tk.ROUND, tags="dyn")
        else:   # X
            color = self.theme["error"]
            c.create_line(cx - 6, cy - 6, cx + 6, cy + 6, fill=color,
                          width=3, capstyle=tk.ROUND, tags="dyn")
            c.create_line(cx - 6, cy + 6, cx + 6, cy - 6, fill=color,
                          width=3, capstyle=tk.ROUND, tags="dyn")
