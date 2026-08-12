"""Vision analysis via Anthropic Vision API with OCR fallback."""
import base64
import hashlib
import logging
from pathlib import Path

from app.config import VISION_CACHE_DIR, Config

logger = logging.getLogger(__name__)

# Cache for analysis results
_ANALYSIS_CACHE_DIR = VISION_CACHE_DIR / "analysis"


def _cache_key(image_path: Path, prompt: str) -> str:
    """Generate a cache key from image content hash + prompt."""
    try:
        img_hash = hashlib.sha256(image_path.read_bytes()).hexdigest()[:16]
        prompt_hash = hashlib.sha256(prompt.encode()).hexdigest()[:8]
        return f"{img_hash}_{prompt_hash}"
    except Exception:
        return ""


def _get_cached(key: str) -> str | None:
    """Return cached analysis result if available."""
    if not key:
        return None
    _ANALYSIS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = _ANALYSIS_CACHE_DIR / f"{key}.txt"
    if cache_file.exists():
        return cache_file.read_text(encoding="utf-8")
    return None


def _set_cache(key: str, result: str) -> None:
    """Cache analysis result."""
    if not key:
        return
    _ANALYSIS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = _ANALYSIS_CACHE_DIR / f"{key}.txt"
    try:
        cache_file.write_text(result, encoding="utf-8")
    except OSError:
        pass


def analyze_image(image_path: Path | str, prompt: str = "Describe what you see in this image.") -> str:
    """Analyze an image using Anthropic Vision API.

    Falls back to OCR if no API key or on failure.
    """
    image_path = Path(image_path)
    if not image_path.exists():
        return f"Image not found: {image_path}"

    # Check cache
    key = _cache_key(image_path, prompt)
    cached = _get_cached(key)
    if cached:
        return cached

    # Try Anthropic Vision API
    api_key = Config.anthropic_api_key()
    if api_key and Config.vision_provider() == "anthropic":
        try:
            result = _analyze_anthropic(image_path, prompt, api_key)
            if result:
                _set_cache(key, result)
                return result
        except Exception as e:
            logger.warning("Anthropic vision analysis failed: %s", e)

    # Fallback to OCR
    try:
        from app.vision.ocr import extract_text
        text = extract_text(image_path)
        if text:
            result = f"[OCR text from image]: {text}"
            _set_cache(key, result)
            return result
    except Exception as e:
        logger.debug("OCR fallback failed: %s", e)

    return "Unable to analyze image: no vision provider available."


def _analyze_anthropic(image_path: Path, prompt: str, api_key: str) -> str | None:
    """Send image to Anthropic Vision API for analysis."""
    try:
        import anthropic

        # Read and encode image
        image_data = base64.standard_b64encode(image_path.read_bytes()).decode("utf-8")

        # Determine media type
        suffix = image_path.suffix.lower()
        media_types = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }
        media_type = media_types.get(suffix, "image/png")

        client = anthropic.Anthropic(api_key=api_key)
        model = Config.anthropic_model()

        response = client.messages.create(
            model=model,
            max_tokens=1024,
            messages=[{
                "role": "user",
                "content": [
                    {  # type: ignore[list-item]
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": image_data,
                        },
                    },
                    {
                        "type": "text",
                        "text": prompt,
                    },
                ],
            }],
        )
        return getattr(response.content[0], "text", "")

    except ImportError:
        logger.debug("anthropic package not available for vision")
        return None
    except Exception as e:
        logger.warning("Anthropic vision call failed: %s", e)
        return None
