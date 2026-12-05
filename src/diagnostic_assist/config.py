"""Centralized configuration and documented thresholds for canonical cause induction."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PipelineConfig:
    """Explicit configuration parameters for normalization, triage, and canonicalization.

    Every numeric weight and threshold lives here rather than inline in logic so each
    decision can be inspected, defended, and tuned against a time-split validation set.
    """

    default_numeric_error_prefix: str = "E"
    """Default fault-code prefix applied when notes mention a bare number with an error keyword
    (e.g., 'err 207' -> 'E-207'). Tune per OEM controller manual if a family defaults to 'F'."""

    known_error_code_prefixes: tuple[str, ...] = ("E", "LP", "HP", "F", "AL", "OC", "OT")
    """Recognized controller alarm/error prefixes. Deliberately excludes model prefixes
    ('CX', 'AP', 'CH'), case ID prefixes ('C'), and refrigerant designators ('R')."""

    unit_swap_part_prefixes: tuple[str, ...] = ("UNIT-", "SWAP-", "EXCH-", "COMPLETE-UNIT-")
    """SKU prefixes indicating whole-unit replacement where root cause is censored."""

    consumable_part_prefixes: tuple[str, ...] = (
        "REFRIG-",
        "OIL-",
        "COOLANT-",
        "LUBE-",
        "GREASE-",
        "SEALANT-",
        "CLEANER-",
    )
    """SKU prefixes for consumables/fluids. Downweighted during clustering so shared
    consumables (e.g., REFRIG-R410A) never collapse distinct leak locations together."""

    merge_threshold: float = 0.62
    """Average-linkage cosine/anchor similarity threshold within an equipment family.
    - Too high (>0.80): paraphrases and cross-lingual descriptions fail to merge.
    - Too low (<0.45): distinct faults on the same subsystem (e.g., seal kit vs. full cylinder)
      collapse together. Tuned on a stratified validation set via B-cubed F1."""

    shared_primary_part_weight: float = 0.65
    """Weight assigned to IDF-weighted primary-part Jaccard similarity when both records
    have primary parts replaced. Balances physical part identity with semantic cause text."""

    semantic_weight: float = 0.35
    """Weight assigned to multilingual semantic cause embedding similarity when both records
    have primary parts replaced. Satisfies shared_primary_part_weight + semantic_weight == 1.0."""

    disjoint_primary_part_penalty: float = 0.35
    """Penalty subtracted from semantic similarity when records have incompatible part
    profiles (either disjoint primary parts like VALVEPLATE-CX vs. REED-CX, or one zero-part
    cleaning fix vs. one part replacement).
    - Too high (>0.60): prevents merging true duplicates when a part SKU was superseded.
    - Too low (<0.15): lets high lexical overlap merge different components (e.g., boom leak)."""

    consumable_part_bonus_cap: float = 0.08
    """Maximum similarity boost from sharing a consumable part SKU. Deliberately far below
    merge_threshold so consumables act only as a minor tie-breaker."""

    triage_rule_confidence: float = 0.95
    """Confidence assigned to explicit deterministic triage rules (billing, unit swap, NFF)."""

    triage_default_confidence: float = 0.85
    """Default confidence for cases passing all exclusion filters into TECHNICAL_CONFIRMED."""
