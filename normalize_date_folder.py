
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Normalize 'Date' columns across all CSV files in a folder.

Usage examples:
  python normalize_date_folder.py --input ./data --output ./data_clean
  python normalize_date_folder.py --input ./data --inplace --recursive
  python normalize_date_folder.py --input ./data --date-col Date

Behavior:
- Converts values like "2018-01-19 00:00:00+00:00" -> "2018-01-19"
- Leaves already-correct "YYYY-MM-DD" values unchanged
- If a CSV has no Date column, it is copied as-is to the output (and reported)
- Writes a summary CSV report listing per-file results

Notes:
- By default, writes to an output directory (non-destructive). Use --inplace to overwrite.
- With --recursive, processes CSVs in subfolders too (preserves relative paths under output dir).
"""
from __future__ import annotations
import argparse
import csv
import shutil
from pathlib import Path
from typing import Tuple, List, Dict

import pandas as pd

def normalize_date_series(s: pd.Series) -> Tuple[pd.Series, int, int]:
    """
    Normalize a pandas Series of date strings to 'YYYY-MM-DD'.
    Returns (new_series, converted_count, failed_count).
    """
    s = s.astype(str)
    # Already good format
    mask_ok = s.str.match(r"^\d{4}-\d{2}-\d{2}$")
    to_fix = s[~mask_ok]

    # Parse with UTC to avoid tz issues
    parsed = pd.to_datetime(to_fix, utc=True, errors="coerce", infer_datetime_format=True)

    # Drop tz to naive
    try:
        parsed = parsed.dt.tz_convert(None)
    except Exception:
        pass

    converted = parsed.dt.strftime("%Y-%m-%d")
    ok_mask = parsed.notna()

    # Start with original
    out = s.copy()
    out.loc[to_fix.index[ok_mask]] = converted[ok_mask].astype(str)

    converted_count = int(ok_mask.sum())
    failed_count = int((~ok_mask).sum())
    return out, converted_count, failed_count


def process_csv_file(src: Path, dst: Path, date_col: str = "Date") -> Dict[str, int | str]:
    """
    Process a single CSV file; write to dst. Returns a dict for reporting.
    If Date column missing, copy file as-is.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)

    # Try UTF-8 then cp950 for TW Windows csv
    encodings = ["utf-8", "cp950"]
    last_err = None
    for enc in encodings:
        try:
            df = pd.read_csv(src, encoding=enc)
            used_encoding = enc
            break
        except Exception as e:
            last_err = e
    else:
        # Could not read; copy and report error
        shutil.copy2(src, dst)
        return {
            "file": str(src),
            "status": "read_error",
            "rows": 0,
            "converted": 0,
            "failed": 0,
            "notes": str(last_err),
        }

    if date_col not in df.columns:
        # No Date column; just copy as is
        shutil.copy2(src, dst)
        return {
            "file": str(src),
            "status": "no_date_col",
            "rows": int(len(df)),
            "converted": 0,
            "failed": 0,
            "notes": f"kept; encoding={used_encoding}",
        }

    # Normalize
    new_s, conv, fail = normalize_date_series(df[date_col])
    df[date_col] = new_s

    # Write out (keep same encoding if possible; default to utf-8)
    out_encoding = "utf-8"
    try:
        df.to_csv(dst, index=False, encoding=out_encoding)
    except Exception:
        # Fallback: try cp950
        out_encoding = "cp950"
        df.to_csv(dst, index=False, encoding=out_encoding)

    return {
        "file": str(src),
        "status": "ok",
        "rows": int(len(df)),
        "converted": int(conv),
        "failed": int(fail),
        "notes": f"read={used_encoding}, write={out_encoding}",
    }


def main():
    ap = argparse.ArgumentParser(description="Normalize Date column (YYYY-MM-DD) for all CSVs in a folder.")
    ap.add_argument("--input", required=True, help="資料夾路徑（包含 CSV 檔）")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--output", help="輸出資料夾（預設：<input>/cleaned）")
    group.add_argument("--inplace", action="store_true", help="直接覆寫原始檔案（謹慎使用）")
    ap.add_argument("--date-col", default="Date", help="日期欄位名稱（預設：Date）")
    ap.add_argument("--recursive", action="store_true", help="是否遞迴處理子資料夾")
    args = ap.parse_args()

    in_dir = Path(args.input).expanduser().resolve()
    if not in_dir.is_dir():
        raise FileNotFoundError(f"輸入資料夾不存在：{in_dir}")

    if args.inplace:
        out_dir = in_dir
    else:
        out_dir = Path(args.output).expanduser().resolve() if args.output else in_dir / "cleaned"
        out_dir.mkdir(parents=True, exist_ok=True)

    pattern = "**/*.csv" if args.recursive else "*.csv"
    files = list(in_dir.glob(pattern))

    report: List[Dict[str, str | int]] = []
    for src in files:
        # Preserve relative path
        rel = src.relative_to(in_dir)
        dst = (out_dir / rel) if not args.inplace else src
        info = process_csv_file(src, dst, date_col=args.date_col)
        report.append(info)
        print(f"[{info['status']}] {src} -> {dst}  (rows={info['rows']} conv={info['converted']} fail={info['failed']})")

    # Write summary report
    report_path = (out_dir if not args.inplace else in_dir) / "normalize_date_report.csv"
    pd.DataFrame(report).to_csv(report_path, index=False, quoting=csv.QUOTE_MINIMAL, encoding="utf-8")
    print(f"Report saved to: {report_path}")
    print("Done.")


if __name__ == "__main__":
    main()
