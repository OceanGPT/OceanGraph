from __future__ import annotations

import re
from typing import Any, Iterable, List, Mapping, Sequence, Tuple


SIGNAL_REGISTRY_VERSION = "1.3"

MECHANISM_TERMS: Tuple[str, ...] = (
    "mechanism",
    "mechanistic",
    "pathway",
    "physiological",
    "causal process",
    "mediated by",
    "mediation",
    "机制",
    "机理",
    "路径",
    "生理",
    "因果过程",
    "介导",
)

CONFLICT_TERMS: Tuple[str, ...] = (
    "no effect",
    "null result",
    "not significant",
    "non-significant",
    "contrary",
    "contradict",
    "boundary condition",
    "limited to",
    "does not",
    "decoupling",
    "decoupled",
    "无显著",
    "无影响",
    "相反",
    "矛盾",
    "边界条件",
    "脱钩",
)

_CONFLICT_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\babsence\b.{0,100}\bdespite\b", re.IGNORECASE),
    re.compile(r"\bno\b.{0,100}\bdespite\b", re.IGNORECASE),
    re.compile(r"\bdespite\b.{0,100}\b(?:no|absence)\b", re.IGNORECASE),
    re.compile(
        r"\bmitigat(?:e|ed|es|ing|ion)\b.{0,80}"
        r"\b(?:effect|impact|risk|susceptibility|response)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:effect|impact|risk|susceptibility|response)\b.{0,80}"
        r"\bmitigat(?:e|ed|es|ing|ion)\b",
        re.IGNORECASE,
    ),
)

_CLAUSE_SPLIT_RE = re.compile(r"[.!?;。！？；\n]+")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")

_DRIVER_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("heat_stress", re.compile(r"\b(?:heat|thermal)\s+stress\b", re.IGNORECASE)),
    ("marine_heatwave", re.compile(r"\b(?:marine\s+)?heatwaves?\b", re.IGNORECASE)),
    (
        "warming",
        re.compile(r"\b(?:(?:ocean(?:ic)?|sea(?:water)?)\s+)?warming\b", re.IGNORECASE),
    ),
    (
        "high_temperature",
        re.compile(
            r"\b(?:high|elevated|extreme|record(?:-breaking)?)\s+"
            r"(?:(?:water|ocean|sea(?:\s+surface)?)\s+)?temperatures?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "temperature_anomaly",
        re.compile(r"\btemperature\s+anomal(?:y|ies)\b", re.IGNORECASE),
    ),
    ("acidification", re.compile(r"\b(?:ocean\s+)?acidification\b", re.IGNORECASE)),
    ("low_ph", re.compile(r"\b(?:lower|lowered|decreased|declining)\s+pH\b", re.IGNORECASE)),
    ("carbon_dioxide", re.compile(r"\b(?:CO2|carbon\s+dioxide)\b", re.IGNORECASE)),
    ("hypoxia", re.compile(r"\bhypoxi(?:a|c)\b", re.IGNORECASE)),
    ("deoxygenation", re.compile(r"\bdeoxygenation\b", re.IGNORECASE)),
    ("low_oxygen", re.compile(r"\blow\s+oxygen\b", re.IGNORECASE)),
    (
        "oxygen_depletion",
        re.compile(r"\boxygen\s+(?:loss|depletion)\b", re.IGNORECASE),
    ),
    (
        "nutrient_enrichment",
        re.compile(r"\bnutrient\s+enrichment\b", re.IGNORECASE),
    ),
    ("eutrophication", re.compile(r"\beutrophication\b", re.IGNORECASE)),
    ("pollution", re.compile(r"\bpollution\b", re.IGNORECASE)),
    ("contaminant", re.compile(r"\bcontaminants?\b", re.IGNORECASE)),
    ("salinity_change", re.compile(r"\bsalinity\s+change\b", re.IGNORECASE)),
    (
        "freshwater_exposure",
        re.compile(r"\bfreshwater\s+exposure\b", re.IGNORECASE),
    ),
    (
        "heat_stress",
        re.compile(r"(?:高温|热胁迫|海洋热浪|水温升高|海温升高|异常海温)"),
    ),
    ("warming", re.compile(r"(?:海洋增温|海水增温|增温|变暖)")),
    ("acidification", re.compile(r"(?:海洋酸化|酸化|pH下降)")),
    ("hypoxia", re.compile(r"(?:低氧|缺氧|去氧化)")),
    ("eutrophication", re.compile(r"(?:富营养化|营养盐富集)")),
    ("pollution", re.compile(r"(?:污染|污染物)")),
    ("salinity_change", re.compile(r"(?:盐度变化|淡水暴露)")),
)

_FORWARD_RELATION_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("cause", re.compile(r"\bcaus(?:e|es|ed|ing)\b", re.IGNORECASE)),
    ("trigger", re.compile(r"\btrigger(?:s|ed|ing)?\b", re.IGNORECASE)),
    ("induce", re.compile(r"\binduc(?:e|es|ed|ing)\b", re.IGNORECASE)),
    (
        "drive",
        re.compile(r"\b(?:drive|drives|drove|driven|driving)\b", re.IGNORECASE),
    ),
    ("lead_to", re.compile(r"\b(?:lead|leads|led|leading)\s+to\b", re.IGNORECASE)),
    (
        "result_in",
        re.compile(
            r"\b(?:result|results|resulted|resulting)\s+in\b|\bresulting\b",
            re.IGNORECASE,
        ),
    ),
    ("promote", re.compile(r"\bpromot(?:e|es|ed|ing)\b", re.IGNORECASE)),
    (
        "exacerbate",
        re.compile(r"\bexacerbat(?:e|es|ed|ing)\b", re.IGNORECASE),
    ),
    ("erode", re.compile(r"\berod(?:e|es|ed|ing)\b", re.IGNORECASE)),
    ("inhibit", re.compile(r"\binhibit(?:s|ed|ing)?\b", re.IGNORECASE)),
    ("suppress", re.compile(r"\bsuppress(?:es|ed|ing)?\b", re.IGNORECASE)),
    ("impair", re.compile(r"\bimpair(?:s|ed|ing)?\b", re.IGNORECASE)),
    ("disrupt", re.compile(r"\bdisrupt(?:s|ed|ing)?\b", re.IGNORECASE)),
    ("reduce", re.compile(r"\breduc(?:e|es|ed|ing)\b", re.IGNORECASE)),
    ("cause", re.compile(r"(?:导致|造成|使得|致使)")),
    ("trigger", re.compile(r"(?:触发|引发)")),
    ("drive", re.compile(r"(?:驱动)")),
    ("promote", re.compile(r"(?:促进|加剧)")),
    ("inhibit", re.compile(r"(?:抑制|削弱|破坏|降低|减少)")),
)

_REVERSE_RELATION_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "caused_by",
        re.compile(r"\bcaused\s+by\b", re.IGNORECASE),
    ),
    (
        "triggered_by",
        re.compile(r"\btriggered\s+by\b", re.IGNORECASE),
    ),
    (
        "induced_by",
        re.compile(r"\binduced\s+by\b", re.IGNORECASE),
    ),
    (
        "driven_by",
        re.compile(r"\bdriven\s+by\b", re.IGNORECASE),
    ),
    (
        "attributed_to",
        re.compile(r"\b(?:is|are|was|were|been|being)?\s*attribut(?:ed|able)\s+to\b", re.IGNORECASE),
    ),
    ("caused_by", re.compile(r"(?:由|受到).{0,20}(?:导致|造成|触发|引发|驱动)")),
    ("attributed_to", re.compile(r"(?:归因于|由.{0,20}引起)")),
)

_RESPONSE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("bleaching", re.compile(r"\b(?:coral\s+)?bleach(?:ing|ed|es)?\b", re.IGNORECASE)),
    ("mortality", re.compile(r"\b(?:mass\s+)?mortality\b|\bdeath\b", re.IGNORECASE)),
    ("disease", re.compile(r"\bdisease(?:\s+onset)?\b", re.IGNORECASE)),
    (
        "symbiont_expulsion",
        re.compile(
            r"\b(?:expel|expels|expelled|expelling|lose|loses|lost|losing)\b"
            r".{0,60}\b(?:symbiotic\s+algae|zooxanthellae|symbionts?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "symbiont_loss",
        re.compile(
            r"\b(?:loss|expulsion)\s+of\s+(?:symbiotic\s+algae|zooxanthellae|symbionts?)\b",
            re.IGNORECASE,
        ),
    ),
    ("calcification", re.compile(r"\bcalcification\b", re.IGNORECASE)),
    ("photosynthesis", re.compile(r"\bphotosynth(?:esis|etic)\b", re.IGNORECASE)),
    ("metabolism", re.compile(r"\bmetaboli(?:sm|c)\b", re.IGNORECASE)),
    ("growth", re.compile(r"\bgrowth\b", re.IGNORECASE)),
    ("reproduction", re.compile(r"\breproduc(?:tion|tive)\b", re.IGNORECASE)),
    ("recruitment", re.compile(r"\brecruitment\b", re.IGNORECASE)),
    (
        "recovery",
        re.compile(r"\brecover(?:y|ies|ed|ing)\b(?!\s+windows?\b)", re.IGNORECASE),
    ),
    (
        "coral_cover_loss",
        re.compile(r"\b(?:coral\s+cover\s+loss|loss\s+of\s+coral\s+cover)\b", re.IGNORECASE),
    ),
    ("bleaching", re.compile(r"(?:珊瑚)?白化")),
    ("mortality", re.compile(r"(?:死亡|致死)")),
    ("disease", re.compile(r"(?:疾病|病害)")),
    ("symbiont_expulsion", re.compile(r"(?:排出|失去|丧失).{0,20}(?:共生藻|虫黄藻)")),
    ("calcification", re.compile(r"(?:钙化)")),
    ("photosynthesis", re.compile(r"(?:光合作用)")),
    ("metabolism", re.compile(r"(?:代谢)")),
    ("growth", re.compile(r"(?:生长)")),
    ("reproduction", re.compile(r"(?:繁殖)")),
    ("recruitment", re.compile(r"(?:补充|幼体招募)")),
    ("recovery", re.compile(r"(?:恢复)(?!窗口)")),
    ("coral_cover_loss", re.compile(r"(?:珊瑚覆盖率下降|珊瑚覆盖损失)")),
)

_CAUSAL_GUARD_RE = re.compile(
    r"\b(?:may|might|could|possibly|potentially)\b|"
    r"\b(?:do|does|did|is|are|was|were|has|have|had)\s+not\b|"
    r"\bno\s+evidence\b|\bnot\b|"
    r"(?:可能|或许|也许|并?未|尚未|没有|无证据)|"
    r"不(?:会|能)?\s*(?:导致|造成|触发|引发|驱动|促进|加剧|抑制|削弱|破坏)",
    re.IGNORECASE,
)


def _patterns(specs: Sequence[Tuple[str, str]]) -> Tuple[Tuple[str, re.Pattern[str]], ...]:
    return tuple((label, re.compile(pattern, re.IGNORECASE)) for label, pattern in specs)


_PHYSICAL_DRIVER_PATTERNS = _patterns((
    ("cloud_cover", r"\bcloud\s+cover\b|云量|云覆盖"),
    ("wind", r"\b(?:winds?|wind\s+stress)\b|风应力|风速"),
    ("heat_flux", r"\b(?:(?:air[–-]sea|surface|ocean)\s+)?heat\s+flux(?:es)?\b|热通量"),
    ("stratification", r"\b(?:upper[ -]ocean\s+|ocean\s+)?stratification\b|层化"),
    ("ocean_transport", r"\b(?:eddy\s+transport|ocean\s+(?:circulation|heat\s+transport)|upwelling|advection)\b|涡旋输运|海洋环流|上升流|平流"),
    ("radiation", r"\b(?:shortwave\s+radiation|radiative\s+forcing)\b|短波辐射|辐射强迫"),
    ("external_forcing", r"\b(?:anthropogenic\s+(?:forcing|warming)|greenhouse\s+(?:forcing|gases))\b|人为强迫|人为增温|温室气体"),
    ("climate_variability", r"\binternal\s+(?:climate\s+)?variability\b|内部气候变率|内部变率"),
))
_PHYSICAL_RESPONSE_PATTERNS = _patterns((
    ("shortwave_radiation", r"\b(?:downward\s+)?shortwave\s+radiation\b|短波辐射"),
    ("heat_loss", r"\b(?:(?:latent|sensible)\s+)?heat\s+loss\b|潜热损失|感热损失|热损失"),
    ("sea_temperature", r"\b(?:sea\s+surface\s+temperature(?:s|\s+anomal(?:y|ies))?|SST(?:\s+anomal(?:y|ies))?)\b|海表温度|海温"),
    ("ocean_heat_content", r"\bocean\s+heat\s+content\b|海洋热含量"),
    ("warming", r"\b(?:warming|cooling)\b|增温|变暖|冷却|降温"),
    ("marine_heatwave", r"\bmarine\s+heat\s*(?:waves?|extremes?)\b|海洋热浪"),
    ("stratification", r"\bstratification\b|层化"),
))
_PHYSICAL_FORWARD_PATTERNS = _FORWARD_RELATION_PATTERNS + _patterns((
    ("enhance", r"\benhanc(?:e|es|ed|ing)\b|增强"),
    ("amplify", r"\bamplif(?:y|ies|ied|ying)\b|放大"),
    ("increase", r"\bincreas(?:e|es|ed|ing)\b|增加"),
    ("sustain", r"\bsustain(?:s|ed|ing)?\b|维持"),
))
_PHYSICAL_REVERSE_PATTERNS = _REVERSE_RELATION_PATTERNS + _patterns((
    ("exacerbated_by", r"\bexacerbated\s+by\b"),
    ("amplified_by", r"\bamplified\s+by\b"),
    ("enhanced_by", r"\benhanced\s+by\b"),
))
_PHYSICAL_WEAK_RE = re.compile(
    r"\b(?:while|whereas|alongside|correlat\w*|associat\w*|compar\w*|risk)\b|"
    r"\bfollowed\s+by\b|\band\b|"
    r"(?:相关|伴随|比较|风险)|不(?:会|能)?\s*(?:增强|增加|放大|维持)",
    re.IGNORECASE,
)
_PHYSICAL_PASSIVE_RE = re.compile(
    r"\b(?:is|are|was|were|been|being)\s+(?:\w+\s+){0,2}$", re.IGNORECASE
)
_PHYSICAL_HYPOTHESIS_RE = re.compile(
    r"\b(?:hypothesis|hypothesi[sz](?:e|es|ed|ing)|assum(?:e|es|ed|ing)|"
    r"speculat(?:e|es|ed|ing)|if|whether)\b|假设|推测|如果", re.IGNORECASE
)


def normalized_evidence_text(item: Mapping[str, Any]) -> str:
    """Return the bounded normalized fields allowed for role classification."""
    values = [
        str(item.get("title") or ""),
        str(item.get("summary") or ""),
        " ".join(str(value) for value in item.get("keywords", []) if value),
    ]
    return ". ".join(" ".join(value.split()) for value in values if value).strip()


def join_normalized_evidence_text(items: Sequence[Mapping[str, Any]]) -> str:
    return ". ".join(
        value for value in (normalized_evidence_text(item) for item in items) if value
    )


def match_role_signals(
    text: str,
    role: str,
    *,
    extra_terms: Iterable[str] = (),
) -> List[str]:
    normalized = " ".join(str(text or "").split())
    if role == "foundation_mechanism":
        matches = _literal_matches(normalized, (*tuple(extra_terms), *MECHANISM_TERMS))
        matches.extend(_causal_chain_matches(normalized))
        matches.extend(_causal_chain_matches(
            normalized,
            driver_patterns=_PHYSICAL_DRIVER_PATTERNS,
            response_patterns=_PHYSICAL_RESPONSE_PATTERNS,
            forward_patterns=_PHYSICAL_FORWARD_PATTERNS,
            reverse_patterns=_PHYSICAL_REVERSE_PATTERNS,
            prefix="physical_causal_chain",
        ))
        return _deduplicate(matches)
    if role == "conflict_boundary":
        matches = _literal_matches(normalized, (*tuple(extra_terms), *CONFLICT_TERMS))
        matches.extend(
            match.group(0).strip()
            for pattern in _CONFLICT_PATTERNS
            for match in pattern.finditer(normalized)
        )
        return _deduplicate(matches)
    raise ValueError(f"Unsupported evidence-signal role: {role}")


def _literal_matches(text: str, terms: Iterable[str]) -> List[str]:
    folded = text.casefold()
    return _deduplicate(
        str(term).strip()
        for term in terms
        if str(term).strip() and str(term).strip().casefold() in folded
    )


def _causal_chain_matches(
    text: str,
    *,
    driver_patterns: Sequence[Tuple[str, re.Pattern[str]]] = _DRIVER_PATTERNS,
    response_patterns: Sequence[Tuple[str, re.Pattern[str]]] = _RESPONSE_PATTERNS,
    forward_patterns: Sequence[Tuple[str, re.Pattern[str]]] = _FORWARD_RELATION_PATTERNS,
    reverse_patterns: Sequence[Tuple[str, re.Pattern[str]]] = _REVERSE_RELATION_PATTERNS,
    prefix: str = "causal_chain",
) -> List[str]:
    signals: List[str] = []
    for clause in _CLAUSE_SPLIT_RE.split(text):
        clause = clause.strip()
        if not clause:
            continue
        drivers = _find_pattern_matches(clause, driver_patterns)
        responses = _find_pattern_matches(clause, response_patterns)
        if not drivers or not responses:
            continue
        forward = _find_pattern_matches(clause, forward_patterns)
        reverse = _find_pattern_matches(clause, reverse_patterns)
        max_span = 120 if _CJK_RE.search(clause) else 240
        for driver in drivers:
            for relation in forward:
                for response in responses:
                    if driver[1] < relation[1] < response[1]:
                        if prefix == "physical_causal_chain" and (
                            _PHYSICAL_WEAK_RE.search(clause[driver[2]:response[1]])
                            or _PHYSICAL_PASSIVE_RE.search(clause[driver[2]:relation[1]])
                            or any(driver[1] < other[1] and other[2] <= relation[1] for other in drivers)
                        ):
                            continue
                        signal = _causal_signal(clause, driver, relation, response, max_span,
                                                physical=prefix == "physical_causal_chain")
                        if signal:
                            signals.append(f"{prefix}:{driver[0]}|{relation[0]}|{response[0]}")
            for relation in reverse:
                for response in responses:
                    if response[1] < relation[1] < driver[1]:
                        if prefix == "physical_causal_chain" and (
                            _PHYSICAL_WEAK_RE.search(clause[response[2]:driver[1]])
                            or any(response[1] < other[1] and other[2] <= relation[1] for other in responses)
                        ):
                            continue
                        signal = _causal_signal(clause, response, relation, driver, max_span,
                                                physical=prefix == "physical_causal_chain")
                        if signal:
                            signals.append(
                                f"{prefix}:{driver[0]}|{relation[0]}|{response[0]}"
                            )
    return _deduplicate(signals)


def _find_pattern_matches(
    text: str,
    patterns: Sequence[Tuple[str, re.Pattern[str]]],
) -> List[Tuple[str, int, int]]:
    matches = [
        (label, match.start(), match.end())
        for label, pattern in patterns
        for match in pattern.finditer(text)
    ]
    return sorted(matches, key=lambda value: (value[1], value[2], value[0]))


def _causal_signal(
    clause: str,
    first: Tuple[str, int, int],
    relation: Tuple[str, int, int],
    last: Tuple[str, int, int],
    max_span: int,
    *,
    physical: bool = False,
) -> str:
    start = min(first[1], relation[1], last[1])
    end = max(first[2], relation[2], last[2])
    span = clause[start:end]
    guard_context = clause[max(0, start - 80):end]
    if (
        end - start > max_span
        or _CAUSAL_GUARD_RE.search(guard_context)
        or (physical and _PHYSICAL_HYPOTHESIS_RE.search(guard_context))
    ):
        return ""
    return f"causal_chain:{first[0]}|{relation[0]}|{last[0]}"


def _deduplicate(values: Iterable[str]) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values:
        normalized = " ".join(str(value or "").split())
        key = normalized.casefold()
        if normalized and key not in seen:
            seen.add(key)
            result.append(normalized)
    return result
