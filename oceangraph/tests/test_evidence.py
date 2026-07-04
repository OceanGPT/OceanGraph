from oceangraph.evidence import NEWS_SOURCE, PAPER_SOURCE, normalize_evidence


def test_normalize_evidence_from_results_list():
    response = {
        "results": [
            {
                "paper_title": "Upper-ocean stratification",
                "abstract": "Salinity changes density structure.",
                "score": "0.91",
                "url": "https://example.test/paper",
            }
        ]
    }

    evidence = normalize_evidence(response, PAPER_SOURCE)

    assert evidence["items"][0]["rank"] == 1
    assert evidence["items"][0]["source"] == PAPER_SOURCE
    assert evidence["items"][0]["title"] == "Upper-ocean stratification"
    assert evidence["items"][0]["score"] == 0.91
    assert evidence["items"][0]["raw"] == response["results"][0]


def test_normalize_evidence_keeps_raw_when_shape_is_unknown():
    response = {"unexpected": {"nested": True}}

    evidence = normalize_evidence(response, NEWS_SOURCE)

    assert evidence["items"][0]["source"] == NEWS_SOURCE
    assert evidence["items"][0]["title"] == "Evidence item 1"
    assert evidence["items"][0]["raw"] == response


def test_normalize_evidence_handles_plain_list_items():
    evidence = normalize_evidence(["plain evidence text"], PAPER_SOURCE)

    assert evidence["items"][0]["summary"] == "plain evidence text"
    assert evidence["items"][0]["raw"] == "plain evidence text"

