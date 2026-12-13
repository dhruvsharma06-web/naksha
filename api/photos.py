"""Presigned S3 upload URLs for site photos.

With ``NAKSHA_PHOTOS_BUCKET`` set, ``POST /projects/{id}/photos`` answers with a presigned S3 PUT
URL for ``projects/<project_id>/photos/<photo_id>``; without it, the API's own stub upload URL.

- Signing happens locally with the task's credentials: no call to S3. The URL can do exactly one
  thing, a PUT of that key, with the signer's rights (the task role may only PutObject under
  ``projects/``). Only the host is signed, so the browser may send any Content-Type.
- It expires after ``UPLOAD_URL_TTL_S`` (15 minutes), or earlier if the task's temporary
  credentials expire first (the SDK renews them at least 10 minutes before they do).
- A presigned PUT cannot cap the size: the photos bucket deletes anything over 10 MB as soon as
  it lands (infra/lambda/photo-guard).
"""

from __future__ import annotations

import os
import re
from functools import cache
from typing import Any

import boto3
from botocore.config import Config

from api.store import UPLOAD_URL_TTL_S

# S3 bucket naming rules (lower-case letters, digits, dots, hyphens; 3-63 characters).
BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
SAFE_ID = re.compile(r"^[a-z]{3}_[0-9a-f]{32}$")


def photos_bucket() -> str | None:
    """The configured photos bucket, or None for the stub. ValueError if it is malformed."""
    name = os.environ.get("NAKSHA_PHOTOS_BUCKET", "").strip()
    if not name:
        return None
    if not BUCKET_NAME.match(name) or ".." in name:
        raise ValueError("NAKSHA_PHOTOS_BUCKET is not a valid bucket name")
    return name


def photo_key(project_id: str, photo_id: str) -> str:
    """Where a photo is stored. Both ids come from the store (``new_id``); checked anyway."""
    if not SAFE_ID.match(project_id) or not SAFE_ID.match(photo_id):
        raise ValueError("photo key ids must be store ids")
    return f"projects/{project_id}/photos/{photo_id}"


@cache
def _s3(region: str) -> Any:
    return boto3.client(
        "s3",
        region_name=region,
        # Regional virtual-hosted URLs (bucket.s3.<region>.amazonaws.com) signed with SigV4.
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )


def presigned_put(bucket: str, key: str) -> str:
    region = os.environ.get("AWS_REGION", "").strip() or "ap-south-1"
    return _s3(region).generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket, "Key": key},
        ExpiresIn=UPLOAD_URL_TTL_S,
        HttpMethod="PUT",
    )
