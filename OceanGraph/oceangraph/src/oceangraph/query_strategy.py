"""Small, auditable query rewrites; never change the original research claim."""
from __future__ import annotations

import re
from .sources import SearchRequest
from .task_acceptance import source_quality
from .geography import REGION_MARKERS
from .evidence_requirements import VOCABULARY, coverage, requirements

_TERMS = tuple((label, aliases) for label, _, aliases in VOCABULARY)
_REGIONS = REGION_MARKERS
_FOCUS = {"support": "direct test experiment", "conflict": "survival null result boundary conditions",
          "condition": "species thermal history moderators", "direct_precedent": "prediction method prior study",
          "same_problem": "prediction model", "method": "prediction method", "data": "observations dataset",
          "scope": "field observations", "contribution": "comparison existing methods"}
# Adjacent concepts broaden retrieval only. They are deliberately absent from
# the method-equivalence aliases used by delivery acceptance.
_QUERY_EXPANSIONS = {"temperature recovery rate": ("temperature recovery rate", "nighttime cooling rate", "thermal relaxation rate")}


class QueryOptionsExhausted(RuntimeError):
    pass


def decompose_request(request: str) -> dict:
    from .evidence_requirements import contains
    terms = [term for term, aliases in _TERMS if any(contains(request, alias) for alias in aliases)]
    scopes = [region for region in _REGIONS if region.lower() in request.lower()]
    scopes += list(dict.fromkeys(re.findall(r"\b(?:19|20)\d{2}\b", request)))
    return {"original_request": request, "scientific_terms": terms, "explicit_scope": scopes,
            "unrecognized_topic": not bool(terms),
            "boundary": "Dictionary aliases are retrieval vocabulary, not scientific conclusions or inferred scope."}


def scientific_query(request: str, focus: str = "", *, broad: bool = False) -> str:
    parts = decompose_request(request)
    literal = re.sub(r"^(?:判断这个.*?是否已有先例并做查重[：:]|检查这个想法是否已有类似研究[：:]|研究想法查重|核验主张|写一份|请|帮我)[：:\s]*", "", request)
    literal = re.sub(r"(?:文献综述|综述报告)$", "", literal).strip()
    literal = re.split(r"[。；;]\s*(?:检查是否已有类似研究|并分析与已有工作)", literal, maxsplit=1)[0]
    if not parts["scientific_terms"]:
        return " ".join((literal + " " + focus).split())[:1200]
    terms = parts["scientific_terms"]
    if broad:
        terms = [term for term in terms if term in {"marine heatwave", "coral bleaching", "ocean acidification", "coral calcification", "coral mortality"}] or terms[:1]
    # Keep unrecognized variables/conditions in targeted queries; aliases are not a full parser.
    return " ".join(dict.fromkeys(terms + parts["explicit_scope"] + ([literal] if literal and not broad else []) + ([focus] if focus else [])))[:1200]


class AdaptiveSearch:
    def __init__(self, source, request: str, *, structure: dict | None = None, prior_items=None):
        self.source = source
        self.request = request
        self.history = []
        self.known_documents = set()
        self.facets = requirements(request, structure)
        self.scientific_items = [item for item in prior_items or [] if source_quality(item)["scientific"]]
        self.known_documents.update(source_quality(item)["identity"] for item in self.scientific_items)

    def _gap_queries(self, role: str) -> list[str]:
        state = coverage(self.facets, self.scientific_items)
        missing = [facet for facet in self.facets if facet["label"] in state["missing_facets"]]
        if not missing and not state["specific_facets_in_one_passage"]:
            missing = [facet for facet in self.facets if facet["dimension"] in {"method", "time", "data"}]
        if not missing:
            return []
        missing.sort(key=lambda facet: {"method": 0, "time": 1, "data": 2}.get(facet["dimension"], 3))
        base = scientific_query(self.request, broad=True)
        # Explicit decomposed scope survives query shortening, even when the
        # small region dictionary does not recognize it.
        scope = [facet["label"] for facet in self.facets if facet["dimension"] in {"region", "time"}]
        candidates = []
        attempts = sum(item["reason"] == "target_missing_evidence_facets"
                       and item["evidence_before"]["missing_facets"] == state["missing_facets"] for item in self.history)
        for offset in range(3):
            index = (attempts + offset) % 3
            terms = []
            for facet in missing:
                aliases = _QUERY_EXPANSIONS.get(facet["label"]) or [alias for alias in facet["aliases"] if alias.isascii()] or facet["aliases"]
                terms.append(aliases[index % len(aliases)])
            candidates.append(" ".join(dict.fromkeys([base] + scope + terms + [_FOCUS.get(role, role)]))[:1200])
        return list(dict.fromkeys(candidates))

    def run(self, planned: SearchRequest, role: str):
        previous = self.history[-1] if self.history else None
        if previous and previous["http_status"] in {401, 403}:
            raise QueryOptionsExhausted("Authentication failed; query rewriting cannot repair credentials.")
        before = coverage(self.facets, self.scientific_items)
        gap_queries = self._gap_queries(role) if self.scientific_items else []
        used = {item["actual_query"].casefold() for item in self.history}
        unused_gap = next((query for query in gap_queries if query.casefold() not in used), None)
        reason = "scientific_terms"
        if role == "context_fallback":
            query = planned.query
            reason = "context_fallback"
        elif unused_gap:
            query = unused_gap
            reason = "target_missing_evidence_facets"
        elif previous and not previous["returned_items"]:
            query = scientific_query(self.request, _FOCUS.get(role, role), broad=True)
            reason = "broaden_after_empty"
        elif previous and not previous["new_documents"]:
            query = scientific_query(self.request, _FOCUS.get(role, role) + " alternative methods field study")
            reason = "change_angle_after_duplicates"
        elif previous and not previous["scientific_documents"]:
            query = scientific_query(self.request, _FOCUS.get(role, role) + " research article")
            reason = "seek_scientific_sources"
        else:
            query = scientific_query(self.request, _FOCUS.get(role, role))
        if query.casefold() in used:
            candidates = [planned.query, scientific_query(self.request, _FOCUS.get(role, role) + " comparative study", broad=True)]
            query = next((candidate for candidate in candidates if candidate.casefold() not in used), query)
            reason = "avoid_repeated_query"
        if query.casefold() in used:
            raise QueryOptionsExhausted("No unused query variant remains; stop instead of repeating the same request.")
        actual = SearchRequest(query=query, kind=planned.kind, top_k=planned.top_k, filters=planned.filters)
        response = self.source.search(actual)
        items = response.evidence.get("items", []) if response.ok else []
        qualities = [source_quality(item) for item in items]
        self.scientific_items.extend(item for item, quality in zip(items, qualities) if quality["scientific"])
        after = coverage(self.facets, self.scientific_items)
        documents = {quality["identity"] for quality in qualities}
        self.history.append({"role": role, "planned_query": planned.query, "actual_query": query, "reason": reason,
                             "returned_items": len(items), "new_documents": len(documents - self.known_documents),
                             "scientific_documents": len({quality["identity"] for quality in qualities if quality["scientific"]}),
                             "http_status": response.http_status,
                             "evidence_before": before, "evidence_after": after})
        self.known_documents.update(documents)
        return actual, response, dict(self.history[-1])

    def save_progress(self, output, *, budget: int, stop_reason: str | None = None, report_file: str | None = None):
        """Persist local diagnostics; never add them to model-visible inputs."""
        import json
        from pathlib import Path
        if stop_reason is None:
            stop_reason = "budget_exhausted" if len(self.history) >= budget else "planned_searches_complete"
        value = {"schema_version": "1.0", "request": self.request, "request_budget": budget,
                 "requests_used": len(self.history), "stop_reason": stop_reason,
                 "requirements": self.facets, "coverage": coverage(self.facets, self.scientific_items),
                 "rounds": self.history}
        path = Path(output) / "retrieval-progress.json"
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if report_file:
            report = Path(output) / report_file
            with report.open("a", encoding="utf-8") as stream:
                stream.write("\n## Retrieval progress\n\n")
                stream.write(f"- Stop reason: `{stop_reason}`; requests: {len(self.history)}/{budget}.\n")
                stream.write("- Missing literal evidence facets: " + (", ".join(value["coverage"]["missing_facets"]) or "none") + ".\n")
                stream.write("- See `retrieval-progress.json` for each planned/actual query and evidence gaps.\n")
                stream.write("- Vocabulary coverage is not semantic verification or proof of novelty.\n")
        return path
