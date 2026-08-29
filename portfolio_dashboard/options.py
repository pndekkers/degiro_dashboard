"""Option contract analysis based on DEGIRO transactions and portfolio snapshots."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import math
from pathlib import Path
import re

from .imports.degiro_csv import CsvImportError, DegiroFileKind, load_csv_preview
from .market_data import load_market_snapshot
from .portfolio_history import portfolio_value_snapshots

OPTION_PATTERNS = (
    re.compile(r"^(?P<underlying>[A-Z0-9.-]+)\s+(?P<kind>[CP])(?P<strike>\d+(?:\.\d+)?)\s+(?P<expiry>\d{2}[A-Z]{3}\d{2})$"),
    re.compile(r"^(?P<underlying>[A-Z0-9.-]+)\s+(?P<strike>\d+(?:\.\d+)?)\s+(?P<kind>[CP])\s+(?P<expiry>\d{2}[A-Z]{3}\d{2})$"),
)
MONTHS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "OKT": 10, "NOV": 11, "DEC": 12}
MONTH_LABELS = ("jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec")
TAIL_HEDGE_BAND_WIDTH = Decimal("0.10")
TAIL_HEDGE_DEFAULT_MONTHLY_BUDGET = Decimal("0.40")
PERIOD_LABELS = {
    "ytd": "YTD",
    "1m": "1m",
    "3m": "3m",
    "6m": "6m",
    "1y": "1j",
    "3y": "3j",
    "5y": "5j",
    "all": "Alles",
    "custom": "Zelf gekozen",
}
PERIOD_KEYS = tuple(key for key in PERIOD_LABELS if key != "custom")


def build_options_dashboard(
    upload_dir: Path,
    period: str = "1y",
    start_month: str | None = None,
    end_month: str | None = None,
    show_xsp_puts: bool = True,
    show_hedge_renewal: bool = True,
    show_income: bool = False,
    show_strike_target: bool = True,
    hedge_renewal_weeks: int = 4,
    strike_target_percent: Decimal = Decimal("30"),
    hedge_budget_percent: Decimal = TAIL_HEDGE_DEFAULT_MONTHLY_BUDGET,
) -> dict:
    documents = {}
    portfolio_documents = []
    for path in sorted(upload_dir.glob("*.csv"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            document = load_csv_preview(path, limit=100_000)
        except CsvImportError:
            continue
        documents.setdefault(document.kind, document)
        if document.kind is DegiroFileKind.PORTFOLIO:
            portfolio_documents.append((path, document))

    transactions = documents.get(DegiroFileKind.TRANSACTIONS)
    if not transactions:
        return {"available": False}
    portfolio = documents.get(DegiroFileKind.PORTFOLIO)
    current_values = {
        row[0]: _decimal(row[6])
        for row in (portfolio.rows if portfolio else [])
        if _parse_contract(row[0])
    }

    grouped = defaultdict(list)
    for row in transactions.rows:
        contract = _parse_contract(row[2])
        if contract:
            grouped[row[2]].append(row)

    contracts = []
    for product, rows in grouped.items():
        parsed = _parse_contract(product)
        dated_rows = [(row, _parse_date(row[0])) for row in rows]
        dates = [row_date for _, row_date in dated_rows if row_date]
        quantity = sum((_decimal(row[6]) for row in rows), Decimal())
        premium_paid = sum((abs(min(_decimal(row[11]), Decimal())) for row in rows), Decimal())
        fees = sum((abs(min(_decimal(row[13]), Decimal())) + abs(min(_decimal(row[14]), Decimal())) for row in rows), Decimal())
        cashflow = sum((_decimal(row[15]) for row in rows), Decimal())
        current_value = current_values.get(product)
        is_open = current_value is not None
        last_row, last_date = max(dated_rows, key=lambda item: item[1] or date.min)
        expired = not is_open and _decimal(last_row[7]) == 0 and parsed["expiry"] <= (last_date or date.today())
        status = "Open" if is_open else ("Verlopen" if expired else "Gesloten")
        result = cashflow + current_value if is_open else cashflow

        contracts.append(
            {
                **parsed,
                "product": product,
                "opened": min(dates) if dates else None,
                "closed": None if is_open else (max(dates) if dates else None),
                "quantity": quantity,
                "premium_paid": premium_paid,
                "fees": fees,
                "cashflow": cashflow,
                "current_value": current_value or Decimal(),
                "result": result,
                "status": status,
                "premium_label": _eur(premium_paid),
                "fees_label": _eur(fees),
                "result_label": _eur(result, signed=True),
                "result_class": "positive" if result > 0 else ("negative" if result < 0 else "neutral"),
                "opened_label": min(dates).strftime("%d-%m-%Y") if dates else "—",
                "end_label": (
                    "Open"
                    if is_open
                    else (max(dates).strftime("%d-%m-%Y") if dates else "—")
                ),
                "expiry_label": parsed["expiry"].strftime("%d-%m-%Y"),
            }
        )

    contracts.sort(
        key=lambda item: (item["status"] == "Open", item["closed"] or item["expiry"]),
        reverse=True,
    )
    closed_contracts = [item for item in contracts if item["status"] != "Open"]
    realized = sum((item["result"] for item in closed_contracts), Decimal())
    fees = sum((item["fees"] for item in contracts), Decimal())
    net_cashflow = sum((item["cashflow"] for item in contracts), Decimal())
    open_value = sum((item["current_value"] for item in contracts if item["status"] == "Open"), Decimal())
    open_result = sum((item["result"] for item in contracts if item["status"] == "Open"), Decimal())

    monthly = defaultdict(Decimal)
    for item in closed_contracts:
        if item["closed"]:
            monthly[(item["closed"].year, item["closed"].month)] += item["result"]
    portfolio_snapshots = portfolio_value_snapshots(portfolio_documents)
    result_periods = _build_result_periods(True)
    selected_period = _select_timeline_period(
        period,
        start_month,
        end_month,
        portfolio_snapshots=portfolio_snapshots,
        contracts=contracts,
    )
    portfolio_chart = _build_portfolio_chart(portfolio_documents, selected_period)
    xsp_put_lanes = _build_xsp_put_lanes(contracts, portfolio_chart)
    hedge_renewal = _build_hedge_renewal_marker(contracts, portfolio_chart, hedge_renewal_weeks)
    income_chart = _build_income_chart(monthly, portfolio_chart)
    market_data = load_market_snapshot("spx")
    strike_target = _build_strike_target(market_data, strike_target_percent)
    tail_hedge_status = _build_tail_hedge_status(
        contracts,
        portfolio_chart,
        portfolio_snapshots,
        hedge_renewal,
        strike_target,
        hedge_budget_percent,
    )

    return {
        "available": True,
        "contracts": contracts,
        "contract_count": len(contracts),
        "closed_count": len(closed_contracts),
        "open_count": len(contracts) - len(closed_contracts),
        "net_cash_outflow": _eur(net_cashflow, signed=True),
        "fees": _eur(fees),
        "realized": _eur(realized, signed=True),
        "realized_class": "positive" if realized > 0 else ("negative" if realized < 0 else "neutral"),
        "open_value": _eur(open_value),
        "open_result": _eur(open_result, signed=True),
        "open_result_class": "positive" if open_result > 0 else ("negative" if open_result < 0 else "neutral"),
        "timeline": selected_period["months"] if selected_period else [],
        "result_periods": result_periods,
        "selected_period": selected_period,
        "portfolio_chart": portfolio_chart,
        "show_xsp_puts": show_xsp_puts,
        "xsp_puts_toggle": {
            "current": "on" if show_xsp_puts else "off",
            "next": "off" if show_xsp_puts else "on",
            "label": "XSP puts",
        },
        "xsp_put_lanes": xsp_put_lanes,
        "show_hedge_renewal": show_hedge_renewal,
        "hedge_renewal_toggle": {
            "current": "on" if show_hedge_renewal else "off",
            "next": "off" if show_hedge_renewal else "on",
            "label": "Vernieuwen",
        },
        "hedge_renewal": hedge_renewal,
        "show_income": show_income,
        "income_toggle": {
            "current": "on" if show_income else "off",
            "next": "off" if show_income else "on",
            "label": "Opbrengsten",
        },
        "income_chart": income_chart,
        "show_strike_target": show_strike_target,
        "strike_target_toggle": {
            "current": "on" if show_strike_target else "off",
            "next": "off" if show_strike_target else "on",
            "label": "Strike",
        },
        "strike_target": strike_target,
        "tail_hedge_status": tail_hedge_status,
        "hedge_budget": {
            "controls": {
                "value": _number(_clamp_hedge_budget_percent(hedge_budget_percent)),
            },
        },
        "market_data": market_data,
    }


def _build_result_periods(monthly: dict[tuple[int, int], Decimal]) -> list[dict]:
    if not monthly:
        return []

    return [{"key": key, "label": PERIOD_LABELS[key]} for key in PERIOD_KEYS]


def _select_result_period(
    monthly: dict[tuple[int, int], Decimal],
    period: str = "1y",
    start_month: str | None = None,
    end_month: str | None = None,
) -> dict | None:
    if not monthly:
        return None

    first_key = min(monthly)
    last_key = max(monthly)
    key = period if period in {*PERIOD_KEYS, "custom"} else "1y"
    label = PERIOD_LABELS[key]

    if key == "custom":
        start_key = _parse_month_key(start_month) or _shift_month(last_key, -11)
        end_key = _parse_month_key(end_month) or last_key
        if start_key > end_key:
            start_key, end_key = end_key, start_key
    elif key == "all":
        start_key = first_key
        end_key = last_key
    elif key == "ytd":
        start_key = (last_key[0], 1)
        end_key = last_key
    else:
        start_key = _shift_month(last_key, -(_period_history_months(key) - 1))
        end_key = last_key

    months = _prepare_result_months(monthly, start_key, end_key)
    return {
        "key": key,
        "label": label,
        "months": months,
        "month_count": len(months),
        "start": _month_input_value(start_key),
        "end": _month_input_value(end_key),
    }


def _select_timeline_period(
    period: str = "1y",
    start_month: str | None = None,
    end_month: str | None = None,
    *,
    portfolio_snapshots: list[dict],
    contracts: list[dict],
    today: date | None = None,
) -> dict:
    today = today or date.today()
    anchor_key = (today.year, today.month)
    key = period if period in {*PERIOD_KEYS, "custom"} else "1y"
    label = PERIOD_LABELS[key]
    future_key = _shift_month(anchor_key, 6)

    if key == "custom":
        start_key = _parse_month_key(start_month) or _shift_month(anchor_key, -6)
        end_key = _parse_month_key(end_month) or future_key
        if start_key > end_key:
            start_key, end_key = end_key, start_key
    elif key == "all":
        first_keys = [(item["date"].year, item["date"].month) for item in portfolio_snapshots]
        first_keys.extend(
            (item_date.year, item_date.month)
            for contract in contracts
            for item_date in (contract.get("opened"), contract.get("expiry"))
            if item_date
        )
        start_key = min(first_keys, default=_shift_month(anchor_key, -6))
        end_key = future_key
    elif key == "ytd":
        start_key = (anchor_key[0], 1)
        end_key = future_key
    else:
        start_key = _shift_month(anchor_key, -_period_history_months(key))
        end_key = future_key

    return {
        "key": key,
        "label": label,
        "months": [],
        "month_count": len(_month_range(start_key, end_key)),
        "start": _month_input_value(start_key),
        "end": _month_input_value(end_key),
    }


def _period_history_months(key: str) -> int:
    return {
        "1m": 1,
        "3m": 3,
        "6m": 6,
        "1y": 12,
        "3y": 36,
        "5y": 60,
    }.get(key, 12)


def _prepare_result_months(
    monthly: dict[tuple[int, int], Decimal],
    start_key: tuple[int, int],
    end_key: tuple[int, int],
) -> list[dict]:
    period_months = [
        {"date": month_key, "value": monthly.get(month_key, Decimal())}
        for month_key in _month_range(start_key, end_key)
    ]
    maximum = max((abs(item["value"]) for item in period_months), default=Decimal(1)) or Decimal(1)
    for item in period_months:
        year, month = item["date"]
        item["label"] = f"{MONTH_LABELS[month - 1]} {str(year)[2:]}"
        item["has_value"] = item["value"] != 0
        item["value_label"] = _eur(item["value"], signed=True)
        item["height"] = float(abs(item["value"]) / maximum * 46)
        item["result_class"] = "positive" if item["value"] > 0 else ("negative" if item["value"] < 0 else "neutral")
    return period_months


def _build_portfolio_chart(
    portfolio_documents: list[tuple[Path, object]],
    selected_period: dict | None,
    today: date | None = None,
) -> dict:
    snapshots = portfolio_value_snapshots(portfolio_documents)
    if not snapshots:
        return {"available": False}

    today = today or date.today()
    anchor = max(today, snapshots[-1]["date"])
    if selected_period:
        start_key = _parse_month_key(selected_period["start"]) or _shift_month((anchor.year, anchor.month), -6)
        end_key = _parse_month_key(selected_period["end"]) or _shift_month((anchor.year, anchor.month), 6)
    else:
        start_key = _shift_month((anchor.year, anchor.month), -6)
        end_key = _shift_month((anchor.year, anchor.month), 6)
    period_start, period_end = _period_bounds(start_key, end_key)
    chart_line_end = min(today, period_end)
    series = _portfolio_chart_series(snapshots, start_key, end_key, chart_line_end)
    total_days = max((period_end - period_start).days, 1)
    values = [item["value"] for item in series]
    minimum, maximum = _chart_domain(values)
    span = maximum - minimum or Decimal(1)
    latest_value = snapshots[-1]["value"]
    latest_y = 100 - float((latest_value - minimum) / span * 100)
    points = []
    for item in series:
        x = (item["date"] - period_start).days / total_days * 100
        y = 100 - float((item["value"] - minimum) / span * 100)
        points.append(
            {
                "x": round(x, 3),
                "y": round(y, 3),
                "date_label": item["date"].strftime("%d-%m-%Y"),
                "value_label": _eur(item["value"]),
                "estimated": item["estimated"],
            }
        )

    return {
        "available": True,
        "line": _svg_polyline(points),
        "area": _svg_area(points),
        "points": points,
        "min_label": _eur(minimum),
        "mid_label": _eur((minimum + maximum) / Decimal(2)),
        "max_label": _eur(maximum),
        "axis_max_value": maximum,
        "latest_axis_label": _eur(latest_value),
        "latest_axis_y": round(latest_y, 3),
        "latest_reference": {
            "x": points[-1]["x"],
            "y": points[-1]["y"],
        },
        "first_label": _month_axis_label(start_key),
        "last_label": _month_axis_label(end_key),
        "month_ticks": _portfolio_month_ticks(start_key, end_key, period_start, period_end),
        "start_date": period_start,
        "end_date": period_end,
        "latest_value": _eur(latest_value),
        "latest_raw_value": latest_value,
        "uses_estimates": any(point["estimated"] for point in points),
    }


def _build_xsp_put_lanes(contracts: list[dict], portfolio_chart: dict) -> list[dict]:
    if not portfolio_chart.get("available"):
        return []

    period_start = portfolio_chart["start_date"]
    period_end = portfolio_chart["end_date"]
    total_days = max((period_end - period_start).days, 1)
    xsp_puts = [
        contract
        for contract in contracts
        if contract["status"] == "Open"
        and _is_xsp_put(contract)
        and contract["opened"]
        and contract["expiry"]
    ]
    xsp_puts.sort(key=lambda item: (abs(item["current_value"]), item["expiry"]), reverse=True)

    if not xsp_puts:
        return []

    values = [abs(contract["current_value"]) for contract in xsp_puts]
    max_value = max(values, default=Decimal())
    axis_max = _log_axis_max(portfolio_chart.get("axis_max_value", max_value))
    axis_ticks = _xsp_axis_ticks(axis_max)
    lanes = []
    for index, contract in enumerate(xsp_puts):
        visible_start = max(contract["opened"], period_start)
        visible_end = min(contract["expiry"], period_end)
        if visible_start >= visible_end:
            continue
        left = (visible_start - period_start).days / total_days * 100
        width = max((visible_end - visible_start).days / total_days * 100, 1.5)
        current_value = abs(contract["current_value"])
        value_rank = _log_axis_rank(current_value, axis_max)
        lanes.append(
            {
                "label": f"XSP Put {contract['strike']}",
                "value": contract["current_value"],
                "value_label": _eur(abs(contract["current_value"])),
                "expiry_label": contract["expiry_label"],
                "opened_label": contract["opened_label"],
                "left": round(left, 3),
                "width": round(width, 3),
                "rank": round(value_rank, 3),
                "axis_ticks": axis_ticks,
            }
        )
    return lanes


def _build_hedge_renewal_marker(contracts: list[dict], portfolio_chart: dict, renewal_weeks: int) -> dict:
    renewal_weeks = min(max(renewal_weeks, 1), 12)
    options = [
        contract
        for contract in contracts
        if contract["status"] == "Open"
        and _is_xsp_put(contract)
        and contract["expiry"]
    ]
    controls = [
        {"weeks": weeks, "label": f"{weeks}w", "active": weeks == renewal_weeks}
        for weeks in (2, 4, 6, 8)
    ]
    if not portfolio_chart.get("available") or not options:
        return {"available": False, "weeks": renewal_weeks, "controls": controls}

    latest = max(options, key=lambda item: item["expiry"])
    renewal_date = latest["expiry"] - timedelta(weeks=renewal_weeks)
    period_start = portfolio_chart["start_date"]
    period_end = portfolio_chart["end_date"]
    if renewal_date < period_start or renewal_date > period_end:
        return {
            "available": False,
            "weeks": renewal_weeks,
            "controls": controls,
            "date_label": renewal_date.strftime("%d-%m-%Y"),
            "short_date_label": _short_date_label(renewal_date),
        }

    total_days = max((period_end - period_start).days, 1)
    return {
        "available": True,
        "weeks": renewal_weeks,
        "controls": controls,
        "x": round((renewal_date - period_start).days / total_days * 100, 3),
        "date_label": renewal_date.strftime("%d-%m-%Y"),
        "short_date_label": _short_date_label(renewal_date),
        "expiry_label": latest["expiry_label"],
        "label": f"Vernieuwen {renewal_date.strftime('%d-%m-%Y')}",
    }


def _build_income_chart(monthly: dict[tuple[int, int], Decimal], portfolio_chart: dict) -> dict:
    if not portfolio_chart.get("available"):
        return {"available": False}

    period_start = portfolio_chart["start_date"]
    period_end = portfolio_chart["end_date"]
    start_key = (period_start.year, period_start.month)
    end_key = _shift_month((period_end.year, period_end.month), -1)
    total_days = max((period_end - period_start).days, 1)
    months = _month_range(start_key, end_key)
    values = [monthly.get(month_key, Decimal()) for month_key in months]
    maximum = max((abs(value) for value in values), default=Decimal()) or Decimal(1)
    bars = []
    for month_key, value in zip(months, values):
        if value == 0:
            continue
        month_start = _month_date(month_key)
        month_end = _month_date(_shift_month(month_key, 1))
        visible_start = max(month_start, period_start)
        visible_end = min(month_end, period_end)
        if visible_start >= visible_end:
            continue
        left = (visible_start - period_start).days / total_days * 100
        width = max((visible_end - visible_start).days / total_days * 100, 0.8)
        bars.append(
            {
                "left": round(left, 3),
                "width": round(width, 3),
                "height": round(float(abs(value) / maximum * 46), 3),
                "value_label": _eur(value, signed=True),
                "label": _month_axis_label(month_key),
                "result_class": "positive" if value > 0 else "negative",
            }
        )

    return {
        "available": bool(bars),
        "bars": bars,
        "max_label": _eur(maximum, signed=True),
        "min_label": _eur(-maximum, signed=True),
    }


def _build_strike_target(market_data: dict, percent_below: Decimal) -> dict:
    percent_below = min(max(percent_below, Decimal()), Decimal("80"))
    controls = {
        "value": _number(percent_below),
        "label": f"{_number(percent_below)}%",
    }
    if not market_data.get("available"):
        return {
            "available": False,
            "controls": controls,
            "message": "Geen S&P 500-data",
        }

    xsp_value = _market_decimal(str(market_data.get("xsp_value", "")))
    if xsp_value <= 0:
        return {
            "available": False,
            "controls": controls,
            "message": "Geen geldige XSP-stand",
        }

    raw_strike = xsp_value * (Decimal(100) - percent_below) / Decimal(100)
    rounded_strike = _round_down_to_step(raw_strike, Decimal(5))
    return {
        "available": True,
        "controls": controls,
        "percent_label": f"{_number(percent_below)}%",
        "index_label": market_data.get("value_label", ""),
        "xsp_label": market_data.get("xsp_value_label", ""),
        "strike": _number(rounded_strike),
        "strike_label": f"XSP {_number(rounded_strike)}",
        "raw_strike": _number(raw_strike),
        "source_label": f"{market_data.get('label', 'S&P 500')} · {market_data.get('date_label', '')}",
    }


def _round_down_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        return value
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step


def _build_tail_hedge_status(
    contracts: list[dict],
    portfolio_chart: dict,
    portfolio_snapshots: list[dict],
    hedge_renewal: dict,
    strike_target: dict,
    hedge_budget_percent: Decimal,
    today: date | None = None,
) -> dict:
    today = today or date.today()
    hedge_budget_percent = _clamp_hedge_budget_percent(hedge_budget_percent)
    target_min = max(hedge_budget_percent - TAIL_HEDGE_BAND_WIDTH, Decimal())
    target_max = hedge_budget_percent + TAIL_HEDGE_BAND_WIDTH
    portfolio_value = portfolio_chart.get("latest_raw_value", Decimal())
    xsp_puts = [contract for contract in contracts if _is_xsp_put(contract)]
    open_xsp_puts = [contract for contract in xsp_puts if contract["status"] == "Open"]
    open_value = sum((abs(contract["current_value"]) for contract in open_xsp_puts), Decimal())
    hedge_at_risk = _ratio_percent(open_value, portfolio_value)

    budget_start = today - timedelta(days=365)
    net_spend = _net_xsp_hedge_cost(xsp_puts, budget_start, today)
    next_buy_budget = _monthly_tail_hedge_budget_amount(portfolio_value, hedge_budget_percent)
    rolling_budget = _annual_tail_hedge_budget(
        portfolio_snapshots,
        today,
        fallback_value=portfolio_value,
        hedge_budget_percent=hedge_budget_percent,
    )
    budget_used = _ratio_percent(net_spend, rolling_budget)

    renewal_date = _parse_date(hedge_renewal.get("date_label", "")) if hedge_renewal.get("date_label") else None
    renewal_days = (renewal_date - today).days if renewal_date else None
    renewal_window_days = int(hedge_renewal.get("weeks", 4)) * 7
    action_label = "Geen roll gepland"
    action_chip = "Geen open hedge"
    if renewal_days is not None:
        action_label = f"Roll {_relative_days_label(renewal_days)}"
        action_chip = f"Rond {_short_date_label(renewal_date)}"
    strike_chip = strike_target["strike_label"] if strike_target.get("available") else "Strike onbekend"
    buy_budget_chip = f"Koop {_eur(next_buy_budget)}"

    return {
        "available": portfolio_value > 0,
        "cards": [
            {
                "label": "Hedge at risk",
                "class": "tail-hedge-risk",
                "value": _percent_label(hedge_at_risk),
                "chips": [
                    f"Doelzone {_percent_label(target_min)}-{_percent_label(target_max)}",
                    _eur(open_value),
                ],
                "gauge": _tail_hedge_gauge(
                    hedge_at_risk,
                    maximum=hedge_budget_percent * Decimal(2),
                    label=_compact_percent_label(hedge_budget_percent),
                    green_start=_ratio_percent(target_min, hedge_budget_percent * Decimal(2)),
                    green_end=_ratio_percent(target_max, hedge_budget_percent * Decimal(2)),
                ),
            },
            {
                "label": "12m budget",
                "class": "tail-hedge-budget",
                "value": _percent_label(budget_used),
                "chips": [f"{_eur(net_spend)} / {_eur(rolling_budget)}"],
                "gauge": _tail_hedge_gauge(
                    budget_used,
                    maximum=Decimal("200"),
                    label="100%",
                    green_start=Decimal("42"),
                    green_end=Decimal("58"),
                ),
            },
            {
                "label": "Actie",
                "class": "tail-hedge-action",
                "value": action_label,
                "chips": [action_chip, buy_budget_chip, strike_chip],
                "gauge": _roll_action_gauge(renewal_days, renewal_window_days) if renewal_days is not None else None,
            },
        ],
    }


def _ratio_percent(value: Decimal, total: Decimal) -> Decimal:
    if total <= 0:
        return Decimal()
    return value / total * Decimal(100)


def _clamp_hedge_budget_percent(value: Decimal) -> Decimal:
    return min(max(value, Decimal("0.05")), Decimal("2.00"))


def _tail_hedge_gauge(
    value: Decimal,
    *,
    maximum: Decimal,
    label: str,
    green_start: Decimal,
    green_end: Decimal,
) -> dict:
    return {
        "position": _gauge_position(value, maximum),
        "green_start": _css_percent(green_start),
        "green_end": _css_percent(green_end),
        "label": label,
    }


def _roll_action_gauge(days_until_roll: int, window_days: int) -> dict:
    window = max(window_days, 1)
    elapsed = Decimal(window - min(max(days_until_roll, 0), window))
    return _tail_hedge_gauge(
        elapsed,
        maximum=Decimal(window),
        label="roll",
        green_start=Decimal(),
        green_end=Decimal("70"),
    )


def _gauge_position(value: Decimal, maximum: Decimal) -> float:
    if maximum <= 0:
        return 2
    position = value / maximum * Decimal(100)
    position = min(max(position, Decimal("2")), Decimal("98"))
    return round(float(position), 3)


def _css_percent(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.001"))
    return f"{_number(rounded)}%"


def _is_xsp_put(contract: dict) -> bool:
    return contract.get("underlying") == "XSP" and contract.get("kind") == "Put"


def _net_xsp_hedge_cost(contracts: list[dict], start: date, end: date) -> Decimal:
    period_contracts = [
        contract
        for contract in contracts
        if contract.get("opened") and start <= contract["opened"] <= end
    ]
    cashflow = sum((contract.get("cashflow", Decimal()) for contract in period_contracts), Decimal())
    open_value = sum(
        (
            contract.get("current_value", Decimal())
            for contract in period_contracts
            if contract.get("status") == "Open"
        ),
        Decimal(),
    )
    return -(cashflow + open_value)


def _monthly_tail_hedge_budget_amount(portfolio_value: Decimal, hedge_budget_percent: Decimal) -> Decimal:
    return max(portfolio_value, Decimal()) * hedge_budget_percent / Decimal(100)


def _annual_tail_hedge_budget(
    snapshots: list[dict],
    today: date,
    fallback_value: Decimal,
    hedge_budget_percent: Decimal,
) -> Decimal:
    start_key = _shift_month((today.year, today.month), -11)
    total = Decimal()
    for month_key in _month_range(start_key, (today.year, today.month)):
        month_value = _estimated_portfolio_value(snapshots, _month_date(month_key)) if snapshots else fallback_value
        total += _monthly_tail_hedge_budget_amount(month_value, hedge_budget_percent)
    return total


def _percent_label(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01'))}%".replace(".", ",")


def _compact_percent_label(value: Decimal) -> str:
    return f"{_number(value)}%".replace(".", ",")


def _relative_days_label(days: int) -> str:
    if days < 0:
        return f"{abs(days)} dagen geleden"
    if days == 0:
        return "vandaag"
    if days == 1:
        return "over 1 dag"
    return f"over {days} dagen"


def _market_decimal(value: str) -> Decimal:
    if not value:
        return Decimal()
    try:
        return Decimal(value.replace(",", "."))
    except InvalidOperation:
        return Decimal()


def _portfolio_month_ticks(
    start_key: tuple[int, int],
    end_key: tuple[int, int],
    period_start: date,
    period_end: date,
) -> list[dict]:
    total_days = max((period_end - period_start).days, 1)
    months = _month_range(start_key, end_key)
    if len(months) <= 15:
        tick_months = months
        label_for_tick = _month_axis_label
    elif len(months) <= 42:
        tick_months = [month_key for month_key in months if month_key[1] in {1, 4, 7, 10}]
        label_for_tick = _month_axis_label
    else:
        tick_months = [month_key for month_key in months if month_key[1] == 1]
        label_for_tick = _year_axis_label

    return [
        {
            "label": label_for_tick(month_key),
            "x": round((_month_date(month_key) - period_start).days / total_days * 100, 3),
        }
        for month_key in tick_months
    ]


def _portfolio_chart_series(
    snapshots: list[dict],
    start_key: tuple[int, int],
    end_key: tuple[int, int],
    line_end: date,
) -> list[dict]:
    snapshot_points = sorted(snapshots, key=lambda item: item["date"])
    series = []
    for month_key in _month_range(start_key, end_key):
        month_date = _month_date(month_key)
        if month_date > line_end:
            break
        exact = next((item for item in snapshot_points if item["date"].year == month_key[0] and item["date"].month == month_key[1]), None)
        if exact:
            value = exact["value"]
            estimated = False
        else:
            value = _estimated_portfolio_value(snapshot_points, month_date)
            estimated = True
        series.append({"date": month_date, "value": value, "estimated": estimated})
    if series and series[-1]["date"] < line_end:
        series.append(
            {
                "date": line_end,
                "value": _estimated_portfolio_value(snapshot_points, line_end),
                "estimated": True,
            }
        )
    return series


def _estimated_portfolio_value(snapshots: list[dict], target_date: date) -> Decimal:
    previous = next((item for item in reversed(snapshots) if item["date"] <= target_date), None)
    following = next((item for item in snapshots if item["date"] >= target_date), None)
    if previous and following and previous["date"] != following["date"]:
        total_days = Decimal((following["date"] - previous["date"]).days)
        elapsed_days = Decimal((target_date - previous["date"]).days)
        ratio = elapsed_days / total_days if total_days else Decimal()
        return previous["value"] + (following["value"] - previous["value"]) * ratio
    if previous:
        return previous["value"]
    if following:
        return _backfilled_portfolio_value(following, target_date)
    return Decimal()


def _backfilled_portfolio_value(first_snapshot: dict, target_date: date) -> Decimal:
    months_back = max(
        (first_snapshot["date"].year - target_date.year) * 12
        + first_snapshot["date"].month
        - target_date.month,
        0,
    )
    if months_back == 0:
        return first_snapshot["value"]

    drift = min(Decimal(months_back) * Decimal("0.0075"), Decimal("0.18"))
    wobble = Decimal(((months_back % 5) - 2)) * Decimal("0.0018")
    factor = max(Decimal("0.72"), Decimal(1) - drift + wobble)
    return first_snapshot["value"] * factor


def _month_date(month_key: tuple[int, int]) -> date:
    year, month = month_key
    return date(year, month, 1)


def _month_axis_label(month_key: tuple[int, int]) -> str:
    year, month = month_key
    return f"{MONTH_LABELS[month - 1]} {str(year)[2:]}"


def _year_axis_label(month_key: tuple[int, int]) -> str:
    year, _ = month_key
    return str(year)


def _short_date_label(value: date) -> str:
    return f"{value.day}-{value.month}"


def _chart_domain(values: list[Decimal]) -> tuple[Decimal, Decimal]:
    raw_minimum = min(values, default=Decimal())
    raw_maximum = max(values, default=Decimal())
    if raw_minimum == raw_maximum:
        padding = max(raw_maximum.copy_abs() * Decimal("0.04"), Decimal(100))
        raw_minimum -= padding
        raw_maximum += padding

    padding = max((raw_maximum - raw_minimum) * Decimal("0.08"), raw_maximum.copy_abs() * Decimal("0.02"), Decimal(1))
    padded_minimum = raw_minimum - padding
    padded_maximum = raw_maximum + padding
    step = _nice_axis_step(padded_maximum - padded_minimum, tick_count=4)
    minimum = (padded_minimum / step).to_integral_value(rounding=ROUND_FLOOR) * step
    maximum = (padded_maximum / step).to_integral_value(rounding=ROUND_CEILING) * step
    return minimum, maximum


def _nice_axis_step(span: Decimal, tick_count: int) -> Decimal:
    if span <= 0:
        return Decimal(100)
    raw_step = float(span / Decimal(max(tick_count, 1)))
    magnitude = 10 ** math.floor(math.log10(raw_step))
    normalized = raw_step / magnitude
    if normalized <= 1:
        step = 1
    elif normalized <= 2:
        step = 2
    elif normalized <= 5:
        step = 5
    else:
        step = 10
    return Decimal(str(step * magnitude))


def _log_axis_max(value: Decimal) -> Decimal:
    if value <= 0:
        return Decimal(10)

    target = float(value * Decimal("1.12"))
    magnitude = 10 ** math.floor(math.log10(target))
    for step in (1, 2, 5, 10):
        candidate = Decimal(step * magnitude)
        if candidate >= Decimal(str(target)):
            return candidate
    return Decimal(10 * magnitude)


def _log_axis_rank(value: Decimal, axis_max: Decimal) -> float:
    if value <= 0 or axis_max <= 0:
        return 100.0
    return 100 - (math.log1p(float(value)) / math.log1p(float(axis_max)) * 100)


def _xsp_axis_ticks(axis_max: Decimal) -> list[dict]:
    ticks = []
    value = axis_max
    while value >= 1:
        ticks.append(
            {
                "label": _eur(value),
                "y": round(_log_axis_rank(value, axis_max), 3),
            }
        )
        value /= Decimal(10)
    ticks.append({"label": _eur(Decimal()), "y": 100.0})
    return ticks


def _svg_polyline(points: list[dict]) -> str:
    return " ".join(f"{point['x']},{point['y']}" for point in points)


def _svg_area(points: list[dict]) -> str:
    if not points:
        return ""
    return f"{points[0]['x']},100 {_svg_polyline(points)} {points[-1]['x']},100"


def _period_bounds(start_key: tuple[int, int], end_key: tuple[int, int]) -> tuple[date, date]:
    start_year, start_month = start_key
    after_end_year, after_end_month = _shift_month(end_key, 1)
    return date(start_year, start_month, 1), date(after_end_year, after_end_month, 1)


def _parse_month_key(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m")
    except ValueError:
        return None
    return parsed.year, parsed.month


def _month_input_value(month_key: tuple[int, int]) -> str:
    year, month = month_key
    return f"{year:04d}-{month:02d}"


def _month_range(start: tuple[int, int], end: tuple[int, int]) -> list[tuple[int, int]]:
    current = start
    months = []
    while current <= end:
        months.append(current)
        current = _shift_month(current, 1)
    return months


def _shift_month(month_key: tuple[int, int], offset: int) -> tuple[int, int]:
    year, month = month_key
    index = year * 12 + month - 1 + offset
    return index // 12, index % 12 + 1


def _parse_contract(product: str) -> dict | None:
    for pattern in OPTION_PATTERNS:
        match = pattern.match(product.strip().upper())
        if match:
            values = match.groupdict()
            expiry = _parse_expiry(values["expiry"])
            if not expiry:
                return None
            strike = Decimal(values["strike"])
            return {
                "underlying": values["underlying"],
                "kind": "Call" if values["kind"] == "C" else "Put",
                "strike": _number(strike),
                "expiry": expiry,
            }
    return None


def _parse_expiry(value: str) -> date | None:
    try:
        day = int(value[:2])
        month = MONTHS[value[2:5]]
        year = 2000 + int(value[5:])
        return date(year, month, day)
    except (KeyError, ValueError):
        return None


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


def _number(value: Decimal) -> str:
    rendered = f"{value:f}"
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def _eur(value: Decimal, signed: bool = False) -> str:
    rounded = abs(value)
    amount = f"{rounded:,.0f}".replace(",", ".")
    if signed and value < 0:
        return f"−€ {amount}"
    if signed and value > 0:
        return f"+€ {amount}"
    return f"€ {amount}"
