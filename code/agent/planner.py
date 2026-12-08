from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def money(value, currency):
    rounded = round(value + 1e-9, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        body = f"{int(round(rounded)):,}"
    else:
        body = f"{rounded:,.2f}"
    return f"{currency} {body}"


def plain_amount(value):
    rounded = round(value + 1e-9, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    return f"{rounded:.2f}"


def csv_amount(value):
    rounded = round(value + 1e-9, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def human_date(value):
    return f"{value.day} {MONTH_NAMES[value.month - 1]} {value.year}"


def plan_text(payments):
    if not payments:
        return "none"
    parts = []
    for when, amount in payments:
        parts.append(f"{when.isoformat()}:{plain_amount(amount)}")
    return "|".join(parts)


@dataclass
class Candidate:
    method: str
    status: str
    payments: list
    total: float
    start: date
    count: int
    completes: bool
    has_changes: bool
    option_id: str
    changes: list = field(default_factory=list)

    def rank_key(self):
        return (
            0 if self.completes else 1,
            1 if self.has_changes else 0,
            round(self.total, 2),
            self.start.toordinal(),
            self.count,
            self.option_id,
        )


def allowed_months(option, max_months):
    months = option.number_of_payments * (option.frequency_days or 30) / 30.0
    return months <= (max_months or 0) + 1e-9


def find_changes(forecast, requested, protected, stoppable_categories, reducible_categories):
    candidates = []
    for stream in forecast.streams:
        if stream.direction != "debit" or not stream.contributions:
            continue
        if stream.category in protected:
            continue
        actions = []
        can_stop = stream.flexibility in ("stoppable", "reducible_or_stoppable") and stream.category in stoppable_categories
        can_reduce = (
            stream.flexibility in ("reducible", "reducible_or_stoppable")
            and stream.category in reducible_categories
            and stream.minimum_allowed is not None
            and stream.minimum_allowed < stream.estimate
        )
        if can_reduce:
            actions.append(("reduce_to", stream.estimate - stream.minimum_allowed))
        if can_stop:
            actions.append(("stop", stream.estimate))
        if not actions:
            continue
        action, freed = max(actions, key=lambda item: item[1])
        candidates.append(
            {
                "stream": stream,
                "action": action,
                "freed": freed,
                "new_amount": stream.minimum_allowed if action == "reduce_to" else None,
            }
        )
    if not candidates:
        return None
    chosen = []
    remaining = list(candidates)
    while remaining and len(chosen) < 3:
        best = None
        best_room = None
        for candidate in remaining:
            trial = chosen + [candidate]
            room = forecast.minimum(forecast.with_changes(trial)) - forecast.profile.minimum_balance
            if best_room is None or room > best_room:
                best = candidate
                best_room = room
        if best is None:
            break
        chosen.append(best)
        remaining.remove(best)
        if best_room >= requested - 1e-9:
            return chosen
    return None


def build_candidates(forecast, request, profile, options, requested, safe, earliest):
    deadline = request.desired_completion_date
    horizon_end = forecast.end
    floor = profile.minimum_balance
    candidates = []
    prefs = profile.payment_methods

    if "full_payment" in prefs and safe >= requested - 1e-9:
        candidates.append(
            Candidate(
                method="full_payment",
                status="affordable_now",
                payments=[(forecast.start, requested)],
                total=requested,
                start=forecast.start,
                count=1,
                completes=True,
                has_changes=False,
                option_id="",
            )
        )

    if "full_payment" in prefs and safe < requested - 1e-9:
        changes = find_changes(
            forecast,
            requested,
            set(profile.protected_categories),
            set(profile.stoppable_categories),
            set(profile.reducible_categories),
        )
        if changes:
            candidates.append(
                Candidate(
                    method="full_payment",
                    status="affordable_with_plan",
                    payments=[(forecast.start, requested)],
                    total=requested,
                    start=forecast.start,
                    count=1,
                    completes=True,
                    has_changes=True,
                    option_id="",
                    changes=changes,
                )
            )

    if (
        request.allows_partial_payment
        and "partial_payment" in prefs
        and 0 < safe < requested
        and earliest is not None
        and earliest <= deadline
    ):
        candidates.append(
            Candidate(
                method="partial_payment",
                status="affordable_with_plan",
                payments=[(forecast.start, safe), (earliest, requested - safe)],
                total=requested,
                start=forecast.start,
                count=2,
                completes=True,
                has_changes=False,
                option_id="",
            )
        )

    if "installments" in prefs:
        for option in options:
            if option.method != "installments":
                continue
            if not allowed_months(option, profile.max_installment_months):
                continue
            schedule = option.schedule()
            last = max(when for when, _ in schedule)
            if last > deadline or last > horizon_end:
                continue
            if not forecast.plan_safe(schedule):
                continue
            candidates.append(
                Candidate(
                    method="installments",
                    status="affordable_with_plan",
                    payments=schedule,
                    total=option.total_payable,
                    start=schedule[0][0],
                    count=len(schedule),
                    completes=True,
                    has_changes=False,
                    option_id=option.option_id,
                )
            )

    if "full_payment" in prefs and safe < requested - 1e-9 and earliest is not None:
        candidates.append(
            Candidate(
                method="wait",
                status="affordable_later",
                payments=[(earliest, requested)],
                total=requested,
                start=earliest,
                count=1,
                completes=earliest <= deadline,
                has_changes=False,
                option_id="",
            )
        )
    return candidates


def choose(candidates):
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: item.rank_key())[0]


def explain(decision, request, profile, forecast):
    currency = profile.home_currency
    floor = money(profile.minimum_balance, currency)
    amount = money(request.requested_amount, currency)
    if decision.method == "full_payment" and not decision.changes:
        return (
            f"Pay {amount} today. The projected balance stays above {floor} "
            f"for the next 90 days."
        )
    if decision.method == "full_payment" and decision.changes:
        actions = []
        for change in decision.changes:
            if change["action"] == "stop":
                actions.append(f"stop {change['stream'].category.replace('_', ' ')}")
            else:
                actions.append(f"reduce {change['stream'].category.replace('_', ' ')}")
        joined = " and ".join(actions)
        return (
            f"Pay {amount} today after you {joined}. This keeps the balance above "
            f"{floor} through the forecast."
        )
    if decision.method == "partial_payment":
        first, second = decision.payments
        return (
            f"Pay {money(first[1], currency)} today and the remaining "
            f"{money(second[1], currency)} on {human_date(second[0])}. The balance "
            f"stays above {floor}."
        )
    if decision.method == "installments":
        count = len(decision.payments)
        per = decision.payments[0][1]
        return (
            f"Use {count} installments of {money(per, currency)}, starting "
            f"{human_date(decision.payments[0][0])}. The projected balance stays "
            f"above {floor}."
        )
    if decision.method == "wait":
        return (
            f"Pay {amount} in full on {human_date(decision.payments[0][0])}. Paying "
            f"earlier would take the balance below {floor}."
        )
    room = money(decision.safe, currency) if hasattr(decision, "safe") else None
    if room:
        return (
            f"The full {amount} is not safe within the forecast window. At most "
            f"{room} can be paid today while keeping {floor} available."
        )
    return (
        f"The full {amount} is not safe within the forecast window. Keeping {floor} "
        f"available leaves no room for this request."
    )
