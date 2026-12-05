"""Unit tests for deterministic pre-clustering case-type triage."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from diagnostic_assist.models import CaseType, RawCase
from diagnostic_assist.normalize import normalize_case
from diagnostic_assist.triage import classify_case_type

SAMPLE_CASES_PATH = Path(__file__).resolve().parents[1] / "sample_cases.json"


class TestTriage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        raw_list = json.loads(SAMPLE_CASES_PATH.read_text(encoding="utf-8"))
        cls.by_id = {item["case_id"]: RawCase.from_dict(item) for item in raw_list}

    def _triage(self, raw: RawCase) -> CaseType:
        return classify_case_type(normalize_case(raw)).case_type

    def test_sample_trap_exclusions(self) -> None:
        self.assertEqual(self._triage(self.by_id["C-49118"]), CaseType.NON_TECHNICAL)
        self.assertEqual(self._triage(self.by_id["C-49203"]), CaseType.UNIT_SWAP_CENSORED)
        self.assertEqual(self._triage(self.by_id["C-49301"]), CaseType.NO_FAULT_FOUND)
        self.assertEqual(self._triage(self.by_id["C-48801"]), CaseType.INCOMPLETE_PROVISIONAL)

    def test_sample_zero_part_technical_fixes_not_dropped(self) -> None:
        # C-48712 explicitly says "No oil leak found... No leak." — must NOT be tagged NFF.
        self.assertEqual(self._triage(self.by_id["C-48712"]), CaseType.TECHNICAL_CONFIRMED)
        self.assertEqual(self._triage(self.by_id["C-48590"]), CaseType.TECHNICAL_CONFIRMED)
        self.assertEqual(self._triage(self.by_id["C-48934"]), CaseType.TECHNICAL_CONFIRMED)

    def test_unseen_unit_swap_sku_excluded(self) -> None:
        raw = RawCase(
            case_id="C-SYN-SWAP",
            equipment_family="Water Chiller CH",
            equipment_type="CH-200",
            created_at="2026-04-02T09:00:00Z",
            language="en",
            customer_description="Chiller alarm on startup",
            technician_notes="Replaced complete unit per service contract.",
            parts_replaced=("SWAP-CH200",),
            resolution_text="Swapped machine.",
        )
        self.assertEqual(self._triage(raw), CaseType.UNIT_SWAP_CENSORED)

    def test_unseen_mixed_language_billing_excluded(self) -> None:
        raw = RawCase(
            case_id="C-SYN-BILL",
            equipment_family="Air Compressor CX",
            equipment_type="CX-450",
            created_at="2026-04-02T10:00:00Z",
            language="de",
            customer_description="Kunde ruft an wegen Rechnung; customer disputes the invoice.",
            technician_notes="Not a technical issue.",
            parts_replaced=(),
            resolution_text="Forwarded to billing.",
        )
        self.assertEqual(self._triage(raw), CaseType.NON_TECHNICAL)

    def test_unseen_provisional_pending_excluded(self) -> None:
        raw = RawCase(
            case_id="C-SYN-PEND",
            equipment_family="Aerial Platform AP",
            equipment_type="AP-120",
            created_at="2026-04-02T11:00:00Z",
            language="en",
            customer_description="Slow boom drop",
            technician_notes="Awaiting parts for hydraulic valve check, return visit required.",
            parts_replaced=(),
            resolution_text=None,
        )
        self.assertEqual(self._triage(raw), CaseType.INCOMPLETE_PROVISIONAL)

    def test_unseen_multilingual_nff_excluded_and_repair_guard_protects_real_fix(self) -> None:
        nff_de = RawCase(
            case_id="C-SYN-NFF-DE",
            equipment_family="Air Compressor CX",
            equipment_type="CX-450",
            created_at="2026-04-02T12:00:00Z",
            language="de",
            customer_description="Startet sporadisch nicht",
            technician_notes="Kein Fehler gefunden nach Probelauf.",
            parts_replaced=(),
            resolution_text="Kein Fehler gefunden.",
        )
        self.assertEqual(self._triage(nff_de), CaseType.NO_FAULT_FOUND)

        real_fix_with_negation = RawCase(
            case_id="C-SYN-REAL-FIX",
            equipment_family="Water Chiller CH",
            equipment_type="CH-200",
            created_at="2026-04-02T13:00:00Z",
            language="en",
            customer_description="Water under unit",
            technician_notes="No fault found on compressor; drain line was clogged and unblocked.",
            parts_replaced=(),
            resolution_text="Drain line unblocked.",
        )
        self.assertEqual(self._triage(real_fix_with_negation), CaseType.TECHNICAL_CONFIRMED)

    def test_incidental_pending_word_does_not_force_provisional(self) -> None:
        confirmed_with_pending = RawCase(
            case_id="C-SYN-PENDING-INCIDENTAL",
            equipment_family="Air Compressor CX",
            equipment_type="CX-450",
            created_at="2026-04-02T14:00:00Z",
            language="en",
            customer_description="High discharge temp E-207",
            technician_notes="Replaced worn valve plate; warranty credit pending manager review.",
            parts_replaced=("VALVEPLATE-CX",),
            resolution_text="Worn valve plate replaced.",
        )
        self.assertEqual(self._triage(confirmed_with_pending), CaseType.TECHNICAL_CONFIRMED)

        provisional_pending_parts = RawCase(
            case_id="C-SYN-PENDING-PARTS",
            equipment_family="Air Compressor CX",
            equipment_type="CX-450",
            created_at="2026-04-02T15:00:00Z",
            language="en",
            customer_description="Unit won't start",
            technician_notes="Pending parts from depot.",
            parts_replaced=(),
            resolution_text=None,
        )
        self.assertEqual(self._triage(provisional_pending_parts), CaseType.INCOMPLETE_PROVISIONAL)


if __name__ == "__main__":
    unittest.main()
