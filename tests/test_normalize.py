"""Unit tests for multilingual folding, error-code normalization, shorthand expansion, and part tagging."""

from __future__ import annotations

import unittest

from diagnostic_assist.config import PipelineConfig
from diagnostic_assist.models import PartRole, RawCase
from diagnostic_assist.normalize import (
    expand_shorthand,
    extract_and_normalize_error_codes,
    fold_diacritics,
    normalize_case,
    tag_parts,
)


class TestNormalize(unittest.TestCase):
    def setUp(self) -> None:
        self.config = PipelineConfig()

    def test_error_code_variants_normalize_consistently(self) -> None:
        samples = [
            "High pressure alarm showing E-207 on display",
            "Sul display appare E207",
            "Display flashed err 207 once but cleared",
        ]
        for text in samples:
            norm, codes = extract_and_normalize_error_codes(text, self.config)
            self.assertEqual(codes, ("E-207",), msg=f"Failed on: {text}")
            self.assertIn("E-207", norm)

    def test_non_e_prefixes_and_unseen_codes(self) -> None:
        norm_lp, codes_lp = extract_and_normalize_error_codes("Panel shows LP01 and LP-01", self.config)
        self.assertEqual(codes_lp, ("LP-01",))
        self.assertNotIn("LP01", norm_lp)

        norm_err, codes_err = extract_and_normalize_error_codes("Controller threw err 404", self.config)
        self.assertEqual(codes_err, ("E-404",))
        self.assertIn("E-404", norm_err)

        norm_hp, codes_hp = extract_and_normalize_error_codes("System stopped on fault HP02", self.config)
        self.assertEqual(codes_hp, ("HP-02",))
        self.assertIn("HP-02", norm_hp)

    def test_measurements_models_and_romance_words_not_misparsed_as_error_codes(self) -> None:
        text = (
            "CX-450 unit C-48211 cylinder 2 ran 20 minutes at 1500rpm, 118C, "
            "12.1V and 8.4V with R410A; errore e 20 minuti."
        )
        norm, codes = extract_and_normalize_error_codes(text, self.config)
        self.assertEqual(codes, ())
        self.assertEqual(norm, text)

    def test_shorthand_expansion_and_temp_disambiguation(self) -> None:
        desc, _ = expand_shorthand("hyd. lk @ boom cyl, ~1 drp/min")
        self.assertEqual(desc, "hydraulic leak at boom cylinder, ~1 drops per minute")

        notes, rules = expand_shorthand("temp fix w/ sealant, ordered seal kit, cust to rebook")
        self.assertEqual(
            notes,
            "temporary fix with sealant, ordered seal kit, customer to rebook",
        )
        self.assertIn("temp_fix", rules)
        self.assertIn("w_slash", rules)

        ambient, _ = expand_shorthand("Log ambient temp and discharge temp; temps normal")
        self.assertEqual(
            ambient,
            "Log ambient temperature and discharge temperature; temperatures normal",
        )

    def test_shorthand_does_not_corrupt_part_skus(self) -> None:
        expanded, _ = expand_shorthand("Replaced CYL-BOOM-120 and ALT-450 w/o issues")
        self.assertIn("CYL-BOOM-120", expanded)
        self.assertIn("ALT-450", expanded)
        self.assertIn("without issues", expanded)

    def test_diacritic_folding_matches_ascii_transliterations(self) -> None:
        self.assertEqual(fold_diacritics("Hauptschütz"), "Hauptschuetz")
        self.assertEqual(fold_diacritics("Klopfgeräusch fühlbar"), "Klopfgeraeusch fuehlbar")
        self.assertEqual(fold_diacritics("vérin de flèche rayé remplacé"), "verin de fleche raye remplace")
        self.assertEqual(fold_diacritics("pressure fuel puddle"), "pressure fuel puddle")

    def test_part_role_tagging(self) -> None:
        tagged = tag_parts(("UNIT-CX450", "REFRIG-R410A", "SCHRADER-SUC"), self.config)
        roles = {p.code: p.role for p in tagged}
        self.assertEqual(roles["UNIT-CX450"], PartRole.UNIT_SWAP)
        self.assertEqual(roles["REFRIG-R410A"], PartRole.CONSUMABLE)
        self.assertEqual(roles["SCHRADER-SUC"], PartRole.PRIMARY)

    def test_normalize_case_separates_intake_error_codes(self) -> None:
        raw = RawCase(
            case_id="C-SYN-1",
            equipment_family="Air Compressor CX",
            equipment_type="CX-450",
            created_at="2026-04-01T10:00:00Z",
            language="en",
            customer_description="Overheating with err 207",
            technician_notes="Stored code LP01 during bench test",
            parts_replaced=("VALVEPLATE-CX",),
            resolution_text="Replaced valve plate.",
        )
        norm = normalize_case(raw, self.config)
        self.assertEqual(norm.intake_error_codes, ("E-207",))
        self.assertEqual(norm.error_codes, ("E-207", "LP-01"))


if __name__ == "__main__":
    unittest.main()
