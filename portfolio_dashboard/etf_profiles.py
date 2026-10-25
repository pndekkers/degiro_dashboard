"""Curated and cached look-through profiles for ETFs held in the portfolio."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from io import BytesIO
import html as html_lib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from .imports.degiro_csv import CsvImportError, DegiroFileKind, load_csv_preview

ETF_PROFILES = {
    "NL0011683594": {
        "name": "TDIV",
        "as_of": "30-09-2026",
        "source": "https://www.vaneck.com/uk/en/investments/dividend-etf/overview",
        "country_source": "https://www.vaneck.com/uk/en/investments/dividend-etf/index",
        "countries": {"United Kingdom": 17.0, "United States": 16.0, "France": 12.6, "Italy": 8.9, "Germany": 7.2, "Australia": 6.8, "Spain": 5.8, "Switzerland": 4.6, "Japan": 4.2, "Canada": 3.6, "Denmark": 2.7, "Netherlands": 1.9, "Sweden": 1.9, "Singapore": 1.7, "Finland": 1.6, "Norway": 1.2, "Belgium": 0.9, "China": 0.5, "Austria": 0.5, "Portugal": 0.3, "Brazil": 0.1},
        "sector_source": "https://www.vaneck.com/uk/en/investments/dividend-etf/overview",
        "sectors": {"Financial Services": 42.5, "Energy": 12.5, "Healthcare": 12.2, "Consumer Defensive": 10.5, "Communication Services": 8.1, "Utilities": 6.9, "Consumer Cyclical": 3.1, "Industrials": 2.7, "Basic Materials": 0.6, "Technology": 0.4, "Other": 0.4},
        "top_holdings": {"Verizon Communications": 4.71, "HSBC Holdings Plc": 4.61, "Pfizer Inc.": 4.34, "Nestlé SA": 3.75, "Shell Plc": 3.64, "TotalEnergies SE": 3.23, "PepsiCo, Inc.": 2.81, "Allianz SE": 2.73, "Intesa Sanpaolo SpA": 2.58, "Banco Bilbao Vizcaya Argentaria SA": 2.48},
        "characteristics": {"index": "Morningstar Developed Markets Large Cap Dividend Leaders", "focus": "Equity, World, Dividend", "ter": "0.38%", "holdings": "100", "replication": "Physical (Full replication)", "distribution": "Distributing", "currency": "EUR", "fund_size": "EUR 9,764m"},
    },
    "IE00B3RBWM25": {
        "name": "VWRL",
        "as_of": "31-05-2026",
        "source": "https://www.justetf.com/uk/etf-profile.html?isin=IE00B3RBWM25",
        "country_source": "https://www.vanguard.co.uk/professional/product/etf/equity/9505/ftse-all-world-ucits-etf-usd-distributing?tab=portfolio-data",
        "country_as_of": "30-09-2026",
        "countries": {"United States": 62.24, "Japan": 6.06, "Taiwan": 3.54, "United Kingdom": 3.12, "Canada": 2.91, "China": 2.67, "South Korea": 2.60, "France": 1.89, "Switzerland": 1.88, "Germany": 1.78, "Australia": 1.53, "India": 1.50, "Netherlands": 1.18, "Spain": 0.84, "Italy": 0.75, "Other": 5.51},
        "sector_source": "https://api.fundinfo.com/document/853f967118d1288de6420b54e029037e_383152/MR_GB_en_IE00B3RBWM25_RES_2026-05-31.pdf",
        "sectors": {"Technology": 35.3, "Financial Services": 14.4, "Industrials": 12.4, "Consumer Cyclical": 11.5, "Healthcare": 7.4, "Energy": 4.0, "Consumer Defensive": 3.8, "Communication Services": 3.5, "Basic Materials": 3.4, "Utilities": 2.6, "Real Estate": 1.8},
        "top_holdings": {"NVIDIA Corp.": 4.44, "Apple": 3.98, "Alphabet Inc.": 3.30, "Microsoft": 2.99, "Amazon.com, Inc.": 2.17, "Broadcom Inc.": 1.56, "Taiwan Semiconductor Manufacturing Co., Ltd.": 1.46, "Meta Platforms": 1.36, "Tesla": 1.14},
        "characteristics": {"index": "FTSE All-World", "focus": "Equity, World", "ter": "0.19%", "holdings": "3,745", "replication": "Physical (Optimized sampling)", "distribution": "Distributing", "currency": "USD", "fund_size": "EUR 21,374m"},
    },
    "IE00B3XXRP09": {
        "name": "VUSA",
        "as_of": "31-05-2026",
        "source": "https://www.justetf.com/uk/etf-profile.html?isin=IE00B3XXRP09",
        "country_source": "https://api.fundinfo.com/document/9f4436a6e1b0fc659d5cf2b19f7284a0_382640/MR_GB_en_IE00B3XXRP09_RES_2026-05-31.pdf",
        "countries": {"United States": 100.0},
        "sector_source": "https://api.fundinfo.com/document/9f4436a6e1b0fc659d5cf2b19f7284a0_382640/MR_GB_en_IE00B3XXRP09_RES_2026-05-31.pdf",
        "sectors": {"Technology": 38.6, "Financial Services": 11.3, "Communication Services": 10.4, "Consumer Cyclical": 9.7, "Healthcare": 8.3, "Industrials": 8.3, "Consumer Defensive": 4.5, "Energy": 3.1, "Utilities": 2.1, "Basic Materials": 1.8, "Real Estate": 1.8},
        "top_holdings": {"NVIDIA Corp": 7.55, "Alphabet Inc.": 5.37, "Apple": 6.64, "Microsoft": 4.90, "Amazon com": 3.62, "Broadcom": 2.61, "Meta Platforms": 2.23, "Tesla": 1.86, "Berkshire Hathaway": 1.57},
        "characteristics": {"index": "S&P 500", "focus": "Equity, United States", "ter": "0.07%", "holdings": "503", "replication": "Physical (Full replication)", "distribution": "Distributing", "currency": "USD", "fund_size": "GBP 38,049m"},
    },
}

CACHE_PATH = Path(__file__).resolve().parent / "data" / "etf_profiles.json"
FACTSHEET_URLS = {
    "NL0011683594": "https://api.fundinfo.com/document/957a5214840c37ceeb90199919336050_124891/MR_GB_en_NL0011683594_YES_2026-05-31.pdf",
    "IE00B3RBWM25": "https://api.fundinfo.com/document/853f967118d1288de6420b54e029037e_383152/MR_GB_en_IE00B3RBWM25_RES_2026-05-31.pdf",
    "IE00B3XXRP09": "https://api.fundinfo.com/document/9f4436a6e1b0fc659d5cf2b19f7284a0_382640/MR_GB_en_IE00B3XXRP09_RES_2026-05-31.pdf",
}
SECTOR_NAMES = {
    "Technology": "Technology",
    "Financials": "Financial Services",
    "Health Care": "Healthcare",
    "Healthcare": "Healthcare",
    "Telecommunication": "Communication Services",
    "Telecommunications": "Communication Services",
    "Communication Services": "Communication Services",
    "Consumer Discretionary": "Consumer Cyclical",
    "Consumer Staples": "Consumer Defensive",
    "Industrials": "Industrials",
    "Energy": "Energy",
    "Utilities": "Utilities",
    "Materials": "Basic Materials",
    "Basic Materials": "Basic Materials",
    "Real Estate": "Real Estate",
    "Other": "Other",
}
SECTOR_DISPLAY_ORDER = (
    "Technology",
    "Financial Services",
    "Healthcare",
    "Consumer Cyclical",
    "Consumer Defensive",
    "Communication Services",
    "Industrials",
    "Energy",
    "Utilities",
    "Basic Materials",
    "Real Estate",
    "Other",
)
COUNTRY_REGIONS = {
    "United States": "North America",
    "Canada": "North America",
    "United Kingdom": "United Kingdom",
    "Switzerland": "Europe Developed",
    "France": "Europe Developed",
    "Germany": "Europe Developed",
    "Netherlands": "Europe Developed",
    "Denmark": "Europe Developed",
    "Sweden": "Europe Developed",
    "Spain": "Europe Developed",
    "Italy": "Europe Developed",
    "Finland": "Europe Developed",
    "Norway": "Europe Developed",
    "Belgium": "Europe Developed",
    "Austria": "Europe Developed",
    "Ireland": "Europe Developed",
    "Portugal": "Europe Developed",
    "Poland": "Europe Emerging",
    "Czech Republic": "Europe Emerging",
    "Hungary": "Europe Emerging",
    "Romania": "Europe Emerging",
    "Greece": "Europe Emerging",
    "Turkey": "Europe Emerging",
    "Israel": "Africa/Middle East",
    "South Africa": "Africa/Middle East",
    "Saudi Arabia": "Africa/Middle East",
    "United Arab Emirates": "Africa/Middle East",
    "Qatar": "Africa/Middle East",
    "Egypt": "Africa/Middle East",
    "Kuwait": "Africa/Middle East",
    "Japan": "Japan",
    "Australia": "Australasia",
    "New Zealand": "Australasia",
    "Hong Kong": "Asia Developed",
    "Singapore": "Asia Developed",
    "South Korea": "Asia Developed",
    "Korea": "Asia Developed",
    "China": "Asia Emerging",
    "Taiwan": "Asia Emerging",
    "India": "Asia Emerging",
    "Indonesia": "Asia Emerging",
    "Malaysia": "Asia Emerging",
    "Philippines": "Asia Emerging",
    "Thailand": "Asia Emerging",
    "Vietnam": "Asia Emerging",
    "Brazil": "Latin America",
    "Mexico": "Latin America",
    "Chile": "Latin America",
    "Colombia": "Latin America",
    "Peru": "Latin America",
    "Argentina": "Latin America",
}
REGION_DISPLAY_ORDER = (
    "North America",
    "United Kingdom",
    "Europe Developed",
    "Europe Emerging",
    "Japan",
    "Asia Developed",
    "Asia Emerging",
    "Australasia",
    "Latin America",
    "Africa/Middle East",
    "Other",
)
LEGACY_LABELS = {
    "regions": {
        "Noord-Amerika": "North America",
        "Europa": "Europe Developed",
        "Azië-Pacific": "Asia Developed",
        "Opkomende markten": "Asia Emerging",
        "Overig": "Other",
    },
    "sectors": {
        "Materialen": "Basic Materials",
        "Consument cyclisch": "Consumer Cyclical",
        "Financieel": "Financial Services",
        "Vastgoed": "Real Estate",
        "Communicatie": "Communication Services",
        "Energie": "Energy",
        "Industrie": "Industrials",
        "Technologie": "Technology",
        "Consument defensief": "Consumer Defensive",
        "Gezondheidszorg": "Healthcare",
        "Nutsbedrijven": "Utilities",
        "Overig": "Other",
    },
    "style": {"Waarde": "Value", "Groei": "Growth"},
}


class EtfRefreshError(RuntimeError):
    """Raised when remote ETF profiles cannot be refreshed safely."""


def load_etf_profiles() -> dict:
    profiles = deepcopy(ETF_PROFILES)
    if not CACHE_PATH.exists():
        return {isin: _normalise_profile(profile) for isin, profile in profiles.items()}
    try:
        cached = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {isin: _normalise_profile(profile) for isin, profile in profiles.items()}
    for isin, values in cached.get("profiles", {}).items():
        if not isinstance(values, dict):
            continue
        if isin in profiles:
            candidate = deepcopy(values)
            _keep_better_cached_countries(profiles[isin], candidate)
            _keep_better_cached_sectors(profiles[isin], candidate)
            profiles[isin].update(candidate)
        else:
            profiles[isin] = deepcopy(values)
    return {isin: _normalise_profile(profile) for isin, profile in profiles.items()}


def load_etf_refresh_date() -> str | None:
    if not CACHE_PATH.exists():
        return None
    try:
        payload = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        refreshed_at = datetime.fromisoformat(payload["refreshed_at"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None
    return refreshed_at.strftime("%d-%m-%Y")


def refresh_etf_profiles(upload_dir: Path, timeout: int = 15) -> dict:
    """Refresh justETF look-through data only after every profile validates."""
    positions = _portfolio_positions(upload_dir)
    if not positions:
        raise EtfRefreshError("Geen geldige ISIN's gevonden in de nieuwste portfolio-export.")
    current = load_etf_profiles()
    refreshed = deepcopy(current)
    updated = 0
    connection_errors = []
    parse_errors = []

    for isin, product in positions.items():
        url = f"https://www.justetf.com/uk/etf-profile.html?isin={isin}"
        profile = refreshed.setdefault(isin, {"name": product})
        parsed = deepcopy(profile)
        page = ""
        try:
            page = _fetch_justetf_page(url, timeout)
            parsed = _parse_justetf(page)
            _enhance_countries_from_justetf_expanded(page, url, parsed, timeout)
            _enhance_sectors_from_justetf_expanded(page, url, parsed, timeout)
        except ValueError as exc:
            parse_errors.append(f"{product}: {exc}")
        except OSError as exc:
            connection_errors.append(f"{product}: {exc}")
        _enhance_countries_from_factsheet(isin, page, parsed, timeout)
        _enhance_sectors_from_factsheet(isin, page, parsed, timeout)
        _keep_better_cached_countries(profile, parsed)
        _keep_better_cached_sectors(profile, parsed)
        profile.update(parsed)
        profile["source"] = url
        updated += 1

    active = sum(isin in refreshed and "countries" in refreshed[isin] for isin in positions)
    if not updated:
        details = connection_errors or parse_errors
        suffix = f" Oorzaak: {details[0]}" if details else ""
        raise EtfRefreshError(f"Live ETF-data vernieuwen lukt nu niet; de bestaande ETF-data blijft actief.{suffix}")

    payload = {
        "refreshed_at": datetime.now().isoformat(timespec="seconds"),
        "profiles": {
            isin: _normalise_profile(profile)
            for isin, profile in refreshed.items()
        },
    }
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = CACHE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(CACHE_PATH)
    return {
        "count": active,
        "updated": updated,
        "refreshed_at": payload["refreshed_at"],
    }


def _fetch_justetf_page(url: str, timeout: int) -> str:
    return _fetch_url_bytes(
        url,
        timeout,
        accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    ).decode("utf-8", errors="replace")


def _fetch_url_bytes(
    url: str,
    timeout: int,
    accept: str = "*/*",
    extra_headers: dict[str, str] | None = None,
) -> bytes:
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Safari/537.36",
        "Accept": accept,
        "Accept-Language": "en-GB,en;q=0.9,nl;q=0.8",
    }
    headers.update(extra_headers or {})
    try:
        request = Request(url, headers=headers)
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except OSError as urllib_error:
        try:
            completed = subprocess.run(
                [
                    "curl",
                    "--fail",
                    "--silent",
                    "--show-error",
                    "--location",
                    "--max-time",
                    str(timeout),
                    "-A",
                    headers["User-Agent"],
                    "-H",
                    f"Accept: {headers['Accept']}",
                    "-H",
                    f"Accept-Language: {headers['Accept-Language']}",
                    *[
                        item
                        for key, value in (extra_headers or {}).items()
                        for item in ("-H", f"{key}: {value}")
                    ],
                    url,
                ],
                check=True,
                capture_output=True,
            )
        except (OSError, subprocess.CalledProcessError) as curl_error:
            raise OSError(f"urllib: {urllib_error}; curl: {curl_error}") from curl_error
        return completed.stdout


def _portfolio_positions(upload_dir: Path) -> dict[str, str]:
    for path in sorted(upload_dir.glob("*.csv"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            document = load_csv_preview(path, limit=100_000)
        except CsvImportError:
            continue
        if document.kind is not DegiroFileKind.PORTFOLIO:
            continue
        return {
            row[1].upper(): row[0]
            for row in document.rows
            if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{10}", row[1].upper())
            and not re.search(r"\s(?:[CP]\d|[CP]\s)", row[0].upper())
        }
    return {}


def _parse_justetf(page: str) -> dict:
    parser = _VisibleTextParser()
    parser.feed(page)
    lines = parser.lines
    countries = _parse_breakdown(lines, "Countries")
    raw_sectors = _parse_breakdown(lines, "Sectors")
    sectors = {
        SECTOR_NAMES[label]: value
        for label, value in raw_sectors.items()
        if label in SECTOR_NAMES
    }
    if len(sectors) < 3 or not 99 <= sum(sectors.values()) <= 101:
        raise ValueError("sectortabel is onvolledig")
    if len(countries) < 2 or not 99 <= sum(countries.values()) <= 101:
        raise ValueError("landentabel is onvolledig")

    top_holdings = _parse_top_holdings(lines)
    characteristics = {
        "index": _next_value(lines, "Index"),
        "focus": _next_value(lines, "Investment focus"),
        "ter": _next_value(lines, "Total expense ratio").replace(" p.a.", ""),
        "holdings": _holdings_count(lines),
        "replication": _next_value(lines, "Replication"),
        "distribution": _next_value(lines, "Distribution policy"),
        "currency": _next_value(lines, "Fund currency"),
        "fund_size": _next_value(lines, "Fund size").replace(" m", "m"),
    }
    if not all(characteristics.values()):
        raise ValueError("fondskenmerken zijn onvolledig")

    tail = " ".join(lines)
    date_match = re.search(r"As of\s+(\d{2})/(\d{2})/(\d{4})", tail)
    as_of = "-".join(date_match.groups()) if date_match else datetime.now().strftime("%d-%m-%Y")
    return {
        "ticker": _first_value(lines, "Ticker"),
        "countries": countries,
        "regions": _countries_to_regions(countries),
        "sectors": sectors,
        "top_holdings": top_holdings,
        "characteristics": characteristics,
        "as_of": as_of,
    }


def _enhance_countries_from_factsheet(isin: str, page: str, parsed: dict, timeout: int) -> None:
    countries = parsed.get("countries", {})
    if countries.get("Other", 0) < 25:
        return
    factsheet_url = _factsheet_url(page) or FACTSHEET_URLS.get(isin, "")
    if not factsheet_url:
        return
    try:
        pdf_bytes = _fetch_url_bytes(factsheet_url, timeout, accept="application/pdf,*/*")
        factsheet_countries = _parse_factsheet_country_breakdown(_pdf_text(pdf_bytes))
    except (OSError, ValueError):
        return
    if not _is_better_country_breakdown(countries, factsheet_countries):
        return
    parsed["countries"] = factsheet_countries
    parsed["regions"] = _countries_to_regions(factsheet_countries)
    parsed["country_source"] = factsheet_url


def _enhance_sectors_from_factsheet(isin: str, page: str, parsed: dict, timeout: int) -> None:
    sectors = parsed.get("sectors", {})
    if sectors.get("Other", 0) < 25:
        return
    factsheet_url = _factsheet_url(page) or FACTSHEET_URLS.get(isin, "")
    if not factsheet_url:
        return
    try:
        pdf_bytes = _fetch_url_bytes(factsheet_url, timeout, accept="application/pdf,*/*")
        factsheet_sectors = _parse_factsheet_sector_breakdown(_pdf_text(pdf_bytes))
    except (OSError, ValueError):
        return
    if not _is_better_breakdown(sectors, factsheet_sectors):
        return
    parsed["sectors"] = factsheet_sectors
    parsed["sector_source"] = factsheet_url


def _enhance_countries_from_justetf_expanded(page: str, source_url: str, parsed: dict, timeout: int) -> None:
    countries = parsed.get("countries", {})
    if countries.get("Other", 0) < 25:
        return
    expanded_url = _justetf_load_more_url(page, source_url, "countries")
    if not expanded_url:
        return
    try:
        response = _fetch_url_bytes(
            expanded_url,
            timeout,
            accept="text/xml,application/xml,text/html,*/*",
            extra_headers={
                "Wicket-Ajax": "true",
                "Wicket-Ajax-BaseURL": source_url.replace("https://www.justetf.com/", ""),
            },
        ).decode("utf-8", errors="replace")
        expanded_countries = _parse_justetf_rows(response, "countries")
    except (OSError, ValueError):
        return
    if not _is_better_country_breakdown(countries, expanded_countries):
        return
    parsed["countries"] = expanded_countries
    parsed["regions"] = _countries_to_regions(expanded_countries)
    parsed["country_source"] = source_url


def _enhance_sectors_from_justetf_expanded(page: str, source_url: str, parsed: dict, timeout: int) -> None:
    sectors = parsed.get("sectors", {})
    if sectors.get("Other", 0) < 25:
        return
    expanded_url = _justetf_load_more_url(page, source_url, "sectors")
    if not expanded_url:
        return
    try:
        response = _fetch_url_bytes(
            expanded_url,
            timeout,
            accept="text/xml,application/xml,text/html,*/*",
            extra_headers={
                "Wicket-Ajax": "true",
                "Wicket-Ajax-BaseURL": source_url.replace("https://www.justetf.com/", ""),
            },
        ).decode("utf-8", errors="replace")
        expanded_sectors = _normalise_sectors(_parse_justetf_rows(response, "sectors"))
    except (OSError, ValueError):
        return
    if not _is_better_breakdown(sectors, expanded_sectors):
        return
    parsed["sectors"] = expanded_sectors
    parsed["sector_source"] = source_url


def _justetf_load_more_url(page: str, source_url: str, dimension: str) -> str:
    token = {
        "countries": "loadMoreCountries",
        "sectors": "loadMoreSectors",
    }[dimension]
    unescaped = html_lib.unescape(page).replace("\\/", "/")
    patterns = (
        rf'"u"\s*:\s*"([^"]*{token}[^"]*)"',
        rf'\\"u\\"\s*:\s*\\"([^\\"]*{token}[^\\"]*)',
    )
    for pattern in patterns:
        match = re.search(pattern, unescaped)
        if match:
            return urljoin(source_url, match.group(1))
    return ""


def _parse_justetf_rows(markup: str, dimension: str) -> dict[str, float]:
    markup = html_lib.unescape(markup)
    row_pattern = re.compile(
        rf'<tr[^>]+data-testid=["\']etf-holdings_{dimension}_row["\'][^>]*>(.*?)</tr>',
        flags=re.IGNORECASE | re.DOTALL,
    )
    values = {}
    for row_match in row_pattern.finditer(markup):
        row = row_match.group(1)
        name_match = re.search(
            rf'data-testid=["\']tl_etf-holdings_{dimension}_value_name["\'][^>]*>(.*?)</td>',
            row,
            flags=re.IGNORECASE | re.DOTALL,
        )
        percentage_match = re.search(
            rf'data-testid=["\']tl_etf-holdings_{dimension}_value_percentage["\'][^>]*>(.*?)</span>',
            row,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if not name_match or not percentage_match:
            continue
        label = _clean_markup_text(name_match.group(1))
        percentage_text = _clean_markup_text(percentage_match.group(1))
        percentage = re.search(r"(\d+(?:[.,]\d+)?)%", percentage_text)
        if label and percentage:
            values[label] = float(percentage.group(1).replace(",", "."))
    if len(values) < 5 or not 98 <= sum(values.values()) <= 102:
        raise ValueError("uitgebreide justETF-tabel is onvolledig")
    return values


def _clean_markup_text(value: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", value)
    return " ".join(html_lib.unescape(without_tags).split())


def _factsheet_url(page: str) -> str:
    unescaped = html_lib.unescape(page)
    matches = re.findall(r"https://api\.fundinfo\.com/document/[^\s\"'<>]+?\.pdf", unescaped)
    return matches[0] if matches else ""


def _pdf_text(pdf_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("pypdf ontbreekt voor factsheet-uitlezing") from exc
    try:
        reader = PdfReader(BytesIO(pdf_bytes))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        raise ValueError("factsheet-pdf kon niet worden gelezen") from exc


def _parse_factsheet_country_breakdown(text: str) -> dict[str, float]:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    lines = [line for line in lines if line]
    values = _parse_vanguard_market_allocation(lines)
    if values:
        return values

    values = {}
    in_section = False
    for line in lines:
        if line == "Country Breakdown":
            in_section = True
            continue
        if not in_section:
            continue
        if line in {"Fund Description", "Performance History", "Performance & Risk", "Portfolio Data"}:
            break
        match = re.fullmatch(r"(.+?)\s+(\d+(?:[.,]\d+)?)%", line)
        if not match:
            continue
        label = match.group(1).strip()
        percentage = float(match.group(2).replace(",", "."))
        if label.casefold() in {"other/cash", "other"}:
            label = "Other"
        values[label] = values.get(label, 0.0) + percentage
    if len(values) < 5 or not 98 <= sum(values.values()) <= 102:
        raise ValueError("factsheet-landentabel is onvolledig")
    return values


def _parse_factsheet_sector_breakdown(text: str) -> dict[str, float]:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    lines = [line for line in lines if line]
    values = _parse_vanguard_weighted_exposure(lines)
    if values:
        return values

    values = {}
    in_section = False
    for line in lines:
        if line in {"Sector Breakdown", "Sector allocation"}:
            in_section = True
            continue
        if not in_section:
            continue
        if line in {"Country Breakdown", "Fund Description", "Performance History", "Performance & Risk", "Portfolio Data"}:
            break
        match = re.fullmatch(r"(.+?)\s+(\d+(?:[.,]\d+)?)%", line)
        if not match:
            continue
        label = _normalise_sector_label(match.group(1).strip())
        percentage = float(match.group(2).replace(",", "."))
        values[label] = values.get(label, 0.0) + percentage
    return _complete_breakdown(values, minimum_labels=4, error="factsheet-sectortabel is onvolledig")


def _parse_vanguard_weighted_exposure(lines: list[str]) -> dict[str, float]:
    text = " ".join(lines)
    marker = "Weighted exposure"
    if marker not in text:
        return {}
    section = text.split(marker, 1)[1].split("Source:", 1)[0]
    sector_names = sorted([*SECTOR_NAMES, "Other"], key=len, reverse=True)
    name_pattern = "|".join(re.escape(name) for name in sector_names)
    values = {}
    for match in re.finditer(
        rf"({name_pattern})(?:\s+\1)?\s+(\d+(?:[.,]\d+)?)(?:%)?",
        section,
    ):
        label = _normalise_sector_label(match.group(1))
        values[label] = values.get(label, 0.0) + float(match.group(2).replace(",", "."))
    return _complete_breakdown(values, minimum_labels=5)


def _parse_vanguard_market_allocation(lines: list[str]) -> dict[str, float]:
    text = " ".join(lines)
    marker = "Market allocation"
    if marker not in text:
        return {}
    section = text.split(marker, 1)[1].split("Glossary", 1)[0]
    country_names = sorted([*COUNTRY_REGIONS, "Other", "Other/Cash"], key=len, reverse=True)
    name_pattern = "|".join(re.escape(name) for name in country_names)
    values = {}
    for match in re.finditer(
        rf"({name_pattern})(?:\s+\1)?\s+(\d+(?:[.,]\d+)?)(?:%)?",
        section,
    ):
        label = match.group(1)
        if label.casefold() in {"other/cash", "other"}:
            label = "Other"
        elif label == "Korea":
            label = "South Korea"
        values[label] = values.get(label, 0.0) + float(match.group(2).replace(",", "."))
    return _complete_breakdown(values, minimum_labels=5)


def _is_better_country_breakdown(existing: dict[str, float], candidate: dict[str, float]) -> bool:
    return _is_better_breakdown(existing, candidate)


def _is_better_breakdown(existing: dict[str, float], candidate: dict[str, float]) -> bool:
    existing_detail = len([label for label in existing if label != "Other"])
    candidate_detail = len([label for label in candidate if label != "Other"])
    other_shrinks = candidate.get("Other", 0) < existing.get("Other", 0)
    more_or_equal_detail = candidate_detail >= existing_detail
    complete_without_other = "Other" not in candidate and 98 <= sum(candidate.values()) <= 102
    return other_shrinks and (more_or_equal_detail or complete_without_other)


def _complete_breakdown(values: dict[str, float], minimum_labels: int, error: str | None = None) -> dict[str, float]:
    if not values:
        if error:
            raise ValueError(error)
        return {}
    total = sum(values.values())
    if len(values) >= minimum_labels and 50 <= total < 98:
        values = dict(values)
        values["Other"] = round(100 - total, 2)
        return values
    if 98 <= total <= 102:
        return values
    if error:
        raise ValueError(error)
    return {}


def _normalise_sector_label(label: str) -> str:
    return SECTOR_NAMES.get(label, label)


def _normalise_sectors(sectors: dict[str, float]) -> dict[str, float]:
    values = {}
    for label, percentage in sectors.items():
        normalised = _normalise_sector_label(label)
        values[normalised] = values.get(normalised, 0.0) + percentage
    return values


def _keep_better_cached_countries(profile: dict, parsed: dict) -> None:
    existing = profile.get("countries", {})
    fetched = parsed.get("countries", {})
    if existing and fetched and _is_better_country_breakdown(fetched, existing):
        parsed["countries"] = existing
        parsed["regions"] = _countries_to_regions(existing)
        if profile.get("country_source"):
            parsed["country_source"] = profile["country_source"]


def _keep_better_cached_sectors(profile: dict, parsed: dict) -> None:
    existing = profile.get("sectors", {})
    fetched = parsed.get("sectors", {})
    if existing and fetched and _is_better_breakdown(fetched, existing):
        parsed["sectors"] = existing
        if profile.get("sector_source"):
            parsed["sector_source"] = profile["sector_source"]


def _parse_breakdown(lines: list[str], heading: str) -> dict[str, float]:
    indexes = [index for index, line in enumerate(lines) if line == heading]
    if not indexes:
        raise ValueError(f"{heading.lower()}tabel ontbreekt")
    values = {}
    section = lines[indexes[-1] + 1 :]
    for index, line in enumerate(section):
        if line in {"Performance", "Sectors"} or line.startswith("As of"):
            break
        if line in {"Show more", "Show less"}:
            continue
        match = re.fullmatch(r"(\d+(?:[.,]\d+)?)%", line)
        if match and index:
            values[section[index - 1]] = float(match.group(1).replace(",", "."))
    return values


def _parse_top_holdings(lines: list[str]) -> dict[str, float]:
    indexes = [index for index, line in enumerate(lines) if line == "Top 10 Holdings"]
    if not indexes:
        raise ValueError("top holdings ontbreken")
    values = {}
    section = lines[indexes[-1] + 1 :]
    for index, line in enumerate(section):
        if line == "Countries":
            break
        match = re.fullmatch(r"(\d+(?:[.,]\d+)?)%", line)
        if match and index:
            label = section[index - 1]
            if not label.casefold().startswith("out of"):
                values[label] = float(match.group(1).replace(",", "."))
    if len(values) < 5:
        raise ValueError("top holdings zijn onvolledig")
    return _consolidate_top_holdings(dict(list(values.items())[:10]))


def holding_identity(name: str) -> tuple[str, str]:
    words = re.findall(r"[a-z0-9]+", name.casefold())
    meaningful = [
        word
        for word in words
        if word not in {"inc", "corp", "corporation", "plc", "ltd", "limited", "sa", "se", "ag", "co", "class"}
    ]
    if meaningful and meaningful[0] == "alphabet" and meaningful[-1] in {"a", "c"}:
        return "alphabet", "Alphabet Inc."
    ignored = {"inc", "corp", "corporation", "plc", "ltd", "limited", "sa", "se", "ag", "co"}
    return "".join(word for word in words if word not in ignored), name


def _consolidate_top_holdings(holdings: dict[str, float], limit: int = 10) -> dict[str, float]:
    values = {}
    labels = {}
    for name, percentage in holdings.items():
        key, label = holding_identity(name)
        labels.setdefault(key, label)
        values[key] = values.get(key, 0.0) + percentage
    ordered = sorted(values, key=lambda key: values[key], reverse=True)
    return {
        labels[key]: round(values[key], 4)
        for key in ordered[:limit]
    }


def _next_value(lines: list[str], label: str) -> str:
    indexes = [index for index, line in enumerate(lines) if line == label]
    if not indexes:
        return ""
    index = indexes[-1]
    return lines[index + 1] if index + 1 < len(lines) else ""


def _first_value(lines: list[str], label: str) -> str:
    try:
        index = lines.index(label)
    except ValueError:
        return ""
    return lines[index + 1] if index + 1 < len(lines) else ""


def _holdings_count(lines: list[str]) -> str:
    match = re.search(r"out of\s+([\d,]+)", " ".join(lines), flags=re.IGNORECASE)
    return match.group(1) if match else ""


def _countries_to_regions(countries: dict[str, float]) -> dict[str, float]:
    regions = {}
    for country, percentage in countries.items():
        region = "Other" if country == "Other" else COUNTRY_REGIONS.get(country, "Other")
        regions[region] = regions.get(region, 0.0) + percentage
    return regions


def _classify_style(page: str) -> str:
    text = " ".join(_VisibleTextParser.from_html(page)).casefold()
    if "dividend leaders" in text or "high dividend" in text or "enhanced value" in text:
        return "Value"
    if "growth index" in text or "growth etf" in text:
        return "Growth"
    return "Blend"


def _normalise_profile(profile: dict) -> dict:
    profile = deepcopy(profile)
    if profile.get("name") in {"TDIV", "VUSA", "VWRL"}:
        profile["ticker"] = profile["name"]
    elif not re.fullmatch(r"[A-Z0-9.-]{1,12}", profile.get("ticker", "")):
        profile.pop("ticker", None)
    for dimension, translations in LEGACY_LABELS.items():
        values = profile.get(dimension, {})
        normalised = {}
        for label, percentage in values.items():
            translated = translations.get(label, label)
            normalised[translated] = normalised.get(translated, 0) + percentage
        profile[dimension] = normalised
    if profile.get("top_holdings"):
        profile["top_holdings"] = _consolidate_top_holdings(profile["top_holdings"])
    if profile.get("countries"):
        profile["regions"] = _countries_to_regions(profile["countries"])
    return profile


def _merge_breakdown(existing: dict, fetched: dict) -> dict:
    """Keep detailed cached categories while distributing a fetched Other bucket."""
    fetched = dict(fetched)
    other = fetched.pop("Overig", 0.0)
    remaining = {
        label: value
        for label, value in existing.items()
        if label not in fetched and label != "Overig"
    }
    remaining_total = sum(remaining.values())
    if other and remaining_total:
        fetched.update(
            {label: other * value / remaining_total for label, value in remaining.items()}
        )
    elif other:
        fetched["Overig"] = other
    return fetched


class _VisibleTextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def handle_data(self, data: str) -> None:
        value = " ".join(data.split())
        if value:
            self.lines.append(value)

    @classmethod
    def from_html(cls, page: str) -> list[str]:
        parser = cls()
        parser.feed(page)
        return parser.lines
