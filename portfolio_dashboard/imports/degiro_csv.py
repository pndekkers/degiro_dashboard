"""Utilities for inspecting DEGIRO CSV exports without persisting data."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path


class CsvImportError(ValueError):
    """Raised when an uploaded CSV cannot be interpreted."""


class DegiroFileKind(Enum):
    TRANSACTIONS = "transacties"
    ACCOUNT_STATEMENT = "rekeningoverzicht"
    PORTFOLIO = "portfolio"
    UNKNOWN = "onbekend"

    @property
    def label(self) -> str:
        return {
            self.TRANSACTIONS: "Transacties",
            self.ACCOUNT_STATEMENT: "Rekeningoverzicht",
            self.PORTFOLIO: "Portfolio",
            self.UNKNOWN: "Onbekende CSV",
        }[self]


@dataclass(frozen=True)
class CsvPreview:
    headers: list[str]
    rows: list[list[str]]
    total_rows: int
    delimiter: str
    encoding: str
    kind: DegiroFileKind
    first_date: date | None
    last_date: date | None
    metrics: tuple[tuple[str, str], ...]


def load_csv_preview(path: Path, limit: int = 25) -> CsvPreview:
    raw = path.read_bytes()
    text, encoding = _decode(raw)
    delimiter = _detect_delimiter(text)

    try:
        parsed_rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
    except csv.Error as exc:
        raise CsvImportError(f"CSV kon niet worden gelezen: {exc}") from exc

    rows = [row for row in parsed_rows if any(cell.strip() for cell in row)]
    if not rows:
        raise CsvImportError("Het CSV-bestand bevat geen gegevens.")

    width = max(len(row) for row in rows)
    headers = _normalise_row(rows[0], width)
    data_rows = [_normalise_row(row, width) for row in rows[1:]]
    kind = _detect_kind(headers)
    dates = [parsed for row in data_rows if (parsed := _parse_date(row[0]))]
    return CsvPreview(
        headers=headers,
        rows=data_rows[:limit],
        total_rows=len(data_rows),
        delimiter=delimiter,
        encoding=encoding,
        kind=kind,
        first_date=min(dates) if dates else None,
        last_date=max(dates) if dates else None,
        metrics=_calculate_metrics(kind, data_rows),
    )


def _decode(raw: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise CsvImportError("Onbekende tekstcodering in CSV-bestand.")


def _detect_delimiter(text: str) -> str:
    sample = text[:8192]
    try:
        return csv.Sniffer().sniff(sample, delimiters=";,\t,").delimiter
    except csv.Error:
        return ","


def _normalise_row(row: list[str], width: int) -> list[str]:
    return [cell.strip() for cell in row] + [""] * (width - len(row))


def _detect_kind(headers: list[str]) -> DegiroFileKind:
    normalised = {header.casefold() for header in headers if header}
    if {"datum", "product", "aantal", "koers", "order id"} <= normalised:
        return DegiroFileKind.TRANSACTIONS
    if {"datum", "valutadatum", "omschrijving", "mutatie", "saldo"} <= normalised:
        return DegiroFileKind.ACCOUNT_STATEMENT
    if {"product", "symbool/isin", "aantal", "slotkoers", "waarde in eur"} <= normalised:
        return DegiroFileKind.PORTFOLIO
    return DegiroFileKind.UNKNOWN


def _calculate_metrics(
    kind: DegiroFileKind, rows: list[list[str]]
) -> tuple[tuple[str, str], ...]:
    if kind is DegiroFileKind.TRANSACTIONS:
        quantities = [_parse_decimal(row[6]) for row in rows]
        costs = sum(
            (_parse_decimal(row[13]) + _parse_decimal(row[14]) for row in rows),
            Decimal(),
        )
        return (
            ("Aankopen", str(sum(quantity > 0 for quantity in quantities))),
            ("Verkopen / expiraties", str(sum(quantity < 0 for quantity in quantities))),
            ("Kosten", _format_eur(abs(costs))),
        )

    if kind is DegiroFileKind.ACCOUNT_STATEMENT:
        descriptions = [row[5].casefold() for row in rows]
        dividends = sum(description == "dividend" for description in descriptions)
        dividend_taxes = sum(description == "dividendbelasting" for description in descriptions)
        costs = sum(
            description.startswith("degiro ")
            and description != "degiro cash sweep transfer"
            for description in descriptions
        )
        return (
            ("Dividendboekingen", str(dividends)),
            ("Dividendbelasting", str(dividend_taxes)),
            ("Kostenboekingen", str(costs)),
        )

    if kind is DegiroFileKind.PORTFOLIO:
        positions = [
            row for row in rows
            if row[0] and not row[0].casefold().startswith("cash & cash fund")
        ]
        total_value = sum((_parse_decimal(row[6]) for row in rows), Decimal())
        currencies = sorted({row[4] for row in positions if row[4]})
        return (
            ("Effectenposities", str(len(positions))),
            ("Totale waarde", _format_eur(total_value)),
            ("Valuta's", ", ".join(currencies)),
        )

    return ()


def _parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value, "%d-%m-%Y").date()
    except ValueError:
        return None


def _parse_decimal(value: str) -> Decimal:
    if not value:
        return Decimal()
    try:
        return Decimal(value.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return Decimal()


def _format_eur(value: Decimal) -> str:
    formatted = f"{value:,.0f}".replace(",", ".")
    return f"€ {formatted}"
