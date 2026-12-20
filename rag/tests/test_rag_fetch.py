"""Fetch and manifest tests. No network: downloads use file:// URLs or a fake opener."""

import hashlib
import json

import pytest

from rag import fetch as fetch_mod
from rag.fetch import SourceError, blocks_to_text, extract, fetch, load_manifest


def _source(tmp_path, data: bytes, sha: str | None = None) -> dict:
    pdf = tmp_path / "upstream.pdf"
    pdf.write_bytes(data)
    return {
        "id": "toy",
        "short": "Toy",
        "url": pdf.as_uri(),
        "sha256": sha or hashlib.sha256(data).hexdigest(),
        "parser": "guide",
    }


def test_fetch_downloads_and_verifies(tmp_path):
    cache = tmp_path / "cache"
    path = fetch(_source(tmp_path, b"%PDF toy"), cache)
    assert path == cache / "toy.pdf"
    assert path.read_bytes() == b"%PDF toy"


def test_fetch_refuses_a_checksum_mismatch(tmp_path):
    cache = tmp_path / "cache"
    with pytest.raises(SourceError, match="does not match the manifest"):
        fetch(_source(tmp_path, b"%PDF changed", sha="0" * 64), cache)
    assert list(cache.iterdir()) == []  # no target and no partial file left behind


def test_fetch_reuses_a_matching_cache_without_downloading(tmp_path):
    cache = tmp_path / "cache"
    source = _source(tmp_path, b"%PDF toy")
    fetch(source, cache)

    def no_network(url):
        raise AssertionError(f"downloaded {url} although the cache matched")

    assert fetch(source, cache, opener=no_network).read_bytes() == b"%PDF toy"


def test_fetch_replaces_a_stale_cache(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "toy.pdf").write_bytes(b"stale")
    assert fetch(_source(tmp_path, b"%PDF toy"), cache).read_bytes() == b"%PDF toy"


def test_fetch_refuses_other_url_schemes(tmp_path):
    source = _source(tmp_path, b"x")
    source["url"] = "http://example.com/toy.pdf"
    with pytest.raises(SourceError, match="only https, file"):
        fetch(source, tmp_path / "cache")
    assert list((tmp_path / "cache").iterdir()) == []


def test_load_manifest_checks_fields_and_ids(tmp_path):
    good = {
        "id": "a",
        "short": "A",
        "url": "https://x/a.pdf",
        "sha256": "0" * 64,
        "parser": "guide",
    }
    path = tmp_path / "sources.json"

    path.write_text(json.dumps({"sources": [good, {**good, "parser": ""}]}))
    with pytest.raises(SourceError, match="lacks parser"):
        load_manifest(path)

    path.write_text(json.dumps({"sources": [good, good]}))
    with pytest.raises(SourceError, match="duplicate source id"):
        load_manifest(path)

    path.write_text(json.dumps({"sources": []}))
    with pytest.raises(SourceError, match="no sources"):
        load_manifest(path)


def test_repo_manifest_lists_both_sources():
    sources = {s["id"]: s for s in load_manifest()}
    assert set(sources) == {"dcpr_2034", "vastu_complete_guide"}
    assert len(sources["dcpr_2034"]["units"]) == 70
    assert all(len(s["sha256"]) == 64 for s in sources.values())


def test_blocks_to_text_keeps_blocks_and_pages():
    def word(text):
        return f'<word xMin="0" yMin="0" xMax="1" yMax="1">{text}</word>'

    def line(*words):
        return '<line xMin="0">' + "".join(map(word, words)) + "</line>"

    page1 = (
        '<page width="612" height="792"><flow>'
        f'<block xMin="0">{line("Kitchen")}{line("Cook", "facing", "east.")}</block>'
        f'<block xMin="0">{line("Salt", "&amp;", "oil", "in", "the", "southeast.")}</block>'
        "</flow></page>"
    )
    page2 = f'<page width="612" height="792"><flow><block>{line("Stairways")}</block></flow></page>'
    xhtml = f"<html><body><doc>{page1}{page2}</doc></body></html>"
    assert blocks_to_text(xhtml) == (
        "Kitchen\nCook facing east.\n\nSalt & oil in the southeast.\n\fStairways\n"
    )


def test_extract_needs_pdftotext(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_mod.shutil, "which", lambda name: None)
    with pytest.raises(SourceError, match="pdftotext not found"):
        extract({"id": "toy"}, tmp_path / "toy.pdf", tmp_path)
