from argparse import Namespace

from oceangraph.cli import _search_request_body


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
