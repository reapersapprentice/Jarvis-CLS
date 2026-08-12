"""Settings panel widget backed by :mod:`app.settings_service`.

Shows the permission/mode toggles, behavior flags (wake word, streaming speech,
proactive agent, vision, native tools, retrieval), the active voice profile
(switchable), the microphone status, and a read-only view of the model tiers and
retrieval config. All reads/writes go through ``settings_service`` so the widget
stays a thin view over the same store the rest of the app uses. Logic is
method-driven (``refresh``, ``_on_toggle``, ``_on_flag``, ``_on_voice_changed``)
so it is deterministically testable under offscreen Qt.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from app import settings_service

_TOGGLE_LABELS = {
    "network_tools": "Network tools",
    "system_tools": "System tools",
    "file_write_tools": "File-write tools",
    "communications_enabled": "Communications",
    "push_to_talk": "Push-to-talk",
}


class SettingsPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checks: dict[str, QCheckBox] = {}
        self._flag_checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)

        perms = QGroupBox("Permissions & Mode")
        pl = QVBoxLayout(perms)
        for key, label in _TOGGLE_LABELS.items():
            cb = QCheckBox(label)
            self._checks[key] = cb
            pl.addWidget(cb)
        layout.addWidget(perms)

        # Behavior flags — persisted to config.json, take effect at next launch.
        behavior = QGroupBox("Behavior (applies at next launch)")
        bl = QVBoxLayout(behavior)
        for key, label in settings_service.flag_labels().items():
            cb = QCheckBox(label)
            self._flag_checks[key] = cb
            bl.addWidget(cb)
        layout.addWidget(behavior)

        voice = QGroupBox("Voice")
        vl = QFormLayout(voice)
        self.voice_combo = QComboBox()
        vl.addRow("Active voice:", self.voice_combo)
        layout.addWidget(voice)

        mic = QGroupBox("Microphone")
        mgl = QVBoxLayout(mic)
        self.mic_lbl = QLabel()
        self.mic_lbl.setWordWrap(True)
        mgl.addWidget(self.mic_lbl)
        layout.addWidget(mic)

        info = QGroupBox("Models & Retrieval")
        il = QFormLayout(info)
        self.strong_lbl = QLabel()
        self.fast_lbl = QLabel()
        self.embed_lbl = QLabel()
        self.retrieval_lbl = QLabel()
        il.addRow("Strong model:", self.strong_lbl)
        il.addRow("Fast model:", self.fast_lbl)
        il.addRow("Embeddings:", self.embed_lbl)
        il.addRow("Retrieval:", self.retrieval_lbl)
        layout.addWidget(info)
        layout.addStretch(1)

        self.refresh()
        # Connect signals only after the initial populate so refresh() does not
        # write back into settings_service.
        for key, cb in self._checks.items():
            cb.stateChanged.connect(lambda state, k=key: self._on_toggle(k, state))
        for key, cb in self._flag_checks.items():
            cb.stateChanged.connect(lambda state, k=key: self._on_flag(k, state))
        self.voice_combo.currentTextChanged.connect(self._on_voice_changed)

    def refresh(self) -> None:
        snap = settings_service.snapshot()

        toggles = snap.get("toggles", {})
        for key, cb in self._checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(toggles.get(key, False)))
            cb.blockSignals(False)

        flags = settings_service.get_flags()
        for key, cb in self._flag_checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(flags.get(key, False)))
            cb.blockSignals(False)

        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        names = [p.get("name", "") for p in settings_service.list_voice_profiles()]
        self.voice_combo.addItems(names)
        active = snap.get("active_voice")
        if active in names:
            self.voice_combo.setCurrentText(str(active))
        self.voice_combo.blockSignals(False)

        self.mic_lbl.setText(self._mic_status())

        tiers = snap.get("model_tiers", {})
        ret = snap.get("retrieval", {})
        self.strong_lbl.setText(str(tiers.get("strong", "")))
        self.fast_lbl.setText(str(tiers.get("fast", "")))
        self.embed_lbl.setText(str(ret.get("embeddings_model", "")))
        self.retrieval_lbl.setText(
            f"hybrid={ret.get('hybrid_retrieval')}  rerank={ret.get('rerank')}"
        )

    def _mic_status(self) -> str:
        try:
            import sounddevice as sd
            dev = sd.query_devices(kind="input")
            name = dev.get("name", "?") if isinstance(dev, dict) else str(dev)
            return (f"Default input: {name}.\nIf voice isn't picked up, grant Microphone "
                    "access in System Settings > Privacy & Security > Microphone, then "
                    "click Listen in the main window (or just type).")
        except Exception as e:
            return (f"No input device / microphone blocked ({e}).\nGrant Microphone access in "
                    "System Settings > Privacy & Security > Microphone. Typing still works.")

    def _on_toggle(self, key: str, state: int) -> None:
        settings_service.set_toggle(key, state == Qt.CheckState.Checked.value)

    def _on_flag(self, key: str, state: int) -> None:
        settings_service.set_flag(key, state == Qt.CheckState.Checked.value)

    def _on_voice_changed(self, name: str) -> None:
        if name:
            settings_service.set_active_voice(name)
