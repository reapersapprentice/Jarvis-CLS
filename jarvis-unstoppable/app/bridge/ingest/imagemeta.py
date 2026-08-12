"""Extract capture-relevant metadata from photo blobs (dimensions, capture time,
GPS) using Pillow's EXIF reader. No network, no heavy models. Every field is
best-effort and None when absent or unparseable; nothing is fabricated.

EXIF timestamps carry no timezone unless an explicit offset tag is present, so
`taken_ts` (epoch) is computed only when the offset is known — otherwise the raw
`taken_at` string is preserved and `taken_ts` stays None rather than guessing.
"""
from __future__ import annotations

import calendar
import io
import logging
import time
from typing import Any

logger = logging.getLogger(__name__)

# EXIF tag numbers (stable across Pillow versions).
_DATETIME = 306            # top-level DateTime
_DATETIME_ORIGINAL = 36867  # Exif IFD
_OFFSET_ORIGINAL = 36881    # Exif IFD, e.g. "+02:00"
_GPS_LAT_REF = 1
_GPS_LAT = 2
_GPS_LON_REF = 3
_GPS_LON = 4


def _dms_to_deg(dms: Any, ref: Any) -> float | None:
    try:
        d, m, s = (float(x) for x in dms)
    except (TypeError, ValueError):
        return None
    val = d + m / 60.0 + s / 3600.0
    if str(ref).strip().upper() in ("S", "W"):
        val = -val
    if not (-180.0 <= val <= 180.0):
        return None
    return round(val, 7)


def _parse_epoch(dt: Any, offset: Any) -> float | None:
    """EXIF datetime -> epoch, only when a UTC offset is known (else ambiguous)."""
    if not dt or not offset:
        return None
    try:
        t = time.strptime(str(dt).strip(), "%Y:%m:%d %H:%M:%S")
    except (ValueError, TypeError):
        return None
    off = str(offset).strip()
    try:
        sign = 1 if off[0] == "+" else -1 if off[0] == "-" else 0
        if sign == 0:
            return None
        hh, mm = int(off[1:3]), int(off[4:6])
    except (ValueError, IndexError):
        return None
    return float(calendar.timegm(t) - sign * (hh * 3600 + mm * 60))


def extract_image_meta(data: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {
        "width": None, "height": None, "format": None,
        "taken_at": None, "taken_ts": None, "lat": None, "lon": None,
    }
    try:
        from PIL import ExifTags, Image
    except Exception:  # Pillow absent -> no metadata, not an error
        return out
    try:
        with Image.open(io.BytesIO(data)) as im:
            out["width"], out["height"], out["format"] = im.width, im.height, im.format
            exif = im.getexif()
    except Exception as e:  # unreadable/not an image
        logger.debug("image meta: cannot open (%s)", e)
        return out
    if not exif:
        return out

    try:
        exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
    except Exception:
        exif_ifd = {}
    try:
        gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:
        gps_ifd = {}

    dt = exif_ifd.get(_DATETIME_ORIGINAL) or exif.get(_DATETIME)
    if dt:
        out["taken_at"] = str(dt).strip()
        out["taken_ts"] = _parse_epoch(dt, exif_ifd.get(_OFFSET_ORIGINAL))

    if gps_ifd:
        lat = _dms_to_deg(gps_ifd.get(_GPS_LAT), gps_ifd.get(_GPS_LAT_REF))
        lon = _dms_to_deg(gps_ifd.get(_GPS_LON), gps_ifd.get(_GPS_LON_REF))
        if lat is not None and lon is not None:
            out["lat"], out["lon"] = lat, lon
    return out


def describe_image_meta(meta: dict[str, Any]) -> str | None:
    """One-line human/searchable description from extracted metadata, or None if
    nothing useful was found."""
    parts: list[str] = []
    if meta.get("taken_at"):
        parts.append(f"taken {meta['taken_at']}")
    if meta.get("lat") is not None and meta.get("lon") is not None:
        parts.append(f"at {meta['lat']}, {meta['lon']}")
    dims = ""
    if meta.get("width") and meta.get("height"):
        fmt = f" {meta['format']}" if meta.get("format") else ""
        dims = f"{meta['width']}x{meta['height']}{fmt}"
    if not parts and not dims:
        return None
    head = "Photo " + " ".join(parts) if parts else "Photo"
    return f"{head} ({dims})".replace(" ()", "") if dims else head
