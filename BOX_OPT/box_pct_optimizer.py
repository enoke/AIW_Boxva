from __future__ import annotations

import argparse
import io
import json
import math
import os
import shutil
import sys
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import traceback
from typing import Any, Callable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from BackTest_GPT_20260223 import collectdata  # noqa: E402
import entry_modes as em  # noqa: E402
from strategy_v2.context import build_strategy_context  # noqa: E402
from strategy_v2.contracts import StrategyResult  # noqa: E402
from strategy_v2.registry import create_strategy, load_config_mapping  # noqa: E402
from strategy_v2.trade_normalization import (  # noqa: E402
    OPTIMIZER_TRADE_COLUMNS,
    normalize_optimizer_trades,
)


STRATEGY_PARAM_DIRS = {
    "VA": "VA_para",
    "MVA": "MVA_para",
    "BOX": "BoxVA_para",
    "BOX_day": "BoxDay_para",
    "BOX_reverse": "BoxReverse_para",
    "SMA": "SMA_para",
}
STRATEGY_RUN_ORDER = ["BOX", "BOX_day", "VA", "MVA", "BOX_reverse", "SMA"]
OPT_ENGINE_V2 = "v2"
OPT_ENGINE_LEGACY = "legacy"
OPT_ENGINES = (OPT_ENGINE_V2, OPT_ENGINE_LEGACY)

STRATEGY_ALIASES = {
    "va": "VA",
    "mva": "MVA",
    "monthly_va": "MVA",
    "box": "BOX",
    "box_day": "BOX_day",
    "boxday": "BOX_day",
    "day": "BOX_day",
    "box_reverse": "BOX_reverse",
    "boxreverse": "BOX_reverse",
    "reverse": "BOX_reverse",
    "sma": "SMA",
}


def normalize_opt_engine(value: Any) -> str:
    engine = str(value or OPT_ENGINE_V2).strip().lower()
    if engine not in OPT_ENGINES:
        raise ValueError(
            f"Unsupported OPT engine {value!r}; choose V2 or Legacy."
        )
    return engine


def normalize_strategy(value: str) -> str:
    key = str(value).strip().replace("-", "_").replace(" ", "_").lower()
    strategy = STRATEGY_ALIASES.get(key)
    if strategy is None:
        choices = ", ".join(STRATEGY_PARAM_DIRS)
        raise argparse.ArgumentTypeError(f"Unsupported strategy {value!r}. Choose one of: {choices}.")
    return strategy


def parse_strategy_list(values: list[str] | None, fallback: str) -> list[str]:
    if not values:
        return [normalize_strategy(fallback)]

    raw_values = [str(value).strip() for value in values if str(value).strip()]
    if not raw_values:
        return [normalize_strategy(fallback)]

    if any(value.replace("-", "_").lower() == "all" for value in raw_values):
        return STRATEGY_RUN_ORDER.copy()

    strategies: list[str] = []
    seen: set[str] = set()
    for value in raw_values:
        strategy = normalize_strategy(value)
        if strategy not in seen:
            strategies.append(strategy)
            seen.add(strategy)
    return strategies


def pct_range(start: float, end: float, step: float) -> list[float]:
    values: list[float] = []
    i = 0
    while True:
        value = round(start + step * i, 10)
        if value > end + 1e-9:
            break
        values.append(value)
        i += 1
    return values


def pct_label(value: float) -> str:
    return f"{value:g}%"


def pct_slug(value: float) -> str:
    return str(value).replace(".", "_")


def scan_entry_modes_for_strategy(strategy: str, entry_modes: Any = None) -> list[str]:
    return em.normalize_entry_modes(strategy, entry_modes, allow_all=True)


def box_day_mode_suffix(entry_mode: str) -> str:
    return f"_{entry_mode}" if entry_mode else ""


def opt_series_label(label: str, entry_mode: str) -> str:
    return f"{entry_mode}:{label}" if entry_mode else label


def read_box_configs() -> dict[str, dict[str, Any]]:
    path = BASE_DIR / "stock_data" / "box_configs.json"
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    products = payload.get("products", payload)
    if not isinstance(products, dict):
        raise ValueError(f"Invalid box config file: {path}")
    return products


def product_list(raw_products: list[str], configs: dict[str, dict[str, Any]]) -> list[str]:
    if len(raw_products) == 1 and raw_products[0].lower() == "all":
        return sorted(configs)

    out: list[str] = []
    config_key_map = {k.lower(): k for k in configs}
    for raw in raw_products:
        key = config_key_map.get(raw.lower())
        if key is None:
            raise KeyError(f"Product {raw!r} not found in stock_data/box_configs.json")
        out.append(key)
    return out


def read_products_file(path: str | Path) -> list[str]:
    products: list[str] = []
    product_path = Path(path)
    if not product_path.is_absolute():
        product_path = BASE_DIR / product_path
    if not product_path.exists():
        raise FileNotFoundError(f"Missing products file: {product_path}")

    with open(product_path, "r", encoding="utf-8-sig") as f:
        for raw_line in f:
            line = raw_line.split("#", 1)[0].strip()
            if not line:
                continue
            product = line.split(",", 1)[0].strip()
            if product:
                products.append(product)

    if not products:
        raise ValueError(f"No products found in products file: {product_path}")
    return products


def resolve_output_root(output_root: str, strategy: str) -> Path:
    strategy_key = normalize_strategy(strategy)
    root = Path(output_root).resolve()
    if root.name.lower() == strategy_key.lower():
        return root
    return root / strategy_key


def default_runs_root() -> Path:
    return BASE_DIR / "BOX_OPT" / "runs"


def default_worker_count() -> int:
    cpu_count = os.cpu_count() or 1
    return max(1, min(cpu_count - 1, 20))


def resolve_worker_count(value: Any = "auto") -> int:
    if value is None:
        return 1
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in {"", "auto"}:
            return default_worker_count()
        if raw in {"serial", "single"}:
            return 1
        try:
            workers = int(float(raw))
        except ValueError as exc:
            raise ValueError("Workers must be Auto or a positive integer.") from exc
    else:
        workers = int(value)
    if workers < 1:
        raise ValueError("Workers must be greater than or equal to 1.")
    return workers


def create_timestamp_run_root(base_root: str | Path | None = None) -> Path:
    root = Path(base_root) if base_root is not None else default_runs_root()
    root = root.resolve()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = root / timestamp
    suffix = 1
    while candidate.exists():
        candidate = root / f"{timestamp}_{suffix:02d}"
        suffix += 1
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def ensure_strategy_param(product: str, strategy: str) -> Path:
    strategy_key = normalize_strategy(strategy)
    param_dir = STRATEGY_PARAM_DIRS[strategy_key]

    param_path = BASE_DIR / param_dir / f"{product}.txt"
    if not param_path.exists():
        raise FileNotFoundError(f"Missing strategy parameter file: {param_path}")
    return param_path


def strategy_param_products(strategy: str, configs: dict[str, dict[str, Any]]) -> list[str]:
    strategy_key = normalize_strategy(strategy)
    param_dir = BASE_DIR / STRATEGY_PARAM_DIRS[strategy_key]
    if not param_dir.exists():
        return []

    config_key_map = {key.lower(): key for key in configs}
    products: list[str] = []
    seen: set[str] = set()
    for path in sorted(param_dir.glob("*.txt"), key=lambda item: item.stem.lower()):
        product = config_key_map.get(path.stem.lower())
        if product is None or product in seen:
            continue
        products.append(product)
        seen.add(product)
    return products


def select_strategy_products(
    strategy: str,
    requested_products: list[str] | None,
    configs: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str]]:
    param_products = strategy_param_products(strategy, configs)
    if requested_products is None:
        return param_products, []

    param_set = set(param_products)
    runnable = [product for product in requested_products if product in param_set]
    missing = [product for product in requested_products if product not in param_set]
    return runnable, missing


def earliest_csv_date(path: Path) -> pd.Timestamp:
    if not path.exists():
        raise FileNotFoundError(f"Missing data CSV for BOX anchor auto mode: {path}")

    try:
        df = pd.read_csv(path, usecols=["Date"])
    except ValueError as exc:
        raise ValueError(f"CSV missing required Date column for BOX anchor auto mode: {path}") from exc

    dates = pd.to_datetime(df["Date"], errors="coerce").dropna()
    if dates.empty:
        raise ValueError(f"CSV has no valid Date values for BOX anchor auto mode: {path}")

    first_date = pd.Timestamp(dates.min())
    if getattr(first_date, "tzinfo", None) is not None:
        first_date = first_date.tz_localize(None)
    return first_date.normalize()


def resolve_box_anchor_date(product: str, cfg: dict[str, Any], mode: str) -> str:
    mode_key = mode.lower()
    if mode_key == "manual":
        anchor_date = cfg.get("anchor_date")
        if not anchor_date:
            raise ValueError(f"Product {product!r} missing anchor_date in stock_data/box_configs.json")
        return str(anchor_date)

    if mode_key != "auto":
        raise ValueError(f"Unsupported BOX anchor mode: {mode!r}")

    symbol = str(cfg.get("symbol", "")).strip()
    if not symbol:
        raise ValueError(f"Product {product!r} missing symbol in stock_data/box_configs.json")

    daily_csv = BASE_DIR / "data_S" / "DK" / f"{symbol}.csv"
    weekly_csv = BASE_DIR / "data_S" / "WK" / f"{symbol}.csv"
    first_date = min(earliest_csv_date(daily_csv), earliest_csv_date(weekly_csv))
    return first_date.strftime("%Y-%m-%d")


def copy_output_dir(source: Path, target: Path) -> None:
    if not source.exists():
        return
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        source,
        target,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("*.xlsx", "*.xlsm", "*.xls"),
    )


def plot_lines(df: pd.DataFrame, title: str, ylabel: str, path: Path) -> None:
    if df.empty:
        return
    fig, ax = plt.subplots(figsize=(12, 6), dpi=150)
    for col in df.columns:
        ax.plot(df.index, df[col], marker="o", linewidth=2, label=str(col))
    ax.axhline(0, color="#666666", linewidth=0.8, alpha=0.7)
    ax.set_title(title)
    ax.set_xlabel("Year")
    ax.set_ylabel(ylabel)
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend(loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=8)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def worst_single_loss_pct(trades_df: pd.DataFrame) -> float:
    if trades_df is None or trades_df.empty or "pnl_pct" not in trades_df.columns:
        return 0.0

    pnl_pct = pd.to_numeric(trades_df["pnl_pct"], errors="coerce").dropna()
    if pnl_pct.empty:
        return 0.0

    return round(float(min(pnl_pct.min(), 0.0)), 2)


def empty_trade_stats() -> dict[str, Any]:
    return {
        "trades": 0,
        "win_rate_pct": 0.0,
        "sum_pnl_pct": 0.0,
        "compounded_ret_pct": 0.0,
        "profit_factor": 0.0,
        "max_drawdown_pct": 0.0,
        "avg_holding_days": 0.0,
        "avg_pnl_per_trade_pct": 0.0,
        "long_trades": 0,
        "short_trades": 0,
    }


def failure_summary_rows(
    *,
    strategy: str,
    product: str,
    cfg: dict[str, Any],
    pct_values: list[float],
    output_root: Path,
    box_anchor_mode: str,
    error: str,
    entry_modes: list[str] | None = None,
    engine: str = OPT_ENGINE_V2,
) -> list[dict[str, Any]]:
    engine = normalize_opt_engine(engine)
    config_anchor_date = str(cfg.get("anchor_date", ""))
    try:
        box_anchor_date = resolve_box_anchor_date(product, cfg, box_anchor_mode)
    except Exception:
        box_anchor_date = ""

    rows: list[dict[str, Any]] = []
    for entry_mode in scan_entry_modes_for_strategy(strategy, entry_modes):
        for pct in pct_values:
            label = pct_label(pct)
            series_label = opt_series_label(label, entry_mode)
            slug = f"{product}_BOX_PCT_{pct_slug(pct)}{box_day_mode_suffix(entry_mode)}"
            copied_output_dir = output_root / product / "runs"
            if entry_mode:
                copied_output_dir = copied_output_dir / entry_mode
            copied_output_dir = copied_output_dir / label.replace("%", "pct")
            row = {
                "strategy": strategy,
                "engine": engine,
                "product": product,
                "symbol": cfg.get("symbol", ""),
                "box_pct": pct,
                "label": label,
                "series_label": series_label,
                "box_anchor_mode": box_anchor_mode,
                "box_anchor_date": box_anchor_date,
                "config_anchor_date": config_anchor_date,
                "source_output_dir": (BASE_DIR / strategy / slug).as_posix(),
                "boxed_output_dir": copied_output_dir.as_posix(),
                "log_path": (copied_output_dir / "error.log").as_posix(),
                **empty_trade_stats(),
                "status": "failed",
                "error": error,
            }
            if entry_mode:
                row["entry_mode"] = entry_mode
            rows.append(row)
    return rows


def build_optimizer_case(
    *,
    product: str,
    cfg: dict[str, Any],
    pct: float,
    output_root: Path,
    runs_dir: Path,
    logs_dir: Path,
    strategy: str,
    box_anchor_mode: str,
    box_anchor_date: str,
    config_anchor_date: str,
    entry_mode: str,
    engine: str = OPT_ENGINE_V2,
) -> dict[str, Any]:
    engine = normalize_opt_engine(engine)
    label = pct_label(pct)
    series_label = opt_series_label(label, entry_mode)
    slug = f"{product}_BOX_PCT_{pct_slug(pct)}{box_day_mode_suffix(entry_mode)}"
    copied_output_dir = runs_dir
    if entry_mode:
        copied_output_dir = copied_output_dir / entry_mode
    copied_output_dir = copied_output_dir / label.replace("%", "pct")
    return {
        "strategy": strategy,
        "engine": engine,
        "product": product,
        "cfg": cfg,
        "pct": pct,
        "label": label,
        "series_label": series_label,
        "entry_mode": entry_mode,
        "box_anchor_mode": box_anchor_mode,
        "box_anchor_date": box_anchor_date,
        "config_anchor_date": config_anchor_date,
        "slug": slug,
        "source_output_dir": (BASE_DIR / strategy / slug).as_posix(),
        "boxed_output_dir": copied_output_dir.as_posix(),
        "log_path": (copied_output_dir / "error.log").as_posix(),
        "stockid_path": (output_root / "_stockid" / f"{slug}.txt").as_posix(),
    }


def optimizer_case_row(case: dict[str, Any]) -> dict[str, Any]:
    cfg = case["cfg"]
    entry_mode = str(case.get("entry_mode", "")).strip()
    row: dict[str, Any] = {
        "strategy": case["strategy"],
        "engine": normalize_opt_engine(case.get("engine", OPT_ENGINE_V2)),
        "product": case["product"],
        "symbol": cfg.get("symbol", ""),
        "box_pct": case["pct"],
        "label": case["label"],
        "series_label": case["series_label"],
        "box_anchor_mode": case["box_anchor_mode"],
        "box_anchor_date": case["box_anchor_date"],
        "config_anchor_date": case["config_anchor_date"],
        "source_output_dir": case["source_output_dir"],
        "boxed_output_dir": case["boxed_output_dir"],
        "log_path": case["log_path"],
    }
    if entry_mode:
        row["entry_mode"] = entry_mode
    return row


def optimizer_case_progress(case: dict[str, Any], event: str, status: str = "", error: str = "") -> dict[str, Any]:
    return {
        "event": event,
        "strategy": case["strategy"],
        "product": case["product"],
        "box_pct": case["pct"],
        "label": case["label"],
        "entry_mode": str(case.get("entry_mode", "")).strip(),
        "status": status,
        "error": error,
    }


def _case_summary_path(case: dict[str, Any]) -> Path:
    return Path(case["boxed_output_dir"]) / "case_summary.json"


def _json_safe_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_value(item) for item in value]
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except (TypeError, ValueError):
            pass
    return value


def _write_case_summary(case: dict[str, Any], row: dict[str, Any]) -> None:
    output_dir = Path(case["boxed_output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = _json_safe_value(row)
    with _case_summary_path(case).open("w", encoding="utf-8") as handle:
        json.dump(
            payload,
            handle,
            ensure_ascii=False,
            indent=2,
            default=str,
            allow_nan=False,
        )


def _write_case_success(
    case: dict[str, Any],
    row: dict[str, Any],
    trades: pd.DataFrame,
) -> None:
    output_dir = Path(case["boxed_output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    output = trades if trades is not None else pd.DataFrame(
        columns=OPTIMIZER_TRADE_COLUMNS
    )
    output.to_csv(
        output_dir / "all_symbols_trades.csv",
        index=False,
        encoding="utf-8-sig",
    )
    error_path = output_dir / "error.log"
    if error_path.exists():
        error_path.unlink()
    _write_case_summary(case, row)


def _write_case_failure(
    case: dict[str, Any],
    row: dict[str, Any],
    error: str,
    *,
    log_text: str = "",
) -> None:
    output_dir = Path(case["boxed_output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    text = str(log_text).rstrip()
    if text:
        text += "\n"
    text += str(error).strip()
    (output_dir / "error.log").write_text(text + "\n", encoding="utf-8")
    _write_case_summary(case, row)


def _failed_case_result(
    case: dict[str, Any],
    exc: Exception,
    *,
    log_text: str = "",
) -> dict[str, Any]:
    row = optimizer_case_row(case)
    error = str(exc)
    row.update(
        {
            **empty_trade_stats(),
            "status": "failed",
            "error": error,
        }
    )
    detail = log_text or traceback.format_exc()
    _write_case_failure(case, row, error, log_text=detail)
    return {"row": row, "yearly_records": []}


def run_legacy_optimizer_case(case: dict[str, Any]) -> dict[str, Any]:
    row = optimizer_case_row(case)
    entry_mode = str(case.get("entry_mode", "")).strip()
    log_buffer = io.StringIO()

    try:
        cfg = case["cfg"]
        with TemporaryDirectory(prefix="box_opt_legacy_") as temp_dir:
            runner = collectdata(
                txt=f"{case['product']}.txt",
                strategy=case["strategy"],
                d_entry=True,
                base_dir=BASE_DIR.as_posix(),
            )
            runner.address_dir = Path(temp_dir).as_posix()
            runner.stock_id_data = case["stockid_path"]
            runner.box_params = {
                "anchor_date": case["box_anchor_date"],
                "box_h": case["pct"],
                "box_size_mode": "percent",
                "initial_state": cfg["initial_state"],
            }
            runner.box_params_forced = True
            if entry_mode:
                runner.strategy_config_override = em.apply_entry_mode_config(
                    case["strategy"], {}, entry_mode
                )

            with redirect_stdout(log_buffer), redirect_stderr(log_buffer):
                trades = runner.batch_backtest_strategy()

        compact_trades = normalize_optimizer_trades(
            case["strategy"],
            trades,
            product=case["product"],
            symbol=str(cfg.get("symbol", "")),
            box_pct=float(case["pct"]),
            entry_mode=entry_mode,
            sma_pnl_is_decimal=False,
        )
        row.update(summarize_optimizer_trades(compact_trades))
        row["status"] = "ok"
        row["error"] = ""
        _write_case_success(case, row, compact_trades)
        return {"row": row, "yearly_records": []}

    except Exception as exc:
        return _failed_case_result(
            case,
            exc,
            log_text=log_buffer.getvalue(),
        )


def run_v2_optimizer_case_group(
    cases: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not cases:
        return []

    first = cases[0]
    try:
        strategy = normalize_strategy(first["strategy"])
        product = str(first["product"])
        pct = float(first["pct"])
        if any(
            normalize_strategy(case["strategy"]) != strategy
            or str(case["product"]) != product
            or float(case["pct"]) != pct
            for case in cases
        ):
            raise ValueError(
                "A V2 optimizer group must share strategy, product, and BOX percentage."
            )

        mapping, param_path = load_config_mapping(BASE_DIR, strategy, product)
        max_gap_weeks = None
        if strategy == "VA":
            parsed_gap = pd.to_numeric(
                pd.Series([mapping.get("max_gap_weeks")]),
                errors="coerce",
            ).iloc[0]
            if pd.notna(parsed_gap):
                max_gap_weeks = int(parsed_gap)
        context = build_strategy_context(
            base_dir=BASE_DIR,
            product=product,
            anchor_date=str(first["box_anchor_date"]),
            box_h=pct,
            initial_state=str(first["cfg"]["initial_state"]),
            box_size_mode="percent",
            max_gap_weeks=max_gap_weeks,
        )
    except Exception as exc:
        detail = traceback.format_exc()
        return [
            _failed_case_result(case, exc, log_text=detail)
            for case in cases
        ]

    results: list[dict[str, Any]] = []
    for case in cases:
        row = optimizer_case_row(case)
        entry_mode = str(case.get("entry_mode", "")).strip()
        try:
            case_mapping = dict(mapping)
            if strategy in {"BOX", "BOX_day", "BOX_reverse", "VA"}:
                case_mapping["include_pending_signals"] = False
            instance = create_strategy(
                strategy,
                case_mapping,
                entry_mode=entry_mode,
                source=param_path,
            )
            strategy_result = instance.run(context)
            if not isinstance(strategy_result, StrategyResult):
                raise TypeError(
                    f"{strategy} V2 returned {type(strategy_result).__name__}, "
                    "expected StrategyResult."
                )
            trades = normalize_optimizer_trades(
                strategy,
                strategy_result.trades,
                product=product,
                symbol=str(context.symbol),
                box_pct=pct,
                entry_mode=entry_mode,
            )
            row.update(summarize_optimizer_trades(trades))
            row["status"] = "ok"
            row["error"] = ""
            _write_case_success(case, row, trades)
            results.append({"row": row, "yearly_records": []})
        except Exception as exc:
            results.append(_failed_case_result(case, exc))
    return results


def run_optimizer_case_group(
    cases: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not cases:
        return []
    engine = normalize_opt_engine(cases[0].get("engine", OPT_ENGINE_V2))
    if any(
        normalize_opt_engine(case.get("engine", OPT_ENGINE_V2)) != engine
        for case in cases
    ):
        raise ValueError("Optimizer case group contains mixed engines.")
    if engine == OPT_ENGINE_V2:
        return run_v2_optimizer_case_group(cases)
    return [run_legacy_optimizer_case(case) for case in cases]


def run_optimizer_case(case: dict[str, Any]) -> dict[str, Any]:
    """Backward-compatible single-case entry point."""
    return run_optimizer_case_group([case])[0]


def summarize_optimizer_trades(trades_df: pd.DataFrame) -> dict[str, Any]:
    if trades_df is None or trades_df.empty or "pnl_pct" not in trades_df.columns:
        return empty_trade_stats()

    df = trades_df.copy()
    df["_pnl_pct"] = pd.to_numeric(df["pnl_pct"], errors="coerce")
    df = df.dropna(subset=["_pnl_pct"]).copy()
    if df.empty:
        return empty_trade_stats()

    pnl_pct = df["_pnl_pct"]
    pnl = pnl_pct / 100.0
    equity = (1.0 + pnl).cumprod()

    wins = pnl[pnl > 0].sum()
    losses = -pnl[pnl < 0].sum()
    if losses > 0:
        profit_factor: float = float(wins / losses)
    elif wins > 0:
        profit_factor = float("inf")
    else:
        profit_factor = 0.0

    direction = pd.Series("", index=df.index, dtype="object")
    for col in ("direction", "side"):
        if col in df.columns:
            values = df[col].fillna("").astype(str).str.strip().str.lower()
            direction = direction.mask(direction.eq("") | direction.isna(), values)

    if "holding_days" in df.columns:
        holding_days = pd.to_numeric(df["holding_days"], errors="coerce")
    elif {"entry_date", "exit_date"}.issubset(df.columns):
        entry_dates = pd.to_datetime(df["entry_date"], errors="coerce")
        exit_dates = pd.to_datetime(df["exit_date"], errors="coerce")
        holding_days = (exit_dates - entry_dates).dt.days
    else:
        holding_days = pd.Series(dtype="float64")

    holding_days = pd.to_numeric(holding_days, errors="coerce").dropna()
    avg_holding_days = round(float(holding_days.mean()), 2) if not holding_days.empty else 0.0

    return {
        "trades": int(len(df)),
        "win_rate_pct": round(float((pnl > 0).mean() * 100.0), 2),
        "sum_pnl_pct": round(float(pnl_pct.sum()), 2),
        "compounded_ret_pct": round(float((equity.iloc[-1] - 1.0) * 100.0), 2),
        "profit_factor": round(profit_factor, 3) if profit_factor != float("inf") else profit_factor,
        "max_drawdown_pct": worst_single_loss_pct(df),
        "avg_holding_days": avg_holding_days,
        "avg_pnl_per_trade_pct": round(float(pnl_pct.mean()), 3),
        "long_trades": int((direction == "long").sum()),
        "short_trades": int((direction == "short").sum()),
    }


def plot_summary(summary_df: pd.DataFrame, product: str, out_dir: Path) -> None:
    if summary_df.empty:
        return

    plot_df = summary_df.sort_values("box_pct")
    label_col = "series_label" if "series_label" in plot_df.columns else "label"
    labels = plot_df[label_col].tolist()

    fig, axes = plt.subplots(2, 2, figsize=(13, 8), dpi=150)
    metrics = [
        ("compounded_ret_pct", "Compounded Return (%)"),
        ("sum_pnl_pct", "Sum PnL (%)"),
        ("profit_factor", "Profit Factor"),
        ("max_drawdown_pct", "Worst Single Loss (%)"),
    ]
    for ax, (col, title) in zip(axes.ravel(), metrics):
        ax.bar(labels, plot_df[col])
        ax.set_title(title)
        ax.grid(True, axis="y", alpha=0.3)
        if col == "max_drawdown_pct":
            ax.axhline(0, color="#666666", linewidth=0.8)
    fig.suptitle(f"{product} BOX Percentage Scan", y=1.02)
    fig.tight_layout()
    fig.savefig(out_dir / f"{product}_box_pct_scan_summary_chart.png", bbox_inches="tight")
    plt.close(fig)


def rank_summary(summary_df: pd.DataFrame) -> pd.DataFrame:
    if summary_df.empty:
        return summary_df

    ranked = summary_df.copy()
    ranked["rank_compounded_ret"] = ranked["compounded_ret_pct"].rank(ascending=False, method="min").astype(int)
    ranked["rank_profit_factor"] = ranked["profit_factor"].rank(ascending=False, method="min").astype(int)
    ranked["rank_max_drawdown"] = ranked["max_drawdown_pct"].rank(ascending=False, method="min").astype(int)
    ranked["rank_sum_pnl"] = ranked["sum_pnl_pct"].rank(ascending=False, method="min").astype(int)
    ranked["rank_win_rate"] = ranked["win_rate_pct"].rank(ascending=False, method="min").astype(int)
    ranked["overall_score"] = (
        ranked["rank_sum_pnl"]
        + ranked["rank_profit_factor"]
        + ranked["rank_win_rate"]
    )
    return ranked.sort_values(["overall_score", "rank_sum_pnl", "rank_profit_factor", "box_pct"]).reset_index(drop=True)


def run_product(
    *,
    product: str,
    cfg: dict[str, Any],
    pct_values: list[float],
    output_root: Path,
    strategy: str,
    box_anchor_mode: str,
    entry_modes: list[str] | None = None,
    workers: Any = 1,
    engine: str = OPT_ENGINE_V2,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    strategy = normalize_strategy(strategy)
    engine = normalize_opt_engine(engine)
    ensure_strategy_param(product, strategy)
    config_anchor_date = str(cfg.get("anchor_date", ""))
    box_anchor_date = resolve_box_anchor_date(product, cfg, box_anchor_mode)

    product_dir = output_root / product
    runs_dir = product_dir / "runs"
    product_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    summary_rows: list[dict[str, Any]] = []

    scan_entry_modes = scan_entry_modes_for_strategy(strategy, entry_modes)
    cases: list[dict[str, Any]] = []
    case_groups: list[list[dict[str, Any]]] = []
    for pct in pct_values:
        group: list[dict[str, Any]] = []
        for entry_mode in scan_entry_modes:
            case = build_optimizer_case(
                    product=product,
                    cfg=cfg,
                    pct=pct,
                    output_root=output_root,
                    runs_dir=runs_dir,
                    logs_dir=product_dir,
                    strategy=strategy,
                    box_anchor_mode=box_anchor_mode,
                    box_anchor_date=box_anchor_date,
                    config_anchor_date=config_anchor_date,
                    entry_mode=entry_mode,
                    engine=engine,
            )
            cases.append(case)
            group.append(case)
        case_groups.append(group)

    worker_count = min(resolve_worker_count(workers), max(len(case_groups), 1))

    def collect_result(case: dict[str, Any], result: dict[str, Any]) -> None:
        row = result.get("row") or optimizer_case_row(case)
        summary_rows.append(row)
        if progress_callback is not None:
            progress_callback(
                optimizer_case_progress(
                    case,
                    "finish",
                    status=str(row.get("status", "")),
                    error=str(row.get("error", "")),
                )
            )

    def report_start(case: dict[str, Any]) -> None:
        mode_text = f" {case['entry_mode']}" if str(case.get("entry_mode", "")).strip() else ""
        print(f"[{product}] run {case['label']}{mode_text}")
        if progress_callback is not None:
            progress_callback(optimizer_case_progress(case, "start", status="running"))

    def collect_group(
        group: list[dict[str, Any]],
        results: list[dict[str, Any]],
    ) -> None:
        by_key = {
            str(result.get("row", {}).get("entry_mode", "")): result
            for result in results
        }
        for case in group:
            mode = str(case.get("entry_mode", ""))
            result = by_key.get(mode)
            if result is None:
                result = _failed_case_result(
                    case,
                    RuntimeError("Optimizer worker returned no case result."),
                    log_text="Optimizer worker returned no case result.",
                )
            collect_result(case, result)

    def report_group_start(group: list[dict[str, Any]]) -> None:
        for case in group:
            report_start(case)

    if worker_count <= 1 or len(case_groups) <= 1:
        for group in case_groups:
            if stop_requested is not None and stop_requested():
                break
            report_group_start(group)
            collect_group(group, run_optimizer_case_group(group))
    else:
        print(
            f"[{product}] run {len(cases)} cases in {len(case_groups)} "
            f"{engine.upper()} context groups with {worker_count} workers"
        )
        with ProcessPoolExecutor(max_workers=worker_count) as executor:
            future_to_group: dict[Any, list[dict[str, Any]]] = {}
            group_iter = iter(case_groups)

            def submit_next_group() -> bool:
                if stop_requested is not None and stop_requested():
                    return False
                try:
                    group = next(group_iter)
                except StopIteration:
                    return False
                report_group_start(group)
                future_to_group[
                    executor.submit(run_optimizer_case_group, group)
                ] = group
                return True

            for _ in range(worker_count):
                if not submit_next_group():
                    break

            while future_to_group:
                done_futures, _pending = wait(
                    future_to_group,
                    return_when=FIRST_COMPLETED,
                )
                for future in done_futures:
                    group = future_to_group.pop(future)
                    try:
                        results = future.result()
                    except Exception as exc:
                        detail = traceback.format_exc()
                        results = [
                            _failed_case_result(
                                case,
                                exc,
                                log_text=detail,
                            )
                            for case in group
                        ]
                    collect_group(group, results)

                while len(future_to_group) < worker_count:
                    if not submit_next_group():
                        break

    summary_df = pd.DataFrame(summary_rows)
    ranked = rank_summary(summary_df)
    ranked.to_csv(product_dir / f"{product}_box_pct_scan_summary.csv", index=False, encoding="utf-8-sig")

    return ranked


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Optimize BOX percentage settings for VA, MVA, BOX, BOX_day, BOX_reverse, or SMA backtests.")
    parser.add_argument(
        "--products",
        nargs="+",
        default=None,
        help="Product names from box_configs.json, or 'all'. Overrides --products-file.",
    )
    parser.add_argument(
        "--products-file",
        default=str(BASE_DIR / "BOX_OPT" / "box_strategy_products.txt"),
        help="TXT of products to scan when --products is omitted. First comma-separated field is used as product name.",
    )
    parser.add_argument("--start", type=float, default=3.0, help="Start BOX percentage.")
    parser.add_argument("--end", type=float, default=10.0, help="End BOX percentage.")
    parser.add_argument("--step", type=float, default=0.5, help="BOX percentage step.")
    parser.add_argument(
        "--strategy",
        default="BOX",
        type=normalize_strategy,
        choices=list(STRATEGY_PARAM_DIRS),
        help="Backtest strategy.",
    )
    parser.add_argument(
        "--strategies",
        nargs="+",
        default=["all"],
        help="Run multiple strategies. Use 'all' for BOX, BOX_day, VA, MVA, BOX_reverse, and SMA. Overrides --strategy.",
    )
    parser.add_argument(
        "--box-anchor-mode",
        choices=["manual", "auto"],
        default="auto",
        help="BOX anchor date source: auto uses earliest data date; manual uses box_configs.json.",
    )
    parser.add_argument(
        "--entry-modes",
        dest="entry_modes",
        nargs="+",
        default=["all"],
        help="Entry mode(s): all or one/more modes supported by the selected strategy.",
    )
    parser.add_argument(
        "--workers",
        default="auto",
        help="Parallel OPT workers: auto, 1, 2, 4, etc. Auto uses min(CPU-1, 20).",
    )
    parser.add_argument(
        "--engine",
        type=normalize_opt_engine,
        choices=list(OPT_ENGINES),
        default=OPT_ENGINE_V2,
        help="Strategy engine. V2 is the default; Legacy is retained as fallback.",
    )
    parser.add_argument(
        "--output-root",
        default=None,
        help=(
            "Run output folder. When omitted, a timestamp folder is created under "
            "BOX_OPT/runs/YYYYMMDD_HHMMSS. The strategy name is appended unless "
            "the folder already ends with the strategy name."
        ),
    )
    return parser.parse_args()


def requested_products_for_args(
    args: argparse.Namespace,
    configs: dict[str, dict[str, Any]],
    *,
    auto_from_strategy_params: bool,
) -> list[str] | None:
    if args.products is not None:
        return product_list(args.products, configs)
    if auto_from_strategy_params:
        return None
    return product_list(read_products_file(args.products_file), configs)


def run_strategy_scan(
    *,
    strategy: str,
    requested_products: list[str] | None,
    configs: dict[str, dict[str, Any]],
    pct_values: list[float],
    output_root_arg: str,
    box_anchor_mode: str,
    entry_modes: list[str] | None = None,
    workers: Any = "auto",
    engine: str = OPT_ENGINE_V2,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    strategy = normalize_strategy(strategy)
    engine = normalize_opt_engine(engine)
    scan_entry_modes = scan_entry_modes_for_strategy(strategy, entry_modes)
    worker_count = resolve_worker_count(workers)
    output_root = resolve_output_root(output_root_arg, strategy)
    output_root.mkdir(parents=True, exist_ok=True)

    products, missing_products = select_strategy_products(strategy, requested_products, configs)

    all_ranked: list[pd.DataFrame] = []
    failures: list[dict[str, str]] = []
    for product in missing_products:
        error = f"Missing strategy parameter file: {(BASE_DIR / STRATEGY_PARAM_DIRS[strategy] / f'{product}.txt').as_posix()}"
        failures.append(
            {
                "strategy": strategy,
                "engine": engine,
                "product": product,
                "error": error,
            }
        )
        if progress_callback is not None:
            for entry_mode in scan_entry_modes:
                for pct in pct_values:
                    progress_callback(
                        {
                            "event": "finish",
                            "strategy": strategy,
                            "product": product,
                            "box_pct": pct,
                            "label": pct_label(pct),
                            "entry_mode": entry_mode,
                            "status": "failed",
                            "error": error,
                        }
                    )
        failed_rows = failure_summary_rows(
            strategy=strategy,
            product=product,
            cfg=configs[product],
            pct_values=pct_values,
            output_root=output_root,
            box_anchor_mode=box_anchor_mode,
            error=error,
            entry_modes=scan_entry_modes,
            engine=engine,
        )
        for row in failed_rows:
            _write_case_failure(row, row, error)
        all_ranked.append(
            pd.DataFrame(failed_rows)
        )
        print(f"[{strategy}][{product}] skipped: {error}")

    for product in products:
        if stop_requested is not None and stop_requested():
            print(f"[{strategy}] stopped before {product}")
            break
        reported_pct_count = 0
        progress_cases = [
            (mode, pct)
            for pct in pct_values
            for mode in scan_entry_modes
        ]

        def product_progress(item: dict[str, Any]) -> None:
            nonlocal reported_pct_count

            if item.get("event") == "finish":
                reported_pct_count += 1
            if progress_callback is not None:
                progress_callback(item)

        try:
            ranked = run_product(
                product=product,
                cfg=configs[product],
                pct_values=pct_values,
                output_root=output_root,
                strategy=strategy,
                box_anchor_mode=box_anchor_mode,
                entry_modes=scan_entry_modes,
                workers=worker_count,
                engine=engine,
                progress_callback=product_progress if progress_callback is not None else None,
                stop_requested=stop_requested,
            )
            all_ranked.append(ranked)
            if not ranked.empty:
                best = ranked.iloc[0]
                best_mode = str(best.get("entry_mode", "")).strip()
                mode_text = f" entry_mode={best_mode}" if best_mode else ""
                print(
                    f"[{strategy}][{product}] best={best['label']}{mode_text} "
                    f"comp_ret={best['compounded_ret_pct']} "
                    f"pf={best['profit_factor']} "
                    f"max_dd={best['max_drawdown_pct']}"
                )
        except Exception as exc:
            error = str(exc)
            failures.append(
                {
                    "strategy": strategy,
                    "engine": engine,
                    "product": product,
                    "error": error,
                }
            )
            if progress_callback is not None:
                for entry_mode, pct in progress_cases[reported_pct_count:]:
                    progress_callback(
                        {
                            "event": "finish",
                            "strategy": strategy,
                            "product": product,
                            "box_pct": pct,
                            "label": pct_label(pct),
                            "entry_mode": entry_mode,
                            "status": "failed",
                            "error": error,
                        }
                    )
            failed_rows = failure_summary_rows(
                strategy=strategy,
                product=product,
                cfg=configs[product],
                pct_values=pct_values,
                output_root=output_root,
                box_anchor_mode=box_anchor_mode,
                error=error,
                entry_modes=scan_entry_modes,
                engine=engine,
            )
            for row in failed_rows:
                _write_case_failure(row, row, error)
            all_ranked.append(pd.DataFrame(failed_rows))
            print(f"[{strategy}][{product}] failed: {error}")

    if all_ranked:
        combined = pd.concat(all_ranked, ignore_index=True)
        combined.to_csv(output_root / "box_pct_scan_summary_all_products.csv", index=False, encoding="utf-8-sig")
    else:
        combined = pd.DataFrame()

    if failures:
        pd.DataFrame(failures).to_csv(output_root / "box_pct_scan_failures.csv", index=False, encoding="utf-8-sig")

    print(f"Wrote {strategy} optimization results to: {output_root.as_posix()}")
    return combined


def main() -> None:
    args = parse_args()
    strategies = parse_strategy_list(args.strategies, args.strategy)
    run_output_root = Path(args.output_root).resolve() if args.output_root else create_timestamp_run_root()

    configs = read_box_configs()
    values = pct_range(args.start, args.end, args.step)
    entry_modes = args.entry_modes
    if not values:
        raise ValueError("No BOX percentage values generated. Check --start/--end/--step.")

    multi_strategy_mode = args.strategies is not None
    requested_products = requested_products_for_args(
        args,
        configs,
        auto_from_strategy_params=multi_strategy_mode and args.products is None,
    )

    all_strategy_frames: list[pd.DataFrame] = []
    for strategy in strategies:
        combined = run_strategy_scan(
            strategy=strategy,
            requested_products=requested_products,
            configs=configs,
            pct_values=values,
            output_root_arg=str(run_output_root),
            box_anchor_mode=args.box_anchor_mode,
            entry_modes=entry_modes,
            workers=args.workers,
            engine=args.engine,
        )
        if not combined.empty:
            all_strategy_frames.append(combined)

    if multi_strategy_mode and all_strategy_frames:
        base_output_root = run_output_root
        base_output_root.mkdir(parents=True, exist_ok=True)
        all_strategies = pd.concat(all_strategy_frames, ignore_index=True)
        all_strategies.to_csv(
            base_output_root / "optimizer_all_strategies_summary.csv",
            index=False,
            encoding="utf-8-sig",
        )
        print(f"Wrote all-strategy summary to: {(base_output_root / 'optimizer_all_strategies_summary.csv').as_posix()}")


if __name__ == "__main__":
    main()
