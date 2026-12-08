from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from rob_run_bot.actions import ActionContext, create_default_registry
from rob_run_bot.config import RouteConfigRepository
from rob_run_bot.engine import BotEngine
from rob_run_bot.models import ActionSpec, BotSettings, BotStatus, RecordedEvent
from rob_run_bot.recorder import RouteRecorder, normalize_recorded_key


class FakeInputBackend:
    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []
        self.held_keys: set[str] = set()

    def is_live(self) -> bool:
        return True

    def key_down(self, key: str) -> None:
        self.held_keys.add(key)
        self.events.append(("key_down", key))

    def key_up(self, key: str) -> None:
        self.held_keys.discard(key)
        self.events.append(("key_up", key))


class CustomActionHandler:
    def __init__(self) -> None:
        self.called_with: list[dict[str, object]] = []

    def execute(self, params: dict[str, object], ctx: ActionContext) -> bool:
        self.called_with.append(params)
        ctx.log(f"custom:{params.get('value')}")
        return True


class RouteConfigTests(unittest.TestCase):
    def test_creates_empty_default_saves_and_clears(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "route_config.json"
            repo = RouteConfigRepository(config_path=path)

            config, created = repo.ensure_exists()
            self.assertTrue(created)
            self.assertTrue(path.exists())
            self.assertTrue(config.is_empty)

            recorded = [
                RecordedEvent(event_type="key_down", dt=0.0, key="w"),
                RecordedEvent(event_type="key_down", dt=0.2, key="e"),
                RecordedEvent(event_type="key_up", dt=0.8, key="w"),
                RecordedEvent(event_type="key_up", dt=1.0, key="e"),
            ]
            saved = repo.save_events(recorded)
            self.assertFalse(saved.is_empty)
            self.assertEqual(len(saved.events), 4)
            self.assertEqual(saved.events[1].key, "e")

            cleared = repo.clear()
            self.assertTrue(cleared.is_empty)
            self.assertEqual(len(repo.load().events), 0)

    def test_ignores_legacy_mouse_events_in_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "route_config.json"
            payload = {
                "version": 1,
                "events": [
                    {"type": "key_down", "dt": 0.0, "key": "w"},
                    {"type": "mouse_move", "dt": 0.02, "dx": 50, "dy": 0},
                    {"type": "key_up", "dt": 0.5, "key": "w"},
                ],
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            repo = RouteConfigRepository(config_path=path)
            config = repo.load()
            self.assertEqual([ev.event_type for ev in config.events], ["key_down", "key_up"])

    def test_parses_extensible_actions_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "route_config.json"
            payload = {
                "version": 1,
                "calibration": None,
                "steps": [
                    {
                        "name": "Сложный шаг",
                        "actions": [
                            {"type": "hold_keys", "keys": ["w", "d"], "duration": 1.0},
                            {"type": "press_key", "key": "space", "count": 2},
                            {"type": "interact"},
                            {"type": "wait", "duration": 0.5},
                        ],
                    }
                ],
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            repo = RouteConfigRepository(config_path=path)

            config = repo.load()
            self.assertIsNone(config.calibration)
            self.assertEqual(len(config.steps), 1)
            self.assertEqual(len(config.steps[0].actions), 4)
            self.assertEqual(config.steps[0].actions[1].action_type, "press_key")


class RecorderTests(unittest.TestCase):
    def test_normalizes_russian_layout_by_scan_code(self) -> None:
        self.assertEqual(normalize_recorded_key("ц", 17), "w")
        self.assertEqual(normalize_recorded_key("у", 18), "e")
        self.assertEqual(normalize_recorded_key("left shift", 42), "shiftleft")

    def test_records_keyboard_events_and_releases_held_on_stop(self) -> None:
        logs: list[str] = []
        recorder = RouteRecorder(on_log=logs.append)
        recorder.start()
        recorder.record_key("w", pressed=True)
        recorder.record_key("w", pressed=True)
        recorder.record_key("e", pressed=True)
        recorder.record_key("w", pressed=False)
        events = recorder.stop()

        self.assertEqual(
            [(ev.event_type, ev.key) for ev in events],
            [
                ("key_down", "w"),
                ("key_down", "e"),
                ("key_up", "w"),
                ("key_up", "e"),
            ],
        )


class ActionRegistryTests(unittest.TestCase):
    def test_custom_action_registration(self) -> None:
        registry = create_default_registry()
        custom = CustomActionHandler()
        registry.register("custom_step", custom)

        logs: list[str] = []
        ctx = ActionContext(
            settings=BotSettings(),
            log=logs.append,
            randomize=lambda val: val,
            hold_keys=lambda _keys, _dur: True,
            sleep=lambda _dur: True,
        )
        ok = registry.execute(
            ActionSpec(action_type="custom_step", params={"value": 42}),
            ctx,
        )
        self.assertTrue(ok)
        self.assertEqual(custom.called_with, [{"value": 42}])
        self.assertEqual(logs, ["custom:42"])


class BotEngineTests(unittest.TestCase):
    def test_randomize_duration_bounds(self) -> None:
        self.assertEqual(BotEngine.randomize_duration(0.0, 10.0), 0.0)
        for _ in range(50):
            value = BotEngine.randomize_duration(10.0, 10.0)
            self.assertGreaterEqual(value, 9.0)
            self.assertLessEqual(value, 11.0)

    def test_replays_recorded_events_and_stops_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "route_config.json"
            repo = RouteConfigRepository(config_path=path)
            repo.save_events(
                [
                    RecordedEvent(event_type="key_down", dt=0.0, key="w"),
                    RecordedEvent(event_type="key_down", dt=0.05, key="e"),
                    RecordedEvent(event_type="key_up", dt=0.4, key="w"),
                    RecordedEvent(event_type="key_up", dt=0.1, key="e"),
                ]
            )
            backend = FakeInputBackend()
            statuses: list[BotStatus] = []
            finished = threading.Event()

            engine = BotEngine(
                on_log=lambda _msg: None,
                on_status=statuses.append,
                on_finished=finished.set,
                input_backend=backend,
                config_repo=repo,
            )
            settings = BotSettings(
                cycle_wait=5.0,
                randomization_percent=0.0,
                startup_delay=0.1,
                check_interval=0.05,
            )
            self.assertTrue(engine.start(settings))
            time.sleep(0.25)
            engine.stop()
            self.assertTrue(finished.wait(timeout=2.0))
            self.assertEqual(len(backend.held_keys), 0)
            self.assertIn(("key_down", "w"), backend.events)
            self.assertEqual(statuses[0], BotStatus.WAITING)
            self.assertIn(BotStatus.RUNNING, statuses)
            self.assertEqual(statuses[-1], BotStatus.STOPPED)

    def test_stops_immediately_when_route_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "route_config.json"
            backend = FakeInputBackend()
            logs: list[str] = []
            finished = threading.Event()
            engine = BotEngine(
                on_log=logs.append,
                on_status=lambda _s: None,
                on_finished=finished.set,
                input_backend=backend,
                config_path=path,
            )
            self.assertTrue(engine.start(BotSettings(startup_delay=0.1)))
            self.assertTrue(finished.wait(timeout=2.0))
            self.assertTrue(any("Маршрут пуст" in msg for msg in logs))


if __name__ == "__main__":
    unittest.main()
