"""Portfolio value history based on DEGIRO portfolio exports."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from .imports.degiro_csv import CsvImportError, DegiroFileKind, load_csv_preview


def load_portfolio_history(upload_dir: Path) -> list[dict]:
    """Read all portfolio exports in a directory as date/value snapshots."""
    portfolio_documents = []
    for path in sorted(upload_dir.glob("*.csv"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            document = load_csv_preview(path, limit=100_000)
        except CsvImportError:
            continue
        if document.kind is DegiroFileKind.PORTFOLIO:
            portfolio_documents.append((path, document))
    return portfolio_value_snapshots(portfolio_documents)


def portfolio_value_snapshots(portfolio_documents: list[tuple[Path, object]]) -> list[dict]:
    snapshots = {}
    for path, document in portfolio_documents:
        snapshot_date = portfolio_snapshot_date(path)
        snapshots[snapshot_date] = {
            "date": snapshot_date,
            "value": portfolio_document_value(document),
        }
    return [snapshots[key] for key in sorted(snapshots)]


def portfolio_document_value(document: object) -> Decimal:
    return sum((_decimal(row[6]) for row in document.rows), Decimal())


def portfolio_snapshot_date(path: Path) -> date:
    match = re.search(r"(\d{2})[_-](\d{2})[_-](\d{4})", path.stem)
    if match:
        day, month, year = map(int, match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime).date()


def _decimal(value: str) -> Decimal:
    if not value:
        return Decimal()
    try:
        return Decimal(value.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return Decimal()
