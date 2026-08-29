"""Forward-looking XSP hedge scenario calculations."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP
import io
import math
import re

from .market_data import load_market_snapshot

CONTRACT_MULTIPLIER = Decimal("100")
DEFAULT_XSP_SPOT = Decimal("600")
DEFAULT_STRIKE_PERCENT = Decimal("20")
DEFAULT_DTE = 60
DEFAULT_IV_PERCENT = Decimal("25")
DEFAULT_RATE_PERCENT = Decimal("4")
DEFAULT_DIVIDEND_PERCENT = Decimal("1.5")
DEFAULT_ROLL_DTE = 28
DEFAULT_STRESS_IV_PERCENT = Decimal("50")
DEFAULT_STRESS_IV_STEP_PERCENT = Decimal("5")
DEFAULT_PORTFOLIO_VALUE = Decimal("30000")
DEFAULT_MONTHLY_BUDGET_PERCENT = Decimal("0.3")
DEFAULT_SCORE_PROFILE = "robust"
DEFAULT_CRASH_DAY = 21
DEFAULT_SLOW_BEAR_MOVE_PERCENT = Decimal("30")
DEFAULT_SLOW_BEAR_MONTHS = 12
DEFAULT_ROLL_MODE = "days"
DEFAULT_ROLL_DAYS = 30
DEFAULT_DELTA_MIN = Decimal("-0.030")
DEFAULT_DELTA_MAX = Decimal("-0.005")
DEFAULT_DELTA_PRESET = "tail"
DEFAULT_CHAIN_SCORE_MODE = "compromise"
DEFAULT_CHAIN_WEIGHT_COVERAGE = Decimal("1")
DEFAULT_CHAIN_WEIGHT_PAYOUT = Decimal("0.2")
DEFAULT_CHAIN_WEIGHT_EFFICIENCY = Decimal("0.5")
DEFAULT_CHAIN_WEIGHT_OVERHEDGE = Decimal("0.35")
DEFAULT_CHAIN_WEIGHT_QUALITY = Decimal("1")
DEFAULT_OPTIMIZER_VALID_ONLY = True
DEFAULT_OPTIMIZER_STRIKE_MIN = Decimal("20")
DEFAULT_OPTIMIZER_STRIKE_MAX = Decimal("40")
DEFAULT_OPTIMIZER_STRIKE_STEP = Decimal("5")
DEFAULT_OPTIMIZER_DTE_MIN = 15
DEFAULT_OPTIMIZER_DTE_MAX = 90
DEFAULT_OPTIMIZER_DTE_STEP = 15
DEFAULT_OPTIMIZER_ROLL_MIN = 21
DEFAULT_OPTIMIZER_ROLL_MAX = 45
DEFAULT_OPTIMIZER_ROLL_STEP = 7
OPTIMIZER_MIN_REMAINING_DTE = 14
OPTIMIZER_MAX_COMBINATIONS = 240
HEATMAP_DRAWDOWNS = tuple(Decimal(str(value)) for value in range(5, 55, 5))
TARGET_CRASH_DRAWDOWNS = (Decimal("25"), Decimal("30"))
OPTION_CHAIN_HEATMAP_DRAWDOWNS = tuple(Decimal(str(value)) for value in range(10, 45, 5))
OPTION_CHAIN_RESULT_MAP_DRAWDOWNS = tuple(Decimal(str(value)) for value in range(5, 45, 5))
OPTION_CHAIN_RESULT_MAP_PURCHASE_DTE_BUCKETS = tuple(range(10, 100, 10))
OPTION_CHAIN_REASON_LIMIT = 4
OPTION_CHAIN_MIN_HEALTHY_REMAINING_DTE = 14
OPTION_CHAIN_HIGH_COVERAGE_THRESHOLD = Decimal("100")
OPTION_CHAIN_USABLE_COVERAGE_THRESHOLD = Decimal("50")
OPTION_CHAIN_OVERHEDGE_REASON_THRESHOLD = Decimal("120")
OPTION_CHAIN_STRONG_EFFICIENCY_THRESHOLD = Decimal("50")
OPTION_CHAIN_USABLE_EFFICIENCY_THRESHOLD = Decimal("10")
OPTION_CHAIN_HIGH_VEGA_THRESHOLD = Decimal("0.03")
OPTION_CHAIN_LOW_THETA_THRESHOLD = Decimal("0.02")
OPTION_CHAIN_TIGHT_SPREAD_THRESHOLD = Decimal("20")
OPTION_CHAIN_WIDE_SPREAD_THRESHOLD = Decimal("35")
OPTION_CHAIN_NEGATIVE_SPREAD_PENALTY = Decimal("20")
OPTION_CHAIN_WARNING_SPREAD_PENALTY = Decimal("8")
BARCHART_REQUIRED_COLUMNS = ("Strike", "Theor.", "Type")
BARCHART_MODEL_PRICE_LABEL = "Barchart modelprijs"
COMPARE_STRIKE_PERCENTS = (Decimal("20"), Decimal("25"), Decimal("30"), Decimal("35"), Decimal("40"))
STRIKE_MODES = ("otm", "strike")
ROLL_MODES = {
    "days": "Elke",
    "dte": "Bij resterende DTE",
}
DELTA_PRESETS = {
    "tail": {
        "label": "Tail",
        "min": Decimal("-0.030"),
        "max": Decimal("-0.005"),
    },
    "crash": {
        "label": "Crash-only",
        "min": Decimal("-0.015"),
        "max": Decimal("-0.002"),
    },
    "robust": {
        "label": "Robuuster",
        "min": Decimal("-0.060"),
        "max": Decimal("-0.010"),
    },
    "custom": {
        "label": "Custom",
        "min": DEFAULT_DELTA_MIN,
        "max": DEFAULT_DELTA_MAX,
    },
}
SCORE_PROFILES = {
    "robust": {
        "label": "Robuust",
        "description": "Zwaarder op -20% en -30%",
        "weights": {"down_20": Decimal("0.45"), "down_30": Decimal("0.35"), "down_40": Decimal("0.20")},
        "overhedge_penalty": Decimal("0.15"),
    },
    "balanced": {
        "label": "Gebalanceerd",
        "description": "Gelijkmatiger over -20%, -30% en -40%",
        "weights": {"down_20": Decimal("0.34"), "down_30": Decimal("0.33"), "down_40": Decimal("0.33")},
        "overhedge_penalty": Decimal("0.10"),
    },
    "crash": {
        "label": "Crash-only",
        "description": "Zwaarder op -40%",
        "weights": {"down_20": Decimal("0.10"), "down_30": Decimal("0.30"), "down_40": Decimal("0.60")},
        "overhedge_penalty": Decimal("0.05"),
    },
}
CHAIN_SCORE_MODES = {
    "compromise": {
        "label": "Compromis",
        "description": "Dekking met rem op extreme overhedge",
    },
    "payout": {
        "label": "Max payout",
        "description": "Hoogste netto hedgewaarde",
    },
    "convexity": {
        "label": "Convexiteit",
        "description": "Veel dekking per premie-dollar",
    },
    "custom": {
        "label": "Custom",
        "description": "Eigen weging met sliders",
    },
}


def build_options_scenario_dashboard(
    *,
    spot: Decimal | None = None,
    strike_mode: str = "otm",
    strike: Decimal | None = None,
    strike_percent: Decimal = DEFAULT_STRIKE_PERCENT,
    dte: int = DEFAULT_DTE,
    implied_volatility_percent: Decimal = DEFAULT_IV_PERCENT,
    stress_implied_volatility_percent: Decimal = DEFAULT_STRESS_IV_PERCENT,
    stress_iv_step_percent: Decimal = DEFAULT_STRESS_IV_STEP_PERCENT,
    risk_free_rate_percent: Decimal = DEFAULT_RATE_PERCENT,
    dividend_yield_percent: Decimal = DEFAULT_DIVIDEND_PERCENT,
    roll_dte: int = DEFAULT_ROLL_DTE,
    portfolio_value: Decimal = DEFAULT_PORTFOLIO_VALUE,
    monthly_budget_percent: Decimal = DEFAULT_MONTHLY_BUDGET_PERCENT,
    score_profile: str = DEFAULT_SCORE_PROFILE,
    chain_score_mode: str = DEFAULT_CHAIN_SCORE_MODE,
    chain_weight_coverage: Decimal = DEFAULT_CHAIN_WEIGHT_COVERAGE,
    chain_weight_payout: Decimal = DEFAULT_CHAIN_WEIGHT_PAYOUT,
    chain_weight_efficiency: Decimal = DEFAULT_CHAIN_WEIGHT_EFFICIENCY,
    chain_weight_overhedge: Decimal = DEFAULT_CHAIN_WEIGHT_OVERHEDGE,
    chain_weight_quality: Decimal = DEFAULT_CHAIN_WEIGHT_QUALITY,
    crash_day: int = DEFAULT_CRASH_DAY,
    slow_bear_move_percent: Decimal = DEFAULT_SLOW_BEAR_MOVE_PERCENT,
    slow_bear_months: int = DEFAULT_SLOW_BEAR_MONTHS,
    roll_mode: str = DEFAULT_ROLL_MODE,
    roll_days: int = DEFAULT_ROLL_DAYS,
    delta_min: Decimal = DEFAULT_DELTA_MIN,
    delta_max: Decimal = DEFAULT_DELTA_MAX,
    delta_preset: str = DEFAULT_DELTA_PRESET,
    optimizer_valid_only: bool = DEFAULT_OPTIMIZER_VALID_ONLY,
    optimizer_strike_min: Decimal = DEFAULT_OPTIMIZER_STRIKE_MIN,
    optimizer_strike_max: Decimal = DEFAULT_OPTIMIZER_STRIKE_MAX,
    optimizer_strike_step: Decimal = DEFAULT_OPTIMIZER_STRIKE_STEP,
    optimizer_dte_min: int = DEFAULT_OPTIMIZER_DTE_MIN,
    optimizer_dte_max: int = DEFAULT_OPTIMIZER_DTE_MAX,
    optimizer_dte_step: int = DEFAULT_OPTIMIZER_DTE_STEP,
    optimizer_roll_min: int = DEFAULT_OPTIMIZER_ROLL_MIN,
    optimizer_roll_max: int = DEFAULT_OPTIMIZER_ROLL_MAX,
    optimizer_roll_step: int = DEFAULT_OPTIMIZER_ROLL_STEP,
    option_chain_text: str = "",
    option_chain_filename: str = "",
    today: date | None = None,
) -> dict:
    today = today or date.today()
    market_data = load_market_snapshot("spx")
    market_spot = _market_xsp_spot(market_data)
    resolved_spot = _clamp_decimal(spot or market_spot or DEFAULT_XSP_SPOT, Decimal("1"), Decimal("2000"))
    resolved_strike_mode = strike_mode if strike_mode in STRIKE_MODES else "otm"
    resolved_strike_percent = _clamp_decimal(strike_percent, Decimal("0"), Decimal("80"))
    requested_dte = _clamp_int(dte, 1, 730)
    resolved_iv = _clamp_decimal(implied_volatility_percent, Decimal("1"), Decimal("200"))
    resolved_stress_iv = _clamp_decimal(stress_implied_volatility_percent, Decimal("1"), Decimal("200"))
    resolved_stress_iv_step = _clamp_decimal(stress_iv_step_percent, Decimal("0"), Decimal("50"))
    resolved_rate = _clamp_decimal(risk_free_rate_percent, Decimal("-5"), Decimal("15"))
    resolved_dividend = _clamp_decimal(dividend_yield_percent, Decimal("0"), Decimal("10"))
    resolved_dte = requested_dte
    expiry = today + timedelta(days=resolved_dte)
    resolved_roll_dte = _clamp_int(roll_dte, 1, min(365, resolved_dte))
    resolved_portfolio_value = _clamp_decimal(portfolio_value, Decimal("1"), Decimal("1000000000"))
    resolved_monthly_budget_percent = _clamp_decimal(monthly_budget_percent, Decimal("0"), Decimal("10"))
    resolved_score_profile = score_profile if score_profile in SCORE_PROFILES else "robust"
    resolved_chain_score_mode = chain_score_mode if chain_score_mode in CHAIN_SCORE_MODES else "compromise"
    chain_score_weights = {
        "coverage": _clamp_decimal(chain_weight_coverage, Decimal("0"), Decimal("5")),
        "payout": _clamp_decimal(chain_weight_payout, Decimal("0"), Decimal("5")),
        "efficiency": _clamp_decimal(chain_weight_efficiency, Decimal("0"), Decimal("5")),
        "overhedge": _clamp_decimal(chain_weight_overhedge, Decimal("0"), Decimal("5")),
        "quality": _clamp_decimal(chain_weight_quality, Decimal("0"), Decimal("5")),
    }
    resolved_crash_day = _clamp_int(crash_day, 1, 365)
    resolved_slow_bear_move = _clamp_decimal(slow_bear_move_percent, Decimal("1"), Decimal("80"))
    resolved_slow_bear_months = _clamp_int(slow_bear_months, 1, 24)
    resolved_roll_mode, resolved_roll_days = _resolve_roll_mode_and_days(roll_mode, roll_days)
    resolved_delta_preset, resolved_delta_min, resolved_delta_max = _resolve_delta_preset(delta_preset, delta_min, delta_max)
    optimizer_settings = _optimizer_settings(
        strike_min=optimizer_strike_min,
        strike_max=optimizer_strike_max,
        strike_step=optimizer_strike_step,
        dte_min=optimizer_dte_min,
        dte_max=optimizer_dte_max,
        dte_step=optimizer_dte_step,
        roll_min=optimizer_roll_min,
        roll_max=optimizer_roll_max,
        roll_step=optimizer_roll_step,
    )

    if resolved_strike_mode == "strike" and strike is not None:
        resolved_strike = _clamp_decimal(strike, Decimal("1"), Decimal("2000"))
    else:
        resolved_strike = _round_to_increment(resolved_spot * (Decimal("1") - resolved_strike_percent / Decimal("100")), Decimal("5"))
    resolved_strike_percent = _strike_percent(resolved_spot, resolved_strike)
    inputs = OptionInputs(
        spot=float(resolved_spot),
        strike=float(resolved_strike),
        dte=resolved_dte,
        implied_volatility=float(resolved_iv / Decimal("100")),
        risk_free_rate=float(resolved_rate / Decimal("100")),
        dividend_yield=float(resolved_dividend / Decimal("100")),
    )
    premium = Decimal(str(black_scholes_put_price(inputs)))
    delta = Decimal(str(black_scholes_put_delta(inputs)))
    delta_check = _delta_quality(delta, min_delta=resolved_delta_min, max_delta=resolved_delta_max)
    contract_premium = premium * CONTRACT_MULTIPLIER
    renewal = _roll_renewal_date(today, expiry, roll_dte=resolved_roll_dte, roll_mode=resolved_roll_mode, roll_days=resolved_roll_days)
    cycle_days = max(1, (renewal - today).days)
    sizing = _hedge_sizing(
        portfolio_value=resolved_portfolio_value,
        monthly_budget_percent=resolved_monthly_budget_percent,
        contract_premium=contract_premium,
        cycle_days=cycle_days,
    )

    rows = _scenario_rows(
        spot=resolved_spot,
        strike=resolved_strike,
        premium=premium,
        contract_count=sizing["contract_count"],
        total_premium=sizing["total_premium"],
        portfolio_value=resolved_portfolio_value,
        dte=resolved_dte,
        implied_volatility=resolved_iv,
        stress_implied_volatility=resolved_stress_iv,
        stress_iv_step=resolved_stress_iv_step,
        risk_free_rate=resolved_rate,
        dividend_yield=resolved_dividend,
    )
    comparison = _strategy_comparison(
        spot=resolved_spot,
        strike_percents=COMPARE_STRIKE_PERCENTS,
        dte=resolved_dte,
        cycle_days=cycle_days,
        implied_volatility=resolved_iv,
        stress_implied_volatility=resolved_stress_iv,
        stress_iv_step=resolved_stress_iv_step,
        risk_free_rate=resolved_rate,
        dividend_yield=resolved_dividend,
        portfolio_value=resolved_portfolio_value,
        monthly_budget_percent=resolved_monthly_budget_percent,
        score_profile=resolved_score_profile,
    )
    roll_simulation = _roll_simulation(
        today=today,
        spot=resolved_spot,
        strike=resolved_strike,
        dte=resolved_dte,
        roll_dte=resolved_roll_dte,
        implied_volatility=resolved_iv,
        stress_implied_volatility=resolved_stress_iv,
        stress_iv_step=resolved_stress_iv_step,
        risk_free_rate=resolved_rate,
        dividend_yield=resolved_dividend,
        portfolio_value=resolved_portfolio_value,
        monthly_budget_percent=resolved_monthly_budget_percent,
        crash_day=resolved_crash_day,
        slow_bear_move_percent=resolved_slow_bear_move,
        slow_bear_months=resolved_slow_bear_months,
        roll_mode=resolved_roll_mode,
        roll_days=resolved_roll_days,
    )
    optimizer = _strategy_optimizer(
        today=today,
        spot=resolved_spot,
        strike_percents=optimizer_settings["strike_percents"],
        dtes=optimizer_settings["dtes"],
        roll_days_options=optimizer_settings["roll_days"],
        implied_volatility=resolved_iv,
        stress_implied_volatility=resolved_stress_iv,
        stress_iv_step=resolved_stress_iv_step,
        risk_free_rate=resolved_rate,
        dividend_yield=resolved_dividend,
        portfolio_value=resolved_portfolio_value,
        monthly_budget_percent=resolved_monthly_budget_percent,
        crash_day=resolved_crash_day,
        slow_bear_move_percent=resolved_slow_bear_move,
        slow_bear_months=resolved_slow_bear_months,
        delta_min=resolved_delta_min,
        delta_max=resolved_delta_max,
        valid_only=optimizer_valid_only,
    )
    heatmap = _strategy_heatmap(
        today=today,
        spot=resolved_spot,
        strike_percent=resolved_strike_percent,
        dtes=optimizer_settings["dtes"],
        implied_volatility=resolved_iv,
        stress_implied_volatility=resolved_stress_iv,
        stress_iv_step=resolved_stress_iv_step,
        risk_free_rate=resolved_rate,
        dividend_yield=resolved_dividend,
        portfolio_value=resolved_portfolio_value,
        monthly_budget_percent=resolved_monthly_budget_percent,
        crash_day=resolved_crash_day,
        slow_bear_move_percent=resolved_slow_bear_move,
        slow_bear_months=resolved_slow_bear_months,
        roll_mode=resolved_roll_mode,
        roll_days=resolved_roll_days,
        roll_dte=resolved_roll_dte,
        delta_min=resolved_delta_min,
        delta_max=resolved_delta_max,
    )
    target_crash = _target_crash_recommendation(
        today=today,
        spot=resolved_spot,
        strike_percents=optimizer_settings["strike_percents"],
        dtes=optimizer_settings["dtes"],
        roll_days_options=optimizer_settings["roll_days"],
        implied_volatility=resolved_iv,
        stress_implied_volatility=resolved_stress_iv,
        stress_iv_step=resolved_stress_iv_step,
        risk_free_rate=resolved_rate,
        dividend_yield=resolved_dividend,
        portfolio_value=resolved_portfolio_value,
        monthly_budget_percent=resolved_monthly_budget_percent,
        crash_day=resolved_crash_day,
        delta_min=resolved_delta_min,
        delta_max=resolved_delta_max,
    )
    option_chain = _option_chain_import(
        text=option_chain_text,
        source_name=option_chain_filename,
        today=today,
        spot=resolved_spot,
        stress_implied_volatility=resolved_stress_iv,
        stress_iv_step=resolved_stress_iv_step,
        risk_free_rate=resolved_rate,
        dividend_yield=resolved_dividend,
        portfolio_value=resolved_portfolio_value,
        monthly_budget_percent=resolved_monthly_budget_percent,
        crash_day=resolved_crash_day,
        roll_days=resolved_roll_days,
        delta_min=resolved_delta_min,
        delta_max=resolved_delta_max,
        score_mode=resolved_chain_score_mode,
        score_weights=chain_score_weights,
    )

    return {
        "inputs": {
            "spot": _number(resolved_spot),
            "strike_mode": resolved_strike_mode,
            "strike": _number(resolved_strike),
            "strike_pct": _number(resolved_strike_percent),
            "dte": requested_dte,
            "iv_pct": _number(resolved_iv),
            "stress_iv_pct": _number(resolved_stress_iv),
            "stress_iv_step_pct": _number(resolved_stress_iv_step),
            "rate_pct": _number(resolved_rate),
            "dividend_pct": _number(resolved_dividend),
            "roll_dte": resolved_roll_dte,
            "portfolio_value": _number(resolved_portfolio_value),
            "monthly_budget_pct": _number(resolved_monthly_budget_percent),
            "score_profile": resolved_score_profile,
            "chain_score_mode": resolved_chain_score_mode,
            "chain_weight_coverage": _number(chain_score_weights["coverage"]),
            "chain_weight_payout": _number(chain_score_weights["payout"]),
            "chain_weight_efficiency": _number(chain_score_weights["efficiency"]),
            "chain_weight_overhedge": _number(chain_score_weights["overhedge"]),
            "chain_weight_quality": _number(chain_score_weights["quality"]),
            "crash_day": resolved_crash_day,
            "slow_bear_move_pct": _number(resolved_slow_bear_move),
            "slow_bear_months": resolved_slow_bear_months,
            "roll_mode": resolved_roll_mode,
            "roll_days": resolved_roll_days,
            "delta_min": _delta(resolved_delta_min),
            "delta_max": _delta(resolved_delta_max),
            "delta_preset": resolved_delta_preset,
            "optimizer_valid_only": "on" if optimizer_valid_only else "off",
            "optimizer_strike_min": _number(optimizer_settings["strike_min"]),
            "optimizer_strike_max": _number(optimizer_settings["strike_max"]),
            "optimizer_strike_step": _number(optimizer_settings["strike_step"]),
            "optimizer_dte_min": optimizer_settings["dte_min"],
            "optimizer_dte_max": optimizer_settings["dte_max"],
            "optimizer_dte_step": optimizer_settings["dte_step"],
            "optimizer_roll_min": optimizer_settings["roll_min"],
            "optimizer_roll_max": optimizer_settings["roll_max"],
            "optimizer_roll_step": optimizer_settings["roll_step"],
            "option_chain_text": option_chain_text,
            "option_chain_filename": option_chain_filename,
        },
        "market_data": market_data,
        "uses_market_spot": spot is None and market_spot is not None,
        "summary": {
            "spot_label": _xsp(resolved_spot),
            "strike_label": _xsp(resolved_strike),
            "strike_detail_label": f"{_number(resolved_strike_percent)}% OTM",
            "expiry_label": expiry.strftime("%d-%m-%Y"),
            "actual_dte_label": f"{resolved_dte} DTE",
            "renewal_label": renewal.strftime("%d-%m-%Y"),
            "premium_label": _money(premium),
            "contract_premium_label": _money(contract_premium),
            "delta_label": _delta(delta),
            "delta_check_label": delta_check["label"],
            "delta_check_class": delta_check["class"],
            "intrinsic_label": _money(max(resolved_strike - resolved_spot, Decimal())),
            "time_value_label": _money(max(premium - max(resolved_strike - resolved_spot, Decimal()), Decimal())),
        },
        "labels": {
            "fast_crash_label": _crash_label(resolved_slow_bear_move, resolved_crash_day),
        },
        "sizing": {
            "portfolio_value_label": _money(sizing["portfolio_value"]),
            "monthly_budget_label": f"{_number(resolved_monthly_budget_percent)}% p/m",
            "cycle_budget_label": _money(sizing["cycle_budget"]),
            "cycle_days_label": f"{sizing['cycle_days']} dagen",
            "contract_count": sizing["contract_count"],
            "contract_count_label": str(sizing["contract_count"]),
            "total_premium_label": _money(sizing["total_premium"]),
            "unused_budget_label": _money(sizing["unused_budget"]),
            "budget_fit_label": "Past binnen budget" if sizing["contract_count"] > 0 else "Budget te laag",
            "budget_fit_class": "positive" if sizing["contract_count"] > 0 else "negative",
        },
        "matrix": {
            "columns": _matrix_columns(resolved_dte),
            "rows": rows,
        },
        "comparison": comparison,
        "roll_simulation": roll_simulation,
        "heatmap": heatmap,
        "target_crash": target_crash,
        "option_chain": option_chain,
        "optimizer": optimizer,
        "roll_modes": [_roll_mode_view(key, resolved_roll_mode) for key in ROLL_MODES],
        "stress_model": {
            "label": f"Stress-IV start {_number(resolved_stress_iv)}%, +{_number(resolved_stress_iv_step)}%-punt per 10% daling",
        },
        "model_assumptions": {
            "label": f"Black-Scholes · rente {_number(resolved_rate)}% · dividend {_number(resolved_dividend)}%",
        },
        "delta_band": {
            "label": f"Delta-band {_delta(resolved_delta_min)} tot {_delta(resolved_delta_max)}",
            "presets": [_delta_preset_view(key, resolved_delta_preset) for key in DELTA_PRESETS],
        },
        "chain_score_modes": [
            {
                "key": key,
                "label": mode["label"],
                "description": mode["description"],
                "selected": key == resolved_chain_score_mode,
            }
            for key, mode in CHAIN_SCORE_MODES.items()
        ],
    }


class OptionInputs:
    def __init__(
        self,
        *,
        spot: float,
        strike: float,
        dte: int,
        implied_volatility: float,
        risk_free_rate: float,
        dividend_yield: float,
    ) -> None:
        self.spot = spot
        self.strike = strike
        self.dte = dte
        self.implied_volatility = implied_volatility
        self.risk_free_rate = risk_free_rate
        self.dividend_yield = dividend_yield


def black_scholes_put_price(inputs: OptionInputs) -> float:
    """Return the European put price for one index option quote unit."""
    if inputs.dte <= 0:
        return max(inputs.strike - inputs.spot, 0.0)
    time_to_expiry = inputs.dte / 365.0
    sigma = max(inputs.implied_volatility, 0.0001)
    sqrt_time = math.sqrt(time_to_expiry)
    d1 = (
        math.log(inputs.spot / inputs.strike)
        + (inputs.risk_free_rate - inputs.dividend_yield + 0.5 * sigma * sigma) * time_to_expiry
    ) / (sigma * sqrt_time)
    d2 = d1 - sigma * sqrt_time
    discounted_strike = inputs.strike * math.exp(-inputs.risk_free_rate * time_to_expiry)
    discounted_spot = inputs.spot * math.exp(-inputs.dividend_yield * time_to_expiry)
    return discounted_strike * _normal_cdf(-d2) - discounted_spot * _normal_cdf(-d1)


def black_scholes_put_delta(inputs: OptionInputs) -> float:
    """Return the Black-Scholes delta for one European put."""
    if inputs.dte <= 0:
        return -1.0 if inputs.spot < inputs.strike else 0.0
    time_to_expiry = inputs.dte / 365.0
    sigma = max(inputs.implied_volatility, 0.0001)
    sqrt_time = math.sqrt(time_to_expiry)
    d1 = (
        math.log(inputs.spot / inputs.strike)
        + (inputs.risk_free_rate - inputs.dividend_yield + 0.5 * sigma * sigma) * time_to_expiry
    ) / (sigma * sqrt_time)
    return math.exp(-inputs.dividend_yield * time_to_expiry) * (_normal_cdf(d1) - 1.0)


def _scenario_rows(
    *,
    spot: Decimal,
    strike: Decimal,
    premium: Decimal,
    contract_count: int,
    total_premium: Decimal,
    portfolio_value: Decimal,
    dte: int,
    implied_volatility: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
) -> list[dict]:
    rows = []
    for move in (Decimal("0"), Decimal("-10"), Decimal("-20"), Decimal("-30"), Decimal("-40")):
        scenario_spot = (spot * (Decimal("1") + move / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        scenario_iv = _scenario_iv(move, base_iv=implied_volatility, stress_iv=stress_implied_volatility, stress_iv_step=stress_iv_step)
        cells = []
        for elapsed in _matrix_elapsed_days(dte):
            remaining_dte = max(dte - elapsed, 0)
            value = _value_at(
                spot=scenario_spot,
                strike=strike,
                remaining_dte=remaining_dte,
                implied_volatility=scenario_iv,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
            )
            net = value - premium
            total_value = value * CONTRACT_MULTIPLIER * contract_count
            total_net = total_value - total_premium
            portfolio_loss = portfolio_value * abs(move) / Decimal("100")
            cells.append(
                {
                    "value": _money(value),
                    "net": _whole_money(net, signed=True),
                    "return_label": _percent(net / premium * Decimal("100")) if premium > 0 else "—",
                    "total_value": _whole_money(total_value),
                    "total_net": _whole_money(total_net, signed=True),
                    "coverage_label": _percent(total_net / portfolio_loss * Decimal("100")) if portfolio_loss > 0 else "—",
                    "class": "positive" if net > 0 else ("negative" if net < 0 else "neutral"),
                    "total_class": "positive" if total_net > 0 else ("negative" if total_net < 0 else "neutral"),
                }
            )
        rows.append(
            {
                "move": f"{_number(move)}%",
                "spot": _xsp_whole(scenario_spot),
                "iv_label": f"IV {_number(scenario_iv)}%",
                "portfolio_loss_label": _whole_money(portfolio_value * abs(move) / Decimal("100")),
                "cells": cells,
            }
        )
    return rows


def _strategy_comparison(
    *,
    spot: Decimal,
    strike_percents: tuple[Decimal, ...],
    dte: int,
    cycle_days: int,
    implied_volatility: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    score_profile: str,
) -> dict:
    elapsed = min(30, dte)
    profile = SCORE_PROFILES[score_profile]
    rows = []
    for strike_percent in strike_percents:
        strike = _round_to_increment(spot * (Decimal("1") - strike_percent / Decimal("100")), Decimal("5"))
        premium = Decimal(
            str(
                black_scholes_put_price(
                    OptionInputs(
                        spot=float(spot),
                        strike=float(strike),
                        dte=dte,
                        implied_volatility=float(implied_volatility / Decimal("100")),
                        risk_free_rate=float(risk_free_rate / Decimal("100")),
                        dividend_yield=float(dividend_yield / Decimal("100")),
                    )
                )
            )
        )
        sizing = _hedge_sizing(
            portfolio_value=portfolio_value,
            monthly_budget_percent=monthly_budget_percent,
            contract_premium=premium * CONTRACT_MULTIPLIER,
            cycle_days=cycle_days,
        )
        down_20 = _comparison_result(
            spot=spot,
            strike=strike,
            move=Decimal("-20"),
            elapsed=elapsed,
            dte=dte,
            premium=premium,
            sizing=sizing,
            portfolio_value=portfolio_value,
            stress_implied_volatility=stress_implied_volatility,
            stress_iv_step=stress_iv_step,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
        )
        down_30 = _comparison_result(
            spot=spot,
            strike=strike,
            move=Decimal("-30"),
            elapsed=elapsed,
            dte=dte,
            premium=premium,
            sizing=sizing,
            portfolio_value=portfolio_value,
            stress_implied_volatility=stress_implied_volatility,
            stress_iv_step=stress_iv_step,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
        )
        down_40 = _comparison_result(
            spot=spot,
            strike=strike,
            move=Decimal("-40"),
            elapsed=elapsed,
            dte=dte,
            premium=premium,
            sizing=sizing,
            portfolio_value=portfolio_value,
            stress_implied_volatility=stress_implied_volatility,
            stress_iv_step=stress_iv_step,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
        )
        score = _comparison_score(
            down_20["coverage_raw"],
            down_30["coverage_raw"],
            down_40["coverage_raw"],
            weights=profile["weights"],
            overhedge_penalty=profile["overhedge_penalty"],
        )
        rows.append(
            {
                "strike_label": _xsp(strike),
                "strike_detail_label": f"{_number(_strike_percent(spot, strike))}% OTM",
                "premium_label": _money(premium),
                "contracts_label": str(sizing["contract_count"]),
                "total_premium_label": _money(sizing["total_premium"]),
                "down_20": down_20,
                "down_30": down_30,
                "down_40": down_40,
                "score_raw": score,
                "score_label": _percent(score),
            }
        )
    best_index = max(range(len(rows)), key=lambda index: (rows[index]["score_raw"], -index), default=None)
    for index, row in enumerate(rows):
        row["is_best"] = index == best_index
        row["score_class"] = "positive" if row["score_raw"] > 0 else ("negative" if row["score_raw"] < 0 else "neutral")
    return {
        "elapsed_label": f"na {elapsed} dagen" if elapsed else "vandaag",
        "profile": _score_profile_view(score_profile),
        "profiles": [_score_profile_view(key) for key in SCORE_PROFILES],
        "rows": rows,
    }


def _roll_simulation(
    *,
    today: date,
    spot: Decimal,
    strike: Decimal,
    dte: int,
    roll_dte: int,
    implied_volatility: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    crash_day: int,
    slow_bear_move_percent: Decimal,
    slow_bear_months: int,
    roll_mode: str,
    roll_days: int,
) -> dict:
    cycles, cumulative_premium = _roll_cycles(
        today=today,
        spot=spot,
        strike=strike,
        dte=dte,
        roll_dte=roll_dte,
        implied_volatility=implied_volatility,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
        portfolio_value=portfolio_value,
        monthly_budget_percent=monthly_budget_percent,
        roll_mode=roll_mode,
        roll_days=roll_days,
    )

    scenarios = [
        _roll_scenario(
            label=f"-{_number(slow_bear_move_percent)}% na {day} dagen",
            move=-slow_bear_move_percent,
            day=day,
            cycles=cycles,
            spot=spot,
            strike=strike,
            dte=dte,
            stress_implied_volatility=stress_implied_volatility,
            stress_iv_step=stress_iv_step,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
            portfolio_value=portfolio_value,
        )
        for day in _crash_speed_days(crash_day)
    ]
    if slow_bear_move_percent != Decimal("40"):
        scenarios.append(
            _roll_scenario(
                label=f"-40% na {crash_day} dagen",
                move=Decimal("-40"),
                day=crash_day,
                cycles=cycles,
                spot=spot,
                strike=strike,
                dte=dte,
                stress_implied_volatility=stress_implied_volatility,
                stress_iv_step=stress_iv_step,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
                portfolio_value=portfolio_value,
            )
        )
    bleed_control = _slow_bear_scenario(
        cycles=cycles,
        spot=spot,
        strike=strike,
        dte=dte,
        implied_volatility=implied_volatility,
        stress_implied_volatility=stress_implied_volatility,
        stress_iv_step=stress_iv_step,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
        portfolio_value=portfolio_value,
        monthly_budget_percent=monthly_budget_percent,
        final_move=-slow_bear_move_percent,
        final_months=slow_bear_months,
    )
    return {
        "period_label": f"{slow_bear_months} maanden",
        "cycle_days_label": _roll_cycle_label(roll_mode, roll_days),
        "cycle_count_label": str(len(cycles)),
        "total_planned_premium": cumulative_premium,
        "total_planned_premium_label": _money(cumulative_premium),
        "cycles": cycles[:6],
        "has_more_cycles": len(cycles) > 6,
        "scenarios": scenarios,
        "bleed_control": bleed_control,
    }


def _roll_cycles(
    *,
    today: date,
    spot: Decimal,
    strike: Decimal,
    dte: int,
    roll_dte: int,
    implied_volatility: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    roll_mode: str,
    roll_days: int,
) -> tuple[list[dict], Decimal]:
    cycles = []
    cumulative_premium = Decimal()
    current_date = today
    end_date = today + timedelta(days=365)
    while current_date < end_date:
        expiry_date = _monthly_expiry_on_or_after(current_date + timedelta(days=dte))
        actual_dte = max(1, (expiry_date - current_date).days)
        renewal_date = _roll_renewal_date(current_date, expiry_date, roll_dte=roll_dte, roll_mode=roll_mode, roll_days=roll_days)
        if renewal_date <= current_date:
            renewal_date = current_date + timedelta(days=1)
        cycle_days = max(1, (renewal_date - current_date).days)
        cycle_spot = spot
        cycle_strike = _round_to_increment(cycle_spot * (Decimal("1") - _strike_percent(spot, strike) / Decimal("100")), Decimal("5"))
        premium = Decimal(
            str(
                black_scholes_put_price(
                    OptionInputs(
                        spot=float(cycle_spot),
                        strike=float(cycle_strike),
                        dte=actual_dte,
                        implied_volatility=float(implied_volatility / Decimal("100")),
                        risk_free_rate=float(risk_free_rate / Decimal("100")),
                        dividend_yield=float(dividend_yield / Decimal("100")),
                    )
                )
            )
        )
        sizing = _hedge_sizing(
            portfolio_value=portfolio_value,
            monthly_budget_percent=monthly_budget_percent,
            contract_premium=premium * CONTRACT_MULTIPLIER,
            cycle_days=cycle_days,
        )
        cumulative_premium += sizing["total_premium"]
        cycles.append(
            {
                "buy_date": current_date,
                "buy_date_label": current_date.strftime("%d-%m-%Y"),
                "renewal_date": renewal_date,
                "renewal_date_label": renewal_date.strftime("%d-%m-%Y"),
                "expiry_date": expiry_date,
                "expiry_date_label": expiry_date.strftime("%d-%m-%Y"),
                "actual_dte": actual_dte,
                "strike_label": _xsp(cycle_strike),
                "premium_label": _money(premium),
                "contracts": sizing["contract_count"],
                "contracts_label": str(sizing["contract_count"]),
                "total_premium": sizing["total_premium"],
                "total_premium_label": _money(sizing["total_premium"]),
                "cumulative_premium_label": _money(cumulative_premium),
            }
        )
        current_date = renewal_date
    return cycles, cumulative_premium


def _strategy_optimizer(
    *,
    today: date,
    spot: Decimal,
    strike_percents: tuple[Decimal, ...],
    dtes: tuple[int, ...],
    roll_days_options: tuple[int, ...],
    implied_volatility: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    crash_day: int,
    slow_bear_move_percent: Decimal,
    slow_bear_months: int,
    delta_min: Decimal,
    delta_max: Decimal,
    valid_only: bool,
) -> dict:
    rows = []
    total_candidates = len(strike_percents) * len(dtes) * len(roll_days_options)
    for strike_percent in strike_percents:
        strike = _round_to_increment(spot * (Decimal("1") - strike_percent / Decimal("100")), Decimal("5"))
        for dte in dtes:
            for roll_days in roll_days_options:
                if len(rows) >= OPTIMIZER_MAX_COMBINATIONS:
                    break
                remaining_dte = max(0, dte - roll_days)
                roll_quality = _roll_remaining_quality(remaining_dte)
                simulation = _roll_simulation(
                    today=today,
                    spot=spot,
                    strike=strike,
                    dte=dte,
                    roll_dte=min(DEFAULT_ROLL_DTE, dte),
                    implied_volatility=implied_volatility,
                    stress_implied_volatility=stress_implied_volatility,
                    stress_iv_step=stress_iv_step,
                    risk_free_rate=risk_free_rate,
                    dividend_yield=dividend_yield,
                    portfolio_value=portfolio_value,
                    monthly_budget_percent=monthly_budget_percent,
                    crash_day=crash_day,
                    slow_bear_move_percent=slow_bear_move_percent,
                    slow_bear_months=slow_bear_months,
                    roll_mode="days",
                    roll_days=roll_days,
                )
                delta = Decimal(
                    str(
                        black_scholes_put_delta(
                            OptionInputs(
                                spot=float(spot),
                                strike=float(strike),
                                dte=dte,
                                implied_volatility=float(implied_volatility / Decimal("100")),
                                risk_free_rate=float(risk_free_rate / Decimal("100")),
                                dividend_yield=float(dividend_yield / Decimal("100")),
                            )
                        )
                    )
                )
                delta_check = _delta_quality(delta, min_delta=delta_min, max_delta=delta_max)
                scenarios = simulation["scenarios"]
                target_move = -slow_bear_move_percent
                fast = _find_roll_scenario(scenarios, move=target_move, day=crash_day) or scenarios[0]
                crash_40 = _find_roll_scenario(scenarios, move=Decimal("-40"), day=crash_day) or fast
                slow = simulation["bleed_control"]
                score = _optimizer_score(
                    fast["coverage_raw"],
                    crash_40["coverage_raw"],
                    slow["net_raw"],
                    total_planned_premium=simulation["total_planned_premium"],
                    portfolio_value=portfolio_value,
                    delta_penalty=delta_check["penalty"],
                    roll_penalty=roll_quality["penalty"],
                )
                first_cycle = simulation["cycles"][0] if simulation["cycles"] else {}
                rows.append(
                    {
                        "strategy_label": f"{_number(_strike_percent(spot, strike))}% OTM · {dte} DTE · {roll_days}d",
                        "strike_label": _xsp(strike),
                        "delta_label": _delta(delta),
                        "delta_check_label": delta_check["label"],
                        "delta_check_class": delta_check["class"],
                        "remaining_dte_label": f"{remaining_dte} DTE",
                        "roll_check_label": roll_quality["label"],
                        "roll_check_class": roll_quality["class"],
                        "is_valid": delta_check["class"] == "positive" and roll_quality["class"] == "positive",
                        "dte_label": f"{dte}",
                        "roll_label": f"{roll_days}d",
                        "cycle_count_label": simulation["cycle_count_label"],
                        "first_premium_label": first_cycle.get("premium_label", "—"),
                        "contracts_label": first_cycle.get("contracts_label", "0"),
                        "planned_premium_label": simulation["total_planned_premium_label"],
                        "fast_net_label": fast["net_label"],
                        "fast_coverage_label": fast["coverage_label"],
                        "crash_40_net_label": crash_40["net_label"],
                        "crash_40_coverage_label": crash_40["coverage_label"],
                        "slow_net_label": slow["net_label"],
                        "slow_coverage_label": slow["coverage_label"],
                        "score_raw": score,
                        "score_label": _percent(score),
                    }
                )
            if len(rows) >= OPTIMIZER_MAX_COMBINATIONS:
                break
        if len(rows) >= OPTIMIZER_MAX_COMBINATIONS:
            break
    rows.sort(key=lambda row: row["score_raw"], reverse=True)
    valid_rows = [row for row in rows if row["is_valid"]]
    visible_rows = valid_rows if valid_only else rows
    for index, row in enumerate(visible_rows):
        row["is_best"] = index == 0
        row["score_class"] = "positive" if row["score_raw"] > 0 else ("negative" if row["score_raw"] < 0 else "neutral")
    return {
        "rows": visible_rows[:12],
        "total_count_label": str(total_candidates),
        "evaluated_count_label": str(len(rows)),
        "valid_count_label": str(len(valid_rows)),
        "is_limited": total_candidates > len(rows),
        "valid_only": valid_only,
        "filter_label": "Alleen geldige kandidaten" if valid_only else "Alle kandidaten",
        "preset_label": f"{len(strike_percents)} strikes · {len(dtes)} DTE's · {len(roll_days_options)} rollritmes",
        "fast_header_label": _crash_label(slow_bear_move_percent, crash_day),
        "score_label": f"60% {_crash_label(slow_bear_move_percent, crash_day)} · 40% -40% / {crash_day}d · premiedruk · bleed-, delta- en roll-DTE controle",
    }


def _strategy_heatmap(
    *,
    today: date,
    spot: Decimal,
    strike_percent: Decimal,
    dtes: tuple[int, ...],
    implied_volatility: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    crash_day: int,
    slow_bear_move_percent: Decimal,
    slow_bear_months: int,
    roll_mode: str,
    roll_days: int,
    roll_dte: int,
    delta_min: Decimal,
    delta_max: Decimal,
) -> dict:
    columns = [{"value": dte, "label": f"{dte} DTE"} for dte in dtes]
    rows = []
    best_cell: dict | None = None
    dte_contexts = {}
    strike = _round_to_increment(spot * (Decimal("1") - strike_percent / Decimal("100")), Decimal("5"))
    for dte in dtes:
        cycles, total_planned_premium = _roll_cycles(
            today=today,
            spot=spot,
            strike=strike,
            dte=dte,
            roll_dte=min(roll_dte, dte),
            implied_volatility=implied_volatility,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
            portfolio_value=portfolio_value,
            monthly_budget_percent=monthly_budget_percent,
            roll_mode=roll_mode,
            roll_days=roll_days,
        )
        delta = Decimal(
            str(
                black_scholes_put_delta(
                    OptionInputs(
                        spot=float(spot),
                        strike=float(strike),
                        dte=dte,
                        implied_volatility=float(implied_volatility / Decimal("100")),
                        risk_free_rate=float(risk_free_rate / Decimal("100")),
                        dividend_yield=float(dividend_yield / Decimal("100")),
                    )
                )
            )
        )
        dte_contexts[dte] = {
            "cycles": cycles,
            "total_planned_premium": total_planned_premium,
            "bleed_control": _slow_bear_scenario(
                cycles=cycles,
                spot=spot,
                strike=strike,
                dte=dte,
                implied_volatility=implied_volatility,
                stress_implied_volatility=stress_implied_volatility,
                stress_iv_step=stress_iv_step,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
                portfolio_value=portfolio_value,
                monthly_budget_percent=monthly_budget_percent,
                final_move=-slow_bear_move_percent,
                final_months=slow_bear_months,
            ),
            "delta": delta,
            "delta_quality": _delta_quality(delta, min_delta=delta_min, max_delta=delta_max),
            "roll_quality": _roll_remaining_quality(_heatmap_remaining_dte(dte=dte, roll_mode=roll_mode, roll_days=roll_days, roll_dte=roll_dte)),
        }
    for drawdown in HEATMAP_DRAWDOWNS:
        cells = []
        for dte in dtes:
            context = dte_contexts[dte]
            scenario = _roll_scenario(
                label=f"-{_number(drawdown)}% na {crash_day} dagen",
                move=-drawdown,
                day=crash_day,
                cycles=context["cycles"],
                spot=spot,
                strike=strike,
                dte=dte,
                stress_implied_volatility=stress_implied_volatility,
                stress_iv_step=stress_iv_step,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
                portfolio_value=portfolio_value,
            )
            premium_drag = context["total_planned_premium"] / portfolio_value * Decimal("100") if portfolio_value > 0 else Decimal()
            bleed_penalty = (
                abs(min(context["bleed_control"]["net_raw"], Decimal())) / portfolio_value * Decimal("100") * Decimal("3")
                if portfolio_value > 0
                else Decimal()
            )
            score = (
                _clamp_decimal(scenario["coverage_raw"], Decimal("-80"), Decimal("160"))
                - premium_drag * Decimal("2")
                - bleed_penalty
                - context["delta_quality"]["penalty"]
                - context["roll_quality"]["penalty"]
            )
            cell = {
                "dte": dte,
                "drawdown_label": f"-{_number(drawdown)}%",
                "coverage_label": _percent(scenario["coverage_raw"]),
                "net_label": _compact_money(scenario["net_raw"], signed=True),
                "premium_label": _compact_money(context["total_planned_premium"]),
                "score_label": _percent(score),
                "score_raw": score,
                "color": _heatmap_color(score),
                "title": f"-{_number(drawdown)}% / {crash_day}d · {dte} DTE · netto {_money(scenario['net_raw'], signed=True)} · premie {_money(context['total_planned_premium'])} · bleed {context['bleed_control']['net_label']}",
                "is_valid": context["delta_quality"]["class"] == "positive" and context["roll_quality"]["class"] == "positive",
            }
            if best_cell is None or cell["score_raw"] > best_cell["score_raw"]:
                best_cell = cell
            cells.append(cell)
        rows.append({"label": f"-{_number(drawdown)}%", "cells": cells})
    if best_cell:
        best_cell["is_best"] = True
    return {
        "columns": columns,
        "rows": rows,
        "drawdown_count_label": str(len(rows)),
        "dte_count_label": str(len(columns)),
        "context_label": f"{_number(strike_percent)}% OTM · {_roll_cycle_label(roll_mode, roll_days)} · {_crash_label(Decimal('5'), crash_day)} tot {_crash_label(Decimal('50'), crash_day)}",
        "assumptions": [
            {
                "label": "Crashscenario",
                "value": f"-5% tot -50% / {crash_day}d",
                "detail": f"Stress-IV {_number(stress_implied_volatility)}%, +{_number(stress_iv_step)} pt per 10% daling",
            },
            {
                "label": "Carry",
                "value": f"{_number(monthly_budget_percent)}% p/m",
                "detail": "Jaarpremie uit geplande roll-cycli verlaagt de score",
            },
            {
                "label": "Bleed-controle",
                "value": f"-{_number(slow_bear_move_percent)}% in {slow_bear_months} mnd",
                "detail": "Negatieve slow-bear uitkomst telt mee als penalty",
            },
            {
                "label": "Kwaliteit",
                "value": f"Delta {_delta(delta_min)} tot {_delta(delta_max)}",
                "detail": f"Roll-DTE minimaal {OPTIMIZER_MIN_REMAINING_DTE} DTE",
            },
        ],
        "legend": [
            {"label": "Carry zwaar", "color": _heatmap_color(Decimal("-40"))},
            {"label": "Compromis", "color": _heatmap_color(Decimal("35"))},
            {"label": "Sterk", "color": _heatmap_color(Decimal("110"))},
        ],
    }


def _heatmap_remaining_dte(*, dte: int, roll_mode: str, roll_days: int, roll_dte: int) -> int:
    if roll_mode == "dte":
        return min(roll_dte, dte)
    return max(0, dte - roll_days)


def _heatmap_color(score: Decimal) -> str:
    normalized = float((_clamp_decimal(score, Decimal("-60"), Decimal("140")) + Decimal("60")) / Decimal("200"))
    stops = (
        (0.0, (186, 82, 82)),
        (0.48, (245, 216, 117)),
        (1.0, (72, 150, 103)),
    )
    if normalized <= stops[1][0]:
        left, right = stops[0], stops[1]
    else:
        left, right = stops[1], stops[2]
    span = right[0] - left[0]
    weight = 0 if span == 0 else (normalized - left[0]) / span
    rgb = tuple(round(left[1][index] + (right[1][index] - left[1][index]) * weight) for index in range(3))
    return f"rgb({rgb[0]}, {rgb[1]}, {rgb[2]})"


def _target_crash_recommendation(
    *,
    today: date,
    spot: Decimal,
    strike_percents: tuple[Decimal, ...],
    dtes: tuple[int, ...],
    roll_days_options: tuple[int, ...],
    implied_volatility: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    crash_day: int,
    delta_min: Decimal,
    delta_max: Decimal,
) -> dict:
    annual_budget = portfolio_value * monthly_budget_percent / Decimal("100") * Decimal("12")
    rows = []
    total_candidates = len(strike_percents) * len(dtes) * len(roll_days_options)
    for strike_percent in strike_percents:
        strike = _round_to_increment(spot * (Decimal("1") - strike_percent / Decimal("100")), Decimal("5"))
        for dte in dtes:
            delta = Decimal(
                str(
                    black_scholes_put_delta(
                        OptionInputs(
                            spot=float(spot),
                            strike=float(strike),
                            dte=dte,
                            implied_volatility=float(implied_volatility / Decimal("100")),
                            risk_free_rate=float(risk_free_rate / Decimal("100")),
                            dividend_yield=float(dividend_yield / Decimal("100")),
                        )
                    )
                )
            )
            delta_quality = _delta_quality(delta, min_delta=delta_min, max_delta=delta_max)
            for roll_days in roll_days_options:
                remaining_dte = max(0, dte - roll_days)
                roll_quality = _roll_remaining_quality(remaining_dte)
                cycles, total_planned_premium = _roll_cycles(
                    today=today,
                    spot=spot,
                    strike=strike,
                    dte=dte,
                    roll_dte=min(DEFAULT_ROLL_DTE, dte),
                    implied_volatility=implied_volatility,
                    risk_free_rate=risk_free_rate,
                    dividend_yield=dividend_yield,
                    portfolio_value=portfolio_value,
                    monthly_budget_percent=monthly_budget_percent,
                    roll_mode="days",
                    roll_days=roll_days,
                )
                scenarios = [
                    _roll_scenario(
                        label=f"-{_number(drawdown)}% na {crash_day} dagen",
                        move=-drawdown,
                        day=crash_day,
                        cycles=cycles,
                        spot=spot,
                        strike=strike,
                        dte=dte,
                        stress_implied_volatility=stress_implied_volatility,
                        stress_iv_step=stress_iv_step,
                        risk_free_rate=risk_free_rate,
                        dividend_yield=dividend_yield,
                        portfolio_value=portfolio_value,
                    )
                    for drawdown in TARGET_CRASH_DRAWDOWNS
                ]
                average_net = sum((scenario["net_raw"] for scenario in scenarios), Decimal()) / Decimal(len(scenarios))
                average_coverage = sum((scenario["coverage_raw"] for scenario in scenarios), Decimal()) / Decimal(len(scenarios))
                budget_overrun = max(total_planned_premium - annual_budget, Decimal())
                budget_penalty = budget_overrun / portfolio_value * Decimal("100") * Decimal("4") if portfolio_value > 0 else Decimal()
                quality_penalty = delta_quality["penalty"] + roll_quality["penalty"] + budget_penalty
                score = average_net / portfolio_value * Decimal("100") - quality_penalty if portfolio_value > 0 else Decimal()
                first_cycle = cycles[0] if cycles else {}
                rows.append(
                    {
                        "strategy_label": f"{_number(_strike_percent(spot, strike))}% OTM · {dte} DTE · {roll_days}d",
                        "strike_label": _xsp(strike),
                        "delta_label": _delta(delta),
                        "delta_check_label": delta_quality["label"],
                        "delta_check_class": delta_quality["class"],
                        "roll_check_label": roll_quality["label"],
                        "roll_check_class": roll_quality["class"],
                        "remaining_dte_label": f"{remaining_dte} DTE",
                        "is_valid": delta_quality["class"] == "positive" and roll_quality["class"] == "positive" and total_planned_premium <= annual_budget,
                        "first_premium_label": first_cycle.get("premium_label", "—"),
                        "contracts_label": first_cycle.get("contracts_label", "0"),
                        "planned_premium_label": _money(total_planned_premium),
                        "budget_used_label": f"{(total_planned_premium / annual_budget * Decimal('100') if annual_budget > 0 else Decimal()).quantize(Decimal('1'), rounding=ROUND_HALF_UP)}%",
                        "down_25_net_label": scenarios[0]["net_label"],
                        "down_25_coverage_label": scenarios[0]["coverage_label"],
                        "down_30_net_label": scenarios[1]["net_label"],
                        "down_30_coverage_label": scenarios[1]["coverage_label"],
                        "average_net_label": _money(average_net, signed=True),
                        "average_coverage_label": _percent(average_coverage),
                        "score_raw": score,
                        "score_label": _percent(score),
                    }
                )
    rows.sort(key=lambda row: row["score_raw"], reverse=True)
    valid_rows = [row for row in rows if row["is_valid"]]
    visible_rows = valid_rows if valid_rows else rows
    for index, row in enumerate(visible_rows):
        row["is_best"] = index == 0
        row["score_class"] = "positive" if row["score_raw"] > 0 else ("negative" if row["score_raw"] < 0 else "neutral")
    best = visible_rows[0] if visible_rows else {}
    return {
        "best": best,
        "rows": visible_rows[:5],
        "target_label": f"-25% tot -30% / {crash_day}d",
        "down_25_label": f"-25% / {crash_day}d",
        "down_30_label": f"-30% / {crash_day}d",
        "annual_budget_label": _money(annual_budget),
        "total_count_label": str(total_candidates),
        "valid_count_label": str(len(valid_rows)),
        "has_valid": bool(valid_rows),
        "score_label": "Gemiddelde netto hedgewaarde bij -25% en -30%, na jaarpremie en kwaliteitsfilters",
    }


def _option_chain_import(
    *,
    text: str,
    source_name: str,
    today: date,
    spot: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    crash_day: int,
    roll_days: int,
    delta_min: Decimal,
    delta_max: Decimal,
    score_mode: str,
    score_weights: dict[str, Decimal],
) -> dict:
    contracts = _parse_option_chain_text(text, today=today, source_name=source_name)
    rows = []
    heatmap_rows = []
    map_candidates = []
    best_cells_by_drawdown: dict[Decimal, dict] = {}
    for contract in contracts:
        mid = contract["mid"]
        if mid <= 0 or contract["dte"] <= 0:
            continue
        implied_volatility = contract.get("iv") or _implied_volatility_from_put_mid(
            spot=spot,
            strike=contract["strike"],
            dte=contract["dte"],
            mid=mid,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
        )
        delta = contract.get("delta")
        if delta is None:
            delta = Decimal(
                str(
                    black_scholes_put_delta(
                        OptionInputs(
                            spot=float(spot),
                            strike=float(contract["strike"]),
                            dte=contract["dte"],
                            implied_volatility=float(implied_volatility / Decimal("100")),
                            risk_free_rate=float(risk_free_rate / Decimal("100")),
                            dividend_yield=float(dividend_yield / Decimal("100")),
                        )
                    )
                )
            )
        delta_quality = _delta_quality(delta, min_delta=delta_min, max_delta=delta_max)
        spread = contract["ask"] - contract["bid"]
        spread_percent = spread / mid * Decimal("100") if mid > 0 else Decimal()
        spread_quality = _spread_quality(spread_percent)
        if contract.get("price_source") == BARCHART_MODEL_PRICE_LABEL:
            spread_quality = {"label": "Modelprijs", "class": "warning", "penalty": OPTION_CHAIN_WARNING_SPREAD_PENALTY}
        cycle_days = max(1, min(roll_days, contract["dte"]))
        sizing = _hedge_sizing(
            portfolio_value=portfolio_value,
            monthly_budget_percent=monthly_budget_percent,
            contract_premium=mid * CONTRACT_MULTIPLIER,
            cycle_days=cycle_days,
        )
        scenario_by_drawdown = {
            drawdown: _option_chain_drawdown_scenario(
                drawdown=drawdown,
                spot=spot,
                strike=contract["strike"],
                dte=contract["dte"],
                crash_day=crash_day,
                stress_implied_volatility=stress_implied_volatility,
                stress_iv_step=stress_iv_step,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
                portfolio_value=portfolio_value,
                sizing=sizing,
            )
            for drawdown in sorted(set(OPTION_CHAIN_HEATMAP_DRAWDOWNS + OPTION_CHAIN_RESULT_MAP_DRAWDOWNS))
        }
        scenarios = [scenario_by_drawdown[drawdown] for drawdown in TARGET_CRASH_DRAWDOWNS]
        average_net = sum((scenario["net"] for scenario in scenarios), Decimal()) / Decimal(len(scenarios))
        average_coverage = sum((scenario["coverage"] for scenario in scenarios), Decimal()) / Decimal(len(scenarios))
        capital_efficiency = average_net / sizing["total_premium"] * Decimal("10") if sizing["total_premium"] > 0 else Decimal("-100")
        premium_drag = sizing["total_premium"] / portfolio_value * Decimal("100") if portfolio_value > 0 else Decimal()
        quality_penalty = Decimal()
        if delta_quality["class"] != "positive":
            quality_penalty += delta_quality["penalty"]
        if spread_quality["class"] == "negative":
            quality_penalty += OPTION_CHAIN_NEGATIVE_SPREAD_PENALTY
        elif spread_quality["class"] == "warning":
            quality_penalty += OPTION_CHAIN_WARNING_SPREAD_PENALTY
        score = _option_chain_score(
            coverage=average_coverage,
            net=average_net,
            sizing=sizing,
            premium_drag=premium_drag,
            quality_penalty=quality_penalty,
            score_mode=score_mode,
            score_weights=score_weights,
        )
        heatmap_cells = []
        for drawdown in OPTION_CHAIN_HEATMAP_DRAWDOWNS:
            scenario = scenario_by_drawdown[drawdown]
            cell_score = _option_chain_score(
                coverage=scenario["coverage"],
                net=scenario["net"],
                sizing=sizing,
                premium_drag=premium_drag,
                quality_penalty=quality_penalty,
                score_mode=score_mode,
                score_weights=score_weights,
            )
            cell = {
                "drawdown_label": f"-{_number(drawdown)}%",
                "net_label": _compact_money(scenario["net"], signed=True),
                "coverage_label": _percent(scenario["coverage"]),
                "score_raw": cell_score,
                "color": _heatmap_color(cell_score),
                "is_valid": sizing["contract_count"] > 0,
                "title": f"{contract['series_label']} · -{_number(drawdown)}% · netto {_whole_money(scenario['net'], signed=True)} · {_percent(scenario['coverage'])} dekking · {sizing['contract_count']} contracten",
            }
            if cell["is_valid"] and (
                drawdown not in best_cells_by_drawdown
                or cell["score_raw"] > best_cells_by_drawdown[drawdown]["score_raw"]
            ):
                best_cells_by_drawdown[drawdown] = cell
            heatmap_cells.append(cell)
        row = {
            "series_label": contract["series_label"],
            "strike_label": _xsp(contract["strike"]),
            "expiry_label": contract["expiry"].strftime("%d-%m-%Y"),
            "dte_label": f"{contract['dte']} DTE",
            "bid_label": _money(contract["bid"]),
            "ask_label": _money(contract["ask"]),
            "mid_label": _money(mid),
            "price_source_label": contract.get("price_source", "Bid/ask mid"),
            "last_label": _money(contract["last"]) if contract["last"] is not None else "—",
            "spread_label": f"{_number(spread_percent.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))}%",
            "spread_check_label": spread_quality["label"],
            "spread_check_class": spread_quality["class"],
            "iv_label": f"IV {_number(implied_volatility.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))}%",
            "delta_label": _delta(delta),
            "greeks_label": _chain_greeks_label(contract),
            "delta_check_label": delta_quality["label"],
            "delta_check_class": delta_quality["class"],
            "contracts_label": str(sizing["contract_count"]),
            "total_premium_label": _money(sizing["total_premium"]),
            "down_25_net_label": _whole_money(scenarios[0]["net"], signed=True),
            "down_25_coverage_label": _percent(scenarios[0]["coverage"]),
            "down_30_net_label": _whole_money(scenarios[1]["net"], signed=True),
            "down_30_coverage_label": _percent(scenarios[1]["coverage"]),
            "average_net_label": _whole_money(average_net, signed=True),
            "average_coverage_label": _percent(average_coverage),
            "efficiency_label": f"{_number(capital_efficiency.quantize(Decimal('1'), rounding=ROUND_HALF_UP))}x",
            "score_raw": score,
            "score_label": _percent(score),
            "is_valid": sizing["contract_count"] > 0,
        }
        rows.append(row)
        heatmap_rows.append(
            {
                "series_label": contract["series_label"],
                "meta_label": f"{contract['dte']} DTE · mid {_money(mid)} · {sizing['contract_count']} contracten · delta {_delta(delta)}",
                "greeks_label": _chain_greeks_label(contract),
                "quality_label": f"{spread_quality['label']} · {delta_quality['label']}",
                "quality_class": _option_chain_quality_class(delta_quality, spread_quality),
                "cells": heatmap_cells,
            }
        )
        purchase_dte_bucket = _nearest_purchase_dte_bucket(contract["dte"])
        remaining_dte_at_crash = max(0, contract["dte"] - crash_day)
        for drawdown in OPTION_CHAIN_RESULT_MAP_DRAWDOWNS:
            scenario = _option_chain_drawdown_scenario(
                drawdown=drawdown,
                spot=spot,
                strike=contract["strike"],
                dte=contract["dte"],
                crash_day=crash_day,
                remaining_dte=remaining_dte_at_crash,
                stress_implied_volatility=stress_implied_volatility,
                stress_iv_step=stress_iv_step,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
                portfolio_value=portfolio_value,
                sizing=sizing,
            )
            cell_score = _option_chain_cell_score(
                scenario=scenario,
                sizing=sizing,
                premium_drag=premium_drag,
                quality_penalty=quality_penalty,
                score_mode=score_mode,
                score_weights=score_weights,
            )
            explanation = _option_chain_win_explanation(
                scenario=scenario,
                sizing=sizing,
                contract=contract,
                delta_quality=delta_quality,
                spread_quality=spread_quality,
                remaining_dte=remaining_dte_at_crash,
                score_mode=score_mode,
                premium_drag=premium_drag,
                quality_penalty=quality_penalty,
            )
            map_candidates.append(
                {
                    "drawdown": drawdown,
                    "dte_bucket": purchase_dte_bucket,
                    "series_label": contract["series_label"],
                    "strike_label": _xsp(contract["strike"]),
                    "expiry_label": contract["expiry"].strftime("%d%b").upper(),
                    "dte_label": f"{contract['dte']} DTE",
                    "mid_label": _money(mid),
                    "contracts_label": f"{sizing['contract_count']}x",
                    "contract_count_label": f"{sizing['contract_count']} contracten",
                    "net_label": _compact_money(scenario["net"], signed=True),
                    "coverage_label": _percent(scenario["coverage"]),
                    "premium_label": _money(sizing["total_premium"]),
                    "score_label": _percent(cell_score),
                    "remaining_dte_label": f"{remaining_dte_at_crash} DTE over",
                    "efficiency_label": explanation["efficiency_label"],
                    "primary_reason": explanation["primary_reason"],
                    "reason_labels": explanation["reason_labels"],
                    "score_raw": cell_score,
                    "color": _heatmap_color(cell_score),
                    "is_valid": sizing["contract_count"] > 0,
                    "title": f"{contract['series_label']} · -{_number(drawdown)}% · {contract['dte']} DTE bij aankoop · crash na {crash_day}d · {remaining_dte_at_crash} DTE over · {sizing['contract_count']} contracten · mid {_money(mid)} · netto {_whole_money(scenario['net'], signed=True)} · {_percent(scenario['coverage'])} dekking · reden: {explanation['primary_reason']}",
                }
            )
    rows.sort(key=lambda item: item["score_raw"], reverse=True)
    valid_rows = [row for row in rows if row["is_valid"]]
    visible_rows = valid_rows if valid_rows else rows
    for index, row in enumerate(visible_rows):
        row["is_best"] = index == 0
        row["score_class"] = "positive" if row["score_raw"] > 0 else ("negative" if row["score_raw"] < 0 else "neutral")
    for row in heatmap_rows:
        for index, cell in enumerate(row["cells"]):
            drawdown = OPTION_CHAIN_HEATMAP_DRAWDOWNS[index]
            cell["is_best"] = best_cells_by_drawdown.get(drawdown) is cell
    option_map = _option_chain_result_map(map_candidates)
    return {
        "raw_text": text,
        "contracts": contracts,
        "rows": visible_rows[:8],
        "best": visible_rows[0] if visible_rows else {},
        "heatmap": {
            "columns": [{"value": drawdown, "label": f"-{_number(drawdown)}%"} for drawdown in OPTION_CHAIN_HEATMAP_DRAWDOWNS],
            "rows": heatmap_rows,
            "has_rows": bool(heatmap_rows),
        },
        "map": option_map,
        "parsed_count_label": str(len(contracts)),
        "ranked_count_label": str(len(rows)),
        "valid_count_label": str(len(valid_rows)),
        "has_input": bool(text.strip()),
        "has_rows": bool(visible_rows),
        "target_label": f"-25% tot -30% / {crash_day}d",
        "interpreted_rows": [_interpreted_chain_row(contract) for contract in contracts],
        "note": f"DEGIRO-regels gebruiken mid = (bied + laat) / 2. Barchart CSV-regels gebruiken Theor. als modelprijs en nemen IV/delta direct over. Scoredoel: {CHAIN_SCORE_MODES[score_mode]['label']}. Delta-band en spreadkwaliteit geven scorestraf, maar sluiten contracten niet hard uit zolang ze binnen budget passen.",
    }


def _option_chain_drawdown_scenario(
    *,
    drawdown: Decimal,
    spot: Decimal,
    strike: Decimal,
    dte: int,
    crash_day: int,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    sizing: dict,
    remaining_dte: int | None = None,
) -> dict:
    scenario_spot = spot * (Decimal("1") - drawdown / Decimal("100"))
    scenario_iv = _scenario_iv(
        -drawdown,
        base_iv=stress_implied_volatility,
        stress_iv=stress_implied_volatility,
        stress_iv_step=stress_iv_step,
    )
    if remaining_dte is None:
        remaining_dte = max(0, dte - crash_day)
    else:
        remaining_dte = _clamp_int(remaining_dte, 0, dte)
    scenario_price = Decimal(
        str(
            black_scholes_put_price(
                OptionInputs(
                    spot=float(scenario_spot),
                    strike=float(strike),
                    dte=remaining_dte,
                    implied_volatility=float(scenario_iv / Decimal("100")),
                    risk_free_rate=float(risk_free_rate / Decimal("100")),
                    dividend_yield=float(dividend_yield / Decimal("100")),
                )
            )
        )
    )
    hedge_value = scenario_price * CONTRACT_MULTIPLIER * sizing["contract_count"]
    net = hedge_value - sizing["total_premium"]
    portfolio_loss = portfolio_value * drawdown / Decimal("100")
    coverage = net / portfolio_loss * Decimal("100") if portfolio_loss > 0 else Decimal()
    return {"net": net, "coverage": coverage}


def _option_chain_cell_score(
    *,
    scenario: dict,
    sizing: dict,
    premium_drag: Decimal,
    quality_penalty: Decimal,
    score_mode: str,
    score_weights: dict[str, Decimal],
) -> Decimal:
    return _option_chain_score(
        coverage=scenario["coverage"],
        net=scenario["net"],
        sizing=sizing,
        premium_drag=premium_drag,
        quality_penalty=quality_penalty,
        score_mode=score_mode,
        score_weights=score_weights,
    )


def _option_chain_score(
    *,
    coverage: Decimal,
    net: Decimal,
    sizing: dict,
    premium_drag: Decimal,
    quality_penalty: Decimal,
    score_mode: str,
    score_weights: dict[str, Decimal],
) -> Decimal:
    cell_efficiency = net / sizing["total_premium"] * Decimal("10") if sizing["total_premium"] > 0 else Decimal("-100")
    if score_mode == "payout":
        return (
            _clamp_decimal(coverage, Decimal("-50"), Decimal("550"))
            + _clamp_decimal(net / Decimal("1000"), Decimal("-50"), Decimal("250"))
            - premium_drag
            - quality_penalty * Decimal("0.4")
        )
    if score_mode == "convexity":
        return (
            _clamp_decimal(coverage, Decimal("-50"), Decimal("350"))
            + _clamp_decimal(cell_efficiency, Decimal("-50"), Decimal("300"))
            - premium_drag
            - quality_penalty * Decimal("0.5")
        )
    if score_mode == "custom":
        return (
            _clamp_decimal(coverage, Decimal("-50"), Decimal("550")) * score_weights["coverage"]
            + _clamp_decimal(net / Decimal("1000"), Decimal("-50"), Decimal("250")) * score_weights["payout"]
            + _clamp_decimal(cell_efficiency, Decimal("-50"), Decimal("300")) * score_weights["efficiency"]
            - max(coverage - Decimal("120"), Decimal()) * score_weights["overhedge"]
            - premium_drag
            - quality_penalty * score_weights["quality"]
        )
    return (
        _clamp_decimal(coverage, Decimal("-50"), Decimal("120"))
        + _clamp_decimal(cell_efficiency, Decimal("-25"), Decimal("60"))
        - max(coverage - Decimal("120"), Decimal()) * Decimal("0.35")
        - premium_drag * Decimal("2")
        - quality_penalty
    )


def _nearest_purchase_dte_bucket(dte: int) -> int:
    return min(
        OPTION_CHAIN_RESULT_MAP_PURCHASE_DTE_BUCKETS,
        key=lambda bucket: (abs(bucket - dte), bucket),
    )


def _option_chain_win_explanation(
    *,
    scenario: dict,
    sizing: dict,
    contract: dict,
    delta_quality: dict,
    spread_quality: dict,
    remaining_dte: int,
    score_mode: str,
    premium_drag: Decimal,
    quality_penalty: Decimal,
) -> dict:
    premium = sizing["total_premium"]
    efficiency = scenario["net"] / premium if premium > 0 else Decimal()
    reasons = []

    if scenario["coverage"] >= OPTION_CHAIN_HIGH_COVERAGE_THRESHOLD:
        reasons.append("hoge dekking")
    elif scenario["coverage"] >= OPTION_CHAIN_USABLE_COVERAGE_THRESHOLD:
        reasons.append("bruikbare dekking")
    else:
        reasons.append("laagste scorestraf in dit vak")

    if efficiency >= OPTION_CHAIN_STRONG_EFFICIENCY_THRESHOLD:
        reasons.append("sterk per premiedollar")
    elif efficiency >= OPTION_CHAIN_USABLE_EFFICIENCY_THRESHOLD:
        reasons.append("goede premie-efficiëntie")

    if remaining_dte >= OPTION_CHAIN_MIN_HEALTHY_REMAINING_DTE:
        reasons.append("genoeg DTE na crash")
    elif remaining_dte > 0:
        reasons.append("weinig DTE over")
    else:
        reasons.append("loopt af rond crashmoment")

    if delta_quality["class"] == "positive":
        reasons.append("delta binnen band")
    elif delta_quality["class"] == "negative":
        reasons.append("delta buiten band")

    if spread_quality["class"] == "positive":
        reasons.append("spread ok")
    elif spread_quality["class"] == "warning":
        reasons.append(spread_quality["label"].lower())

    if contract.get("vega") is not None and contract["vega"] > OPTION_CHAIN_HIGH_VEGA_THRESHOLD:
        reasons.append("veel vega")
    if contract.get("theta") is not None and abs(contract["theta"]) <= OPTION_CHAIN_LOW_THETA_THRESHOLD:
        reasons.append("lage theta")

    if score_mode == "payout":
        primary = "hoogste netto payout"
    elif score_mode == "convexity":
        primary = "beste convexiteit per premie"
    elif score_mode == "custom":
        primary = "beste custom score"
    elif scenario["coverage"] > OPTION_CHAIN_OVERHEDGE_REASON_THRESHOLD:
        primary = "veel dekking, ondanks overhedge-straf"
    else:
        primary = reasons[0]

    return {
        "primary_reason": primary,
        "reason_labels": reasons[:OPTION_CHAIN_REASON_LIMIT],
        "efficiency_label": f"{_number(efficiency.quantize(Decimal('1'), rounding=ROUND_HALF_UP))}x premie",
        "premium_drag_label": f"{_number(premium_drag.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))}% budgetdrag",
        "quality_penalty_label": f"{_number(quality_penalty.quantize(Decimal('1'), rounding=ROUND_HALF_UP))} strafpunten",
    }


def _option_chain_result_map(candidates: list[dict]) -> dict:
    best_by_cell: dict[tuple[Decimal, int], dict] = {}
    valid_count = 0
    for candidate in candidates:
        if candidate["is_valid"]:
            valid_count += 1
        key = (candidate["drawdown"], candidate["dte_bucket"])
        current = best_by_cell.get(key)
        if current is None or candidate["score_raw"] > current["score_raw"]:
            best_by_cell[key] = candidate

    rows = []
    for drawdown in OPTION_CHAIN_RESULT_MAP_DRAWDOWNS:
        cells = []
        for bucket in OPTION_CHAIN_RESULT_MAP_PURCHASE_DTE_BUCKETS:
            candidate = best_by_cell.get((drawdown, bucket))
            if candidate:
                cells.append(
                    {
                        "is_empty": False,
                        "is_valid": candidate["is_valid"],
                        "color": candidate["color"],
                        "series_label": candidate["series_label"],
                        "strike_label": candidate["strike_label"],
                        "expiry_label": candidate["expiry_label"],
                        "contracts_label": candidate["contracts_label"],
                        "contract_count_label": candidate["contract_count_label"],
                        "mid_label": candidate["mid_label"],
                        "net_label": candidate["net_label"],
                        "coverage_label": candidate["coverage_label"],
                        "premium_label": candidate["premium_label"],
                        "score_label": candidate["score_label"],
                        "remaining_dte_label": candidate["remaining_dte_label"],
                        "efficiency_label": candidate["efficiency_label"],
                        "primary_reason": candidate["primary_reason"],
                        "reason_labels": candidate["reason_labels"],
                        "title": candidate["title"],
                    }
                )
            else:
                cells.append({"is_empty": True})
        rows.append(
            {
                "label": f"-{_number(drawdown)}%",
                "cells": cells,
            }
        )

    highlights = []
    for drawdown in TARGET_CRASH_DRAWDOWNS:
        candidates_for_drawdown = [
            candidate
            for candidate in candidates
            if candidate["drawdown"] == drawdown and candidate["is_valid"]
        ]
        if not candidates_for_drawdown:
            continue
        candidate = max(candidates_for_drawdown, key=lambda item: item["score_raw"])
        highlights.append(
            {
                "drawdown_label": f"-{_number(drawdown)}%",
                "series_label": candidate["series_label"],
                "strike_label": candidate["strike_label"],
                "expiry_label": candidate["expiry_label"],
                "dte_label": candidate["dte_label"],
                "contract_count_label": candidate["contract_count_label"],
                "net_label": candidate["net_label"],
                "coverage_label": candidate["coverage_label"],
                "premium_label": candidate["premium_label"],
                "score_label": candidate["score_label"],
                "remaining_dte_label": candidate["remaining_dte_label"],
                "efficiency_label": candidate["efficiency_label"],
                "primary_reason": candidate["primary_reason"],
                "reason_labels": candidate["reason_labels"],
            }
        )

    return {
        "has_points": bool(candidates),
        "columns": [{"label": f"{bucket} DTE"} for bucket in OPTION_CHAIN_RESULT_MAP_PURCHASE_DTE_BUCKETS],
        "rows": rows,
        "highlights": highlights,
        "has_highlights": bool(highlights),
        "summary_label": f"{len(candidates)} scenario-kandidaten · {valid_count} geldig",
        "x_axis_label": "DTE bij aankoop",
        "y_axis_label": "Drawdown",
    }


def _option_chain_quality_class(delta_quality: dict, spread_quality: dict) -> str:
    if delta_quality["class"] == "positive" and spread_quality["class"] == "positive":
        return "positive"
    if spread_quality["class"] == "negative" or delta_quality["class"] == "negative":
        return "negative"
    return "warning"


def _interpreted_chain_row(contract: dict) -> dict:
    return {
        "series_label": contract["series_label"],
        "expiry_label": contract["expiry"].strftime("%d-%m-%Y"),
        "dte_label": f"{contract['dte']} DTE",
        "last_label": _money(contract["last"]) if contract["last"] is not None else "—",
        "bid_label": _money(contract["bid"]),
        "ask_label": _money(contract["ask"]),
        "mid_label": _money(contract["mid"]),
        "source_label": contract.get("price_source", "Bid/ask mid"),
    }


def _chain_greeks_label(contract: dict) -> str:
    greeks = []
    if contract.get("theta") is not None:
        greeks.append(f"theta {_greek_number(contract['theta'])}")
    if contract.get("vega") is not None:
        greeks.append(f"vega {_greek_number(contract['vega'])}")
    if contract.get("gamma") is not None:
        greeks.append(f"gamma {_greek_number(contract['gamma'])}")
    return " · ".join(greeks) if greeks else "Greeks niet meegeleverd"


def _greek_number(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return format(rounded.normalize(), "f")


def _parse_option_chain_text(text: str, *, today: date, source_name: str = "") -> list[dict]:
    normalized = text.replace("\r", "\n")
    block_contracts = _parse_option_chain_blocks(normalized, today=today, source_name=source_name)
    if block_contracts:
        return block_contracts
    barchart_contracts = _parse_barchart_option_chain_csv(normalized, today=today, source_name=source_name)
    if barchart_contracts:
        return barchart_contracts
    table_contracts = _parse_stacked_option_chain_text(normalized, today=today)
    if table_contracts:
        return table_contracts
    matches = list(_series_matches(normalized))
    contracts = []
    for index, match in enumerate(matches):
        segment_end = matches[index + 1].start() if index + 1 < len(matches) else len(normalized)
        segment = normalized[match.end() : segment_end]
        numbers = [_parse_decimal_token(item) for item in re.findall(r"(?<!\d)(\d+[,.]\d+)(?!\d)", segment)]
        numbers = [item for item in numbers if item is not None]
        if len(numbers) < 2:
            continue
        if len(numbers) >= 3:
            last, bid, ask = numbers[0], numbers[1], numbers[2]
        else:
            last, bid, ask = None, numbers[0], numbers[1]
        contract = _chain_contract_from_match(match, last=last, bid=bid, ask=ask, today=today)
        if contract:
            contracts.append(contract)
    return contracts


def _parse_option_chain_blocks(text: str, *, today: date, source_name: str = "") -> list[dict]:
    blocks: list[tuple[str, str]] = []
    current_name = source_name
    current_lines: list[str] = []
    has_filename_marker = False
    for line in text.splitlines():
        marker = re.match(r"\s*#\s*filename:\s*(.+?)\s*$", line, re.IGNORECASE)
        if marker:
            has_filename_marker = True
            if current_lines:
                blocks.append((current_name, "\n".join(current_lines)))
                current_lines = []
            current_name = marker.group(1).strip()
            continue
        current_lines.append(line)
    if current_lines:
        blocks.append((current_name, "\n".join(current_lines)))
    if not has_filename_marker:
        return []

    contracts = []
    for block_name, block_text in blocks:
        contracts.extend(_parse_barchart_option_chain_csv(block_text, today=today, source_name=block_name))
    return contracts


def _parse_barchart_option_chain_csv(text: str, *, today: date, source_name: str = "") -> list[dict]:
    reader = csv.reader(io.StringIO(text))
    try:
        headers = next(reader)
    except StopIteration:
        return []
    indexes = _csv_header_indexes(headers)
    fallback_expiry = _parse_barchart_expiry_from_filename(source_name)
    if any(key not in indexes for key in BARCHART_REQUIRED_COLUMNS):
        return []
    if "Exp Date" not in indexes and fallback_expiry is None:
        return []
    contracts = []
    for row in reader:
        option_type = _csv_value(row, indexes, "Type").lower()
        if option_type != "put":
            continue
        strike = _parse_decimal_token(_csv_value(row, indexes, "Strike"))
        expiry = _parse_barchart_expiry(_csv_value(row, indexes, "Exp Date")) if "Exp Date" in indexes else fallback_expiry
        theor = _parse_decimal_token(_csv_value(row, indexes, "Theor."))
        if strike is None or expiry is None or theor is None or theor <= 0:
            continue
        latest = _parse_decimal_token(_csv_value(row, indexes, "Latest"))
        iv = _parse_percent_token(_csv_value(row, indexes, "IV"))
        delta = _parse_decimal_token(_csv_value(row, indexes, "Delta"))
        dte = _parse_int_token(_csv_value(row, indexes, "DTE"))
        if dte is None:
            dte = max(0, (expiry - today).days)
        contracts.append(
            {
                "series_label": f"XSP {_number(strike)} {expiry.strftime('%d%b%y').upper()}",
                "strike": strike,
                "expiry": expiry,
                "dte": max(0, dte),
                "last": latest,
                "bid": theor,
                "ask": theor,
                "mid": theor,
                "iv": iv,
                "delta": delta,
                "gamma": _parse_decimal_token(_csv_value(row, indexes, "Gamma")),
                "theta": _parse_decimal_token(_csv_value(row, indexes, "Theta")),
                "vega": _parse_decimal_token(_csv_value(row, indexes, "Vega")),
                "rho": _parse_decimal_token(_csv_value(row, indexes, "Rho")),
                "price_source": BARCHART_MODEL_PRICE_LABEL,
            }
        )
    return contracts


def _csv_header_indexes(headers: list[str]) -> dict[str, int]:
    return {header.strip().lstrip("\ufeff"): index for index, header in enumerate(headers)}


def _csv_value(row: list[str], indexes: dict[str, int], key: str) -> str:
    index = indexes.get(key)
    if index is None or index >= len(row):
        return ""
    return row[index].strip()


def _parse_stacked_option_chain_text(text: str, *, today: date) -> list[dict]:
    header_match = None
    for match in re.finditer(r"^.*$", text, re.MULTILINE):
        line = match.group(0)
        if re.search(r"\bLaatst\b", line, re.IGNORECASE) and re.search(r"\bBied\b", line, re.IGNORECASE) and re.search(r"\bLaat\b", line, re.IGNORECASE):
            header_match = match
            break
    if header_match is None:
        return []
    series = list(_series_matches(text[: header_match.start()]))
    if not series:
        return []
    values: list[Decimal | None] = []
    for line in text[header_match.end() :].splitlines():
        cleaned = line.strip()
        if not cleaned or "vol" in cleaned.lower():
            continue
        if re.fullmatch(r"[—-]+", cleaned):
            values.append(None)
            continue
        if re.fullmatch(r"\d+[,.]\d+", cleaned):
            values.append(_parse_decimal_token(cleaned))
    contracts = []
    for index, match in enumerate(series):
        offset = index * 3
        if offset + 2 >= len(values):
            break
        last, bid, ask = values[offset], values[offset + 1], values[offset + 2]
        contract = _chain_contract_from_match(match, last=last, bid=bid, ask=ask, today=today)
        if contract:
            contracts.append(contract)
    return contracts


def _series_matches(text: str) -> list[re.Match]:
    return list(re.finditer(r"\bXSP\s+(\d+(?:[.,]\d+)?)\s+(\d{1,2})([A-Z]{3})(\d{2,4})\b", text, re.IGNORECASE))


def _chain_contract_from_match(match: re.Match, *, last: Decimal | None, bid: Decimal | None, ask: Decimal | None, today: date) -> dict | None:
    expiry = _parse_chain_expiry(match.group(2), match.group(3), match.group(4))
    if expiry is None:
        return None
    strike = _parse_decimal_token(match.group(1))
    if strike is None or bid is None or ask is None or ask <= 0 or bid < 0 or ask < bid:
        return None
    mid = (bid + ask) / Decimal("2")
    return {
        "series_label": f"XSP {_number(strike)} {match.group(2).zfill(2)}{match.group(3).upper()}{match.group(4)}",
        "strike": strike,
        "expiry": expiry,
        "dte": max(0, (expiry - today).days),
        "last": last,
        "bid": bid,
        "ask": ask,
        "mid": mid,
    }


def _parse_decimal_token(value: str) -> Decimal | None:
    try:
        return Decimal(value.replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None


def _parse_percent_token(value: str) -> Decimal | None:
    if value is None:
        return None
    return _parse_decimal_token(value.strip().rstrip("%"))


def _parse_int_token(value: str) -> int | None:
    try:
        return int(Decimal(value.strip()))
    except (InvalidOperation, AttributeError, ValueError):
        return None


def _parse_barchart_expiry(value: str) -> date | None:
    try:
        month, day, year = value.strip().split("/")
        year_int = int(year)
        if year_int < 100:
            year_int += 2000
        return date(year_int, int(month), int(day))
    except (AttributeError, ValueError):
        return None


def _parse_barchart_expiry_from_filename(value: str) -> date | None:
    match = re.search(r"exp-(\d{4})-(\d{2})-(\d{2})", value or "", re.IGNORECASE)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _parse_chain_expiry(day: str, month: str, year: str) -> date | None:
    months = {
        "JAN": 1,
        "FEB": 2,
        "MAR": 3,
        "APR": 4,
        "MAY": 5,
        "MEI": 5,
        "JUN": 6,
        "JUL": 7,
        "AUG": 8,
        "SEP": 9,
        "OCT": 10,
        "OKT": 10,
        "NOV": 11,
        "DEC": 12,
    }
    month_number = months.get(month.upper())
    if month_number is None:
        return None
    full_year = int(year)
    if full_year < 100:
        full_year += 2000
    try:
        return date(full_year, month_number, int(day))
    except ValueError:
        return None


def _implied_volatility_from_put_mid(
    *,
    spot: Decimal,
    strike: Decimal,
    dte: int,
    mid: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
) -> Decimal:
    low = Decimal("0.01")
    high = Decimal("500")
    for _ in range(80):
        guess = (low + high) / Decimal("2")
        price = Decimal(
            str(
                black_scholes_put_price(
                    OptionInputs(
                        spot=float(spot),
                        strike=float(strike),
                        dte=max(1, dte),
                        implied_volatility=float(guess / Decimal("100")),
                        risk_free_rate=float(risk_free_rate / Decimal("100")),
                        dividend_yield=float(dividend_yield / Decimal("100")),
                    )
                )
            )
        )
        if price < mid:
            low = guess
        else:
            high = guess
    return (low + high) / Decimal("2")


def _spread_quality(spread_percent: Decimal) -> dict:
    if spread_percent <= OPTION_CHAIN_TIGHT_SPREAD_THRESHOLD:
        return {"label": "Strak", "class": "positive"}
    if spread_percent <= OPTION_CHAIN_WIDE_SPREAD_THRESHOLD:
        return {"label": "Breed", "class": "warning"}
    return {"label": "Te breed", "class": "negative"}


def _compact_money(value: Decimal, *, signed: bool = False) -> str:
    sign = "+" if signed and value > 0 else ""
    absolute = abs(value)
    if absolute >= Decimal("1000"):
        compact = (absolute / Decimal("1000")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        suffix = "k"
    else:
        compact = absolute.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        suffix = ""
    prefix = f"{sign}$" if value >= 0 else "-$"
    return f"{prefix}{compact}{suffix}"


def _crash_label(move_percent: Decimal, day: int) -> str:
    return f"-{_number(move_percent)}% / {day}d"


def _find_roll_scenario(scenarios: list[dict], *, move: Decimal, day: int) -> dict | None:
    for scenario in scenarios:
        if scenario.get("move_raw") == move and scenario.get("day_raw") == day:
            return scenario
    return None


def _optimizer_score(
    fast_coverage: Decimal,
    crash_40_coverage: Decimal,
    slow_net: Decimal,
    *,
    total_planned_premium: Decimal,
    portfolio_value: Decimal,
    delta_penalty: Decimal = Decimal(),
    roll_penalty: Decimal = Decimal(),
) -> Decimal:
    fast_score = _clamp_decimal(fast_coverage, Decimal("-100"), Decimal("150"))
    crash_score = _clamp_decimal(crash_40_coverage, Decimal("-100"), Decimal("150"))
    premium_drag = total_planned_premium / portfolio_value * Decimal("100") if portfolio_value > 0 else Decimal()
    bleed_penalty = abs(min(slow_net, Decimal())) / portfolio_value * Decimal("100") * Decimal("3") if portfolio_value > 0 else Decimal()
    return (
        fast_score * Decimal("0.60")
        + crash_score * Decimal("0.40")
        - premium_drag * Decimal("2")
        - bleed_penalty
        - delta_penalty
        - roll_penalty
    )


def _roll_renewal_date(current_date: date, expiry_date: date, *, roll_dte: int, roll_mode: str, roll_days: int) -> date:
    if roll_mode == "days":
        renewal_date = current_date + timedelta(days=roll_days)
        return min(renewal_date, expiry_date - timedelta(days=1))
    return expiry_date - timedelta(days=roll_dte)


def _crash_speed_days(selected_day: int) -> list[int]:
    days = [7, 14, selected_day, 30, 60, 90]
    return sorted(day for day in dict.fromkeys(days) if day > 0)


def _roll_scenario(
    *,
    label: str,
    move: Decimal,
    day: int,
    cycles: list[dict],
    spot: Decimal,
    strike: Decimal,
    dte: int,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
) -> dict:
    start = cycles[0]["buy_date"] if cycles else date.today()
    active_cycles = [
        cycle
        for cycle in cycles
        if 0 <= day - (cycle["buy_date"] - start).days < cycle.get("actual_dte", dte)
    ]
    scenario_spot = (spot * (Decimal("1") + move / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    scenario_iv = _speed_adjusted_scenario_iv(move, day=day, stress_iv=stress_implied_volatility, stress_iv_step=stress_iv_step)
    total_value = Decimal()
    paid_premium = Decimal()
    for cycle in cycles:
        elapsed = day - (cycle["buy_date"] - start).days
        actual_dte = cycle.get("actual_dte", dte)
        if elapsed >= 0:
            paid_premium += cycle["total_premium"]
        if 0 <= elapsed < actual_dte:
            total_value += _value_at(
                spot=scenario_spot,
                strike=strike,
                remaining_dte=max(actual_dte - elapsed, 0),
                implied_volatility=scenario_iv,
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
            ) * CONTRACT_MULTIPLIER * cycle["contracts"]
    net = total_value - paid_premium
    portfolio_loss = portfolio_value * abs(move) / Decimal("100")
    coverage = net / portfolio_loss * Decimal("100") if portfolio_loss > 0 else Decimal()
    return {
        "label": label,
        "move_raw": move,
        "day_raw": day,
        "net_raw": net,
        "coverage_raw": coverage,
        "iv_label": f"IV {_number(scenario_iv)}%",
        "active_hedges_label": str(len(active_cycles)),
        "paid_premium_label": _money(paid_premium),
        "hedge_value_label": _whole_money(total_value),
        "net_label": _whole_money(net, signed=True),
        "coverage_label": _percent(coverage),
        "class": "positive" if net > 0 else ("negative" if net < 0 else "neutral"),
    }


def _slow_bear_scenario(
    *,
    cycles: list[dict],
    spot: Decimal,
    strike: Decimal,
    dte: int,
    implied_volatility: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    final_move: Decimal,
    final_months: int,
) -> dict:
    start = cycles[0]["buy_date"] if cycles else date.today()
    final_day = max(1, final_months * 30)
    final_spot = spot * (Decimal("1") + final_move / Decimal("100"))
    strike_percent = _strike_percent(spot, strike)
    paid_premium = Decimal()
    total_value = Decimal()
    active_count = 0
    for cycle in cycles:
        elapsed_from_start = (cycle["buy_date"] - start).days
        path_fraction = Decimal(min(elapsed_from_start, final_day)) / Decimal(final_day)
        cycle_move = final_move * path_fraction
        cycle_spot = (spot * (Decimal("1") + cycle_move / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cycle_strike = _round_to_increment(cycle_spot * (Decimal("1") - strike_percent / Decimal("100")), Decimal("5"))
        cycle_iv = _scenario_iv(cycle_move, base_iv=implied_volatility, stress_iv=stress_implied_volatility, stress_iv_step=stress_iv_step)
        actual_dte = cycle.get("actual_dte", dte)
        cycle_days = max(1, (cycle["renewal_date"] - cycle["buy_date"]).days)
        premium = Decimal(
            str(
                black_scholes_put_price(
                    OptionInputs(
                        spot=float(cycle_spot),
                        strike=float(cycle_strike),
                        dte=actual_dte,
                        implied_volatility=float(cycle_iv / Decimal("100")),
                        risk_free_rate=float(risk_free_rate / Decimal("100")),
                        dividend_yield=float(dividend_yield / Decimal("100")),
                    )
                )
            )
        )
        sizing = _hedge_sizing(
            portfolio_value=portfolio_value,
            monthly_budget_percent=monthly_budget_percent,
            contract_premium=premium * CONTRACT_MULTIPLIER,
            cycle_days=cycle_days,
        )
        paid_premium += sizing["total_premium"]
        elapsed = final_day - elapsed_from_start
        if 0 <= elapsed < actual_dte:
            active_count += 1
            total_value += _value_at(
                spot=final_spot,
                strike=cycle_strike,
                remaining_dte=max(actual_dte - elapsed, 0),
                implied_volatility=_scenario_iv(final_move, base_iv=stress_implied_volatility, stress_iv=stress_implied_volatility, stress_iv_step=stress_iv_step),
                risk_free_rate=risk_free_rate,
                dividend_yield=dividend_yield,
            ) * CONTRACT_MULTIPLIER * sizing["contract_count"]
    net = total_value - paid_premium
    portfolio_loss = portfolio_value * abs(final_move) / Decimal("100")
    coverage = net / portfolio_loss * Decimal("100") if portfolio_loss > 0 else Decimal()
    return {
        "label": f"{_number(final_move)}% langzaam in {final_months} maanden",
        "move_raw": final_move,
        "day_raw": final_day,
        "net_raw": net,
        "coverage_raw": coverage,
        "iv_label": f"IV {_number(_scenario_iv(final_move, base_iv=stress_implied_volatility, stress_iv=stress_implied_volatility, stress_iv_step=stress_iv_step))}%",
        "active_hedges_label": str(active_count),
        "paid_premium_label": _money(paid_premium),
        "hedge_value_label": _whole_money(total_value),
        "net_label": _whole_money(net, signed=True),
        "coverage_label": _percent(coverage),
        "class": "positive" if net > 0 else ("negative" if net < 0 else "neutral"),
    }


def _comparison_result(
    *,
    spot: Decimal,
    strike: Decimal,
    move: Decimal,
    elapsed: int,
    dte: int,
    premium: Decimal,
    sizing: dict,
    portfolio_value: Decimal,
    stress_implied_volatility: Decimal,
    stress_iv_step: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
) -> dict:
    scenario_spot = (spot * (Decimal("1") + move / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    scenario_iv = _scenario_iv(move, base_iv=stress_implied_volatility, stress_iv=stress_implied_volatility, stress_iv_step=stress_iv_step)
    value = _value_at(
        spot=scenario_spot,
        strike=strike,
        remaining_dte=max(dte - elapsed, 0),
        implied_volatility=scenario_iv,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
    )
    total_net = value * CONTRACT_MULTIPLIER * sizing["contract_count"] - sizing["total_premium"]
    portfolio_loss = portfolio_value * abs(move) / Decimal("100")
    coverage = total_net / portfolio_loss * Decimal("100") if portfolio_loss > 0 else Decimal()
    return {
        "value_label": _whole_money(total_net, signed=True),
        "coverage_label": _percent(coverage),
        "coverage_raw": coverage,
        "class": "positive" if total_net > 0 else ("negative" if total_net < 0 else "neutral"),
    }


def _comparison_score(
    down_20: Decimal,
    down_30: Decimal,
    down_40: Decimal,
    *,
    weights: dict[str, Decimal],
    overhedge_penalty: Decimal,
) -> Decimal:
    capped_20 = _clamp_decimal(down_20, Decimal(), Decimal("100"))
    capped_30 = _clamp_decimal(down_30, Decimal(), Decimal("100"))
    capped_40 = _clamp_decimal(down_40, Decimal(), Decimal("100"))
    excess_20 = _clamp_decimal(down_20 - Decimal("100"), Decimal(), Decimal("100"))
    excess_30 = _clamp_decimal(down_30 - Decimal("100"), Decimal(), Decimal("100"))
    excess_40 = _clamp_decimal(down_40 - Decimal("100"), Decimal(), Decimal("100"))
    base_score = capped_20 * weights["down_20"] + capped_30 * weights["down_30"] + capped_40 * weights["down_40"]
    overhedge_excess = excess_20 * weights["down_20"] + excess_30 * weights["down_30"] + excess_40 * weights["down_40"]
    return max(Decimal(), base_score - overhedge_excess * overhedge_penalty)


def _score_profile_view(key: str) -> dict:
    profile = SCORE_PROFILES[key]
    weights = profile["weights"]
    return {
        "key": key,
        "label": profile["label"],
        "description": profile["description"],
        "weights_label": f"-20% {int(weights['down_20'] * 100)} · -30% {int(weights['down_30'] * 100)} · -40% {int(weights['down_40'] * 100)}",
        "penalty_label": f"overhedge-straf {int(profile['overhedge_penalty'] * 100)}%",
    }


def _resolve_roll_mode_and_days(roll_mode: str, roll_days: int) -> tuple[str, int]:
    legacy_presets = {
        "days_30": 30,
        "days_28": 28,
    }
    if roll_mode in legacy_presets:
        return "days", legacy_presets[roll_mode]
    resolved_mode = roll_mode if roll_mode in ROLL_MODES else DEFAULT_ROLL_MODE
    resolved_days = _clamp_int(roll_days, 1, 365)
    return resolved_mode, resolved_days


def _roll_cycle_label(roll_mode: str, roll_days: int) -> str:
    if roll_mode == "days":
        return f"Elke {roll_days} dagen"
    return ROLL_MODES[roll_mode]


def _roll_mode_view(key: str, selected_key: str) -> dict:
    return {
        "key": key,
        "label": "DTE" if key == "dte" else ROLL_MODES[key],
        "selected": key == selected_key,
    }


def _resolve_delta_preset(delta_preset: str, delta_min: Decimal, delta_max: Decimal) -> tuple[str, Decimal, Decimal]:
    preset_key = delta_preset if delta_preset in DELTA_PRESETS else DEFAULT_DELTA_PRESET
    if preset_key == "custom":
        resolved_min, resolved_max = _resolve_delta_band(delta_min, delta_max)
    else:
        preset = DELTA_PRESETS[preset_key]
        resolved_min, resolved_max = preset["min"], preset["max"]
    return preset_key, resolved_min, resolved_max


def _delta_preset_view(key: str, selected_key: str) -> dict:
    preset = DELTA_PRESETS[key]
    return {
        "key": key,
        "label": preset["label"],
        "selected": key == selected_key,
    }


def _optimizer_settings(
    *,
    strike_min: Decimal,
    strike_max: Decimal,
    strike_step: Decimal,
    dte_min: int,
    dte_max: int,
    dte_step: int,
    roll_min: int,
    roll_max: int,
    roll_step: int,
) -> dict:
    resolved_strike_min, resolved_strike_max = _ordered_decimals(
        _clamp_decimal(strike_min, Decimal("0"), Decimal("80")),
        _clamp_decimal(strike_max, Decimal("0"), Decimal("80")),
    )
    resolved_strike_step = _clamp_decimal(strike_step, Decimal("0.1"), Decimal("80"))
    resolved_dte_min, resolved_dte_max = _ordered_ints(_clamp_int(dte_min, 1, 730), _clamp_int(dte_max, 1, 730))
    resolved_dte_step = _clamp_int(dte_step, 1, 365)
    resolved_roll_min, resolved_roll_max = _ordered_ints(_clamp_int(roll_min, 1, 365), _clamp_int(roll_max, 1, 365))
    resolved_roll_step = _clamp_int(roll_step, 1, 365)
    return {
        "strike_min": resolved_strike_min,
        "strike_max": resolved_strike_max,
        "strike_step": resolved_strike_step,
        "dte_min": resolved_dte_min,
        "dte_max": resolved_dte_max,
        "dte_step": resolved_dte_step,
        "roll_min": resolved_roll_min,
        "roll_max": resolved_roll_max,
        "roll_step": resolved_roll_step,
        "strike_percents": _decimal_range(resolved_strike_min, resolved_strike_max, resolved_strike_step),
        "dtes": _int_range(resolved_dte_min, resolved_dte_max, resolved_dte_step),
        "roll_days": _int_range(resolved_roll_min, resolved_roll_max, resolved_roll_step),
    }


def _ordered_decimals(first: Decimal, second: Decimal) -> tuple[Decimal, Decimal]:
    return (first, second) if first <= second else (second, first)


def _ordered_ints(first: int, second: int) -> tuple[int, int]:
    return (first, second) if first <= second else (second, first)


def _decimal_range(start: Decimal, stop: Decimal, step: Decimal) -> tuple[Decimal, ...]:
    values = []
    current = start
    while current <= stop and len(values) < OPTIMIZER_MAX_COMBINATIONS:
        values.append(current)
        current += step
    return tuple(values or (start,))


def _int_range(start: int, stop: int, step: int) -> tuple[int, ...]:
    values = []
    current = start
    while current <= stop and len(values) < OPTIMIZER_MAX_COMBINATIONS:
        values.append(current)
        current += step
    return tuple(values or (start,))


def _resolve_delta_band(delta_min: Decimal, delta_max: Decimal) -> tuple[Decimal, Decimal]:
    lower = _clamp_decimal(delta_min, Decimal("-1"), Decimal("0"))
    upper = _clamp_decimal(delta_max, Decimal("-1"), Decimal("0"))
    return (lower, upper) if lower <= upper else (upper, lower)


def _delta_quality(delta: Decimal, *, min_delta: Decimal, max_delta: Decimal) -> dict:
    if min_delta <= delta <= max_delta:
        return {"label": "Binnen band", "class": "positive", "penalty": Decimal()}
    if delta < min_delta:
        distance = min_delta - delta
        label = "Te gevoelig"
    else:
        distance = delta - max_delta
        label = "Te ver OTM"
    return {
        "label": label,
        "class": "negative",
        "penalty": distance * Decimal("1000"),
    }


def _roll_remaining_quality(remaining_dte: int) -> dict:
    if remaining_dte >= OPTIMIZER_MIN_REMAINING_DTE:
        return {"label": "OK", "class": "positive", "penalty": Decimal()}
    missing_days = OPTIMIZER_MIN_REMAINING_DTE - remaining_dte
    return {
        "label": "Laat",
        "class": "negative",
        "penalty": Decimal(missing_days) * Decimal("6"),
    }


def _hedge_sizing(
    *,
    portfolio_value: Decimal,
    monthly_budget_percent: Decimal,
    contract_premium: Decimal,
    cycle_days: int,
) -> dict:
    cycle_budget = portfolio_value * monthly_budget_percent / Decimal("100") * Decimal(cycle_days) / Decimal("30")
    contract_count = 0
    if contract_premium > 0:
        contract_count = int((cycle_budget / contract_premium).to_integral_value(rounding=ROUND_FLOOR))
    total_premium = contract_premium * contract_count
    return {
        "portfolio_value": portfolio_value,
        "cycle_budget": cycle_budget,
        "cycle_days": cycle_days,
        "contract_count": contract_count,
        "total_premium": total_premium,
        "unused_budget": max(Decimal(), cycle_budget - total_premium),
    }


def _scenario_iv(
    move: Decimal,
    *,
    base_iv: Decimal,
    stress_iv: Decimal,
    stress_iv_step: Decimal,
) -> Decimal:
    if move >= 0:
        return base_iv
    stress_steps = abs(move) / Decimal("10")
    return min(Decimal("200"), stress_iv + max(Decimal(), stress_steps - Decimal("1")) * stress_iv_step)


def _speed_adjusted_scenario_iv(
    move: Decimal,
    *,
    day: int,
    stress_iv: Decimal,
    stress_iv_step: Decimal,
) -> Decimal:
    scenario_iv = _scenario_iv(move, base_iv=stress_iv, stress_iv=stress_iv, stress_iv_step=stress_iv_step)
    if move >= 0 or day >= 30:
        return scenario_iv
    speed_ratio = (Decimal("30") - Decimal(day)) / Decimal("30")
    speed_bonus = min(Decimal("25"), speed_ratio * stress_iv_step * Decimal("2"))
    return min(Decimal("200"), scenario_iv + speed_bonus)


def _value_at(
    *,
    spot: Decimal,
    strike: Decimal,
    remaining_dte: int,
    implied_volatility: Decimal,
    risk_free_rate: Decimal,
    dividend_yield: Decimal,
) -> Decimal:
    price = black_scholes_put_price(
        OptionInputs(
            spot=float(spot),
            strike=float(strike),
            dte=remaining_dte,
            implied_volatility=float(implied_volatility / Decimal("100")),
            risk_free_rate=float(risk_free_rate / Decimal("100")),
            dividend_yield=float(dividend_yield / Decimal("100")),
        )
    )
    return Decimal(str(price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _matrix_columns(dte: int) -> list[str]:
    return [f"Na {days}d" if days else "Vandaag" for days in _matrix_elapsed_days(dte)]


def _matrix_elapsed_days(dte: int) -> list[int]:
    points = [0, min(30, dte), min(60, dte), dte]
    return list(dict.fromkeys(points))


def _market_xsp_spot(market_data: dict) -> Decimal | None:
    try:
        value = market_data.get("xsp_value")
        return Decimal(str(value)) if value is not None else None
    except (InvalidOperation, TypeError):
        return None


def _monthly_expiry_on_or_after(target: date) -> date:
    expiry = _third_friday(target.year, target.month)
    if expiry >= target:
        return expiry
    year = target.year + 1 if target.month == 12 else target.year
    month = 1 if target.month == 12 else target.month + 1
    return _third_friday(year, month)


def _third_friday(year: int, month: int) -> date:
    first_day = date(year, month, 1)
    days_until_friday = (4 - first_day.weekday()) % 7
    return first_day + timedelta(days=days_until_friday + 14)


def _normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def _clamp_decimal(value: Decimal, minimum: Decimal, maximum: Decimal) -> Decimal:
    return max(minimum, min(maximum, value))


def _clamp_int(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, value))


def _round_to_increment(value: Decimal, increment: Decimal) -> Decimal:
    return (value / increment).to_integral_value(rounding=ROUND_HALF_UP) * increment


def _strike_percent(spot: Decimal, strike: Decimal) -> Decimal:
    if spot <= 0:
        return Decimal()
    return max(Decimal(), (Decimal("1") - strike / spot) * Decimal("100"))


def _number(value: Decimal) -> str:
    normalized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP).normalize()
    return format(normalized, "f")


def _delta(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP), "f")


def _xsp(value: Decimal) -> str:
    return f"XSP {_number(value)}"


def _xsp_whole(value: Decimal) -> str:
    return f"XSP {format(value.quantize(Decimal('1'), rounding=ROUND_HALF_UP), 'f')}"


def _money(value: Decimal, *, signed: bool = False) -> str:
    rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if value != 0 and rounded == 0:
        return "<$0.01" if value > 0 else "-<$0.01"
    prefix = "+" if signed and rounded > 0 else ("-" if rounded < 0 else "")
    absolute = abs(rounded)
    return f"{prefix}${_number(absolute)}"


def _whole_money(value: Decimal, *, signed: bool = False) -> str:
    rounded = value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    prefix = "+" if signed and rounded > 0 else ("-" if rounded < 0 else "")
    return f"{prefix}${format(abs(rounded), 'f')}"


def _percent(value: Decimal) -> str:
    rounded = value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    prefix = "+" if rounded > 0 else ""
    return f"{prefix}{format(rounded, 'f')}%"
