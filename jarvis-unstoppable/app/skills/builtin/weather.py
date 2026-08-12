"""Weather skill — fetches current weather and forecast via Open-Meteo (free, no key).

Falls back to wttr.in if Open-Meteo is unreachable.
Env vars:
  JARVIS_LATITUDE  — default 40.7128 (NYC)
  JARVIS_LONGITUDE — default -74.0060 (NYC)
  JARVIS_LOCATION_NAME — default "New York"
"""
import logging
import os
from typing import Any

import httpx

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)

WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    85: "Slight snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
}


class WeatherSkill(BaseSkill):
    name = "weather"
    description = "Get current weather conditions and forecast for your location"
    examples = [
        "What's the weather?",
        "Will it rain today?",
        "Weather forecast",
        "Temperature outside?",
        "Do I need an umbrella?",
    ]
    risk_tier = RiskTier.NETWORK
    args_schema = {
        "action": "current|forecast|both",
        "latitude": "optional latitude override",
        "longitude": "optional longitude override",
    }
    category = "perception"
    output_schema = {"required_keys": ["location", "weather"]}
    cacheable = True
    cache_ttl = 300  # 5 minutes
    async_capable = True

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        action = (args.get("action") or "both").lower()
        lat = float(args.get("latitude") or os.environ.get("JARVIS_LATITUDE", "40.7128"))
        lon = float(args.get("longitude") or os.environ.get("JARVIS_LONGITUDE", "-74.0060"))
        location = os.environ.get("JARVIS_LOCATION_NAME", "New York")

        try:
            return self._fetch_open_meteo(action, lat, lon, location)
        except Exception as e:
            logger.warning("Open-Meteo failed: %s — trying wttr.in", e)
            try:
                return self._fetch_wttr(location)
            except Exception as e2:
                return {"error": f"Weather unavailable: {e2}"}

    def _fetch_open_meteo(self, action: str, lat: float, lon: float, location: str) -> dict:
        params: dict[str, Any] = {
            "latitude": lat,
            "longitude": lon,
            "timezone": "auto",
        }
        if action in ("current", "both"):
            params["current"] = "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code"
        if action in ("forecast", "both"):
            params["daily"] = "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            params["forecast_days"] = 3

        with httpx.Client(timeout=10.0) as client:
            r = client.get("https://api.open-meteo.com/v1/forecast", params=params)
            r.raise_for_status()
            data = r.json()

        result: dict[str, Any] = {"location": location}

        if "current" in data:
            c = data["current"]
            code = c.get("weather_code", 0)
            result["weather"] = {
                "temperature_c": c.get("temperature_2m"),
                "temperature_f": round(c.get("temperature_2m", 0) * 9 / 5 + 32, 1),
                "feels_like_c": c.get("apparent_temperature"),
                "humidity_pct": c.get("relative_humidity_2m"),
                "wind_speed_kmh": c.get("wind_speed_10m"),
                "condition": WMO_CODES.get(code, f"Code {code}"),
            }
        else:
            result["weather"] = {}

        if "daily" in data:
            d = data["daily"]
            forecast = []
            for i in range(len(d.get("time", []))):
                code = d["weather_code"][i] if i < len(d.get("weather_code", [])) else 0
                forecast.append({
                    "date": d["time"][i],
                    "high_c": d["temperature_2m_max"][i] if i < len(d.get("temperature_2m_max", [])) else None,
                    "low_c": d["temperature_2m_min"][i] if i < len(d.get("temperature_2m_min", [])) else None,
                    "rain_chance_pct": d["precipitation_probability_max"][i] if i < len(d.get("precipitation_probability_max", [])) else None,
                    "condition": WMO_CODES.get(code, f"Code {code}"),
                })
            result["forecast"] = forecast

        return result

    def _fetch_wttr(self, location: str) -> dict:
        with httpx.Client(timeout=8.0) as client:
            r = client.get(f"https://wttr.in/{location}?format=j1")
            r.raise_for_status()
            data = r.json()

        current = data.get("current_condition", [{}])[0]
        return {
            "location": location,
            "weather": {
                "temperature_c": float(current.get("temp_C", 0)),
                "temperature_f": float(current.get("temp_F", 0)),
                "feels_like_c": float(current.get("FeelsLikeC", 0)),
                "humidity_pct": int(current.get("humidity", 0)),
                "wind_speed_kmh": float(current.get("windspeedKmph", 0)),
                "condition": current.get("weatherDesc", [{}])[0].get("value", "Unknown"),
            },
            "source": "wttr.in",
        }
