"""End-to-end orchestration for offline canonical cause induction."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Sequence

from diagnostic_assist.canonicalize import (
    CauseCanonicalizer,
    EmbeddingProvider,
    StubMultilingualEmbedder,
)
from diagnostic_assist.config import PipelineConfig
from diagnostic_assist.extract import CaseExtractor, StubBedrockExtractor
from diagnostic_assist.models import (
    CaseType,
    ExtractedCaseRecord,
    NormalizedCase,
    PipelineReport,
    RawCase,
)
from diagnostic_assist.normalize import normalize_case
from diagnostic_assist.triage import classify_case_type


def load_raw_cases(path: str | Path) -> list[RawCase]:
    """Load raw service cases from a JSON array file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON list of cases in {path}")
    return [RawCase.from_dict(item) for item in data]


class CanonicalCausePipeline:
    """Orchestrates normalization, triage, structured extraction, and cause canonicalization."""

    def __init__(
        self,
        config: PipelineConfig | None = None,
        extractor: CaseExtractor | None = None,
        embedder: EmbeddingProvider | None = None,
    ) -> None:
        self._config = config or PipelineConfig()
        self._extractor: CaseExtractor = extractor or StubBedrockExtractor()
        self._embedder: EmbeddingProvider = embedder or StubMultilingualEmbedder()
        self._canonicalizer = CauseCanonicalizer(
            config=self._config,
            embedder=self._embedder,
        )

    def run(self, cases: Sequence[RawCase]) -> PipelineReport:
        """Execute all pipeline stages on a batch of historical raw cases."""
        confirmed_records: list[ExtractedCaseRecord] = []
        confirmed_norms_by_id: dict[str, NormalizedCase] = {}
        provisional_pairs: list[tuple[NormalizedCase, ExtractedCaseRecord]] = []
        excluded_by_type: dict[str, list[dict[str, object]]] = defaultdict(list)

        for raw in cases:
            norm = normalize_case(raw, self._config)
            triage = classify_case_type(norm, self._config)
            extracted = self._extractor.extract(norm, triage)

            if triage.case_type == CaseType.TECHNICAL_CONFIRMED:
                confirmed_records.append(extracted)
                confirmed_norms_by_id[raw.case_id] = norm
            else:
                excluded_by_type[triage.case_type.value].append(
                    {
                        "case_id": raw.case_id,
                        "equipment_family": raw.equipment_family,
                        "equipment_type": raw.equipment_type,
                        "parts_replaced": list(raw.parts_replaced),
                        "reasons": list(triage.reasons),
                    }
                )
                if triage.case_type == CaseType.INCOMPLETE_PROVISIONAL:
                    provisional_pairs.append((norm, extracted))

        causes = self._canonicalizer.canonicalize(confirmed_records)
        provisional_matches = self._canonicalizer.match_provisional_cases(
            provisional_pairs,
            causes,
            confirmed_norms_by_id,
        )

        family_counts = Counter(c.equipment_family for c in causes)
        audit_summary: dict[str, object] = {
            "causes_total": len(causes),
            "causes_per_family": dict(sorted(family_counts.items())),
            "multilingual_merges": sum(
                1 for c in causes if "multilingual_merge" in c.audit_flags
            ),
            "cross_type_shared": sum(
                1 for c in causes if "cross_type_shared" in c.audit_flags
            ),
            "zero_part_technical_fixes": sum(
                1 for c in causes if "zero_part_technical_fix" in c.audit_flags
            ),
            "excluded_counts_by_type": {
                k: len(v) for k, v in sorted(excluded_by_type.items())
            },
        }

        return PipelineReport(
            total_cases=len(cases),
            confirmed_cases=len(confirmed_records),
            excluded_by_type=dict(sorted(excluded_by_type.items())),
            causes=causes,
            provisional_matches=provisional_matches,
            audit_summary=audit_summary,
        )
