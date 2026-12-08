from __future__ import annotations

import calendar
import os
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta

HORIZON_DAYS = 90
LOOKBACK_DAYS = 400


def add_month(value, count=1):
    month = value.month + count
    year = value.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def step_date(value, gap):
    if 28 <= gap <= 31:
        return add_month(value, 1)
    return value + timedelta(days=gap)


@dataclass
class Stream:
    category: str
    direction: str
    gap: int
    last_date: date
    amounts: list
    event_id: str
    flexibility: str
    minimum_allowed: float | None
    description: str
    estimate: float = 0.0
    day: int = 0
    contributions: list = field(default_factory=list)

    @property
    def signed_estimate(self):
        return self.estimate if self.direction == "credit" else -self.estimate


def modal_day(dates):
    counts = {}
    for value in dates:
        counts[value.day] = counts.get(value.day, 0) + 1
    if not counts:
        return 15
    return max(counts.items(), key=lambda item: (item[1], -item[0]))[0]


def day_in_month(year, month, day):
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def next_on_day(after, day):
    candidate = day_in_month(after.year, after.month, day)
    if candidate <= after:
        candidate = add_month(candidate, 1)
    return candidate


def detect_gap(dates, tolerance=2):
    if len(dates) < 3:
        return None
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    median = statistics.median(gaps)
    if median < 5:
        return None
    close = [value for value in gaps if abs(value - median) <= tolerance]
    if len(close) < max(2, int(round(len(gaps) * 0.6))):
        return None
    return int(median)


def stable_amount(amounts):
    ordered = sorted(amounts)
    middle = ordered[len(ordered) // 2]
    if middle <= 0:
        return ordered[-1]
    near = [value for value in ordered if abs(value - middle) / middle <= 0.02]
    rounded = [round(value, 2) for value in near]
    if not rounded:
        return middle
    counts = {}
    for value in rounded:
        counts[value] = counts.get(value, 0) + 1
    return max(counts.items(), key=lambda item: (item[1], item[0]))[0]


class Forecast:
    def __init__(self, profile, events, rates, request_date, adjustments, image_amounts, horizon=HORIZON_DAYS):
        self.profile = profile
        self.events = events
        self.rates = rates
        self.start = request_date
        self.end = request_date + timedelta(days=horizon)
        self.horizon = horizon
        self.adjustments = adjustments
        self.image_amounts = image_amounts or {}
        self.streams = []
        self.flows = {}
        self.one_time = []
        self.first_salary_date = None
        self._build()

    def amount_of(self, event):
        amount = event.amount
        if amount is None:
            amount = self.image_amounts.get(event.event_id)
        if amount is None:
            return None
        if event.currency == self.profile.home_currency:
            return amount
        return event.in_home_currency(self.profile.home_currency, self.rates)

    def _should_ignore(self, event, by_id):
        if event.status in ("cancelled", "failed", "unrealized"):
            return True
        if event.direction == "non_cash":
            return True
        if event.status == "pending" and event.direction == "credit":
            return True
        if event.status == "pending" and event.linked_event_id:
            parent = by_id.get(event.linked_event_id)
            if parent and parent.status == "settled" and "duplicate" in event.description.lower():
                return True
        return False

    def _build(self):
        by_id = {event.event_id: event for event in self.events}
        explicit = []
        for event in self.events:
            if self._should_ignore(event, by_id):
                continue
            if event.category == "salary":
                continue
            when = event.cash_date
            if when < self.start:
                continue
            amount = self.amount_of(event)
            if amount is None:
                continue
            signed = amount if event.direction == "credit" else -amount
            self.flows[when] = self.flows.get(when, 0.0) + signed
            explicit.append((when, event.category, event.direction))
        self._add_streams(by_id, explicit)
        self._add_salary(by_id, explicit)
        self._add_one_time_income()

    def _history(self, by_id):
        grouped = {}
        for event in self.events:
            if event.status != "settled" or event.direction == "non_cash":
                continue
            when = event.cash_date
            if when >= self.start or when < self.start - timedelta(days=LOOKBACK_DAYS):
                continue
            amount = self.amount_of(event)
            if amount is None:
                continue
            grouped.setdefault((event.category, event.direction), []).append((when, amount, event))
        return grouped

    def _add_streams(self, by_id, explicit):
        for (category, direction), rows in self._history(by_id).items():
            if category == "salary" and direction == "credit":
                continue
            rows.sort(key=lambda item: item[0])
            dates = [row[0] for row in rows]
            gap = detect_gap(dates)
            if gap is None:
                continue
            amounts = [row[1] for row in rows]
            latest = rows[-1][2]
            stream = Stream(
                category=category,
                direction=direction,
                gap=gap,
                last_date=dates[-1],
                amounts=amounts,
                event_id=latest.event_id,
                flexibility=latest.flexibility,
                minimum_allowed=latest.minimum_allowed_amount,
                description=latest.description,
            )
            if direction == "debit":
                mode_name = os.environ.get("FORECAST_ESTIMATOR", "median_all")
                window = amounts[-6:] if len(amounts) >= 6 else amounts
                if mode_name == "max6":
                    estimate = max(window)
                elif mode_name == "max_all":
                    estimate = max(amounts)
                elif mode_name == "median6":
                    estimate = statistics.median(window)
                elif mode_name == "mean6":
                    estimate = statistics.mean(window)
                elif mode_name == "median_all":
                    estimate = statistics.median(amounts)
                elif mode_name == "last":
                    estimate = amounts[-1]
                else:
                    estimate = max(window)
            else:
                estimate = stable_amount(amounts)
            multiplier = 1.0
            if category in ("rent", "housing") and self.adjustments.rent_multiplier:
                multiplier = self.adjustments.rent_multiplier
            stream.estimate = estimate * multiplier
            stream.day = modal_day(dates) if 28 <= gap <= 31 else 0
            self.streams.append(stream)
            self._project(stream, explicit)

    def _project(self, stream, explicit):
        window = 10 if 28 <= stream.gap <= 31 else 3
        when = stream.last_date
        guard = 0
        while guard < 240:
            guard += 1
            if stream.day:
                when = next_on_day(when, stream.day)
            else:
                when = step_date(when, stream.gap)
            if when > self.end:
                break
            if when < self.start:
                continue
            if any(
                stream.category == category
                and stream.direction == direction
                and abs((when - other).days) <= window
                for (other, category, direction) in explicit
            ):
                continue
            signed = stream.signed_estimate
            self.flows[when] = self.flows.get(when, 0.0) + signed
            stream.contributions.append((when, signed))

    def _add_salary(self, by_id, explicit):
        if self.adjustments.salary_stop:
            return
        settled = [
            event
            for event in self.events
            if event.category == "salary" and event.direction == "credit" and event.status == "settled"
        ]
        settled.sort(key=lambda event: event.cash_date)
        scheduled = [
            event
            for event in self.events
            if event.category == "salary" and event.status == "scheduled" and event.cash_date >= self.start
        ]
        scheduled.sort(key=lambda event: event.cash_date)
        amount = None
        if scheduled:
            amount = self.amount_of(scheduled[0])
        history_amounts = [self.amount_of(event) for event in settled]
        history_amounts = [value for value in history_amounts if value]
        if amount is None and history_amounts:
            amount = stable_amount(history_amounts)
        if self.adjustments.salary_amount:
            amount = self.adjustments.salary_amount
        if not amount:
            return
        dates = [event.cash_date for event in settled]
        day = modal_day(dates) if dates else 15
        same_day = [value for value in dates if value.day == day]
        gap = 30
        if len(same_day) >= 3:
            gap = detect_gap(same_day) or 30
        elif len(dates) >= 3:
            gap = detect_gap(dates) or 30
            day = 0
        anchor = self.adjustments.salary_start
        if anchor is None and scheduled:
            anchor = scheduled[0].cash_date
        if anchor is None:
            anchor = next_on_day(self.start, day) if day else next_on_day(self.start, 15)
        if self.adjustments.salary_shift:
            anchor = self.adjustments.salary_shift
        while anchor <= self.start:
            anchor = step_date(anchor, gap)
        when = anchor
        guard = 0
        while when <= self.end and guard < 240:
            guard += 1
            if when >= self.start:
                if self.first_salary_date is None:
                    self.first_salary_date = when
                self.flows[when] = self.flows.get(when, 0.0) + amount
            if 28 <= gap <= 31 and day:
                when = next_on_day(when, day)
            else:
                when = step_date(when, gap)

    def _add_one_time_income(self):
        for when, amount in self.adjustments.one_time_income:
            if when is None:
                when = self.first_salary_date
            if when is None or when <= self.start or when > self.end:
                continue
            self.flows[when] = self.flows.get(when, 0.0) + amount
            self.one_time.append((when, amount))

    def path(self, flows=None):
        flows = self.flows if flows is None else flows
        balance = self.profile.balance + flows.get(self.start, 0.0)
        result = [(self.start, balance)]
        current = self.start
        for _ in range(self.horizon):
            current = current + timedelta(days=1)
            balance += flows.get(current, 0.0)
            result.append((current, balance))
        return result

    def minimum(self, flows=None):
        return min(value for _, value in self.path(flows))

    def safe_today(self, requested, flows=None):
        room = self.minimum(flows) - self.profile.minimum_balance
        return max(0.0, min(requested, room))

    def earliest_full(self, requested, flows=None):
        flows = self.flows if flows is None else flows
        path = self.path(flows)
        suffix = [0.0] * len(path)
        running = float("inf")
        for index in range(len(path) - 1, -1, -1):
            running = min(running, path[index][1])
            suffix[index] = running
        floor = self.profile.minimum_balance
        for index, (when, _) in enumerate(path):
            if suffix[index] - requested >= floor - 1e-9:
                return when
        return None

    def plan_safe(self, payments, flows=None):
        flows = dict(self.flows if flows is None else flows)
        for when, amount in payments:
            if when > self.end:
                return False
            flows[when] = flows.get(when, 0.0) - amount
        return self.minimum(flows) >= self.profile.minimum_balance - 1e-9

    def with_changes(self, changes):
        flows = dict(self.flows)
        for change in changes:
            stream = change["stream"]
            freed = change["freed"]
            for when, _ in stream.contributions:
                flows[when] = flows.get(when, 0.0) + freed
        return flows
