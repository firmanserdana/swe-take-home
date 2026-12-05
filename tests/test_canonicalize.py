"""Unit tests for family-scoped, part-anchored cause canonicalization and anti-trap guards."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from diagnostic_assist.models import RawCase
from diagnostic_assist.pipeline import CanonicalCausePipeline

SAMPLE_CASES_PATH = Path(__file__).resolve().parents[1] / "sample_cases.json"


class TestCanonicalize(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        raw_list = json.loads(SAMPLE_CASES_PATH.read_text(encoding="utf-8"))
        cls.sample_cases = [RawCase.from_dict(item) for item in raw_list]
        cls.report = CanonicalCausePipeline().run(cls.sample_cases)
        cls.cluster_by_case = {
            cid: cause
            for cause in cls.report.causes
            for cid in cause.case_ids
        }

    def test_cross_lingual_and_cross_type_merges_on_sample_data(self) -> None:
        # EN + DE main contactor
        self.assertEqual(
            self.cluster_by_case["C-48211"].cause_id,
            self.cluster_by_case["C-48377"].cause_id,
        )
        # EN + IT valve plate
        self.assertEqual(
            self.cluster_by_case["C-48899"].cause_id,
            self.cluster_by_case["C-49266"].cause_id,
        )
        # EN + DE conrod bearing
        self.assertEqual(
            self.cluster_by_case["C-49402"].cause_id,
            self.cluster_by_case["C-49480"].cause_id,
        )
        # Cross-type CH-350 + CH-200 condenser pump seal
        pump_cause = self.cluster_by_case["C-49511"]
        self.assertEqual(pump_cause.cause_id, self.cluster_by_case["C-49590"].cause_id)
        self.assertEqual(pump_cause.equipment_types, ("CH-200", "CH-350"))

    def test_critical_non_merges_on_sample_data(self) -> None:
        # Ground strap (zero-part, ruled out contactor) must not merge with contactor
        self.assertNotEqual(
            self.cluster_by_case["C-48590"].cause_id,
            self.cluster_by_case["C-48211"].cause_id,
        )
        # Boom seal kit vs full boom cylinder replacement
        self.assertNotEqual(
            self.cluster_by_case["C-48604"].cause_id,
            self.cluster_by_case["C-48755"].cause_id,
        )
        # Valve plate (E-207) vs reed valve (err 207)
        self.assertNotEqual(
            self.cluster_by_case["C-48899"].cause_id,
            self.cluster_by_case["C-49437"].cause_id,
        )
        # Alternator vs battery
        self.assertNotEqual(
            self.cluster_by_case["C-49002"].cause_id,
            self.cluster_by_case["C-49040"].cause_id,
        )
        # Chiller pump seal vs fitting vs blocked condensate drain
        self.assertNotEqual(
            self.cluster_by_case["C-49511"].cause_id,
            self.cluster_by_case["C-49544"].cause_id,
        )
        self.assertNotEqual(
            self.cluster_by_case["C-49511"].cause_id,
            self.cluster_by_case["C-48712"].cause_id,
        )

    def test_unseen_consumable_only_overlap_does_not_merge_distinct_leaks(self) -> None:
        cases = [
            RawCase(
                case_id="C-SYN-SCHRADER",
                equipment_family="Water Chiller CH",
                equipment_type="CH-200",
                created_at="2026-04-03T08:00:00Z",
                language="en",
                customer_description="Short cycling, LP-01 on panel",
                technician_notes="Suction Schrader valve leaking refrigerant, replaced valve and recharged.",
                parts_replaced=("SCHRADER-SUC", "REFRIG-R410A"),
                resolution_text="Replaced leaking suction Schrader valve.",
            ),
            RawCase(
                case_id="C-SYN-EVAP",
                equipment_family="Water Chiller CH",
                equipment_type="CH-200",
                created_at="2026-04-03T09:00:00Z",
                language="en",
                customer_description="Short cycling, LP01 alarm",
                technician_notes="Evaporator coil pinhole refrigerant leak, replaced coil and recharged.",
                parts_replaced=("EVAP-COIL-200", "REFRIG-R410A"),
                resolution_text="Replaced leaking evaporator coil.",
            ),
        ]
        report = CanonicalCausePipeline().run(cases)
        self.assertEqual(len(report.causes), 2)

    def test_unseen_cross_family_word_collision_stays_separate(self) -> None:
        cases = [
            RawCase(
                case_id="C-SYN-CHILLER-COMP",
                equipment_family="Water Chiller CH",
                equipment_type="CH-200",
                created_at="2026-04-03T10:00:00Z",
                language="en",
                customer_description="Compressor rattling noise",
                technician_notes="Worn compressor valve plate replaced.",
                parts_replaced=("VALVEPLATE-CH",),
                resolution_text="Worn compressor valve plate replaced.",
            ),
            RawCase(
                case_id="C-SYN-AIR-COMP",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-03T11:00:00Z",
                language="en",
                customer_description="Compressor rattling noise",
                technician_notes="Worn compressor valve plate replaced.",
                parts_replaced=("VALVEPLATE-CX",),
                resolution_text="Worn compressor valve plate replaced.",
            ),
        ]
        report = CanonicalCausePipeline().run(cases)
        self.assertEqual(len(report.causes), 2)
        self.assertEqual(
            {c.equipment_family for c in report.causes},
            {"Water Chiller CH", "Air Compressor CX"},
        )

    def test_unseen_zero_part_semantic_fixes_merge_cleanly(self) -> None:
        cases = [
            RawCase(
                case_id="C-SYN-ZP-1",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-03T12:00:00Z",
                language="en",
                customer_description="Overheating under load",
                technician_notes="Intake screen packed with dust, cleaned screen.",
                parts_replaced=(),
                resolution_text="Blocked intake screen restricting airflow, cleaned.",
            ),
            RawCase(
                case_id="C-SYN-ZP-2",
                equipment_family="Air Compressor CX",
                equipment_type="CX-300",
                created_at="2026-04-03T13:00:00Z",
                language="en",
                customer_description="Runs hot",
                technician_notes="Air intake screen clogged with debris, cleaned.",
                parts_replaced=(),
                resolution_text="Clogged air intake screen restricting airflow, cleaned.",
            ),
        ]
        report = CanonicalCausePipeline().run(cases)
        self.assertEqual(len(report.causes), 1)
        self.assertEqual(report.causes[0].case_ids, ("C-SYN-ZP-1", "C-SYN-ZP-2"))
        self.assertIn("zero_part_technical_fix", report.causes[0].audit_flags)
        self.assertIn("cross_type_shared", report.causes[0].audit_flags)

    def test_unseen_ruled_out_veto_blocks_false_merge(self) -> None:
        cases = [
            RawCase(
                case_id="C-SYN-ALT",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-03T14:00:00Z",
                language="en",
                customer_description="Battery dead",
                technician_notes="Alternator not charging, replaced alternator.",
                parts_replaced=("ALT-450",),
                resolution_text="Alternator not charging.",
            ),
            RawCase(
                case_id="C-SYN-BELT",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-03T15:00:00Z",
                language="en",
                customer_description="Low charging voltage",
                technician_notes="Alternator tested OK. Tightened loose drive belt.",
                parts_replaced=(),
                resolution_text="Alternator belt slipping, tightened.",
            ),
        ]
        report = CanonicalCausePipeline().run(cases)
        self.assertEqual(len(report.causes), 2)

    def test_precautionary_same_part_swap_with_different_cause_does_not_merge(self) -> None:
        cases = [
            RawCase(
                case_id="C-SYN-CONT-REAL",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-04T08:00:00Z",
                language="en",
                customer_description="Unit won't start",
                technician_notes="Contactor coil open, replaced contactor.",
                parts_replaced=("CONTACTOR-M1",),
                resolution_text="Main contactor coil failure.",
            ),
            RawCase(
                case_id="C-SYN-CONT-PREC",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-04T09:00:00Z",
                language="en",
                customer_description="Intermittent shutdown",
                technician_notes="Loose power terminal block caused voltage drop; swapped contactor as precaution.",
                parts_replaced=("CONTACTOR-M1",),
                resolution_text="Loose power terminal block; swapped contactor as precaution.",
            ),
        ]
        report = CanonicalCausePipeline().run(cases)
        self.assertEqual(len(report.causes), 2)

    def test_superseded_sku_with_same_cause_merges(self) -> None:
        cases = [
            RawCase(
                case_id="C-SYN-VP-V1",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-04T10:00:00Z",
                language="en",
                customer_description="Overheating E-207",
                technician_notes="Valve plate worn, replaced.",
                parts_replaced=("VALVEPLATE-CX",),
                resolution_text="Worn compressor head valve plate.",
            ),
            RawCase(
                case_id="C-SYN-VP-V2",
                equipment_family="Air Compressor CX",
                equipment_type="CX-300",
                created_at="2026-04-04T11:00:00Z",
                language="en",
                customer_description="High discharge temp E207",
                technician_notes="Fitted revised valve plate SKU.",
                parts_replaced=("VALVEPLATE-CX-V2",),
                resolution_text="Worn compressor valve plate.",
            ),
        ]
        report = CanonicalCausePipeline().run(cases)
        self.assertEqual(len(report.causes), 1)
        self.assertEqual(report.causes[0].case_ids, ("C-SYN-VP-V1", "C-SYN-VP-V2"))
        self.assertIn("cross_type_shared", report.causes[0].audit_flags)

    def test_zero_semantic_similarity_cannot_merge_on_part_alone(self) -> None:
        class _ZeroEmbedder:
            def embed(self, text: str) -> tuple[float, ...]:
                return (0.0,) * 8

        contactor_pair = [
            c for c in self.sample_cases if c.case_id in ("C-48211", "C-48377")
        ]
        report = CanonicalCausePipeline(embedder=_ZeroEmbedder()).run(contactor_pair)
        self.assertEqual(len(report.causes), 2)

    def test_fallback_multilingual_cluster_prefers_english_cause_label(self) -> None:
        cases = [
            RawCase(
                case_id="C-SYN-EN-CONT",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-04T12:00:00Z",
                language="en",
                customer_description="Dead control panel",
                technician_notes="Replaced main contactor.",
                parts_replaced=("CONTACTOR-M1",),
                resolution_text="Replaced main contactor.",
            ),
            RawCase(
                case_id="C-SYN-DE-CONT",
                equipment_family="Air Compressor CX",
                equipment_type="CX-450",
                created_at="2026-04-04T13:00:00Z",
                language="de",
                customer_description="Keine Anzeige",
                technician_notes="Hauptschuetz defekt.",
                parts_replaced=("CONTACTOR-M1",),
                resolution_text="Hauptschuetz getauscht.",
            ),
        ]
        report = CanonicalCausePipeline().run(cases)
        self.assertEqual(len(report.causes), 1)
        self.assertEqual(report.causes[0].label, "Replaced main contactor")


if __name__ == "__main__":
    unittest.main()
