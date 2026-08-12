"""JARVIS main window — thread-safe, tabbed, dark-themed control interface.

All event_bus callbacks are routed through QtSignalBridge so widget
updates happen exclusively on the Qt GUI thread.
"""
import logging
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import get_config
from app.constants import AppState
from app.persona import user_address
from app.ui.signal_bridge import get_signal_bridge
from app.ui.theme import DARK_STYLESHEET, color_for_state, label_for_state

logger = logging.getLogger(__name__)
_main_window_ref = None


def _ts() -> str:
    """Short timestamp for log lines."""
    return datetime.now().strftime("%H:%M:%S")


class MainWindow(QMainWindow):
    """Enhanced JARVIS control window with thread-safe event handling."""

    def __init__(self, duplex, process_utterance_fn) -> None:
        super().__init__()
        global _main_window_ref
        _main_window_ref = self
        self.duplex = duplex
        self.process_utterance = process_utterance_fn
        self._current_state = AppState.IDLE

        self.setWindowTitle("JARVIS — Ambient Intelligence Platform")
        self.setMinimumSize(700, 520)
        self.resize(900, 640)
        self.setStyleSheet(DARK_STYLESHEET)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(6)

        # ── Header row ──────────────────────────────────────────────
        header_row = QHBoxLayout()
        title = QLabel("J.A.R.V.I.S.")
        title.setObjectName("header")
        header_row.addWidget(title)
        header_row.addStretch()

        self.state_label = QLabel("IDLE")
        self.state_label.setObjectName("status_indicator")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._apply_state_color(AppState.IDLE)
        header_row.addWidget(self.state_label)
        root.addLayout(header_row)

        # ── Command bar: type to JARVIS, or push to talk ────────────
        cmd_row = QHBoxLayout()
        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText(
            "Type a command to JARVIS and press Enter — or click Listen and speak…"
        )
        self.cmd_input.returnPressed.connect(self._send_command)
        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(self._send_command)
        self.listen_btn = QPushButton("🎤 Listen")
        self.listen_btn.setToolTip("Open a voice window and speak your command (push-to-talk).")
        self.listen_btn.clicked.connect(self._listen_now)
        cmd_row.addWidget(self.cmd_input, 1)
        cmd_row.addWidget(self.send_btn)
        cmd_row.addWidget(self.listen_btn)
        root.addLayout(cmd_row)

        # ── Main splitter: tabs left | controls right ───────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, stretch=1)

        # — Left: tabbed output panels —
        self.tabs = QTabWidget()
        splitter.addWidget(self.tabs)

        # Tab 1: Transcript
        self.transcript_edit = QPlainTextEdit()
        self.transcript_edit.setObjectName("transcript")
        self.transcript_edit.setPlaceholderText("Voice transcript will appear here...")
        self.transcript_edit.setReadOnly(True)
        self.tabs.addTab(self.transcript_edit, "Transcript")

        # Tab 2: Tools & Skills
        self.tools_edit = QPlainTextEdit()
        self.tools_edit.setObjectName("tools")
        self.tools_edit.setPlaceholderText("Skill invocations and results...")
        self.tools_edit.setReadOnly(True)
        self.tabs.addTab(self.tools_edit, "Skills")

        # Tab 3: Alerts & Events
        self.alerts_edit = QPlainTextEdit()
        self.alerts_edit.setObjectName("alerts")
        self.alerts_edit.setPlaceholderText("Health alerts, device events, ambient triggers...")
        self.alerts_edit.setReadOnly(True)
        self.tabs.addTab(self.alerts_edit, "Alerts")

        # Tab 4: Tasks & Protocols
        self.tasks_edit = QPlainTextEdit()
        self.tasks_edit.setObjectName("tools")
        self.tasks_edit.setPlaceholderText("Background tasks and protocol execution...")
        self.tasks_edit.setReadOnly(True)
        self.tabs.addTab(self.tasks_edit, "Tasks")

        # Tab 5: Devices
        self.devices_edit = QPlainTextEdit()
        self.devices_edit.setObjectName("tools")
        self.devices_edit.setPlaceholderText("Connected device activity...")
        self.devices_edit.setReadOnly(True)
        self.tabs.addTab(self.devices_edit, "Devices")

        # Tab 6: Settings (toggles, active voice, model/retrieval view)
        try:
            from app.ui.settings_panel import SettingsPanel
            self.tabs.addTab(SettingsPanel(), "Settings")
        except Exception as e:
            logger.debug("Settings panel unavailable: %s", e)

        # — Right: controls panel —
        controls = QWidget()
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(4, 0, 4, 0)
        controls_layout.setSpacing(4)
        splitter.addWidget(controls)
        splitter.setSizes([620, 260])

        # Permissions group
        perm_group = QGroupBox("Permissions")
        perm_layout = QVBoxLayout(perm_group)
        perm_layout.setSpacing(2)

        cfg = get_config()
        self.net_cb = QCheckBox("Network tools")
        self.net_cb.setChecked(cfg.network_tools)
        self.net_cb.stateChanged.connect(
            lambda v: get_config().set_toggle("network_tools", v == Qt.CheckState.Checked.value)
        )
        perm_layout.addWidget(self.net_cb)

        self.sys_cb = QCheckBox("System tools")
        self.sys_cb.setChecked(cfg.system_tools)
        self.sys_cb.stateChanged.connect(
            lambda v: get_config().set_toggle("system_tools", v == Qt.CheckState.Checked.value)
        )
        perm_layout.addWidget(self.sys_cb)

        self.file_cb = QCheckBox("File write tools")
        self.file_cb.setChecked(cfg.file_write_tools)
        self.file_cb.stateChanged.connect(
            lambda v: get_config().set_toggle("file_write_tools", v == Qt.CheckState.Checked.value)
        )
        perm_layout.addWidget(self.file_cb)

        self.comms_cb = QCheckBox("Communications")
        self.comms_cb.setChecked(cfg.communications_enabled)
        self.comms_cb.stateChanged.connect(
            lambda v: get_config().set_toggle("communications_enabled", v == Qt.CheckState.Checked.value)
        )
        perm_layout.addWidget(self.comms_cb)

        controls_layout.addWidget(perm_group)

        # Voice group
        voice_group = QGroupBox("Voice")
        voice_layout = QVBoxLayout(voice_group)
        voice_layout.setSpacing(2)

        self.ptt_cb = QCheckBox("Push-to-talk")
        self.ptt_cb.setChecked(cfg.push_to_talk)
        self.ptt_cb.stateChanged.connect(
            lambda v: get_config().set_toggle("push_to_talk", v == Qt.CheckState.Checked.value)
        )
        voice_layout.addWidget(self.ptt_cb)
        controls_layout.addWidget(voice_group)

        # Platform group
        platform_group = QGroupBox("Platform")
        platform_layout = QVBoxLayout(platform_group)
        platform_layout.setSpacing(2)

        self.proactive_label = QLabel(
            f"Proactive: {'ON' if cfg.proactive_mode() else 'OFF'}"
        )
        self.proactive_label.setObjectName("section_header")
        platform_layout.addWidget(self.proactive_label)

        self.vision_label = QLabel(
            f"Vision: {'ON' if cfg.vision_enabled() else 'OFF'}"
        )
        self.vision_label.setObjectName("section_header")
        platform_layout.addWidget(self.vision_label)

        self.bridge_label = QLabel(
            f"Device bridge: {'ON' if cfg.device_bridge_enabled() else 'OFF'}"
        )
        self.bridge_label.setObjectName("section_header")
        platform_layout.addWidget(self.bridge_label)

        controls_layout.addWidget(platform_group)

        # Status group
        status_group = QGroupBox("Status")
        status_layout = QVBoxLayout(status_group)
        status_layout.setSpacing(2)

        self.device_count_label = QLabel("Devices: 0")
        self.device_count_label.setObjectName("section_header")
        status_layout.addWidget(self.device_count_label)

        self.task_count_label = QLabel("Tasks: 0")
        self.task_count_label.setObjectName("section_header")
        status_layout.addWidget(self.task_count_label)

        self.alert_count_label = QLabel("Alerts: 0")
        self.alert_count_label.setObjectName("section_header")
        status_layout.addWidget(self.alert_count_label)

        controls_layout.addWidget(status_group)
        controls_layout.addStretch()

        # ── Track counts ────────────────────────────────────────────
        self._alert_count = 0
        self._task_count = 0
        self._device_count = 0

        # ── Populate skills listing ─────────────────────────────────
        self._populate_skills()

        # ── Populate devices ────────────────────────────────────────
        self._populate_devices()

        # ── Connect thread-safe signals ─────────────────────────────
        bridge = get_signal_bridge()
        bridge.transcript_received.connect(self._on_transcript)
        bridge.response_received.connect(self._on_response)
        bridge.tool_call_received.connect(self._on_tool_call)
        bridge.state_changed.connect(self._on_state)
        bridge.health_alert_received.connect(self._on_health_alert)
        bridge.task_progress_received.connect(self._on_task_progress)
        bridge.task_complete_received.connect(self._on_task_complete)
        bridge.ambient_trigger_received.connect(self._on_ambient_trigger)
        bridge.protocol_step_received.connect(self._on_protocol_step)
        bridge.device_event_received.connect(self._on_device_event)
        bridge.scheduler_received.connect(self._on_scheduler)

    # ── Talk to JARVIS ──────────────────────────────────────────────

    def _send_command(self) -> None:
        """Send the typed command through the full brain (planner/tools/memory)."""
        text = self.cmd_input.text().strip()
        if not text:
            return
        self.cmd_input.clear()
        self.transcript_edit.appendPlainText(f"[{_ts()}] {user_address()} (typed): {text}")
        self.tabs.setCurrentWidget(self.transcript_edit)
        try:
            self.process_utterance(text, 1.0)
        except Exception as e:
            logger.warning("Command send failed: %s", e)
            self.transcript_edit.appendPlainText(f"[{_ts()}] [error sending command: {e}]")

    def _listen_now(self) -> None:
        """Open a voice listen window (software push-to-talk). Retries the mic if
        it isn't capturing (e.g. permission was granted after launch)."""
        self.tabs.setCurrentWidget(self.transcript_edit)
        try:
            stream = getattr(self.duplex, "_stream", None)
            mic_on = bool(getattr(stream, "active", False))
            if hasattr(self.duplex, "listen_now"):
                self.duplex.listen_now()  # (re)opens the mic if needed + arms listening
            if mic_on:
                self.transcript_edit.appendPlainText(f"[{_ts()}] (listening — speak now…)")
            else:
                self.transcript_edit.appendPlainText(
                    f"[{_ts()}] Microphone starting… if nothing is heard, grant access in "
                    "System Settings > Privacy & Security > Microphone, then click Listen again. "
                    "You can also just type above."
                )
        except Exception as e:
            logger.warning("Listen failed: %s", e)

    # ── State indicator ─────────────────────────────────────────────

    def _apply_state_color(self, state: AppState) -> None:
        color = color_for_state(state)
        self.state_label.setText(label_for_state(state))
        self.state_label.setStyleSheet(
            f"background-color: {color}; color: #ffffff; "
            f"padding: 6px 16px; border-radius: 4px; font-weight: bold;"
        )

    # ── Thread-safe slots (invoked on GUI thread via signal bridge) ─

    def _on_transcript(self, partial: str, final: str, confidence: object) -> None:
        if final:
            conf_str = f" ({confidence:.0%})" if isinstance(confidence, int | float) else ""
            self.transcript_edit.appendPlainText(f"[{_ts()}] {user_address()}: {final}{conf_str}")
        elif partial:
            self.transcript_edit.appendPlainText(f"[{_ts()}]   ... {partial}")

    def _on_response(self, text: str) -> None:
        if text:
            self.transcript_edit.appendPlainText(f"[{_ts()}] JARVIS: {text}")
            self.tabs.setCurrentWidget(self.transcript_edit)

    def _on_tool_call(self, tool: str, args_str: str, result_str: str, duration_ms: float) -> None:
        self.tools_edit.appendPlainText(
            f"[{_ts()}] {tool}({args_str}) -> {result_str} ({duration_ms:.0f}ms)"
        )

    def _on_state(self, state_value: str) -> None:
        try:
            state = AppState(state_value)
        except ValueError:
            state = AppState.IDLE
        self._current_state = state
        self._apply_state_color(state)

    def _on_health_alert(self, subsystem: str, transition: str, severity: str, message: str) -> None:
        icon = {"critical": "!!!", "warning": "!!", "info": "i"}.get(severity, "*")
        self.alerts_edit.appendPlainText(
            f"[{_ts()}] [{icon}] HEALTH {subsystem}: {transition} — {message}"
        )
        self._alert_count += 1
        self.alert_count_label.setText(f"Alerts: {self._alert_count}")
        # Auto-switch to alerts tab on critical
        if severity == "critical":
            self.tabs.setCurrentWidget(self.alerts_edit)

    def _on_task_progress(self, task_id: str, progress: float, message: str) -> None:
        pct = f"{progress:.0%}" if progress <= 1.0 else f"{progress:.1f}"
        self.tasks_edit.appendPlainText(
            f"[{_ts()}] TASK {task_id}: {pct} — {message}"
        )

    def _on_task_complete(self, task_id: str, success: bool, summary: str) -> None:
        status = "DONE" if success else "FAILED"
        self.tasks_edit.appendPlainText(
            f"[{_ts()}] TASK {task_id}: {status} — {summary}"
        )
        self._task_count += 1
        self.task_count_label.setText(f"Tasks: {self._task_count}")

    def _on_ambient_trigger(self, trigger_type: str, message: str, priority: int) -> None:
        self.alerts_edit.appendPlainText(
            f"[{_ts()}] AMBIENT [{trigger_type}] (P{priority}): {message}"
        )
        self._alert_count += 1
        self.alert_count_label.setText(f"Alerts: {self._alert_count}")

    def _on_protocol_step(self, protocol_id: str, step_id: str, status: str) -> None:
        self.tasks_edit.appendPlainText(
            f"[{_ts()}] PROTOCOL {protocol_id} / {step_id}: {status}"
        )

    def _on_device_event(self, device_id: str, event_type: str) -> None:
        self.devices_edit.appendPlainText(
            f"[{_ts()}] DEVICE {device_id}: {event_type}"
        )
        if event_type in ("connected", "discovered"):
            self._device_count += 1
            self.device_count_label.setText(f"Devices: {self._device_count}")
        elif event_type == "disconnected" and self._device_count > 0:
            self._device_count -= 1
            self.device_count_label.setText(f"Devices: {self._device_count}")

    def _on_scheduler(self, reminder_text: str) -> None:
        self.alerts_edit.appendPlainText(
            f"[{_ts()}] REMINDER: {reminder_text}"
        )

    # ── Startup population ───────────────────────────────────────

    def _populate_skills(self) -> None:
        """Show all registered skills in the Skills tab on startup."""
        try:
            from app.skills.registry import _skills
            if not _skills:
                return
            # Group skills by category
            by_cat: dict[str, list] = {}
            for skill in _skills.values():
                cat = getattr(skill, "category", "general").upper()
                by_cat.setdefault(cat, []).append(skill)

            lines = [f"{'─' * 50}", f"  JARVIS SKILL REGISTRY — {len(_skills)} skills loaded", f"{'─' * 50}", ""]
            for cat in sorted(by_cat):
                lines.append(f"  [{cat}]")
                for s in sorted(by_cat[cat], key=lambda x: x.name):
                    tier = getattr(s, "risk_tier", None)
                    tier_str = f" [{tier.value}]" if tier else ""
                    lines.append(f"    {s.name:<28s} {s.description[:50]}{tier_str}")
                lines.append("")
            lines.append(f"{'─' * 50}")
            self.tools_edit.setPlainText("\n".join(lines))
        except Exception as e:
            logger.debug("Could not populate skills: %s", e)

    def _populate_devices(self) -> None:
        """Show registered devices in the Devices tab, including this machine."""
        try:
            import platform
            import socket

            from app.devices.bridge import list_devices

            hostname = socket.gethostname()
            os_info = f"{platform.system()} {platform.release()}"
            machine = platform.machine()
            cpu_count = __import__("os").cpu_count() or "?"

            lines = [
                f"{'─' * 50}",
                "  DEVICE REGISTRY",
                f"{'─' * 50}",
                "",
                "  [LOCAL HOST]",
                f"    Name:          {hostname}",
                f"    Platform:      {os_info} ({machine})",
                f"    CPUs:          {cpu_count}",
                "    Status:        ONLINE",
                "    Capabilities:  system, audio, network, file, browser",
                "",
            ]

            devices = list_devices()
            if devices:
                lines.append("  [CONNECTED DEVICES]")
                for d in devices:
                    lines.append(f"    {d['device_id']:<20s} type={d['device_type']}  caps={', '.join(d.get('capabilities', []))}")
                lines.append("")
            else:
                lines.append("  No external devices connected.")
                lines.append("  Say 'scan for devices' to discover nearby devices.")
                lines.append("")

            lines.append(f"{'─' * 50}")
            self.devices_edit.setPlainText("\n".join(lines))
            self._device_count = 1 + len(devices)  # local + external
            self.device_count_label.setText(f"Devices: {self._device_count}")
        except Exception as e:
            logger.debug("Could not populate devices: %s", e)
