"""One repair pass for invalid JSON using json_repair."""

try:
    from json_repair import repair_json
except ImportError:
    def repair_json(s: str) -> str:  # type: ignore[no-redef]
        return s


def repair_json_once(text: str) -> str:
    return repair_json(text)
