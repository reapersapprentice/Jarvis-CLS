"""Tests for wireless device connectivity and safety monitor."""
import time

from app.devices.adapters.wireless import WirelessAdapter
from app.devices.bridge import list_devices, register_device, unregister_device
from app.devices.safety_monitor import (
    SafetyLevel,
    _lock,
    _state,
    check_utterance_for_safety,
    disarm_all,
    get_safety_state,
    record_user_activity,
    set_safety_level,
)

# ── WirelessAdapter ─────────────────────────────────────────────

class TestWirelessAdapter:
    def test_init(self):
        adapter = WirelessAdapter(
            device_id="cam-001",
            address="192.168.1.100",
            port=8080,
            device_type="camera",
        )
        assert adapter.device_id == "cam-001"
        assert adapter.device_type == "camera"
        assert adapter._base_url == "http://192.168.1.100:8080"

    def test_not_connected_by_default(self):
        adapter = WirelessAdapter("test-001", "10.0.0.1")
        assert not adapter._connected

    def test_get_status_when_disconnected(self):
        adapter = WirelessAdapter("test-002", "10.0.0.2", device_type="sensor")
        status = adapter.get_status()
        assert status["device_id"] == "test-002"
        assert status["connected"] is False
        assert status["device_type"] == "sensor"

    def test_execute_command_when_disconnected(self):
        adapter = WirelessAdapter("test-003", "10.0.0.3")
        result = adapter.execute_command("read", {})
        assert "error" in result
        assert "Not connected" in result["error"]

    def test_video_stream_url(self):
        adapter = WirelessAdapter("cam-002", "192.168.1.50", port=80)
        assert adapter.video_stream_url == "http://192.168.1.50:80/stream/video"

    def test_audio_stream_url(self):
        adapter = WirelessAdapter("mic-001", "192.168.1.51", port=5000)
        assert adapter.audio_stream_url == "http://192.168.1.51:5000/stream/audio"

    def test_has_video_capability(self):
        adapter = WirelessAdapter("cam-003", "10.0.0.4")
        adapter.capabilities = ["camera", "motion"]
        assert adapter.has_video()
        assert not adapter.has_audio()

    def test_has_audio_capability(self):
        adapter = WirelessAdapter("mic-002", "10.0.0.5")
        adapter.capabilities = ["microphone", "noise_detection"]
        assert adapter.has_audio()
        assert not adapter.has_video()

    def test_auth_token_in_request(self):
        adapter = WirelessAdapter("sec-001", "10.0.0.6", auth_token="my-secret-token")
        req = adapter._make_request("http://test.local/status")
        assert req.get_header("Authorization") == "Bearer my-secret-token"

    def test_capture_snapshot_when_disconnected(self):
        adapter = WirelessAdapter("cam-004", "10.0.0.7")
        assert adapter.capture_snapshot() is None


# ── SafetyMonitor ───────────────────────────────────────────────

class TestSafetyMonitor:
    def setup_method(self):
        """Reset safety state before each test."""
        with _lock:
            _state.level = SafetyLevel.NORMAL
            _state.reason = ""
            _state.auto_armed_devices = []
            _state.vision_active = False
            _state.audio_active = False
            _state.night_mode = False
            _state.last_activity_time = time.time()

    def test_default_safety_level(self):
        state = get_safety_state()
        assert state.level == SafetyLevel.NORMAL

    def test_set_safety_level(self):
        set_safety_level(SafetyLevel.ELEVATED, "test elevation")
        state = get_safety_state()
        assert state.level == SafetyLevel.ELEVATED
        assert state.reason == "test elevation"

    def test_safety_keyword_detection_unsafe(self):
        triggered = check_utterance_for_safety("I don't feel safe right now")
        assert triggered
        state = get_safety_state()
        assert state.level in (SafetyLevel.HIGH, SafetyLevel.CRITICAL)

    def test_safety_keyword_detection_connect(self):
        triggered = check_utterance_for_safety("connect all devices please")
        assert triggered
        state = get_safety_state()
        assert state.level == SafetyLevel.ELEVATED

    def test_safety_keyword_detection_arm(self):
        triggered = check_utterance_for_safety("arm security mode now")
        assert triggered

    def test_no_trigger_on_normal_text(self):
        triggered = check_utterance_for_safety("what's the weather today")
        assert not triggered
        state = get_safety_state()
        assert state.level == SafetyLevel.NORMAL

    def test_record_user_activity(self):
        old_time = time.time() - 1000
        with _lock:
            _state.last_activity_time = old_time
        record_user_activity()
        state = get_safety_state()
        assert state.last_activity_time > old_time

    def test_disarm_all(self):
        set_safety_level(SafetyLevel.HIGH, "test")
        with _lock:
            _state.vision_active = True
            _state.audio_active = True
        disarm_all()
        state = get_safety_state()
        assert state.level == SafetyLevel.NORMAL
        assert not state.vision_active
        assert not state.audio_active

    def test_safety_state_is_copy(self):
        """Ensure get_safety_state returns a copy, not a reference."""
        state1 = get_safety_state()
        set_safety_level(SafetyLevel.CRITICAL, "test")
        state2 = get_safety_state()
        assert state1.level == SafetyLevel.NORMAL
        assert state2.level == SafetyLevel.CRITICAL

    def test_safety_level_enum_values(self):
        assert SafetyLevel.NORMAL.value == "normal"
        assert SafetyLevel.ELEVATED.value == "elevated"
        assert SafetyLevel.HIGH.value == "high"
        assert SafetyLevel.CRITICAL.value == "critical"


# ── WirelessConnectSkill ────────────────────────────────────────

class TestWirelessConnectSkill:
    def test_skill_spec(self):
        from app.constants import RiskTier
        from app.skills.builtin.wireless_connect import WirelessConnectSkill
        skill = WirelessConnectSkill()
        assert skill.name == "wireless_connect"
        assert skill.risk_tier == RiskTier.SYSTEM_CONTROL
        assert "action" in skill.args_schema

    def test_disabled_when_bridge_off(self, monkeypatch):
        from app.config import Config
        from app.skills.builtin.wireless_connect import WirelessConnectSkill

        monkeypatch.setattr(Config, "device_bridge_enabled", staticmethod(lambda: False))
        skill = WirelessConnectSkill()
        result = skill.execute({"action": "discover"})
        assert "error" in result
        assert "disabled" in result["error"].lower()

    def test_safety_status_action(self, monkeypatch):
        from app.config import Config
        from app.skills.builtin.wireless_connect import WirelessConnectSkill

        monkeypatch.setattr(Config, "device_bridge_enabled", staticmethod(lambda: True))
        skill = WirelessConnectSkill()
        result = skill.execute({"action": "safety_status"})
        assert "safety_level" in result
        assert result["safety_level"] in ("normal", "elevated", "high", "critical")


# ── Integration: bridge registration with wireless adapter ──────

class TestWirelessBridgeIntegration:
    def test_register_wireless_device(self):
        adapter = WirelessAdapter("wifi-test-001", "10.0.0.100", device_type="camera")
        register_device(adapter)
        devices = list_devices()
        ids = [d["device_id"] for d in devices]
        assert "wifi-test-001" in ids
        # Cleanup
        unregister_device("wifi-test-001")

    def test_wireless_device_capabilities(self):
        adapter = WirelessAdapter("wifi-test-002", "10.0.0.101", device_type="sensor")
        adapter.capabilities = ["temperature", "humidity", "motion"]
        register_device(adapter)
        devices = list_devices()
        dev = next(d for d in devices if d["device_id"] == "wifi-test-002")
        assert "motion" in dev["capabilities"]
        unregister_device("wifi-test-002")
