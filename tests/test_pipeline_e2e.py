"""End-to-end tests running the canonical cause induction pipeline and CLI on sample_cases.json."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from diagnostic_assist.cli import main as cli_main
from diagnostic_assist.models import CaseType
from diagnostic_assist.pipeline import CanonicalCausePipeline, load_raw_cases

SAMPLE_CASES_PATH = Path(__file__).resolve().parents[1] / "sample_cases.json"


class TestPipelineEndToEnd(unittest.TestCase):
    def test_full_sample_corpus_pipeline_invariants(self) -> None:
        raw_cases = load_raw_cases(SAMPLE_CASES_PATH)
        self.assertEqual(len(raw_cases), 22)

        report = CanonicalCausePipeline().run(raw_cases)

        self.assertEqual(report.total_cases, 22)
        self.assertEqual(report.confirmed_cases, 18)
        self.assertEqual(len(report.causes), 14)

        # Exactly 1 excluded case in each trap category
        self.assertEqual(
            set(report.excluded_by_type.keys()),
            {
                CaseType.INCOMPLETE_PROVISIONAL.value,
                CaseType.NON_TECHNICAL.value,
                CaseType.NO_FAULT_FOUND.value,
                CaseType.UNIT_SWAP_CENSORED.value,
            },
        )
        self.assertEqual(report.excluded_by_type[CaseType.INCOMPLETE_PROVISIONAL.value][0]["case_id"], "C-48801")
        self.assertEqual(report.excluded_by_type[CaseType.NON_TECHNICAL.value][0]["case_id"], "C-49118")
        self.assertEqual(report.excluded_by_type[CaseType.NO_FAULT_FOUND.value][0]["case_id"], "C-49301")
        self.assertEqual(report.excluded_by_type[CaseType.UNIT_SWAP_CENSORED.value][0]["case_id"], "C-49203")

        # Family counts
        self.assertEqual(
            report.audit_summary["causes_per_family"],
            {
                "Aerial Platform AP": 2,
                "Air Compressor CX": 8,
                "Water Chiller CH": 4,
            },
        )

        # Exact expected multi-case clusters
        multi_clusters = {
            cause.case_ids for cause in report.causes if len(cause.case_ids) > 1
        }
        self.assertEqual(
            multi_clusters,
            {
                ("C-48211", "C-48377"),
                ("C-48899", "C-49266"),
                ("C-49402", "C-49480"),
                ("C-49511", "C-49590"),
            },
        )

        # Provisional case C-48801 must NEVER be in any CanonicalCause, and must match seal wear
        all_canonical_case_ids = {
            cid for cause in report.causes for cid in cause.case_ids
        }
        self.assertNotIn("C-48801", all_canonical_case_ids)
        self.assertEqual(len(report.provisional_matches), 1)
        self.assertEqual(report.provisional_matches[0].case_id, "C-48801")
        self.assertEqual(
            report.provisional_matches[0].nearest_cause_id,
            "aerial-platform-ap::boom-cylinder-rod-seal-wear",
        )

    def test_cli_text_and_json_output(self) -> None:
        buf_text = io.StringIO()
        with redirect_stdout(buf_text):
            exit_code = cli_main([str(SAMPLE_CASES_PATH)])
        self.assertEqual(exit_code, 0)
        text_out = buf_text.getvalue()
        self.assertIn("Canonical causes: 14", text_out)
        self.assertIn("C-48801", text_out)

        buf_json = io.StringIO()
        with redirect_stdout(buf_json):
            exit_code_json = cli_main([str(SAMPLE_CASES_PATH), "--json"])
        self.assertEqual(exit_code_json, 0)
        parsed = json.loads(buf_json.getvalue())
        self.assertEqual(parsed["confirmed_cases"], 18)
        self.assertEqual(len(parsed["causes"]), 14)


if __name__ == "__main__":
    unittest.main()
