# Buy or Wait

A financial decision agent for the HackerRank Orchestrate challenge.

Given a request such as "can I afford this laptop", the agent rebuilds the user's cash position from the provided profiles, transaction history, payment options, messages, and receipt images, then decides whether the user should pay in full, pay partially, use installments, wait, or not proceed.

## Output

For every row in `dataset/requests.csv` the agent writes one row in `output.csv`:

- `amount_safe_to_pay`: the largest amount that can be paid today without breaking the balance floor
- `affordability_status`: `affordable_now`, `affordable_with_plan`, `affordable_later`, or `not_affordable`
- `recommended_payment_method`: `full_payment`, `partial_payment`, `installments`, `wait`, or `not_recommended`
- `payment_plan`: dated payments in `YYYY-MM-DD:amount` form, separated by `|`
- `earliest_date_for_full_payment`: first date a single full payment is safe
- `spending_changes_needed`: up to three `stop:<event_id>` or `reduce_to:<event_id>:<amount>` actions
- `decision_explanation`: a short explanation grounded in the user's numbers

## Pipeline

1. Evidence. Structured rows are normalized to the home currency with the dated rate for their settlement date. Messages are read with a small multilingual rule set that recognizes payroll changes, lease increases, pending payouts, refund states, duplicate charges, internal transfers, and disputed charges. Receipt images supply amounts for rows that have no value.
2. Ledger. Settled rows below the request date are already inside the reported balance. Pending debits are reserved at their settlement date, failed and cancelled rows are dropped, pending credits are ignored, and unrealized investment values are excluded from cash.
3. Forecast. Each category is grouped into recurring streams. A stream needs at least three settled rows and a stable interval before it is projected. Amounts are capped at the recent high for debits, and confirmed salary uses the mode of the confirmed payments. The projection runs 90 days from the request date and keeps the user above `minimum_balance_to_keep`.
4. Decision. `amount_safe_to_pay` is the smallest projected surplus over the floor, capped at the requested amount. `earliest_date_for_full_payment` comes from a suffix minimum of the same projection. Candidate plans are filtered against the user's accepted payment methods, the installment month limit, the completion date, and plan level safety, then ranked by deadline fit, spending changes, total cost, start date, and payment count.

Safe full payment comes first. When it needs help, the agent searches stoppable and reducible recurring expenses for the smallest set of changes that makes the full payment safe. Only categories the user is willing to change, and only events marked flexible, are considered.

## Running it

```bash
python3 code/main.py
```

The run reads `dataset/` and writes `output.csv` in the repository root. It also refreshes `code/evaluation/usage_report.md`.

## Evaluation

```bash
python3 code/evaluation/main.py --details
```

This scores the agent on the 25 public examples in `dataset/sample_requests.csv`, prints per field accuracy, and validates the generated `output.csv` against the output contract. The current run agrees with the public examples on 76 percent of payment methods and 68 percent of affordability statuses.

## Images

Receipt amounts are read with tesseract. Point `TESSERACT_CMD` at the binary if it is not on `PATH`:

```bash
TESSERACT_CMD=/usr/bin/tesseract python3 code/main.py
```

Without tesseract the agent still runs and simply leaves image sourced amounts out of the ledger.

## Layout

```text
code/               agent, evaluation, and entry points
dataset/            provided inputs, media, and the blank template
output.csv          generated predictions
```

## Notes

- All dates are `YYYY-MM-DD`.
- Amounts are in the user's home currency and rates come from `exchange_rates.csv`, matched by rate date and currency pair.
- No live banking, market data, or exchange rate calls are made.
- The agent is deterministic, so repeated runs produce the same file.
