"""fixtures/findings_sample.json must be the current output of the checks on the sample plans."""

from agents.compliance.sample import TARGET, build_sample, render


def test_findings_sample_is_current_output_of_the_checks():
    assert TARGET.read_text(encoding="utf-8") == render(build_sample()), (
        "fixtures/findings_sample.json is stale: run uv run python -m agents.compliance.sample"
    )


def test_sample_findings_are_cited_and_marked():
    sample = build_sample()
    assert sample.pop("_note").startswith("SAMPLE DATA")
    assert set(sample) == {"sample-2bhk", "sample-villa"}
    for findings in sample.values():
        assert findings
        assert all(f["rule_source"] and f["clause"] for f in findings)
