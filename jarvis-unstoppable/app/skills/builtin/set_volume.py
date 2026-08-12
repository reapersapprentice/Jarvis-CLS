import shutil
import subprocess
import sys

from app.constants import RiskTier
from app.skills.base import BaseSkill


def _set_volume_linux(level: int) -> None:
    """Set the default output volume on Linux (PipeWire/PulseAudio/ALSA)."""
    if shutil.which("pactl"):
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"],
                       capture_output=True, timeout=5)
    elif shutil.which("wpctl"):
        subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level / 100}"],
                       capture_output=True, timeout=5)
    elif shutil.which("amixer"):
        subprocess.run(["amixer", "-q", "set", "Master", f"{level}%"],
                       capture_output=True, timeout=5)
    else:
        raise RuntimeError("no volume control found (install pulseaudio-utils or alsa-utils)")


class SetVolumeSkill(BaseSkill):
    name = "set_volume"
    description = "Set system volume (0-100, system control gated)"
    examples = ["Set volume to 50", "Volume 80"]
    risk_tier = RiskTier.SYSTEM_CONTROL
    args_schema = {"level": "0-100"}
    category = "system"
    output_schema = {"required_keys": ["ok", "level"]}

    def execute(self, args: dict) -> dict:
        try:
            level = int(args.get("level", 0))
        except (TypeError, ValueError):
            return {"error": "level must be 0-100"}
        if not 0 <= level <= 100:
            return {"error": "level must be 0-100"}
        try:
            if sys.platform == "darwin":
                subprocess.run(
                    ["osascript", "-e", f"set volume output volume {level}"],
                    capture_output=True,
                    timeout=5,
                )
            elif sys.platform.startswith("linux"):
                _set_volume_linux(level)
            else:
                subprocess.run(
                    ["powershell", "-c", f"(New-Object -ComObject WScript.Shell).Volume = {level / 100}"],
                    capture_output=True,
                    timeout=5,
                )
            return {"ok": True, "level": level}
        except Exception as e:
            return {"error": str(e)}
