from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SOURCE_ROOT = BASE_DIR / "data_S" / "H1K_sources"
DATASET = "GLBX.MDP3"
SCHEMA = "ohlcv-1h"
TAIPEI_TIMEZONE = "Asia/Taipei"
OHLC_COLUMNS = ("Open", "High", "Low", "Close")
CANONICAL_COLUMNS = ("Date", "Open", "High", "Low", "Close", "Volume")


@dataclass(frozen=True)
class ProductSpec:
    key: str
    yahoo_filename: str
    databento_symbol: str
    dukascopy_instrument: str


PRODUCT_SPECS: dict[str, ProductSpec] = {
    "ES": ProductSpec("ES", "ES=F.csv", "ES.v.0", "USA500.IDX/USD"),
    "NQ": ProductSpec("NQ", "NQ=F.csv", "NQ.v.0", "USATECH.IDX/USD"),
    "YM": ProductSpec("YM", "YM=F.csv", "YM.v.0", "USA30.IDX/USD"),
    "RTY": ProductSpec("RTY", "RTY=F.csv", "RTY.v.0", "USSC2000.IDX/USD"),
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download ten years of Databento and Dukascopy H1 data, then compare it with local Yahoo CSV files."
    )
    parser.add_argument(
        "--providers",
        nargs="+",
        choices=("databento", "dukascopy"),
        default=["databento", "dukascopy"],
    )
    parser.add_argument(
        "--symbols",
        nargs="+",
        type=str.upper,
        choices=tuple(PRODUCT_SPECS),
        default=list(PRODUCT_SPECS),
    )
    parser.add_argument("--start", help="Inclusive ISO date/time. Defaults to ten years before --end.")
    parser.add_argument("--end", help="Exclusive ISO date/time. Defaults to the latest completed UTC hour.")
    parser.add_argument("--years", type=int, default=10)
    parser.add_argument("--download", action="store_true", help="Perform downloads after all safety checks.")
    parser.add_argument("--compare-only", action="store_true", help="Only compare files already on disk.")
    parser.add_argument(
        "--max-cost-usd",
        type=float,
        help="Required for Databento downloads. The estimated cost must not exceed this value.",
    )
    parser.add_argument("--base-dir", type=Path, default=BASE_DIR)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--max-retries", type=int, default=7)
    parser.add_argument("--no-resume", action="store_true", help="Redownload matching yearly chunks.")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args(argv)
    if args.years <= 0:
        parser.error("--years must be positive")
    if args.max_cost_usd is not None and args.max_cost_usd < 0:
        parser.error("--max-cost-usd must be non-negative")
    if args.download and "databento" in args.providers and args.max_cost_usd is None:
        parser.error("--max-cost-usd is required when downloading Databento data")
    if args.download and args.compare_only:
        parser.error("--download and --compare-only cannot be used together")
    return args


def _as_utc_timestamp(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def resolve_date_range(
    args: argparse.Namespace,
    *,
    now: pd.Timestamp | None = None,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    if args.end:
        end = _as_utc_timestamp(args.end)
    else:
        current = _as_utc_timestamp(now if now is not None else pd.Timestamp.now(tz="UTC"))
        end = current.floor("h")
    if args.start:
        start = _as_utc_timestamp(args.start)
    else:
        start = end - pd.DateOffset(years=int(args.years))
    if start >= end:
        raise ValueError("start must be earlier than end")
    return start, end


def iter_year_chunks(
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    cursor = _as_utc_timestamp(start)
    end_utc = _as_utc_timestamp(end)
    chunks: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    while cursor < end_utc:
        boundary = pd.Timestamp(year=cursor.year + 1, month=1, day=1, tz="UTC")
        chunk_end = min(boundary, end_utc)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end
    return chunks


def _chunk_name(start: pd.Timestamp, end: pd.Timestamp) -> str:
    return f"{start.strftime('%Y%m%dT%H%M%SZ')}_{end.strftime('%Y%m%dT%H%M%SZ')}"


def _find_column(columns: Iterable[Any], *names: str) -> Any | None:
    lookup = {str(column).strip().lower(): column for column in columns}
    for name in names:
        found = lookup.get(name.strip().lower())
        if found is not None:
            return found
    return None


def normalize_ohlcv(
    frame: pd.DataFrame | None,
    *,
    date_candidates: Sequence[str] = ("Date", "ts_event", "timestamp", "Datetime"),
    preserve_columns: Sequence[str] = (),
) -> pd.DataFrame:
    output_columns = list(CANONICAL_COLUMNS) + list(preserve_columns)
    if frame is None or frame.empty:
        return pd.DataFrame(columns=output_columns)

    df = frame.copy()
    if not isinstance(df.index, pd.RangeIndex):
        index_name = str(df.index.name or "index")
        if index_name not in df.columns:
            df = df.reset_index()

    date_column = _find_column(df.columns, *date_candidates, "index")
    if date_column is None:
        raise ValueError("OHLCV data does not contain a timestamp column")

    out = pd.DataFrame()
    out["Date"] = pd.to_datetime(df[date_column], errors="coerce", utc=True).dt.tz_convert(TAIPEI_TIMEZONE)
    for target in OHLC_COLUMNS:
        source = _find_column(df.columns, target, target.lower())
        if source is None:
            raise ValueError(f"OHLCV data is missing {target}")
        out[target] = pd.to_numeric(df[source], errors="coerce")
    volume_source = _find_column(df.columns, "Volume", "volume")
    out["Volume"] = (
        pd.to_numeric(df[volume_source], errors="coerce").fillna(0.0)
        if volume_source is not None
        else 0.0
    )
    for column in preserve_columns:
        source = _find_column(df.columns, column)
        out[column] = df[source].values if source is not None else pd.NA

    out = out.dropna(subset=["Date", *OHLC_COLUMNS]).copy()
    valid = np.ones(len(out), dtype=bool)
    for column in OHLC_COLUMNS:
        valid &= np.isfinite(out[column].to_numpy(dtype=float))
        valid &= out[column].to_numpy(dtype=float) != 0
    out = out.loc[valid]
    return (
        out.sort_values("Date")
        .drop_duplicates(subset=["Date"], keep="last")
        .reset_index(drop=True)
        .loc[:, output_columns]
    )


def normalize_databento_frame(frame: pd.DataFrame | None) -> pd.DataFrame:
    return normalize_ohlcv(frame, preserve_columns=("instrument_id",))


def normalize_dukascopy_frame(frame: pd.DataFrame | None) -> pd.DataFrame:
    return normalize_ohlcv(frame, date_candidates=("timestamp", "Date", "ts_event", "index"))


def filter_utc_interval(
    frame: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> pd.DataFrame:
    if frame.empty:
        return frame.copy()
    dates = pd.to_datetime(frame["Date"], errors="coerce", utc=True)
    mask = (dates >= _as_utc_timestamp(start)) & (dates < _as_utc_timestamp(end))
    return frame.loc[mask].reset_index(drop=True)


def combine_dukascopy_mid(
    bid_frame: pd.DataFrame | None,
    ask_frame: pd.DataFrame | None,
) -> pd.DataFrame:
    bid = normalize_dukascopy_frame(bid_frame)
    ask = normalize_dukascopy_frame(ask_frame)
    if bid.empty or ask.empty:
        return pd.DataFrame(columns=[*CANONICAL_COLUMNS, "BidVolume", "AskVolume"])

    merged = bid.merge(ask, on="Date", how="inner", suffixes=("_bid", "_ask"))
    out = pd.DataFrame({"Date": merged["Date"]})
    for column in OHLC_COLUMNS:
        out[column] = (merged[f"{column}_bid"] + merged[f"{column}_ask"]) / 2.0
    out["BidVolume"] = merged["Volume_bid"]
    out["AskVolume"] = merged["Volume_ask"]
    out["Volume"] = (out["BidVolume"] + out["AskVolume"]) / 2.0
    return out.loc[:, [*CANONICAL_COLUMNS, "BidVolume", "AskVolume"]]


def _write_csv_atomic(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    frame.to_csv(temporary, index=False, date_format="%Y-%m-%d %H:%M:%S%z")
    temporary.replace(path)


def read_source_csv(path: Path, *, preserve_columns: Sequence[str] = ()) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=[*CANONICAL_COLUMNS, *preserve_columns])
    return normalize_ohlcv(pd.read_csv(path), preserve_columns=preserve_columns)


def _merge_chunk_files(
    chunk_paths: Sequence[Path],
    output_path: Path,
    *,
    preserve_columns: Sequence[str] = (),
) -> pd.DataFrame:
    frames = [read_source_csv(path, preserve_columns=preserve_columns) for path in chunk_paths if path.exists()]
    frames = [frame for frame in frames if not frame.empty]
    if not frames:
        merged = pd.DataFrame(columns=[*CANONICAL_COLUMNS, *preserve_columns])
    else:
        merged = normalize_ohlcv(pd.concat(frames, ignore_index=True), preserve_columns=preserve_columns)
    _write_csv_atomic(merged, output_path)
    return merged


def load_databento_module() -> Any:
    try:
        import databento as db
    except ImportError as exc:
        raise RuntimeError("databento is not installed; run: py -3.12 -m pip install databento") from exc
    return db


def load_dukascopy_module() -> Any:
    try:
        import dukascopy_python
    except ImportError as exc:
        raise RuntimeError(
            "dukascopy-python is not installed; run: py -3.12 -m pip install \"dukascopy-python>=4.0.1,<5\""
        ) from exc
    return dukascopy_python


def estimate_databento_cost(
    client: Any,
    specs: Sequence[ProductSpec],
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> float:
    value = client.metadata.get_cost(
        dataset=DATASET,
        symbols=[spec.databento_symbol for spec in specs],
        schema=SCHEMA,
        stype_in="continuous",
        start=start.isoformat(),
        end=end.isoformat(),
    )
    return float(value)


def enforce_cost_limit(estimated_cost: float, max_cost_usd: float | None) -> None:
    if max_cost_usd is None:
        raise ValueError("--max-cost-usd is required for a Databento download")
    if not math.isfinite(estimated_cost) or estimated_cost < 0:
        raise ValueError(f"Invalid Databento cost estimate: {estimated_cost!r}")
    if estimated_cost > max_cost_usd:
        raise RuntimeError(
            f"Databento estimated cost ${estimated_cost:.4f} exceeds --max-cost-usd ${max_cost_usd:.4f}"
        )


def download_databento_product(
    client: Any,
    spec: ProductSpec,
    start: pd.Timestamp,
    end: pd.Timestamp,
    output_root: Path,
    *,
    resume: bool = True,
) -> dict[str, Any]:
    provider_root = output_root / "databento"
    chunks_root = provider_root / "chunks" / spec.key
    raw_root = provider_root / "raw" / spec.key
    chunk_paths: list[Path] = []
    downloaded = 0
    skipped = 0

    for chunk_start, chunk_end in iter_year_chunks(start, end):
        name = _chunk_name(chunk_start, chunk_end)
        csv_path = chunks_root / f"{name}.csv"
        raw_path = raw_root / f"{name}.dbn.zst"
        chunk_paths.append(csv_path)
        if resume and csv_path.exists():
            skipped += 1
            continue

        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.unlink(missing_ok=True)
        store = client.timeseries.get_range(
            dataset=DATASET,
            symbols=[spec.databento_symbol],
            schema=SCHEMA,
            stype_in="continuous",
            start=chunk_start.isoformat(),
            end=chunk_end.isoformat(),
            path=str(raw_path),
        )
        normalized = filter_utc_interval(normalize_databento_frame(store.to_df()), chunk_start, chunk_end)
        _write_csv_atomic(normalized, csv_path)
        downloaded += 1

    output_path = provider_root / spec.yahoo_filename
    merged = _merge_chunk_files(chunk_paths, output_path, preserve_columns=("instrument_id",))
    return {
        "provider": "databento",
        "symbol": spec.key,
        "output_path": str(output_path),
        "rows": int(len(merged)),
        "downloaded_chunks": downloaded,
        "skipped_chunks": skipped,
    }


def _dukascopy_fetch(
    module: Any,
    *,
    instrument: str,
    side: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
    max_retries: int,
    debug: bool,
) -> pd.DataFrame:
    offer_side = module.OFFER_SIDE_BID if side == "bid" else module.OFFER_SIDE_ASK
    return module.fetch(
        instrument,
        module.INTERVAL_HOUR_1,
        offer_side,
        start.to_pydatetime(),
        end.to_pydatetime(),
        max_retries=max_retries,
        debug=debug,
    )


def download_dukascopy_product(
    module: Any,
    spec: ProductSpec,
    start: pd.Timestamp,
    end: pd.Timestamp,
    output_root: Path,
    *,
    resume: bool = True,
    max_retries: int = 7,
    debug: bool = False,
) -> dict[str, Any]:
    provider_root = output_root / "dukascopy"
    chunks_root = provider_root / "chunks" / spec.key
    chunk_paths: list[Path] = []
    downloaded = 0
    skipped = 0

    for chunk_start, chunk_end in iter_year_chunks(start, end):
        name = _chunk_name(chunk_start, chunk_end)
        csv_path = chunks_root / f"{name}.csv"
        chunk_paths.append(csv_path)
        if resume and csv_path.exists():
            skipped += 1
            continue

        bid = _dukascopy_fetch(
            module,
            instrument=spec.dukascopy_instrument,
            side="bid",
            start=chunk_start,
            end=chunk_end,
            max_retries=max_retries,
            debug=debug,
        )
        ask = _dukascopy_fetch(
            module,
            instrument=spec.dukascopy_instrument,
            side="ask",
            start=chunk_start,
            end=chunk_end,
            max_retries=max_retries,
            debug=debug,
        )
        mid = filter_utc_interval(combine_dukascopy_mid(bid, ask), chunk_start, chunk_end)
        _write_csv_atomic(mid, csv_path)
        downloaded += 1

    output_path = provider_root / spec.yahoo_filename
    merged = _merge_chunk_files(
        chunk_paths,
        output_path,
        preserve_columns=("BidVolume", "AskVolume"),
    )
    return {
        "provider": "dukascopy",
        "symbol": spec.key,
        "output_path": str(output_path),
        "rows": int(len(merged)),
        "downloaded_chunks": downloaded,
        "skipped_chunks": skipped,
    }


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _series_metrics(left: pd.Series, right: pd.Series) -> dict[str, Any]:
    left_values = pd.to_numeric(left, errors="coerce").to_numpy(dtype=float)
    right_values = pd.to_numeric(right, errors="coerce").to_numpy(dtype=float)
    valid = np.isfinite(left_values) & np.isfinite(right_values)
    if not valid.any():
        return {
            "count": 0,
            "mean_abs_diff": None,
            "median_abs_diff": None,
            "p95_abs_diff": None,
            "max_abs_diff": None,
            "equal_ratio": None,
            "correlation": None,
        }
    left_values = left_values[valid]
    right_values = right_values[valid]
    absolute = np.abs(left_values - right_values)
    correlation = None
    if len(left_values) > 1 and np.std(left_values) > 0 and np.std(right_values) > 0:
        correlation = _safe_float(np.corrcoef(left_values, right_values)[0, 1])
    return {
        "count": int(len(absolute)),
        "mean_abs_diff": _safe_float(np.mean(absolute)),
        "median_abs_diff": _safe_float(np.median(absolute)),
        "p95_abs_diff": _safe_float(np.quantile(absolute, 0.95)),
        "max_abs_diff": _safe_float(np.max(absolute)),
        "equal_ratio": _safe_float(np.mean(np.isclose(left_values, right_values, rtol=0.0, atol=1e-9))),
        "correlation": correlation,
    }


def _date_text(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    return pd.Timestamp(value).isoformat()


def _coverage(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {
            "rows": 0,
            "start": None,
            "end": None,
            "gap_count": 0,
            "gap_hours": 0.0,
            "volume_present_ratio": None,
            "volume_nonzero_ratio": None,
        }
    dates = pd.to_datetime(frame["Date"], errors="coerce", utc=True).dropna().sort_values()
    differences = dates.diff().dropna()
    gaps = differences[differences > pd.Timedelta(hours=1)]
    volume = pd.to_numeric(frame["Volume"], errors="coerce")
    return {
        "rows": int(len(frame)),
        "start": _date_text(dates.iloc[0]),
        "end": _date_text(dates.iloc[-1]),
        "gap_count": int(len(gaps)),
        "gap_hours": _safe_float((gaps / pd.Timedelta(hours=1)).sum()) or 0.0,
        "volume_present_ratio": _safe_float(volume.notna().mean()),
        "volume_nonzero_ratio": _safe_float(volume.fillna(0).ne(0).mean()),
    }


def databento_roll_timestamps(frame: pd.DataFrame) -> list[pd.Timestamp]:
    if frame.empty or "instrument_id" not in frame.columns:
        return []
    ordered = frame.sort_values("Date").copy()
    ids = ordered["instrument_id"].astype("string")
    changed = ids.notna() & ids.shift().notna() & ids.ne(ids.shift())
    return [pd.Timestamp(value) for value in ordered.loc[changed, "Date"]]


def _roll_window_mask(
    dates: pd.Series,
    roll_timestamps: Sequence[pd.Timestamp],
    *,
    hours: int = 24,
) -> pd.Series:
    mask = pd.Series(False, index=dates.index)
    normalized_dates = pd.to_datetime(dates, errors="coerce", utc=True)
    for timestamp in roll_timestamps:
        roll = _as_utc_timestamp(timestamp)
        mask |= (normalized_dates >= roll - pd.Timedelta(hours=hours)) & (
            normalized_dates <= roll + pd.Timedelta(hours=hours)
        )
    return mask


def compare_frames(
    left: pd.DataFrame,
    right: pd.DataFrame,
    *,
    left_name: str,
    right_name: str,
    include_volume: bool,
    roll_timestamps: Sequence[pd.Timestamp] = (),
) -> tuple[dict[str, Any], pd.DataFrame]:
    left_clean = normalize_ohlcv(
        left,
        preserve_columns=("instrument_id",) if "instrument_id" in left.columns else (),
    )
    right_clean = normalize_ohlcv(
        right,
        preserve_columns=("instrument_id",) if "instrument_id" in right.columns else (),
    )
    left_clean["Date"] = pd.to_datetime(left_clean["Date"], utc=True)
    right_clean["Date"] = pd.to_datetime(right_clean["Date"], utc=True)
    merged = left_clean.merge(
        right_clean,
        on="Date",
        how="outer",
        suffixes=(f"_{left_name}", f"_{right_name}"),
        indicator=True,
    ).sort_values("Date")
    merged["roll_window"] = _roll_window_mask(merged["Date"], roll_timestamps).to_numpy()
    overlap = merged.loc[merged["_merge"] == "both"].copy()

    metric_columns = list(OHLC_COLUMNS) + (["Volume"] if include_volume else [])
    metrics: dict[str, Any] = {}
    for column in metric_columns:
        left_column = f"{column}_{left_name}"
        right_column = f"{column}_{right_name}"
        if left_column in overlap.columns and right_column in overlap.columns:
            metrics[column] = _series_metrics(overlap[left_column], overlap[right_column])
            overlap[f"{column}_diff"] = overlap[left_column] - overlap[right_column]
            overlap[f"{column}_abs_diff"] = overlap[f"{column}_diff"].abs()
            merged[f"{column}_diff"] = merged[left_column] - merged[right_column]
            merged[f"{column}_abs_diff"] = merged[f"{column}_diff"].abs()

    direction_ratio = None
    if not overlap.empty:
        left_direction = np.sign(
            overlap[f"Close_{left_name}"].to_numpy(dtype=float)
            - overlap[f"Open_{left_name}"].to_numpy(dtype=float)
        )
        right_direction = np.sign(
            overlap[f"Close_{right_name}"].to_numpy(dtype=float)
            - overlap[f"Open_{right_name}"].to_numpy(dtype=float)
        )
        direction_ratio = _safe_float(np.mean(left_direction == right_direction))

    non_roll = overlap.loc[~overlap["roll_window"]]
    roll_window = overlap.loc[overlap["roll_window"]]
    non_roll_metrics: dict[str, Any] = {}
    roll_window_metrics: dict[str, Any] = {}
    if roll_timestamps:
        for column in OHLC_COLUMNS:
            non_roll_metrics[column] = _series_metrics(
                non_roll[f"{column}_{left_name}"],
                non_roll[f"{column}_{right_name}"],
            )
            roll_window_metrics[column] = _series_metrics(
                roll_window[f"{column}_{left_name}"],
                roll_window[f"{column}_{right_name}"],
            )

    summary = {
        "left": left_name,
        "right": right_name,
        "left_coverage": _coverage(left_clean),
        "right_coverage": _coverage(right_clean),
        "overlap_rows": int(len(overlap)),
        "left_only_rows": int((merged["_merge"] == "left_only").sum()),
        "right_only_rows": int((merged["_merge"] == "right_only").sum()),
        "direction_match_ratio": direction_ratio,
        "volume_compared": bool(include_volume),
        "metrics": metrics,
        "roll_event_count": int(len(roll_timestamps)),
        "roll_window_rows": int(overlap["roll_window"].sum()) if not overlap.empty else 0,
        "non_roll_metrics": non_roll_metrics,
        "roll_window_metrics": roll_window_metrics,
    }
    merged["Date"] = pd.to_datetime(merged["Date"], utc=True).dt.tz_convert(TAIPEI_TIMEZONE)
    return summary, merged.reset_index(drop=True)


def _json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return _safe_float(value)
    if pd.isna(value) if not isinstance(value, (str, bytes)) else False:
        return None
    return value


def _summary_rows(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for product, comparisons in report.get("comparisons", {}).items():
        for pair, summary in comparisons.items():
            close = summary.get("metrics", {}).get("Close", {})
            rows.append(
                {
                    "product": product,
                    "comparison": pair,
                    "overlap_rows": summary.get("overlap_rows"),
                    "left_only_rows": summary.get("left_only_rows"),
                    "right_only_rows": summary.get("right_only_rows"),
                    "close_mean_abs_diff": close.get("mean_abs_diff"),
                    "close_p95_abs_diff": close.get("p95_abs_diff"),
                    "close_max_abs_diff": close.get("max_abs_diff"),
                    "close_correlation": close.get("correlation"),
                    "direction_match_ratio": summary.get("direction_match_ratio"),
                    "roll_event_count": summary.get("roll_event_count"),
                    "volume_compared": summary.get("volume_compared"),
                }
            )
    return rows


def build_comparison_report(
    specs: Sequence[ProductSpec],
    *,
    base_dir: Path,
    output_root: Path,
    report_dir: Path,
) -> dict[str, Any]:
    report: dict[str, Any] = {"created_at": datetime.now(timezone.utc).isoformat(), "comparisons": {}, "errors": []}
    for spec in specs:
        yahoo_path = base_dir / "data_S" / "H1K" / spec.yahoo_filename
        databento_path = output_root / "databento" / spec.yahoo_filename
        dukascopy_path = output_root / "dukascopy" / spec.yahoo_filename
        sources: dict[str, pd.DataFrame] = {}
        for name, path, preserve in (
            ("current", yahoo_path, ()),
            ("databento", databento_path, ("instrument_id",)),
            ("dukascopy", dukascopy_path, ("BidVolume", "AskVolume")),
        ):
            if path.exists():
                try:
                    sources[name] = read_source_csv(path, preserve_columns=preserve)
                except Exception as exc:
                    report["errors"].append(f"{spec.key} {name}: {exc}")

        comparisons: dict[str, Any] = {}
        pairs = (
            ("databento", "current", True),
            ("dukascopy", "current", False),
            ("databento", "dukascopy", False),
        )
        for left_name, right_name, include_volume in pairs:
            if left_name not in sources or right_name not in sources:
                continue
            roll_source = sources["databento"] if "databento" in (left_name, right_name) else pd.DataFrame()
            roll_timestamps = databento_roll_timestamps(roll_source)
            summary, differences = compare_frames(
                sources[left_name],
                sources[right_name],
                left_name=left_name,
                right_name=right_name,
                include_volume=include_volume,
                roll_timestamps=roll_timestamps,
            )
            pair_name = f"{left_name}_vs_{right_name}"
            comparisons[pair_name] = summary
            _write_csv_atomic(differences, report_dir / f"{spec.key}_{pair_name}.csv")
        report["comparisons"][spec.key] = comparisons

    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / "summary.json"
    json_path.write_text(json.dumps(_json_ready(report), ensure_ascii=False, indent=2), encoding="utf-8")
    pd.DataFrame(_summary_rows(report)).to_csv(report_dir / "summary.csv", index=False)
    report["report_dir"] = str(report_dir)
    return report


def _new_report_dir(output_root: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return output_root / "reports" / stamp


def run(args: argparse.Namespace) -> dict[str, Any]:
    base_dir = Path(args.base_dir).resolve()
    output_root = Path(args.output_root).resolve() if args.output_root else base_dir / "data_S" / "H1K_sources"
    specs = [PRODUCT_SPECS[key] for key in args.symbols]
    start, end = resolve_date_range(args)
    result: dict[str, Any] = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "products": [asdict(spec) for spec in specs],
        "providers": list(args.providers),
        "downloads": [],
        "errors": [],
    }

    if not args.compare_only and "databento" in args.providers:
        try:
            db = load_databento_module()
            client = db.Historical()
            estimated_cost = estimate_databento_cost(client, specs, start, end)
            result["databento_estimated_cost_usd"] = estimated_cost
            print(f"Databento estimated cost: ${estimated_cost:.4f}")
            if args.download:
                enforce_cost_limit(estimated_cost, args.max_cost_usd)
                for spec in specs:
                    try:
                        item = download_databento_product(
                            client,
                            spec,
                            start,
                            end,
                            output_root,
                            resume=not args.no_resume,
                        )
                        result["downloads"].append(item)
                        print(f"Databento {spec.key}: {item['rows']} rows -> {item['output_path']}")
                    except Exception as exc:
                        message = f"Databento {spec.key}: {exc}"
                        result["errors"].append(message)
                        print(message, file=sys.stderr)
        except Exception as exc:
            message = f"Databento: {exc}"
            result["errors"].append(message)
            print(message, file=sys.stderr)

    if not args.compare_only and args.download and "dukascopy" in args.providers:
        try:
            module = load_dukascopy_module()
            for spec in specs:
                try:
                    item = download_dukascopy_product(
                        module,
                        spec,
                        start,
                        end,
                        output_root,
                        resume=not args.no_resume,
                        max_retries=args.max_retries,
                        debug=args.debug,
                    )
                    result["downloads"].append(item)
                    print(f"Dukascopy {spec.key}: {item['rows']} rows -> {item['output_path']}")
                except Exception as exc:
                    message = f"Dukascopy {spec.key}: {exc}"
                    result["errors"].append(message)
                    print(message, file=sys.stderr)
        except Exception as exc:
            message = f"Dukascopy: {exc}"
            result["errors"].append(message)
            print(message, file=sys.stderr)

    report = build_comparison_report(
        specs,
        base_dir=base_dir,
        output_root=output_root,
        report_dir=_new_report_dir(output_root),
    )
    result["comparison_report"] = report
    print(f"Comparison report: {report['report_dir']}")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    result = run(args)
    return 1 if result.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
