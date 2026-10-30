from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from typing import Any

import entry_modes as em

from strategy_v2.comparison import (
    compare_trade_frames,
    run_legacy_strategy,
    run_v2_strategy,
    write_comparison_result,
)
from strategy_v2.context import build_strategy_context
from strategy_v2.registry import (
    STRATEGY_SPECS,
    load_config_mapping,
    normalize_strategy_name,
    strategy_spec,
)


BASE_DIR = Path(__file__).resolve().parent


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare independent Strategy V2 classes with legacy strategies."
    )
    parser.add_argument("--base-dir", default=str(BASE_DIR))
    parser.add_argument("--product", default="SP")
    parser.add_argument("--strategies", nargs="+", default=["all"])
    parser.add_argument("--entry-modes", nargs="+", default=["all"])
    parser.add_argument("--atol", type=float, default=1e-10)
    parser.add_argument("--output-root", default=None)
    return parser.parse_args(argv)


def _strategy_names(values: list[str]) -> list[str]:
    if any(str(value).strip().lower() == "all" for value in values):
        return list(STRATEGY_SPECS)
    names: list[str] = []
    for value in values:
        name = normalize_strategy_name(value)
        if name not in names:
            names.append(name)
    return names


def _entry_modes(strategy: str, values: list[str]) -> list[str]:
    if any(str(value).strip().lower() == "all" for value in values):
        return list(strategy_spec(strategy).entry_modes)
    return em.normalize_entry_modes(strategy, values, allow_all=False)


def _load_product_config(base_dir: Path, product: str) -> dict[str, Any]:
    path = base_dir / "stock_data" / "box_configs.json"
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    products = payload.get("products", payload)
    if product not in products:
        raise KeyError(f"Product {product!r} not found in {path}")
    value = products[product]
    if not isinstance(value, dict):
        raise ValueError(f"Product {product!r} in {path} must be an object")
    return value


def _run_root(args: argparse.Namespace) -> Path:
    if args.output_root:
        root = Path(args.output_root)
    else:
        root = (
            Path(args.base_dir)
            / "strategy_v2_comparison"
            / "runs"
            / datetime.now().strftime("%Y%m%d_%H%M%S")
        )
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    base_dir = Path(args.base_dir).resolve()
    product_cfg = _load_product_config(base_dir, args.product)
    output_root = _run_root(args)
    strategy_names = _strategy_names(args.strategies)
    total = 0
    passed = 0
    failed = 0
    run_rows: list[dict[str, Any]] = []

    for strategy in strategy_names:
        mapping, config_path = load_config_mapping(base_dir, strategy, args.product)
        box_h = mapping.get("box_h", product_cfg.get("box_h"))
        if box_h is None:
            raise ValueError(
                f"No box_h in {config_path} or stock_data/box_configs.json"
            )
        context = build_strategy_context(
            base_dir=base_dir,
            product=args.product,
            anchor_date=str(product_cfg["anchor_date"]),
            box_h=box_h,
            initial_state=str(product_cfg["initial_state"]),
            box_size_mode=str(
                mapping.get(
                    "box_size_mode", product_cfg.get("box_size_mode", "percent")
                )
            ),
            max_gap_weeks=8,
        )

        for entry_mode in _entry_modes(strategy, args.entry_modes):
            total += 1
            case_dir = output_root / strategy / entry_mode
            summary: dict[str, Any] = {
                "product": args.product,
                "strategy": strategy,
                "entry_mode": entry_mode,
                "config_path": str(config_path),
            }
            try:
                legacy = run_legacy_strategy(
                    strategy,
                    mapping,
                    context,
                    entry_mode=entry_mode,
                    work_dir=case_dir / "_legacy_work",
                )
                v2 = run_v2_strategy(
                    strategy,
                    mapping,
                    context,
                    entry_mode=entry_mode,
                )
                comparison, differences = compare_trade_frames(
                    legacy, v2, atol=args.atol
                )
                summary.update(comparison)
                summary["status"] = "passed" if comparison["equal"] else "different"
                write_comparison_result(
                    case_dir,
                    legacy=legacy,
                    v2=v2,
                    summary=summary,
                    differences=differences,
                )
                if comparison["equal"]:
                    passed += 1
                    print(
                        f"[PASS] {strategy}/{entry_mode}: "
                        f"{comparison['legacy_rows']} trades"
                    )
                else:
                    failed += 1
                    print(
                        f"[DIFF] {strategy}/{entry_mode}: "
                        f"{comparison['difference_count']} differences"
                    )
            except Exception as exc:
                failed += 1
                summary.update({"equal": False, "status": "error", "error": str(exc)})
                case_dir.mkdir(parents=True, exist_ok=True)
                with (case_dir / "comparison_summary.json").open(
                    "w", encoding="utf-8"
                ) as handle:
                    json.dump(summary, handle, ensure_ascii=False, indent=2)
                print(f"[ERROR] {strategy}/{entry_mode}: {exc}")
            run_rows.append(summary)

    run_summary = {
        "product": args.product,
        "total": total,
        "passed": passed,
        "failed": failed,
        "equal": failed == 0,
        "cases": run_rows,
    }
    with (output_root / "run_summary.json").open("w", encoding="utf-8") as handle:
        json.dump(run_summary, handle, ensure_ascii=False, indent=2, default=str)
    print(f"Comparison output: {output_root}")
    print(f"Result: {passed}/{total} passed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
