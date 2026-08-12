"""Pydantic request/response models for the capture ingest API.

String fields are length-capped so a single request cannot store unbounded data
into the DB/JSONL/notes. This bounds *persisted* size; a global request-body byte
limit is enforced separately (Content-Length guard on the JSON routes, and the
streaming cap on multipart uploads)."""
from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, Field

MAX_TEXT = 100_000       # a note/transcript body (~100 KB)
MAX_LABEL = 512
MAX_ID = 128
MAX_KEY = 256
MAX_TAG = 128
MAX_TAGS = 64

_Tag = Annotated[str, Field(max_length=MAX_TAG)]


class NoteCapture(BaseModel):
    device_id: str = Field(max_length=MAX_ID)
    device_type: str = Field(default="unknown", max_length=MAX_ID)
    text: str = Field(max_length=MAX_TEXT)
    ts: float | None = None
    tags: list[_Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    idempotency_key: str | None = Field(default=None, max_length=MAX_KEY)


class LocationCapture(BaseModel):
    device_id: str = Field(max_length=MAX_ID)
    device_type: str = Field(default="unknown", max_length=MAX_ID)
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    accuracy_m: float | None = Field(default=None, ge=0.0)
    label: str | None = Field(default=None, max_length=MAX_LABEL)
    ts: float | None = None
    idempotency_key: str | None = Field(default=None, max_length=MAX_KEY)


class BatchItem(BaseModel):
    type: str = Field(max_length=32)  # note | location
    payload: dict[str, Any] = Field(default_factory=dict)


class BatchRequest(BaseModel):
    device_id: str = Field(max_length=MAX_ID)
    device_type: str = Field(default="unknown", max_length=MAX_ID)
    items: list[BatchItem] = Field(default_factory=list)


class CaptureResponse(BaseModel):
    id: str
    type: str
    status: str
    duplicate: bool = False
