"""Local OCR via pytesseract (fallback when vision API unavailable)."""
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_tesseract_checked: bool | None = None


def _tesseract_available() -> bool:
    """Check if pytesseract and tesseract binary are available."""
    global _tesseract_checked
    if _tesseract_checked is not None:
        return _tesseract_checked
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        _tesseract_checked = True
    except Exception:
        _tesseract_checked = False
    return _tesseract_checked


def extract_text(image_path: Path | str) -> str:
    """Extract text from an image using OCR."""
    image_path = Path(image_path)
    if not image_path.exists():
        return ""

    if _tesseract_available():
        try:
            import pytesseract
            from PIL import Image
            img = Image.open(str(image_path))
            text = pytesseract.image_to_string(img)
            return text.strip()
        except Exception as e:
            logger.warning("pytesseract OCR failed: %s", e)

    # Minimal fallback: just note that OCR is unavailable
    logger.debug("No OCR engine available (install pytesseract + tesseract)")
    return ""
