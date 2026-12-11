"""CLI for batch-converting a directory of Spinnaker pipeline JSON files."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.batch import convert_directory


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert all Spinnaker pipeline JSON files in a directory to Harness CD YAML."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=PROJECT_ROOT / "data" / "spinnaker",
        help="Directory containing Spinnaker pipeline JSON files.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "out" / "batch",
        help="Directory to write converted YAML files, batch_report.json, and review_queue.json.",
    )
    parser.add_argument(
        "--pattern",
        type=str,
        default="*.json",
        help="Glob pattern for input pipeline files (default: *.json).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Number of worker threads for batch conversion.",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Optional confidence threshold override.",
    )
    parser.add_argument(
        "--extract-templates",
        action="store_true",
        help="Extract reusable Harness step templates across converted pipelines.",
    )
    args = parser.parse_args()

    summary = convert_directory(
        args.input_dir,
        pattern=args.pattern,
        output_dir=args.output_dir,
        max_workers=args.workers,
        confidence_threshold=args.threshold,
        extract_templates=args.extract_templates,
    )

    print(
        f"Batch complete: total={summary.total}, converted={summary.converted}, "
        f"needs_review={summary.needs_review}, failed={summary.failed}, "
        f"avg_confidence={summary.avg_confidence:.2f}, elapsed={summary.elapsed_seconds:.3f}s"
    )
    print(f"Artifacts written to: {args.output_dir}")
    return 0 if summary.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
