"""Deterministic case-type triage separating technical diagnoses from corpus traps."""

from __future__ import annotations

import re

from diagnostic_assist.config import PipelineConfig
from diagnostic_assist.models import CaseType, NormalizedCase, TriageDecision

_NON_TECHNICAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bnot a technical issue\b", re.IGNORECASE),
    re.compile(r"\bforwarded to billing\b", re.IGNORECASE),
    re.compile(r"\bdisput(?:es|ed|ing)?\s+(?:the\s+)?invoice\b", re.IGNORECASE),
    re.compile(r"\bbilling\s+(?:dispute|issue|inquiry|team|department)\b", re.IGNORECASE),
    re.compile(r"\bcallback\s+from\s+(?:the\s+)?account\s+manager\b", re.IGNORECASE),
)

_UNIT_SWAP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bswapped\s+(?:out\s+)?complete\s+unit\b", re.IGNORECASE),
    re.compile(r"\breplaced\s+(?:complete\s+|whole\s+)?unit\s+under\s+warranty\b", re.IGNORECASE),
    re.compile(r"\bdid\s+not\s+strip\s+down\b", re.IGNORECASE),
    re.compile(r"\bcomplete\s+unit\s+(?:swap|replacement)\b", re.IGNORECASE),
)

_PROVISIONAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\btemporary\s+(?:fix|repair|patch)\b", re.IGNORECASE),
    re.compile(r"\b(?:ordered|order)\s+[a-z0-9\s-]*?(?:kit|part|valve|seal|bearing)\b", re.IGNORECASE),
    re.compile(r"\bto\s+rebook\b", re.IGNORECASE),
    re.compile(r"\bawaiting\s+parts?\b", re.IGNORECASE),
    re.compile(
        r"\bpending\s+(?:parts?|repair|inspection|return\s+visit|rebook(?:ing)?|approval|diagnosis)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\breturn\s+visit\s+required\b", re.IGNORECASE),
    re.compile(r"\bto\s+be\s+confirmed\b", re.IGNORECASE),
)

_NFF_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bno\s+fault\s+found\b", re.IGNORECASE),
    re.compile(r"\bno\s+fault\s+detected\b", re.IGNORECASE),
    re.compile(r"\bkein\s+fehler\s+gefunden\b", re.IGNORECASE),
    re.compile(r"\baucun\s+defaut\b", re.IGNORECASE),
    re.compile(r"\bnessun\s+guasto\b", re.IGNORECASE),
    re.compile(r"\b(?:unable|could\s+not|cannot)\s+to?\s*reproduce\b", re.IGNORECASE),
    re.compile(r"\bran\b[^.]{0,40}\bwithout\s+fault\b", re.IGNORECASE),
    re.compile(r"\bnff\b", re.IGNORECASE),
)

_REPAIR_ACTION_GUARD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:cleared|cleaned|retorqued|tightened|adjusted|unblocked|flushed|repaired)\b", re.IGNORECASE),
    re.compile(r"\bremoved\s+debris\b", re.IGNORECASE),
    re.compile(r"\btreated\s+corrosion\b", re.IGNORECASE),
    re.compile(r"\b(?:blocked|clogged|loose)\b", re.IGNORECASE),
)


def _matching_reasons(text: str, patterns: tuple[re.Pattern[str], ...], prefix: str) -> tuple[str, ...]:
    reasons: list[str] = []
    for pat in patterns:
        match = pat.search(text)
        if match:
            reasons.append(f"{prefix}:{match.group(0).strip().lower()}")
    return tuple(reasons)


def classify_case_type(
    norm: NormalizedCase, config: PipelineConfig | None = None
) -> TriageDecision:
    """Classify a normalized case before clustering to prevent trap pollution.

    Strict precedence:
    1. NON_TECHNICAL (billing/administrative cases with zero parts replaced).
    2. UNIT_SWAP_CENSORED (whole-unit SKU or skipped teardown under warranty).
    3. INCOMPLETE_PROVISIONAL (unconfirmed temporary fix / missing resolution).
    4. NO_FAULT_FOUND (explicit NFF with no parts AND no physical repair action —
       explicitly prevents false-NFF on zero-part fixes like C-48712 'No leak.
       Blocked condensate drain line, cleared.').
    5. TECHNICAL_CONFIRMED.

    Note: billing, unit-swap, and provisional rules are English-focused (while NFF covers
    EN/DE/FR/IT); in production, multilingual triage is verified by Bedrock extraction.
    """
    cfg = config or PipelineConfig()
    res_text = norm.resolution_text_norm or ""
    tech_and_res = f"{norm.technician_notes_norm} {res_text}".strip()
    all_text = f"{norm.customer_description_norm} {tech_and_res}".strip()

    # 1. Billing / administrative
    if not norm.tagged_parts:
        non_tech_reasons = _matching_reasons(all_text, _NON_TECHNICAL_PATTERNS, "non_technical")
        if non_tech_reasons:
            return TriageDecision(
                case_type=CaseType.NON_TECHNICAL,
                reasons=non_tech_reasons,
                confidence=cfg.triage_rule_confidence,
            )

    # 2. Whole-unit warranty swap (cause censored)
    if norm.unit_swap_parts or _matching_reasons(tech_and_res, _UNIT_SWAP_PATTERNS, "unit_swap"):
        reasons = [f"unit_swap_sku:{p}" for p in norm.unit_swap_parts]
        reasons.extend(_matching_reasons(tech_and_res, _UNIT_SWAP_PATTERNS, "unit_swap_phrase"))
        return TriageDecision(
            case_type=CaseType.UNIT_SWAP_CENSORED,
            reasons=tuple(dict.fromkeys(reasons)),
            confidence=cfg.triage_rule_confidence,
        )

    # 3. Incomplete / provisional (temp fix, awaiting parts, missing resolution without repair)
    provisional_reasons = _matching_reasons(tech_and_res, _PROVISIONAL_PATTERNS, "provisional")
    missing_resolution = norm.resolution_text_norm is None or not norm.resolution_text_norm.strip()
    has_repair_action = bool(_matching_reasons(tech_and_res, _REPAIR_ACTION_GUARD_PATTERNS, "repair"))
    if provisional_reasons and (missing_resolution or not norm.primary_parts):
        reasons = list(provisional_reasons)
        if missing_resolution:
            reasons.append("missing_resolution_text")
        return TriageDecision(
            case_type=CaseType.INCOMPLETE_PROVISIONAL,
            reasons=tuple(dict.fromkeys(reasons)),
            confidence=cfg.triage_rule_confidence,
        )
    if missing_resolution and not norm.primary_parts and not has_repair_action:
        return TriageDecision(
            case_type=CaseType.INCOMPLETE_PROVISIONAL,
            reasons=("missing_resolution_text", "no_confirmed_repair_action"),
            confidence=cfg.triage_default_confidence,
        )

    # 4. No fault found (protected by the physical-repair-action guard)
    if not norm.primary_parts:
        nff_reasons = _matching_reasons(tech_and_res, _NFF_PATTERNS, "nff")
        if nff_reasons and not has_repair_action:
            return TriageDecision(
                case_type=CaseType.NO_FAULT_FOUND,
                reasons=nff_reasons,
                confidence=cfg.triage_rule_confidence,
            )

    # 5. Confirmed technical root cause (includes zero-part fixes like C-48590, C-48712, C-48934)
    confirm_reasons: list[str] = []
    if norm.primary_parts:
        confirm_reasons.append(f"primary_parts:{','.join(norm.primary_parts)}")
    if has_repair_action:
        confirm_reasons.append("zero_part_or_verified_repair_action")
    if not confirm_reasons:
        confirm_reasons.append("resolved_technical_case")
    return TriageDecision(
        case_type=CaseType.TECHNICAL_CONFIRMED,
        reasons=tuple(confirm_reasons),
        confidence=cfg.triage_default_confidence,
    )
