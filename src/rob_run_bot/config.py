from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from rob_run_bot.models import (
    ActionSpec,
    CalibrationConfig,
    RecordedEvent,
    RouteConfig,
    RouteStep,
)

DEFAULT_ROUTE_PAYLOAD: dict[str, Any] = {
    "version": 1,
    "events": [],
}


def normalize_keys(raw_keys: Any, single_key: Any = None) -> tuple[str, ...]:
    if isinstance(raw_keys, list):
        return tuple(str(k).strip().lower() for k in raw_keys if str(k).strip())
    if isinstance(raw_keys, str) and raw_keys.strip():
        return (raw_keys.strip().lower(),)
    if isinstance(single_key, str) and single_key.strip():
        return (single_key.strip().lower(),)
    return ()


class AppPaths:
    @staticmethod
    def app_dir() -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parents[2]

    @classmethod
    def route_config_path(cls) -> Path:
        return cls.app_dir() / "route_config.json"

    @classmethod
    def resource_path(cls, relative_path: str) -> Path:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(str(meipass)) / relative_path
        return cls.app_dir() / relative_path


class RouteConfigRepository:
    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = config_path

    @property
    def path(self) -> Path:
        return self._config_path or AppPaths.route_config_path()

    def ensure_exists(self) -> tuple[RouteConfig, bool]:
        target = self.path
        if not target.exists():
            self._write_payload(DEFAULT_ROUTE_PAYLOAD)
            return self.parse_payload(DEFAULT_ROUTE_PAYLOAD), True
        return self.load(), False

    def load(self) -> RouteConfig:
        raw = self.path.read_text(encoding="utf-8-sig")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("route_config.json должен содержать JSON-объект")
        return self.parse_payload(payload)

    def save_events(self, events: list[RecordedEvent] | tuple[RecordedEvent, ...]) -> RouteConfig:
        payload: dict[str, Any] = {
            "version": 1,
            "events": [self._serialize_event(ev) for ev in events],
        }
        self._write_payload(payload)
        return self.parse_payload(payload)

    def clear(self) -> RouteConfig:
        self._write_payload(DEFAULT_ROUTE_PAYLOAD)
        return self.parse_payload(DEFAULT_ROUTE_PAYLOAD)

    def _write_payload(self, payload: dict[str, Any]) -> None:
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _serialize_event(event: RecordedEvent) -> dict[str, Any]:
        item: dict[str, Any] = {
            "type": event.event_type,
            "dt": round(max(0.0, event.dt), 4),
        }
        if event.key is not None:
            item["key"] = event.key
        return item

    @staticmethod
    def parse_payload(payload: dict[str, Any]) -> RouteConfig:
        version = int(payload.get("version", 1))
        calibration = RouteConfigRepository._parse_calibration(payload.get("calibration"))
        raw_steps = payload.get("steps", [])
        if not isinstance(raw_steps, list):
            raise ValueError("Поле steps должно быть списком")
        steps: list[RouteStep] = []
        for index, raw_step in enumerate(raw_steps, start=1):
            if not isinstance(raw_step, dict):
                continue
            steps.append(RouteConfigRepository._parse_step(raw_step, index))

        raw_events = payload.get("events", [])
        if not isinstance(raw_events, list):
            raise ValueError("Поле events должно быть списком")
        events: list[RecordedEvent] = []
        for raw_event in raw_events:
            if not isinstance(raw_event, dict):
                continue
            parsed = RouteConfigRepository._parse_event(raw_event)
            if parsed is not None:
                events.append(parsed)

        return RouteConfig(
            version=version,
            calibration=calibration,
            steps=tuple(steps),
            events=tuple(events),
        )

    @staticmethod
    def _parse_event(raw_event: dict[str, Any]) -> RecordedEvent | None:
        event_type = str(raw_event.get("type", "")).strip()
        if event_type not in {"key_down", "key_up"}:
            return None
        key = raw_event.get("key")
        if not isinstance(key, str) or not key.strip():
            return None
        return RecordedEvent(
            event_type=event_type,
            dt=max(0.0, float(raw_event.get("dt", 0.0))),
            key=key.strip().lower(),
        )

    @staticmethod
    def _parse_calibration(raw_cal: Any) -> CalibrationConfig | None:
        if raw_cal is None:
            return None
        if not isinstance(raw_cal, dict):
            raise ValueError("Поле calibration должно быть объектом")
        keys = normalize_keys(raw_cal.get("keys"), raw_cal.get("key")) or ("s", "a")
        return CalibrationConfig(
            keys=keys,
            duration_min=float(raw_cal.get("duration_min", 2.0)),
            duration_max=float(raw_cal.get("duration_max", 2.3)),
            pause_after=float(raw_cal.get("pause_after", 0.0)),
        )

    @staticmethod
    def _parse_step(raw_step: dict[str, Any], index: int) -> RouteStep:
        name = str(raw_step.get("name") or f"Шаг {index}")
        keys = normalize_keys(raw_step.get("keys"), raw_step.get("key"))
        duration = float(raw_step.get("duration", 0.0))
        hold_e = bool(raw_step.get("hold_e", False) or raw_step.get("action_hold", False))
        pause_after = float(raw_step.get("pause_after", 0.0))
        actions = RouteConfigRepository._parse_actions(raw_step.get("actions", []))
        return RouteStep(
            name=name,
            keys=keys,
            duration=duration,
            hold_e=hold_e,
            pause_after=pause_after,
            actions=actions,
        )

    @staticmethod
    def _parse_actions(raw_actions: Any) -> tuple[ActionSpec, ...]:
        if not isinstance(raw_actions, list):
            raise ValueError("Поле actions должно быть списком")
        specs: list[ActionSpec] = []
        for item in raw_actions:
            if not isinstance(item, dict):
                continue
            action_type = str(item.get("type", "")).strip()
            if not action_type:
                continue
            params = {k: v for k, v in item.items() if k != "type"}
            specs.append(ActionSpec(action_type=action_type, params=params))
        return tuple(specs)
