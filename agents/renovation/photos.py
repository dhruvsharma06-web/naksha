"""Room photos -> condition notes through a vision model (PRD F9.2).

The notes are the model's reading of a photo, not measurements or an inspection, and every
note says so (``source: model_reading``). The model is called through Bedrock Converse with an
injected client, so tests run without AWS; the model id comes from ``RENOVATION_MODEL_ID``.

Photo shape: ``{"room": room_id, "bucket": str, "key": str}`` (an uploaded file, CR-15).
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

MAX_PHOTOS = 10
MAX_IMAGE_BYTES = 3_750_000  # Bedrock Converse image limit
MAX_NOTES = 8
MAX_NOTE_CHARS = 300
FORMATS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}
CONDITIONS = ("good", "worn", "damaged", "unclear")
DEFAULT_REGION = "ap-south-1"
PROMPT = (
    "This is a photo of the {room_type} of an existing home in India that the owner wants to "
    "renovate. List what you can see of the floor, walls, ceiling, doors, windows and fittings, "
    "and the condition of each: good, worn, damaged or unclear. Say only what the photo shows; "
    "do not guess sizes, causes or costs. Reply with JSON only: "
    '{{"notes": [{{"element": "...", "condition": "good|worn|damaged|unclear", '
    '"note": "..."}}]}} with at most 8 notes.'
)
DISCLAIMER = (
    "Photo notes are a vision model's reading of the photos, not an inspection. Check damp, "
    "cracks and wiring with a qualified person."
)


class PhotoError(ValueError):
    def __init__(self, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def parse_photos(raw: Any, room_ids: set[str]) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PHOTOS:
        raise PhotoError("bad_request", f"photos must be a list of 1 to {MAX_PHOTOS} photos")
    out = []
    for i, p in enumerate(raw):
        where = f"photos[{i}]"
        if not isinstance(p, dict) or p.get("room") not in room_ids:
            raise PhotoError("bad_request", f"{where}.room must be the id of a room in the plan")
        bucket, key = p.get("bucket"), p.get("key")
        if not isinstance(bucket, str) or not bucket or not isinstance(key, str) or not key:
            raise PhotoError("bad_request", f"{where} needs bucket and key")
        if len(key) > 1024 or ".." in key:
            raise PhotoError("bad_request", f"{where}.key is not a valid upload key")
        image_format(key)
        out.append({"room": p["room"], "bucket": bucket, "key": key})
    return out


def image_format(key: str) -> str:
    ext = os.path.splitext(key.lower())[1]
    if ext not in FORMATS:
        raise PhotoError("bad_request", "photos must be .jpg, .jpeg, .png or .webp files")
    return FORMATS[ext]


def read_image(bucket: str, key: str, s3: Any) -> bytes:
    """The photo's bytes from S3, refusing files over the model's image limit."""
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        if int(head.get("ContentLength", 0)) > MAX_IMAGE_BYTES:
            raise PhotoError("too_large", "a photo is larger than 3.75 MB")
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read(MAX_IMAGE_BYTES + 1)
    except PhotoError:
        raise
    except Exception as exc:
        raise PhotoError(
            "photo_unavailable", f"could not read the photo ({type(exc).__name__})", True
        ) from exc
    if len(body) > MAX_IMAGE_BYTES:
        raise PhotoError("too_large", "a photo is larger than 3.75 MB")
    if not body:
        raise PhotoError("bad_request", "a photo is empty")
    return body


def parse_notes(text: str) -> list[dict[str, str]]:
    """The model's JSON reply as checked notes; anything else is an error, not a guess."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        data = None
    raw = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise PhotoError("model_bad_reply", "the photo model did not reply in the expected shape")
    notes = []
    for n in raw[:MAX_NOTES]:
        if not isinstance(n, dict):
            continue
        element, condition, note = n.get("element"), n.get("condition"), n.get("note")
        if not isinstance(element, str) or not isinstance(note, str) or not note.strip():
            continue
        notes.append(
            {
                "element": element.strip()[:60],
                "condition": condition if condition in CONDITIONS else "unclear",
                "note": note.strip()[:MAX_NOTE_CHARS],
                "source": "model_reading",
            }
        )
    return notes


def describe_photo(image: bytes, fmt: str, room_type: str, model_id: str, client: Any) -> dict:
    """One Converse call with the photo. Returns ``{notes, usage}``."""
    try:
        response = client.converse(
            modelId=model_id,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": fmt, "source": {"bytes": image}}},
                        {"text": PROMPT.format(room_type=room_type.replace("_", " "))},
                    ],
                }
            ],
            inferenceConfig={"maxTokens": 800},
        )
    except Exception as exc:
        raise PhotoError(
            "model_unavailable", f"the photo model could not answer ({type(exc).__name__})", True
        ) from exc
    content = response.get("output", {}).get("message", {}).get("content", [])
    text = "".join(c.get("text", "") for c in content if isinstance(c, dict))
    usage = response.get("usage", {})
    return {
        "notes": parse_notes(text),
        "usage": {
            "input_tokens": usage.get("inputTokens", 0),
            "output_tokens": usage.get("outputTokens", 0),
        },
    }


def make_photo_reader(s3: Any = None, bedrock: Any = None) -> Any:
    """``read(photo, room_type) -> {notes, usage, model_id}`` for the live agent."""
    model_id = os.environ.get("RENOVATION_MODEL_ID", "").strip()
    if not model_id:
        raise PhotoError("model_not_configured", "RENOVATION_MODEL_ID is not set")
    if s3 is None or bedrock is None:
        import boto3

        region = os.environ.get("AWS_REGION", DEFAULT_REGION)
        s3 = s3 or boto3.client("s3", region_name=region)
        bedrock = bedrock or boto3.client("bedrock-runtime", region_name=region)

    def read(photo: dict[str, str], room_type: str) -> dict[str, Any]:
        fmt = image_format(photo["key"])
        image = read_image(photo["bucket"], photo["key"], s3)
        return {**describe_photo(image, fmt, room_type, model_id, bedrock), "model_id": model_id}

    return read
