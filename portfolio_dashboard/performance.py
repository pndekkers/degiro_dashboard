"""Portfolio return calculations based on external cash flows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


DEPOSIT_DESCRIPTIONS = {"flatex storting", "ideal deposit", "ideal storting"}
WITHDRAWAL_DESCRIPTIONS = {"flatex terugstorting"}
CASHFLOW_WORDS = ("storting", "deposit", "withdrawal")
INTERNAL_WORDS = ("reservation", "sweep")


@dataclass(frozen=True)
class CashFlow:
    date: date
    amount: Decimal


def calculate_performance(
    account_rows: list[list[str]], current_value: Decimal, end_date: date
) -> dict:
    """Calculate personal returns from external cash flows and the current value."""
    cashflows = _external_cashflows(account_rows, end_date)
    if not cashflows:
        return {"available": False}

    deposits = sum((flow.amount for flow in cashflows if flow.amount > 0), Decimal())
    withdrawals = abs(sum((flow.amount for flow in cashflows if flow.amount < 0), Decimal()))
    net_contributions = deposits - withdrawals
    total_result = current_value - net_contributions
    start_date = min(flow.date for flow in cashflows)
    period_days = (end_date - start_date).days

    modified_dietz = None
    if period_days > 0:
        weighted_capital = sum(
            (
                flow.amount
                * Decimal((end_date - flow.date).days)
                / Decimal(period_days)
                for flow in cashflows
            ),
            Decimal(),
        )
        if weighted_capital > 0:
            modified_dietz = total_result / weighted_capital

    investor_cashflows = [
        CashFlow(flow.date, -flow.amount) for flow in cashflows
    ] + [CashFlow(end_date, current_value)]
    annualized_return = _xirr(investor_cashflows)

    return {
        "available": True,
        "unrecognised": _unrecognised_cashflows(account_rows, end_date),
        "start_date": start_date,
        "end_date": end_date,
        "deposits": deposits,
        "withdrawals": withdrawals,
        "net_contributions": net_contributions,
        "current_value": current_value,
        "total_result": total_result,
        "modified_dietz": modified_dietz,
        "annualized_return": annualized_return,
        "deposit_count": sum(flow.amount > 0 for flow in cashflows),
        "withdrawal_count": sum(flow.amount < 0 for flow in cashflows),
    }


def _external_cashflows(rows: list[list[str]], end_date: date) -> list[CashFlow]:
    cashflows = []
    for row in rows:
        row_date = _parse_date(row[0])
        if not row_date or row_date > end_date or row[7] != "EUR":
            continue
        description = row[5].casefold().strip()
        amount = _decimal(row[8])
        if description in DEPOSIT_DESCRIPTIONS and amount > 0:
            cashflows.append(CashFlow(row_date, amount))
        elif description in WITHDRAWAL_DESCRIPTIONS and amount < 0:
            cashflows.append(CashFlow(row_date, amount))
    return sorted(cashflows, key=lambda flow: flow.date)


def _unrecognised_cashflows(rows: list[list[str]], end_date: date) -> list[str]:
    """List bookings that look like a deposit or withdrawal but are not counted as one."""
    known = DEPOSIT_DESCRIPTIONS | WITHDRAWAL_DESCRIPTIONS
    names = set()
    for row in rows:
        row_date = _parse_date(row[0])
        description = row[5].casefold().strip()
        if not row_date or row_date > end_date or not _decimal(row[8]):
            continue
        if any(word in description for word in INTERNAL_WORDS):
            continue
        if any(word in description for word in CASHFLOW_WORDS) and (
            description not in known or row[7] != "EUR"
        ):
            names.add(row[5].strip())
    return sorted(names)


def _xirr(cashflows: list[CashFlow]) -> Decimal | None:
    if not cashflows or not any(flow.amount < 0 for flow in cashflows) or not any(
        flow.amount > 0 for flow in cashflows
    ):
        return None

    base_date = min(flow.date for flow in cashflows)

    def xnpv(rate: float) -> float:
        return sum(
            float(flow.amount)
            / (1.0 + rate) ** ((flow.date - base_date).days / 365.0)
            for flow in cashflows
        )

    candidates = (
        -0.9999,
        -0.99,
        -0.9,
        -0.75,
        -0.5,
        -0.25,
        0.0,
        0.05,
        0.1,
        0.2,
        0.5,
        1.0,
        2.0,
        5.0,
        10.0,
        100.0,
        1000.0,
    )
    brackets = []
    previous_rate = candidates[0]
    previous_value = xnpv(previous_rate)
    for rate in candidates[1:]:
        value = xnpv(rate)
        if value == 0:
            return Decimal(str(rate))
        if previous_value * value < 0:
            brackets.append((previous_rate, rate))
        previous_rate, previous_value = rate, value
    if not brackets:
        return None

    low, high = min(brackets, key=lambda pair: abs((pair[0] + pair[1]) / 2 - 0.1))
    low_value = xnpv(low)
    for _ in range(160):
        middle = (low + high) / 2
        middle_value = xnpv(middle)
        if abs(middle_value) < 1e-8:
            return Decimal(str(middle))
        if low_value * middle_value <= 0:
            high = middle
        else:
            low, low_value = middle, middle_value
    return Decimal(str((low + high) / 2))


def _parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value, "%d-%m-%Y").date()
    except ValueError:
        return None


def _decimal(value: str) -> Decimal:
    if not value:
        return Decimal()
    try:
        return Decimal(value.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return Decimal()
