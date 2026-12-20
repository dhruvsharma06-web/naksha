"""fixtures/boq_sample.json must be the current output of the takeoff on the sample plans."""

from agents.cost.sample import TARGET, build_sample, render


def test_boq_sample_is_current_output_of_the_takeoff():
    assert TARGET.read_text(encoding="utf-8") == render(build_sample()), (
        "fixtures/boq_sample.json is stale: run uv run python -m agents.cost.sample"
    )


def test_sample_boq_is_marked_and_keyed():
    sample = build_sample()
    assert sample.pop("_note").startswith("SAMPLE DATA")
    assert set(sample) == {"sample-2bhk", "sample-villa"}
    assert all(lines for lines in sample.values())


def test_quote_check_sample_is_current_output_of_the_code():
    from agents.cost.sample import QUOTE_TARGET, build_quote_sample

    assert QUOTE_TARGET.read_text(encoding="utf-8") == render(build_quote_sample()), (
        "fixtures/quote_check_sample.json is stale: run uv run python -m agents.cost.sample"
    )
    sample = build_quote_sample()
    assert sample.pop("_note").startswith("SAMPLE DATA")
    assert set(sample) == {"sample-2bhk"}
