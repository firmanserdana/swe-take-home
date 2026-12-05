"""Command-line entry point to run canonical cause induction and print an audit report."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Sequence

from diagnostic_assist.models import PipelineReport
from diagnostic_assist.pipeline import CanonicalCausePipeline, load_raw_cases


def format_report(report: PipelineReport) -> str:
    """Format a ``PipelineReport`` into a concise, auditable text summary."""
    lines: list[str] = [
        "=== Diagnostic Assist: Canonical Cause Induction Report ===",
        (
            f"Cases processed: {report.total_cases} | "
            f"Confirmed technical: {report.confirmed_cases} | "
            f"Excluded: {report.total_cases - report.confirmed_cases} | "
            f"Canonical causes: {len(report.causes)}"
        ),
        "",
        "--- Excluded / Censored Cases (Never Polluting Canonical Cause Counts) ---",
    ]

    if not report.excluded_by_type:
        lines.append("  (none)")
    else:
        for case_type, entries in report.excluded_by_type.items():
            for entry in entries:
                parts = ", ".join(entry["parts_replaced"]) or "-"
                reasons = ", ".join(entry["reasons"])
                lines.append(
                    f"  [{case_type}] {entry['case_id']} ({entry['equipment_type']}) "
                    f"parts=[{parts}] reasons=[{reasons}]"
                )

    lines.extend(["", "--- Canonical Causes by Equipment Family ---"])
    by_family = defaultdict(list)
    for cause in report.causes:
        by_family[cause.equipment_family].append(cause)

    for family in sorted(by_family):
        lines.append(f"  * {family} ({len(by_family[family])} causes):")
        for cause in by_family[family]:
            parts = ", ".join(cause.primary_parts) or "NONE (zero-part fix)"
            cons = f" + consumables=[{', '.join(cause.consumable_parts)}]" if cause.consumable_parts else ""
            codes = f" codes=[{', '.join(cause.error_codes)}]" if cause.error_codes else ""
            flags = f" flags=[{', '.join(cause.audit_flags)}]" if cause.audit_flags else ""
            lines.append(
                f"    - {cause.cause_id}: \"{cause.label}\" "
                f"(n={len(cause.case_ids)}: {', '.join(cause.case_ids)})"
            )
            lines.append(
                f"      types=[{', '.join(cause.equipment_types)}] "
                f"langs=[{', '.join(cause.languages)}] "
                f"primary_parts=[{parts}]{cons}{codes}{flags}"
            )

    if report.provisional_matches:
        lines.extend(["", "--- Provisional Matches (Audit Visibility Only) ---"])
        for match in report.provisional_matches:
            lines.append(
                f"  {match.case_id} -> {match.nearest_cause_id} "
                f"(sim={match.similarity:.3f}): {match.note}"
            )

    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Run offline canonical cause induction on a JSON case corpus."
    )
    parser.add_argument(
        "cases_path",
        nargs="?",
        default="sample_cases.json",
        help="Path to the raw historical cases JSON file (default: sample_cases.json).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the full PipelineReport as formatted JSON instead of text.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    path = Path(args.cases_path)
    cases = load_raw_cases(path)
    report = CanonicalCausePipeline().run(cases)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
