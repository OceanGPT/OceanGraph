"""Literal evidence coverage and conservative method-comparison guards.

Vocabulary matches guide retrieval; they do not establish scientific support.
Unknown methods from the existing decomposition are retained as literal facets.
"""
from __future__ import annotations

import re


VOCABULARY = (
    ("marine heatwave", "topic", ("海洋热浪", "marine heatwave", "marine heatwaves", "海洋热浪暴露", "marine heatwave exposure")),
    ("coral bleaching", "topic", ("珊瑚白化", "coral bleaching")),
    ("ocean acidification", "topic", ("海洋酸化", "ocean acidification")),
    ("coral calcification", "topic", ("珊瑚钙化", "coral calcification")),
    ("nighttime", "time", ("夜间", "nighttime", "night-time", "nocturnal", "overnight")),
    ("sea surface temperature", "data", ("海表温度", "海面温度", "sea surface temperature", "sst")),
    ("temperature recovery rate", "method", ("温度恢复速度", "海温恢复速度", "温度恢复率", "temperature recovery rate", "thermal recovery rate", "temperature recovery speed")),
    ("cooling rate", "method", ("冷却速率", "冷却速度", "cooling rate", "cooling rates")),
    ("coral mortality", "topic", ("珊瑚死亡", "coral mortality", "珊瑚死亡率", "coral mortality rate")),
    ("random forest", "method", ("随机森林", "random forest", "random forests")),
    ("degree heating weeks", "method", ("累积热周", "热应力周", "degree heating weeks", "degree heating week", "dhw")),
    ("generalized linear model", "method", ("广义线性模型", "generalized linear model", "glm")),
    ("light stress damage index", "method", ("光胁迫损伤指数", "light stress damage index")),
)
_GENERIC_METHODS = {"预测", "预测分析", "prediction", "predictive analysis", "forecasting", "model", "模型", "机器学习", "machine learning", "predictive modeling"}
_NOT_ESTABLISHED = re.compile(r"\b(?:not|without|no|future|could|may|propos\w*|hypothes\w*)\b|尚未|未使用|没有|未来|拟采用|拟使用", re.I)


def contains(text: str, phrase: str) -> bool:
    phrase = " ".join(phrase.casefold().replace("-", " ").split())
    text = " ".join(text.casefold().replace("-", " ").split())
    if not phrase:
        return False
    if phrase.isascii():
        return bool(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text))
    return phrase in text


def _strings(value):
    return [value] if isinstance(value, str) else [x for x in value or [] if isinstance(x, str)]


def requirements(request: str, structure: dict | None = None) -> list[dict]:
    """Keep explicit source concepts, plus method/scope terms already decomposed."""
    structure = structure or {}
    facets = []
    # Original request is authoritative. A broad model decomposition must not
    # erase a concrete metric appearing in it.
    for label, dimension, aliases in VOCABULARY:
        if any(contains(request, alias) for alias in aliases):
            facets.append({"label": label, "dimension": dimension, "aliases": list(aliases)})
    scope = structure.get("scope") or {}
    for dimension, values in (("method", structure.get("method")), ("region", structure.get("region") or scope.get("region")),
                              ("time", structure.get("time") or scope.get("time")), ("data", scope.get("variables"))):
        for value in _strings(values):
            value = value.strip()
            if not value or value.casefold() in _GENERIC_METHODS:
                continue
            known = next(((label, kind, aliases) for label, kind, aliases in VOCABULARY
                          if any(contains(value, alias) for alias in aliases)), None)
            if known:
                label, kind, aliases = known
                # Do not turn a combined phrase into a weaker facet; known
                # aliases cover it only when the entire phrase is an alias.
                if any(value.casefold() == alias.casefold() for alias in aliases):
                    facet = {"label": label, "dimension": kind, "aliases": list(aliases)}
                else:
                    facet = {"label": value, "dimension": dimension, "aliases": [value]}
            else:
                facet = {"label": value, "dimension": dimension, "aliases": [value]}
            if not any(facet["label"] == x["label"] for x in facets):
                facets.append(facet)
    return facets


def matched(text: str, facet: dict) -> bool:
    return any(contains(text, alias) for alias in facet["aliases"])


def coverage(facets: list[dict], items: list[dict]) -> dict:
    # Inspect one actual passage, never concatenate separate documents into a
    # synthetic direct precedent. Titles alone are not evidence.
    texts = [str(item.get("summary") or item.get("text") or "") for item in items]
    missing = [x for x in facets if not any(matched(text, x) for text in texts)]
    specific = [x for x in facets if x["dimension"] in {"method", "time", "data"}]
    cooccurs = bool(specific) and any(all(matched(text, facet) for facet in specific) for text in texts)
    return {"covered_facets": [x["label"] for x in facets if x not in missing],
            "missing_facets": [x["label"] for x in missing],
            "specific_facets_in_one_passage": cooccurs,
            "boundary": "Literal vocabulary coverage is a retrieval signal, not a verified method, relationship or conclusion."}


def method_comparison(row: dict, request: str, structure: dict | None = None) -> tuple[bool, str]:
    """Do not count generic shared tasks as specific shared methods."""
    if row.get("assessment_status") != "assessed":
        return False, "unassessed"
    overlap = row.get("overlap_type")
    if overlap not in {"exact_direct", "partial_component", "same_problem_different_method"}:
        return False, "not_a_comparison_of_the_target_problem"
    shared = set(row.get("matched_dimensions", []))
    different = set(row.get("differing_dimensions", []))
    quotes = [quote["quote"] for quote in row.get("evidence_quotes", []) if quote.get("quote")
              for unit in row.get("evidence", []) if quote.get("evidence_id") == unit.get("evidence_id")
              and quote["quote"] in unit.get("text", "")]
    if not quotes:
        return False, "no_exact_evidence_quote"
    facets = requirements(request, structure)
    specifics = [x for x in facets if x["dimension"] in {"method", "time", "data"}]
    topics = [x for x in facets if x["dimension"] == "topic"]
    quotes = [quote for quote in quotes if all(matched(quote, facet) for facet in topics)]
    if not quotes:
        return False, "target_topic_not_present_in_quote"
    has_method = any(x["dimension"] == "method" for x in specifics)
    if "method" in shared and "research_object" in shared and has_method:
        if any(all(matched(quote, facet) for facet in specifics) and not _NOT_ESTABLISHED.search(quote) for quote in quotes):
            return True, "specific_method_quoted_in_target_problem"
    if "method" in different and {"research_object", "relationship"} <= shared:
        rationale = str(row.get("rationale") or "")
        concrete_source_method = any(contains(quote, alias) for quote in quotes for _, kind, aliases in VOCABULARY
                                     if kind == "method" for alias in aliases)
        # Explicit model comparison is required; absence of the proposed metric
        # from a retrieved passage alone must never create a method difference.
        if concrete_source_method and (not specifics or all(matched(rationale, facet) for facet in specifics)):
            return True, "quoted_alternative_method_with_explicit_comparison"
    return False, "specific_method_comparison_not_established"
