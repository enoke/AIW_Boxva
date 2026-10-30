
import sys
import argparse
import pandas as pd

DATE_COL = "Date"

def normalize_date_csv(input_csv: str, output_csv: str, date_col: str = DATE_COL) -> tuple[int, int]:
    """
    將 CSV 中的 `date_col` 欄位轉為 'YYYY-MM-DD' 字串格式：
      - 已是 'YYYY-MM-DD' 者不更動
      - 其他可解析的時間（含時區/時分秒）會被轉為 'YYYY-MM-DD'
      - 無法解析者保留原值
    回傳 (converted_count, failed_count)
    """
    df = pd.read_csv(input_csv)
    if date_col not in df.columns:
        raise KeyError(f"找不到欄位 '{date_col}'")

    s = df[date_col].astype(str)
    # 已經是 YYYY-MM-DD 的
    mask_ok = s.str.match(r"^\d{4}-\d{2}-\d{2}$")

    # 需要轉換的
    to_fix = s[~mask_ok]
    # 解析為 datetime（一律視為 UTC 以避免 tz 混亂），失敗者為 NaT
    parsed = pd.to_datetime(to_fix, utc=True, errors="coerce", infer_datetime_format=True)

    # 轉為無時區，再輸出 YYYY-MM-DD 字串
    try:
        parsed = parsed.dt.tz_convert(None)
    except Exception:
        # 若本來就是 tz-naive，略過
        pass

    converted = parsed.dt.strftime("%Y-%m-%d")
    # 寫回 DataFrame（僅覆蓋成功解析的）
    ok_mask = parsed.notna()
    df.loc[to_fix.index[ok_mask], date_col] = converted[ok_mask].astype(str)

    # 保留解析失敗的原值（不覆蓋）
    df.to_csv(output_csv, index=False)

    converted_count = int(ok_mask.sum())
    failed_count = int((~ok_mask).sum())
    return converted_count, failed_count


def main():
    ap = argparse.ArgumentParser(description="Normalize CSV 'Date' column to YYYY-MM-DD")
    ap.add_argument("input_csv", help="輸入 CSV 路徑（需含 Date 欄位）")
    ap.add_argument("output_csv", help="輸出 CSV 路徑")
    ap.add_argument("--date-col", default=DATE_COL, help="日期欄位名稱（預設: Date）")
    args = ap.parse_args()

    conv, fail = normalize_date_csv(args.input_csv, args.output_csv, date_col=args.date_col)
    print(f"Converted: {conv}, Failed: {fail}")
    print(f"Saved to: {args.output_csv}")


if __name__ == "__main__":
    main()
