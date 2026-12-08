from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CODE = ROOT.parent
sys.path.insert(0, str(CODE))

from agent.data import Dataset, load_samples, read_rows
from agent.engine import decide, image_amounts

FIELDS = [
    "amount_safe_to_pay",
    "affordability_status",
    "recommended_payment_method",
    "payment_plan",
    "earliest_date_for_full_payment",
    "spending_changes_needed",
]
STATUSES = {"affordable_now", "affordable_with_plan", "affordable_later", "not_affordable"}
METHODS = {"full_payment", "partial_payment", "installments", "wait", "not_recommended"}


def amount_close(left, right):
    try:
        left_value = float(str(left).replace(",", ""))
        right_value = float(str(right).replace(",", ""))
    except ValueError:
        return False
    if left_value == right_value:
        return True
    scale = max(1.0, abs(right_value))
    return abs(left_value - right_value) <= max(0.02, 0.005 * scale)


def score_field(name, actual, expected):
    if name == "amount_safe_to_pay":
        return amount_close(actual, expected)
    return str(actual or "").strip() == str(expected or "").strip()


def evaluate_samples(dataset, ocr_command=None):
    requests, expected = load_samples(dataset.root)
    amounts, _ = image_amounts(dataset, command=ocr_command)
    scores = {field: 0 for field in FIELDS}
    details = []
    for request in requests:
        row = decide(dataset, request, amounts)
        target = expected[request.request_id]
        hits = {}
        for field in FIELDS:
            ok = score_field(field, row[field], target[field])
            hits[field] = ok
            if ok:
                scores[field] += 1
        details.append({"request_id": request.request_id, "hits": hits, "row": row, "expected": target})
    total = len(requests)
    summary = {field: scores[field] / total for field in FIELDS}
    return summary, details, total


def validate_output(path, requests):
    problems = []
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        header = reader.fieldnames or []
    required = [
        "request_id",
        "amount_safe_to_pay",
        "affordability_status",
        "recommended_payment_method",
        "payment_plan",
        "earliest_date_for_full_payment",
        "spending_changes_needed",
        "decision_explanation",
    ]
    if header != required:
        problems.append(f"header mismatch: {header}")
    seen = set()
    by_id = {request.request_id: request for request in requests}
    for row in rows:
        request_id = row.get("request_id", "")
        seen.add(request_id)
        request = by_id.get(request_id)
        if request is None:
            problems.append(f"unknown request {request_id}")
            continue
        if row["affordability_status"] not in STATUSES:
            problems.append(f"{request_id}: bad status {row['affordability_status']}")
        if row["recommended_payment_method"] not in METHODS:
            problems.append(f"{request_id}: bad method {row['recommended_payment_method']}")
        try:
            amount = float(row["amount_safe_to_pay"])
        except ValueError:
            problems.append(f"{request_id}: amount not numeric")
            continue
        if amount < -1e-9 or amount > request.requested_amount + 1e-9:
            problems.append(f"{request_id}: amount outside bounds")
        plan = row["payment_plan"]
        if plan and plan != "none":
            total = 0.0
            previous = None
            for part in plan.split("|"):
                if ":" not in part:
                    problems.append(f"{request_id}: bad plan part {part}")
                    continue
                when, value = part.split(":", 1)
                datetime.strptime(when, "%Y-%m-%d")
                if previous and when < previous:
                    problems.append(f"{request_id}: plan out of order")
                previous = when
                total += float(value)
            if row["recommended_payment_method"] in ("full_payment", "wait"):
                if abs(total - request.requested_amount) > 0.02:
                    problems.append(f"{request_id}: plan total mismatch")
            if row["recommended_payment_method"] == "partial_payment":
                parts = plan.split("|")
                if len(parts) != 2:
                    problems.append(f"{request_id}: partial plan needs two payments")
                elif abs(total - request.requested_amount) > 0.02:
                    problems.append(f"{request_id}: partial plan total mismatch")
        if row["affordability_status"] == "affordable_now":
            if row["earliest_date_for_full_payment"] != request.request_date.isoformat():
                problems.append(f"{request_id}: affordable_now needs request date")
        if row["spending_changes_needed"] != "none":
            parts = row["spending_changes_needed"].split("|")
            if len(parts) > 3:
                problems.append(f"{request_id}: too many spending changes")
    missing = set(by_id) - seen
    if missing:
        problems.append(f"missing rows: {sorted(missing)[:5]}")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description="Score the agent on public samples")
    parser.add_argument("--dataset", default=str(CODE.parent / "dataset"))
    parser.add_argument("--output", default=str(CODE.parent / "output.csv"))
    parser.add_argument("--ocr-command", default=None)
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args(argv)

    dataset = Dataset.load(args.dataset)
    summary, details, total = evaluate_samples(dataset, ocr_command=args.ocr_command)
    print(f"samples: {total}")
    for field in FIELDS:
        print(f"  {field}: {summary[field]:.3f}")
    exact = sum(1 for item in details if all(item["hits"].values()))
    print(f"  all fields exact: {exact}/{total}")
    if args.details:
        for item in details:
            missed = [name for name, ok in item["hits"].items() if not ok]
            if missed:
                print(item["request_id"], "missed", ",".join(missed))
                print("   got", item["row"])
                print("   exp", item["expected"])
    output_path = Path(args.output)
    if output_path.exists():
        requests = dataset.requests
        problems = validate_output(output_path, requests)
        print(f"contract problems: {len(problems)}")
        for problem in problems[:10]:
            print("  ", problem)
    report = {"samples": total, "summary": summary, "exact": exact}
    report_path = ROOT / "metrics.json"
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
