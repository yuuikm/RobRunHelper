from __future__ import annotations

import queue
import sys
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, scrolledtext, ttk

from rob_run_bot.config import AppPaths, RouteConfigRepository
from rob_run_bot.engine import BotEngine
from rob_run_bot.input_backend import HotkeyService
from rob_run_bot.models import BotSettings, BotStatus, RouteConfig
from rob_run_bot.recorder import RouteRecorder


class Theme:
    BG_ROOT = "#181b20"
    BG_CARD = "#21252b"
    BG_INPUT = "#111317"
    BG_BADGE = "#282c34"
    FG_PRIMARY = "#e6edf3"
    FG_SECONDARY = "#c9d1d9"
    FG_MUTED = "#8b949e"
    FG_LOG = "#d0d7de"
    FONT_UI = ("Segoe UI", 10)
    FONT_TITLE = ("Segoe UI", 13, "bold")
    FONT_BADGE = ("Segoe UI", 9, "bold")
    FONT_BUTTON = ("Segoe UI", 10, "bold")
    FONT_LOG = ("Consolas", 9)
    STATUS_COLORS = {
        BotStatus.STOPPED: "#e06c75",
        BotStatus.WAITING: "#e5c07b",
        BotStatus.RECORDING: "#d19a66",
        BotStatus.RUNNING: "#98c379",
        BotStatus.PAUSED: "#61afef",
    }


class RobRunApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Шмалесборщик by Yuuik")
        self.root.geometry("450x540")
        self.root.minsize(420, 500)
        self.root.configure(bg=Theme.BG_ROOT)

        self._log_queue: queue.Queue[str] = queue.Queue()
        self._status_queue: queue.Queue[BotStatus] = queue.Queue()
        self._finished_queue: queue.Queue[bool] = queue.Queue()
        self._record_countdown_job: str | None = None

        self.cycle_wait_var = tk.StringVar(value="60")
        self.action_hold_var = tk.StringVar(value="5.2")
        self.random_var = tk.StringVar(value="10")
        self.topmost_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value=BotStatus.STOPPED.value)
        self.route_summary_var = tk.StringVar(value="Маршрут: пусто")

        self._config_repo = RouteConfigRepository()
        self._hotkeys = HotkeyService()
        self._recorder = RouteRecorder(on_log=self._enqueue_log)
        self.engine = BotEngine(
            on_log=self._enqueue_log,
            on_status=self._enqueue_status,
            on_finished=self._enqueue_finished,
            config_repo=self._config_repo,
        )

        self._configure_styles()
        self._apply_window_icon()
        self._build_ui()
        self._init_route_config()
        self._register_hotkeys()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_queues)

    def _apply_window_icon(self) -> None:
        if sys.platform != "win32":
            return
        icon_path = AppPaths.resource_path("yuuik_icon.ico")
        if icon_path.exists():
            try:
                self.root.iconbitmap(str(icon_path))
            except tk.TclError:
                pass

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("App.TFrame", background=Theme.BG_ROOT)
        style.configure("Card.TFrame", background=Theme.BG_CARD)
        style.configure(
            "Title.TLabel",
            background=Theme.BG_ROOT,
            foreground=Theme.FG_PRIMARY,
            font=Theme.FONT_TITLE,
        )
        style.configure(
            "Field.TLabel",
            background=Theme.BG_CARD,
            foreground=Theme.FG_SECONDARY,
            font=Theme.FONT_UI,
        )
        style.configure(
            "Muted.TLabel",
            background=Theme.BG_CARD,
            foreground=Theme.FG_MUTED,
            font=Theme.FONT_UI,
        )
        style.configure(
            "App.TCheckbutton",
            background=Theme.BG_CARD,
            foreground=Theme.FG_SECONDARY,
            font=Theme.FONT_UI,
        )
        style.map(
            "App.TCheckbutton",
            background=[("active", Theme.BG_CARD)],
            foreground=[("active", "#ffffff")],
        )

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, style="App.TFrame", padding=12)
        container.pack(fill="both", expand=True)

        header = ttk.Frame(container, style="App.TFrame")
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="Шмалесборщик by Yuuik", style="Title.TLabel").pack(side="left")

        self.status_label = tk.Label(
            header,
            textvariable=self.status_var,
            bg=Theme.BG_BADGE,
            fg=Theme.STATUS_COLORS[BotStatus.STOPPED],
            font=Theme.FONT_BADGE,
            padx=10,
            pady=3,
        )
        self.status_label.pack(side="right")

        settings_card = ttk.Frame(container, style="Card.TFrame", padding=12)
        settings_card.pack(fill="x", pady=(0, 10))
        settings_card.columnconfigure(0, weight=1)
        settings_card.columnconfigure(1, weight=0)

        self._add_input_row(
            settings_card,
            0,
            "Время ожидания между циклами (сек):",
            self.cycle_wait_var,
        )
        self._add_input_row(
            settings_card,
            1,
            "Длительность зажатия (E) (сек):",
            self.action_hold_var,
        )
        self._add_input_row(
            settings_card,
            2,
            "Коэффициент рандомизации (±%):",
            self.random_var,
        )

        topmost_check = ttk.Checkbutton(
            settings_card,
            text="Поверх всех окон",
            variable=self.topmost_var,
            command=self._toggle_topmost,
            style="App.TCheckbutton",
        )
        topmost_check.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

        route_card = ttk.Frame(container, style="Card.TFrame", padding=12)
        route_card.pack(fill="x", pady=(0, 10))
        route_card.columnconfigure(0, weight=1)
        route_card.columnconfigure(1, weight=1)

        ttk.Label(
            route_card,
            textvariable=self.route_summary_var,
            style="Muted.TLabel",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        self.record_btn = self._create_action_button(
            route_card,
            text="Запись (F8)",
            command=self._on_record_button,
            bg="#d97706",
            active_bg="#f59e0b",
        )
        self.record_btn.grid(row=1, column=0, sticky="ew", padx=(0, 4))

        self.clear_btn = self._create_action_button(
            route_card,
            text="Очистить конфиг",
            command=self.clear_config,
            bg="#4b5563",
            active_bg="#6b7280",
        )
        self.clear_btn.grid(row=1, column=1, sticky="ew", padx=(4, 0))

        controls = ttk.Frame(container, style="App.TFrame")
        controls.pack(fill="x", pady=(0, 10))
        controls.columnconfigure(0, weight=1)
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(2, weight=1)

        self.start_btn = self._create_action_button(
            controls,
            text="Старт (F6)",
            command=self.start_bot,
            bg="#2ea043",
            active_bg="#3fb950",
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        self.pause_btn = self._create_action_button(
            controls,
            text="Пауза",
            command=self.pause_bot,
            bg="#3b82f6",
            active_bg="#60a5fa",
            state="disabled",
        )
        self.pause_btn.grid(row=0, column=1, sticky="ew", padx=4)

        self.stop_btn = self._create_action_button(
            controls,
            text="Стоп (F12)",
            command=self.stop_all,
            bg="#da3633",
            active_bg="#f85149",
            state="disabled",
        )
        self.stop_btn.grid(row=0, column=2, sticky="ew", padx=(4, 0))

        log_frame = ttk.Frame(container, style="Card.TFrame", padding=8)
        log_frame.pack(fill="both", expand=True)
        ttk.Label(log_frame, text="Журнал действий", style="Field.TLabel").pack(
            anchor="w",
            pady=(0, 4),
        )

        self.log_text = scrolledtext.ScrolledText(
            log_frame,
            wrap="word",
            state="disabled",
            bg=Theme.BG_INPUT,
            fg=Theme.FG_LOG,
            insertbackground=Theme.FG_LOG,
            relief="flat",
            font=Theme.FONT_LOG,
            height=10,
        )
        self.log_text.pack(fill="both", expand=True)

    @staticmethod
    def _create_action_button(
        parent: ttk.Frame,
        text: str,
        command: object,
        bg: str,
        active_bg: str,
        state: str = "normal",
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg="#ffffff",
            activebackground=active_bg,
            activeforeground="#ffffff",
            relief="flat",
            font=Theme.FONT_BUTTON,
            pady=7,
            state=state,
            cursor="hand2",
        )

    def _add_input_row(
        self,
        parent: ttk.Frame,
        row: int,
        label_text: str,
        variable: tk.StringVar,
    ) -> None:
        ttk.Label(parent, text=label_text, style="Field.TLabel").grid(
            row=row,
            column=0,
            sticky="w",
            pady=4,
            padx=(0, 8),
        )
        entry = tk.Entry(
            parent,
            textvariable=variable,
            width=10,
            bg=Theme.BG_INPUT,
            fg=Theme.FG_PRIMARY,
            insertbackground=Theme.FG_PRIMARY,
            relief="flat",
            justify="right",
            font=Theme.FONT_UI,
        )
        entry.grid(row=row, column=1, sticky="e", pady=4, ipady=3)

    def _update_route_summary(self, config: RouteConfig) -> None:
        if config.is_empty:
            self.route_summary_var.set("Маршрут: пусто (нажмите «Запись»)")
            return
        if config.events:
            self.route_summary_var.set(
                f"Маршрут: {len(config.events)} событий (~{config.total_duration:.1f} сек)"
            )
            return
        self.route_summary_var.set(
            f"Маршрут: {len(config.steps)} шагов (~{config.total_duration:.1f} сек)"
        )

    def _init_route_config(self) -> None:
        try:
            config, created = self._config_repo.ensure_exists()
            self._update_route_summary(config)
            filename = self._config_repo.path.name
            if created:
                self._append_log(f"Создан пустой конфиг: {filename}")
            else:
                self._append_log(f"Загружен конфиг: {filename}")
        except Exception as exc:
            self._append_log(f"Ошибка route_config.json: {exc}")

    def _register_hotkeys(self) -> None:
        self.root.bind("<F6>", lambda _event: self.start_bot())
        self.root.bind("<F8>", lambda _event: self.toggle_recording(with_delay=False))
        self.root.bind("<F12>", lambda _event: self.stop_all())
        warning = self._hotkeys.register(
            {
                "f6": lambda: self.root.after(0, self.start_bot),
                "f8": lambda: self.root.after(0, lambda: self.toggle_recording(with_delay=False)),
                "f12": lambda: self.root.after(0, self.stop_all),
            }
        )
        if warning:
            self._append_log(warning)
        else:
            self._append_log("Глобальные клавиши: F6 (Старт), F8 (Запись), F12 (Стоп).")

    def _toggle_topmost(self) -> None:
        self.root.attributes("-topmost", self.topmost_var.get())

    @staticmethod
    def _parse_float(raw_value: str, field_name: str, min_value: float = 0.0) -> float:
        value = float(raw_value.strip().replace(",", "."))
        if value < min_value:
            raise ValueError(f"Поле «{field_name}» должно быть >= {min_value}")
        return value

    def _read_settings(self) -> BotSettings | None:
        try:
            return BotSettings(
                cycle_wait=self._parse_float(
                    self.cycle_wait_var.get(),
                    "Время ожидания между циклами",
                ),
                action_hold_duration=self._parse_float(
                    self.action_hold_var.get(),
                    "Длительность зажатия (E)",
                ),
                randomization_percent=self._parse_float(
                    self.random_var.get(),
                    "Коэффициент рандомизации",
                ),
            )
        except ValueError as exc:
            messagebox.showerror("Ошибка настроек", str(exc))
            return None

    def _is_record_countdown_active(self) -> bool:
        return self._record_countdown_job is not None

    def _cancel_record_countdown(self) -> None:
        if self._record_countdown_job is not None:
            self.root.after_cancel(self._record_countdown_job)
            self._record_countdown_job = None

    def _on_record_button(self) -> None:
        self.toggle_recording(with_delay=True)

    def toggle_recording(self, with_delay: bool = False) -> None:
        if self.engine.is_running():
            return
        if self._is_record_countdown_active():
            self._cancel_record_countdown()
            self._reset_idle_controls()
            self._apply_status(BotStatus.STOPPED)
            self._append_log("Ожидание записи отменено.")
            return
        if self._recorder.is_recording():
            self._finish_recording()
            return
        if with_delay:
            self._start_record_countdown(3)
        else:
            self._begin_recording_now()

    def _start_record_countdown(self, remaining: int) -> None:
        self.start_btn.config(state="disabled")
        self.clear_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.record_btn.config(text="Отмена (F8)")
        if remaining <= 0:
            self._record_countdown_job = None
            self._begin_recording_now()
            return
        self._apply_status(BotStatus.WAITING)
        self._append_log(f"Запись через {remaining} сек... Переключитесь на окно игры.")
        self._record_countdown_job = self.root.after(
            1000,
            lambda: self._start_record_countdown(remaining - 1),
        )

    def _begin_recording_now(self) -> None:
        if not self._recorder.start():
            return
        self.start_btn.config(state="disabled")
        self.pause_btn.config(state="disabled", text="Пауза")
        self.clear_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.record_btn.config(text="Стоп запись (F8)")
        self._apply_status(BotStatus.RECORDING)

    def _finish_recording(self) -> None:
        events = self._recorder.stop()
        if events:
            config = self._config_repo.save_events(events)
            self._update_route_summary(config)
            self._append_log(
                f"Маршрут сохранён: {len(events)} событий (~{config.total_duration:.1f} сек)."
            )
        else:
            self._append_log("Запись остановлена: событий не зафиксировано.")
        self._reset_idle_controls()
        self._apply_status(BotStatus.STOPPED)

    def clear_config(self) -> None:
        if self.engine.is_running() or self._recorder.is_recording():
            return
        try:
            current, _ = self._config_repo.ensure_exists()
            if not current.is_empty:
                confirmed = messagebox.askyesno(
                    "Очистка конфига",
                    "Удалить текущий записанный маршрут из route_config.json?",
                )
                if not confirmed:
                    return
            cleared = self._config_repo.clear()
            self._update_route_summary(cleared)
            self._append_log("Конфиг маршрута очищен.")
        except Exception as exc:
            messagebox.showerror("Ошибка очистки", str(exc))

    def start_bot(self) -> None:
        if (
            self.engine.is_running()
            or self._recorder.is_recording()
            or self._is_record_countdown_active()
        ):
            return
        try:
            config, _ = self._config_repo.ensure_exists()
            self._update_route_summary(config)
            if config.is_empty:
                messagebox.showwarning(
                    "Маршрут пуст",
                    "Сначала запишите маршрут кнопкой «Запись (F8)».",
                )
                return
        except Exception as exc:
            messagebox.showerror("Ошибка конфига", str(exc))
            return
        settings = self._read_settings()
        if settings is None:
            return
        if self.engine.start(settings):
            self.start_btn.config(state="disabled")
            self.record_btn.config(state="disabled")
            self.clear_btn.config(state="disabled")
            self.pause_btn.config(state="normal", text="Пауза")
            self.stop_btn.config(state="normal")

    def pause_bot(self) -> None:
        if not self.engine.is_running():
            return
        paused = self.engine.toggle_pause()
        self.pause_btn.config(text="Продолжить" if paused else "Пауза")

    def stop_all(self) -> None:
        if self._is_record_countdown_active():
            self._cancel_record_countdown()
            self._reset_idle_controls()
            self._apply_status(BotStatus.STOPPED)
            self._append_log("Запуск записи отменён.")
            return
        if self._recorder.is_recording():
            self._finish_recording()
            return
        if not self.engine.is_running():
            return
        self._append_log("Экстренная остановка...")
        self.engine.stop()
        self.stop_btn.config(state="disabled")
        self.pause_btn.config(state="disabled", text="Пауза")

    def _reset_idle_controls(self) -> None:
        self.start_btn.config(state="normal")
        self.record_btn.config(state="normal", text="Запись (F8)")
        self.clear_btn.config(state="normal")
        self.pause_btn.config(state="disabled", text="Пауза")
        self.stop_btn.config(state="disabled")

    def _enqueue_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self._log_queue.put(f"[{timestamp}] {message}")

    def _enqueue_status(self, status: BotStatus) -> None:
        self._status_queue.put(status)

    def _enqueue_finished(self) -> None:
        self._finished_queue.put(True)

    def _append_log(self, line: str) -> None:
        if not line.startswith("["):
            timestamp = datetime.now().strftime("%H:%M:%S")
            line = f"[{timestamp}] {line}"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _apply_status(self, status: BotStatus) -> None:
        self.status_var.set(status.value)
        color = Theme.STATUS_COLORS.get(status, Theme.FG_PRIMARY)
        self.status_label.configure(fg=color)

    def _poll_queues(self) -> None:
        while not self._log_queue.empty():
            self._append_log(self._log_queue.get_nowait())
        while not self._status_queue.empty():
            self._apply_status(self._status_queue.get_nowait())
        while not self._finished_queue.empty():
            self._finished_queue.get_nowait()
            self._reset_idle_controls()
        self.root.after(100, self._poll_queues)

    def _on_close(self) -> None:
        self._cancel_record_countdown()
        if self._recorder.is_recording():
            self._recorder.stop()
        self.engine.stop()
        self._hotkeys.unregister_all()
        self.root.destroy()


def run_app() -> None:
    root = tk.Tk()
    RobRunApp(root)
    root.mainloop()
