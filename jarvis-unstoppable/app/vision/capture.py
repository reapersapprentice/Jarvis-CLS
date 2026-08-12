"""Screen capture: full screen, window, region.

macOS uses ``screencapture``; Linux uses whichever of grim/scrot/gnome-screenshot/
spectacle/ImageMagick is installed; Pillow ``ImageGrab`` is the final fallback.
"""
import logging
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from app.config import VISION_CACHE_DIR

logger = logging.getLogger(__name__)

# An application name is interpolated into an AppleScript string literal. Restrict
# it to a safe charset so a quote/backslash/newline cannot break out of the string
# and inject `do shell script` (arbitrary command execution via osascript).
_SAFE_APP_NAME = re.compile(r"^[A-Za-z0-9 ._-]{1,64}$")

_IS_LINUX = sys.platform.startswith("linux")


def _ensure_cache() -> Path:
    VISION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return VISION_CACHE_DIR


def _run(cmd: list[str]) -> bool:
    """Run a capture command, returning True on a clean exit."""
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=5)
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def _linux_full(path: Path) -> Path | None:
    """Full-screen grab on Linux via the first available tool."""
    candidates = [
        ["grim"],                       # Wayland
        ["scrot", "-o"],                # X11
        ["gnome-screenshot", "-f"],     # GNOME
        ["spectacle", "-b", "-n", "-o"],  # KDE
        ["import", "-window", "root"],  # ImageMagick (X11)
    ]
    for base in candidates:
        if shutil.which(base[0]) and _run(base + [str(path)]) and path.exists():
            return path
    return None


def _linux_region(path: Path, x: int, y: int, w: int, h: int) -> Path | None:
    tries = []
    if shutil.which("grim"):
        tries.append(["grim", "-g", f"{x},{y} {w}x{h}", str(path)])
    if shutil.which("import"):
        tries.append(["import", "-window", "root", "-crop", f"{w}x{h}+{x}+{y}", str(path)])
    if shutil.which("scrot"):
        tries.append(["scrot", "-a", f"{x},{y},{w},{h}", "-o", str(path)])
    for cmd in tries:
        if _run(cmd) and path.exists():
            return path
    return None


def _linux_window(path: Path, app_name: str) -> Path | None:
    """Best-effort: capture the window matching app_name, else the active one."""
    if not (shutil.which("xdotool") and shutil.which("import")):
        return None
    wid = None
    try:
        if app_name:
            r = subprocess.run(["xdotool", "search", "--name", app_name],
                               capture_output=True, text=True, timeout=5)
            wid = next(iter(r.stdout.split()), None)
        if not wid:
            r = subprocess.run(["xdotool", "getactivewindow"],
                               capture_output=True, text=True, timeout=5)
            wid = r.stdout.strip() or None
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        wid = None
    if wid and _run(["import", "-window", wid, str(path)]) and path.exists():
        return path
    return None


def capture_screen() -> Path | None:
    """Capture the full screen. Returns path to PNG file."""
    cache = _ensure_cache()
    ts = int(time.time() * 1000)
    path = cache / f"screen_{ts}.png"

    # macOS: screencapture (silent, no shadow). Missing on Linux -> falls through.
    if _run(["screencapture", "-x", "-C", str(path)]) and path.exists():
        return path

    # Linux native tools
    if _IS_LINUX:
        p = _linux_full(path)
        if p:
            return p

    # Fallback: Pillow ImageGrab (Windows/macOS; Linux needs X11 + Pillow >= 9.2)
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        img.save(str(path))
        if path.exists():
            return path
    except ImportError:
        logger.debug("Pillow ImageGrab not available")
    except Exception as e:
        logger.warning("ImageGrab failed: %s", e)

    return None


def capture_window(app_name: str) -> Path | None:
    """Capture a specific window by app name (macOS/Linux; full-screen fallback)."""
    if not app_name or not _SAFE_APP_NAME.match(app_name):
        # Unsafe/empty app name: never interpolate it into AppleScript.
        logger.debug("capture_window: unsafe app name, falling back to full screen")
        return capture_screen()
    cache = _ensure_cache()
    ts = int(time.time() * 1000)
    path = cache / f"window_{ts}.png"

    if _IS_LINUX:
        p = _linux_window(path, app_name)
        return p or capture_screen()

    try:
        # macOS: get window ID via AppleScript, then screencapture -l
        script = f'''
        tell application "System Events"
            set wid to id of first window of (first process whose name is "{app_name}")
        end tell
        return wid
        '''
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            wid = result.stdout.strip()
            subprocess.run(
                ["screencapture", "-x", "-l", wid, str(path)],
                capture_output=True, timeout=5,
            )
            if path.exists():
                return path
    except Exception as e:
        logger.debug("Window capture failed: %s", e)

    # Fallback to full screen
    return capture_screen()


def capture_region(x: int, y: int, w: int, h: int) -> Path | None:
    """Capture a specific screen region."""
    cache = _ensure_cache()
    ts = int(time.time() * 1000)
    path = cache / f"region_{ts}.png"

    # macOS
    if _run(["screencapture", "-x", "-R", f"{x},{y},{w},{h}", str(path)]) and path.exists():
        return path

    # Linux native tools
    if _IS_LINUX:
        p = _linux_region(path, x, y, w, h)
        if p:
            return p

    # Fallback: Pillow with crop
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        img.save(str(path))
        if path.exists():
            return path
    except Exception as e:
        logger.debug("Region capture failed: %s", e)

    return None
