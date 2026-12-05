"""Multilingual text folding, error-code normalization, shorthand expansion, and part tagging."""

from __future__ import annotations

import re
import unicodedata

from diagnostic_assist.config import PipelineConfig
from diagnostic_assist.models import NormalizedCase, PartRole, RawCase, TaggedPart

_GERMAN_UMLAUT_MAP = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "Ä": "Ae",
        "Ö": "Oe",
        "Ü": "Ue",
        "ß": "ss",
    }
)

_ERROR_KEYWORD_PATTERN = (
    r"(?:err(?:or)?|fault|alarm|code|fehler|errore|defaut|codice)"
)


def fold_diacritics(text: str) -> str:
    """Fold German umlauts and Romance diacritics into ASCII-comparable text.

    Maps German umlauts to their standard digraph equivalents (e.g., 'Hauptschütz' ->
    'Hauptschuetz') before NFKD combining-mark removal so ASCII-transliterated notes
    match native-diacritic notes without altering English vocabulary.
    """
    expanded = text.translate(_GERMAN_UMLAUT_MAP)
    decomposed = unicodedata.normalize("NFKD", expanded)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def extract_and_normalize_error_codes(
    text: str, config: PipelineConfig
) -> tuple[str, tuple[str, ...]]:
    """Normalize controller error-code variants into canonical '<PREFIX>-<DIGITS>' tokens.

    Handles both keyword-prefixed bare numbers (e.g. 'err 207' -> 'E-207',
    'fault HP02' -> 'HP-02') and standalone prefixed codes ('E207', 'LP-01'), while
    ignoring measurements, dates, equipment models, and cylinder indices.
    """
    if not text:
        return "", ()

    prefixes_alt = "|".join(
        sorted((re.escape(p) for p in config.known_error_code_prefixes), key=len, reverse=True)
    )
    found_codes: list[str] = []

    def _record(code: str) -> str:
        if code not in found_codes:
            found_codes.append(code)
        return code

    # Pass 1: explicit keyword + optional prefix + digits (no space between prefix and
    # digits so Romance conjunctions like Italian 'errore e 20 minuti' stay safe).
    kw_regex = re.compile(
        rf"\b(?P<kw>{_ERROR_KEYWORD_PATTERN})[.:#]?\s+"
        rf"(?:(?P<prefix>{prefixes_alt})-?)?(?P<digits>\d{{2,4}})\b",
        flags=re.IGNORECASE,
    )

    def _replace_kw(match: re.Match[str]) -> str:
        kw = match.group("kw")
        prefix = (match.group("prefix") or config.default_numeric_error_prefix).upper()
        digits = match.group("digits")
        canonical = _record(f"{prefix}-{digits}")
        return f"{kw} {canonical}"

    normalized = kw_regex.sub(_replace_kw, text)

    # Pass 2: standalone known prefix + optional hyphen + digits (no bare space so
    # Romance words like Italian 'e 20 minuti' are never misparsed as error codes).
    standalone_regex = re.compile(
        rf"(?<![A-Za-z0-9.-])(?P<prefix>{prefixes_alt})-?(?P<digits>\d{{2,4}})(?![A-Za-z0-9.])",
        flags=re.IGNORECASE,
    )

    def _replace_standalone(match: re.Match[str]) -> str:
        prefix = match.group("prefix").upper()
        digits = match.group("digits")
        return _record(f"{prefix}-{digits}")

    normalized = standalone_regex.sub(_replace_standalone, normalized)
    return normalized, tuple(found_codes)


_SHORTHAND_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "temp_fix",
        re.compile(r"(?<![A-Za-z0-9-])temp\.?\s+(fix|repair|patch|seal)\b", re.IGNORECASE),
        r"temporary \1",
    ),
    (
        "temps",
        re.compile(r"(?<![A-Za-z0-9-])temps(?![A-Za-z0-9-])", re.IGNORECASE),
        "temperatures",
    ),
    (
        "temp",
        re.compile(
            r"(?<![A-Za-z0-9-])temp\.?(?!\s+(?:fix|repair|patch|seal)\b)(?![A-Za-z0-9-])",
            re.IGNORECASE,
        ),
        "temperature",
    ),
    (
        "hyd",
        re.compile(r"(?<![A-Za-z0-9-])hyd\.?(?![A-Za-z0-9-])", re.IGNORECASE),
        "hydraulic",
    ),
    (
        "lk",
        re.compile(r"(?<![A-Za-z0-9-])lk(?![A-Za-z0-9-])", re.IGNORECASE),
        "leak",
    ),
    (
        "cyl",
        re.compile(r"(?<![A-Za-z0-9-])cyl\.?(?![A-Za-z0-9-])", re.IGNORECASE),
        "cylinder",
    ),
    (
        "drp_min",
        re.compile(r"(?<![A-Za-z0-9-])drps?/min\b", re.IGNORECASE),
        "drops per minute",
    ),
    (
        "w_o",
        re.compile(r"(?<![A-Za-z0-9_-])w/o(?=\s|$|[.,;])", re.IGNORECASE),
        "without",
    ),
    (
        "w_slash",
        re.compile(r"(?<![A-Za-z0-9_-])w/(?=\s|$)", re.IGNORECASE),
        "with",
    ),
    (
        "cust",
        re.compile(r"(?<![A-Za-z0-9-])cust\.?(?![A-Za-z0-9-])", re.IGNORECASE),
        "customer",
    ),
    (
        "conrod",
        re.compile(r"(?<![A-Za-z0-9-])conrod(?![A-Za-z0-9-])", re.IGNORECASE),
        "connecting rod",
    ),
    (
        "at_sym",
        re.compile(r"(?<!\S)@(?!\S)"),
        "at",
    ),
)


def expand_shorthand(text: str) -> tuple[str, tuple[str, ...]]:
    """Expand common field-technician abbreviations while preserving SKU identifiers."""
    if not text:
        return "", ()

    expanded_rules: list[str] = []
    current = text
    for name, pattern, replacement in _SHORTHAND_RULES:
        updated, count = pattern.subn(replacement, current)
        if count > 0:
            expanded_rules.append(name)
            current = updated

    # Collapse duplicate horizontal whitespace introduced by expansion.
    current = re.sub(r"[ \t]{2,}", " ", current).strip()
    return current, tuple(expanded_rules)


def tag_parts(parts: tuple[str, ...], config: PipelineConfig) -> tuple[TaggedPart, ...]:
    """Classify part SKUs into PRIMARY component, CONSUMABLE, or UNIT_SWAP."""
    tagged: list[TaggedPart] = []
    for raw_part in parts:
        code = raw_part.strip().upper()
        if not code:
            continue
        if code.startswith(config.unit_swap_part_prefixes):
            role = PartRole.UNIT_SWAP
        elif code.startswith(config.consumable_part_prefixes):
            role = PartRole.CONSUMABLE
        else:
            role = PartRole.PRIMARY
        tagged.append(TaggedPart(code=code, role=role))
    return tuple(tagged)


def _normalize_field(
    text: str, config: PipelineConfig
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    folded = fold_diacritics(text)
    with_codes, codes = extract_and_normalize_error_codes(folded, config)
    expanded, rules = expand_shorthand(with_codes)
    return expanded, codes, rules


def normalize_case(raw: RawCase, config: PipelineConfig | None = None) -> NormalizedCase:
    """Apply diacritic folding, error-code normalization, shorthand expansion, and part tagging."""
    cfg = config or PipelineConfig()

    cust_norm, cust_codes, cust_rules = _normalize_field(raw.customer_description, cfg)
    tech_norm, tech_codes, tech_rules = _normalize_field(raw.technician_notes, cfg)

    res_norm: str | None = None
    res_codes: tuple[str, ...] = ()
    res_rules: tuple[str, ...] = ()
    if raw.resolution_text is not None:
        res_norm, res_codes, res_rules = _normalize_field(raw.resolution_text, cfg)

    all_codes = tuple(dict.fromkeys([*cust_codes, *tech_codes, *res_codes]))
    all_rules = tuple(dict.fromkeys([*cust_rules, *tech_rules, *res_rules]))

    return NormalizedCase(
        raw=raw,
        customer_description_norm=cust_norm,
        technician_notes_norm=tech_norm,
        resolution_text_norm=res_norm,
        error_codes=all_codes,
        intake_error_codes=cust_codes,
        tagged_parts=tag_parts(raw.parts_replaced, cfg),
        expanded_shorthand=all_rules,
    )
