"""PII redaction — scrub sensitive data before cloud transmission."""
import re
from typing import Any

# Patterns for common PII types
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("PHONE_US", re.compile(r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
    ("IP_ADDRESS", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("API_KEY", re.compile(
        r"\b(?:sk-[A-Za-z0-9]{20,}|"         # OpenAI-style
        r"ghp_[A-Za-z0-9]{36}|"               # GitHub PAT
        r"AKIA[A-Z0-9]{16}|"                  # AWS access key
        r"xox[bpas]-[A-Za-z0-9-]+)\b"         # Slack tokens
    )),
    # Phase 7 additions
    ("DOB", re.compile(r"\b(?:0[1-9]|1[0-2])/(?:0[1-9]|[12]\d|3[01])/(?:19|20)\d{2}\b")),
    ("PASSPORT", re.compile(r"\b[A-Z]\d{8}\b")),  # US passport format
    ("MAC_ADDRESS", re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")),
    ("BITCOIN", re.compile(r"\b[13][a-km-zA-HJ-NP-Z1-9]{25,34}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:RSA |EC |DSA )?PRIVATE KEY-----")),
]

# Path patterns that may contain secrets
_PATH_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?:^|/)\.env\b"),
    re.compile(r"(?:^|/)\.ssh/"),
    re.compile(r"(?:^|/)\.aws/credentials\b"),
    re.compile(r"(?:^|/)id_rsa\b"),
    re.compile(r"(?:^|/)\.gnupg/"),
    re.compile(r"(?:^|/)\.kube/config\b"),
]


def redact_pii(text: str, replacement: str = "[REDACTED]") -> str:
    """Redact known PII patterns from text.

    Returns the text with PII replaced by [REDACTED-TYPE] markers.
    """
    result = text
    for label, pattern in _PII_PATTERNS:
        result = pattern.sub(f"[REDACTED-{label}]", result)
    return result


def redact_for_cloud(data: dict[str, Any]) -> dict[str, Any]:
    """Redact PII from a dictionary destined for cloud API calls.

    Deep-walks the dict, redacting string values. Non-string values
    are passed through unchanged. Returns a new dict (does not mutate).
    """
    return _walk_redact(data)


def _walk_redact(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_pii(obj)
    elif isinstance(obj, dict):
        return {k: _walk_redact(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_walk_redact(item) for item in obj]
    elif isinstance(obj, tuple):
        return tuple(_walk_redact(item) for item in obj)
    return obj


def contains_sensitive_path(text: str) -> bool:
    """Check if text references sensitive file paths."""
    for pattern in _PATH_PATTERNS:
        if pattern.search(text):
            return True
    return False


def classify_pii(text: str) -> list[dict[str, Any]]:
    """Identify PII in text without redacting. Returns list of findings."""
    findings = []
    for label, pattern in _PII_PATTERNS:
        for match in pattern.finditer(text):
            findings.append({
                "type": label,
                "start": match.start(),
                "end": match.end(),
                "length": match.end() - match.start(),
            })
    return findings
