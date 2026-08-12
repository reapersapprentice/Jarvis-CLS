"""Summarization skill — uses LLM for intelligent summarization with heuristic fallback."""
from app.constants import RiskTier
from app.skills.base import BaseSkill


class SummarizeSkill(BaseSkill):
    name = "summarize"
    description = "Summarize long text into a concise summary using LLM intelligence"
    examples = ["Summarize this", "Short summary of the text", "Give me the key points"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"text": "text to summarize", "style": "optional: brief|detailed|bullets"}
    category = "reasoning"
    output_schema = {"required_keys": ["summary"]}

    def execute(self, args: dict) -> dict:
        text = (args.get("text") or "").strip()
        if not text:
            return {"error": "text required"}
        style = (args.get("style") or "brief").lower()

        # Short text needs no summarization
        if len(text) <= 200:
            return {"summary": text, "length": len(text)}

        # Try LLM-powered summarization
        try:
            from app.llm.selector import get_llm_adapter
            llm = get_llm_adapter()

            style_instruction = {
                "brief": "Provide a 1-2 sentence summary capturing the essential point.",
                "detailed": "Provide a thorough 3-5 sentence summary covering all key points.",
                "bullets": "Provide a bulleted list of the key points (use • for bullets).",
            }.get(style, "Provide a 1-2 sentence summary capturing the essential point.")

            prompt = (
                f"Summarize the following text for the user. {style_instruction}\n\n"
                f"TEXT:\n{text[:8000]}\n\nSUMMARY:"
            )
            summary = llm.generate(prompt, json_mode=False)
            summary = summary.strip().strip('"').strip()
            return {
                "summary": summary,
                "style": style,
                "length": len(summary),
                "original_length": len(text),
                "method": "llm",
            }
        except Exception:
            pass

        # Heuristic fallback: extractive (first N sentences)
        sentences = text.replace("!", ".").replace("?", ".").split(".")
        taken = []
        total = 0
        for s in sentences:
            s = s.strip()
            if not s:
                continue
            if total + len(s) > 500:
                break
            taken.append(s)
            total += len(s)
        summary = ". ".join(taken) + "." if taken else text[:500]
        return {
            "summary": summary,
            "length": len(summary),
            "original_length": len(text),
            "method": "heuristic",
        }
