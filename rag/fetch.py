"""Fetch the rule sources named in rag/sources.json and turn them into text.

Each PDF is downloaded from its published URL, checked against the SHA-256 in the manifest and
kept in rag/cache/, which git ignores: the licences in rag/SOURCES.md do not let us commit or
re-share these files. Text comes from pdftotext (poppler-utils), with a form feed between pages.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import subprocess  # noqa: S404 - runs pdftotext only, with fixed arguments
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import urlparse

RAG_DIR = Path(__file__).resolve().parent
MANIFEST = RAG_DIR / "sources.json"
CACHE = RAG_DIR / "cache"
REQUIRED = ("id", "short", "url", "sha256", "parser")
ALLOWED_SCHEMES = ("https", "file")  # file:// is for tests and local copies
TIMEOUT_S = 120

Opener = Callable[[str], BinaryIO]


class SourceError(RuntimeError):
    """A source could not be fetched, did not match its checksum, or could not be read."""


def load_manifest(path: Path = MANIFEST) -> list[dict[str, Any]]:
    """The sources in the manifest, after checking each has the fields the pipeline needs."""
    data = json.loads(path.read_text(encoding="utf-8"))
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        raise SourceError(f"{path}: no sources")
    seen: set[str] = set()
    for src in sources:
        missing = [k for k in REQUIRED if not src.get(k)]
        if missing:
            raise SourceError(f"{path}: source {src.get('id')!r} lacks {', '.join(missing)}")
        if src["id"] in seen:
            raise SourceError(f"{path}: duplicate source id {src['id']!r}")
        seen.add(src["id"])
    return sources


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _open_url(url: str) -> BinaryIO:
    scheme = urlparse(url).scheme
    if scheme not in ALLOWED_SCHEMES:
        raise SourceError(f"{url}: only {', '.join(ALLOWED_SCHEMES)} URLs are fetched")
    return urllib.request.urlopen(url, timeout=TIMEOUT_S)  # noqa: S310 - scheme checked above


def fetch(source: dict[str, Any], cache: Path = CACHE, opener: Opener = _open_url) -> Path:
    """The source PDF in the cache, downloaded only when it is missing or does not match."""
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"{source['id']}.pdf"
    if target.exists() and sha256_of(target) == source["sha256"]:
        return target
    with tempfile.NamedTemporaryFile(dir=cache, suffix=".part", delete=False) as tmp:
        part = Path(tmp.name)
        try:
            with opener(source["url"]) as response:
                shutil.copyfileobj(response, tmp)
        except SourceError:
            part.unlink(missing_ok=True)
            raise
        except OSError as exc:
            part.unlink(missing_ok=True)
            raise SourceError(f"{source['id']}: download failed ({exc})") from exc
    got = sha256_of(part)
    if got != source["sha256"]:
        part.unlink(missing_ok=True)
        raise SourceError(
            f"{source['id']}: SHA-256 {got} does not match the manifest ({source['sha256']}); "
            "the published file has changed, so its page numbers and quotes need checking again"
        )
    part.replace(target)
    return target


def extract(source: dict[str, Any], pdf: Path, cache: Path = CACHE) -> Path:
    """Text of the PDF, made with pdftotext and the arguments the manifest gives.

    With "text_from": "blocks" the text is rebuilt from pdftotext's layout blocks, one blank line
    after each block, so paragraphs the PDF only marks by spacing survive.
    """
    exe = shutil.which("pdftotext")
    if exe is None:
        raise SourceError("pdftotext not found: install poppler-utils (apt install poppler-utils)")
    blocks = source.get("text_from") == "blocks"
    out = cache / f"{source['id']}.txt"
    raw = cache / f"{source['id']}.blocks.html" if blocks else out
    mode = ["-bbox-layout"] if blocks else []
    args = [exe, *source.get("pdftotext_args", []), *mode, "-enc", "UTF-8", str(pdf), str(raw)]
    result = subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode != 0:
        raise SourceError(f"{source['id']}: pdftotext failed: {result.stderr.strip()}")
    if blocks:
        out.write_text(blocks_to_text(raw.read_text(encoding="utf-8")), encoding="utf-8")
    return out


_PAGE = re.compile(r"<page\b.*?</page>", re.DOTALL)
_BLOCK = re.compile(r"<block\b.*?</block>", re.DOTALL)
_LINE = re.compile(r"<line\b.*?</line>", re.DOTALL)
_WORD = re.compile(r"<word\b[^>]*>(.*?)</word>", re.DOTALL)


def blocks_to_text(xhtml: str) -> str:
    """Text from pdftotext -bbox-layout output: a blank line after each block, \\f per page."""
    pages = []
    for page in _PAGE.findall(xhtml):
        blocks = []
        for block in _BLOCK.findall(page):
            lines = (
                " ".join(map(html.unescape, _WORD.findall(line))) for line in _LINE.findall(block)
            )
            blocks.append("\n".join(line for line in lines if line))
        pages.append("\n\n".join(block for block in blocks if block) + "\n")
    return "\f".join(pages)
