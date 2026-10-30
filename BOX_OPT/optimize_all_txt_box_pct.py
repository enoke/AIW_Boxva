from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
import traceback
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import Box.Box_generator as box_generator  # noqa: E402
import Box.VA_detector as va_detector  # noqa: E402
import VA.breakouter as breakouter  # noqa: E402
import VA.VA_strategy_breakout as va_breakout  # noqa: E402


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


def safe_name(value: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", value).strip() or "symbol"


def read_symbols(path: Path) -> list[str]:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return [line.strip() for line in f if line.strip()]


def load_json(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_price_csv(src: Path, dst: Path) -> Path:
    df = pd.read_csv(src)
    if "Date" not in df.columns:
        raise ValueError(f"{src} does not contain Date column")
    date_text = df["Date"].astype(str).str.extract(r"(\d{4}-\d{2}-\d{2})", expand=False)
    dates = pd.to_datetime(date_text, format="%Y-%m-%d", errors="coerce")
    if dates.isna().any():
        bad_count = int(dates.isna().sum())
        raise ValueError(f"{src} has {bad_count} unparseable Date values")
    df["Date"] = dates.dt.strftime("%Y-%m-%d")
    dst.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(dst, index=False, encoding="utf-8-sig")
    return dst


def load_box_configs() -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    path = BASE_DIR / "stock_data" / "box_configs.json"
    if not path.exists():
        return {}, {}
    payload = load_json(path)
    products = payload.get("products", payload) if isinstance(payload, dict) else {}
    if not isinstance(products, dict):
        return {}, {}
    symbol_to_product: dict[str, str] = {}
    for product, cfg in products.items():
        if not isinstance(cfg, dict):
            continue
        symbol = str(cfg.get("symbol", "")).strip()
        if symbol:
            symbol_to_product[symbol] = str(product)
    return symbol_to_product, products


def normalize_entry_modes(value: Any) -> list[str]:
    if value is None:
        return ["breakout", "retest"]
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return ["breakout", "retest"]


def zero_stats() -> dict[str, Any]:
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


def clean_stats(raw: dict[str, Any]) -> dict[str, Any]:
    stats = zero_stats()
    for key in stats:
        value = raw.get(key)
        if value is None or (isinstance(value, float) and np.isnan(value)):
            continue
        stats[key] = value
    return stats


def sort_and_rank(results_df: pd.DataFrame, min_trades: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    if results_df.empty:
        return results_df, pd.DataFrame()

    ok = results_df[results_df["status"].eq("ok")].copy()
    ok["trades"] = pd.to_numeric(ok["trades"], errors="coerce").fillna(0).astype(int)
    ok = ok[ok["trades"] >= int(min_trades)].copy()
    if ok.empty:
        return results_df, pd.DataFrame()

    ranked_frames: list[pd.DataFrame] = []
    for _, group in ok.groupby("symbol", sort=False):
        ranked = group.copy()
        metric_sources = {
            "compounded_ret_pct": "rank_compounded_ret",
            "profit_factor": "rank_profit_factor",
            "max_drawdown_pct": "rank_max_drawdown",
            "sum_pnl_pct": "rank_sum_pnl",
        }
        for metric, rank_col in metric_sources.items():
            values = ranked[metric].replace("inf", np.inf)
            values = pd.to_numeric(values, errors="coerce").fillna(0.0)
            ranked[rank_col] = values.rank(ascending=False, method="min").astype(int)
        ranked["overall_score"] = (
            ranked["rank_compounded_ret"]
            + ranked["rank_profit_factor"]
            + ranked["rank_max_drawdown"]
            + ranked["rank_sum_pnl"]
        )
        ranked = ranked.sort_values(
            ["overall_score", "rank_compounded_ret", "box_pct"],
            ascending=[True, True, True],
        ).reset_index(drop=True)
        ranked_frames.append(ranked)

    ranked_all = pd.concat(ranked_frames, ignore_index=True)
    best = ranked_all.groupby("symbol", sort=False).head(1).reset_index(drop=True)
    return ranked_all, best


def write_table(df: pd.DataFrame, csv_path: Path) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")


def resolve_symbol_settings(
    symbol: str,
    *,
    para_template: str,
    anchor_date: str,
    initial_state: str,
    use_product_configs: bool,
    symbol_to_product: dict[str, str],
    product_configs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    product = symbol_to_product.get(symbol) if use_product_configs else None
    box_source = "default"
    para_source = Path(para_template).stem

    box_anchor_date = anchor_date
    box_initial_state = initial_state
    if product and isinstance(product_configs.get(product), dict):
        cfg = product_configs[product]
        box_anchor_date = str(cfg.get("anchor_date", anchor_date))
        box_initial_state = str(cfg.get("initial_state", initial_state)).strip().lower() or initial_state
        box_source = product

    product_para = BASE_DIR / "VA_para" / f"{product}.txt" if product else None
    if product_para is not None and product_para.exists():
        para_path = product_para
        para_source = product or para_source
    else:
        para_path = BASE_DIR / "VA_para" / para_template

    if not para_path.exists():
        raise FileNotFoundError(f"missing VA parameter template: {para_path}")

    return {
        "product": product or "",
        "box_source": box_source,
        "para_source": para_source,
        "para_path": para_path,
        "base_cfg": load_json(para_path),
        "anchor_date": box_anchor_date,
        "initial_state": box_initial_state,
    }


def run_symbol(
    symbol: str,
    *,
    symbol_index: int,
    symbol_count: int,
    pct_values: list[float],
    output_root: Path,
    para_template: str,
    anchor_date: str,
    initial_state: str,
    use_product_configs: bool,
    symbol_to_product: dict[str, str],
    product_configs: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    daily_csv = BASE_DIR / "data_S" / "DK" / f"{symbol}.csv"
    weekly_csv = BASE_DIR / "data_S" / "WK" / f"{symbol}.csv"
    symbol_dir = output_root / safe_name(symbol)
    prep_dir = symbol_dir / "_prepared"
    boxes_dir = symbol_dir / "boxes"
    prep_dir.mkdir(parents=True, exist_ok=True)
    boxes_dir.mkdir(parents=True, exist_ok=True)

    if not daily_csv.exists() or not weekly_csv.exists():
        missing = []
        if not daily_csv.exists():
            missing.append(str(daily_csv))
        if not weekly_csv.exists():
            missing.append(str(weekly_csv))
        failures.append({"symbol": symbol, "stage": "load_csv", "error": "missing " + "; ".join(missing)})
        print(f"[{symbol_index}/{symbol_count}] {symbol} missing csv", flush=True)
        return rows, failures

    try:
        daily_work_csv = normalize_price_csv(daily_csv, prep_dir / "DK_normalized.csv")
        weekly_work_csv = normalize_price_csv(weekly_csv, prep_dir / "WK_normalized.csv")
    except Exception as exc:
        failures.append(
            {
                "symbol": symbol,
                "stage": "normalize_csv",
                "error": str(exc),
                "traceback": traceback.format_exc(),
            }
        )
        print(f"[FAIL] {symbol} normalize_csv: {exc}", flush=True)
        return rows, failures

    settings = resolve_symbol_settings(
        symbol,
        para_template=para_template,
        anchor_date=anchor_date,
        initial_state=initial_state,
        use_product_configs=use_product_configs,
        symbol_to_product=symbol_to_product,
        product_configs=product_configs,
    )
    base_cfg = settings["base_cfg"]
    entry_modes = normalize_entry_modes(base_cfg.get("entry_modes"))

    print(
        f"[{symbol_index}/{symbol_count}] {symbol} "
        f"para={settings['para_source']} box_source={settings['box_source']}",
        flush=True,
    )

    try:
        detector = va_detector.TurnDetector(va_detector.TurnDetectorConfig(value_scheme="classic"))
        _, weekly_turns, _ = detector.detect_daily_weekly_from_csvs(
            daily_csv=str(daily_work_csv),
            weekly_csv=str(weekly_work_csv),
        )
        weekly_va_csv = prep_dir / "W_VA.csv"
        weekly_turns.to_csv(weekly_va_csv, index=False, encoding="utf-8-sig")
        recorder = breakouter.WeeklyVABreakoutRecorder(max_gap_weeks=None)
        breakouts_df = recorder.build_breakouts(
            va_csv=str(weekly_va_csv),
            weekly_csv=str(weekly_work_csv),
            only_broken=True,
        )
    except Exception as exc:
        failures.append(
            {
                "symbol": symbol,
                "stage": "prepare_va",
                "error": str(exc),
                "traceback": traceback.format_exc(),
            }
        )
        print(f"[FAIL] {symbol} prepare_va: {exc}", flush=True)
        return rows, failures

    valid_cfg_fields = {f.name for f in dataclasses.fields(va_breakout.BreakoutSummaryBacktestConfig)}

    for pct in pct_values:
        label = pct_label(pct)
        row: dict[str, Any] = {
            "symbol": symbol,
            "product": settings["product"],
            "box_pct": pct,
            "label": label,
            "box_h_fraction": pct / 100.0,
            "anchor_date": settings["anchor_date"],
            "initial_state": settings["initial_state"],
            "box_source": settings["box_source"],
            "para_source": settings["para_source"],
            "entry_modes": ",".join(entry_modes),
            "status": "ok",
            "error": "",
        }
        try:
            engine = box_generator.BoxEngine(
                anchor_date=settings["anchor_date"],
                box_h=pct,
                box_size_mode="percent",
                initial_state=settings["initial_state"],
            )
            boxes_day, _ = engine.build_from_csv(str(daily_work_csv))
            boxes_week, _ = engine.build_from_csv(str(weekly_work_csv))
            boxes_day_csv = boxes_dir / f"{pct_slug(pct)}pct_day_boxes.csv"
            boxes_week_csv = boxes_dir / f"{pct_slug(pct)}pct_week_boxes.csv"
            pd.DataFrame([b.__dict__ for b in boxes_day]).to_csv(boxes_day_csv, index=False, encoding="utf-8-sig")
            pd.DataFrame([b.__dict__ for b in boxes_week]).to_csv(boxes_week_csv, index=False, encoding="utf-8-sig")

            trades_frames: list[pd.DataFrame] = []
            for entry_mode in entry_modes:
                cfg_raw = deepcopy(base_cfg)
                cfg_raw.pop("entry_modes", None)
                cfg_raw["symbol"] = symbol
                cfg_raw["entry_mode"] = entry_mode
                cfg_clean = {k: v for k, v in cfg_raw.items() if k in valid_cfg_fields}
                cfg_obj = va_breakout.BreakoutSummaryBacktestConfig(**cfg_clean)
                box_tf = str(getattr(cfg_obj, "box_tf", "day")).lower()
                boxes_csv = boxes_week_csv if box_tf == "week" else boxes_day_csv
                backtester = va_breakout.BreakoutSummaryBacktester(cfg_obj)
                trades = backtester.run(
                    breakouts_summary=breakouts_df,
                    daily_csv=str(daily_work_csv),
                    weekly_csv=str(weekly_work_csv),
                    boxes_csv=str(boxes_csv),
                    start_date=None,
                    end_date=None,
                )
                if isinstance(trades, pd.DataFrame) and not trades.empty:
                    trades = trades.copy()
                    trades["entry_mode"] = entry_mode
                    trades_frames.append(trades)

            combined_trades = pd.concat(trades_frames, ignore_index=True) if trades_frames else pd.DataFrame()
            stats = clean_stats(va_breakout.summarize_trades(combined_trades))
            row.update(stats)
            print(
                f"  {symbol:12s} {label:>4s} "
                f"trades={int(row['trades']):3d} "
                f"comp={float(row['compounded_ret_pct']):8.2f} "
                f"pf={row['profit_factor']}",
                flush=True,
            )
        except Exception as exc:
            row.update(zero_stats())
            row["status"] = "failed"
            row["error"] = str(exc)
            failures.append(
                {
                    "symbol": symbol,
                    "stage": f"pct_{label}",
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                }
            )
            print(f"[FAIL] {symbol} {label}: {exc}", flush=True)
        rows.append(row)

    return rows, failures


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Find best percent BOX size for symbols in stock_data/ALL.txt.")
    parser.add_argument("--txt", default=str(BASE_DIR / "stock_data" / "ALL.txt"))
    parser.add_argument("--output-root", default=str(BASE_DIR / "BOX_OPT" / "ALL_TXT_box_pct"))
    parser.add_argument("--start", type=float, default=3.0)
    parser.add_argument("--end", type=float, default=6.0)
    parser.add_argument("--step", type=float, default=0.5)
    parser.add_argument("--para-template", default="SP.txt")
    parser.add_argument("--anchor-date", default="2018-02-16")
    parser.add_argument("--initial-state", choices=["up", "down"], default="up")
    parser.add_argument("--min-trades", type=int, default=1)
    parser.add_argument("--limit", type=int, default=0, help="Optional symbol limit for smoke tests.")
    parser.add_argument("--no-product-configs", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    txt_path = Path(args.txt).resolve()
    output_root = Path(args.output_root).resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    symbols = read_symbols(txt_path)
    if args.limit and args.limit > 0:
        symbols = symbols[: args.limit]
    pct_values = pct_range(args.start, args.end, args.step)
    if not symbols:
        raise ValueError(f"No symbols found in {txt_path}")
    if not pct_values:
        raise ValueError("No percentage values generated.")

    symbol_to_product, product_configs = load_box_configs()
    all_rows: list[dict[str, Any]] = []
    all_failures: list[dict[str, Any]] = []
    for idx, symbol in enumerate(symbols, start=1):
        rows, failures = run_symbol(
            symbol,
            symbol_index=idx,
            symbol_count=len(symbols),
            pct_values=pct_values,
            output_root=output_root,
            para_template=args.para_template,
            anchor_date=args.anchor_date,
            initial_state=args.initial_state,
            use_product_configs=not args.no_product_configs,
            symbol_to_product=symbol_to_product,
            product_configs=product_configs,
        )
        all_rows.extend(rows)
        all_failures.extend(failures)

    results_df = pd.DataFrame(all_rows)
    failures_df = pd.DataFrame(all_failures)
    ranked_df, best_df = sort_and_rank(results_df, min_trades=args.min_trades)

    write_table(
        results_df,
        output_root / "all_box_pct_scan_results.csv",
    )
    write_table(
        ranked_df,
        output_root / "all_box_pct_scan_ranked.csv",
    )
    write_table(
        best_df,
        output_root / "best_box_pct_by_symbol.csv",
    )
    if not failures_df.empty:
        write_table(failures_df, output_root / "box_pct_scan_failures.csv")

    print(f"Wrote results to: {output_root.as_posix()}", flush=True)
    if not best_df.empty:
        cols = ["symbol", "label", "trades", "compounded_ret_pct", "profit_factor", "max_drawdown_pct"]
        print(best_df[cols].to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
