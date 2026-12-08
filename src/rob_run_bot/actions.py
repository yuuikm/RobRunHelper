from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol

from rob_run_bot.config import normalize_keys
from rob_run_bot.models import ActionSpec, BotSettings


@dataclass(frozen=True)
class ActionContext:
    settings: BotSettings
    log: Callable[[str], None]
    randomize: Callable[[float], float]
    hold_keys: Callable[[tuple[str, ...], float], bool]
    sleep: Callable[[float], bool]


class ActionHandler(Protocol):
    def execute(self, params: dict[str, Any], ctx: ActionContext) -> bool:
        ...


class HoldKeysActionHandler:
    def execute(self, params: dict[str, Any], ctx: ActionContext) -> bool:
        keys = normalize_keys(params.get("keys"), params.get("key"))
        base_duration = float(params.get("duration", 0.0))
        if not keys or base_duration <= 0:
            return True
        duration = ctx.randomize(base_duration)
        label = str(params.get("label") or "+".join(k.upper() for k in keys))
        ctx.log(f"{label} ({duration:.2f} сек)")
        return ctx.hold_keys(keys, duration)


class PressKeyActionHandler:
    def execute(self, params: dict[str, Any], ctx: ActionContext) -> bool:
        keys = normalize_keys(params.get("keys"), params.get("key"))
        if not keys:
            return True
        count = max(1, int(params.get("count", 1)))
        hold_time = float(params.get("hold_duration", 0.06))
        interval = float(params.get("interval", 0.1))
        label = "+".join(k.upper() for k in keys)
        for index in range(count):
            ctx.log(f"Нажатие {label} ({index + 1}/{count})")
            if not ctx.hold_keys(keys, ctx.randomize(hold_time)):
                return False
            if index + 1 < count and interval > 0:
                if not ctx.sleep(ctx.randomize(interval)):
                    return False
        return True


class InteractActionHandler:
    def execute(self, params: dict[str, Any], ctx: ActionContext) -> bool:
        key = str(params.get("key") or ctx.settings.action_key).strip().lower()
        base_duration = float(params.get("duration", ctx.settings.action_hold_duration))
        if not key or base_duration <= 0:
            return True
        duration = ctx.randomize(base_duration)
        ctx.log(f"Удержание {key.upper()} ({duration:.2f} сек)...")
        return ctx.hold_keys((key,), duration)


class WaitActionHandler:
    def execute(self, params: dict[str, Any], ctx: ActionContext) -> bool:
        base_duration = float(params.get("duration", 0.0))
        if base_duration <= 0:
            return True
        duration = ctx.randomize(base_duration)
        return ctx.sleep(duration)


class ActionRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, ActionHandler] = {}

    def register(self, action_type: str, handler: ActionHandler) -> None:
        self._handlers[action_type] = handler

    def execute(self, action: ActionSpec, ctx: ActionContext) -> bool:
        handler = self._handlers.get(action.action_type)
        if handler is None:
            raise ValueError(f"Неизвестный тип действия: {action.action_type}")
        return handler.execute(action.params, ctx)


def create_default_registry() -> ActionRegistry:
    registry = ActionRegistry()
    registry.register("hold_keys", HoldKeysActionHandler())
    registry.register("press_key", PressKeyActionHandler())
    registry.register("interact", InteractActionHandler())
    registry.register("wait", WaitActionHandler())
    return registry

