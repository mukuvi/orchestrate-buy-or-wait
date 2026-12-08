from __future__ import annotations

from pathlib import Path

from . import planner
from .evidence import interpret
from .forecast import Forecast
from .images import read_image_amount


def image_amounts(dataset, command=None):
    amounts = {}
    texts = {}
    for row in dataset.images:
        image_path = Path(dataset.root) / "media" / "images" / f"{row['image_id']}.png"
        if not image_path.exists():
            continue
        try:
            value, text = read_image_amount(image_path, command=command)
        except Exception:
            continue
        texts[row["image_id"]] = text
        if value:
            amounts[row["related_event_id"]] = value
    return amounts, texts


def messages_for(dataset, request):
    selected = []
    for row in dataset.messages:
        if row["user_id"] != request.user_id:
            continue
        if row["request_id"] and row["request_id"] != request.request_id:
            continue
        selected.append(row["message_text"])
    return selected


def decide(dataset, request, amounts=None):
    profile = dataset.profiles[request.user_id]
    events = dataset.events.get(request.user_id, [])
    adjustments = interpret(messages_for(dataset, request))
    forecast = Forecast(
        profile=profile,
        events=events,
        rates=dataset.rates,
        request_date=request.request_date,
        adjustments=adjustments,
        image_amounts=amounts or {},
    )
    requested = request.requested_amount
    safe = forecast.safe_today(requested)
    earliest = request.request_date if safe >= requested - 1e-9 else forecast.earliest_full(requested)
    candidates = planner.build_candidates(
        forecast,
        request,
        profile,
        dataset.options.get(request.request_id, []),
        requested,
        safe,
        earliest,
    )
    decision = planner.choose(candidates)
    explanation = planner.explain(decision, request, profile, forecast) if decision else None
    if decision is None:
        if safe >= requested - 1e-9:
            explanation = (
                f"The full {planner.money(requested, profile.home_currency)} is safe today, but "
                f"none of the payment methods this user accepts can be used for it."
            )
        elif safe >= 0.01:
            explanation = (
                f"The full {planner.money(requested, profile.home_currency)} is not safe within "
                f"the forecast window. At most {planner.money(safe, profile.home_currency)} can be "
                f"paid today while keeping {planner.money(profile.minimum_balance, profile.home_currency)} "
                f"available."
            )
        else:
            explanation = (
                f"The full {planner.money(requested, profile.home_currency)} is not safe within "
                f"the forecast window. Keeping "
                f"{planner.money(profile.minimum_balance, profile.home_currency)} available leaves no "
                f"room for this request."
            )
    payments = decision.payments if decision else []
    change_text = "none"
    if decision and decision.changes:
        parts = []
        for change in decision.changes:
            if change["action"] == "stop":
                parts.append(f"stop:{change['stream'].event_id}")
            else:
                parts.append(
                    f"reduce_to:{change['stream'].event_id}:{planner.plain_amount(change['new_amount'])}"
                )
        change_text = "|".join(parts)
    return {
        "request_id": request.request_id,
        "amount_safe_to_pay": planner.csv_amount(safe),
        "affordability_status": decision.status if decision else "not_affordable",
        "recommended_payment_method": decision.method if decision else "not_recommended",
        "payment_plan": planner.plan_text(payments),
        "earliest_date_for_full_payment": earliest.isoformat() if earliest else "",
        "spending_changes_needed": change_text,
        "decision_explanation": explanation,
    }
