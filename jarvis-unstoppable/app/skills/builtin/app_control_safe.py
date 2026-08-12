import os
import shutil
import subprocess
import sys
from pathlib import Path

from app.constants import RiskTier
from app.skills.base import BaseSkill

ALLOWLIST_PATHS = [
    "/Applications",
    os.path.expanduser("~/Applications"),
]
ALLOWLIST_BUNDLES = {"com.apple.Calculator", "com.apple.finder", "com.apple.Safari"}

# Linux: a small allowlist of safe GUI apps, each a list of candidate commands
# (the first one that is installed is used).
ALLOWLIST_LINUX = {
    "calculator": [["gnome-calculator"], ["kcalc"], ["xcalc"]],
    "files": [["nautilus"], ["dolphin"], ["xdg-open", os.path.expanduser("~")]],
    "text editor": [["gedit"], ["kate"], ["mousepad"]],
    "terminal": [["x-terminal-emulator"], ["gnome-terminal"], ["konsole"]],
}
# Map the macOS bundle ids the planner may emit onto Linux app keys.
_BUNDLE_TO_LINUX = {"com.apple.calculator": "calculator", "com.apple.finder": "files"}


class AppControlSafeSkill(BaseSkill):
    name = "app_control_safe"
    description = "Open an allowlisted app (macOS: bundle id/path; Linux: name)"
    examples = ["Open Calculator", "Open Safari"]
    risk_tier = RiskTier.SYSTEM_CONTROL
    category = "system"
    args_schema = {"bundle_id": "e.g. com.apple.Calculator", "path": "or path to app"}

    def execute(self, args: dict) -> dict:
        if sys.platform.startswith("linux"):
            return self._execute_linux(args)
        if sys.platform != "darwin":
            return {"error": f"app_control_safe requires macOS or Linux (current platform: {sys.platform})"}
        bundle_id = (args.get("bundle_id") or "").strip()
        path_str = (args.get("path") or "").strip()
        if bundle_id:
            if bundle_id not in ALLOWLIST_BUNDLES:
                return {"error": f"Bundle not in allowlist: {bundle_id}"}
            try:
                subprocess.Popen(["open", "-b", bundle_id], start_new_session=True)
                return {"ok": True, "bundle_id": bundle_id}
            except Exception as e:
                return {"error": str(e)}
        if path_str:
            p = Path(path_str).expanduser().resolve()
            for prefix in ALLOWLIST_PATHS:
                pref = Path(prefix).expanduser().resolve()
                if (p == pref or p.is_relative_to(pref)) and p.suffix == ".app":
                    try:
                        subprocess.Popen(["open", str(p)], start_new_session=True)
                        return {"ok": True, "path": str(p)}
                    except Exception as e:
                        return {"error": str(e)}
            return {"error": "Path not in allowlist or not .app"}
        return {"error": "bundle_id or path required"}

    def _execute_linux(self, args: dict) -> dict:
        name = (args.get("name") or args.get("app") or "").strip().lower()
        if not name:
            name = _BUNDLE_TO_LINUX.get((args.get("bundle_id") or "").strip().lower(), "")
        candidates = ALLOWLIST_LINUX.get(name)
        if not candidates:
            return {"error": f"App not in Linux allowlist: {name or '(none)'}. "
                             f"Allowed: {sorted(ALLOWLIST_LINUX)}"}
        for cmd in candidates:
            if shutil.which(cmd[0]):
                try:
                    subprocess.Popen(cmd, start_new_session=True)
                    return {"ok": True, "app": name}
                except Exception as e:  # pragma: no cover - launch error
                    return {"error": str(e)}
        return {"error": f"No installed launcher found for '{name}'"}
