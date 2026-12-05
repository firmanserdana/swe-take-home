"""Structured diagnostic extraction contract, production Bedrock prompt/schema, and stub."""

from __future__ import annotations

import re
from typing import Any, Protocol

from diagnostic_assist.models import (
    AttributeState,
    CaseType,
    ExtractedCaseRecord,
    NormalizedCase,
    TriageDecision,
)

EXTRACTION_SYSTEM_PROMPT: str = """You are a field-service diagnostic data extraction engine.
Given a historical service case (in EN, DE, FR, IT, or mixed languages), output strict JSON
conforming to the extraction schema.

CRITICAL RULES:
1. INTAKE VS. RESOLUTION SEPARATION:
   - Extract `intake_symptoms` ONLY from `customer_description`. Never copy technician corrections
     into `intake_symptoms` (e.g., if the customer reported an "oil puddle" that turned out to be
     condensate, `intake_symptoms` must still capture the reported oil puddle so live search
     matches future misreported calls).
   - Extract `confirmed_cause_en` ONLY from `technician_notes` and `resolution_text`. Translate to
     concise canonical English root-cause phrasing (e.g., "Main contactor coil failure"). Return
     null if case_type is not TECHNICAL_CONFIRMED.
2. NEGATION & RULED-OUT EVIDENCE:
   - List any component explicitly tested and cleared in `ruled_out_components` (e.g.,
     "Contactor tested OK" -> ["contactor"]; "Battery itself tested serviceable" -> ["battery"]).
3. THREE-VALUED MNAR ATTRIBUTES:
   - For each discriminating attribute, emit PRESENT only if explicitly confirmed, ABSENT only if
     explicitly negated ("no error codes", "1 drop/min" -> severe leak ABSENT), and UNKNOWN if not
     mentioned. NEVER infer ABSENT from silence.
"""

EXTRACTION_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": [
        "intake_symptoms",
        "confirmed_cause_en",
        "ruled_out_components",
        "discriminating_attributes",
        "extraction_confidence",
    ],
    "properties": {
        "intake_symptoms": {
            "type": "array",
            "items": {"type": "string"},
            "description": "English-normalized symptom phrases observed strictly from customer_description.",
        },
        "confirmed_cause_en": {
            "type": ["string", "null"],
            "description": "Canonical English root cause from technician_notes/resolution_text, or null if non-confirmed.",
        },
        "ruled_out_components": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Components explicitly tested good or ruled out in technician notes.",
        },
        "discriminating_attributes": {
            "type": "object",
            "additionalProperties": {
                "type": "string",
                "enum": ["PRESENT", "ABSENT", "UNKNOWN"],
            },
        },
        "extraction_confidence": {
            "type": "number",
            "minimum": 0.0,
            "maximum": 1.0,
        },
    },
}


class CaseExtractor(Protocol):
    """Protocol for extracting structured diagnostic records from normalized cases."""

    def extract(self, norm: NormalizedCase, triage: TriageDecision) -> ExtractedCaseRecord:
        """Extract split intake/resolution facts from a normalized and triaged case."""


# Simulated structured Bedrock outputs for the 22 sample cases so the prototype runs
# deterministically offline without API credentials. Notice case_type, parts, and
# error_codes still come from live normalize.py and triage.py execution.
_SAMPLE_LLM_OUTPUTS: dict[str, dict[str, Any]] = {
    "C-48211": {
        "intake_symptoms": ("unit won't start", "no lights on control panel"),
        "confirmed_cause_en": "Main contactor coil failure",
        "ruled_out_components": (),
        "attributes": {
            "panel_dead": AttributeState.PRESENT,
            "error_code_present": AttributeState.UNKNOWN,
            "recurring_issue": AttributeState.UNKNOWN,
        },
        "confidence": 0.96,
    },
    "C-48377": {
        "intake_symptoms": ("unit won't start", "no display on panel"),
        "confirmed_cause_en": "Main contactor failure",
        "ruled_out_components": (),
        "attributes": {
            "panel_dead": AttributeState.PRESENT,
            "error_code_present": AttributeState.UNKNOWN,
            "recurring_issue": AttributeState.UNKNOWN,
        },
        "confidence": 0.95,
    },
    "C-48590": {
        "intake_symptoms": ("no crank", "dead panel"),
        "confirmed_cause_en": "Loose and corroded frame ground strap",
        "ruled_out_components": ("contactor",),
        "attributes": {
            "panel_dead": AttributeState.PRESENT,
            "error_code_present": AttributeState.UNKNOWN,
            "recurring_issue": AttributeState.UNKNOWN,
        },
        "confidence": 0.95,
    },
    "C-48604": {
        "intake_symptoms": ("oil leak from boom cylinder", "slow drip 1 drop per minute"),
        "confirmed_cause_en": "Boom cylinder rod seal wear",
        "ruled_out_components": (),
        "attributes": {
            "leak_severe_under_pressure": AttributeState.ABSENT,
        },
        "confidence": 0.95,
    },
    "C-48712": {
        "intake_symptoms": ("reported puddle of oil under machine",),
        "confirmed_cause_en": "Blocked chiller condensate drain line",
        "ruled_out_components": ("oil leak",),
        "attributes": {
            "leak_severe_under_pressure": AttributeState.UNKNOWN,
            "leak_cold_side": AttributeState.UNKNOWN,
        },
        "confidence": 0.96,
    },
    "C-48755": {
        "intake_symptoms": ("major hydraulic leak at boom cylinder", "puddle under machine"),
        "confirmed_cause_en": "Scored boom cylinder barrel leaking under load",
        "ruled_out_components": (),
        "attributes": {
            "leak_severe_under_pressure": AttributeState.PRESENT,
        },
        "confidence": 0.95,
    },
    "C-48801": {
        "intake_symptoms": ("hydraulic leak at boom cylinder", "slow drip 1 drop per minute"),
        "confirmed_cause_en": None,
        "ruled_out_components": (),
        "attributes": {
            "leak_severe_under_pressure": AttributeState.ABSENT,
        },
        "confidence": 0.90,
    },
    "C-48899": {
        "intake_symptoms": ("overheating after 20 minutes", "high pressure alarm E-207", "rattling noise from compressor head"),
        "confirmed_cause_en": "Worn compressor head valve plate",
        "ruled_out_components": (),
        "attributes": {
            "error_code_present": AttributeState.PRESENT,
            "overheating": AttributeState.PRESENT,
            "rattling_noise": AttributeState.PRESENT,
        },
        "confidence": 0.96,
    },
    "C-48934": {
        "intake_symptoms": ("machine overheats under load", "no error codes displayed"),
        "confirmed_cause_en": "Clogged cooling intake screen restricting airflow",
        "ruled_out_components": (),
        "attributes": {
            "error_code_present": AttributeState.ABSENT,
            "overheating": AttributeState.PRESENT,
        },
        "confidence": 0.96,
    },
    "C-49002": {
        "intake_symptoms": ("battery dead repeatedly", "third time this month"),
        "confirmed_cause_en": "Alternator not charging",
        "ruled_out_components": ("battery",),
        "attributes": {
            "recurring_issue": AttributeState.PRESENT,
            "panel_dead": AttributeState.UNKNOWN,
        },
        "confidence": 0.96,
    },
    "C-49040": {
        "intake_symptoms": ("unit dead on arrival", "will not power up"),
        "confirmed_cause_en": "Failed starter battery",
        "ruled_out_components": ("charging system", "alternator"),
        "attributes": {
            "panel_dead": AttributeState.PRESENT,
            "recurring_issue": AttributeState.UNKNOWN,
        },
        "confidence": 0.95,
    },
    "C-49118": {
        "intake_symptoms": ("billing invoice dispute",),
        "confirmed_cause_en": None,
        "ruled_out_components": (),
        "attributes": {},
        "confidence": 0.98,
    },
    "C-49203": {
        "intake_symptoms": ("rattling noise from compressor head at high load",),
        "confirmed_cause_en": None,
        "ruled_out_components": (),
        "attributes": {
            "rattling_noise": AttributeState.PRESENT,
        },
        "confidence": 0.94,
    },
    "C-49266": {
        "intake_symptoms": ("compressor overheats after 20 minutes", "metallic noise", "display shows E-207"),
        "confirmed_cause_en": "Worn compressor valve plate",
        "ruled_out_components": (),
        "attributes": {
            "error_code_present": AttributeState.PRESENT,
            "overheating": AttributeState.PRESENT,
            "rattling_noise": AttributeState.PRESENT,
        },
        "confidence": 0.95,
    },
    "C-49301": {
        "intake_symptoms": ("machine won't start", "happens most mornings when cold"),
        "confirmed_cause_en": None,
        "ruled_out_components": (),
        "attributes": {
            "error_code_present": AttributeState.ABSENT,
            "cold_ambient_only": AttributeState.PRESENT,
        },
        "confidence": 0.95,
    },
    "C-49355": {
        "intake_symptoms": ("chiller short cycling", "compressor cuts out after 2-3 minutes", "panel shows LP-01"),
        "confirmed_cause_en": "Suction line Schrader valve refrigerant leak",
        "ruled_out_components": (),
        "attributes": {
            "error_code_present": AttributeState.PRESENT,
            "short_cycling": AttributeState.PRESENT,
        },
        "confidence": 0.95,
    },
    "C-49402": {
        "intake_symptoms": ("loud knocking noise from cylinder 1 under load",),
        "confirmed_cause_en": "Worn cylinder connecting rod bearing",
        "ruled_out_components": (),
        "attributes": {
            "knocking_noise": AttributeState.PRESENT,
            "error_code_present": AttributeState.UNKNOWN,
        },
        "confidence": 0.96,
    },
    "C-49437": {
        "intake_symptoms": ("knocking noise from cylinder 2", "display flashed E-207 once"),
        "confirmed_cause_en": "Broken cylinder reed valve",
        "ruled_out_components": (),
        "attributes": {
            "knocking_noise": AttributeState.PRESENT,
            "error_code_present": AttributeState.PRESENT,
        },
        "confidence": 0.95,
    },
    "C-49480": {
        "intake_symptoms": ("knocking noise in cylinder", "louder under load"),
        "confirmed_cause_en": "Worn cylinder connecting rod bearing",
        "ruled_out_components": (),
        "attributes": {
            "knocking_noise": AttributeState.PRESENT,
            "error_code_present": AttributeState.UNKNOWN,
        },
        "confidence": 0.95,
    },
    "C-49511": {
        "intake_symptoms": ("water spraying from hot side", "under pressure"),
        "confirmed_cause_en": "Failed condenser water pump mechanical seal",
        "ruled_out_components": (),
        "attributes": {
            "leak_severe_under_pressure": AttributeState.PRESENT,
            "leak_cold_side": AttributeState.ABSENT,
        },
        "confidence": 0.96,
    },
    "C-49544": {
        "intake_symptoms": ("slow water drip on cold water side",),
        "confirmed_cause_en": "Corroded chilled water return compression fitting",
        "ruled_out_components": (),
        "attributes": {
            "leak_severe_under_pressure": AttributeState.ABSENT,
            "leak_cold_side": AttributeState.PRESENT,
        },
        "confidence": 0.96,
    },
    "C-49590": {
        "intake_symptoms": ("water leaking from machine",),
        "confirmed_cause_en": "Condenser water pump mechanical seal weep",
        "ruled_out_components": (),
        "attributes": {
            "leak_severe_under_pressure": AttributeState.PRESENT,
            "leak_cold_side": AttributeState.UNKNOWN,
        },
        "confidence": 0.94,
    },
}

_RULED_OUT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b([a-z][a-z\s]{2,28}?)\s+(?:itself\s+)?tested\s+(?:ok|okay|good|serviceable)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b([a-z][a-z\s]{2,24}?)\s+(?:ok|okay|intact)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bno\s+([a-z][a-z\s]{2,24}?)\s+found\b",
        re.IGNORECASE,
    ),
)

_NEGATED_SENTENCE_RE = re.compile(
    r"\b(?:tested\s+(?:ok|okay|good|serviceable)|no\s+[a-z\s]+found)\b",
    re.IGNORECASE,
)


def _fallback_extract(norm: NormalizedCase, triage: TriageDecision) -> dict[str, Any]:
    """General heuristic extractor for unseen cases not in the simulated Bedrock cache."""
    cust_sentences = tuple(
        s.strip() for s in re.split(r"[.;!?]+", norm.customer_description_norm) if s.strip()
    )
    ruled_out: list[str] = []
    for pat in _RULED_OUT_PATTERNS:
        for match in pat.finditer(norm.technician_notes_norm):
            comp = re.sub(r"^(?:the|a|an)\s+", "", match.group(1).strip().lower())
            if comp and comp not in ruled_out:
                ruled_out.append(comp)

    confirmed_cause: str | None = None
    if triage.case_type == CaseType.TECHNICAL_CONFIRMED:
        if norm.resolution_text_norm and norm.resolution_text_norm.strip():
            confirmed_cause = norm.resolution_text_norm.strip().rstrip(".")
        else:
            positive_clauses = [
                s.strip()
                for s in re.split(r"[.;!?]+", norm.technician_notes_norm)
                if s.strip() and not _NEGATED_SENTENCE_RE.search(s)
            ]
            confirmed_cause = (
                positive_clauses[0]
                if positive_clauses
                else norm.technician_notes_norm.strip().rstrip(".")
            )

    all_text = f"{norm.customer_description_norm} {norm.technician_notes_norm}".lower()
    attrs: dict[str, AttributeState] = {}
    if norm.error_codes:
        attrs["error_code_present"] = AttributeState.PRESENT
    elif "no error code" in all_text or "no codes" in all_text:
        attrs["error_code_present"] = AttributeState.ABSENT

    if any(tok in all_text for tok in ("again", "third time", "recurring", "keeps happening")):
        attrs["recurring_issue"] = AttributeState.PRESENT

    if any(tok in all_text for tok in ("under pressure", "spraying", "heavy leak", "continuous leak")):
        attrs["leak_severe_under_pressure"] = AttributeState.PRESENT
    elif any(tok in all_text for tok in ("1 drop", "slow drip", "drops per minute")):
        attrs["leak_severe_under_pressure"] = AttributeState.ABSENT

    if "cold side" in all_text or "cold water side" in all_text:
        attrs["leak_cold_side"] = AttributeState.PRESENT
    elif "hot side" in all_text:
        attrs["leak_cold_side"] = AttributeState.ABSENT

    return {
        "intake_symptoms": cust_sentences or (norm.customer_description_norm.strip(),),
        "confirmed_cause_en": confirmed_cause,
        "ruled_out_components": tuple(ruled_out),
        "attributes": attrs,
        "confidence": 0.78,
    }


class StubBedrockExtractor:
    """Stubbed LLM extractor conforming to the production ``CaseExtractor`` protocol.

    Production replacement notes:
    - Backfill (100k cases): write normalized JSONL shards to S3 and run AWS Bedrock Batch
      Inference (e.g., Claude Haiku / Nova Lite) using ``EXTRACTION_SYSTEM_PROMPT`` and
      ``EXTRACTION_JSON_SCHEMA`` enforced via structured tool/output schema validation.
    - Daily incremental (~500 cases/day): triggered via SQS -> AWS Lambda calling Bedrock
      Converse API with exponential backoff, DLQ replay, and schema validation.
    - Quality gate: monitor extraction agreement (Cohen's kappa) against a stratified
      hand-labelled golden set and alert on null-cause spikes or schema drift.
    """

    def extract(self, norm: NormalizedCase, triage: TriageDecision) -> ExtractedCaseRecord:
        raw = norm.raw
        cached = _SAMPLE_LLM_OUTPUTS.get(raw.case_id)
        if cached is not None:
            payload = cached
            source = "stub_bedrock_sample_cache"
        else:
            payload = _fallback_extract(norm, triage)
            source = "stub_bedrock_rule_fallback"

        confirmed_cause = (
            payload["confirmed_cause_en"]
            if triage.case_type == CaseType.TECHNICAL_CONFIRMED
            else None
        )

        return ExtractedCaseRecord(
            case_id=raw.case_id,
            equipment_family=raw.equipment_family,
            equipment_type=raw.equipment_type,
            language=raw.language,
            case_type=triage.case_type,
            intake_symptoms=tuple(payload["intake_symptoms"]),
            intake_error_codes=norm.intake_error_codes,
            confirmed_cause_en=confirmed_cause,
            ruled_out_components=tuple(payload["ruled_out_components"]),
            primary_parts=norm.primary_parts,
            consumable_parts=norm.consumable_parts,
            discriminating_attributes=dict(payload["attributes"]),
            extraction_confidence=float(payload["confidence"]),
            extractor_source=source,
        )
