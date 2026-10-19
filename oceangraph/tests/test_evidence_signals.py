import pytest

from oceangraph.evidence_signals import (
    SIGNAL_REGISTRY_VERSION,
    match_role_signals,
    normalized_evidence_text,
)
from oceangraph.retrieval import _assess_cell, stable_document_id


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Heat stress triggered rapid bleaching, disease onset, and mortality.",
            "causal_chain:heat_stress|trigger|bleaching",
        ),
        (
            "Ocean acidification reduces calcification in reef-building corals.",
            "causal_chain:acidification|reduce|calcification",
        ),
        (
            "Low oxygen impairs metabolism in coastal organisms.",
            "causal_chain:low_oxygen|impair|metabolism",
        ),
        (
            "High water temperatures cause corals to expel their symbiotic algae.",
            "causal_chain:high_temperature|cause|symbiont_expulsion",
        ),
        (
            "Coral bleaching was driven by anomalous high water temperatures.",
            "causal_chain:high_temperature|driven_by|bleaching",
        ),
        (
            "Marine heatwaves can cause coral bleaching.",
            "causal_chain:marine_heatwave|cause|bleaching",
        ),
        (
            "海洋热浪导致珊瑚白化。",
            "causal_chain:heat_stress|cause|bleaching",
        ),
        (
            "海洋酸化抑制珊瑚钙化。",
            "causal_chain:acidification|inhibit|calcification",
        ),
    ],
)
def test_complete_causal_chains_are_explicit_mechanism_signals(text, expected):
    assert expected in match_role_signals(text, "foundation_mechanism")


@pytest.mark.parametrize(
    "text",
    [
        "Thermal stress and coral bleaching were observed.",
        "Heat stress exposure was compared with bleaching responses.",
        "Heat stress was associated with coral bleaching.",
        "Heat stress showed a strong correlation with coral bleaching.",
        "Heat stress increased the risk of coral bleaching.",
        "Heat stress was followed by coral bleaching.",
        "The impact of warming on bleaching was assessed.",
        "Heat stress may cause coral bleaching.",
        "Heat stress might trigger coral bleaching.",
        "Heat stress could induce coral bleaching.",
        "Heat stress did not cause coral bleaching.",
        "There was no evidence that heat stress caused coral bleaching.",
        "Marine heatwaves erode recovery windows.",
        "海洋热浪可能导致珊瑚白化。",
        "海洋热浪并未导致珊瑚白化。",
    ],
)
def test_weak_uncertain_or_negated_relations_do_not_pass(text):
    assert match_role_signals(text, "foundation_mechanism") == []


def test_only_bounded_normalized_fields_are_visible():
    item = {
        "title": "Thermal stress observations",
        "summary": "Repeated measurements were collected",
        "keywords": ["thermal stress"],
        "raw": {"description": "Heat stress caused coral bleaching"},
        "query": "mechanism pathway",
    }
    text = normalized_evidence_text(item)
    assert "caused coral bleaching" not in text
    assert "mechanism pathway" not in text
    assert match_role_signals(text, "foundation_mechanism") == []


def test_field_boundaries_cannot_form_a_synthetic_causal_chain():
    item = {
        "title": "Heat stress causes",
        "summary": "Coral bleaching was measured",
        "keywords": [],
    }
    assert match_role_signals(
        normalized_evidence_text(item), "foundation_mechanism"
    ) == []


def test_retrieval_uses_the_same_strong_signal_boundary():
    strong = {
        "source": "paper_wiki",
        "title": "Thermal process study",
        "summary": "Heat stress triggered coral bleaching.",
        "keywords": [],
        "paper": {"paper_id": "P-STRONG"},
    }
    weak = {
        "source": "paper_wiki",
        "title": "Thermal association study",
        "summary": "Heat stress was correlated with coral bleaching.",
        "keywords": [],
        "paper": {"paper_id": "P-WEAK"},
    }
    strong_result = _assess_cell(
        {"kind": "mechanism"},
        [strong],
        new_document_ids={stable_document_id(strong)},
        scope={},
        run_status="success",
    )
    weak_result = _assess_cell(
        {"kind": "mechanism"},
        [weak],
        new_document_ids={stable_document_id(weak)},
        scope={},
        run_status="success",
    )
    assert SIGNAL_REGISTRY_VERSION == "1.3"
    assert strong_result == {"covered": True, "reason": "mechanism_signal"}
    assert weak_result == {"covered": False, "reason": "missing_mechanism_signal"}


@pytest.mark.parametrize("text,expected", [
    ("Reduced cloud cover enhanced downward shortwave radiation.", "cloud_cover|enhance|shortwave_radiation"),
    ("Air-sea heat flux anomalies drove a marine heatwave.", "heat_flux|drive|marine_heatwave"),
    ("Ocean warming was driven by anomalous heat fluxes.", "heat_flux|driven_by|warming"),
    ("Warming was exacerbated by internal climate variability.", "climate_variability|exacerbated_by|warming"),
    ("Ocean stratification amplified SST anomalies.", "stratification|amplify|sea_temperature"),
    ("Wind reduced latent heat loss.", "wind|reduce|heat_loss"),
    ("Ocean circulation increases ocean heat content.", "ocean_transport|increase|ocean_heat_content"),
    ("风速变化导致海温降低。", "wind|cause|sea_temperature"),
    ("云量减少增强短波辐射。", "cloud_cover|enhance|shortwave_radiation"),
])
def test_explicit_physical_process_chains_are_traceable(text, expected):
    assert "physical_causal_chain:" + expected in match_role_signals(text, "foundation_mechanism")


@pytest.mark.parametrize("text", [
    "Cloud cover and sea surface temperature changed.",
    "Cloud cover was associated with warming.",
    "Cloud cover correlated with sea surface temperature.",
    "Cloud cover was compared with shortwave radiation.",
    "Cloud cover increased while SST anomalies decreased.",
    "Cloud cover was reduced, and sea surface temperature increased.",
    "Cloud cover increased alongside shortwave radiation.",
    "Cloud cover increased the risk of warming.",
    "Cloud cover may enhance shortwave radiation.",
    "Cloud cover did not enhance shortwave radiation.",
    "We hypothesize that cloud cover enhanced shortwave radiation.",
    "If heat fluxes drive warming, a change would be expected.",
    "We tested whether wind causes ocean warming.",
    "Warming could be driven by heat flux anomalies.",
    "Warming was not amplified by internal variability.",
    "云量可能增强短波辐射。",
    "云量不增加短波辐射。",
    "假设云量增强短波辐射。",
    "Heat fluxes enhanced " + "unrelated observations " * 20 + "ocean warming.",
])
def test_weak_or_unbounded_physical_relations_stay_candidates(text):
    assert match_role_signals(text, "foundation_mechanism") == []


def test_physical_chains_cannot_use_hidden_fields_or_join_field_boundaries():
    item = {"title": "Cloud cover enhances", "summary": "Shortwave radiation was measured.",
            "keywords": [], "raw": {"summary": "Wind drives ocean warming."},
            "query": "Heat flux drives ocean warming."}
    assert match_role_signals(normalized_evidence_text(item), "foundation_mechanism") == []


def test_reused_document_can_supply_a_new_physical_mechanism_cell():
    item = {"source": "paper_wiki", "title": "An air-sea interaction study",
            "summary": "Reduced cloud cover enhanced shortwave radiation.", "paper": {"paper_id": "P-REUSED"}}
    result = _assess_cell({"kind": "mechanism"}, [item], new_document_ids=set(),
                          scope={}, run_status="success")
    assert result == {"covered": True, "reason": "mechanism_signal"}


def test_physical_chain_does_not_attach_a_distant_topic_to_a_nearer_process():
    signals = match_role_signals(
        "Internal variability was studied, highlighting the role of heat fluxes in sustaining a marine heatwave.",
        "foundation_mechanism",
    )
    assert "physical_causal_chain:heat_flux|sustain|marine_heatwave" in signals
    assert not any(s.startswith("physical_causal_chain:climate_variability|") for s in signals)
