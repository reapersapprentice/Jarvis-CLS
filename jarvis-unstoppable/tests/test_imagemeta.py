"""Tests for photo EXIF extraction (Pillow, no network/models)."""
import io

from PIL import ExifTags, Image

from app.bridge.ingest.imagemeta import (
    describe_image_meta,
    extract_image_meta,
)


def _jpeg(width=1920, height=1080, dt=None, offset=None, gps=None):
    exif = Image.Exif()
    if dt:
        sub = {ExifTags.Base.DateTimeOriginal: dt}
        if offset:
            sub[ExifTags.Base.OffsetTimeOriginal] = offset
        exif[ExifTags.IFD.Exif] = sub
    if gps:
        exif[ExifTags.IFD.GPSInfo] = gps
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_extract_full_exif():
    gps = {1: "N", 2: (40.0, 42.0, 46.08), 3: "W", 4: (74.0, 0.0, 21.6)}
    m = extract_image_meta(_jpeg(dt="2024:06:01 13:45:30", offset="+00:00", gps=gps))
    assert m["width"] == 1920 and m["height"] == 1080 and m["format"] == "JPEG"
    assert m["taken_at"] == "2024:06:01 13:45:30"
    assert m["taken_ts"] == 1717249530.0  # UTC epoch for the given +00:00 offset
    assert m["lat"] == 40.7128 and m["lon"] == -74.006


def test_south_east_signs():
    gps = {1: "S", 2: (33.0, 51.0, 0.0), 3: "E", 4: (151.0, 12.0, 0.0)}  # Sydney-ish
    m = extract_image_meta(_jpeg(gps=gps))
    assert m["lat"] < 0 and m["lon"] > 0  # S -> negative lat, E -> positive lon


def test_taken_ts_none_without_offset():
    # Datetime present but no timezone offset: preserve string, refuse to guess epoch.
    m = extract_image_meta(_jpeg(dt="2024:06:01 13:45:30"))
    assert m["taken_at"] == "2024:06:01 13:45:30" and m["taken_ts"] is None


def test_out_of_range_gps_rejected():
    gps = {1: "N", 2: (200.0, 0.0, 0.0), 3: "E", 4: (10.0, 0.0, 0.0)}  # 200 deg invalid
    m = extract_image_meta(_jpeg(gps=gps))
    assert m["lat"] is None and m["lon"] is None


def test_no_exif_dims_only():
    buf = io.BytesIO()
    Image.new("RGB", (8, 6), "blue").save(buf, "PNG")
    m = extract_image_meta(buf.getvalue())
    assert m["width"] == 8 and m["height"] == 6 and m["format"] == "PNG"
    assert m["taken_at"] is None and m["lat"] is None


def test_garbage_bytes_all_none():
    m = extract_image_meta(b"this is not an image")
    assert all(v is None for v in m.values())  # no exception, nothing invented


def test_describe_full():
    meta = {"width": 1920, "height": 1080, "format": "JPEG",
            "taken_at": "2024:06:01 13:45:30", "taken_ts": 1.0, "lat": 40.7128, "lon": -74.006}
    d = describe_image_meta(meta)
    assert "40.7128" in d and "-74.006" in d and "1920x1080 JPEG" in d


def test_describe_dims_only():
    meta = {"width": 8, "height": 6, "format": "PNG",
            "taken_at": None, "taken_ts": None, "lat": None, "lon": None}
    assert describe_image_meta(meta) == "Photo (8x6 PNG)"


def test_describe_none_when_empty():
    meta = {"width": None, "height": None, "format": None,
            "taken_at": None, "taken_ts": None, "lat": None, "lon": None}
    assert describe_image_meta(meta) is None
