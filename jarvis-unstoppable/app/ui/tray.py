"""System tray — thread-safe via signal bridge; icon, state, toggles, Quit."""
import logging
from pathlib import Path

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.config import get_config
from app.constants import AppState
from app.ui.signal_bridge import get_signal_bridge
from app.ui.theme import label_for_state

logger = logging.getLogger(__name__)
ASSETS = Path(__file__).resolve().parent.parent.parent / "assets" / "icons"


def create_tray() -> QSystemTrayIcon:
    icon_path = ASSETS / "jarvis.png"
    icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
    tray = QSystemTrayIcon(icon)
    tray.setToolTip("JARVIS — IDLE")

    cfg = get_config()
    menu = QMenu()

    show_action = QAction("Show Window", menu)
    menu.addAction(show_action)
    menu.addSeparator()

    # --- Permission toggles ---
    push_action = QAction("Push-to-talk", menu)
    push_action.setCheckable(True)
    push_action.setChecked(cfg.push_to_talk)
    menu.addAction(push_action)

    net_action = QAction("Network tools", menu)
    net_action.setCheckable(True)
    net_action.setChecked(cfg.network_tools)
    menu.addAction(net_action)

    sys_action = QAction("System tools", menu)
    sys_action.setCheckable(True)
    sys_action.setChecked(cfg.system_tools)
    menu.addAction(sys_action)

    file_action = QAction("File write tools", menu)
    file_action.setCheckable(True)
    file_action.setChecked(cfg.file_write_tools)
    menu.addAction(file_action)

    comms_action = QAction("Communications", menu)
    comms_action.setCheckable(True)
    comms_action.setChecked(cfg.communications_enabled)
    menu.addAction(comms_action)

    menu.addSeparator()
    quit_action = QAction("Quit JARVIS", menu)
    menu.addAction(quit_action)

    # --- Connections ---
    def on_show():
        from app.ui.window import _main_window_ref
        if _main_window_ref:
            _main_window_ref.show()
            _main_window_ref.raise_()
            _main_window_ref.activateWindow()

    show_action.triggered.connect(on_show)
    push_action.triggered.connect(lambda c: get_config().set_toggle("push_to_talk", c))
    net_action.triggered.connect(lambda c: get_config().set_toggle("network_tools", c))
    sys_action.triggered.connect(lambda c: get_config().set_toggle("system_tools", c))
    file_action.triggered.connect(lambda c: get_config().set_toggle("file_write_tools", c))
    comms_action.triggered.connect(lambda c: get_config().set_toggle("communications_enabled", c))
    quit_action.triggered.connect(QApplication.quit)
    tray.setContextMenu(menu)

    # --- Thread-safe state updates via signal bridge ---
    bridge = get_signal_bridge()

    def _on_state_changed(state_value: str) -> None:
        try:
            state = AppState(state_value)
        except ValueError:
            state = AppState.IDLE
        tray.setToolTip(f"JARVIS — {label_for_state(state)}")

    bridge.state_changed.connect(_on_state_changed)

    return tray
