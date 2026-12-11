"""CLI to extract reusable Harness step templates across converted YAML files."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.templates import extract_templates_from_dir


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract reusable Harness Step Templates from converted YAML pipelines."
    )
    parser.add_argument(
        "--yaml-dir",
        type=Path,
        required=True,
        help="Directory containing converted Harness YAML files.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to write templates/, rewritten/, and template_report.json.",
    )
    parser.add_argument(
        "--min-occurrences",
        type=int,
        default=2,
        help="Minimum number of pipelines sharing a step type before extracting a template.",
    )
    args = parser.parse_args()

    report = extract_templates_from_dir(
        args.yaml_dir,
        output_dir=args.output_dir or args.yaml_dir,
        min_occurrences=args.min_occurrences,
    )
    print(
        f"Scanned {report.total_pipelines_scanned} pipelines; "
        f"extracted {report.templates_extracted} reusable template(s)."
    )
    for tpl in report.templates:
        print(
            f"- {tpl.identifier} ({tpl.stage_type}/{tpl.step_type}): "
            f"{tpl.occurrence_count} occurrences across {len(tpl.pipelines)} pipelines"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
