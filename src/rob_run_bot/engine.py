from __future__ import annotations

import random
import threading
from pathlib import Path
from typing import Callable

from rob_run_bot.actions import ActionContext, ActionRegistry, create_default_registry
from rob_run_bot.config import RouteConfigRepository
from rob_run_bot.input_backend import InputBackend, create_default_input_backend
from rob_run_bot.models import (
    ActionSpec,
    BotSettings,
    BotStatus,
    CalibrationConfig,
    RecordedEvent,
    RouteStep,
)


class BotEngine:
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[BotStatus], None],
        on_finished: Callable[[], None] | None = None,
        input_backend: InputBackend | None = None,
        config_repo: RouteConfigRepository | None = None,
        action_registry: ActionRegistry | None = None,
        config_path: Path | None = None,
    ) -> None:
        self._on_log = on_log
        self._on_status = on_status
        self._on_finished = on_finished
        self._backend = input_backend or create_default_input_backend()
        self._config_repo = config_repo or RouteConfigRepository(config_path=config_path)
        self._registry = action_registry or create_default_registry()

        self._stop_event = threading.Event()
        self._paused_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._pressed_keys: set[str] = set()
        self._active_status = BotStatus.STOPPED

    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def is_paused(self) -> bool:
        return self._paused_event.is_set()

    def start(self, settings: BotSettings) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._paused_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(settings,),
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop_event.set()
        self._paused_event.clear()
        self._release_all_keys()

    def toggle_pause(self) -> bool:
        if not self.is_running():
            return False
        if self._paused_event.is_set():
            self._paused_event.clear()
            self._set_status(self._active_status)
            self._on_log("Возобновление работы.")
            return False
        self._paused_event.set()
        self._release_all_keys()
        self._on_status(BotStatus.PAUSED)
        self._on_log("Пауза поставлена пользователем.")
        return True

    @staticmethod
    def randomize_duration(base_value: float, percent: float) -> float:
        if base_value <= 0:
            return 0.0
        ratio = max(0.0, percent) / 100.0
        randomized = base_value * random.uniform(max(0.0, 1.0 - ratio), 1.0 + ratio)
        return max(0.05, round(randomized, 3))

    def _set_status(self, status: BotStatus) -> None:
        self._active_status = status
        if not self._paused_event.is_set():
            self._on_status(status)

    def _key_down(self, key: str) -> None:
        normalized = key.strip().lower()
        if not normalized:
            return
        with self._lock:
            self._backend.key_down(normalized)
            self._pressed_keys.add(normalized)

    def _key_up(self, key: str) -> None:
        normalized = key.strip().lower()
        with self._lock:
            try:
                self._backend.key_up(normalized)
            finally:
                self._pressed_keys.discard(normalized)

    def _press_keys(self, keys: tuple[str, ...]) -> list[str]:
        normalized = [k.strip().lower() for k in keys if k.strip()]
        with self._lock:
            for key in normalized:
                self._backend.key_down(key)
                self._pressed_keys.add(key)
        return normalized

    def _release_keys(self, keys: list[str]) -> None:
        with self._lock:
            for key in keys:
                if key in self._pressed_keys:
                    try:
                        self._backend.key_up(key)
                    finally:
                        self._pressed_keys.discard(key)

    def _release_all_keys(self) -> None:
        with self._lock:
            for key in list(self._pressed_keys):
                try:
                    self._backend.key_up(key)
                finally:
                    self._pressed_keys.discard(key)

    def _snapshot_held_keys(self) -> list[str]:
        with self._lock:
            return list(self._pressed_keys)

    def _restore_held_keys(self, keys: list[str]) -> None:
        with self._lock:
            for key in keys:
                self._backend.key_down(key)
                self._pressed_keys.add(key)

    def _wait_if_paused(self, interval: float, restore_inputs: bool = False) -> bool:
        if not self._paused_event.is_set():
            return True
        held_keys = self._snapshot_held_keys()
        if held_keys:
            self._release_all_keys()
        while self._paused_event.is_set():
            if self._stop_event.wait(interval):
                return False
        if restore_inputs and not self._stop_event.is_set() and held_keys:
            self._restore_held_keys(held_keys)
        return True

    def _interruptible_sleep(
        self,
        seconds: float,
        interval: float = 0.2,
        respect_pause: bool = True,
        restore_inputs: bool = False,
    ) -> bool:
        remaining = max(0.0, seconds)
        while remaining > 0:
            if self._stop_event.is_set():
                return False
            if respect_pause and not self._wait_if_paused(interval, restore_inputs=restore_inputs):
                return False
            chunk = min(interval, remaining)
            if self._stop_event.wait(chunk):
                return False
            remaining -= chunk
        return not self._stop_event.is_set()

    def _hold_keys(
        self,
        keys: tuple[str, ...],
        duration: float,
        interval: float = 0.2,
    ) -> bool:
        if not keys or duration <= 0:
            return not self._stop_event.is_set()
        remaining = duration
        pressed: list[str] = []
        try:
            while remaining > 0:
                if self._stop_event.is_set():
                    return False
                if self._paused_event.is_set():
                    if pressed:
                        self._release_keys(pressed)
                        pressed = []
                    if not self._wait_if_paused(interval):
                        return False
                if not pressed:
                    pressed = self._press_keys(keys)
                chunk = min(interval, remaining)
                if self._stop_event.wait(chunk):
                    return False
                remaining -= chunk
            return not self._stop_event.is_set()
        finally:
            if pressed:
                self._release_keys(pressed)

    def _build_action_context(self, settings: BotSettings) -> ActionContext:
        return ActionContext(
            settings=settings,
            log=self._on_log,
            randomize=lambda val: self.randomize_duration(val, settings.randomization_percent),
            hold_keys=lambda keys, dur: self._hold_keys(keys, dur, settings.check_interval),
            sleep=lambda dur: self._interruptible_sleep(dur, settings.check_interval),
        )

    def _run_calibration(self, calibration: CalibrationConfig | None, ctx: ActionContext) -> bool:
        if calibration is None:
            return True
        low = min(calibration.duration_min, calibration.duration_max)
        high = max(calibration.duration_min, calibration.duration_max)
        duration = ctx.randomize(random.uniform(low, high))
        label = "+".join(k.upper() for k in calibration.keys)
        self._on_log(f"Калибровка позиции ({label}, {duration:.2f} сек)...")
        if not ctx.hold_keys(calibration.keys, duration):
            return False
        if calibration.pause_after > 0:
            return ctx.sleep(ctx.randomize(calibration.pause_after))
        return True

    def _expand_step_actions(self, step: RouteStep) -> tuple[ActionSpec, ...]:
        if step.actions:
            return step.actions
        actions: list[ActionSpec] = []
        if step.keys and step.duration > 0:
            label = "+".join(k.upper() for k in step.keys)
            actions.append(
                ActionSpec(
                    action_type="hold_keys",
                    params={
                        "keys": list(step.keys),
                        "duration": step.duration,
                        "label": f"{step.name}: {label}",
                    },
                )
            )
        if step.hold_e:
            actions.append(ActionSpec(action_type="interact", params={}))
        if step.pause_after > 0:
            actions.append(ActionSpec(action_type="wait", params={"duration": step.pause_after}))
        return tuple(actions)

    def _run_step(self, step: RouteStep, ctx: ActionContext) -> bool:
        for action in self._expand_step_actions(step):
            if self._stop_event.is_set():
                return False
            if not self._registry.execute(action, ctx):
                return False
        return True

    def _replay_events(
        self,
        events: tuple[RecordedEvent, ...],
        settings: BotSettings,
    ) -> bool:
        try:
            for event in events:
                if self._stop_event.is_set():
                    return False
                if event.dt > 0:
                    delay = (
                        self.randomize_duration(event.dt, settings.randomization_percent)
                        if event.dt >= 0.05
                        else event.dt
                    )
                    if not self._interruptible_sleep(
                        delay,
                        settings.check_interval,
                        respect_pause=True,
                        restore_inputs=True,
                    ):
                        return False
                if not self._wait_if_paused(settings.check_interval, restore_inputs=True):
                    return False
                self._dispatch_recorded_event(event)
            return not self._stop_event.is_set()
        finally:
            self._release_all_keys()

    def _dispatch_recorded_event(self, event: RecordedEvent) -> None:
        if event.event_type == "key_down" and event.key:
            self._key_down(event.key)
        elif event.event_type == "key_up" and event.key:
            self._key_up(event.key)

    def _run_loop(self, settings: BotSettings) -> None:
        cycle_number = 0
        ctx = self._build_action_context(settings)
        try:
            initial_config, created = self._config_repo.ensure_exists()
            if created:
                self._on_log("Создан пустой route_config.json.")
            if initial_config.is_empty:
                self._on_log("Маршрут пуст. Нажмите «Запись (F8)», чтобы записать действия.")
                return
            if not self._backend.is_live():
                self._on_log("Режим без Windows API: эмуляция ввода пропущена.")
            if settings.startup_delay > 0:
                self._set_status(BotStatus.WAITING)
                self._on_log(
                    f"Старт через {settings.startup_delay:.0f} сек. Переключитесь на окно игры."
                )
                if not self._interruptible_sleep(
                    settings.startup_delay,
                    settings.check_interval,
                    respect_pause=False,
                ):
                    return
            while not self._stop_event.is_set():
                cycle_number += 1
                self._set_status(BotStatus.RUNNING)
                config, _ = self._config_repo.ensure_exists()
                if config.is_empty:
                    self._on_log("Маршрут пуст. Остановка цикла.")
                    break
                self._on_log(f"Цикл #{cycle_number} запущен.")
                if config.events:
                    self._on_log(f"Воспроизведение маршрута ({len(config.events)} событий)...")
                    if not self._replay_events(config.events, settings):
                        break
                else:
                    if not self._run_calibration(config.calibration, ctx):
                        break
                    step_failed = False
                    for step in config.steps:
                        if not self._run_step(step, ctx):
                            step_failed = True
                            break
                    if step_failed:
                        break
                if settings.cycle_wait > 0:
                    wait_duration = ctx.randomize(settings.cycle_wait)
                    self._set_status(BotStatus.PAUSED)
                    self._on_log(
                        f"Цикл #{cycle_number} завершён. Ожидание {wait_duration:.1f} сек..."
                    )
                    if not ctx.sleep(wait_duration):
                        break
        except Exception as exc:
            self._on_log(f"Ошибка выполнения: {exc}")
        finally:
            self._release_all_keys()
            self._paused_event.clear()
            self._active_status = BotStatus.STOPPED
            self._on_status(BotStatus.STOPPED)
            self._on_log("Бот остановлен.")
            if self._on_finished is not None:
                self._on_finished()
