"""Stable, versioned portfolio snapshots for local consumers such as Tail Lab."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import json
import re

from .etf_profiles import load_etf_profiles
from .imports.degiro_csv import CsvImportError, DegiroFileKind, CsvPreview, load_csv_preview

SCHEMA_VERSION = 1
BASE_CURRENCY = "EUR"
ISIN_PATTERN = re.compile(r"^[A-Z]{2}[A-Z0-9]{10}$")
OPTION_PATTERN = re.compile(r"\s(?:[CP])(?:\s|\d)", re.IGNORECASE)


@dataclass(frozen=True)
class Position:
    name: str
    isin: str | None
    quantity: Decimal | None
    price: Decimal | None
    market_value_eur: Decimal
    quote_currency: str | None
    asset_class: str
    is_cash: bool

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "isin": self.isin,
            "quantity": _decimal_text(self.quantity),
            "price": _decimal_text(self.price),
            "market_value_eur": _decimal_text(self.market_value_eur),
            "quote_currency": self.quote_currency,
            "asset_class": self.asset_class,
            "is_cash": self.is_cash,
        }


@dataclass(frozen=True)
class PortfolioSnapshot:
    as_of: date
    positions: tuple[Position, ...]
    warnings: tuple[str, ...] = ()

    @property
    def total_value_eur(self) -> Decimal:
        return sum((position.market_value_eur for position in self.positions), Decimal())

    @property
    def cash_value_eur(self) -> Decimal:
        return sum(
            (position.market_value_eur for position in self.positions if position.is_cash),
            Decimal(),
        )

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "as_of": self.as_of.isoformat(),
            "base_currency": BASE_CURRENCY,
            "source": "degiro_portfolio_csv",
            "totals": {
                "market_value_eur": _decimal_text(self.total_value_eur),
                "invested_value_eur": _decimal_text(self.total_value_eur - self.cash_value_eur),
                "cash_value_eur": _decimal_text(self.cash_value_eur),
            },
            "positions": [position.to_dict() for position in self.positions],
            "warnings": list(self.warnings),
        }

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent) + "\n"


def load_latest_portfolio_snapshot(upload_dir: Path) -> PortfolioSnapshot:
    """Load the newest valid DEGIRO portfolio export from an upload directory."""
    for path in sorted(upload_dir.glob("*.csv"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            document = load_csv_preview(path, limit=100_000)
        except CsvImportError:
            continue
        if document.kind is DegiroFileKind.PORTFOLIO:
            return build_portfolio_snapshot(path, document)
    raise CsvImportError("Geen geldige DEGIRO Portfolio-CSV gevonden.")


def build_portfolio_snapshot(path: Path, document: CsvPreview | None = None) -> PortfolioSnapshot:
    document = document or load_csv_preview(path, limit=100_000)
    if document.kind is not DegiroFileKind.PORTFOLIO:
        raise CsvImportError("Het geselecteerde bestand is geen DEGIRO Portfolio-CSV.")

    columns = _column_indexes(document.headers)
    required = ("product", "symbool/isin", "aantal", "slotkoers", "waarde in eur")
    missing = [name for name in required if name not in columns]
    if missing:
        raise CsvImportError(f"Verplichte portfoliokolommen ontbreken: {', '.join(missing)}.")

    profiles = load_etf_profiles()
    warnings: list[str] = []
    positions: list[Position] = []
    for line_number, row in enumerate(document.rows, start=2):
        name = row[columns["product"]].strip()
        if not name:
            continue

        value = _required_decimal(row[columns["waarde in eur"]], line_number, "Waarde in EUR", warnings)
        if value is None:
            continue
        isin_raw = row[columns["symbool/isin"]].strip().upper()
        isin = isin_raw if ISIN_PATTERN.fullmatch(isin_raw) else None
        if isin_raw and not isin:
            warnings.append(f"Regel {line_number}: '{isin_raw}' is niet als ISIN herkend.")

        quantity = _optional_decimal(row[columns["aantal"]], line_number, "Aantal", warnings)
        price = _optional_decimal(row[columns["slotkoers"]], line_number, "Slotkoers", warnings)
        is_cash = name.casefold().startswith("cash & cash fund")
        positions.append(
            Position(
                name=name,
                isin=isin,
                quantity=quantity,
                price=price,
                market_value_eur=value,
                quote_currency=None,
                asset_class=_asset_class(name, isin, is_cash, profiles),
                is_cash=is_cash,
            )
        )

    if not positions:
        raise CsvImportError("De Portfolio-CSV bevat geen bruikbare posities.")
    if any(position.quote_currency is None and not position.is_cash for position in positions):
        warnings.append(
            "De DEGIRO Portfolio-export bevat geen expliciete noteringsvaluta; quote_currency blijft leeg."
        )
    return PortfolioSnapshot(
        as_of=_snapshot_date(path),
        positions=tuple(positions),
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _column_indexes(headers: list[str]) -> dict[str, int]:
    return {header.casefold(): index for index, header in enumerate(headers) if header}


def _required_decimal(
    value: str, line_number: int, label: str, warnings: list[str]
) -> Decimal | None:
    parsed = _parse_decimal(value)
    if parsed is None:
        warnings.append(f"Regel {line_number}: ongeldige {label} '{value}'; positie overgeslagen.")
    return parsed


def _optional_decimal(
    value: str, line_number: int, label: str, warnings: list[str]
) -> Decimal | None:
    if not value.strip():
        return None
    parsed = _parse_decimal(value)
    if parsed is None:
        warnings.append(f"Regel {line_number}: ongeldige {label} '{value}'; waarde blijft leeg.")
    return parsed


def _parse_decimal(value: str) -> Decimal | None:
    cleaned = value.strip().replace(".", "").replace(",", ".")
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


def _asset_class(name: str, isin: str | None, is_cash: bool, profiles: dict) -> str:
    lower = name.casefold()
    if is_cash:
        return "cash"
    if OPTION_PATTERN.search(name):
        return "option"
    if "bitcoin" in lower or "crypto" in lower:
        return "crypto"
    if isin and isin in profiles:
        return "equity_etf"
    return "unclassified_security"


def _snapshot_date(path: Path) -> date:
    match = re.search(r"(\d{2})_(\d{2})_(\d{4})", path.stem)
    if match:
        day, month, year = map(int, match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime).date()
