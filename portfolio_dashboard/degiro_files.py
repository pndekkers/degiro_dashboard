"""Select and combine uploaded DEGIRO exports for the dashboard."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from .imports.degiro_csv import CsvImportError, CsvPreview, DegiroFileKind, load_csv_preview

ROW_LIMIT = 100_000
MAX_GAP = timedelta(days=45)


@dataclass(frozen=True)
class ExportFile:
    path: Path
    document: CsvPreview


@dataclass(frozen=True)
class CombinedRows:
    """Unique rows from every export of one kind, and the period they cover."""

    rows: list[list[str]]
    first_date: date | None
    last_date: date | None
    gaps: tuple[tuple[date, date], ...]


def load_exports(upload_dir: Path) -> list[ExportFile]:
    """Load every readable CSV, most recently uploaded first."""
    exports = []
    for path in sorted(upload_dir.glob("*.csv"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            exports.append(ExportFile(path, load_csv_preview(path, limit=ROW_LIMIT)))
        except CsvImportError:
            continue
    return exports


def latest_portfolio(exports: list[ExportFile]) -> ExportFile | None:
    """Pick the portfolio with the latest export date; the newest upload breaks a tie."""
    portfolios = [item for item in exports if item.document.kind is DegiroFileKind.PORTFOLIO]
    return max(
        portfolios,
        key=lambda item: (export_date(item.path), item.path.stat().st_mtime),
        default=None,
    )


def combine_rows(exports: list[ExportFile], kind: DegiroFileKind) -> CombinedRows:
    """Merge overlapping exports without counting a row twice.

    Two equal rows within one export are separate bookings, so each row is kept as
    often as it occurs in the single export that contains it most.
    """
    documents = [item.document for item in exports if item.document.kind is kind]
    kept: Counter = Counter()
    rows = []
    for document in documents:
        seen: Counter = Counter()
        for row in document.rows:
            key = _row_key(row)
            seen[key] += 1
            if seen[key] > kept[key]:
                kept[key] = seen[key]
                rows.append(row)

    periods = sorted(
        (document.first_date, document.last_date) for document in documents if document.first_date
    )
    gaps = []
    covered_until = None
    for start, end in periods:
        if covered_until and start - covered_until > MAX_GAP:
            gaps.append((covered_until, start))
        covered_until = max(covered_until or end, end)
    return CombinedRows(
        rows=rows,
        first_date=periods[0][0] if periods else None,
        last_date=covered_until,
        gaps=tuple(gaps),
    )


def starts_with_existing_balance(rows: list[list[str]]) -> bool:
    """Tell whether the oldest account booking already builds on an earlier balance."""
    dated = [(parsed, row) for row in rows if (parsed := parse_date(row[0]))]
    if not dated:
        return False
    first = min(parsed for parsed, _ in dated)
    balances = [
        (_exact_decimal(row[8]), _exact_decimal(row[10]))
        for parsed, row in dated
        if parsed == first and len(row) > 10
    ]
    known = [(amount, balance) for amount, balance in balances if amount and balance is not None]
    return bool(known) and all(amount != balance for amount, balance in known)


def export_date(path: Path) -> date:
    """Read the export date from a DEGIRO file name, or fall back to the upload date."""
    patterns = ((r"(\d{4})[_-](\d{2})[_-](\d{2})", (1, 2, 3)), (r"(\d{2})[_-](\d{2})[_-](\d{4})", (3, 2, 1)))
    for pattern, order in patterns:
        match = re.search(rf"(?<!\d){pattern}(?!\d)", path.stem)
        if match:
            try:
                return date(*(int(match[group]) for group in order))
            except ValueError:
                continue
    return datetime.fromtimestamp(path.stat().st_mtime).date()


def parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value, "%d-%m-%Y").date()
    except ValueError:
        return None


def _row_key(row: list[str]) -> tuple[str, ...]:
    cells = list(row)
    while cells and not cells[-1]:
        cells.pop()
    return tuple(cells)


def _exact_decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None
