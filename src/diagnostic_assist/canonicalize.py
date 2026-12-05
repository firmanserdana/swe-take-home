"""Family-scoped, part-anchored agglomerative canonicalization of extracted causes."""

from __future__ import annotations

import math
import re
import zlib
from collections import Counter, defaultdict
from typing import Protocol, Sequence

from diagnostic_assist.config import PipelineConfig
from diagnostic_assist.models import (
    AttributeState,
    CanonicalCause,
    CaseType,
    ExtractedCaseRecord,
    NormalizedCase,
    ProvisionalMatch,
)
from diagnostic_assist.normalize import fold_diacritics


class EmbeddingProvider(Protocol):
    """Protocol for dense text embeddings used in clustering and provisional matching."""

    def embed(self, text: str) -> tuple[float, ...]:
        """Return an L2-normalized embedding vector for the input text."""


_DOMAIN_CONCEPT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("concept_contactor", re.compile(r"\b(?:contactor|hauptschuetz)\b")),
    ("concept_ground_strap", re.compile(r"\b(?:ground\s+strap|earth\s+strap)\b")),
    ("concept_alternator", re.compile(r"\b(?:alternator|lichtmaschine)\b")),
    ("concept_battery", re.compile(r"\b(?:battery|batterie)\b")),
    ("concept_valve_plate", re.compile(r"\b(?:valve\s+plate|piastra\s+valvole)\b")),
    ("concept_reed_valve", re.compile(r"\b(?:reed\s+valve|reed)\b")),
    ("concept_conrod_bearing", re.compile(r"\b(?:connecting\s+rod|conrod|pleuellager)\b")),
    ("concept_bearing", re.compile(r"\b(?:bearing|lager)\b")),
    ("concept_intake_screen", re.compile(r"\b(?:intake\s+screen|air\s+screen)\b")),
    ("concept_obstruction", re.compile(r"\b(?:blocked|clogged|packed|obstructed)\b")),
    ("concept_rod_seal", re.compile(r"\b(?:rod\s+seal|seal\s+kit)\b")),
    ("concept_cylinder_barrel", re.compile(r"\b(?:cylinder\s+barrel|scored|verin\s+raye)\b")),
    ("concept_pump_seal", re.compile(r"\b(?:pump\s+(?:mechanical\s+)?seal|mechanical\s+seal)\b")),
    ("concept_condenser", re.compile(r"\bcondenser\b")),
    ("concept_pipe_fitting", re.compile(r"\b(?:compression\s+fitting|fitting)\b")),
    ("concept_condensate_drain", re.compile(r"\b(?:condensate\s+drain|drain\s+line)\b")),
    ("concept_schrader_valve", re.compile(r"\bschrader\b")),
    ("concept_refrigerant", re.compile(r"\b(?:refrigerant|r410a)\b")),
)


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


class StubMultilingualEmbedder:
    """Deterministic zero-dependency embedder simulating multilingual semantic vectors.

    Production replacement notes:
    - Call ``cohere.embed-multilingual-v3`` or ``amazon.titan-embed-text-v2:0`` via Amazon
      Bedrock (or self-hosted ``BAAI/bge-m3`` on ECS/SageMaker) to embed multilingual text
      into 1024-d normalized float vectors stored in PostgreSQL ``pgvector``.
    - This stub combines domain concept normalization, word unigrams/bigrams, and hashed
      character 4-grams using CRC32 feature hashing for deterministic offline clustering.
    """

    def __init__(self, dimensions: int = 256) -> None:
        self._dimensions = dimensions

    def embed(self, text: str) -> tuple[float, ...]:
        cleaned = re.sub(r"[^a-z0-9\s-]", " ", fold_diacritics(text).lower())
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            return (0.0,) * self._dimensions

        vec = [0.0] * self._dimensions

        def _add_feature(token: str, weight: float) -> None:
            digest = zlib.crc32(token.encode("utf-8"))
            idx = digest % self._dimensions
            sign = 1.0 if ((digest >> 16) & 1) == 0 else -1.0
            vec[idx] += sign * weight

        for concept, pat in _DOMAIN_CONCEPT_PATTERNS:
            if pat.search(cleaned):
                _add_feature(concept, 2.5)

        words = [w for w in cleaned.split() if len(w) > 1]
        for w in words:
            _add_feature(f"w:{w}", 1.4)
        for i in range(len(words) - 1):
            _add_feature(f"bi:{words[i]}_{words[i + 1]}", 1.1)

        compact = cleaned.replace(" ", "_")
        if len(compact) >= 4:
            for i in range(len(compact) - 3):
                _add_feature(f"c4:{compact[i : i + 4]}", 0.35)

        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            return (0.0,) * self._dimensions
        return tuple(v / norm for v in vec)


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", fold_diacritics(value).lower()).strip("-")
    return slug or "unnamed"


def _compute_part_idf(records: Sequence[ExtractedCaseRecord]) -> dict[str, float]:
    """Compute smoothed IDF weights over all parts within an equipment family."""
    n = len(records)
    doc_freq: Counter[str] = Counter()
    for rec in records:
        unique_parts = set(rec.primary_parts) | set(rec.consumable_parts)
        for part in unique_parts:
            doc_freq[part] += 1
    return {part: math.log((1.0 + n) / (1.0 + df)) + 1.0 for part, df in doc_freq.items()}


def _weighted_jaccard(
    parts_a: Sequence[str], parts_b: Sequence[str], weights: dict[str, float]
) -> float:
    set_a = set(parts_a)
    set_b = set(parts_b)
    if not set_a or not set_b:
        return 0.0
    union = set_a | set_b
    inter = set_a & set_b
    union_weight = sum(weights.get(p, 1.0) for p in union)
    if union_weight == 0.0:
        return 0.0
    inter_weight = sum(weights.get(p, 1.0) for p in inter)
    return inter_weight / union_weight


def _is_ruled_out_conflict(a: ExtractedCaseRecord, b: ExtractedCaseRecord) -> bool:
    """Return True if one record explicitly ruled out the other's confirmed cause."""
    cause_a = fold_diacritics(a.confirmed_cause_en or "").lower()
    cause_b = fold_diacritics(b.confirmed_cause_en or "").lower()
    parts_a = " ".join(a.primary_parts).lower()
    parts_b = " ".join(b.primary_parts).lower()

    for comp in a.ruled_out_components:
        comp_norm = fold_diacritics(comp).lower().strip()
        if not comp_norm:
            continue
        pat = re.compile(rf"\b{re.escape(comp_norm)}\b")
        if pat.search(cause_b) or pat.search(parts_b):
            return True

    for comp in b.ruled_out_components:
        comp_norm = fold_diacritics(comp).lower().strip()
        if not comp_norm:
            continue
        pat = re.compile(rf"\b{re.escape(comp_norm)}\b")
        if pat.search(cause_a) or pat.search(parts_a):
            return True

    return False


def compute_pair_similarity(
    a: ExtractedCaseRecord,
    b: ExtractedCaseRecord,
    vec_a: Sequence[float],
    vec_b: Sequence[float],
    part_idf: dict[str, float],
    config: PipelineConfig,
) -> float:
    """Compute family-scoped similarity combining primary-part anchors, semantics, and guards."""
    if a.equipment_family != b.equipment_family:
        return 0.0
    if _is_ruled_out_conflict(a, b):
        return 0.0

    sem = max(0.0, cosine_similarity(vec_a, vec_b))

    if a.primary_parts and b.primary_parts:
        part_sim = _weighted_jaccard(a.primary_parts, b.primary_parts, part_idf)
        if part_sim > 0.0:
            base = (
                config.shared_primary_part_weight * part_sim
                + config.semantic_weight * sem
            )
        else:
            # Disjoint primary parts (e.g., SEALKIT-BC-120 vs. CYL-BOOM-120): penalize heavily.
            base = max(0.0, sem - config.disjoint_primary_part_penalty)
    elif bool(a.primary_parts) != bool(b.primary_parts):
        # Prevent zero-part cleaning/retorque fixes from collapsing into part-replacement clusters.
        base = max(0.0, sem - config.disjoint_primary_part_penalty)
    else:
        # Both are zero-part technical fixes: rely purely on semantic cause similarity.
        base = sem

    consumable_jaccard = _weighted_jaccard(a.consumable_parts, b.consumable_parts, part_idf)
    consumable_bonus = min(config.consumable_part_bonus_cap, 0.08 * consumable_jaccard)
    return min(1.0, base + consumable_bonus)


_ACTION_ENDING_RE = re.compile(
    r"\b(?:replaced|getauscht|ersetzt|sostituit[ao]|remplace)\.?$",
    re.IGNORECASE,
)


class CauseCanonicalizer:
    """Clusters confirmed extracted cases within each equipment family into canonical causes."""

    def __init__(
        self,
        config: PipelineConfig | None = None,
        embedder: EmbeddingProvider | None = None,
    ) -> None:
        self._config = config or PipelineConfig()
        self._embedder = embedder or StubMultilingualEmbedder()

    def _select_cluster_label(
        self,
        members: Sequence[ExtractedCaseRecord],
        embeddings: dict[str, tuple[float, ...]],
    ) -> str:
        if len(members) == 1:
            return (members[0].confirmed_cause_en or "Unspecified technical cause").strip()

        def _rank_key(cand: ExtractedCaseRecord) -> tuple[int, float, int, int, str]:
            cand_label = (cand.confirmed_cause_en or "").strip()
            vec_c = embeddings[cand.case_id]
            avg_sim = sum(
                cosine_similarity(vec_c, embeddings[other.case_id])
                for other in members
                if other.case_id != cand.case_id
            ) / max(1, len(members) - 1)
            is_english = 1 if cand.language.lower() == "en" else 0
            is_cause_phrasing = 0 if _ACTION_ENDING_RE.search(cand_label) else 1
            return (
                is_english,
                round(avg_sim, 6),
                is_cause_phrasing,
                -len(cand_label),
                cand.case_id,
            )

        best = max(members, key=_rank_key)
        return (best.confirmed_cause_en or "Unspecified technical cause").strip()

    def canonicalize(
        self,
        confirmed_records: Sequence[ExtractedCaseRecord],
    ) -> tuple[CanonicalCause, ...]:
        """Group ``TECHNICAL_CONFIRMED`` records into family-scoped ``CanonicalCause`` clusters."""
        by_family: dict[str, list[ExtractedCaseRecord]] = defaultdict(list)
        for rec in confirmed_records:
            if rec.case_type == CaseType.TECHNICAL_CONFIRMED and rec.confirmed_cause_en:
                by_family[rec.equipment_family].append(rec)

        all_causes: list[CanonicalCause] = []
        used_ids: set[str] = set()

        for family in sorted(by_family):
            members = sorted(by_family[family], key=lambda r: r.case_id)
            part_idf = _compute_part_idf(members)
            embeddings = {
                rec.case_id: self._embedder.embed(rec.confirmed_cause_en or "")
                for rec in members
            }

            pair_sim: dict[tuple[str, str], float] = {}
            for i, rec_a in enumerate(members):
                for rec_b in members[i + 1 :]:
                    sim = compute_pair_similarity(
                        rec_a,
                        rec_b,
                        embeddings[rec_a.case_id],
                        embeddings[rec_b.case_id],
                        part_idf,
                        self._config,
                    )
                    pair_sim[(rec_a.case_id, rec_b.case_id)] = sim
                    pair_sim[(rec_b.case_id, rec_a.case_id)] = sim

            # Prototype naive average-linkage clustering: O(N_f^3) merge loop over an
            # O(N_f^2) pair dictionary. Fine for small batches / unit tests; production
            # builds a sparse k-NN graph via pgvector HNSW and clusters with Leiden or
            # fastcluster rather than materializing dense pairwise tables.
            clusters: list[list[ExtractedCaseRecord]] = [[rec] for rec in members]
            while len(clusters) > 1:
                best_pair: tuple[int, int] | None = None
                best_avg_sim = -1.0
                for i in range(len(clusters)):
                    for j in range(i + 1, len(clusters)):
                        c_i, c_j = clusters[i], clusters[j]
                        avg_sim = sum(
                            pair_sim[(a.case_id, b.case_id)] for a in c_i for b in c_j
                        ) / (len(c_i) * len(c_j))
                        if avg_sim > best_avg_sim:
                            best_avg_sim = avg_sim
                            best_pair = (i, j)

                if best_pair is None or best_avg_sim < self._config.merge_threshold:
                    break

                i, j = best_pair
                merged = clusters[i] + clusters[j]
                clusters = [
                    c for idx, c in enumerate(clusters) if idx not in (i, j)
                ] + [merged]

            family_attr_keys = sorted(
                {k for rec in members for k in rec.discriminating_attributes}
            )

            family_causes: list[CanonicalCause] = []
            for cluster in sorted(clusters, key=lambda c: min(r.case_id for r in c)):
                cluster_sorted = sorted(cluster, key=lambda r: r.case_id)
                label = self._select_cluster_label(cluster_sorted, embeddings)
                base_id = f"{_slugify(family)}::{_slugify(label)}"
                cause_id = base_id
                suffix = 2
                while cause_id in used_ids:
                    cause_id = f"{base_id}-{suffix}"
                    suffix += 1
                used_ids.add(cause_id)

                eq_types = tuple(sorted({r.equipment_type for r in cluster_sorted}))
                langs = tuple(sorted({r.language for r in cluster_sorted}))
                prim_parts = tuple(sorted({p for r in cluster_sorted for p in r.primary_parts}))
                cons_parts = tuple(sorted({p for r in cluster_sorted for p in r.consumable_parts}))
                err_codes = tuple(
                    sorted({c for r in cluster_sorted for c in r.intake_error_codes})
                )

                attr_counts: dict[str, dict[str, int]] = {}
                for attr_key in family_attr_keys:
                    counts = {state.value: 0 for state in AttributeState}
                    for rec in cluster_sorted:
                        state = rec.discriminating_attributes.get(
                            attr_key, AttributeState.UNKNOWN
                        )
                        counts[state.value] += 1
                    attr_counts[attr_key] = counts

                flags: list[str] = []
                if len(cluster_sorted) == 1:
                    flags.append("singleton")
                if not prim_parts:
                    flags.append("zero_part_technical_fix")
                if len(eq_types) > 1:
                    flags.append("cross_type_shared")
                if len(langs) > 1:
                    flags.append("multilingual_merge")
                if cons_parts:
                    flags.append("includes_consumable_part")

                family_causes.append(
                    CanonicalCause(
                        cause_id=cause_id,
                        equipment_family=family,
                        label=label,
                        case_ids=tuple(r.case_id for r in cluster_sorted),
                        equipment_types=eq_types,
                        languages=langs,
                        primary_parts=prim_parts,
                        consumable_parts=cons_parts,
                        error_codes=err_codes,
                        attribute_counts=attr_counts,
                        audit_flags=tuple(flags),
                    )
                )

            all_causes.extend(family_causes)

        return tuple(all_causes)

    def match_provisional_cases(
        self,
        provisional_pairs: Sequence[tuple[NormalizedCase, ExtractedCaseRecord]],
        causes: Sequence[CanonicalCause],
        confirmed_norms_by_id: dict[str, NormalizedCase],
    ) -> tuple[ProvisionalMatch, ...]:
        """Match incomplete/provisional cases to their nearest canonical cause for audit only."""
        causes_by_family: dict[str, list[CanonicalCause]] = defaultdict(list)
        for cause in causes:
            causes_by_family[cause.equipment_family].append(cause)

        cause_vectors: dict[str, tuple[float, ...]] = {}
        for cause in causes:
            member_snippets = [
                f"{confirmed_norms_by_id[cid].customer_description_norm} "
                f"{confirmed_norms_by_id[cid].technician_notes_norm}"
                for cid in cause.case_ids
                if cid in confirmed_norms_by_id
            ]
            prototype_text = " ".join([cause.label, *member_snippets])
            cause_vectors[cause.cause_id] = self._embedder.embed(prototype_text)

        matches: list[ProvisionalMatch] = []
        for norm, rec in provisional_pairs:
            candidates = causes_by_family.get(rec.equipment_family, [])
            if not candidates:
                matches.append(
                    ProvisionalMatch(
                        case_id=rec.case_id,
                        nearest_cause_id=None,
                        similarity=0.0,
                        note="No confirmed causes in equipment family; excluded from taxonomy.",
                    )
                )
                continue

            query_text = " ".join([*rec.intake_symptoms, norm.technician_notes_norm])
            query_vec = self._embedder.embed(query_text)
            scored = sorted(
                (
                    (cosine_similarity(query_vec, cause_vectors[c.cause_id]), c)
                    for c in candidates
                ),
                key=lambda item: item[0],
                reverse=True,
            )
            best_sim, best_cause = scored[0]
            matches.append(
                ProvisionalMatch(
                    case_id=rec.case_id,
                    nearest_cause_id=best_cause.cause_id,
                    similarity=round(best_sim, 4),
                    note=(
                        "Provisional/unconfirmed case excluded from canonical counts; "
                        f"nearest confirmed cause is '{best_cause.label}'."
                    ),
                )
            )
        return tuple(matches)
