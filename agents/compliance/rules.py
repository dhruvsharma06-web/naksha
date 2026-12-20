"""Rules with citations, loaded from ``rules/*.json``. No citation, no finding.

Each rule file holds one source (title, publisher, URL, the SHA-256 of the copy that was read) and
its rules. A rule carries the clause, the page and the exact words of the source it relies on.
Numeric limits live next to the quote, each with the words that state it, so the code never
holds a number the source does not say (a test checks every ``as_written`` is in the quote).

``cite`` is the only way to make a finding: it takes a rule id, so every finding names its
source, clause and page.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RULES_DIR = Path(__file__).resolve().parent / "rules"
SEVERITIES = ("blocking", "warning", "info")
ZONES = ("NW", "N", "NE", "W", "C", "E", "SW", "S", "SE")
SOURCE_FIELDS = ("id", "short", "title", "publisher", "url", "retrieved", "sha256", "pages")


class RuleError(ValueError):
    """A rule file is missing a citation field or is malformed."""


@dataclass(frozen=True)
class Source:
    id: str
    short: str
    title: str
    publisher: str
    url: str
    retrieved: str
    sha256: str
    pages: str
    caveat: str = ""


@dataclass(frozen=True)
class Limit:
    value: float
    as_written: str


@dataclass(frozen=True)
class Rule:
    id: str
    source: Source
    clause: str
    page: int
    quote: str
    limits: Mapping[str, Limit] = field(default_factory=dict)
    zones: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def citation(self) -> str:
        return f"{self.clause}, p. {self.page}"

    def limit(self, name: str) -> float:
        return self.limits[name].value


def _text(data: Mapping[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RuleError(f"{where}: '{key}' must be a non-empty string")
    return value.strip()


def _load_file(path: Path) -> list[Rule]:
    data = json.loads(path.read_text(encoding="utf-8"))
    src = data.get("source") or {}
    source = Source(
        **{k: _text(src, k, f"{path.name} source") for k in SOURCE_FIELDS},
        caveat=str(src.get("caveat", "")),
    )
    rules = []
    for raw in data.get("rules") or []:
        where = f"{path.name} rule {raw.get('id', '?')}"
        page = raw.get("page")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            raise RuleError(f"{where}: 'page' must be a positive whole number")
        quote = _text(raw, "quote", where)
        limits = {}
        for name, lim in (raw.get("limits") or {}).items():
            written = _text(lim, "as_written", f"{where} limit {name}")
            if written not in quote:
                raise RuleError(f"{where}: limit {name} ('{written}') is not in the quote")
            limits[name] = Limit(float(lim["value"]), written)
        zones = {}
        for kind, names in (raw.get("zones") or {}).items():
            if kind not in ("best", "ok", "warn") or not set(names) <= set(ZONES):
                raise RuleError(f"{where}: zones must be best/ok/warn lists of {ZONES}")
            zones[kind] = tuple(names)
        rules.append(
            Rule(
                id=_text(raw, "id", where),
                source=source,
                clause=_text(raw, "clause", where),
                page=page,
                quote=quote,
                limits=limits,
                zones=zones,
            )
        )
    if not rules:
        raise RuleError(f"{path.name}: no rules")
    return rules


def load_rules(directory: Path = RULES_DIR) -> dict[str, Rule]:
    """Every rule in ``directory``, by id. Raises RuleError when a citation field is missing."""
    out: dict[str, Rule] = {}
    for path in sorted(directory.glob("*.json")):
        for rule in _load_file(path):
            if rule.id in out:
                raise RuleError(f"rule id '{rule.id}' is used twice")
            out[rule.id] = rule
    return out


RULES = load_rules()


def cite(rule_id: str, severity: str, message: str, element_ids: Iterable[str]) -> dict[str, Any]:
    """A contract finding ``{rule_source, clause, severity, message, element_ids}`` for a rule."""
    rule = RULES[rule_id]  # an unknown id is a bug: no rule, no finding
    if severity not in SEVERITIES:
        raise ValueError(f"severity must be one of {SEVERITIES}")
    if not message.strip():
        raise ValueError("a finding needs a message")
    return {
        "rule_source": rule.source.short,
        "clause": rule.citation,
        "severity": severity,
        "message": message.strip(),
        "element_ids": list(dict.fromkeys(element_ids)),
    }


def sources() -> list[Source]:
    """The sources behind the loaded rules, in file order."""
    return list({r.source.id: r.source for r in RULES.values()}.values())
