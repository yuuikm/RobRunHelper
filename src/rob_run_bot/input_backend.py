from __future__ import annotations

import sys
from typing import Callable, Protocol

if sys.platform == "win32":
    import keyboard
    import pydirectinput

    pydirectinput.FAILSAFE = False
    pydirectinput.PAUSE = 0.0
else:
    keyboard = None
    pydirectinput = None


class InputBackend(Protocol):
    def is_live(self) -> bool:
        ...

    def key_down(self, key: str) -> None:
        ...

    def key_up(self, key: str) -> None:
        ...


class DirectInputBackend:
    def is_live(self) -> bool:
        return pydirectinput is not None

    def key_down(self, key: str) -> None:
        if pydirectinput is not None:
            pydirectinput.keyDown(key, _pause=False)

    def key_up(self, key: str) -> None:
        if pydirectinput is not None:
            pydirectinput.keyUp(key, _pause=False)


class NoopInputBackend:
    def is_live(self) -> bool:
        return False

    def key_down(self, key: str) -> None:
        return None

    def key_up(self, key: str) -> None:
        return None


def create_default_input_backend() -> InputBackend:
    if sys.platform == "win32" and pydirectinput is not None:
        return DirectInputBackend()
    return NoopInputBackend()


class HotkeyService:
    def __init__(self) -> None:
        self._registered = False

    def register(self, bindings: dict[str, Callable[[], None]]) -> str | None:
        if keyboard is None or sys.platform != "win32":
            return "Глобальные хоткеи (F6/F8/F12) активны только на Windows."
        try:
            for shortcut, callback in bindings.items():
                keyboard.add_hotkey(shortcut, callback)
            self._registered = True
            return None
        except Exception as exc:
            return f"Не удалось назначить глобальные клавиши: {exc}"

    def unregister_all(self) -> None:
        if not self._registered or keyboard is None or sys.platform != "win32":
            return
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        finally:
            self._registered = False
