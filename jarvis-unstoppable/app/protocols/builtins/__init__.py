"""Built-in protocol definitions."""
from app.protocols.models import Protocol, ProtocolStep


def get_builtin_protocols() -> list[Protocol]:
    return [
        Protocol(
            id="diagnostics",
            name="System Diagnostics",
            description="Full system health sweep: check audio, STT, TTS, bridge, network, disk.",
            version="1.0",
            steps=[
                ProtocolStep(id="check_system", name="System status", skill="system_status", args={}),
                ProtocolStep(id="check_network", name="Network status", skill="network_status", args={},
                             prerequisites=["check_system"]),
                ProtocolStep(id="check_time", name="Time check", skill="time_date", args={},
                             prerequisites=["check_system"]),
            ],
            permissions_required=[],
            author="system",
        ),
        Protocol(
            id="quiet_focus",
            name="Quiet Focus Protocol",
            description="Suppress non-critical notifications and enter focus mode.",
            version="1.0",
            steps=[
                ProtocolStep(id="set_focus", name="Enable focus mode", skill="settings",
                             args={"action": "set", "key": "push_to_talk", "value": True}),
            ],
            permissions_required=[],
            author="system",
        ),
        Protocol(
            id="workspace_startup",
            name="Workspace Startup",
            description="Morning startup: check system, check network, list reminders.",
            version="1.0",
            steps=[
                ProtocolStep(id="sys", name="System check", skill="system_status", args={}),
                ProtocolStep(id="net", name="Network check", skill="network_status", args={},
                             prerequisites=["sys"]),
                ProtocolStep(id="remind", name="List reminders", skill="reminders",
                             args={"action": "list"}, prerequisites=["sys"]),
                ProtocolStep(id="time", name="Current time", skill="time_date", args={},
                             prerequisites=["sys"]),
            ],
            permissions_required=[],
            author="system",
        ),
    ]
