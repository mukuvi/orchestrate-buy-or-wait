from __future__ import annotations

import csv
import re
import subprocess
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

DATE_FMT = "%Y-%m-%d"


def parse_date(value):
    if not value:
        return None
    return datetime.strptime(value.strip(), DATE_FMT).date()


def parse_amount(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def split_list(value):
    if not value:
        return []
    return [item.strip() for item in value.split("|") if item.strip()]


@dataclass
class Event:
    event_id: str
    user_id: str
    event_type: str
    description: str
    category: str
    direction: str
    amount: float | None
    currency: str
    event_date: date
    settlement_date: date | None
    status: str
    linked_event_id: str
    flexibility: str
    minimum_allowed_amount: float | None

    @property
    def cash_date(self):
        return self.settlement_date or self.event_date

    def in_home_currency(self, home, rates):
        if self.amount is None:
            return None
        if self.currency == home:
            return self.amount
        key = (self.cash_date, self.currency, home)
        if key in rates:
            return self.amount * rates[key]
        inverse = (self.cash_date, home, self.currency)
        if inverse in rates:
            return self.amount / rates[inverse]
        return None

    @property
    def is_cash(self):
        return self.direction in ("debit", "credit")


@dataclass
class Profile:
    user_id: str
    home_currency: str
    balance: float
    minimum_balance: float
    priorities: list
    protected_categories: list
    reducible_categories: list
    stoppable_categories: list
    payment_methods: list
    max_installment_months: int | None


@dataclass
class PaymentOption:
    option_id: str
    request_id: str
    method: str
    payment_amount: float
    number_of_payments: int
    first_payment_date: date
    frequency_days: int | None
    financing_fee: float
    total_payable: float

    def schedule(self):
        payments = []
        for index in range(self.number_of_payments):
            if index == 0:
                when = self.first_payment_date
            elif self.frequency_days:
                when = self.first_payment_date + timedelta(days=self.frequency_days * index)
            else:
                when = self.first_payment_date
            payments.append((when, self.payment_amount))
        return payments


@dataclass
class Request:
    request_id: str
    user_id: str
    request_date: date
    request_type: str
    requested_amount: float
    desired_completion_date: date
    allows_partial_payment: bool
    request_text: str


@dataclass
class Dataset:
    root: Path
    profiles: dict
    events: dict
    rates: dict
    requests: list
    options: dict
    messages: list
    images: list
    sample_requests: list

    @classmethod
    def load(cls, root):
        root = Path(root)
        profiles = {}
        for row in read_rows(root / "financial_profiles.csv"):
            max_months = row["max_installment_months"].strip()
            profiles[row["user_id"]] = Profile(
                user_id=row["user_id"],
                home_currency=row["home_currency"].strip(),
                balance=parse_amount(row["current_available_balance"]),
                minimum_balance=parse_amount(row["minimum_balance_to_keep"]),
                priorities=split_list(row["financial_priorities"]),
                protected_categories=split_list(row["expense_categories_to_protect"]),
                reducible_categories=split_list(row["expense_categories_user_is_willing_to_reduce"]),
                stoppable_categories=split_list(row["expense_categories_user_is_willing_to_stop"]),
                payment_methods=split_list(row["payment_methods_user_will_consider"]),
                max_installment_months=int(max_months) if max_months else None,
            )
        events = {}
        for row in read_rows(root / "financial_events.csv"):
            event = Event(
                event_id=row["event_id"],
                user_id=row["user_id"],
                event_type=row["event_type"],
                description=row["description"],
                category=row["category"],
                direction=row["direction"],
                amount=parse_amount(row["amount"]),
                currency=row["currency"].strip(),
                event_date=parse_date(row["event_date"]),
                settlement_date=parse_date(row["settlement_date"]),
                status=row["status"],
                linked_event_id=row["linked_event_id"].strip(),
                flexibility=row["flexibility"].strip(),
                minimum_allowed_amount=parse_amount(row["minimum_allowed_amount"]),
            )
            events.setdefault(event.user_id, []).append(event)
        for user_events in events.values():
            user_events.sort(key=lambda item: (item.cash_date, item.event_id))
        rates = {}
        for row in read_rows(root / "exchange_rates.csv"):
            rates[(parse_date(row["rate_date"]), row["from_currency"], row["to_currency"])] = float(row["rate"])
        options = {}
        for row in read_rows(root / "request_payment_options.csv"):
            frequency = row["payment_frequency_days"].strip()
            option = PaymentOption(
                option_id=row["payment_option_id"],
                request_id=row["request_id"],
                method=row["payment_method"],
                payment_amount=float(row["payment_amount"]),
                number_of_payments=int(row["number_of_payments"]),
                first_payment_date=parse_date(row["first_payment_date"]),
                frequency_days=int(frequency) if frequency else None,
                financing_fee=float(row["financing_fee"]),
                total_payable=float(row["total_payable_amount"]),
            )
            options.setdefault(option.request_id, []).append(option)
        for option_list in options.values():
            option_list.sort(key=lambda item: item.option_id)
        requests = []
        for row in read_rows(root / "requests.csv"):
            requests.append(
                Request(
                    request_id=row["request_id"],
                    user_id=row["user_id"],
                    request_date=parse_date(row["request_date"]),
                    request_type=row["request_type"],
                    requested_amount=parse_amount(row["requested_amount"]),
                    desired_completion_date=parse_date(row["desired_completion_date"]),
                    allows_partial_payment=row["allows_partial_payment"].strip().lower() == "true",
                    request_text=row["request_text"],
                )
            )
        messages = read_rows(root / "messages.csv")
        images = read_rows(root / "images.csv")
        sample_requests = read_rows(root / "sample_requests.csv")
        return cls(
            root=root,
            profiles=profiles,
            events=events,
            rates=rates,
            requests=requests,
            options=options,
            messages=messages,
            images=images,
            sample_requests=sample_requests,
        )


def load_samples(root):
    root = Path(root)
    rows = read_rows(root / "sample_requests.csv")
    requests = []
    expected = {}
    for row in rows:
        request = Request(
            request_id=row["request_id"],
            user_id=row["user_id"],
            request_date=parse_date(row["request_date"]),
            request_type=row["request_type"],
            requested_amount=parse_amount(row["requested_amount"]),
            desired_completion_date=parse_date(row["desired_completion_date"]),
            allows_partial_payment=row["allows_partial_payment"].strip().lower() == "true",
            request_text=row["request_text"],
        )
        requests.append(request)
        expected[request.request_id] = {
            "amount_safe_to_pay": row["amount_safe_to_pay"],
            "affordability_status": row["affordability_status"],
            "recommended_payment_method": row["recommended_payment_method"],
            "payment_plan": row["payment_plan"],
            "earliest_date_for_full_payment": row["earliest_date_for_full_payment"],
            "spending_changes_needed": row["spending_changes_needed"],
            "decision_explanation": row["decision_explanation"],
        }
    return requests, expected
