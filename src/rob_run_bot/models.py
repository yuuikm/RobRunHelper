from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class BotStatus(str, Enum):
    STOPPED = "Остановлен"
    WAITING = "Ожидание 5 сек"
    RECORDING = "Идёт запись"
    RUNNING = "В работе"
    PAUSED = "Пауза"


@dataclass(frozen=True)
class BotSettings:
    cycle_wait: float = 60.0
    action_hold_duration: float = 5.2
    randomization_percent: float = 10.0
    startup_delay: float = 5.0
    action_key: str = "e"
    check_interval: float = 0.2


@dataclass(frozen=True)
class CalibrationConfig:
    keys: tuple[str, ...] = ("s", "a")
    duration_min: float = 2.0
    duration_max: float = 2.3
    pause_after: float = 0.25


@dataclass(frozen=True)
class ActionSpec:
    action_type: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RouteStep:
    name: str
    keys: tuple[str, ...] = ()
    duration: float = 0.0
    hold_e: bool = False
    pause_after: float = 0.0
    actions: tuple[ActionSpec, ...] = ()


@dataclass(frozen=True)
class RecordedEvent:
    event_type: str
    dt: float = 0.0
    key: str | None = None


@dataclass(frozen=True)
class RouteConfig:
    version: int = 1
    calibration: CalibrationConfig | None = None
    steps: tuple[RouteStep, ...] = ()
    events: tuple[RecordedEvent, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.events and not self.steps

    @property
    def total_duration(self) -> float:
        if self.events:
            return sum(max(0.0, ev.dt) for ev in self.events)
        return sum(max(0.0, step.duration) + max(0.0, step.pause_after) for step in self.steps)
