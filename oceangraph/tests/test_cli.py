from argparse import Namespace

from oceangraph.cli import _invocation_from_args, _redact_sensitive_values, _search_request_body, main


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


def test_invocation_marks_report_commands():
    args = Namespace()

    invocation = _invocation_from_args(args, "report concept")

    assert invocation == {
        "kind": "report",
        "name": "concept",
    }


def test_redact_sensitive_values_handles_nested_auth_data():
    data = {
        "account": {"api_key": "og_live_secret", "usage": 2},
        "access_token": "secret",
        "tokenType": "Bearer",
        "token_type": "Bearer",
    }

    sanitized = _redact_sensitive_values(data)

    assert sanitized["account"]["api_key"] == "[redacted]"
    assert sanitized["account"]["usage"] == 2
    assert sanitized["access_token"] == "[redacted]"
    assert sanitized["tokenType"] == "Bearer"
    assert sanitized["token_type"] == "Bearer"


def test_config_command_masks_llm_api_key(monkeypatch, capsys):
    llm_key = "test-llm-key-1234567890"
    monkeypatch.setenv("OCEANGRAPH_LLM_API_KEY", llm_key)

    code = main(["config"])
    out = capsys.readouterr().out

    assert code == 0
    assert "OCEANGRAPH_LLM_API_KEY configured: yes" in out
    assert "OCEANGRAPH_LLM_API_KEY masked: test-l...7890" in out
    assert llm_key not in out
