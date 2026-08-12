from collections.abc import Callable

from app.constants import RiskTier
from app.skills.base import BaseSkill

RATIOS: dict[tuple[str, str], float | Callable[[float], float]] = {
    ("m", "ft"): 3.28084,
    ("ft", "m"): 1 / 3.28084,
    ("km", "mi"): 0.621371,
    ("mi", "km"): 1 / 0.621371,
    ("kg", "lb"): 2.20462,
    ("lb", "kg"): 1 / 2.20462,
    ("c", "f"): lambda x: x * 9 / 5 + 32,
    ("f", "c"): lambda x: (x - 32) * 5 / 9,
}


class UnitConvertSkill(BaseSkill):
    name = "unit_convert"
    description = "Convert between units: m/ft, km/mi, kg/lb, celsius/fahrenheit"
    examples = ["Convert 5 km to miles", "100 celsius to fahrenheit"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"value": "number", "from_unit": "e.g. km", "to_unit": "e.g. mi"}
    category = "reasoning"
    output_schema = {"required_keys": ["value", "from_unit", "to_unit", "result"]}
    cacheable = True
    cache_ttl = 60

    def execute(self, args: dict) -> dict:
        try:
            value = float(args.get("value", 0))
        except (TypeError, ValueError):
            return {"error": "value must be a number"}
        from_u = (args.get("from_unit") or "").strip().lower()
        to_u = (args.get("to_unit") or "").strip().lower()
        if not from_u or not to_u:
            return {"error": "from_unit and to_unit required"}
        key = (from_u, to_u)
        if key in RATIOS:
            r = RATIOS[key]
            result = r(value) if callable(r) else value * r
            return {"value": value, "from_unit": from_u, "to_unit": to_u, "result": result}
        return {"error": f"Unsupported conversion {from_u} to {to_u}"}
