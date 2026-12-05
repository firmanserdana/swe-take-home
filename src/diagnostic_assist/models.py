"""Typed domain models for the offline canonical cause induction pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any


class CaseType(str, Enum):
    """Triage classification controlling whether a closed case enters the cause taxonomy."""

    TECHNICAL_CONFIRMED = "TECHNICAL_CONFIRMED"
    INCOMPLETE_PROVISIONAL = "INCOMPLETE_PROVISIONAL"
    UNIT_SWAP_CENSORED = "UNIT_SWAP_CENSORED"
    NO_FAULT_FOUND = "NO_FAULT_FOUND"
    NON_TECHNICAL = "NON_TECHNICAL"


class PartRole(str, Enum):
    """Role of a part SKU in root-cause identification."""

    PRIMARY = "PRIMARY"
    CONSUMABLE = "CONSUMABLE"
    UNIT_SWAP = "UNIT_SWAP"


class AttributeState(str, Enum):
    """Three-valued attribute representation to avoid Missing-Not-At-Random bias."""

    PRESENT = "PRESENT"
    ABSENT = "ABSENT"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class RawCase:
    """Raw service case record matching the historical corpus JSON schema."""

    case_id: str
    equipment_family: str
    equipment_type: str
    created_at: str
    language: str
    customer_description: str
    technician_notes: str
    parts_replaced: tuple[str, ...]
    resolution_text: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RawCase:
        """Construct a ``RawCase`` from a decoded JSON object."""
        parts = data.get("parts_replaced") or []
        return cls(
            case_id=str(data["case_id"]),
            equipment_family=str(data["equipment_family"]),
            equipment_type=str(data["equipment_type"]),
            created_at=str(data.get("created_at", "")),
            language=str(data.get("language", "unknown")),
            customer_description=str(data.get("customer_description") or ""),
            technician_notes=str(data.get("technician_notes") or ""),
            parts_replaced=tuple(str(p) for p in parts),
            resolution_text=(
                None if data.get("resolution_text") is None else str(data["resolution_text"])
            ),
        )


@dataclass(frozen=True)
class TaggedPart:
    """Normalized part SKU paired with its diagnostic anchor role."""

    code: str
    role: PartRole


@dataclass(frozen=True)
class NormalizedCase:
    """Case text and metadata after multilingual folding, code normalization, and shorthand expansion."""

    raw: RawCase
    customer_description_norm: str
    technician_notes_norm: str
    resolution_text_norm: str | None
    error_codes: tuple[str, ...]
    intake_error_codes: tuple[str, ...]
    tagged_parts: tuple[TaggedPart, ...]
    expanded_shorthand: tuple[str, ...]

    @property
    def primary_parts(self) -> tuple[str, ...]:
        """Return deduplicated PRIMARY part codes preserving order."""
        return tuple(
            dict.fromkeys(p.code for p in self.tagged_parts if p.role == PartRole.PRIMARY)
        )

    @property
    def consumable_parts(self) -> tuple[str, ...]:
        """Return deduplicated CONSUMABLE part codes preserving order."""
        return tuple(
            dict.fromkeys(p.code for p in self.tagged_parts if p.role == PartRole.CONSUMABLE)
        )

    @property
    def unit_swap_parts(self) -> tuple[str, ...]:
        """Return deduplicated UNIT_SWAP part codes preserving order."""
        return tuple(
            dict.fromkeys(p.code for p in self.tagged_parts if p.role == PartRole.UNIT_SWAP)
        )


@dataclass(frozen=True)
class TriageDecision:
    """Output of deterministic pre-extraction case triage."""

    case_type: CaseType
    reasons: tuple[str, ...]
    confidence: float


@dataclass(frozen=True)
class ExtractedCaseRecord:
    """Structured diagnostic extraction separating intake observations from resolution evidence."""

    case_id: str
    equipment_family: str
    equipment_type: str
    language: str
    case_type: CaseType
    intake_symptoms: tuple[str, ...]
    intake_error_codes: tuple[str, ...]
    confirmed_cause_en: str | None
    ruled_out_components: tuple[str, ...]
    primary_parts: tuple[str, ...]
    consumable_parts: tuple[str, ...]
    discriminating_attributes: dict[str, AttributeState]
    extraction_confidence: float
    extractor_source: str


@dataclass(frozen=True)
class CanonicalCause:
    """Clustered canonical root cause scoped to a single equipment family."""

    cause_id: str
    equipment_family: str
    label: str
    case_ids: tuple[str, ...]
    equipment_types: tuple[str, ...]
    languages: tuple[str, ...]
    primary_parts: tuple[str, ...]
    consumable_parts: tuple[str, ...]
    error_codes: tuple[str, ...]
    attribute_counts: dict[str, dict[str, int]]
    audit_flags: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-friendly dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class ProvisionalMatch:
    """Audit mapping of an incomplete/provisional case to its nearest canonical cause."""

    case_id: str
    nearest_cause_id: str | None
    similarity: float
    note: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-friendly dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class PipelineReport:
    """Complete auditable output of running canonical cause induction on a case batch."""

    total_cases: int
    confirmed_cases: int
    excluded_by_type: dict[str, list[dict[str, Any]]]
    causes: tuple[CanonicalCause, ...]
    provisional_matches: tuple[ProvisionalMatch, ...]
    audit_summary: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the full report to JSON-compatible primitives."""
        return {
            "total_cases": self.total_cases,
            "confirmed_cases": self.confirmed_cases,
            "excluded_by_type": self.excluded_by_type,
            "causes": [cause.to_dict() for cause in self.causes],
            "provisional_matches": [match.to_dict() for match in self.provisional_matches],
            "audit_summary": self.audit_summary,
        }
