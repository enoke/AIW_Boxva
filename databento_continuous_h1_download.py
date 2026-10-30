from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

import pandas as pd

import historical_h1_compare_probe as shared


BASE_DIR = Path(__file__).resolve().parent
DATASET = shared.DATASET
SCHEMA = shared.SCHEMA

PRODUCT_SPECS: dict[str, shared.ProductSpec] = {
    "SP": shared.ProductSpec("SP", "ES=F.csv", "ES.v.0", ""),
    "NQ": shared.ProductSpec("NQ", "NQ=F.csv", "NQ.v.0", ""),
    "DOW": shared.ProductSpec("DOW", "YM=F.csv", "YM.v.0", ""),
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Download Databento volume-based continuous SP/NQ/DOW H1 futures data "
            "and compare it with local Yahoo H1 CSV files."
        )
    )
    parser.add_argument(
        "--symbols",
        nargs="+",
        type=str.upper,
        choices=tuple(PRODUCT_SPECS),
        default=list(PRODUCT_SPECS),
    )
    parser.add_argument("--start", help="Inclusive ISO date/time. Defaults to the dataset start.")
    parser.add_argument("--end", help="Exclusive ISO date/time. Defaults to the latest completed hour.")
    parser.add_argument("--download", action="store_true", help="Download after the cost safety check.")
    parser.add_argument("--compare-only", action="store_true", help="Compare files already on disk.")
    parser.add_argument(
        "--max-cost-usd",
        type=float,
        help="Required for downloads. Estimated cost must not exceed this amount.",
    )
    parser.add_argument("--base-dir", type=Path, default=BASE_DIR)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--no-resume", action="store_true", help="Redownload existing yearly chunks.")
    args = parser.parse_args(argv)

    if args.max_cost_usd is not None and args.max_cost_usd < 0:
        parser.error("--max-cost-usd must be non-negative")
    if args.download and args.max_cost_usd is None:
        parser.error("--max-cost-usd is required when downloading Databento data")
    if args.download and args.compare_only:
        parser.error("--download and --compare-only cannot be used together")
    return args


def get_dataset_available_range(
    client: Any,
    *,
    dataset: str = DATASET,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    payload = client.metadata.get_dataset_range(dataset=dataset)
    if not isinstance(payload, Mapping) or not payload.get("start") or not payload.get("end"):
        raise ValueError(f"Databento returned an invalid dataset range: {payload!r}")
    start = shared._as_utc_timestamp(payload["start"])
    end = shared._as_utc_timestamp(payload["end"])
    if start >= end:
        raise ValueError(f"Databento dataset range is empty: {start.isoformat()}..{end.isoformat()}")
    return start, end


def resolve_date_range(
    args: argparse.Namespace,
    available_start: pd.Timestamp,
    available_end: pd.Timestamp,
    *,
    now: pd.Timestamp | None = None,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    dataset_start = shared._as_utc_timestamp(available_start)
    dataset_end = shared._as_utc_timestamp(available_end)
    current = shared._as_utc_timestamp(now if now is not None else pd.Timestamp.now(tz="UTC"))
    latest_completed_hour = current.floor("h")

    requested_start = shared._as_utc_timestamp(args.start) if args.start else dataset_start
    requested_end = shared._as_utc_timestamp(args.end) if args.end else dataset_end
    start = max(requested_start, dataset_start)
    end = min(requested_end, dataset_end, latest_completed_hour).floor("h")
    if start >= end:
        raise ValueError(
            "Requested range does not overlap completed Databento data: "
            f"{start.isoformat()}..{end.isoformat()}"
        )
    return start, end


def estimate_download_cost(
    client: Any,
    specs: Sequence[shared.ProductSpec],
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> float:
    return shared.estimate_databento_cost(client, specs, start, end)


def download_continuous_product(
    client: Any,
    spec: shared.ProductSpec,
    start: pd.Timestamp,
    end: pd.Timestamp,
    output_root: Path,
    *,
    resume: bool = True,
) -> dict[str, Any]:
    return shared.download_databento_product(
        client,
        spec,
        start,
        end,
        output_root,
        resume=resume,
    )


def _new_report_dir(output_root: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return output_root / "reports" / f"databento_continuous_{stamp}"


def build_comparison_report(
    specs: Sequence[shared.ProductSpec],
    *,
    base_dir: Path,
    output_root: Path,
    report_dir: Path,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset": DATASET,
        "schema": SCHEMA,
        "comparisons": {},
        "missing": [],
        "errors": [],
        "report_dir": str(report_dir),
    }

    for spec in specs:
        databento_path = output_root / "databento" / spec.yahoo_filename
        current_path = base_dir / "data_S" / "H1K" / spec.yahoo_filename
        missing = [
            str(path)
            for path in (databento_path, current_path)
            if not path.exists()
        ]
        if missing:
            report["missing"].append({"product": spec.key, "paths": missing})
            report["comparisons"][spec.key] = {}
            continue

        try:
            databento = shared.read_source_csv(
                databento_path,
                preserve_columns=("instrument_id",),
            )
            current = shared.read_source_csv(current_path)
            rolls = shared.databento_roll_timestamps(databento)
            summary, differences = shared.compare_frames(
                databento,
                current,
                left_name="databento",
                right_name="current",
                include_volume=True,
                roll_timestamps=rolls,
            )
            summary.update(
                {
                    "product": spec.key,
                    "databento_symbol": spec.databento_symbol,
                    "databento_path": str(databento_path),
                    "current_path": str(current_path),
                }
            )
            report["comparisons"][spec.key] = {"databento_vs_current": summary}
            shared._write_csv_atomic(
                differences,
                report_dir / f"{spec.key}_databento_vs_current.csv",
            )
        except Exception as exc:
            report["comparisons"][spec.key] = {}
            report["errors"].append(f"{spec.key}: {exc}")

    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "summary.json").write_text(
        json.dumps(shared._json_ready(report), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    pd.DataFrame(shared._summary_rows(report)).to_csv(report_dir / "summary.csv", index=False)
    return report


def _write_run_result(result: Mapping[str, Any], report_dir: Path) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "run.json").write_text(
        json.dumps(shared._json_ready(dict(result)), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def run(
    args: argparse.Namespace,
    *,
    client: Any | None = None,
    now: pd.Timestamp | None = None,
) -> dict[str, Any]:
    base_dir = Path(args.base_dir).resolve()
    output_root = (
        Path(args.output_root).resolve()
        if args.output_root
        else base_dir / "data_S" / "H1K_sources"
    )
    specs = [PRODUCT_SPECS[key] for key in args.symbols]
    result: dict[str, Any] = {
        "dataset": DATASET,
        "schema": SCHEMA,
        "products": [asdict(spec) for spec in specs],
        "download_requested": bool(args.download),
        "compare_only": bool(args.compare_only),
        "downloads": [],
        "errors": [],
    }

    if not args.compare_only:
        try:
            if client is None:
                db = shared.load_databento_module()
                client = db.Historical()
            available_start, available_end = get_dataset_available_range(client)
            start, end = resolve_date_range(
                args,
                available_start,
                available_end,
                now=now,
            )
            result.update(
                {
                    "dataset_start": available_start.isoformat(),
                    "dataset_end": available_end.isoformat(),
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                }
            )
            estimated_cost = estimate_download_cost(client, specs, start, end)
            result["estimated_cost_usd"] = estimated_cost
            print(
                f"Databento available range: {available_start.isoformat()} .. "
                f"{available_end.isoformat()}"
            )
            print(f"Effective range: {start.isoformat()} .. {end.isoformat()}")
            print(f"Estimated cost: ${estimated_cost:.4f}")

            if args.download:
                shared.enforce_cost_limit(estimated_cost, args.max_cost_usd)
                for spec in specs:
                    try:
                        item = download_continuous_product(
                            client,
                            spec,
                            start,
                            end,
                            output_root,
                            resume=not args.no_resume,
                        )
                        result["downloads"].append(item)
                        print(
                            f"{spec.key} ({spec.databento_symbol}): "
                            f"{item['rows']} rows -> {item['output_path']}"
                        )
                    except Exception as exc:
                        message = f"{spec.key}: {exc}"
                        result["errors"].append(message)
                        print(message, file=sys.stderr)
        except Exception as exc:
            message = f"Databento: {exc}"
            result["errors"].append(message)
            print(message, file=sys.stderr)

    report_dir = _new_report_dir(output_root)
    report = build_comparison_report(
        specs,
        base_dir=base_dir,
        output_root=output_root,
        report_dir=report_dir,
    )
    result["comparison_report"] = report
    result["errors"].extend(report["errors"])
    _write_run_result(result, report_dir)
    print(f"Comparison report: {report_dir}")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    result = run(args)
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
