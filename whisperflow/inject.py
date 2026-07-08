"""Insert text into the focused application.

Two modes:
- "paste": set clipboard + Ctrl+V (fast, Unicode-safe; clipboard is restored).
- "type":  simulate keystrokes (works in terminals that intercept paste).
"""
import time

import keyboard
import pyperclip

MODIFIERS = ("ctrl", "shift", "alt", "windows")


def wait_for_modifiers_released(timeout: float = 2.0) -> None:
    """Don't send Ctrl+V while the user still holds the push-to-talk modifiers."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(keyboard.is_pressed(m) for m in MODIFIERS):
            return
        time.sleep(0.02)


def inject_text(text: str, mode: str = "paste") -> None:
    if not text:
        return
    wait_for_modifiers_released()
    if mode == "type":
        keyboard.write(text, delay=0.005)
        return
    # paste mode
    previous = None
    try:
        previous = pyperclip.paste()
    except Exception:
        pass
    pyperclip.copy(text)
    time.sleep(0.05)
    keyboard.send("ctrl+v")
    time.sleep(0.15)  # let the target app read the clipboard before restoring
    if previous is not None:
        try:
            pyperclip.copy(previous)
        except Exception:
            pass
