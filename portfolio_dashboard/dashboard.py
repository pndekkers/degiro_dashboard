"""Aggregate imported DEGIRO exports into dashboard-ready values."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .degiro_files import (
    MAX_GAP,
    CombinedRows,
    combine_rows,
    latest_portfolio,
    load_exports,
    starts_with_existing_balance,
)
from .etf_profiles import REGION_DISPLAY_ORDER, SECTOR_DISPLAY_ORDER, holding_identity, load_etf_profiles, load_etf_refresh_date
from .imports.degiro_csv import CsvImportError, DegiroFileKind
from .performance import calculate_performance
from .portfolio_snapshot import PortfolioSnapshot, Position, build_portfolio_snapshot

COLORS = ("#176b4d", "#4aa578", "#8bc4a2", "#d4a72c", "#db7c5c", "#6f82a8", "#9b73ad", "#b8c2ba")
REGION_COLORS = {
    "North America": "#176b4d",
    "United Kingdom": "#4aa578",
    "Europe Developed": "#79b995",
    "Europe Emerging": "#bdd8c5",
    "Japan": "#db7c5c",
    "Asia Developed": "#9b73ad",
    "Asia Emerging": "#6f82a8",
    "Australasia": "#d4a72c",
    "Latin America": "#c5634e",
    "Africa/Middle East": "#526c9b",
    "Other": "#9aa59e",
}
SECTOR_COLORS = {
    "Technology": "#176b4d",
    "Financial Services": "#3b8f69",
    "Healthcare": "#70ad8e",
    "Consumer Cyclical": "#db7c5c",
    "Consumer Defensive": "#b95f67",
    "Communication Services": "#d4a72c",
    "Industrials": "#e0be5b",
    "Energy": "#9bc9ae",
    "Utilities": "#526c9b",
    "Basic Materials": "#6f82a8",
    "Real Estate": "#9b73ad",
    "Other": "#9aa59e",
}
MONTHS = ("jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec")
VISIBLE_EXPOSURES = 5
DUTCH_LABELS = {
    "North America": "Noord-Amerika",
    "United Kingdom": "Verenigd Koninkrijk",
    "Europe Developed": "Europa ontwikkeld",
    "Europe Emerging": "Europa opkomend",
    "Asia Developed": "Azië ontwikkeld",
    "Asia Emerging": "Azië opkomend",
    "Australasia": "Australië en Nieuw-Zeeland",
    "Latin America": "Latijns-Amerika",
    "Africa/Middle East": "Afrika en Midden-Oosten",
    "Technology": "Technologie",
    "Financial Services": "Financieel",
    "Healthcare": "Gezondheidszorg",
    "Consumer Cyclical": "Cyclische consumptie",
    "Consumer Defensive": "Defensieve consumptie",
    "Communication Services": "Communicatie",
    "Industrials": "Industrie",
    "Energy": "Energie",
    "Utilities": "Nutsbedrijven",
    "Basic Materials": "Grondstoffen",
    "Real Estate": "Vastgoed",
    "Other": "Overig",
}


def build_dashboard(
    upload_dir: Path,
    *,
    income_view: str = "12m",
    activity_view: str = "12m",
) -> dict:
    exports = load_exports(upload_dir)
    portfolio = latest_portfolio(exports)
    if not portfolio:
        return {"available": False}
    try:
        snapshot = build_portfolio_snapshot(portfolio.path, portfolio.document)
    except CsvImportError:
        return {"available": False}

    snapshot_date = snapshot.as_of.strftime("%d-%m-%Y")
    allocation = _allocation(snapshot.positions)
    total_value = snapshot.total_value_eur
    cash = snapshot.cash_value_eur
    positions = sum(not position.is_cash for position in snapshot.positions)

    account = combine_rows(exports, DegiroFileKind.ACCOUNT_STATEMENT)
    transactions = combine_rows(exports, DegiroFileKind.TRANSACTIONS)
    anchor = max(
        (value for value in (account.last_date, transactions.last_date) if value),
        default=snapshot.as_of,
    )
    month_keys = _last_months(anchor, 12)

    income, lifetime_net_dividend, lifetime_costs, unmatched = _income_data(account.rows, month_keys)
    activity = _activity_data(transactions.rows, month_keys)
    income_view = _resolve_view(income_view)
    activity_view = _resolve_view(activity_view)
    income_chart_data = _income_chart_for_view(
        account.rows,
        income,
        lifetime_net_dividend,
        lifetime_costs,
        _income_years(account.rows),
        income_view,
    )
    activity_chart_data = _activity_chart_for_view(
        transactions.rows,
        activity,
        _activity_years(transactions.rows),
        activity_view,
    )
    etf_analysis = _etf_analysis(portfolio.document.rows)
    performance = calculate_performance(account.rows, total_value, snapshot.as_of)
    if performance["available"]:
        performance.update(
            {
                "start_date_label": performance["start_date"].strftime("%d-%m-%Y"),
                "net_contributions_label": _eur(performance["net_contributions"]),
                "total_result_label": _eur_signed(performance["total_result"]),
                "modified_dietz_label": _percent(performance["modified_dietz"]),
                "annualized_return_label": _percent(performance["annualized_return"]),
            }
        )
    chart_max = max(
        [item["dividend"] for item in income_chart_data]
        + [item["costs"] for item in income_chart_data]
        + [Decimal(1)]
    )
    activity_max = max(
        [item["buys"] for item in activity_chart_data]
        + [item["sells"] for item in activity_chart_data]
        + [1]
    )

    # A ring cannot show a negative share, so short positions only appear in the list.
    ring_total = sum((max(item["value"], Decimal()) for item in allocation), Decimal())
    offset = Decimal()
    for index, item in enumerate(allocation):
        item["color"] = COLORS[index % len(COLORS)]
        item["percent"] = item["value"] / total_value * 100 if total_value > 0 else Decimal()
        item["ring_percent"] = (
            max(item["value"], Decimal()) / ring_total * 100 if ring_total else Decimal()
        )
        item["offset"] = offset
        offset += item["ring_percent"]
        item["value_label"] = _eur(item["value"])
        item["percent_label"] = _share(item["percent"])

    for item in income_chart_data:
        item["dividend_height"] = float(item["dividend"] / chart_max * 100)
        item["cost_height"] = float(item["costs"] / chart_max * 100)
        item["dividend_label"] = _eur(item["dividend"])
        item["dividend_rounded"] = _eur(item["dividend"])
        item["cost_label"] = _eur(item["costs"])
        item["cost_rounded"] = _eur(item["costs"])
    for item in activity_chart_data:
        item["buy_height"] = item["buys"] / activity_max * 100
        item["sell_height"] = item["sells"] / activity_max * 100

    portfolio_charts = _portfolio_charts(etf_analysis, income, activity)

    return {
        "available": True,
        "snapshot_date": snapshot_date,
        "total_value": _eur(total_value),
        "invested_value": _eur(total_value - cash),
        "cash": _eur(cash),
        "performance": performance,
        "positions": positions,
        "net_dividend": _eur(lifetime_net_dividend),
        "costs": _eur(lifetime_costs),
        "account_since": _day(account.first_date),
        "has_short_positions": any(item["value"] < 0 for item in allocation),
        "warnings": _data_warnings(snapshot, account, performance, unmatched),
        "allocation": allocation,
        "income": income,
        "activity": activity,
        "income_chart": {
            "series": income_chart_data,
            "selected_view": income_view,
            "options": _view_options(income_view),
            "eyebrow": _view_eyebrow(income_view),
            "dividend_total": _eur(sum((item["dividend"] for item in income_chart_data), Decimal())),
            "costs_total": _eur(sum((item["costs"] for item in income_chart_data), Decimal())),
            "aria_label": _view_aria_label("Dividend en kosten", income_view),
        },
        "activity_chart": {
            "series": activity_chart_data,
            "selected_view": activity_view,
            "options": _view_options(activity_view),
            "eyebrow": _view_eyebrow(activity_view),
            "aria_label": _view_aria_label("Aankopen en verkopen", activity_view),
        },
        "etf_analysis": etf_analysis,
        "portfolio_charts": portfolio_charts,
    }


def _allocation(positions: tuple[Position, ...]) -> list[dict]:
    grouped = defaultdict(Decimal)
    etf_profiles = load_etf_profiles()
    group_names = {"cash": "Cash", "crypto": "Crypto", "option": "Opties"}
    for position in positions:
        name = group_names.get(position.asset_class, position.name)
        if position.asset_class == "equity_etf":
            profile = etf_profiles[position.isin]
            name = profile.get("ticker") or profile["name"]
        grouped[name] += position.market_value_eur
    items = [{"name": name, "value": value} for name, value in grouped.items()]
    return sorted(items, key=lambda item: item["value"], reverse=True)


def _data_warnings(
    snapshot: PortfolioSnapshot, account: CombinedRows, performance: dict, unmatched: int
) -> list[str]:
    """Name every known reason why the figures may be incomplete."""
    warnings = [warning for warning in snapshot.warnings if "positie overgeslagen" in warning]
    if not account.rows:
        return warnings
    if starts_with_existing_balance(account.rows):
        warnings.append(
            f"Je rekeningoverzicht begint op {_day(account.first_date)} met een bestaand saldo. "
            "Upload ook de oudere periode, anders kloppen inleg en rendement niet."
        )
    for start, end in account.gaps:
        warnings.append(
            f"Tussen {_day(start)} en {_day(end)} ontbreken mogelijk rekeninggegevens. "
            "Stortingen, dividend en kosten uit die periode tellen dan niet mee."
        )
    if account.last_date and snapshot.as_of - account.last_date > MAX_GAP:
        warnings.append(
            f"Je rekeningoverzicht loopt tot {_day(account.last_date)}, je portefeuille is van "
            f"{_day(snapshot.as_of)}. Stortingen daartussen tellen niet mee in het rendement."
        )
    if performance.get("unrecognised"):
        names = ", ".join(performance["unrecognised"])
        warnings.append(f"Niet meegeteld als storting of opname: {names}.")
    if unmatched:
        warnings.append(
            f"Voor {unmatched} boeking{'en' if unmatched != 1 else ''} in vreemde valuta is geen "
            "wisselkoers gevonden. Die tellen niet mee in dividend en kosten."
        )
    return warnings


def _income_data(rows: list[list[str]], month_keys: list[tuple[int, int]], conversions: list | None = None):
    monthly = defaultdict(lambda: {"dividend": Decimal(), "costs": Decimal()})
    conversions = _conversion_rates(rows) if conversions is None else conversions
    lifetime_dividend = Decimal()
    lifetime_costs = Decimal()
    unmatched = 0

    dividend_groups = defaultdict(lambda: {"amount": Decimal(), "date": None})
    for row in rows:
        row_date = _date(row[0])
        if not row_date:
            continue
        description = row[5].casefold()
        amount = _decimal(row[8])
        currency = row[7]

        if description in {"dividend", "dividendbelasting"}:
            key = (row[2], row[3], row[4], description, currency)
            dividend_groups[key]["amount"] += amount
            dividend_groups[key]["date"] = row_date

    for (*_, currency), values in dividend_groups.items():
        amount = values["amount"]
        row_date = values["date"]
        if not amount:
            continue
        converted = _to_eur(amount, currency, row_date, conversions)
        if converted is None:
            unmatched += 1
            continue
        lifetime_dividend += converted
        monthly[(row_date.year, row_date.month)]["dividend"] += converted

    for row in rows:
        row_date = _date(row[0])
        if not row_date:
            continue
        description = row[5].casefold()
        if description.startswith("degiro ") and description != "degiro cash sweep transfer":
            amount = _decimal(row[8])
            currency = row[7]
            converted = _to_eur(amount, currency, row_date, conversions)
            if converted is None:
                unmatched += 1
                continue
            cost = -converted
            lifetime_costs += cost
            monthly[(row_date.year, row_date.month)]["costs"] += cost

    series = []
    for year, month in month_keys:
        values = monthly[(year, month)]
        series.append(
            {
                "label": f"{MONTHS[month - 1]} {str(year)[2:]}",
                "dividend": max(values["dividend"], Decimal()),
                "costs": max(values["costs"], Decimal()),
            }
        )
    return series, lifetime_dividend, lifetime_costs, unmatched


def _conversion_rates(rows: list[list[str]]) -> list[tuple[str, Decimal, date, Decimal]]:
    rates = []
    for row in rows:
        row_date = _date(row[0])
        rate = _decimal(row[6])
        if row[5].casefold() == "valuta debitering" and row_date and rate:
            rates.append((row[7], abs(_decimal(row[8])), row_date, rate))
    return rates


def _to_eur(
    amount: Decimal,
    currency: str,
    row_date: date,
    conversions: list[tuple[str, Decimal, date, Decimal]],
) -> Decimal | None:
    if not currency or currency == "EUR":
        return amount
    nearby = [
        (candidate_amount != abs(amount), abs((conversion_date - row_date).days), rate)
        for candidate_currency, candidate_amount, conversion_date, rate in conversions
        if candidate_currency == currency and abs((conversion_date - row_date).days) <= 7
    ]
    if not nearby:
        return None
    # DEGIRO often converts dividend and tax as one net amount, so without an exact
    # match the closest rate for the same currency is used.
    return amount / min(nearby)[2]


def _activity_data(rows: list[list[str]], month_keys: list[tuple[int, int]]) -> list[dict]:
    monthly = defaultdict(lambda: {"buys": 0, "sells": 0})
    for row in rows:
        row_date = _date(row[0])
        if not row_date:
            continue
        quantity = _decimal(row[6])
        if quantity > 0:
            monthly[(row_date.year, row_date.month)]["buys"] += 1
        elif quantity < 0:
            monthly[(row_date.year, row_date.month)]["sells"] += 1
    return [
        {"label": f"{MONTHS[month - 1]} {str(year)[2:]}", **monthly[(year, month)]}
        for year, month in month_keys
    ]


def _income_years(rows: list[list[str]]) -> list[int]:
    years = set()
    for row in rows:
        row_date = _date(row[0])
        description = row[5].casefold()
        if row_date and (
            description in {"dividend", "dividendbelasting"}
            or (description.startswith("degiro ") and description != "degiro cash sweep transfer")
        ):
            years.add(row_date.year)
    return sorted(years, reverse=True)


def _activity_years(rows: list[list[str]]) -> list[int]:
    return sorted(
        {
            row_date.year
            for row in rows
            if (row_date := _date(row[0])) and _decimal(row[6]) != 0
        },
        reverse=True,
    )


def _resolve_view(value: str) -> str:
    return value if value in {"12m", "yearly", "all"} else "12m"


def _view_options(selected: str) -> list[dict]:
    values = [
        ("12m", "Laatste 12 maanden"),
        ("yearly", "Per jaar"),
        ("all", "Totaal"),
    ]
    return [
        {"value": value, "label": label, "selected": value == selected}
        for value, label in values
    ]


def _view_eyebrow(view: str) -> str:
    return {
        "12m": "Laatste 12 maanden",
        "yearly": "Per kalenderjaar",
        "all": "Hele historie",
    }[view]


def _view_aria_label(title: str, view: str) -> str:
    suffix = {
        "12m": "per maand over de laatste 12 maanden",
        "yearly": "per kalenderjaar",
        "all": "over de hele historie",
    }[view]
    return f"{title} {suffix}"


def _income_chart_for_view(
    rows: list[list[str]],
    trailing_income: list[dict],
    lifetime_dividend: Decimal,
    lifetime_costs: Decimal,
    years: list[int],
    view: str,
) -> list[dict]:
    if view == "12m":
        return [dict(item) for item in trailing_income]
    if view == "all":
        return [{"label": "Totaal", "dividend": lifetime_dividend, "costs": lifetime_costs}]

    # A December dividend can be converted in January, so keep every rate available.
    conversions = _conversion_rates(rows)
    series = []
    for year in sorted(years):
        year_rows = [
            row for row in rows if (row_date := _date(row[0])) and row_date.year == year
        ]
        _, dividend, costs, _ = _income_data(year_rows, [], conversions)
        series.append({"label": str(year), "dividend": dividend, "costs": costs})
    return series


def _activity_chart_for_view(
    rows: list[list[str]],
    trailing_activity: list[dict],
    years: list[int],
    view: str,
) -> list[dict]:
    if view == "12m":
        return [dict(item) for item in trailing_activity]

    def totals(selected_rows: list[list[str]]) -> tuple[int, int]:
        return (
            sum(_decimal(row[6]) > 0 for row in selected_rows),
            sum(_decimal(row[6]) < 0 for row in selected_rows),
        )

    if view == "all":
        buys, sells = totals(rows)
        return [{"label": "Totaal", "buys": buys, "sells": sells}]

    series = []
    for year in sorted(years):
        year_rows = [
            row for row in rows if (row_date := _date(row[0])) and row_date.year == year
        ]
        buys, sells = totals(year_rows)
        series.append({"label": str(year), "buys": buys, "sells": sells})
    return series


def _portfolio_charts(
    etf_analysis: dict,
    income: list[dict],
    activity: list[dict],
) -> dict:
    regions = []
    sectors = []
    if etf_analysis.get("available"):
        regions = [
            {"label": item["label"], "value": item["percent"], "value_label": item["percent_label"]}
            for item in etf_analysis["regions"]
        ]
        sectors = [
            {"label": item["label"], "value": item["percent"], "value_label": item["percent_label"]}
            for item in etf_analysis["sectors"]
        ]

    dividend = sum((item["dividend"] for item in income), Decimal())
    costs = sum((item["costs"] for item in income), Decimal())
    buys = sum(item["buys"] for item in activity)
    sells = sum(item["sells"] for item in activity)

    charts = {
        "regions": _pie_chart(
            regions,
            REGION_COLORS,
            center_label="ETF's",
            total_label=etf_analysis.get("value"),
        ),
        "sectors": _pie_chart(
            sectors,
            SECTOR_COLORS,
            center_label="ETF's",
            total_label=etf_analysis.get("value"),
        ),
        "income": _pie_chart(
            [
                {"label": "Netto dividend", "value": dividend, "value_label": _eur(dividend)},
                {"label": "Kosten", "value": costs, "value_label": _eur(costs)},
            ],
            ("#176b4d", "#d4a72c"),
            center_label="12 maanden",
        ),
        "activity": _pie_chart(
            [
                {"label": "Aankopen", "value": buys, "value_label": str(buys)},
                {"label": "Verkopen", "value": sells, "value_label": str(sells)},
            ],
            ("#3b8f69", "#9b73ad"),
            center_label="12 maanden",
        ),
    }
    return charts


def _pie_chart(
    items: list[dict],
    colors: tuple[str, ...] | dict[str, str],
    *,
    center_label: str,
    total_label: str | None = None,
) -> dict:
    positive_items = [item for item in items if Decimal(str(item["value"])) > 0]
    total = sum((Decimal(str(item["value"])) for item in positive_items), Decimal())
    offset = Decimal()
    slices = []
    for index, item in enumerate(positive_items):
        value = Decimal(str(item["value"]))
        percent = value / total * 100 if total else Decimal()
        slices.append(
            {
                **item,
                "name": DUTCH_LABELS.get(item["label"], item["label"]),
                "color": (
                    colors.get(item["label"], COLORS[index % len(COLORS)])
                    if isinstance(colors, dict)
                    else colors[index % len(colors)]
                ),
                "percent": percent,
                "percent_label": f"{percent:.1f}".replace(".", ",") + "%",
                "offset": offset,
            }
        )
        offset += percent
    return {
        "available": bool(slices),
        "items": slices,
        "center_label": center_label,
        "total_label": total_label,
    }


def _last_months(anchor: date, count: int) -> list[tuple[int, int]]:
    months = []
    year, month = anchor.year, anchor.month
    for offset in reversed(range(count)):
        absolute = year * 12 + month - 1 - offset
        months.append((absolute // 12, absolute % 12 + 1))
    return months


def _etf_analysis(rows: list[list[str]]) -> dict:
    profiles = load_etf_profiles()
    holdings = []
    for row in rows:
        profile = profiles.get(row[1])
        if profile:
            holdings.append((profile, _decimal(row[6])))

    total = sum((value for _, value in holdings), Decimal())
    if not total:
        return {"available": False}

    def aggregate(dimension: str, display_order: tuple[str, ...] | None = None) -> list[dict]:
        values = defaultdict(Decimal)
        for profile, holding_value in holdings:
            for label, percentage in profile[dimension].items():
                values[label] += holding_value * Decimal(str(percentage)) / 100
        if display_order:
            for label in display_order:
                values[label] += Decimal()
            order = {label: index for index, label in enumerate(display_order)}
            return [
                {"label": label, "percent": values[label] / total * 100}
                for label in sorted(
                    values,
                    key=lambda label: (
                        label == "Other",
                        values[label] == 0,
                        -values[label],
                        order.get(label, len(order)),
                        label,
                    ),
                )
            ]
        return sorted(
            [
            {"label": label, "percent": value / total * 100}
            for label, value in values.items()
            ],
            key=lambda item: (item["label"] == "Other", -item["percent"]),
        )

    def prepare(items: list[dict]) -> list[dict]:
        for item in items:
            decimals = 1 if 0 < item["percent"] < 1 else 0
            item["percent_label"] = f"{item['percent']:.{decimals}f}%".replace(".", ",")
            item["width"] = float(item["percent"])
            item["name"] = DUTCH_LABELS.get(item["label"], item["label"])
        return items

    holding_values = {}
    for profile, etf_value in holdings:
        for name, percentage in profile.get("top_holdings", {}).items():
            value = etf_value * Decimal(str(percentage)) / 100
            key, label = holding_identity(name)
            if key not in holding_values:
                holding_values[key] = {"label": label, "value": Decimal()}
            holding_values[key]["value"] += value
    top_holdings = sorted(holding_values.values(), key=lambda item: item["value"], reverse=True)[:10]
    for item in top_holdings:
        item["percent"] = item["value"] / total * 100
    prepare(top_holdings)
    displayed_holding_value = sum((item["value"] for item in top_holdings), Decimal())

    regions = prepare(aggregate("regions", REGION_DISPLAY_ORDER))
    sectors = prepare(aggregate("sectors", SECTOR_DISPLAY_ORDER))
    return {
        "available": True,
        "panels": [
            _exposure_panel("Regio’s", regions),
            _exposure_panel("Sectoren", sectors),
            _exposure_panel("Grootste bedrijven", top_holdings),
        ],
        "funds": len(holdings),
        "value": _eur(total),
        "regions": regions,
        "sectors": sectors,
        "top_holdings": top_holdings,
        "displayed_concentration_label": f"{displayed_holding_value / total * 100:.0f}%",
        "refreshed_on": load_etf_refresh_date(),
        "profiles": [
            {"name": profile["name"], "as_of": profile["as_of"], "source": profile["source"]}
            for profile, _ in holdings
        ],
    }


def _exposure_panel(title: str, items: list[dict]) -> dict:
    """Show the largest items first and leave out everything that rounds to 0%."""
    relevant = [item for item in items if item["percent_label"] not in ("0%", "0,0%")]
    return {
        "title": title,
        "top": relevant[:VISIBLE_EXPOSURES],
        "rest": relevant[VISIBLE_EXPOSURES:],
    }


def _day(value: date | None) -> str:
    return value.strftime("%d-%m-%Y") if value else ""


def _date(value: str) -> date | None:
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


def _eur(value: Decimal) -> str:
    formatted = f"{abs(value):,.0f}".replace(",", ".")
    sign = "−" if value < 0 and formatted != "0" else ""
    return f"{sign}€ {formatted}"


def _share(value: Decimal) -> str:
    rendered = f"{abs(value):.1f}".replace(".", ",")
    return f"{'−' if value < 0 and rendered != '0,0' else ''}{rendered}%"


def _eur_signed(value: Decimal) -> str:
    sign = "+" if value > 0 else "−" if value < 0 else ""
    return f"{sign}{_eur(abs(value))}"


def _percent(value: Decimal | None) -> str:
    if value is None:
        return "n.b."
    percentage = value * 100
    sign = "+" if percentage > 0 else "−" if percentage < 0 else ""
    rendered = f"{abs(percentage):.1f}".replace(".", ",")
    return f"{sign}{rendered}%"
