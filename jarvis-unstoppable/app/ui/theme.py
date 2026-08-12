"""Dark theme and state colors for the JARVIS UI."""
from app.constants import AppState

STATE_COLORS = {
    AppState.IDLE: "#6c7a89",
    AppState.WAKE_LISTENING: "#2c3e50",
    AppState.LISTENING: "#27ae60",
    AppState.THINKING: "#2980b9",
    AppState.ACTING: "#e67e22",
    AppState.SPEAKING: "#8e44ad",
    AppState.PROACTIVE: "#16a085",
    AppState.ERROR: "#c0392b",
}

STATE_LABELS = {
    AppState.IDLE: "IDLE",
    AppState.WAKE_LISTENING: "WAKE LISTENING",
    AppState.LISTENING: "LISTENING",
    AppState.THINKING: "THINKING",
    AppState.ACTING: "ACTING",
    AppState.SPEAKING: "SPEAKING",
    AppState.PROACTIVE: "PROACTIVE",
    AppState.ERROR: "ERROR",
}


def color_for_state(state: AppState) -> str:
    return STATE_COLORS.get(state, "#6c7a89")


def label_for_state(state: AppState) -> str:
    return STATE_LABELS.get(state, "UNKNOWN")


DARK_STYLESHEET = """
QMainWindow {
    background-color: #1a1a2e;
}
QWidget {
    background-color: #1a1a2e;
    color: #e0e0e0;
    font-family: "Menlo", "Monaco", "Consolas", monospace;
    font-size: 13px;
}
QPlainTextEdit {
    background-color: #16213e;
    color: #a8d8ea;
    border: 1px solid #0f3460;
    border-radius: 6px;
    padding: 8px;
    font-size: 12px;
    selection-background-color: #0f3460;
}
QPlainTextEdit[objectName="transcript"] {
    color: #e0e0e0;
}
QPlainTextEdit[objectName="tools"] {
    color: #a8d8ea;
}
QPlainTextEdit[objectName="alerts"] {
    color: #f0a500;
}
QLabel {
    color: #e0e0e0;
    background-color: transparent;
}
QLabel[objectName="header"] {
    font-size: 18px;
    font-weight: bold;
    color: #a8d8ea;
    padding: 4px 0;
}
QLabel[objectName="status_indicator"] {
    font-size: 14px;
    font-weight: bold;
    padding: 6px 16px;
    border-radius: 4px;
    min-width: 120px;
}
QLabel[objectName="section_header"] {
    font-size: 11px;
    font-weight: bold;
    color: #6c7a89;
    text-transform: uppercase;
    padding: 4px 0 2px 0;
}
QCheckBox {
    color: #c0c0c0;
    spacing: 8px;
    padding: 3px 0;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #0f3460;
    border-radius: 3px;
    background-color: #16213e;
}
QCheckBox::indicator:checked {
    background-color: #2980b9;
    border-color: #2980b9;
}
QCheckBox::indicator:hover {
    border-color: #a8d8ea;
}
QGroupBox {
    border: 1px solid #0f3460;
    border-radius: 6px;
    margin-top: 12px;
    padding: 12px 8px 8px 8px;
    color: #a8d8ea;
    font-weight: bold;
    font-size: 11px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #6c7a89;
}
QSplitter::handle {
    background-color: #0f3460;
    height: 2px;
}
QTabWidget::pane {
    border: 1px solid #0f3460;
    border-radius: 4px;
    background-color: #16213e;
}
QTabBar::tab {
    background-color: #1a1a2e;
    color: #6c7a89;
    padding: 6px 16px;
    border: 1px solid #0f3460;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #16213e;
    color: #a8d8ea;
}
QTabBar::tab:hover {
    color: #e0e0e0;
}
QScrollBar:vertical {
    background-color: #1a1a2e;
    width: 10px;
    border: none;
}
QScrollBar::handle:vertical {
    background-color: #0f3460;
    border-radius: 5px;
    min-height: 20px;
}
QScrollBar::handle:vertical:hover {
    background-color: #2980b9;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""
