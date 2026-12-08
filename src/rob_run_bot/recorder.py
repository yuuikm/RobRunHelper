from __future__ import annotations

import sys
import threading
import time
from typing import Callable

from rob_run_bot.models import RecordedEvent

if sys.platform == "win32":
    import keyboard
else:
    keyboard = None


IGNORED_RECORD_KEYS = {"f6", "f8", "f12"}

KEY_NAME_ALIASES: dict[str, str] = {
    "left shift": "shiftleft",
    "right shift": "shiftright",
    "left ctrl": "ctrlleft",
    "right ctrl": "ctrlright",
    "left alt": "altleft",
    "right alt": "altright",
    "left windows": "winleft",
    "right windows": "winright",
    "page up": "pageup",
    "page down": "pagedown",
    "caps lock": "capslock",
    "num lock": "numlock",
    "scroll lock": "scrolllock",
    "print screen": "printscreen",
    "esc": "esc",
    "escape": "escape",
    "enter": "enter",
    "return": "return",
    "space": "space",
    "tab": "tab",
    "backspace": "backspace",
    "delete": "delete",
    "insert": "insert",
    "home": "home",
    "end": "end",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "f1": "f1",
    "f2": "f2",
    "f3": "f3",
    "f4": "f4",
    "f5": "f5",
    "f7": "f7",
    "f9": "f9",
    "f10": "f10",
    "f11": "f11",
}

SCAN_CODE_TO_KEY: dict[int, str] = {
    1: "escape",
    2: "1",
    3: "2",
    4: "3",
    5: "4",
    6: "5",
    7: "6",
    8: "7",
    9: "8",
    10: "9",
    11: "0",
    12: "-",
    13: "=",
    14: "backspace",
    15: "tab",
    16: "q",
    17: "w",
    18: "e",
    19: "r",
    20: "t",
    21: "y",
    22: "u",
    23: "i",
    24: "o",
    25: "p",
    26: "[",
    27: "]",
    28: "enter",
    29: "ctrlleft",
    30: "a",
    31: "s",
    32: "d",
    33: "f",
    34: "g",
    35: "h",
    36: "j",
    37: "k",
    38: "l",
    39: ";",
    40: "'",
    41: "`",
    42: "shiftleft",
    43: "\\",
    44: "z",
    45: "x",
    46: "c",
    47: "v",
    48: "b",
    49: "n",
    50: "m",
    51: ",",
    52: ".",
    53: "/",
    54: "shiftright",
    55: "multiply",
    56: "altleft",
    57: "space",
    58: "capslock",
    59: "f1",
    60: "f2",
    61: "f3",
    62: "f4",
    63: "f5",
    67: "f9",
    68: "f10",
    69: "numlock",
    70: "scrolllock",
    74: "subtract",
    78: "add",
    83: "decimal",
    87: "f11",
}


def normalize_recorded_key(name: str | None, scan_code: int | None) -> str | None:
    if name:
        lowered = name.strip().lower()
        if lowered in KEY_NAME_ALIASES:
            return KEY_NAME_ALIASES[lowered]
    if scan_code is not None and scan_code in SCAN_CODE_TO_KEY:
        return SCAN_CODE_TO_KEY[scan_code]
    if name:
        lowered = name.strip().lower()
        if len(lowered) == 1 and lowered.isascii():
            return lowered
    return None


class RouteRecorder:
    def __init__(self, on_log: Callable[[str], None]) -> None:
        self._on_log = on_log
        self._lock = threading.Lock()
        self._recording = False
        self._events: list[RecordedEvent] = []
        self._last_time = 0.0
        self._held_keys: set[str] = set()
        self._keyboard_hook: object | None = None

    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(self) -> bool:
        with self._lock:
            if self._recording:
                return False
            self._events = []
            self._held_keys.clear()
            self._last_time = time.monotonic()
            self._recording = True

        if sys.platform != "win32" or keyboard is None:
            self._on_log("Запись ввода доступна только на Windows.")
            return True

        self._keyboard_hook = keyboard.hook(self._on_keyboard_event)
        self._on_log("Запись началась. Нажимайте клавиши (F8 — стоп).")
        return True

    def stop(self) -> list[RecordedEvent]:
        with self._lock:
            if not self._recording:
                return []
            self._recording = False

        if keyboard is not None and self._keyboard_hook is not None:
            try:
                keyboard.unhook(self._keyboard_hook)
            except Exception:
                pass
            self._keyboard_hook = None

        with self._lock:
            now = time.monotonic()
            for key in sorted(self._held_keys):
                dt = max(0.0, now - self._last_time)
                self._last_time = now
                self._events.append(RecordedEvent(event_type="key_up", dt=dt, key=key))
            self._held_keys.clear()

            result = list(self._events)
            self._events = []
            return result

    def _on_keyboard_event(self, event: object) -> None:
        event_type = getattr(event, "event_type", None)
        name = getattr(event, "name", None)
        scan_code = getattr(event, "scan_code", None)
        normalized = normalize_recorded_key(name, scan_code)
        if not normalized or normalized in IGNORED_RECORD_KEYS:
            return
        if event_type == "down":
            self.record_key(normalized, pressed=True)
        elif event_type == "up":
            self.record_key(normalized, pressed=False)

    def record_key(self, key: str, pressed: bool) -> None:
        with self._lock:
            if not self._recording:
                return
            if pressed:
                if key in self._held_keys:
                    return
                self._held_keys.add(key)
                ev_type = "key_down"
            else:
                if key not in self._held_keys:
                    return
                self._held_keys.discard(key)
                ev_type = "key_up"
            now = time.monotonic()
            dt = max(0.0, now - self._last_time)
            self._last_time = now
            self._events.append(RecordedEvent(event_type=ev_type, dt=dt, key=key))
