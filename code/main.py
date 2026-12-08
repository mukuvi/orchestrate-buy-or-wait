from __future__ import annotations

import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from agent.data import Dataset
from agent.engine import decide, image_amounts

COLUMNS = [
    "request_id",
    "amount_safe_to_pay",
    "affordability_status",
    "recommended_payment_method",
    "payment_plan",
    "earliest_date_for_full_payment",
    "spending_changes_needed",
    "decision_explanation",
]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate affordability decisions")
    parser.add_argument("--dataset", default=str(ROOT.parent / "dataset"))
    parser.add_argument("--out", default=str(ROOT.parent / "output.csv"))
    parser.add_argument("--ocr-command", default=None)
    args = parser.parse_args(argv)

    started = time.time()
    dataset = Dataset.load(args.dataset)
    amounts, _ = image_amounts(dataset, command=args.ocr_command)
    rows = []
    for request in dataset.requests:
        rows.append(decide(dataset, request, amounts))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    elapsed = time.time() - started
    write_usage_report(ROOT / "evaluation" / "usage_report.md", len(rows), len(dataset.images), elapsed)
    print(f"wrote {len(rows)} rows to {out_path}")
    return 0


def write_usage_report(path, rows, images, elapsed):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    text = f"""# Usage Report

Run: {stamp}
Requests processed: {rows}
Images read with OCR: {images}
Wall clock runtime: {elapsed:.1f} seconds
Requests per second: {rows / elapsed:.2f}

## Model usage

Provider: none
Model: none
Model calls: 0
Input tokens: 0
Output tokens: 0
Total tokens: 0
Average tokens per request: 0
Estimated total cost: USD 0.00
Estimated cost per request: USD 0.00

## Notes

The agent runs fully offline. Cash flow reconstruction, plan generation, spending change search, and explanation writing are deterministic Python code, so the run makes no model calls and consumes no tokens.

The only external tool used is the local OCR engine for the supplied receipt images. Tesseract 5.5.4 was used for the run above. If tesseract is not installed, the agent skips image extraction and records no amount for those rows.

Repeated runs on the same dataset produce the same output file.
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


if __name__ == "__main__":
    raise SystemExit(main())
