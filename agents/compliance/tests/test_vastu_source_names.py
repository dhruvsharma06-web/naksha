"""The web marks a finding as Vastu when its rule_source contains "vastu" (web/lib/ui/vastu.ts).

Python never works out a Vastu score; these tests only pin the naming rule both sides share.
"""

from agents.compliance import rules
from agents.compliance.sample import build_sample


def test_vastu_sources_say_vastu_and_others_do_not():
    sources = rules.sources()
    for s in sources:
        assert ("vastu" in s.short.lower()) == s.id.startswith("vastu"), s.id
    assert any(s.id.startswith("vastu") for s in sources)
    assert any(not s.id.startswith("vastu") for s in sources)


def test_sample_vastu_findings_come_from_vastu_sources():
    vastu_shorts = {s.short for s in rules.sources() if s.id.startswith("vastu")}
    sample = build_sample()
    sample.pop("_note")
    seen = 0
    for findings in sample.values():
        for f in findings:
            seen += 1
            assert ("vastu" in f["rule_source"].lower()) == (f["rule_source"] in vastu_shorts)
    assert seen > 0
