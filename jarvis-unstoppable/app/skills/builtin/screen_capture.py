"""Screen capture and vision analysis skill."""
from app.config import Config
from app.constants import RiskTier
from app.skills.base import BaseSkill


class ScreenCaptureSkill(BaseSkill):
    name = "screen_capture"
    description = "Capture screen, analyze with vision, or extract text via OCR"
    examples = [
        "What's on my screen?",
        "Take a screenshot",
        "Read the text on screen",
        "Analyze what I'm looking at",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {
        "action": "capture|analyze|ocr|describe",
        "prompt": "optional analysis prompt",
        "app_name": "optional app name for window capture",
    }
    category = "perception"
    async_capable = True

    def execute(self, args: dict) -> dict:
        action = (args.get("action") or "describe").lower()

        if not Config.vision_enabled():
            return {"error": "Vision is disabled. Set JARVIS_VISION_ENABLED=true to enable."}

        if action == "capture":
            return self._capture(args)
        elif action == "analyze":
            return self._analyze(args)
        elif action == "ocr":
            return self._ocr(args)
        elif action == "describe":
            return self._analyze(args)
        else:
            return {"error": "action must be capture|analyze|ocr|describe"}

    def _capture(self, args: dict) -> dict:
        from app.vision.capture import capture_screen, capture_window
        app_name = (args.get("app_name") or "").strip()
        if app_name:
            path = capture_window(app_name)
        else:
            path = capture_screen()
        if path:
            return {"ok": True, "path": str(path)}
        return {"error": "Screen capture failed"}

    def _analyze(self, args: dict) -> dict:
        from app.vision.analyzer import analyze_image
        from app.vision.capture import capture_screen
        path = capture_screen()
        if not path:
            return {"error": "Screen capture failed"}
        prompt = args.get("prompt") or "Describe what you see on this screen. Focus on the main content, any errors, and notable UI elements."
        result = analyze_image(path, prompt)
        return {"ok": True, "path": str(path), "analysis": result}

    def _ocr(self, args: dict) -> dict:
        from app.vision.capture import capture_screen
        from app.vision.ocr import extract_text
        path = capture_screen()
        if not path:
            return {"error": "Screen capture failed"}
        text = extract_text(path)
        return {"ok": True, "path": str(path), "text": text or "(no text extracted)"}
