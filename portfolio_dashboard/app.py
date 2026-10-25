"""Flask application for the portfolio dashboard."""

from __future__ import annotations

import os
import re
import secrets
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

from flask import Flask, Response, current_app, flash, jsonify, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from .dashboard import build_dashboard
from .etf_profiles import EtfRefreshError, load_etf_refresh_date, refresh_etf_profiles
from .imports.degiro_csv import CsvImportError, load_csv_preview
from .market_data import load_market_snapshot
from .options import build_options_dashboard
from . import options_scenarios as option_scenario_defaults
from .options_scenarios import build_options_scenario_dashboard
from .portfolio_snapshot import load_latest_portfolio_snapshot

BASE_DIR = Path(__file__).resolve().parent
ALLOWED_EXTENSIONS = {"csv"}


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        # Use a fresh local key when no persistent key is configured. This keeps
        # the development default safe without committing a shared secret.
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
        UPLOAD_FOLDER=BASE_DIR / "uploads",
        OPTION_CHAIN_FOLDER=BASE_DIR / "uploads" / "option_chains",
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
    )

    if test_config:
        app.config.update(test_config)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["OPTION_CHAIN_FOLDER"]).mkdir(parents=True, exist_ok=True)

    @app.get("/")
    def index():
        upload_dir = Path(app.config["UPLOAD_FOLDER"])
        uploads = _uploaded_csv_files(upload_dir)
        return render_template(
            "index.html",
            uploads=uploads,
            dashboard=build_dashboard(
                upload_dir,
                income_view=request.args.get("income_view", "12m"),
                activity_view=request.args.get("activity_view", "12m"),
            ),
        )

    @app.post("/upload")
    def upload():
        uploaded_file = request.files.get("file")
        if not uploaded_file or not uploaded_file.filename:
            flash("Kies eerst een CSV-bestand.", "error")
            return redirect(url_for("index"))

        filename = secure_filename(uploaded_file.filename)
        if not filename or _extension(filename) not in ALLOWED_EXTENSIONS:
            flash("Alleen CSV-bestanden worden ondersteund.", "error")
            return redirect(url_for("index"))

        destination = _available_path(Path(app.config["UPLOAD_FOLDER"]), filename)
        uploaded_file.save(destination)
        flash(f"{destination.name} is geïmporteerd.", "success")
        return redirect(url_for("history", file=destination.name))

    @app.get("/history")
    def history():
        upload_dir = Path(app.config["UPLOAD_FOLDER"])
        uploads = _uploaded_csv_files(upload_dir)
        selected_name = request.args.get("file")
        selected = next((item for item in uploads if item["name"] == selected_name), None)
        preview = None

        if selected:
            try:
                preview = load_csv_preview(selected["path"])
            except CsvImportError as exc:
                flash(str(exc), "error")

        return render_template(
            "history.html",
            uploads=uploads,
            selected=selected,
            preview=preview,
        )

    @app.get("/options")
    def options():
        show_xsp_puts = request.args.get("xsp_puts", "on") != "off"
        show_hedge_renewal = request.args.get("renewal", "on") != "off"
        show_income = request.args.get("income", "off") == "on"
        show_strike_target = request.args.get("strike", "on") != "off"
        hedge_renewal_weeks = _int_arg(request.args.get("hedge_weeks"), default=4)
        strike_target_percent = _decimal_arg(request.args.get("strike_pct"), default=Decimal("30"))
        hedge_budget_percent = _decimal_arg(request.args.get("hedge_budget_pct"), default=option_scenario_defaults.DEFAULT_MONTHLY_BUDGET_PERCENT)
        return render_template(
            "options.html",
            dashboard=build_options_dashboard(
                Path(app.config["UPLOAD_FOLDER"]),
                period=request.args.get("period", "1y"),
                start_month=request.args.get("start"),
                end_month=request.args.get("end"),
                show_xsp_puts=show_xsp_puts,
                show_hedge_renewal=show_hedge_renewal,
                show_income=show_income,
                show_strike_target=show_strike_target,
                hedge_renewal_weeks=hedge_renewal_weeks,
                strike_target_percent=strike_target_percent,
                hedge_budget_percent=hedge_budget_percent,
            ),
        )

    @app.route("/options/chains", methods=["GET", "POST"])
    def options_chains():
        if request.method == "POST":
            chain_id = _store_option_chain_text(request.form.get("option_chain_text", ""), Path(app.config["OPTION_CHAIN_FOLDER"]))
            return redirect(url_for("options_chains", **_options_scenario_redirect_args(request.form, chain_id=chain_id)))
        if request.args.get("option_chain_text"):
            chain_id = _store_option_chain_text(request.args.get("option_chain_text", ""), Path(app.config["OPTION_CHAIN_FOLDER"]))
            return redirect(url_for("options_chains", **_options_scenario_redirect_args(request.args, chain_id=chain_id)))
        return render_template(
            "options_scenarios.html",
            dashboard=_build_options_scenario_dashboard_from_request(),
        )

    @app.get("/options/scenarios")
    def options_scenarios():
        query_string = request.query_string.decode()
        target = url_for("options_chains")
        if query_string:
            target = f"{target}?{query_string}"
        return redirect(target)

    @app.get("/options/heatmap")
    def options_heatmap():
        return render_template(
            "options_heatmap.html",
            dashboard=_build_options_scenario_dashboard_from_request(),
        )

    @app.post("/refresh-market-data")
    def refresh_market_data():
        snapshot = load_market_snapshot("spx", refresh=True)
        if snapshot.get("available") and snapshot.get("stale"):
            flash(f"Laatste S&P 500-cache gebruikt: {snapshot.get('value_label')}. Live ophalen lukte nu niet.", "warning")
        elif snapshot.get("available"):
            flash(f"S&P 500 bijgewerkt: {snapshot.get('value_label')} op {snapshot.get('date_label')}.", "success")
        else:
            flash(snapshot.get("error", "S&P 500-data kon niet worden opgehaald."), "warning")
        return redirect(url_for("options", **_options_redirect_args(request.form)))

    @app.get("/api/portfolio")
    def portfolio_api():
        try:
            snapshot = load_latest_portfolio_snapshot(Path(app.config["UPLOAD_FOLDER"]))
        except CsvImportError as exc:
            return jsonify({"error": str(exc)}), 404
        return jsonify(snapshot.to_dict())

    @app.get("/export/portfolio.json")
    def portfolio_export():
        try:
            snapshot = load_latest_portfolio_snapshot(Path(app.config["UPLOAD_FOLDER"]))
        except CsvImportError as exc:
            flash(str(exc), "error")
            return redirect(url_for("index"))
        return Response(
            snapshot.to_json(),
            mimetype="application/json",
            headers={"Content-Disposition": f"attachment; filename=portfolio-{snapshot.as_of}.json"},
        )

    @app.post("/refresh-etf-data")
    def refresh_etf_data():
        try:
            result = refresh_etf_profiles(Path(app.config["UPLOAD_FOLDER"]))
        except EtfRefreshError as exc:
            refreshed_on = load_etf_refresh_date()
            suffix = f" Laatst opgeslagen ETF-data: {refreshed_on}." if refreshed_on else ""
            flash(f"{exc}{suffix}", "warning")
        else:
            flash(f"ETF-data voor {result['count']} fondsen is vernieuwd.", "success")
        return redirect(url_for("index"))

    return app


def _build_options_scenario_dashboard_from_request() -> dict:
    values = request.values
    chain_id = values.get("chain_id", "")
    dashboard = build_options_scenario_dashboard(
        spot=_decimal_arg(values.get("spot"), default=None),
        strike_mode=values.get("strike_mode", "otm"),
        strike=_decimal_arg(values.get("strike"), default=None),
        strike_percent=_decimal_arg(values.get("strike_pct"), default=option_scenario_defaults.DEFAULT_STRIKE_PERCENT),
        dte=_int_arg(values.get("dte"), default=option_scenario_defaults.DEFAULT_DTE),
        implied_volatility_percent=_decimal_arg(values.get("iv_pct"), default=option_scenario_defaults.DEFAULT_IV_PERCENT),
        stress_implied_volatility_percent=_decimal_arg(values.get("stress_iv_pct"), default=option_scenario_defaults.DEFAULT_STRESS_IV_PERCENT),
        stress_iv_step_percent=_decimal_arg(values.get("stress_iv_step_pct"), default=option_scenario_defaults.DEFAULT_STRESS_IV_STEP_PERCENT),
        risk_free_rate_percent=_decimal_arg(values.get("rate_pct"), default=option_scenario_defaults.DEFAULT_RATE_PERCENT),
        dividend_yield_percent=_decimal_arg(values.get("dividend_pct"), default=option_scenario_defaults.DEFAULT_DIVIDEND_PERCENT),
        roll_dte=_int_arg(values.get("roll_dte"), default=option_scenario_defaults.DEFAULT_ROLL_DTE),
        portfolio_value=_decimal_arg(values.get("portfolio_value"), default=option_scenario_defaults.DEFAULT_PORTFOLIO_VALUE),
        monthly_budget_percent=_decimal_arg(values.get("monthly_budget_pct"), default=option_scenario_defaults.DEFAULT_MONTHLY_BUDGET_PERCENT),
        score_profile=values.get("score_profile", option_scenario_defaults.DEFAULT_SCORE_PROFILE),
        chain_score_mode=values.get("chain_score_mode", option_scenario_defaults.DEFAULT_CHAIN_SCORE_MODE),
        chain_weight_coverage=_decimal_arg(values.get("chain_weight_coverage"), default=option_scenario_defaults.DEFAULT_CHAIN_WEIGHT_COVERAGE),
        chain_weight_payout=_decimal_arg(values.get("chain_weight_payout"), default=option_scenario_defaults.DEFAULT_CHAIN_WEIGHT_PAYOUT),
        chain_weight_efficiency=_decimal_arg(values.get("chain_weight_efficiency"), default=option_scenario_defaults.DEFAULT_CHAIN_WEIGHT_EFFICIENCY),
        chain_weight_overhedge=_decimal_arg(values.get("chain_weight_overhedge"), default=option_scenario_defaults.DEFAULT_CHAIN_WEIGHT_OVERHEDGE),
        chain_weight_quality=_decimal_arg(values.get("chain_weight_quality"), default=option_scenario_defaults.DEFAULT_CHAIN_WEIGHT_QUALITY),
        crash_day=_int_arg(values.get("crash_day"), default=option_scenario_defaults.DEFAULT_CRASH_DAY),
        slow_bear_move_percent=_decimal_arg(values.get("slow_bear_move_pct"), default=option_scenario_defaults.DEFAULT_SLOW_BEAR_MOVE_PERCENT),
        slow_bear_months=_int_arg(values.get("slow_bear_months"), default=option_scenario_defaults.DEFAULT_SLOW_BEAR_MONTHS),
        roll_mode=values.get("roll_mode", option_scenario_defaults.DEFAULT_ROLL_MODE),
        roll_days=_int_arg(values.get("roll_days"), default=option_scenario_defaults.DEFAULT_ROLL_DAYS),
        delta_min=_decimal_arg(values.get("delta_min"), default=option_scenario_defaults.DEFAULT_DELTA_MIN),
        delta_max=_decimal_arg(values.get("delta_max"), default=option_scenario_defaults.DEFAULT_DELTA_MAX),
        delta_preset=values.get("delta_preset", option_scenario_defaults.DEFAULT_DELTA_PRESET),
        optimizer_valid_only=_checkbox_arg(values.getlist("optimizer_valid_only"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_VALID_ONLY),
        optimizer_strike_min=_decimal_arg(values.get("optimizer_strike_min"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_STRIKE_MIN),
        optimizer_strike_max=_decimal_arg(values.get("optimizer_strike_max"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_STRIKE_MAX),
        optimizer_strike_step=_decimal_arg(values.get("optimizer_strike_step"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_STRIKE_STEP),
        optimizer_dte_min=_int_arg(values.get("optimizer_dte_min"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_DTE_MIN),
        optimizer_dte_max=_int_arg(values.get("optimizer_dte_max"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_DTE_MAX),
        optimizer_dte_step=_int_arg(values.get("optimizer_dte_step"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_DTE_STEP),
        optimizer_roll_min=_int_arg(values.get("optimizer_roll_min"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_ROLL_MIN),
        optimizer_roll_max=_int_arg(values.get("optimizer_roll_max"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_ROLL_MAX),
        optimizer_roll_step=_int_arg(values.get("optimizer_roll_step"), default=option_scenario_defaults.DEFAULT_OPTIMIZER_ROLL_STEP),
        option_chain_text=values.get("option_chain_text") or _load_option_chain_text(chain_id, Path(current_app.config["OPTION_CHAIN_FOLDER"])),
        option_chain_filename=values.get("option_chain_filename", ""),
    )
    dashboard["inputs"]["chain_id"] = chain_id
    return dashboard


def _extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _int_arg(value: str | None, *, default: int) -> int:
    try:
        return int(value) if value is not None else default
    except ValueError:
        return default


def _decimal_arg(value: str | None, *, default: Decimal | None) -> Decimal | None:
    if value is None:
        return default
    try:
        return Decimal(value.replace(",", "."))
    except (InvalidOperation, AttributeError):
        return default


def _checkbox_arg(values: list[str], *, default: bool) -> bool:
    if not values:
        return default
    return "on" in values


def _store_option_chain_text(text: str, directory: Path) -> str:
    if not text.strip():
        return ""
    directory.mkdir(parents=True, exist_ok=True)
    chain_id = uuid4().hex
    (directory / f"{chain_id}.txt").write_text(text, encoding="utf-8")
    return chain_id


def _load_option_chain_text(chain_id: str, directory: Path) -> str:
    if not re.fullmatch(r"[a-f0-9]{32}", chain_id or ""):
        return ""
    path = directory / f"{chain_id}.txt"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _options_scenario_redirect_args(values, *, chain_id: str = "") -> dict:
    excluded = {"option_chain_text"}
    args = {key: values[key] for key in values if key not in excluded and values.get(key) not in (None, "")}
    if chain_id:
        args["chain_id"] = chain_id
    elif values.get("chain_id"):
        args["chain_id"] = values.get("chain_id")
    return args


def _options_redirect_args(values) -> dict:
    allowed = ("period", "start", "end", "xsp_puts", "renewal", "income", "strike", "hedge_weeks", "strike_pct", "hedge_budget_pct")
    return {key: values[key] for key in allowed if values.get(key)}


def _available_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


def _uploaded_csv_files(directory: Path) -> list[dict]:
    files = sorted(directory.glob("*.csv"), key=lambda path: path.stat().st_mtime, reverse=True)
    return [
        {
            "name": path.name,
            "path": path,
            "size_kb": max(1, round(path.stat().st_size / 1024)),
        }
        for path in files
    ]


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5055"))
    debug = os.environ.get("FLASK_DEBUG") == "1"
    app.run(host="127.0.0.1", port=port, debug=debug)
