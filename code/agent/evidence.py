from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

CURRENCY_AMOUNT = re.compile(
    r"(?:IDR|ZAR|INR|USD|EUR|\u20b9|rs\.?|rp)\s*([0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE
)
BARE_AMOUNT = re.compile(r"([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)")
DATE_PATTERN = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
PERCENT_PATTERN = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*%")

RULES = [
    ("employment_ended", ("employment has ended", "hubungan kerja anda telah berakhir", "hubungan kerja telah berakhir")),
    ("seasonal_ended", ("seasonal contract has ended", "kontrak musiman saat ini telah berakhir", "kontrak musiman telah berakhir")),
    ("household_ended", ("household employment record has ended", "sumber pendapatan kerja rumah tangga telah berakhir")),
    ("base_salary", ("confirmed base salary", "gaji pokok yang dikonfirmasi")),
    ("salary_increase", ("salary has increased to", "gaji bulanan anda naik menjadi", "gaji bulanan naik menjadi")),
    ("salary_resumes", ("resumes on", "regular salary of")),
    ("first_salary", ("first salary", "gaji pertama")),
    ("salary_confirmed", ("is confirmed for", "dikonfirmasi untuk")),
    ("salary_date_change", ("now expected on", "diperkirakan masuk pada", "replaces the payroll date")),
    ("arrears", ("arrears adjustment of", "penyesuaian tunggakan")),
    ("reduced_next", ("next salary is reduced to", "temporary monthly pay", "gaji bulanan sementara")),
    ("invoice_approved", ("approved an invoice payment of", "menyetujui pembayaran faktur sebesar")),
    ("rent_increase", ("increases monthly rent by", "menaikkan biaya sewa bulanan sebesar")),
    ("reimbursement", ("not your regular salary", "bukan gaji rutin anda", "reimbursement for your earlier work expense")),
    ("commission_pending", ("commission shown for open deals", "komisi dari transaksi yang masih berjalan")),
    ("bonus_pending", ("quarterly bonus", "bonus kuartalan")),
    ("payout_pending", ("payout is still pending", "pembayaran berikutnya dari", "masih tertunda")),
    ("credit_processing", ("refund has been initiated", "pengembalian dana sudah diproses", "still in payment processing", "masih dalam proses pembayaran")),
    ("refund_processing", ("refund is still processing", "pengembalian dana masih dalam proses")),
    ("failed_retry", ("previous debit attempt failed", "debit sebelumnya gagal")),
    ("duplicate_charge", ("possible duplicate", "duplikat")),
    ("own_transfer", ("transfer between your two accounts", "transfer antara dua rekening")),
    ("card_dispute", ("still being investigated", "masih dalam penyelidikan")),
    ("two_cards", ("two separate card accounts", "dua rekening kartu")),
    ("prize_scam", ("pay the release charge", "bayar biaya pencairan")),
    ("prize_pending", ("prize claim", "klaim hadiah")),
    ("prize_paid", ("prize proceeds have reached", "hasil penjualan investasi")),
    ("receipt", ("receipt", "invoice", "faktur")),
]


@dataclass
class Adjustments:
    salary_amount: float | None = None
    salary_start: date | None = None
    salary_shift: date | None = None
    salary_stop: bool = False
    exclude_commission: bool = False
    rent_multiplier: float | None = None
    one_time_income: list = field(default_factory=list)
    intents: list = field(default_factory=list)


def normalize(text):
    text = text.lower()
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = re.sub(r"\s+", " ", text)
    return text


def currency_amounts(text):
    values = []
    for match in CURRENCY_AMOUNT.finditer(text):
        raw = match.group(1).replace(",", "")
        try:
            values.append(float(raw))
        except ValueError:
            continue
    if values:
        return values
    fallback = []
    for match in BARE_AMOUNT.finditer(text):
        raw = match.group(1).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        if 1 <= value <= 5e9:
            fallback.append(value)
    return fallback


def classify(text):
    lowered = normalize(text)
    for name, needles in RULES:
        for needle in needles:
            if needle in lowered:
                return name
    return "informational"


def interpret(messages):
    adjustments = Adjustments()
    for message in messages:
        text = message
        intent = classify(text)
        adjustments.intents.append(intent)
        lowered = normalize(text)
        amounts = currency_amounts(text)
        dates = [date.fromisoformat(value) for value in DATE_PATTERN.findall(text)]
        if intent == "employment_ended" or intent == "seasonal_ended":
            adjustments.salary_stop = True
        elif intent == "household_ended" and amounts:
            adjustments.salary_amount = amounts[0]
        elif intent == "base_salary" and amounts:
            adjustments.salary_amount = amounts[0]
            adjustments.exclude_commission = True
        elif intent == "salary_increase" and amounts:
            adjustments.salary_amount = amounts[0]
            if dates:
                adjustments.salary_start = dates[0]
        elif intent == "salary_resumes" and amounts:
            adjustments.salary_amount = amounts[0]
            if dates:
                adjustments.salary_start = dates[0]
        elif intent == "first_salary" and amounts:
            adjustments.salary_amount = amounts[0]
            if dates:
                adjustments.salary_start = dates[0]
        elif intent == "salary_confirmed" and dates:
            adjustments.salary_shift = dates[0]
        elif intent == "salary_date_change" and dates:
            adjustments.salary_shift = dates[0]
        elif intent == "arrears" and len(amounts) >= 2:
            adjustments.salary_amount = amounts[0]
            when = dates[0] if dates else None
            adjustments.one_time_income.append((when, amounts[1]))
        elif intent == "invoice_approved" and amounts and dates:
            adjustments.one_time_income.append((dates[0], amounts[0]))
        elif intent == "rent_increase":
            percents = PERCENT_PATTERN.findall(text)
            if percents:
                adjustments.rent_multiplier = 1 + float(percents[0]) / 100
        elif intent == "commission_pending":
            adjustments.exclude_commission = True
    return adjustments
