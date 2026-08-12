"""Translate text using the active LLM adapter (no googletrans dependency)."""
import logging

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)

LANG_NAMES = {
    "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
    "pt": "Portuguese", "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
    "ru": "Russian", "ar": "Arabic", "hi": "Hindi", "nl": "Dutch",
    "sv": "Swedish", "pl": "Polish", "tr": "Turkish", "vi": "Vietnamese",
    "th": "Thai", "uk": "Ukrainian", "cs": "Czech", "ro": "Romanian",
}


class TranslateSkill(BaseSkill):
    name = "translate"
    description = "Translate text to another language using the LLM"
    examples = ["Translate hello to Spanish", "Translate 'good morning' to French"]
    risk_tier = RiskTier.READ_ONLY
    category = "reasoning"
    args_schema = {"text": "text to translate", "target_lang": "e.g. es, fr, de"}
    output_schema = {"required_keys": ["original", "translated", "target_lang"]}

    def execute(self, args: dict) -> dict:
        text = (args.get("text") or "").strip()
        target = (args.get("target_lang") or "en").strip().lower()
        if not text:
            return {"error": "text required", "original": "", "translated": "", "target_lang": target}
        if target == "en":
            return {"original": text, "translated": text, "target_lang": target}

        lang_name = LANG_NAMES.get(target, target)

        try:
            from app.llm.selector import get_llm_adapter
            llm = get_llm_adapter()
            prompt = (
                f"Translate the following text to {lang_name}. "
                f"Return ONLY the translated text, nothing else.\n\n"
                f"Text: {text}"
            )
            translated = llm.generate(prompt, json_mode=False, system="You are a precise translator. Output only the translation.")
            translated = translated.strip().strip('"').strip("'")
            return {"original": text, "translated": translated, "target_lang": target}
        except Exception as e:
            logger.warning("LLM translation failed: %s — returning original", e)
            return {
                "original": text,
                "translated": text,
                "target_lang": target,
                "note": f"Translation unavailable: {e}",
            }
