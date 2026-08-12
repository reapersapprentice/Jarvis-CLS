"""Linux platform support for the system-control and screen-capture skills."""
import sys
import types

from app.skills.builtin.app_control_safe import AppControlSafeSkill
from app.skills.builtin.set_volume import SetVolumeSkill


def test_set_volume_linux_uses_pactl(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "linux")
    import app.skills.builtin.set_volume as sv
    monkeypatch.setattr(sv.shutil, "which", lambda x: "/usr/bin/pactl" if x == "pactl" else None)
    monkeypatch.setattr(
        sv.subprocess, "run",
        lambda *a, **k: calls.append(a[0]) or types.SimpleNamespace(returncode=0),
    )
    out = SetVolumeSkill().execute({"level": 42})
    assert out == {"ok": True, "level": 42}
    assert any("pactl" in c[0] for c in calls)
    assert any("42%" in " ".join(c) for c in calls)


def test_app_control_linux_allowlist(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    import app.skills.builtin.app_control_safe as ac
    monkeypatch.setattr(ac.shutil, "which", lambda x: f"/usr/bin/{x}" if x == "gnome-calculator" else None)
    started = []
    monkeypatch.setattr(ac.subprocess, "Popen", lambda cmd, **k: started.append(cmd))

    ok = AppControlSafeSkill().execute({"name": "calculator"})
    assert ok == {"ok": True, "app": "calculator"}
    assert started and started[0][0] == "gnome-calculator"

    bad = AppControlSafeSkill().execute({"name": "rm-everything"})
    assert "not in Linux allowlist" in bad["error"]

    # a macOS bundle id the planner might emit maps onto the Linux app
    mapped = AppControlSafeSkill().execute({"bundle_id": "com.apple.Calculator"})
    assert mapped.get("ok") is True


def test_capture_screen_uses_linux_tool(monkeypatch, tmp_path):
    import app.vision.capture as cap
    monkeypatch.setattr(cap, "_IS_LINUX", True)
    monkeypatch.setattr(cap, "VISION_CACHE_DIR", tmp_path)
    monkeypatch.setattr(cap.shutil, "which", lambda x: "/usr/bin/grim" if x == "grim" else None)

    def fake_run(cmd, **k):
        if cmd and cmd[0] == "grim":  # the chosen Linux tool "captures" the file
            open(cmd[-1], "wb").write(b"\x89PNG\r\n")
            return types.SimpleNamespace(returncode=0)
        return types.SimpleNamespace(returncode=1)  # macOS screencapture "fails"

    monkeypatch.setattr(cap.subprocess, "run", fake_run)
    p = cap.capture_screen()
    assert p is not None and p.exists()
