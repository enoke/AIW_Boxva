from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


BASE_DIR = Path(__file__).resolve().parents[1]
BOX_OPT_DIR = BASE_DIR / "BOX_OPT"
BOX_DAY_DIR = BASE_DIR / "BOX_day"
ENTRY_MODE = "dva_retest"
KNOWN_ENTRY_MODE_DIRS = {ENTRY_MODE, "box_edge_retest", "breakout_no_retest"}
REPORT_PATH = BOX_OPT_DIR / "migration_box_day_dva_retest_report.csv"


@dataclass
class MovePlan:
    kind: str
    source: Path
    target: Path
    status: str = "planned"
    detail: str = ""


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def ensure_safe_workspace_path(path: Path) -> None:
    if not is_within(path, BASE_DIR):
        raise ValueError(f"Refusing to touch path outside workspace: {path}")


def is_legacy_box_day_output(path: Path) -> bool:
    name = path.name
    return (
        path.is_dir()
        and "_BOX_PCT_" in name
        and not name.endswith(f"_{ENTRY_MODE}")
        and not name.endswith("_box_edge_retest")
        and not name.endswith("_breakout_no_retest")
    )


def pct_run_dirs(runs_dir: Path) -> Iterable[Path]:
    if not runs_dir.exists() or not runs_dir.is_dir():
        return []
    return (
        child
        for child in runs_dir.iterdir()
        if child.is_dir() and child.name not in KNOWN_ENTRY_MODE_DIRS
    )


def collect_move_plans() -> list[MovePlan]:
    plans: list[MovePlan] = []

    if BOX_DAY_DIR.exists():
        for source in BOX_DAY_DIR.iterdir():
            if is_legacy_box_day_output(source):
                plans.append(
                    MovePlan(
                        kind="box_day_output_dir",
                        source=source,
                        target=source.with_name(f"{source.name}_{ENTRY_MODE}"),
                    )
                )

    opt_box_day_roots: list[Path] = []
    direct_root = BOX_OPT_DIR / "BOX_day"
    if direct_root.exists():
        opt_box_day_roots.append(direct_root)

    runs_root = BOX_OPT_DIR / "runs"
    if runs_root.exists():
        for run_dir in runs_root.iterdir():
            box_day_root = run_dir / "BOX_day"
            if box_day_root.exists():
                opt_box_day_roots.append(box_day_root)

    for box_day_root in opt_box_day_roots:
        for product_dir in box_day_root.iterdir():
            runs_dir = product_dir / "runs"
            for source in pct_run_dirs(runs_dir):
                plans.append(
                    MovePlan(
                        kind="opt_box_day_run_dir",
                        source=source,
                        target=runs_dir / ENTRY_MODE / source.name,
                    )
                )

    for plan in plans:
        ensure_safe_workspace_path(plan.source)
        ensure_safe_workspace_path(plan.target)
        if not plan.source.exists():
            plan.status = "missing"
            plan.detail = "source does not exist"
        elif plan.target.exists():
            plan.status = "conflict"
            plan.detail = "target already exists; not overwriting"

    return plans


def read_csv_dicts(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    for encoding in ("utf-8-sig", "utf-8", "cp950"):
        try:
            with path.open("r", encoding=encoding, newline="") as f:
                reader = csv.DictReader(f)
                fieldnames = list(reader.fieldnames or [])
                rows = [dict(row) for row in reader]
            return fieldnames, rows
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("csv", b"", 0, 1, f"cannot decode {path}")


def write_csv_dicts(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def replace_path_value(value: str, move_pairs: list[tuple[Path, Path]]) -> str:
    out = str(value or "")
    if not out:
        return out
    for source, target in move_pairs:
        replacements = (
            (source.as_posix(), target.as_posix()),
            (str(source), str(target)),
        )
        for old, new in replacements:
            if old in out:
                out = out.replace(old, new)
    return out


def migrate_legacy_box_day_path_value(value: str) -> str:
    out = str(value or "")
    if not out or "BOX_day" not in out:
        return out

    parts = out.replace("\\", "/").split("/")
    try:
        idx = parts.index("BOX_day")
    except ValueError:
        return out

    if idx + 1 >= len(parts):
        return out

    # BASE/BOX_day/SP_BOX_PCT_5_0 -> BASE/BOX_day/SP_BOX_PCT_5_0_dva_retest
    output_name = parts[idx + 1]
    if (
        "_BOX_PCT_" in output_name
        and not output_name.endswith(f"_{ENTRY_MODE}")
        and not output_name.endswith("_box_edge_retest")
        and not output_name.endswith("_breakout_no_retest")
    ):
        parts[idx + 1] = f"{output_name}_{ENTRY_MODE}"
        return "/".join(parts)

    # BASE/BOX_OPT/runs/<ts>/BOX_day/SP/runs/5pct
    # -> BASE/BOX_OPT/runs/<ts>/BOX_day/SP/runs/dva_retest/5pct
    if idx + 3 < len(parts) and parts[idx + 2] == "runs":
        run_child = parts[idx + 3]
        if run_child not in KNOWN_ENTRY_MODE_DIRS:
            parts.insert(idx + 3, ENTRY_MODE)
            return "/".join(parts)

    return out


def row_is_box_day(row: dict[str, str]) -> bool:
    strategy = str(row.get("strategy", "")).strip()
    if strategy == "BOX_day":
        return True
    return any("BOX_day" in str(row.get(col, "")) for col in ("source_output_dir", "boxed_output_dir", "source"))


def update_summary_csv(path: Path, move_pairs: list[tuple[Path, Path]], apply: bool) -> str:
    fieldnames, rows = read_csv_dicts(path)
    changed = False
    if "entry_mode" not in fieldnames:
        fieldnames.append("entry_mode")
        for row in rows:
            row.setdefault("entry_mode", "")
        changed = True

    for row in rows:
        if row_is_box_day(row) and not str(row.get("entry_mode", "")).strip():
            row["entry_mode"] = ENTRY_MODE
            changed = True
        for col in ("source_output_dir", "boxed_output_dir"):
            if col in fieldnames:
                updated = replace_path_value(row.get(col, ""), move_pairs)
                updated = migrate_legacy_box_day_path_value(updated)
                if updated != row.get(col, ""):
                    row[col] = updated
                    changed = True

    if changed and apply:
        write_csv_dicts(path, fieldnames, rows)
    return "updated" if changed else "unchanged"


def update_trade_csv(path: Path, apply: bool) -> str:
    fieldnames, rows = read_csv_dicts(path)
    changed = False
    if "entry_mode" not in fieldnames:
        fieldnames.append("entry_mode")
        changed = True

    for row in rows:
        if not str(row.get("entry_mode", "")).strip():
            row["entry_mode"] = ENTRY_MODE
            changed = True

    if changed and apply:
        write_csv_dicts(path, fieldnames, rows)
    return "updated" if changed else "unchanged"


def summary_csv_paths() -> list[Path]:
    if not BOX_OPT_DIR.exists():
        return []
    patterns = (
        "**/box_pct_scan_summary_all_products.csv",
        "**/*_box_pct_scan_summary.csv",
        "**/optimizer_all_strategies_summary.csv",
    )
    paths: set[Path] = set()
    for pattern in patterns:
        paths.update(BOX_OPT_DIR.glob(pattern))
    return sorted(paths)


def trade_csv_paths() -> list[Path]:
    paths: set[Path] = set()
    if BOX_DAY_DIR.exists():
        paths.update(BOX_DAY_DIR.glob("*_dva_retest/all_symbols_trades.csv"))
        paths.update(BOX_DAY_DIR.glob("*_dva_retest/trades_out_box_day.csv"))
    if BOX_OPT_DIR.exists():
        paths.update(BOX_OPT_DIR.glob("**/BOX_day/*/runs/dva_retest/*/all_symbols_trades.csv"))
        paths.update(BOX_OPT_DIR.glob("**/BOX_day/*/runs/dva_retest/*/trades_out_box_day.csv"))
    return sorted(paths)


def write_report(rows: list[dict[str, str]]) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["action", "kind", "source", "target", "status", "detail"]
    with REPORT_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def migrate(apply: bool) -> list[dict[str, str]]:
    plans = collect_move_plans()
    successful_pairs: list[tuple[Path, Path]] = []
    report_rows: list[dict[str, str]] = []

    for plan in plans:
        status = plan.status
        detail = plan.detail
        if status == "planned":
            if apply:
                plan.target.parent.mkdir(parents=True, exist_ok=True)
                plan.source.rename(plan.target)
                status = "moved"
            else:
                status = "dry_run"
            successful_pairs.append((plan.source, plan.target))
        report_rows.append(
            {
                "action": "move_dir",
                "kind": plan.kind,
                "source": plan.source.as_posix(),
                "target": plan.target.as_posix(),
                "status": status,
                "detail": detail,
            }
        )

    for path in summary_csv_paths():
        ensure_safe_workspace_path(path)
        try:
            status = update_summary_csv(path, successful_pairs, apply)
            detail = ""
        except Exception as exc:
            status = "failed"
            detail = str(exc)
        report_rows.append(
            {
                "action": "update_summary_csv",
                "kind": "summary_csv",
                "source": path.as_posix(),
                "target": path.as_posix(),
                "status": status if apply else f"dry_run_{status}",
                "detail": detail,
            }
        )

    for path in trade_csv_paths():
        ensure_safe_workspace_path(path)
        try:
            status = update_trade_csv(path, apply)
            detail = ""
        except Exception as exc:
            status = "failed"
            detail = str(exc)
        report_rows.append(
            {
                "action": "update_trade_csv",
                "kind": "trade_csv",
                "source": path.as_posix(),
                "target": path.as_posix(),
                "status": status if apply else f"dry_run_{status}",
                "detail": detail,
            }
        )

    if apply:
        write_report(report_rows)
    return report_rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrate legacy BOX_day OPT output folders to entry_mode=dva_retest layout.")
    parser.add_argument("--apply", action="store_true", help="Actually move folders and update CSV files. Default is dry-run.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = migrate(apply=bool(args.apply))
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    summary = ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"{mode}: {summary}")
    if args.apply:
        print(f"Report: {REPORT_PATH.as_posix()}")
    else:
        print("Dry-run only; no files were moved or written.")


if __name__ == "__main__":
    main()
