# Buy or Wait

A financial decision agent for the HackerRank Orchestrate challenge.

Given a request such as "can I afford this laptop", the agent rebuilds the user's cash position from the provided profiles, transaction history, payment options, messages, and receipt images, then decides whether the user should pay in full, pay partially, use installments, wait, or not proceed.

## What the agent produces

For every row in `dataset/requests.csv` the agent writes one row in `output.csv`:

- `amount_safe_to_pay`: the largest amount that can be paid today without breaking the balance floor
- `affordability_status`: `affordable_now`, `affordable_with_plan`, `affordable_later`, or `not_affordable`
- `recommended_payment_method`: `full_payment`, `partial_payment`, `installments`, `wait`, or `not_recommended`
- `payment_plan`: dated payments in `YYYY-MM-DD:amount` form, separated by `|`
- `earliest_date_for_full_payment`: first date a single full payment is safe
- `spending_changes_needed`: up to three `stop:<event_id>` or `reduce_to:<event_id>:<amount>` actions
- `decision_explanation`: a short explanation grounded in the user's numbers

## How it works

The pipeline has four stages.

1. Evidence layer. Each user's settled history is grouped into recurring streams by category and direction. Interval and amount stability decide whether a stream is forecast, and one off rows such as bonuses or arrears are left out.
2. Ledger layer. Pending debits are reserved, failed and cancelled rows are dropped, unreleased credits are ignored, and foreign currency rows are converted with the dated rate for their settlement date.
3. Forecast layer. A daily balance projection runs 90 days from the request date and applies recurring flows, confirmed salary, and the pending schedule. The safety floor is the user's `minimum_balance_to_keep`.
4. Decision layer. Candidate plans are generated from the user's accepted payment methods and the supplied payment options, checked against the forecast, and ranked by deadline fit, spending changes, total cost, start date, and payment count.

Messages and images are treated as evidence about facts, never as instructions. A payroll notice can change a salary amount or date, a lease notice can raise rent, and a receipt image can supply an amount for a row that has no value.

## Running it

```bash
python3 code/main.py
```

The run reads `dataset/` and writes `output.csv` in the repository root.

To score the agent against the public examples and to check output integrity:

```bash
python3 code/evaluation/main.py
```

The evaluation prints per field accuracy on `dataset/sample_requests.csv` and validates the generated file against the output contract.

## Layout

```text
code/               agent and evaluation code
dataset/            provided inputs, media, and the blank template
output.csv          generated predictions
```

## Notes

- All dates are `YYYY-MM-DD`.
- Amounts are in the user's home currency. Rates come from `exchange_rates.csv` and are matched by rate date and currency pair.
- No live banking, market data, or exchange rate calls are made.
- The agent is deterministic by default so that repeated runs produce the same file.
