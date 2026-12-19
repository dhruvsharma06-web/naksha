"""Read a vendor's quote document with Amazon Textract (PRD F5.3).

The quote file sits in S3 (the upload and bucket are set up by the integration side). Images
(PNG, JPEG, TIFF) are read with the synchronous ``analyze_document`` call. PDFs, which may have
several pages, go through ``start_document_analysis`` and ``get_document_analysis``; the second
call is paged with ``NextToken`` and the pages are merged before the tables are read.

Tables become quote lines through ``quotes.lines_from_textract``, the same parser the rest of the
cost agent uses, so a document quote is checked exactly like a typed one.

The boto3 client is passed in. Tests use a fake client with hand-made responses; no test calls
AWS. ``read_quote_document`` waits for a PDF job by polling with an injected ``sleep``; in the
deployed pipeline a Step Functions wait state can call ``start_quote_job`` and
``collect_quote_job`` instead.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any

from agents.cost.quotes import lines_from_textract

IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".tif", ".tiff")
PDF_TYPES = (".pdf",)
MAX_KEY_CHARS = 1024
MAX_PAGES = 50  # a quote longer than this is not a quote this tool should read
POLL_SECONDS = 2.0
MAX_WAIT_SECONDS = 120.0
DEFAULT_REGION = "ap-south-1"

# Codes that pass if retried; access, validation and bad documents need a fix instead.
_RETRYABLE = {
    "ThrottlingException",
    "ProvisionedThroughputExceededException",
    "InternalServerError",
    "LimitExceededException",
    "ServiceUnavailableException",
}


class QuoteReadError(RuntimeError):
    """The document could not be read into quote lines."""

    def __init__(self, code: str, message: str, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def _aws_error(exc: Exception, what: str) -> QuoteReadError:
    code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
    return QuoteReadError(code, f"Textract could not {what} ({code})", code in _RETRYABLE)


def check_location(bucket: Any, key: Any) -> str:
    """Validate the S3 location and return the document kind: "image" or "pdf"."""
    if not isinstance(bucket, str) or not bucket.strip() or len(bucket) > 63:
        raise QuoteReadError(
            "bad_document", "the quote's bucket name is missing or too long", False
        )
    if not isinstance(key, str) or not key.strip() or len(key) > MAX_KEY_CHARS:
        raise QuoteReadError("bad_document", "the quote's file key is missing or too long", False)
    lower = key.lower()
    if lower.endswith(IMAGE_TYPES):
        return "image"
    if lower.endswith(PDF_TYPES):
        return "pdf"
    raise QuoteReadError("bad_document", "the quote must be a PDF, PNG, JPEG or TIFF file", False)


def _s3(bucket: str, key: str) -> dict[str, Any]:
    return {"S3Object": {"Bucket": bucket, "Name": key}}


def analyze_image(bucket: str, key: str, client: Any) -> dict[str, Any]:
    """One-page document: the synchronous call."""
    try:
        return client.analyze_document(Document=_s3(bucket, key), FeatureTypes=["TABLES"])
    except Exception as exc:
        raise _aws_error(exc, "read the quote image") from exc


def start_quote_job(bucket: str, key: str, client: Any) -> str:
    """Start reading a PDF; returns the Textract job id."""
    try:
        response = client.start_document_analysis(
            DocumentLocation=_s3(bucket, key), FeatureTypes=["TABLES"]
        )
    except Exception as exc:
        raise _aws_error(exc, "start reading the quote PDF") from exc
    job_id = response.get("JobId")
    if not isinstance(job_id, str) or not job_id:
        raise QuoteReadError("bad_response", "Textract did not return a job id", True)
    return job_id


def collect_quote_job(job_id: str, client: Any) -> dict[str, Any] | None:
    """All pages of a finished job merged into one response; None while it is still running."""
    blocks: list[dict[str, Any]] = []
    token: str | None = None
    pages = 0
    while True:
        kwargs: dict[str, Any] = {"JobId": job_id}
        if token:
            kwargs["NextToken"] = token
        try:
            response = client.get_document_analysis(**kwargs)
        except Exception as exc:
            raise _aws_error(exc, "fetch the quote PDF result") from exc
        status = response.get("JobStatus")
        if status == "IN_PROGRESS":
            return None
        if status == "FAILED":
            reason = response.get("StatusMessage") or "no reason given"
            raise QuoteReadError(
                "document_unreadable", f"Textract could not read it: {reason}", False
            )
        if status not in ("SUCCEEDED", "PARTIAL_SUCCESS"):
            raise QuoteReadError("bad_response", f"unexpected Textract job status {status!r}", True)
        pages = max(pages, int(response.get("DocumentMetadata", {}).get("Pages", 0) or 0))
        if pages > MAX_PAGES:
            raise QuoteReadError(
                "bad_document", f"the quote has more than {MAX_PAGES} pages", False
            )
        blocks.extend(response.get("Blocks", []))
        token = response.get("NextToken")
        if not token:
            return {"Blocks": blocks, "DocumentMetadata": {"Pages": pages}, "JobStatus": status}


def read_quote_document(
    bucket: str,
    key: str,
    client: Any,
    sleep: Callable[[float], None] = time.sleep,
    max_wait: float = MAX_WAIT_SECONDS,
) -> dict[str, Any]:
    """Read a quote file into ``{"lines": [...], "pages": n, "partial": bool}``.

    ``lines`` is the shape ``quotes.check_quote`` takes. A document with no quote table raises
    ``QuoteReadError("no_quote_table")`` rather than returning an empty quote.
    """
    kind = check_location(bucket, key)
    if kind == "image":
        response = analyze_image(bucket, key, client)
    else:
        job_id = start_quote_job(bucket, key, client)
        waited = 0.0
        while (response := collect_quote_job(job_id, client)) is None:
            if waited >= max_wait:
                raise QuoteReadError("job_timeout", "Textract is taking too long", True)
            sleep(POLL_SECONDS)
            waited += POLL_SECONDS
    lines = lines_from_textract(response)
    if not lines:
        raise QuoteReadError(
            "no_quote_table",
            "no table with description, unit, quantity and rate columns was found",
            False,
        )
    return {
        "lines": lines,
        "pages": int(response.get("DocumentMetadata", {}).get("Pages", 1) or 1),
        "partial": response.get("JobStatus") == "PARTIAL_SUCCESS",
    }


def default_client() -> Any:
    """The real Textract client (only when the agent runs with AWS credentials)."""
    import boto3

    return boto3.client("textract", region_name=os.environ.get("AWS_REGION", DEFAULT_REGION))
