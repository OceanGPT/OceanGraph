from argparse import Namespace

from oceangraph.cli import _invocation_from_args, _redact_sensitive_values, _search_request_body


def test_search_request_body_keeps_optional_intent_fields():
    args = Namespace(
        query="coral bleaching",
        top_k=3,
        time_range="year",
        start_date="2026-01-01",
        end_date="2026-12-31",
        types="news_event, wiki_entity",
    )

    body = _search_request_body(args)

    assert body["query"] == "coral bleaching"
    assert body["top_k"] == 3
    assert body["time_range"] == "year"
    assert body["start_date"] == "2026-01-01"
    assert body["end_date"] == "2026-12-31"
    assert body["types"] == ["news_event", "wiki_entity"]


def test_skill_invocation_keeps_preset_provenance():
    args = Namespace(invoked_by_skill="concept-brief")

    invocation = _invocation_from_args(args, "search-evidence")

    assert invocation == {
        "kind": "skill",
        "name": "concept-brief",
        "expanded_command": "search-evidence",
    }


def test_redact_sensitive_values_handles_nested_auth_data():
    data = {
        "account": {"api_key": "og_live_secret", "usage": 2},
        "access_token": "secret",
    }

    sanitized = _redact_sensitive_values(data)

    assert sanitized["account"]["api_key"] == "[redacted]"
    assert sanitized["account"]["usage"] == 2
    assert sanitized["access_token"] == "[redacted]"
