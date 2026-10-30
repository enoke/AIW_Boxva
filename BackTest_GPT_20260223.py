import yfinance as yf
import os
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import mplfinance as mpf
import numpy as np
import talib
import re
from datetime import datetime,timedelta
import copy
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
from typing import Iterable, Tuple, Optional, Dict, Any
import json
import dataclasses
from copy import deepcopy
from itertools import product
import Box.Box_generator
import Box.VA_detector
import Box.BoxVA_strategy
import Box.BoxVA_strategy_boxloop
import Box.BoxDay_strategy
import Box.Box_reverse_strategy
import VA.VA_strategy
import VA.VA_strategy_breakout
import VA.breakouter
import Box.WVA_breakout_DVA_tp
import VAS.VAS_strategy
import MVA.MVA_strategy
import SMA.SMA_strategy
import entry_modes as em


def _to_tz_naive_timestamp(value) -> pd.Timestamp:
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return pd.NaT
    if getattr(ts, "tzinfo", None) is not None:
        return ts.tz_localize(None)
    return ts


def _normalize_datetime_series(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values.map(_to_tz_naive_timestamp), errors="coerce")


# Load the CSV file
#file_path = '/mnt/data/2330.csv'
#data = pd.read_csv(file_path)

# Display the first few rows of the dataset to understand its structure
#data.head()
# Convert Date column to datetime
#data['Date'] = pd.to_datetime(data['Date'])

# Display the identified W-bottoms and M-tops
#w_bottoms, m_tops
class VV_data():
    def __init__(self):
        self.Rsi5=0
        self.OC_value=0
        self.Post_value=0
        self.Date=''
        self.tsi=0
        self.Vol5=0
        self.stock=""
        self.Sma5=""
        self.Sma10=""
        self.Sma20=""
        self.Close=""
        self.Buyin=""
        self.Sellout=""
        self.Gain=""

class collectdata():
    def __init__(self, txt="Crypto.txt", strategy=" ", d_entry=False, A_period=" ", B_period=" ", exit_mode="",ma_num=20,percent=0.02,gap_week=0, base_dir: Optional[str] = None):
        base_path = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent
        self.address_dir=base_path.as_posix()
        self.DK_folder=self.address_dir+"/data_S/DK"
        self.H1K_folder=self.address_dir+"/data_S/H1K"
        self.H4K_folder=self.address_dir+"/data_S/H4K"
        self.WK_folder=self.address_dir+"/data_S/WK"
        self.MK_folder=self.address_dir+"/data_S/MK"
        self.BoxVA_para=self.address_dir+"/BoxVA_para"
        self.BoxDay_para=self.address_dir+"/BoxDay_para"
        self.BoxReverse_para=self.address_dir+"/BoxReverse_para"
        self.VA_para=self.address_dir+"/VA_para"
        self.MVA_para=self.address_dir+"/MVA_para"
        self.SMA_para=self.address_dir+"/SMA_para"
        self.TWII_wk_csv=self.address_dir+"/data_S/WK/^TWII.csv"
        self.txt=txt
        self.json=Path(self.txt).stem
        self.strategy=strategy
        self.d_entry=d_entry
        self.A_period=A_period
        self.B_period=B_period
        self.exit_mode=exit_mode
        self.ma_num=ma_num
        self.percent=percent
        self.gap_week=gap_week
        self.stock_id_data=self.address_dir+"/"+"stock_data"+"/"+self.txt
        self.box_config_data=self.address_dir+"/"+"stock_data"+"/"+"box_configs.json"
        #self.stock_id_data="C:/Users/HFLAB/Desktop/MRAM/AIW20241126/AIW/ETF50.txt"
        self.stock_id=[]
        self.strategy_config_override = None
        #Test para
        self.teststock=""
        self.testtime=""
                # 取得股票ID
        os.makedirs(self.BoxVA_para, exist_ok=True)
        os.makedirs(self.BoxDay_para, exist_ok=True)
        os.makedirs(self.BoxReverse_para, exist_ok=True)
        os.makedirs(self.VA_para, exist_ok=True)
        os.makedirs(self.MVA_para, exist_ok=True)
        # - 一般情況：txt 內每行是一個 symbol
        # - 特例（像 USI.txt）：前 4 行依序為：symbol / box_h / anchor_date(yyyymmdd) / initial_state(up|down)
        #   這時候會自動把 BOX 的參數帶進 BoxEngine，且 stock_id 只會包含第一行 symbol
        self.box_params = None  # for strategy == 'BOX'
        def _is_number(s: str) -> bool:
            try:
                float(s)
                return True
            except Exception:
                return False

        def _is_box_mode(s: str) -> bool:
            return s.strip().lower() in ("fixed", "abs", "absolute", "point", "points", "percent", "percentage", "pct", "%")

        def _parse_box_h_config(value: str, mode_hint: str | None = None) -> dict[str, Any] | None:
            try:
                mode, box_h_value = Box.Box_generator.BoxEngine._normalize_box_h_config(
                    value,
                    mode_hint or "fixed",
                )
                return {"box_h": box_h_value, "box_size_mode": mode}
            except Exception:
                return None

        def _normalize_anchor_date(value: Any) -> str:
            raw = str(value).strip()
            if re.fullmatch(r"\d{8}", raw):
                return f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]}"
            return pd.Timestamp(raw).strftime("%Y-%m-%d")

        def _load_box_config_from_json(txt_stem: str) -> tuple[list[str], dict[str, Any]] | None:
            json_path = Path(self.box_config_data)
            if not json_path.exists():
                return None

            with open(json_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            products = payload.get("products", payload) if isinstance(payload, dict) else {}
            if not isinstance(products, dict):
                return None

            cfg = products.get(txt_stem)
            if cfg is None:
                cfg = products.get(txt_stem.upper()) or products.get(txt_stem.lower())
            if not isinstance(cfg, dict):
                return None

            symbol = str(cfg.get("symbol", "")).strip()
            if not symbol:
                return None

            mode_hint = str(cfg.get("box_size_mode", cfg.get("mode", "fixed"))).strip()
            box_h_config = _parse_box_h_config(str(cfg.get("box_h", "")), mode_hint)
            if box_h_config is None:
                return None

            init_state = str(cfg.get("initial_state", cfg.get("state", ""))).strip().lower()
            if init_state not in ("up", "down"):
                return None

            box_params = {
                "anchor_date": _normalize_anchor_date(cfg.get("anchor_date")),
                "box_h": box_h_config["box_h"],
                "initial_state": init_state,
                "box_size_mode": box_h_config["box_size_mode"],
            }
            return [symbol], box_params

        if self.teststock=="":
            json_box_config = _load_box_config_from_json(Path(self.txt).stem)
            if json_box_config is not None:
                self.stock_id, self.box_params = json_box_config
            else:
                with open(self.stock_id_data, 'r', encoding='utf-8', errors='ignore') as f:
                    raw_lines = [ln.strip() for ln in f if ln.strip() != ""]

                # Detect legacy BOX config file (e.g., USI.txt)
                # Fixed: symbol / 200 / 20181221 / up
                # Percent: symbol / 5% / 20181221 / up, or symbol / 5 / 20181221 / up / percent
                box_mode_hint = raw_lines[4] if len(raw_lines) >= 5 and _is_box_mode(raw_lines[4]) else None
                box_h_config = _parse_box_h_config(raw_lines[1], box_mode_hint) if len(raw_lines) >= 2 else None
                if (len(raw_lines) >= 4
                    and box_h_config is not None
                    and re.fullmatch(r"\d{8}", raw_lines[2])
                    and raw_lines[3].strip().lower() in ("up", "down")):

                    sym = raw_lines[0]
                    ad = raw_lines[2]
                    anchor_date = f"{ad[0:4]}-{ad[4:6]}-{ad[6:8]}"
                    init_state = raw_lines[3].strip().lower()

                    self.stock_id = [sym]
                    self.box_params = {
                        'anchor_date': anchor_date,
                        'box_h': box_h_config["box_h"],
                        'initial_state': init_state,
                        'box_size_mode': box_h_config["box_size_mode"],
                    }
                else:
                    # Normal: treat each line as a symbol
                    self.stock_id = raw_lines
        else:
            self.stock_id.append(self.teststock)

        self._loaded_box_params = copy.deepcopy(self.box_params)

    def _strategy_param_path(self) -> str | None:
        param_dirs = {
            "VA": self.VA_para,
            "MVA": self.MVA_para,
            "BOX": self.BoxVA_para,
            "BOX_day": self.BoxDay_para,
            "BOX_reverse": self.BoxReverse_para,
            "SMA": self.SMA_para,
        }
        param_dir = param_dirs.get(self.strategy)
        if not param_dir:
            return None
        return os.path.join(param_dir, self.txt)

    def _box_params_for_strategy(self) -> dict[str, Any] | None:
        base_params = copy.deepcopy(getattr(self, "box_params", None))
        if not base_params:
            return None
        if getattr(self, "box_params_forced", False):
            return base_params

        param_path = self._strategy_param_path()
        if not param_path or not os.path.isfile(param_path):
            return base_params

        try:
            with open(param_path, "r", encoding="utf-8-sig") as f:
                cfg = json.load(f)
        except Exception:
            return base_params
        if not isinstance(cfg, dict):
            return base_params

        box_h = str(cfg.get("box_h", "")).strip()
        if not box_h:
            return base_params

        base_params["box_h"] = cfg.get("box_h")
        base_params["box_size_mode"] = str(cfg.get("box_size_mode", "percent")).strip() or "percent"
        return base_params

    def Get_data(self,
                 weekly_mode: str | None = None,
                 weekly_start_time: str = "2018-01-15",
                 weekly_lookback_days: int = 21,
                 keep_partial_last_week: bool = True,
                 h4_mode: str | None = None,
                 h4_start_time: str | None = None,
                 h4_lookback_days: int = 7,
                 keep_partial_last_4h: bool = True):
        import os
        import copy
        import pandas as pd
        import yfinance as yf
        import talib
        from datetime import datetime, timedelta

        base_dir = self.address_dir
        data_s_dir = os.path.join(base_dir, "data_S")
        temp_dir = os.path.join(data_s_dir, "Temp")
        dk_dir = os.path.join(data_s_dir, "DK")
        h4k_dir = os.path.join(data_s_dir, "H4K")

        os.makedirs(temp_dir, exist_ok=True)
        os.makedirs(dk_dir, exist_ok=True)
        os.makedirs(h4k_dir, exist_ok=True)
        os.makedirs(self.DK_folder, exist_ok=True)
        os.makedirs(self.H1K_folder, exist_ok=True)
        os.makedirs(self.H4K_folder, exist_ok=True)

        forex_symbols = {
            "^TWII", "GBPUSD=X", "DX-Y.NYB", "USDCAD=X", "USDJPY=X", "EURUSD=X",
            "GC=F", "CL=F", "BZ=F", "ES=F", "NQ=F", "YM=F", "NIY=F",
            "BTC-USD", "ETH-USD", "RTY=F"
        }

        def normalize_symbol(s: str) -> str:
            s = str(s).strip()
            # 已是 Yahoo 特殊代號 / 含市場後綴就不改
            if s in forex_symbols or any(x in s for x in ["=", "^", "-", "."]):
                return s
            # 台股純代號補 .TW
            if s.isdigit():
                return f"{s}.TW"
            return s

        for sid in self.stock_id:
            try:
                sid = str(sid).strip()
                dk_path = os.path.join(dk_dir, f"{sid}.csv")

                # ---- 決定 start_time ----
                if os.path.isfile(dk_path):
                    df_old = pd.read_csv(dk_path)
                    if "Date" in df_old.columns and len(df_old) > 0:
                        dt_old = pd.to_datetime(df_old["Date"], errors="coerce", utc=True)
                        last_dt = dt_old.dropna().max()

                        if pd.isna(last_dt):
                            start_time = "2018-01-15"
                        else:
                            # 轉 naive date 做 weekday 判斷
                            last_local = last_dt.tz_convert("Asia/Taipei")
                            wd = last_local.weekday()  # Mon=0 ... Sun=6
                            if wd == 6:      # Sun
                                next_dt = last_local + timedelta(days=2)
                            elif wd == 5:    # Sat
                                next_dt = last_local + timedelta(days=3)
                            else:
                                next_dt = last_local + timedelta(days=1)
                            start_time = next_dt.strftime("%Y-%m-%d")
                    else:
                        df_old = pd.DataFrame()
                        start_time = "2018-01-15"
                else:
                    df_old = pd.DataFrame()
                    start_time = "2018-01-15"

                # 多抓 1 天 buffer，避免時區切日漏資料
                end_time = (pd.Timestamp.utcnow() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")

                # ---- 抓 Yahoo ----
                y_symbol = normalize_symbol(sid)
                stock = yf.Ticker(y_symbol)
                history = stock.history(start=start_time, end=end_time, auto_adjust=False)

                if history is None or history.empty:
                    print(f"[WARN] {sid}: no new data from yfinance ({y_symbol})")
                    # 即便沒新資料，若有舊資料仍可重算指標後覆蓋
                    if df_old.empty:
                        continue
                    fk_df_DK = df_old.copy()
                else:
                    # index -> Date 欄
                    history = history.reset_index()

                    # yfinance 可能是 Date 或 Datetime
                    if "Date" not in history.columns:
                        # 通常欄位名是 'Datetime'
                        if "Datetime" in history.columns:
                            history = history.rename(columns={"Datetime": "Date"})
                        else:
                            history = history.rename(columns={history.columns[0]: "Date"})

                    # 僅保留需要欄位
                    keep_cols = ["Date", "Open", "High", "Low", "Close", "Volume"]
                    for c in keep_cols:
                        if c not in history.columns:
                            history[c] = pd.NA
                    new_df = history[keep_cols].copy()

                    if not df_old.empty:
                        old_keep = [c for c in keep_cols if c in df_old.columns]
                        old_df = df_old[old_keep].copy()
                        for c in keep_cols:
                            if c not in old_df.columns:
                                old_df[c] = pd.NA
                        old_df = old_df[keep_cols]
                        fk_df_DK = pd.concat([old_df, new_df], ignore_index=True)
                    else:
                        fk_df_DK = new_df

                # ---- 清理型態 / 去重 / 排序 ----
                fk_df_DK["Date"] = pd.to_datetime(fk_df_DK["Date"], errors="coerce", utc=True)
                fk_df_DK = fk_df_DK.dropna(subset=["Date"]).copy()
                fk_df_DK["Date"] = fk_df_DK["Date"].dt.tz_convert("Asia/Taipei").dt.strftime("%Y-%m-%d")

                num_cols = ["Open", "High", "Low", "Close", "Volume"]
                for c in num_cols:
                    fk_df_DK[c] = pd.to_numeric(fk_df_DK[c], errors="coerce")

                fk_df_DK["Volume"] = fk_df_DK["Volume"].fillna(0)
                fk_df_DK = fk_df_DK.dropna(subset=["Open", "High", "Low", "Close"])

                fk_df_DK = fk_df_DK.drop_duplicates(subset=["Date"], keep="last")
                fk_df_DK = fk_df_DK.sort_values("Date").reset_index(drop=True)

                # ---- 指標 ----
                close = fk_df_DK["Close"].astype(float).values
                high = fk_df_DK["High"].astype(float).values
                low = fk_df_DK["Low"].astype(float).values
                vol = fk_df_DK["Volume"].astype(float).values

                fk_df_DK["Sma5"] = talib.SMA(close, 5)
                fk_df_DK["Sma10"] = talib.SMA(close, 10)
                fk_df_DK["Sma20"] = talib.SMA(close, 20)
                fk_df_DK["Sma40"] = talib.SMA(close, 40)
                fk_df_DK["Sma60"] = talib.SMA(close, 60)
                fk_df_DK["Sma80"] = talib.SMA(close, 80)
                fk_df_DK["Sma120"] = talib.SMA(close, 120)
                fk_df_DK["Sma150"] = talib.SMA(close, 150)

                fk_df_DK["Vol5"] = talib.SMA(vol, 5)
                fk_df_DK["Vol10"] = talib.SMA(vol, 10)
                fk_df_DK["Vol20"] = talib.SMA(vol, 20)

                fk_df_DK["Rsi5"] = talib.RSI(close, 5)
                fk_df_DK["Rsi10"] = talib.RSI(close, 10)

                K9, D9 = talib.STOCH(
                    high, low, close,
                    fastk_period=9,
                    slowk_period=5, slowk_matype=1,
                    slowd_period=5, slowd_matype=1
                )
                fk_df_DK["K9"] = K9
                fk_df_DK["D9"] = D9

                # ---- 輸出 ----
                out_path = os.path.join(self.DK_folder, f"{sid}.csv")
                fk_df_DK.to_csv(out_path, index=False, encoding="utf-8-sig")
                print(f"[OK] {sid} -> {out_path} ({len(fk_df_DK)} rows)")

            except Exception as e:
                print(f"GetData_ERROR: {sid} error: {e}")
                continue
        # ---- Optional: refresh WK after DK update ----
        # weekly_mode:
        #   - None / "none": do not build weekly files
        #   - "resample": build WK by resampling DK with W-FRI (same as your original D2W)
        #   - "yahoo": fetch weekly bars directly from Yahoo (interval="1wk")
        try:
            if weekly_mode is not None and str(weekly_mode).strip().lower() not in ("", "none", "false", "0"):
                self.build_weekly(
                    weekly_mode=str(weekly_mode).strip().lower(),
                    start_time=weekly_start_time,
                    end_time=None,
                    lookback_days=int(weekly_lookback_days),
                    keep_partial_last_week=bool(keep_partial_last_week),
                )
        except Exception as e:
            print(f"[WARN] weekly build failed: {e}")

        # ---- Optional: refresh 4-hour K after DK update ----
        # h4_mode:
        #   - None / "none": do not fetch 4-hour files
        #   - "yahoo": fetch 4-hour bars directly from Yahoo (interval="4h")
        try:
            if h4_mode is not None and str(h4_mode).strip().lower() not in ("", "none", "false", "0"):
                self.build_4h(
                    h4_mode=str(h4_mode).strip().lower(),
                    start_time=h4_start_time,
                    end_time=None,
                    lookback_days=int(h4_lookback_days),
                    keep_partial_last_4h=bool(keep_partial_last_4h),
                )
        except Exception as e:
            print(f"[WARN] 4H build failed: {e}")

    def normalize_date_in_folder(
            self,
            input_dir: str,
            output_dir: str | None = None,
            *,
            inplace: bool = False,
            date_col: str = "Date",
            recursive: bool = False,
            save_report: bool = True,
            report_name: str = "normalize_date_report.csv",
        ):
        """
        將資料夾內所有 CSV 的 `date_col` 欄位規一化為 'YYYY-MM-DD' 字串。
        - 已是 'YYYY-MM-DD' 者保留不變
        - 其他可解析格式（含時區/時分秒）會轉為 'YYYY-MM-DD'
        - 沒有 `date_col` 的 CSV 保留原樣
        - 支援遞迴處理子資料夾與就地覆寫

        參數
        ----
        input_dir : str
            輸入資料夾路徑
        output_dir : str | None
            輸出資料夾路徑；若為 None 且非 inplace，預設為 <input_dir>/cleaned
        inplace : bool
            True 則覆寫原檔；False 則輸出到 output_dir（建議）
        date_col : str
            日期欄位名稱（預設 'Date'）
        recursive : bool
            是否遞迴處理子資料夾
        save_report : bool
            是否輸出報表 CSV
        report_name : str
            報表檔名

        回傳
        ----
        pandas.DataFrame
            每個檔案的處理結果報表（檔名、列數、轉換成功/失敗數、狀態等）
        """
        from pathlib import Path
        import pandas as pd
        import shutil
        import csv

        in_dir = Path(input_dir).expanduser().resolve()
        if not in_dir.is_dir():
            raise FileNotFoundError(f"輸入資料夾不存在：{in_dir}")

        if inplace:
            out_dir = in_dir
        else:
            out_dir = Path(output_dir).expanduser().resolve() if output_dir else (in_dir / "cleaned")
            out_dir.mkdir(parents=True, exist_ok=True)

        pattern = "**/*.csv" if recursive else "*.csv"

        def _normalize_date_series(s: pd.Series):
            """將 Series 轉為 'YYYY-MM-DD' 字串；回傳 (new_series, converted_count, failed_count)"""
            s = s.astype(str)
            mask_ok = s.str.match(r"^\d{4}-\d{2}-\d{2}$")
            to_fix = s[~mask_ok]

            # 以 UTC 解析避免時區混亂；失敗者為 NaT
            parsed = pd.to_datetime(to_fix, utc=True, errors="coerce")
            # 去除時區（轉為 naive）
            try:
                parsed = parsed.dt.tz_convert(None)
            except Exception:
                pass

            converted = parsed.dt.strftime("%Y-%m-%d")
            ok_mask = parsed.notna()

            out = s.copy()
            out.loc[to_fix.index[ok_mask]] = converted[ok_mask].astype(str)

            return out, int(ok_mask.sum()), int((~ok_mask).sum())

        report_rows = []
        files = list(in_dir.glob(pattern))
        for src in files:
            rel = src.relative_to(in_dir)
            dst = src if inplace else (out_dir / rel)
            dst.parent.mkdir(parents=True, exist_ok=True)

            # 嘗試多種常見編碼（utf-8 / cp950 / big5）
            last_err = None
            df = None
            used_enc = None
            for enc in ("utf-8", "cp950", "big5"):
                try:
                    df = pd.read_csv(src, encoding=enc)
                    used_enc = enc
                    break
                except Exception as e:
                    last_err = e

            if df is None:
                # 讀取失敗：複製原檔（若非 inplace）
                if not inplace:
                    shutil.copy2(src, dst)
                report_rows.append({
                    "file": str(src),
                    "output": str(dst),
                    "status": "read_error",
                    "rows": 0,
                    "converted": 0,
                    "failed": 0,
                    "notes": str(last_err),
                })
                continue

            if date_col not in df.columns:
                # 沒有日期欄位：保留原檔
                if inplace:
                    # 不動或直接再存一次均可；這裡選擇不動
                    pass
                else:
                    shutil.copy2(src, dst)
                report_rows.append({
                    "file": str(src),
                    "output": str(dst),
                    "status": "no_date_col",
                    "rows": int(len(df)),
                    "converted": 0,
                    "failed": 0,
                    "notes": f"kept; encoding={used_enc}",
                })
                continue

            # 正規化 Date 欄位
            new_s, conv_cnt, fail_cnt = _normalize_date_series(df[date_col])
            df[date_col] = new_s

            # 輸出（預設 utf-8，失敗退回 cp950）
            out_enc = "utf-8"
            try:
                df.to_csv(dst, index=False, encoding=out_enc)
            except Exception:
                out_enc = "cp950"
                df.to_csv(dst, index=False, encoding=out_enc)

            report_rows.append({
                "file": str(src),
                "output": str(dst),
                "status": "ok",
                "rows": int(len(df)),
                "converted": int(conv_cnt),
                "failed": int(fail_cnt),
                "notes": f"read={used_enc}, write={out_enc}",
            })

        import pandas as pd
        report_df = pd.DataFrame(report_rows)
        if save_report:
            report_path = (out_dir if not inplace else in_dir) / report_name
            report_df.to_csv(report_path, index=False, encoding="utf-8", quoting=csv.QUOTE_MINIMAL)
        return report_df

    @staticmethod
    def _collapse_same_day_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
        x = df.copy()
        x["Date"] = pd.to_datetime(x["Date"], errors="coerce")
        x = x.dropna(subset=["Date"]).reset_index(drop=True)
        x["Date"] = x["Date"].dt.normalize()

        need_cols = ["Open", "High", "Low", "Close"]
        num_cols = need_cols + (["Volume"] if "Volume" in x.columns else [])
        for c in num_cols:
            x[c] = pd.to_numeric(x[c], errors="coerce")
        x = x.dropna(subset=need_cols)

        if not x["Date"].duplicated(keep=False).any():
            return x.sort_values("Date").reset_index(drop=True)

        agg_map = {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
        }
        if "Volume" in x.columns:
            # Duplicate same-day weekly bars are usually a correct weekly bar plus
            # an accidental extra daily bar, so keep the more complete volume.
            agg_map["Volume"] = "max"

        x["_row_order"] = range(len(x))
        return (
            x.sort_values(["Date", "_row_order"])
            .groupby("Date", as_index=False)
            .agg(agg_map)
            .reset_index(drop=True)
        )

    @staticmethod
    def _build_latest_week_pending_breakouts(
        breakout_df: pd.DataFrame,
        daily_csv: str,
        weekly_csv: str,
        *,
        symbol: str,
        entry_mode: str,
    ) -> pd.DataFrame:
        if breakout_df is None or breakout_df.empty:
            return pd.DataFrame()

        try:
            dk = pd.read_csv(daily_csv, parse_dates=["Date"]).copy()
            wk = pd.read_csv(weekly_csv, parse_dates=["Date"]).copy()
        except Exception:
            return pd.DataFrame()

        if dk.empty or wk.empty or ("Date" not in dk.columns) or ("Date" not in wk.columns):
            return pd.DataFrame()

        dk["Date"] = _normalize_datetime_series(dk["Date"])
        wk["Date"] = _normalize_datetime_series(wk["Date"])
        dk = dk.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)
        wk = wk.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)
        if dk.empty or wk.empty:
            return pd.DataFrame()

        latest_week = pd.Timestamp(wk["Date"].max()).normalize()
        if (dk["Date"] > latest_week).any():
            return pd.DataFrame()

        x = breakout_df.copy()
        if "breakout_week" not in x.columns:
            return pd.DataFrame()

        x["breakout_week"] = _normalize_datetime_series(x["breakout_week"])
        x = x.dropna(subset=["breakout_week"]).copy()
        x["breakout_week"] = x["breakout_week"].dt.normalize()
        x = x[x["breakout_week"] == latest_week].copy()
        if x.empty:
            return pd.DataFrame()

        if "entry_found" in x.columns:
            x = x[~x["entry_found"].fillna(False)].copy()
        if "entry_date" in x.columns:
            x = x[_normalize_datetime_series(x["entry_date"]).isna()].copy()
        if x.empty:
            return pd.DataFrame()

        rows = []
        for _, r in x.iterrows():
            turn_date = _to_tz_naive_timestamp(r.get("turn_date", r.get("turn_week_date", pd.NaT)))
            level_type = r.get("level_type", r.get("turn_type", None))
            level_price = pd.to_numeric(pd.Series([r.get("level_price", r.get("turn_price", np.nan))]), errors="coerce").iloc[0]
            breakout_type = r.get("breakout_type", None)
            direction = r.get("breakout_direction", None)
            if direction is None or (isinstance(direction, float) and np.isnan(direction)) or str(direction).strip() == "":
                bt = str(breakout_type or "").lower()
                if "above" in bt:
                    direction = "long"
                elif "below" in bt:
                    direction = "short"

            rows.append({
                "symbol": symbol,
                "entry_mode": entry_mode,
                "record_type": "pending_breakout",
                "signal_status": "latest_week_breakout_pending",
                "direction": direction,
                "turn_date": turn_date,
                "level_type": level_type,
                "level_price": level_price,
                "breakout_week": latest_week,
                "breakout_type": breakout_type,
                "gap_weeks_from_turn_to_breakout": r.get("gap_weeks_from_turn_to_breakout", np.nan),
                "bars_from_turn_to_breakout": r.get("bars_from_turn_to_breakout", np.nan),
                "trigger_date": latest_week,
                "entry_date": latest_week,
                "entry_price": np.nan,
                "retest_mode": None,
                "exit_mode": r.get("exit_mode", None),
                "tp_box_id": r.get("tp_box_id", np.nan),
                "tp_box_top": r.get("tp_box_top", np.nan),
                "tp_box_bottom": r.get("tp_box_bottom", np.nan),
                "tp_target": r.get("tp_target", np.nan),
                "exit_date": pd.NaT,
                "exit_price": np.nan,
                "exit_reason": "PENDING_NO_NEXT_BAR_AFTER_BREAKOUT_WEEK",
                "pnl": np.nan,
                "pnl_pct": np.nan,
                "holding_days": np.nan,
            })

        out = pd.DataFrame(rows)
        if out.empty:
            return out

        dedup_cols = [
            "symbol",
            "entry_mode",
            "direction",
            "turn_date",
            "level_type",
            "level_price",
            "breakout_week",
            "breakout_type",
            "signal_status",
        ]
        return (
            out.sort_values(["breakout_week", "turn_date"], na_position="last")
               .drop_duplicates(subset=dedup_cols, keep="last")
               .reset_index(drop=True)
        )

    def D2W(self):
        wk_dir = os.path.join(self.address_dir, "data_S", "WK")
        os.makedirs(wk_dir, exist_ok=True)

        for stock in self.stock_id:
            try:
                # --- 讀 DK：容錯處理 Date 被當成索引或 Unnamed:0 的情況 ---
                dk_path = os.path.join(self.address_dir, "data_S", "DK", f"{stock}.csv")
                df = pd.read_csv(dk_path)

                # 若沒有 Date 欄，但第一欄是 Unnamed: 0/ index，就把它當 Date
                if 'Date' not in df.columns:
                    first_col = df.columns[0]
                    if str(first_col).lower() in ('date', '日期') or str(first_col).startswith('Unnamed'):
                        df.rename(columns={first_col: 'Date'}, inplace=True)
                    else:
                        # 最後手段：假設原本被存成索引
                        df = pd.read_csv(dk_path, index_col=0)
                        df.reset_index(inplace=True)
                        df.rename(columns={'index': 'Date'}, inplace=True)

                # 轉成 datetime，統一拿掉時區（先強制成 UTC-aware，再拿掉 tz）
                df['Date'] = pd.to_datetime(df['Date'], errors='coerce', utc=True).dt.tz_localize(None)
                df = df.dropna(subset=['Date']).sort_values('Date').reset_index(drop=True)

                # 設為索引以做 resample
                df.set_index('Date', inplace=True)

                # --- 週K聚合 ---
                weekly_data = df.resample('W-FRI', label='right', closed='right').agg({
                    'Open': 'first',
                    'High': 'max',
                    'Low': 'min',
                    'Close': 'last',
                    'Volume': 'sum'
                })

                # 清掉無效列
                weekly_data = weekly_data.dropna(subset=['Open', 'High', 'Low', 'Close'])
                weekly_data = weekly_data[(weekly_data['Open'] != 0) &
                                        (weekly_data['High'] != 0) &
                                        (weekly_data['Low']  != 0) &
                                        (weekly_data['Close']!= 0)]

                # 尾端補K（保留你的寫法）
                last_week_end = pd.Timestamp(weekly_data.index[-1]).normalize() if not weekly_data.empty else None
                last_daily_date = pd.Timestamp(df.index[-1]).normalize() if len(df.index) > 0 else None
                if (last_week_end is not None) and (last_daily_date is not None) and (last_week_end < last_daily_date):
                    last_period = df[df.index > weekly_data.index[-1]]
                    if not last_period.empty:
                        extra = pd.DataFrame({
                            'Open':   [last_period['Open'].iloc[0]],
                            'High':   [last_period['High'].max()],
                            'Low':    [last_period['Low'].min()],
                            'Close':  [last_period['Close'].iloc[-1]],
                            'Volume': [last_period['Volume'].sum()]
                        }, index=[pd.Timestamp(last_period.index[-1]).normalize()])
                        weekly_data = pd.concat([weekly_data, extra])

                weekly_data = weekly_data.reset_index()
                weekly_data = self._collapse_same_day_ohlcv(weekly_data)
                weekly_data = weekly_data.set_index('Date')

                # 均線 / KD / RSI （原樣）
                weekly_data['Sma5']  = weekly_data['Close'].rolling(5).mean()
                weekly_data['Sma10'] = weekly_data['Close'].rolling(10).mean()
                weekly_data['Sma20'] = weekly_data['Close'].rolling(20).mean()

                K, D = talib.STOCH(
                    weekly_data['High'].values,
                    weekly_data['Low'].values,
                    weekly_data['Close'].values,
                    fastk_period=9, slowk_period=3, slowk_matype=0,
                    slowd_period=3, slowd_matype=0
                )
                weekly_data['K9'] = K
                weekly_data['D9'] = D
                weekly_data['Rsi5']  = talib.RSI(weekly_data['Close'], 5)
                weekly_data['Rsi10'] = talib.RSI(weekly_data['Close'], 10)

                # --- 關鍵修正：確保 Date 是欄位，不是索引 ---
                weekly_data = weekly_data.copy()
                weekly_data.index = pd.to_datetime(weekly_data.index, errors='coerce')
                weekly_data.index.name = 'Date'               # 給 reset_index 正確欄名
                weekly_data = weekly_data.reset_index()       # 轉回欄位
                weekly_data['Date'] = weekly_data['Date'].dt.strftime('%Y-%m-%d')

                # 一定要 index=False，避免把索引寫進檔案
                weekly_data.to_csv(os.path.join(wk_dir, f"{stock}.csv"), index=False)

            except Exception as e:
                print(f"D2W_ERROR: {stock} error: {e}")
                continue

        # 若你的 normalize_date_in_folder 會把 Date 設為索引，建議在那支函式內也統一：
        #   - 存檔時 to_csv(..., index=False)
        #   - 若 df.index.name in ('Date','date')：df.reset_index(inplace=True)
        self.normalize_date_in_folder(self.DK_folder, inplace=True, recursive=True, save_report=False)
        self.normalize_date_in_folder(self.WK_folder, inplace=True, recursive=True, save_report=False)


    def build_weekly(self,
                     weekly_mode: str = "resample",
                     start_time: str = "2018-01-15",
                     end_time: Optional[str] = None,
                     lookback_days: int = 21,
                     keep_partial_last_week: bool = True):
        """
        Build/refresh weekly (WK) CSVs.

        weekly_mode:
            - "resample": use existing daily->weekly resample logic (same as D2W)
            - "yahoo":    fetch weekly bars directly from Yahoo Finance via yfinance (interval="1wk")

        start_time:
            Used when weekly file doesn't exist yet. For incremental updates, a lookback window is applied.

        end_time:
            Exclusive end date (YYYY-MM-DD). Default is UTC today + 1 day (buffer), same as Get_data.

        lookback_days:
            When updating, re-fetch this many days earlier than the last saved weekly date
            to avoid boundary/week alignment issues.

        keep_partial_last_week:
            If True, keep the last (possibly incomplete) weekly bar returned by yfinance.
            If False, drop the last bar if it appears to be the current (not-yet-finished) week.
        """
        weekly_mode = (weekly_mode or "resample").strip().lower()
        if weekly_mode in ("resample", "d2w", "from_daily", "daily"):
            return self.D2W()
        elif weekly_mode in ("yahoo", "direct", "1wk", "weekly"):
            return self.D2W_from_yahoo(
                start_time=start_time,
                end_time=end_time,
                lookback_days=lookback_days,
                keep_partial_last_week=keep_partial_last_week
            )
        else:
            raise ValueError(f"Unknown weekly_mode: {weekly_mode}. Use 'resample' or 'yahoo'.")

    def D2W_from_yahoo(self,
                       start_time: str = "2018-01-15",
                       end_time: Optional[str] = None,
                       lookback_days: int = 21,
                       keep_partial_last_week: bool = True):
        """
        Directly fetch weekly bars (interval='1wk') from Yahoo Finance using yfinance,
        then compute weekly indicators and write to WK folder.

        Note: Yahoo weekly boundary can differ slightly from resample('W-FRI'). If you need
        strict "W-FRI" definition for your strategy, keep using D2W() instead.
        """
        import os
        import pandas as pd
        import yfinance as yf
        from datetime import timedelta

        wk_dir = os.path.join(self.address_dir, "data_S", "WK")
        os.makedirs(wk_dir, exist_ok=True)
        os.makedirs(self.WK_folder, exist_ok=True)

        # same special symbols set as Get_data (keep in-sync)
        forex_symbols = {
            "^TWII", "GBPUSD=X", "DX-Y.NYB", "USDCAD=X", "USDJPY=X", "EURUSD=X",
            "GC=F", "CL=F", "BZ=F", "ES=F", "NQ=F", "YM=F", "NIY=F",
            "BTC-USD", "ETH-USD", "RTY=F"
        }

        def normalize_symbol(s: str) -> str:
            s = str(s).strip()
            if s in forex_symbols or any(x in s for x in ["=", "^", "-", "."]):
                return s
            if s.isdigit():
                return f"{s}.TW"
            return s

        if end_time is None:
            end_time = (pd.Timestamp.utcnow() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")

        for sid in self.stock_id:
            try:
                sid = str(sid).strip()
                wk_path = os.path.join(wk_dir, f"{sid}.csv")

                # decide fetch start (incremental with lookback)
                fetch_start = start_time
                df_old = pd.DataFrame()
                if os.path.isfile(wk_path):
                    try:
                        df_old = pd.read_csv(wk_path)
                        if "Date" in df_old.columns and len(df_old) > 0:
                            last_dt = pd.to_datetime(df_old["Date"], errors="coerce").dropna().max()
                            if pd.notna(last_dt):
                                fetch_start = (last_dt - pd.Timedelta(days=int(lookback_days))).strftime("%Y-%m-%d")
                    except Exception:
                        df_old = pd.DataFrame()

                y_symbol = normalize_symbol(sid)
                stock = yf.Ticker(y_symbol)
                hist = stock.history(start=fetch_start, end=end_time, interval="1wk", auto_adjust=True)

                if hist is None or hist.empty:
                    print(f"[WARN] WK {sid}: no data from yfinance ({y_symbol})")
                    if df_old.empty:
                        continue
                    wk = df_old.copy()
                else:
                    hist = hist.reset_index()
                    if "Date" not in hist.columns:
                        if "Datetime" in hist.columns:
                            hist = hist.rename(columns={"Datetime": "Date"})
                        else:
                            hist = hist.rename(columns={hist.columns[0]: "Date"})

                    keep_cols = ["Date", "Open", "High", "Low", "Close", "Volume"]
                    for c in keep_cols:
                        if c not in hist.columns:
                            hist[c] = pd.NA
                    wk_new = hist[keep_cols].copy()

                    # normalize Date to naive (local) date-like timestamp
                    wk_new["Date"] = pd.to_datetime(wk_new["Date"], errors="coerce", utc=True)
                    wk_new["Date"] = wk_new["Date"].dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize() #"Asia/Taipei" "UTC"
                    wk_new = wk_new.dropna(subset=["Date"])

                    # optionally drop last partial week (heuristic)
                    if (not keep_partial_last_week) and len(wk_new) > 0:
                        # if the last bar date is within the current week window (<= 6 days ago), treat as partial
                        if (pd.Timestamp.now().normalize() - wk_new["Date"].max().normalize()) <= pd.Timedelta(days=6):
                            wk_new = wk_new[wk_new["Date"] < wk_new["Date"].max()]

                    if not df_old.empty and "Date" in df_old.columns:
                        df_old2 = df_old.copy()
                        df_old2["Date"] = pd.to_datetime(df_old2["Date"], errors="coerce").dt.normalize()
                        # keep only OHLCV for clean recompute of indicators
                        cols_in_old = [c for c in ["Date","Open","High","Low","Close","Volume"] if c in df_old2.columns]
                        df_old2 = df_old2[cols_in_old]
                        wk = pd.concat([df_old2, wk_new], ignore_index=True)
                    else:
                        wk = wk_new

                # clean + de-dup
                cols_in_wk = [c for c in ["Date", "Open", "High", "Low", "Close", "Volume"] if c in wk.columns]
                wk = self._collapse_same_day_ohlcv(wk[cols_in_wk])

                # remove zero rows
                wk = wk[(wk["Open"] != 0) & (wk["High"] != 0) & (wk["Low"] != 0) & (wk["Close"] != 0)]

                # compute indicators (same as D2W)
                wk["Sma5"]  = wk["Close"].rolling(5).mean()
                wk["Sma10"] = wk["Close"].rolling(10).mean()
                wk["Sma20"] = wk["Close"].rolling(20).mean()

                if len(wk) > 0:
                    K, D = talib.STOCH(
                        wk["High"].values,
                        wk["Low"].values,
                        wk["Close"].values,
                        fastk_period=9, slowk_period=3, slowk_matype=0,
                        slowd_period=3, slowd_matype=0
                    )
                    wk["K9"] = K
                    wk["D9"] = D
                    wk["Rsi5"]  = talib.RSI(wk["Close"], 5)
                    wk["Rsi10"] = talib.RSI(wk["Close"], 10)

                wk["Date"] = pd.to_datetime(wk["Date"], errors="coerce").dt.strftime("%Y-%m-%d")
                wk.to_csv(wk_path, index=False, encoding="utf-8")

            except Exception as e:
                print(f"D2W_YAHOO_ERROR: {sid} error: {e}")
                continue

        # normalize dates like existing pipeline
        self.normalize_date_in_folder(self.WK_folder, inplace=True, recursive=True, save_report=False)

    def build_4h(self,
                 h4_mode: str = "yahoo",
                 start_time: str | None = None,
                 end_time: Optional[str] = None,
                 lookback_days: int = 7,
                 keep_partial_last_4h: bool = True):
        """
        Build/refresh 4-hour (H4K) CSVs.

        h4_mode:
            - "yahoo": fetch 4-hour bars directly from Yahoo Finance via yfinance (interval="4h")

        start_time:
            Used when the 4H file doesn't exist yet. Yahoo currently limits 4H bars to
            roughly the most recent 730 days, so older start dates are capped automatically.

        end_time:
            Exclusive end date (YYYY-MM-DD). Default is UTC today + 1 day.

        lookback_days:
            When updating, re-fetch this many days earlier than the last saved 4H bar.

        keep_partial_last_4h:
            If False, drop the last 4H bar when it appears to still be forming.
        """
        h4_mode = (h4_mode or "yahoo").strip().lower()
        if h4_mode in ("yahoo", "direct", "4h", "h4", "4hour", "4hr", "four_hour", "four-hour"):
            return self.Get_4H_from_yahoo(
                start_time=start_time,
                end_time=end_time,
                lookback_days=lookback_days,
                keep_partial_last_4h=keep_partial_last_4h,
            )
        raise ValueError(f"Unknown h4_mode: {h4_mode}. Use 'yahoo'.")

    def Get_4H_from_yahoo(self,
                          start_time: str | None = None,
                          end_time: Optional[str] = None,
                          lookback_days: int = 7,
                          keep_partial_last_4h: bool = True):
        """
        Directly fetch 4-hour bars (interval='4h') from Yahoo Finance using yfinance,
        compute indicators, and write CSVs to data_S/H4K.
        """
        import os
        import pandas as pd
        import yfinance as yf
        import talib

        h4_dir = getattr(self, "H4K_folder", os.path.join(self.address_dir, "data_S", "H4K"))
        self.H4K_folder = h4_dir
        os.makedirs(self.H4K_folder, exist_ok=True)

        forex_symbols = {
            "^TWII", "GBPUSD=X", "DX-Y.NYB", "USDCAD=X", "USDJPY=X", "EURUSD=X",
            "GC=F", "CL=F", "BZ=F", "ES=F", "NQ=F", "YM=F", "NIY=F",
            "BTC-USD", "ETH-USD", "RTY=F"
        }

        def normalize_symbol(s: str) -> str:
            s = str(s).strip()
            if s in forex_symbols or any(x in s for x in ["=", "^", "-", "."]):
                return s
            if s.isdigit():
                return f"{s}.TW"
            return s

        def coerce_utc_timestamp(value: Any, default: pd.Timestamp) -> pd.Timestamp:
            if value is None:
                return default
            ts = pd.Timestamp(value)
            if pd.isna(ts):
                return default
            if ts.tzinfo is None:
                return ts.tz_localize("UTC")
            return ts.tz_convert("UTC")

        now_utc = pd.Timestamp.now(tz="UTC")
        yahoo_min_start = (now_utc - pd.Timedelta(days=729)).normalize()
        end_utc = coerce_utc_timestamp(end_time, now_utc + pd.Timedelta(days=1))
        requested_start = coerce_utc_timestamp(start_time, yahoo_min_start)
        if requested_start < yahoo_min_start:
            requested_start = yahoo_min_start

        for sid in self.stock_id:
            try:
                sid = str(sid).strip()
                h4_path = os.path.join(h4_dir, f"{sid}.csv")

                fetch_start = requested_start
                df_old = pd.DataFrame()
                if os.path.isfile(h4_path):
                    try:
                        df_old = pd.read_csv(h4_path)
                        if "Date" in df_old.columns and len(df_old) > 0:
                            old_dates = pd.to_datetime(df_old["Date"], errors="coerce", utc=True).dropna()
                            if len(old_dates) > 0:
                                fetch_start = old_dates.max() - pd.Timedelta(days=int(lookback_days))
                                if fetch_start < yahoo_min_start:
                                    fetch_start = yahoo_min_start
                    except Exception:
                        df_old = pd.DataFrame()

                if fetch_start >= end_utc:
                    fetch_start = max(yahoo_min_start, end_utc - pd.Timedelta(days=1))

                y_symbol = normalize_symbol(sid)
                stock = yf.Ticker(y_symbol)
                hist = stock.history(
                    start=fetch_start.strftime("%Y-%m-%d"),
                    end=end_utc.strftime("%Y-%m-%d"),
                    interval="4h",
                    auto_adjust=False,
                )

                if hist is None or hist.empty:
                    print(f"[WARN] H4 {sid}: no data from yfinance ({y_symbol})")
                    if df_old.empty:
                        continue
                    h4 = df_old.copy()
                else:
                    hist = hist.reset_index()
                    if "Date" not in hist.columns:
                        if "Datetime" in hist.columns:
                            hist = hist.rename(columns={"Datetime": "Date"})
                        else:
                            hist = hist.rename(columns={hist.columns[0]: "Date"})

                    keep_cols = ["Date", "Open", "High", "Low", "Close", "Volume"]
                    for c in keep_cols:
                        if c not in hist.columns:
                            hist[c] = pd.NA
                    h4_new = hist[keep_cols].copy()
                    h4_new["Date"] = pd.to_datetime(h4_new["Date"], errors="coerce", utc=True)
                    h4_new = h4_new.dropna(subset=["Date"])
                    h4_new["Date"] = h4_new["Date"].dt.tz_convert("Asia/Taipei")

                    if (not keep_partial_last_4h) and len(h4_new) > 0:
                        last_bar_utc = h4_new["Date"].max().tz_convert("UTC")
                        if last_bar_utc + pd.Timedelta(hours=4) > pd.Timestamp.now(tz="UTC"):
                            h4_new = h4_new[h4_new["Date"] < h4_new["Date"].max()]

                    if not df_old.empty and "Date" in df_old.columns:
                        old_df = df_old.copy()
                        keep_cols = ["Date", "Open", "High", "Low", "Close", "Volume"]
                        for c in keep_cols:
                            if c not in old_df.columns:
                                old_df[c] = pd.NA
                        old_df = old_df[keep_cols].copy()
                        old_df["Date"] = pd.to_datetime(old_df["Date"], errors="coerce", utc=True)
                        old_df = old_df.dropna(subset=["Date"])
                        old_df["Date"] = old_df["Date"].dt.tz_convert("Asia/Taipei")
                        h4 = pd.concat([old_df, h4_new], ignore_index=True)
                    else:
                        h4 = h4_new

                keep_cols = ["Date", "Open", "High", "Low", "Close", "Volume"]
                for c in keep_cols:
                    if c not in h4.columns:
                        h4[c] = pd.NA
                h4 = h4[keep_cols].copy()
                h4["Date"] = pd.to_datetime(h4["Date"], errors="coerce", utc=True)
                h4 = h4.dropna(subset=["Date"])
                h4["Date"] = h4["Date"].dt.tz_convert("Asia/Taipei")

                num_cols = ["Open", "High", "Low", "Close", "Volume"]
                for c in num_cols:
                    h4[c] = pd.to_numeric(h4[c], errors="coerce")
                h4["Volume"] = h4["Volume"].fillna(0)
                h4 = h4.dropna(subset=["Open", "High", "Low", "Close"])
                h4 = h4[(h4["Open"] != 0) & (h4["High"] != 0) & (h4["Low"] != 0) & (h4["Close"] != 0)]
                h4 = h4.drop_duplicates(subset=["Date"], keep="last")
                h4 = h4.sort_values("Date").reset_index(drop=True)

                if h4.empty:
                    print(f"[WARN] H4 {sid}: no valid rows after cleanup")
                    continue

                close = h4["Close"].astype(float).values
                high = h4["High"].astype(float).values
                low = h4["Low"].astype(float).values
                vol = h4["Volume"].astype(float).values

                h4["Sma5"] = talib.SMA(close, 5)
                h4["Sma10"] = talib.SMA(close, 10)
                h4["Sma20"] = talib.SMA(close, 20)
                h4["Sma40"] = talib.SMA(close, 40)
                h4["Sma60"] = talib.SMA(close, 60)
                h4["Sma80"] = talib.SMA(close, 80)
                h4["Sma120"] = talib.SMA(close, 120)
                h4["Sma150"] = talib.SMA(close, 150)

                h4["Vol5"] = talib.SMA(vol, 5)
                h4["Vol10"] = talib.SMA(vol, 10)
                h4["Vol20"] = talib.SMA(vol, 20)

                h4["Rsi5"] = talib.RSI(close, 5)
                h4["Rsi10"] = talib.RSI(close, 10)

                K9, D9 = talib.STOCH(
                    high, low, close,
                    fastk_period=9,
                    slowk_period=5, slowk_matype=1,
                    slowd_period=5, slowd_matype=1
                )
                h4["K9"] = K9
                h4["D9"] = D9

                h4["Date"] = h4["Date"].dt.strftime("%Y-%m-%d %H:%M:%S%z")
                h4.to_csv(h4_path, index=False, encoding="utf-8-sig")
                print(f"[OK] H4 {sid} -> {h4_path} ({len(h4)} rows)")

            except Exception as e:
                print(f"H4_YAHOO_ERROR: {sid} error: {e}")
                continue

    def D2M(self):
        mk_dir = os.path.join(self.address_dir, "data_S", "MK")
        os.makedirs(mk_dir, exist_ok=True)
        # 讓後面 normalize 用得到（若 class 尚未有）
        if not hasattr(self, 'MK_folder'):
            self.MK_folder = mk_dir

        for stock in self.stock_id:
            try:
                # --- 讀 DK：容錯處理 Date 被當成索引或 Unnamed:0 的情況 ---
                dk_path = os.path.join(self.address_dir, "data_S", "DK", f"{stock}.csv")
                df = pd.read_csv(dk_path)

                # 若沒有 Date 欄，但第一欄是 Unnamed:0 / index，就把它當 Date
                if 'Date' not in df.columns:
                    first_col = df.columns[0]
                    if str(first_col).lower() in ('date', '日期') or str(first_col).startswith('Unnamed'):
                        df.rename(columns={first_col: 'Date'}, inplace=True)
                    else:
                        # 最後手段：假設原本被存成索引
                        df = pd.read_csv(dk_path, index_col=0)
                        df.reset_index(inplace=True)
                        df.rename(columns={'index': 'Date'}, inplace=True)

                # 轉成 datetime，統一拿掉時區（先強制成 UTC-aware，再拿掉 tz）
                df['Date'] = pd.to_datetime(df['Date'], errors='coerce', utc=True).dt.tz_localize(None)
                df = df.dropna(subset=['Date']).sort_values('Date').reset_index(drop=True)

                # 設為索引以做 resample
                df.set_index('Date', inplace=True)

                # --- 月K聚合（月末） ---
                monthly_data = df.resample('ME', label='right', closed='right').agg({
                    'Open':   'first',
                    'High':   'max',
                    'Low':    'min',
                    'Close':  'last',
                    'Volume': 'sum'
                })

                # 清掉無效列
                monthly_data = monthly_data.dropna(subset=['Open', 'High', 'Low', 'Close'])
                monthly_data = monthly_data[(monthly_data['Open']  != 0) &
                                            (monthly_data['High']  != 0) &
                                            (monthly_data['Low']   != 0) &
                                            (monthly_data['Close'] != 0)]

                # ---- 補「當月未收月」的部分 K ----
                if not df.empty:
                    if monthly_data.empty:
                        # 沒有任何完整月 → 用「目前所在月份」的所有日K做一根部分月K
                        cur_mon = df.index[-1].to_period('M')
                        last_period = df[df.index.to_period('M') == cur_mon]
                        if not last_period.empty:
                            extra = pd.DataFrame({
                                'Open':   [last_period['Open'].iloc[0]],
                                'High':   [last_period['High'].max()],
                                'Low':    [last_period['Low'].min()],
                                'Close':  [last_period['Close'].iloc[-1]],
                                'Volume': [last_period['Volume'].sum()]
                            }, index=[last_period.index[-1]])
                            monthly_data = pd.concat([monthly_data, extra])
                    else:
                        # 有完整月：若最後一筆月K早於最後一根日K所屬月份 → 補當月部分 K
                        if monthly_data.index[-1].to_period('M') < df.index[-1].to_period('M'):
                            cur_mon = df.index[-1].to_period('M')
                            last_period = df[df.index.to_period('M') == cur_mon]
                            if not last_period.empty:
                                extra = pd.DataFrame({
                                    'Open':   [last_period['Open'].iloc[0]],
                                    'High':   [last_period['High'].max()],
                                    'Low':    [last_period['Low'].min()],
                                    'Close':  [last_period['Close'].iloc[-1]],
                                    'Volume': [last_period['Volume'].sum()]
                                }, index=[last_period.index[-1]])
                                monthly_data = pd.concat([monthly_data, extra])

                # 均線 / KD / RSI（與週K版一致，月份資料計算）
                monthly_data['Sma5']  = monthly_data['Close'].rolling(5).mean()
                monthly_data['Sma10'] = monthly_data['Close'].rolling(10).mean()
                monthly_data['Sma20'] = monthly_data['Close'].rolling(20).mean()

                # talib: KD/RSI
                K, D = talib.STOCH(
                    monthly_data['High'].values,
                    monthly_data['Low'].values,
                    monthly_data['Close'].values,
                    fastk_period=9, slowk_period=3, slowk_matype=0,
                    slowd_period=3, slowd_matype=0
                )
                monthly_data['K9'] = K
                monthly_data['D9'] = D
                monthly_data['Rsi5']  = talib.RSI(monthly_data['Close'], 5)
                monthly_data['Rsi10'] = talib.RSI(monthly_data['Close'], 10)

                # --- 確保 Date 為欄位而非索引 ---
                monthly_data = monthly_data.copy()
                monthly_data.index = pd.to_datetime(monthly_data.index, errors='coerce')
                monthly_data.index.name = 'Date'
                monthly_data = monthly_data.reset_index()
                monthly_data['Date'] = monthly_data['Date'].dt.strftime('%Y-%m-%d')

                # 寫檔（一定 index=False，避免把索引寫進 CSV）
                monthly_data.to_csv(os.path.join(mk_dir, f"{stock}.csv"), index=False)

            except Exception as e:
                print(f"D2M_ERROR: {stock} error: {e}")
                continue

        # 正規化日期格式
        self.normalize_date_in_folder(self.DK_folder, inplace=True, recursive=True, save_report=False)
        # MK_folder 若不存在則用 mk_dir
        mk_folder = getattr(self, 'MK_folder', mk_dir)
        self.normalize_date_in_folder(mk_folder, inplace=True, recursive=True, save_report=False)

    def deep_update(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        out = deepcopy(base)
        for k, v in override.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = deep_update(out[k], v)
            else:
                out[k] = v
        return out


    def load_stock_params(symbol: str, para_dir: str = "stock_para") -> Dict[str, Any]:
        p = Path(para_dir)
        default_fp = p / "default.json"
        symbol_fp = p / f"{symbol}.json"

        if not default_fp.exists():
            raise FileNotFoundError(f"Missing {default_fp}")

        with open(default_fp, "r", encoding="utf-8") as f:
            default_cfg = json.load(f)

        if symbol_fp.exists():
            with open(symbol_fp, "r", encoding="utf-8") as f:
                symbol_cfg = json.load(f)
            return deep_update(default_cfg, symbol_cfg)

        return default_cfg

    @staticmethod
    def _with_stat_year(trades_df: pd.DataFrame) -> pd.DataFrame:
        if trades_df is None or trades_df.empty:
            return pd.DataFrame()

        df = trades_df.copy()
        date_col = None
        for candidate in ("exit_date", "entry_date", "breakout_week"):
            if candidate in df.columns:
                date_col = candidate
                break
        if date_col is None:
            return pd.DataFrame()

        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        if "pnl_pct" in df.columns:
            df["pnl_pct"] = pd.to_numeric(df["pnl_pct"], errors="coerce")

        df["stat_year"] = df[date_col].dt.year
        df = df.dropna(subset=["stat_year"]).copy()
        df["stat_year"] = df["stat_year"].astype(int)
        return df

    @staticmethod
    def _add_box_volume_stats(boxes_df: pd.DataFrame, price_csv: str | Path) -> pd.DataFrame:
        out = boxes_df.copy() if isinstance(boxes_df, pd.DataFrame) else pd.DataFrame()
        stat_cols = ["box_volume_sum", "box_volume_avg", "box_trade_days"]
        for col in stat_cols:
            if col not in out.columns:
                out[col] = np.nan

        if out.empty or "start_date" not in out.columns or "end_date" not in out.columns:
            return out

        try:
            px = pd.read_csv(price_csv)
        except Exception:
            return out

        if px.empty or "Date" not in px.columns:
            return out

        px = px.copy()
        px["Date"] = pd.to_datetime(px["Date"], errors="coerce")
        if pd.api.types.is_datetime64tz_dtype(px["Date"]):
            px["Date"] = px["Date"].dt.tz_localize(None)
        px = px.dropna(subset=["Date"]).sort_values("Date")
        if px.empty:
            return out

        if "Volume" in px.columns:
            px["Volume"] = pd.to_numeric(px["Volume"], errors="coerce")
        else:
            px["Volume"] = np.nan

        box_start = pd.to_datetime(out["start_date"], errors="coerce")
        box_end = pd.to_datetime(out["end_date"], errors="coerce").fillna(px["Date"].max())
        if pd.api.types.is_datetime64tz_dtype(box_start):
            box_start = box_start.dt.tz_localize(None)
        if pd.api.types.is_datetime64tz_dtype(box_end):
            box_end = box_end.dt.tz_localize(None)

        sums = []
        avgs = []
        days = []
        dates = px["Date"]
        vols = px["Volume"]
        for start, end in zip(box_start, box_end):
            if pd.isna(start) or pd.isna(end):
                sums.append(np.nan)
                avgs.append(np.nan)
                days.append(0)
                continue

            mask = (dates >= start) & (dates <= end)
            seg_vol = vols.loc[mask]
            day_count = int(mask.sum())
            days.append(day_count)
            if day_count == 0:
                sums.append(np.nan)
                avgs.append(np.nan)
            else:
                sums.append(float(seg_vol.sum(skipna=True)))
                avgs.append(float(seg_vol.mean(skipna=True)) if seg_vol.notna().any() else np.nan)

        out["box_volume_sum"] = sums
        out["box_volume_avg"] = avgs
        out["box_trade_days"] = days
        return out

    @staticmethod
    def _attach_box_stats_to_trades(trades_df: pd.DataFrame, boxes_df: pd.DataFrame) -> pd.DataFrame:
        if trades_df is None or trades_df.empty or boxes_df is None or boxes_df.empty:
            return trades_df
        if "box_id" not in trades_df.columns or "box_id" not in boxes_df.columns:
            return trades_df

        stat_cols = ["box_volume_sum", "box_volume_avg", "box_trade_days"]
        keep_cols = ["box_id"] + [c for c in stat_cols if c in boxes_df.columns]
        if len(keep_cols) == 1:
            return trades_df

        out = trades_df.copy()
        out["_box_id_merge"] = pd.to_numeric(out["box_id"], errors="coerce")
        stats = boxes_df[keep_cols].copy()
        stats["_box_id_merge"] = pd.to_numeric(stats["box_id"], errors="coerce")
        stats = stats.drop(columns=["box_id"]).dropna(subset=["_box_id_merge"]).drop_duplicates("_box_id_merge")

        out = out.drop(columns=[c for c in stat_cols if c in out.columns], errors="ignore")
        out = out.merge(stats, on="_box_id_merge", how="left")
        out = out.drop(columns=["_box_id_merge"], errors="ignore")
        return out

    @staticmethod
    def _build_group_stats(df: pd.DataFrame, group_cols: list[str]) -> pd.DataFrame:
        if df is None or df.empty or "pnl_pct" not in df.columns:
            return pd.DataFrame()

        x = df.copy()
        x["pnl_pct"] = pd.to_numeric(x["pnl_pct"], errors="coerce")
        x = x.dropna(subset=["pnl_pct"]).copy()
        if x.empty:
            return pd.DataFrame()

        grp = x.groupby(group_cols, dropna=False)

        base = grp["pnl_pct"].agg(
            trades="size",
            total_pnl_pct_sum="sum",
            avg_pnl_pct="mean",
            median_pnl_pct="median",
        ).reset_index()

        wins = grp.apply(lambda g: (g["pnl_pct"] > 0).sum()).rename("wins").reset_index()
        comp_pct = grp["pnl_pct"].apply(
            lambda s: ((1.0 + s/100.0).prod() - 1.0) * 100.0
        ).rename("compounded_ret_pct").reset_index()

        out = base.merge(wins, on=group_cols, how="left").merge(comp_pct, on=group_cols, how="left")
        out["win_rate"] = out["wins"] / out["trades"]
        return out

    @staticmethod
    def _build_yearly_trade_summaries(trades_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        yearly_df = collectdata._with_stat_year(trades_df)
        if yearly_df.empty:
            return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

        if "strategy" not in yearly_df.columns:
            yearly_df["strategy"] = "UNKNOWN"
        yearly_df["strategy"] = yearly_df["strategy"].fillna("UNKNOWN").astype(str)

        def _with_annual_return(stats: pd.DataFrame) -> pd.DataFrame:
            if stats.empty:
                return stats
            stats = stats.copy()
            if "annual_return_pct" not in stats.columns and "compounded_ret_pct" in stats.columns:
                stats["annual_return_pct"] = stats["compounded_ret_pct"]
            return stats

        yearly_strategy_stats = collectdata._build_group_stats(yearly_df, ["stat_year", "strategy"])
        if not yearly_strategy_stats.empty:
            yearly_strategy_stats = _with_annual_return(yearly_strategy_stats)
            yearly_strategy_stats = yearly_strategy_stats[
                ["stat_year","strategy","trades","wins","win_rate","annual_return_pct","compounded_ret_pct","total_pnl_pct_sum","avg_pnl_pct","median_pnl_pct"]
            ].sort_values(
                ["stat_year","annual_return_pct","total_pnl_pct_sum","win_rate","trades"],
                ascending=[True, False, False, False, False],
            )

        yearly_symbol_group_cols = ["stat_year", "strategy", "symbol"] if "symbol" in yearly_df.columns else ["stat_year", "strategy"]
        yearly_symbol_stats = collectdata._build_group_stats(yearly_df, yearly_symbol_group_cols)
        if not yearly_symbol_stats.empty:
            yearly_symbol_stats = _with_annual_return(yearly_symbol_stats)
            yearly_symbol_stats = yearly_symbol_stats[
                yearly_symbol_group_cols + ["trades","wins","win_rate","annual_return_pct","compounded_ret_pct","total_pnl_pct_sum","avg_pnl_pct","median_pnl_pct"]
            ].sort_values(
                ["stat_year","annual_return_pct","total_pnl_pct_sum","win_rate","trades"],
                ascending=[True, False, False, False, False],
            )

        yearly_mode_stats = pd.DataFrame()
        if "entry_mode" in yearly_df.columns:
            yearly_mode_group_cols = (
                ["stat_year", "strategy", "symbol", "entry_mode"]
                if "symbol" in yearly_df.columns
                else ["stat_year", "strategy", "entry_mode"]
            )
            yearly_mode_stats = collectdata._build_group_stats(yearly_df, yearly_mode_group_cols)
            if not yearly_mode_stats.empty:
                yearly_mode_stats = _with_annual_return(yearly_mode_stats)
                yearly_mode_stats = yearly_mode_stats[
                    yearly_mode_group_cols + ["trades","wins","win_rate","annual_return_pct","compounded_ret_pct","total_pnl_pct_sum","avg_pnl_pct","median_pnl_pct"]
                ].sort_values(
                    ["stat_year","strategy","annual_return_pct","total_pnl_pct_sum","win_rate","trades"],
                    ascending=[True, True, False, False, False, False],
                )

        return yearly_strategy_stats, yearly_symbol_stats, yearly_mode_stats

    @staticmethod
    def _save_yearly_strategy_charts(
        yearly_strategy_stats: pd.DataFrame,
        output_dir: str | Path,
        file_prefix: str = "strategy_yearly",
    ) -> dict[str, str]:
        if yearly_strategy_stats is None or yearly_strategy_stats.empty:
            return {}

        required_cols = {"stat_year", "strategy", "annual_return_pct"}
        if not required_cols.issubset(yearly_strategy_stats.columns):
            return {}

        df = yearly_strategy_stats[["stat_year", "strategy", "annual_return_pct"]].copy()
        df["stat_year"] = pd.to_numeric(df["stat_year"], errors="coerce")
        df["annual_return_pct"] = pd.to_numeric(df["annual_return_pct"], errors="coerce")
        df["strategy"] = df["strategy"].fillna("UNKNOWN").astype(str)
        df = df.dropna(subset=["stat_year", "annual_return_pct"])
        if df.empty:
            return {}

        df["stat_year"] = df["stat_year"].astype(int)
        annual_pivot = (
            df.pivot_table(
                index="stat_year",
                columns="strategy",
                values="annual_return_pct",
                aggfunc="first",
            )
            .sort_index()
            .sort_index(axis=1)
            .fillna(0.0)
        )
        if annual_pivot.empty:
            return {}

        cumulative_pivot = ((1.0 + annual_pivot / 100.0).cumprod() - 1.0) * 100.0

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        annual_pivot_csv = out_dir / f"{file_prefix}_annual_return_pivot.csv"
        cumulative_pivot_csv = out_dir / f"{file_prefix}_cumulative_return_pivot.csv"
        annual_chart = out_dir / f"{file_prefix}_annual_return_chart.png"
        cumulative_chart = out_dir / f"{file_prefix}_cumulative_return_chart.png"

        annual_pivot.to_csv(annual_pivot_csv, encoding="utf-8-sig")
        cumulative_pivot.to_csv(cumulative_pivot_csv, encoding="utf-8-sig")

        def _plot_lines(plot_df: pd.DataFrame, title: str, out_path: Path) -> None:
            plt.switch_backend("Agg")
            fig, ax = plt.subplots(figsize=(12, 6), dpi=150)
            years = list(plot_df.index)
            for col in plot_df.columns:
                ax.plot(years, plot_df[col], marker="o", linewidth=2, label=str(col))

            ax.axhline(0, color="#666666", linewidth=0.8, alpha=0.7)
            ax.set_title(title)
            ax.set_xlabel("Year")
            ax.set_ylabel("Return (%)")
            ax.grid(True, axis="y", alpha=0.3)

            step = max(1, (len(years) + 29) // 30)
            ax.set_xticks(years[::step])
            ax.set_xticklabels([str(y) for y in years[::step]], rotation=45 if len(years) > 12 else 0)

            ax.legend(loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=8)
            fig.tight_layout()
            fig.savefig(out_path, bbox_inches="tight")
            plt.close(fig)

        _plot_lines(annual_pivot, "Annual Return by Strategy", annual_chart)
        _plot_lines(cumulative_pivot, "Cumulative Return by Strategy", cumulative_chart)

        return {
            "annual_pivot_csv": annual_pivot_csv.as_posix(),
            "cumulative_pivot_csv": cumulative_pivot_csv.as_posix(),
            "annual_chart": annual_chart.as_posix(),
            "cumulative_chart": cumulative_chart.as_posix(),
        }

    def batch_backtest_strategy(self, export_dir='SMA'):
        """
        批量回測資料夾內全部股票，回傳所有交易記錄DataFrame，並匯出Excel。
        """
        import os
        import pandas as pd
        from pathlib import Path

        # ---------- 小工具：把 trend_daily 壓成 segments（你原本用，這版 BOX v14 不一定用得到，先保留） ----------
        def _trend_daily_to_segments(trend_daily_df: pd.DataFrame) -> pd.DataFrame:
            if trend_daily_df is None or trend_daily_df.empty or 'uptrend' not in trend_daily_df.columns:
                return pd.DataFrame()

            df = trend_daily_df.sort_values('Date').reset_index(drop=True).copy()
            df['uptrend'] = df['uptrend'].fillna(False).astype(bool)

            segs = []
            in_seg = False
            start_i = None
            for i in range(len(df)):
                u = bool(df.loc[i, 'uptrend'])
                if (not in_seg) and u:
                    in_seg = True
                    start_i = i
                elif in_seg and (not u):
                    end_i = i - 1
                    segs.append((start_i, end_i))
                    in_seg = False
                    start_i = None
            if in_seg and start_i is not None:
                segs.append((start_i, len(df) - 1))

            out_rows = []
            for s, e in segs:
                r0 = df.loc[s]
                r1 = df.loc[e]
                out_rows.append({
                    'segment_start_date': r0['Date'],
                    'segment_end_date': r1['Date'],
                    'threshold': r0.get('threshold', None),
                    'anchor_pivot_date': r0.get('anchor_pivot_date', None),
                    'anchor_pivot_low': r0.get('anchor_pivot_low', None),
                    'breakout_week_end': r0.get('breakout_week_end', None),
                    'tp_price': r0.get('tp_price', None),
                })
            return pd.DataFrame(out_rows)

        # ---------- 路徑 ----------
        stockid_name = Path(self.stock_id_data).stem  # e.g. "ETF50"

        export_dir = self.address_dir + "/" + self.strategy
        os.makedirs(export_dir, exist_ok=True)

        stockid_dir = os.path.join(export_dir, stockid_name)
        os.makedirs(stockid_dir, exist_ok=True)

        export_path = os.path.join(stockid_dir, 'all_symbols_trades.csv')
        summary_path = os.path.join(stockid_dir, 'latest_trades_summary.csv')
        summurized_path = os.path.join(stockid_dir, 'SSP.csv')
        yearly_summary_path = os.path.join(stockid_dir, 'SSP_yearly.csv')
        yearly_summary_csv_path = os.path.join(stockid_dir, 'SSP_yearly.csv')
        yearly_strategy_summary_path = os.path.join(stockid_dir, 'strategy_yearly_summary.csv')
        yearly_strategy_summary_csv_path = os.path.join(stockid_dir, 'strategy_yearly_summary.csv')
        levels_path = os.path.join(stockid_dir, 'turn_candle_summary.csv')
        breakout_path = os.path.join(stockid_dir, 'breakouts_summary.csv')
        yearly_mode_summary_path = os.path.join(stockid_dir, 'VA_entry_mode_yearly_summary.csv')
        yearly_mode_summary_csv_path = os.path.join(stockid_dir, 'VA_entry_mode_yearly_summary.csv')

        # BOX 額外輸出
        boxes_path = os.path.join(stockid_dir, 'boxes_out.csv')
        boxes_path_w= os.path.join(stockid_dir, 'boxes_out_w.csv')
        daily_boxes_path  = os.path.join(stockid_dir, 'daily_with_boxes.csv')
        # VA 輸出
        daily_va = os.path.join(stockid_dir, 'D_VA.csv')
        weekly_va = os.path.join(stockid_dir, 'W_VA.csv')
        # ---------- 收集器 ----------
        results = []          # trades_df (所有策略都塞這裡)
        levels_results = []   # VA/VAR levels
        boxes_results = []    # BOX boxes_df
        mini_results  = []    # BOX mini_df
        mode_stats_rows = []  # VA per-symbol per-mode summary

        # ---------- 逐檔回測 ----------
        for filename in self.stock_id:
            if filename.endswith('.csv'):
                symbol = filename[:-4]
            else:
                symbol = filename
            if not filename.lower().endswith(".csv"):
                filename += ".csv"

            daily_csv = os.path.join(self.DK_folder, filename)
            weekly_csv = os.path.join(self.WK_folder, filename)
            h4_csv = os.path.join(self.H4K_folder, filename)
            monthly_csv = os.path.join(self.MK_folder, filename)

            if not os.path.exists(daily_csv):
                print(f'[警告] 找不到日線: {filename}')
                continue
            if not os.path.exists(weekly_csv):
                print(f'[警告] 找不到週線: {filename}')
                continue

            print(f'=== {symbol} 回測中 ({self.strategy}) ===')

            trades_df = pd.DataFrame()
            levels_df = None
            boxes_df = None
            mini_df = None
            #BOX_GENERATOR
            box_params_for_run = self._box_params_for_strategy()
            if box_params_for_run:
                engine = Box.Box_generator.BoxEngine(**box_params_for_run)
            else:
                engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")
            boxes, daily_map = engine.build_from_csv(daily_csv)
            boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)
            # gap_week=0 視為不啟用過濾（None）
            # boxes -> List[Box]，轉 df
            boxes_df = collectdata._add_box_volume_stats(pd.DataFrame([b.__dict__ for b in boxes]), daily_csv)
            boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
            boxes_df_w = collectdata._add_box_volume_stats(pd.DataFrame([c.__dict__ for c in boxes_w]), daily_csv)
            boxes_df_w.to_csv(boxes_path_w, index=False, encoding="utf-8-sig")
            #VA_GENERATOR
            td = Box.VA_detector.TurnDetector()
            daily_turns, weekly_turns, all_turns = td.detect_daily_weekly_from_csvs(
                daily_csv=daily_csv,
                weekly_csv=weekly_csv,
            )
            daily_turns.to_csv(daily_va, index=False, encoding="utf-8-sig")
            weekly_turns.to_csv(weekly_va, index=False, encoding="utf-8-sig")
            if self.strategy == "RSI":
                trades_df = collectdata.backtest_weekly_rsi_cross_long_short(
                    weekly_csv, daily_csv, self.TWII_wk_csv, show_summary=False
                )

            elif self.strategy == "SMA":
                with open(os.path.join(self.SMA_para, self.txt), "r", encoding="utf-8") as f:
                    cfg_json = json.load(f)
                override_cfg = getattr(self, "strategy_config_override", None)
                if isinstance(override_cfg, dict):
                    cfg_json.update(deepcopy(override_cfg))
                cfg_json = em.apply_entry_mode_config("SMA", cfg_json, em.config_entry_mode("SMA", cfg_json))

                cfg = SMA.SMA_strategy.WeeklyOnlyConfig(**cfg_json)
                if str(getattr(self, "A_period", "")).strip():
                    cfg.signal_tf = str(self.A_period).strip()
                if str(getattr(self, "B_period", "")).strip():
                    cfg.execution_tf = str(self.B_period).strip()

                execution_tf = SMA.SMA_strategy.normalize_tf(cfg.execution_tf)
                if execution_tf == "4h" and not os.path.exists(h4_csv):
                    print(f"[WARN] SMA {symbol}: missing 4H csv: {h4_csv}")
                    continue

                trades_df = SMA.SMA_strategy.backtest_weekly_only(
                    daily_csv,
                    weekly_csv,
                    cfg,
                    weekly_va,
                    boxes_path,
                    h4_csv=h4_csv if execution_tf == "4h" else None,
                )
                print(trades_df.head())

            elif self.strategy == "VA":
                #engine = Box.Box_generator.BoxEngine(anchor_date="2018-12-28", box_h=200, initial_state="up")
                if box_params_for_run:
                    engine = Box.Box_generator.BoxEngine(**box_params_for_run)
                else:
                    engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")
                boxes, daily_map = engine.build_from_csv(daily_csv)
                boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)

                # boxes -> List[Box]，轉 df（覆蓋到 stockid_dir 共用輸出）
                boxes_df = collectdata._add_box_volume_stats(pd.DataFrame([b.__dict__ for b in boxes]), daily_csv)
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = collectdata._add_box_volume_stats(pd.DataFrame([c.__dict__ for c in boxes_w]), daily_csv)
                boxes_df_w.to_csv(boxes_path_w, index=False, encoding="utf-8-sig")

                # VA detect
                td = Box.VA_detector.TurnDetector(Box.VA_detector.TurnDetectorConfig(value_scheme="classic"))  # "classic"
                daily_turns, weekly_turns, all_turns = td.detect_daily_weekly_from_csvs(
                    daily_csv=daily_csv,
                    weekly_csv=weekly_csv,
                )
                daily_turns.to_csv(daily_va, index=False, encoding="utf-8-sig")
                weekly_turns.to_csv(weekly_va, index=False, encoding="utf-8-sig")

                # Breakout
                rec = VA.breakouter.WeeklyVABreakoutRecorder(max_gap_weeks=8)
                breakout = rec.export_csv(
                    va_csv=weekly_va,
                    weekly_csv=weekly_csv,
                    out_csv=breakout_path,
                    only_broken=True
                )
                # --- Load VA config (json) ---
                with open(os.path.join(self.VA_para, self.txt), "r", encoding="utf-8") as f:
                    cfg_dict_base = json.load(f)

                # 動態欄位覆蓋（每個 symbol）
                cfg_dict_base["symbol"] = symbol
                # Box CSVs: provide both weekly and daily, choose via cfg_dict_base["box_tf"] ('week' or 'day')
                cfg_dict_base["boxes_week_csv"] = boxes_path_w
                cfg_dict_base["boxes_day_csv"] = boxes_path
                # backward compatibility (legacy single-path)
                #cfg_dict_base["boxes_csv"] = boxes_path_w
                cfg_dict_base["copy_price_csv_dir"] = stockid_dir
                entry_modes = cfg_dict_base.pop("entry_modes", ["breakout", "retest"])
                VA_mode=0
                # --- Run 3 entry modes separately ---
                if VA_mode==0:
                    mode_results = {}

                    with open(os.path.join(self.VA_para, self.txt), "r", encoding="utf-8") as f:
                        cfg_dict_base = json.load(f)
                    override_cfg = getattr(self, "strategy_config_override", None)
                    if isinstance(override_cfg, dict):
                        cfg_dict_base.update(deepcopy(override_cfg))
                    entry_modes = em.normalize_entry_modes("VA", cfg_dict_base.pop("entry_modes", entry_modes), allow_all=True)

                    #entry_modes = cfg_dict_base.pop("entry_modes", ["breakout", "retest"])

                    # 動態覆蓋每個 symbol 需要的欄位
                    cfg_dict_base["symbol"] = symbol

                    # 取得 BreakoutSummaryBacktestConfig 真正接受的欄位名稱
                    valid_cfg_fields = {f.name for f in dataclasses.fields(VA.VA_strategy_breakout.BreakoutSummaryBacktestConfig)}

                    for _mode in entry_modes:
                        cfg_this = deepcopy(cfg_dict_base)
                        cfg_this["entry_mode"] = _mode

                        # 只保留 config class 真正接受的欄位
                        cfg_clean = {k: v for k, v in cfg_this.items() if k in valid_cfg_fields}

                        cfg_mode = VA.VA_strategy_breakout.BreakoutSummaryBacktestConfig(**cfg_clean)

                        bt = VA.VA_strategy_breakout.BreakoutSummaryBacktester(cfg_mode)

                        # 依 box_tf 決定使用 day / week 的 box 檔
                        box_tf_now = str(getattr(cfg_mode, "box_tf", "day")).lower()
                        boxes_csv_for_run = boxes_path_w if box_tf_now == "week" else boxes_path

                        trades_df = bt.run(
                            breakouts_summary=breakout,
                            daily_csv=daily_csv,
                            weekly_csv=weekly_csv,
                            boxes_csv=boxes_csv_for_run,
                            start_date=None,
                            end_date=None,
                        )

                        summary = VA.VA_strategy_breakout.summarize_trades(trades_df)

                        mode_results[_mode] = {
                            "trades_df": trades_df,
                            "summary": summary,
                        }

                    for _mode in entry_modes:
                        _trades_df = mode_results[_mode]["trades_df"]
                        _summary = mode_results[_mode]["summary"]

                        if isinstance(_trades_df, pd.DataFrame) and (not _trades_df.empty):
                            _trades_df = _trades_df.copy()
                            _trades_df["symbol"] = symbol
                            _trades_df["entry_mode"] = _mode
                            _trades_df["record_type"] = "completed_trade"
                            _trades_df["signal_status"] = "closed_trade"
                            _trades_df = _trades_df.drop(columns=["trigger_date"], errors="ignore")
                            results.append(_trades_df)

                        _pending_df = self._build_latest_week_pending_breakouts(
                            breakout,
                            daily_csv=daily_csv,
                            weekly_csv=weekly_csv,
                            symbol=symbol,
                            entry_mode=_mode,
                        )
                        if isinstance(_pending_df, pd.DataFrame) and (not _pending_df.empty):
                            results.append(_pending_df)

                        mode_stats_rows.append({
                            "symbol": symbol,
                            "entry_mode": _mode,
                            "trades": int(_summary.get("trades", 0) or 0),
                            "win_rate_pct": float(_summary.get("win_rate_pct", 0.0) or 0.0),
                            "avg_pnl_per_trade_pct": float(_summary.get("avg_pnl_per_trade_pct", 0.0) or 0.0),
                            "sum_pnl_pct": float(_summary.get("sum_pnl_pct", 0.0) or 0.0),
                            "compounded_ret_pct": float(_summary.get("compounded_ret_pct", 0.0) or 0.0),
                        })

                        print(
                            f"[VA-BS] {symbol} mode={_mode:10s} "
                            f"trades={int(_summary.get('trades', 0) or 0):3d} "
                            f"win_rate={float(_summary.get('win_rate_pct', 0.0) or 0.0):6.2f}% "
                            f"avg_pnl={float(_summary.get('avg_pnl_per_trade_pct', 0.0) or 0.0):8.3f}% "
                            f"sum_pnl={float(_summary.get('sum_pnl_pct', 0.0) or 0.0):8.2f}% "
                            f"comp_ret={float(_summary.get('compounded_ret_pct', 0.0) or 0.0):8.2f}%"
                        )
                if VA_mode==1:
                    # --- Load VA config (json) ---
                    with open(os.path.join(self.VA_para, self.txt), "r", encoding="utf-8") as f:
                        cfg_dict_base = json.load(f)

                    # 動態欄位覆蓋（每個 symbol）
                    cfg_dict_base["symbol"] = symbol
                    # Box CSVs: provide both weekly and daily, choose via cfg_dict_base["box_tf"] ('week' or 'day')
                    cfg_dict_base["boxes_week_csv"] = boxes_path_w
                    cfg_dict_base["boxes_day_csv"] = boxes_path
                    # backward compatibility (legacy single-path)
                    #cfg_dict_base["boxes_csv"] = boxes_path_w
                    cfg_dict_base["copy_price_csv_dir"] = stockid_dir
                    #entry_modes = cfg_dict_base.pop("entry_modes", ["breakout", "retest"])
                    # --- Run 3 entry modes separately ---
                    #entry_modes = ["no_retest_strict", "va_retest", "breakout_body_retest"]
                    entry_modes = ["no_retest_strict"]
                    for _mode in entry_modes:
                        cfg_dict = deepcopy(cfg_dict_base)
                        cfg_dict["entry_mode"] = _mode

                        try:
                            cfg = VA.VA_strategy.VABacktestConfig(**cfg_dict)
                        except TypeError as e:
                            raise TypeError(
                                f"VABacktestConfig does not accept entry_mode='{_mode}'. "
                                f"Please update VA/VA_strategy.py to the entry_mode version. Original error: {e}"
                            )

                        va_engine = VA.VA_strategy.VA_strategy(cfg)
                        _trades_df, _levels_df, breakouts_df = va_engine.run(
                            weekly_csv=weekly_csv,
                            daily_csv=daily_csv,
                            turns_df=weekly_turns
                        )
                        _pending_df = self._build_latest_week_pending_breakouts(
                            breakouts_df,
                            daily_csv=daily_csv,
                            weekly_csv=weekly_csv,
                            symbol=symbol,
                            entry_mode=_mode,
                        )
                        if isinstance(_trades_df, pd.DataFrame) and (not _trades_df.empty):
                            _trades_df = _trades_df.copy()
                            _trades_df["symbol"] = symbol
                            _trades_df["entry_mode"] = _mode
                            _trades_df["record_type"] = "completed_trade"
                            _trades_df["signal_status"] = "closed_trade"
                            # remove trigger_date if exists (user request)
                            _trades_df = _trades_df.drop(columns=["trigger_date"], errors="ignore")
                            results.append(_trades_df)

                        if isinstance(_pending_df, pd.DataFrame) and (not _pending_df.empty):
                            results.append(_pending_df)

                        if isinstance(_trades_df, pd.DataFrame) and (not _trades_df.empty):
                            # ---- per-symbol per-mode quick summary (for terminal & files) ----
                            if "pnl_pct" in _trades_df.columns:
                                s = pd.to_numeric(_trades_df["pnl_pct"], errors="coerce").dropna()
                                if len(s) > 0:
                                    win_rate = float((s > 0).mean() * 100.0)
                                    avg_pnl = float(s.mean())
                                    sum_pnl = float(s.sum())
                                    comp_ret = float((1.0 + s/100.0).prod() - 1.0) * 100.0
                                else:
                                    win_rate = 0.0
                                    avg_pnl = 0.0
                                    sum_pnl = 0.0
                                    comp_ret = 0.0
                            else:
                                win_rate = 0.0
                                avg_pnl = 0.0
                                sum_pnl = 0.0
                                comp_ret = 0.0

                            mode_stats_rows.append({
                                "symbol": symbol,
                                "entry_mode": _mode,
                                "trades": int(len(_trades_df)),
                                "win_rate_pct": win_rate,
                                "avg_pnl_per_trade_pct": avg_pnl,
                                "sum_pnl_pct": sum_pnl,
                                "compounded_ret_pct": comp_ret,
                            })

                            print(f"[VA] {symbol} mode={_mode:22s} trades={len(_trades_df):3d} "
                                f"avg_pnl={avg_pnl:8.3f}% win_rate={win_rate:6.2f}% sum_pnl={sum_pnl:8.2f}% comp_ret={comp_ret:8.2f}%")
                        else:
                            mode_stats_rows.append({
                                "symbol": symbol,
                                "entry_mode": _mode,
                                "trades": 0,
                                "win_rate_pct": 0.0,
                                "avg_pnl_per_trade_pct": 0.0,
                                "sum_pnl_pct": 0.0,
                                "compounded_ret_pct": 0.0,
                            })
                            print(f"[VA] {symbol} mode={_mode:22s} trades=  0 avg_pnl=   0.000% win_rate=  0.00% sum_pnl=   0.00% comp_ret=   0.00%")

                        if isinstance(_levels_df, pd.DataFrame) and (not _levels_df.empty):
                            _lv = _levels_df.copy()
                            _lv['symbol'] = symbol
                            _lv['entry_mode'] = _mode
                            levels_results.append(_lv)

            elif self.strategy == "MVA":
                with open(os.path.join(self.MVA_para, self.txt), "r", encoding="utf-8-sig") as f:
                    cfg = json.load(f)
                override_cfg = getattr(self, "strategy_config_override", None)
                if isinstance(override_cfg, dict):
                    cfg.update(deepcopy(override_cfg))
                entry_mode = em.config_entry_mode("MVA", cfg)
                cfg = em.apply_entry_mode_config("MVA", cfg, entry_mode)

                cfg["symbol"] = symbol
                cfg["boxes_day_csv"] = boxes_path
                cfg["boxes_csv"] = boxes_path
                cfg["monthly_csv"] = monthly_csv if os.path.exists(monthly_csv) else None

                valid_cfg_fields = {f.name for f in dataclasses.fields(MVA.MVA_strategy.MVABacktestConfig)}
                cfg_clean = {k: v for k, v in cfg.items() if k in valid_cfg_fields}

                mva_engine = MVA.MVA_strategy.MVA_strategy(
                    MVA.MVA_strategy.MVABacktestConfig(**cfg_clean)
                )
                trades_df = mva_engine.run(
                    daily_csv=daily_csv,
                    monthly_csv=cfg_clean.get("monthly_csv"),
                    daily_turns=daily_turns,
                )
                if isinstance(trades_df, pd.DataFrame) and (not trades_df.empty):
                    trades_df = trades_df.copy()
                    trades_df["symbol"] = symbol
                    trades_df["strategy"] = "MVA"
                    if "entry_mode" not in trades_df.columns:
                        trades_df["entry_mode"] = entry_mode
                    else:
                        trades_df["entry_mode"] = trades_df["entry_mode"].replace("", pd.NA).fillna(entry_mode)
                    if "record_type" not in trades_df.columns:
                        trades_df["record_type"] = "completed_trade"
                    else:
                        trades_df["record_type"] = trades_df["record_type"].replace("", pd.NA).fillna("completed_trade")
                    if "signal_status" not in trades_df.columns:
                        trades_df["signal_status"] = "closed_trade"
                    else:
                        trades_df["signal_status"] = trades_df["signal_status"].replace("", pd.NA).fillna("closed_trade")
                print("trades:", len(trades_df))

            elif self.strategy == "VAS": #For JP
                #engine = Box.Box_generator.BoxEngine(anchor_date="2018-12-28", box_h=200, initial_state="up")
                if box_params_for_run:
                    engine = Box.Box_generator.BoxEngine(**box_params_for_run)
                else:
                    engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")
                boxes, daily_map = engine.build_from_csv(daily_csv)
                boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)
                # gap_week=0 視為不啟用過濾（None）
                # boxes -> List[Box]，轉 df
                boxes_df = collectdata._add_box_volume_stats(pd.DataFrame([b.__dict__ for b in boxes]), daily_csv)
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = collectdata._add_box_volume_stats(pd.DataFrame([c.__dict__ for c in boxes_w]), daily_csv)
                boxes_df_w.to_csv(boxes_path_w, index=False, encoding="utf-8-sig")
                #VA detect
                td = Box.VA_detector.TurnDetector()
                daily_turns, weekly_turns, all_turns = td.detect_daily_weekly_from_csvs(
                    daily_csv=daily_csv,
                    weekly_csv=weekly_csv,
                )
                daily_turns.to_csv(daily_va, index=False, encoding="utf-8-sig")
                weekly_turns.to_csv(weekly_va, index=False, encoding="utf-8-sig")
                cfg = VAS.VAS_strategy.VABacktestConfig(
                    signal_tf="week",
                    retest_tf="day",                   # 回測用日線
                    post_retest_lookahead_periods=2,   # 回測週數（可調）
                    retest_tol=0.0,                    # 回測容忍度（可調）
                    exit_mode="box",                   # TP=box
                    tp_method="touch",   # 新增：touch 或 touch_close
                    sl_tf="day",                      # 週線 SL
                    boxes_csv=boxes_path_w,
                    show_summary=True,
                )

                va_engine = VAS.VAS_strategy.VA_strategy(cfg)
                trades_df, levels_df = va_engine.run(weekly_csv=weekly_csv, daily_csv=daily_csv, turns_df=weekly_turns)

                if isinstance(levels_df, pd.DataFrame) and (not levels_df.empty):
                    _lv = levels_df.copy()
                    _lv['symbol'] = symbol
                    levels_results.append(_lv)

            elif self.strategy == "BOX":

                # BOX engine parameters:
                # - If txt is a BOX config file (e.g., USI.txt), use self.box_params
                # - Otherwise fallback to defaults below
                if getattr(self, 'box_params', None):
                    engine = Box.Box_generator.BoxEngine(**self.box_params)
                else:
                    engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")
                boxes, daily_map = engine.build_from_csv(daily_csv)#SP:200 20181221 up #NAS:1500  20181221 up #NIP:3000 20181221 up #DOW:2000  20181221 up 
                boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)#EN 0.03 20180420 down
                # boxes -> List[Box]，轉 df
                boxes_df = collectdata._add_box_volume_stats(pd.DataFrame([b.__dict__ for b in boxes]), daily_csv)
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = collectdata._add_box_volume_stats(pd.DataFrame([c.__dict__ for c in boxes_w]), daily_csv)
                boxes_df_w.to_csv(boxes_path_w, index=False, encoding="utf-8-sig") 
                # daily_map -> 每天狀態/箱子/refs 的追蹤表
                daily_map.to_csv(daily_boxes_path, encoding="utf-8-sig")
                td = Box.VA_detector.TurnDetector()
                #VA detect
                daily_turns, weekly_turns, all_turns = td.detect_daily_weekly_from_csvs(
                    daily_csv=daily_csv,
                    weekly_csv=weekly_csv,
                )
                daily_turns.to_csv(daily_va, index=False, encoding="utf-8-sig")
                weekly_turns.to_csv(weekly_va, index=False, encoding="utf-8-sig")
                
                box_in_backtest=boxes_w #boxes boxes_w
                with open(self.BoxVA_para+"/"+self.txt, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                override_cfg = getattr(self, "strategy_config_override", None)
                if isinstance(override_cfg, dict):
                    cfg.update(deepcopy(override_cfg))
                cfg = em.apply_entry_mode_config("BOX", cfg, em.config_entry_mode("BOX", cfg))
                cfg.pop("entry_mode", None)
                cfg.pop("box_h", None)
                cfg.pop("box_size_mode", None)
                '''
                box_entry_rules_ = {
                        "up":           {"enable_entry": True, "require_retest": False},
                        "down":         {"enable_entry": True, "require_retest": True},
                        "reverse_up":   {"enable_entry": True, "require_retest": True},
                        "reverse_down": {"enable_entry": True, "require_retest": True},
                    }               
                trades_df = Box.BoxVA_strategy_boxloop.backtest_box_va_retest_strategy_runtime( #BoxVA_strategy_boxloop BoxVA_strategy
                    daily_csv=daily_csv,
                    boxes=box_in_backtest,
                    weekly_turns=weekly_turns,
                    daily_turns=daily_turns,     # accepted

                    retest_tolerance=0.2,    
                    TP_method = "level",     # TP_method="level" 用 TP level；"touch_close" 用觸發日收盤價
                    tp_next_box_requires_same_trend=True, #TP 的趨勢限制
                    tp_tolerance=0,

                    box_break_rule= "trend_direction_only",  #box_break_rule="trend_direction_only" box_break_rule="any"
                    allow_sameweek_va=True, #週VA支撐取點
                    box_entry_rules = box_entry_rules_,
                    allow_prev_retest_entry=False,  # 前一周有回測也算
                    prev_retest_lookback_weeks=1,
                    max_pending_weeks=10,

                    stop_loss_mode='recent_va',
                    sl_tf='week',
                    allow_stop_and_reverse_sameweek=True, #同週SL後進場
                    out_trades_path="trades_out.csv",
                    use_ma5_exit_reentry=False,   # ✅ 開啟 MA5 先出再進
                    ma_days=5,                   # ✅ 五日均線（可不寫，預設就是 5）
                )
                '''
                trades_df = Box.BoxVA_strategy_boxloop.backtest_box_va_retest_strategy_runtime(
                    daily_csv=daily_csv,
                    boxes=box_in_backtest,
                    weekly_turns=weekly_turns,
                    daily_turns=daily_turns,
                    **cfg
                )
                print("trades:", len(trades_df))

            elif self.strategy == "BOX_day":
                daily_map.to_csv(daily_boxes_path, encoding="utf-8-sig")
                cfg_path = os.path.join(self.BoxDay_para, self.txt)
                if os.path.isfile(cfg_path):
                    with open(cfg_path, "r", encoding="utf-8-sig") as f:
                        cfg = json.load(f)
                else:
                    cfg = deepcopy(Box.BoxDay_strategy.DEFAULT_BOX_DAY_CONFIG)
                override_cfg = getattr(self, "strategy_config_override", None)
                if isinstance(override_cfg, dict):
                    cfg.update(deepcopy(override_cfg))
                cfg = em.apply_entry_mode_config("BOX_day", cfg, em.config_entry_mode("BOX_day", cfg))
                cfg.pop("enabled", None)
                cfg.pop("box_h", None)
                cfg.pop("box_size_mode", None)

                out_trades_path = cfg.get("out_trades_path", "trades_out_box_day.csv")
                if not os.path.isabs(str(out_trades_path)):
                    cfg["out_trades_path"] = os.path.join(stockid_dir, str(out_trades_path))

                trades_df = Box.BoxDay_strategy.backtest_box_day_va_retest_strategy_runtime(
                    daily_csv=daily_csv,
                    boxes=boxes,
                    daily_turns=daily_turns,
                    **cfg
                )
                print("trades:", len(trades_df))

            elif self.strategy == "BOX_reverse":
                daily_map.to_csv(daily_boxes_path, encoding="utf-8-sig")
                box_in_backtest = boxes_w
                cfg_path = os.path.join(self.BoxReverse_para, self.txt)
                if os.path.isfile(cfg_path):
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                else:
                    cfg = deepcopy(Box.Box_reverse_strategy.DEFAULT_BOX_REVERSE_CONFIG)
                override_cfg = getattr(self, "strategy_config_override", None)
                if isinstance(override_cfg, dict):
                    cfg.update(deepcopy(override_cfg))
                cfg = em.apply_entry_mode_config("BOX_reverse", cfg, em.config_entry_mode("BOX_reverse", cfg))
                cfg.pop("box_h", None)
                cfg.pop("box_size_mode", None)

                out_trades_path = cfg.get("out_trades_path", "trades_out_reverse.csv")
                if not os.path.isabs(str(out_trades_path)):
                    cfg["out_trades_path"] = os.path.join(stockid_dir, str(out_trades_path))

                trades_df = Box.Box_reverse_strategy.backtest_box_reverse_strategy_runtime(
                    daily_csv=daily_csv,
                    boxes=box_in_backtest,
                    weekly_turns=weekly_turns,
                    daily_turns=daily_turns,
                    **cfg
                )
                print("trades:", len(trades_df))

            elif self.strategy == "WDVA":
                engine = Box.Box_generator.BoxEngine(anchor_date="2018-09-21", box_h=200, initial_state="down")#USI:3 20180216 up #SP 200 20180921 down #EU:0.022 20180216 down JP:5 20180323 down 
                boxes, daily_map = engine.build_from_csv(daily_csv)                                            
                boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)
                # boxes -> List[Box]，轉 df
                boxes_df = collectdata._add_box_volume_stats(pd.DataFrame([b.__dict__ for b in boxes]), daily_csv)
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = collectdata._add_box_volume_stats(pd.DataFrame([c.__dict__ for c in boxes_w]), daily_csv)
                boxes_df_w.to_csv(boxes_path_w, index=False, encoding="utf-8-sig")
                # daily_map -> 每天狀態/箱子/refs 的追蹤表
                daily_map.to_csv(daily_boxes_path, encoding="utf-8-sig")
                td = Box.VA_detector.TurnDetector()
                #VA detect
                daily_turns, weekly_turns, all_turns = td.detect_daily_weekly_from_csvs(
                    daily_csv=daily_csv,
                    weekly_csv=weekly_csv,
                )
                daily_turns.to_csv(daily_va, index=False, encoding="utf-8-sig")
                weekly_turns.to_csv(weekly_va, index=False, encoding="utf-8-sig")
                s = Box.WVA_breakout_DVA_tp.VABreakoutBoxTPReentryBoxesStrategyV3(box_h_fallback=3)
                trades_df, equity_df, summary = s.backtest(
                    weekly_csv=weekly_csv,
                    daily_csv=daily_csv,
                    weekly_va=weekly_va,
                    daily_va=daily_va,
                    boxes_csv=boxes_path_w,
                    symbol="SP",
                )
                print(summary)

            # ---------- 收集 trades ----------
            if (self.strategy != "VA") and isinstance(trades_df, pd.DataFrame) and (not trades_df.empty):
                box_stats_source = boxes_df_w if self.strategy in ("BOX", "BOX_reverse", "VAS", "WDVA") else boxes_df
                trades_df = collectdata._attach_box_stats_to_trades(trades_df, box_stats_source)
                # 若策略沒塞 symbol 欄位，補上
                if 'symbol' not in trades_df.columns:
                    trades_df = trades_df.copy()
                    trades_df['symbol'] = symbol
                results.append(trades_df)

        # ---------- 匯總輸出 ----------
        # 先輸出 BOX 額外表（即使沒有 trades 也可）
        if boxes_results:
            all_boxes = pd.concat(boxes_results, ignore_index=True)
            all_boxes = all_boxes.apply(
                lambda x: x.dt.tz_localize(None) if pd.api.types.is_datetime64tz_dtype(x) else x
            )
            all_boxes.to_csv(boxes_path, index=False, encoding="utf-8-sig")
            print(f'已存檔：{boxes_path}')

        if mini_results:
            all_mini = pd.concat(mini_results, ignore_index=True)
            all_mini = all_mini.apply(
                lambda x: x.dt.tz_localize(None) if pd.api.types.is_datetime64tz_dtype(x) else x
            )
            all_mini.to_csv(mini_path, index=False, encoding="utf-8-sig")
            print(f'已存檔：{mini_path}')

        # 沒有任何交易
        if not results:
            print('沒有符合條件的交易')
            return pd.DataFrame()

        all_trades = pd.concat(results, ignore_index=True)
        all_trades = all_trades.apply(
            lambda x: x.dt.tz_localize(None) if pd.api.types.is_datetime64tz_dtype(x) else x
        )
        if self.strategy in ("SMA", "WDVA") and "pnl_pct" in all_trades.columns:
            all_trades["pnl_pct_raw"] = pd.to_numeric(all_trades["pnl_pct"], errors="coerce")
            all_trades["pnl_pct"] = all_trades["pnl_pct_raw"] * 100.0
            all_trades["pnl_pct_unit"] = "percent_normalized_from_decimal"
        if "record_type" not in all_trades.columns:
            all_trades["record_type"] = "completed_trade"
        else:
            all_trades["record_type"] = all_trades["record_type"].fillna("completed_trade")
        if "signal_status" not in all_trades.columns:
            all_trades["signal_status"] = ""
        else:
            all_trades["signal_status"] = all_trades["signal_status"].fillna("")
        if "strategy" not in all_trades.columns:
            all_trades["strategy"] = self.strategy
        else:
            all_trades["strategy"] = all_trades["strategy"].replace("", pd.NA).fillna(self.strategy)

        # 全部交易明細
        all_trades.to_csv(export_path, index=False, encoding="utf-8-sig")
        print(f'\n--- 完成，已輸出至 {export_path} ---')

        # ===== 最新一筆 per symbol =====
        sort_cols = [c for c in ['symbol', 'entry_date'] if c in all_trades.columns]
        if sort_cols:
            all_trades_sorted = all_trades.sort_values(sort_cols)
            latest_trades = all_trades_sorted.groupby('symbol').tail(1)

            want_cols = [
                'strategy', 'symbol', 'record_type', 'signal_status',
                'breakout_week', 'entry_date', 'entry_price', 'exit_date', 'exit_price',
                'direction', 'pnl', 'pnl_pct',
                'box_volume_sum', 'box_volume_avg', 'box_trade_days',
            ]
            exist_cols = [c for c in want_cols if c in latest_trades.columns]
            latest_trades_simple = latest_trades[exist_cols].copy()
            if 'direction' not in latest_trades_simple.columns:
                latest_trades_simple['direction'] = ''

            print("\n=== 每支股票最近一筆進出場資訊 ===")
            #print(latest_trades_simple)
            latest_trades_simple.to_csv(summary_path, index=False, encoding="utf-8-sig")
            print(f'已存檔：{summary_path}')
        else:
            print("\n[提示] all_trades 沒有 entry_date 欄位，略過 latest_trades_summary。")

        # ===== per-symbol 統計（用 pnl_pct）=====
        if 'symbol' in all_trades.columns and 'pnl_pct' in all_trades.columns:
            _tmp = all_trades.copy()
            _tmp['pnl_pct'] = pd.to_numeric(_tmp['pnl_pct'], errors='coerce')
            _tmp = _tmp.dropna(subset=['pnl_pct'])

            if not _tmp.empty:
                grp = _tmp.groupby('symbol', dropna=False)

                base = grp['pnl_pct'].agg(
                    trades='size',
                    total_pnl_pct_sum='sum',
                    avg_pnl_pct='mean',
                    median_pnl_pct='median',
                ).reset_index()

                wins = grp.apply(lambda g: (g['pnl_pct'] > 0).sum()).rename('wins').reset_index()

                comp_pct = grp['pnl_pct'].apply(lambda s: ((1.0 + s/100.0).prod() - 1.0) * 100.0) \
                                        .rename('compounded_ret_pct') \
                                        .reset_index()

                symbol_stats = base.merge(wins, on='symbol', how='left').merge(comp_pct, on='symbol', how='left')
                symbol_stats['win_rate'] = symbol_stats['wins'] / symbol_stats['trades']

                box_stat_cols = []
                box_stat_aggs = {}
                if 'box_trade_days' in _tmp.columns:
                    box_stat_aggs['avg_box_trade_days'] = ('box_trade_days', 'mean')
                    box_stat_cols.append('avg_box_trade_days')
                if 'box_volume_sum' in _tmp.columns:
                    box_stat_aggs['avg_box_volume_sum'] = ('box_volume_sum', 'mean')
                    box_stat_cols.append('avg_box_volume_sum')
                if 'box_volume_avg' in _tmp.columns:
                    box_stat_aggs['avg_box_volume_avg'] = ('box_volume_avg', 'mean')
                    box_stat_cols.append('avg_box_volume_avg')
                if box_stat_aggs:
                    box_stats = grp.agg(**box_stat_aggs).reset_index()
                    symbol_stats = symbol_stats.merge(box_stats, on='symbol', how='left')

                symbol_stats = symbol_stats[
                    ['symbol','trades','wins','win_rate','compounded_ret_pct','total_pnl_pct_sum','avg_pnl_pct','median_pnl_pct'] + box_stat_cols
                ].sort_values(['compounded_ret_pct','total_pnl_pct_sum','win_rate','trades'],
                            ascending=[False, False, False, False])

                symbol_stats.to_csv(summurized_path, index=False, encoding='utf-8-sig')

                print(f"已存檔：{summurized_path}")
                print("\n=== 每個 symbol 統計（Top 10 by compounded_ret_pct）===")
                print(symbol_stats.head(10).to_string(index=False))
            else:
                print("\n[提示] pnl_pct 全是空的，略過 per-symbol 統計。")
        else:
            print("\n[提示] 缺 symbol 或 pnl_pct 欄位，略過 per-symbol 統計。")

        yearly_strategy_stats, yearly_symbol_stats, yearly_mode_stats = self._build_yearly_trade_summaries(all_trades)
        if not yearly_strategy_stats.empty:
            yearly_strategy_stats.to_csv(yearly_strategy_summary_path, index=False, encoding="utf-8-sig")
            print(f"Saved: {yearly_strategy_summary_path}")
            yearly_chart_paths = self._save_yearly_strategy_charts(yearly_strategy_stats, stockid_dir)
            if yearly_chart_paths:
                print(f"Saved: {yearly_chart_paths['annual_chart']}")
                print(f"Saved: {yearly_chart_paths['cumulative_chart']}")
                print(f"Saved: {yearly_chart_paths['annual_pivot_csv']}")
                print(f"Saved: {yearly_chart_paths['cumulative_pivot_csv']}")
            print("\n=== Yearly strategy return ===")
            print(yearly_strategy_stats.to_string(index=False))
        else:
            print("\n[INFO] Could not build yearly strategy summary.")

        if not yearly_symbol_stats.empty:
            yearly_symbol_stats.to_csv(yearly_summary_path, index=False, encoding="utf-8-sig")
            print(f"已存檔：{yearly_summary_path}")
            print("\n=== 每年統計（Top 20）===")
            print(yearly_symbol_stats.head(20).to_string(index=False))
        else:
            print("\n[提示] 無法建立 yearly symbol summary。")

        if not yearly_mode_stats.empty:
            yearly_mode_stats.to_csv(yearly_mode_summary_path, index=False, encoding="utf-8-sig")
            print(f"已存檔：{yearly_mode_summary_path}")

        # ===== levels 匯總 =====
        if levels_results:
            all_levels = pd.concat(levels_results, ignore_index=True)
            all_levels = all_levels.apply(
                lambda x: x.dt.tz_localize(None) if pd.api.types.is_datetime64tz_dtype(x) else x
            )
            all_levels.to_csv(levels_path, index=False, encoding="utf-8-sig")
            print(f'已存檔：{levels_path}')

        
        # ===== VA entry_mode 結論輸出（每個 mode 一個檔）=====
        if mode_stats_rows:
            mode_stats_df = pd.DataFrame(mode_stats_rows)
            mode_stats_df.to_csv(os.path.join(stockid_dir, "VA_entry_mode_summary.csv"), index=False, encoding="utf-8-sig")

            entry_modes = ["no_retest_strict", "va_retest", "breakout_body_retest"]
            for _mode in entry_modes:
                mdf = mode_stats_df[mode_stats_df["entry_mode"] == _mode].copy()
                # overall row
                overall = {
                    "symbol": "__ALL__",
                    "entry_mode": _mode,
                    "trades": int(mdf["trades"].sum()) if not mdf.empty else 0,
                    "win_rate_pct": float(
                        (mdf["win_rate_pct"] * mdf["trades"]).sum() / max(float(mdf["trades"].sum()), 1.0)
                    ) if not mdf.empty else 0.0,
                    "sum_pnl_pct": float(mdf["sum_pnl_pct"].sum()) if not mdf.empty else 0.0,
                    "compounded_ret_pct": float(
                        (1.0 + pd.to_numeric(mdf["compounded_ret_pct"], errors="coerce").fillna(0.0)/100.0).prod() - 1.0
                    ) * 100.0 if not mdf.empty else 0.0,
                }
# ===== 終端輸出總結 =====
        print('總筆數:', len(all_trades))
        if "pnl" in all_trades.columns:
            print('勝率:', (all_trades["pnl"] > 0).mean())
        if "pnl_pct" in all_trades.columns:
            print('總損益:', pd.to_numeric(all_trades["pnl_pct"], errors='coerce').sum())

        return all_trades

    def backtest_retest_first_support_tp(
        *,
        boxes_df: pd.DataFrame,
        weekly_turns: pd.DataFrame,     # TurnDetector 的 weekly_turns
        daily_csv: str,                # 你的 daily_csv 路徑（DK）
        weekly_csv: str,               # 你的 weekly_csv 路徑（WK）
        tp_tolerance: float = 0.0,     # 日線TP容忍
        retest_tolerance: float = 0.0, # 日線回測箱緣容忍
        allow_sameweek_va: bool = True,
        encoding: Optional[str] = None,
        ) -> pd.DataFrame:
        """
        策略（多空對稱）：

        進場分兩種：
        - 若突破的是 reverse_up(多) / reverse_down(空)：週K突破/跌破當週收盤直接進場
        - 若突破的是 up(多) / down(空)：需日線回測箱緣成功才進場
                多：下跌K + 上漲K，且區間觸及 box_top（含 retest_tolerance）
                空：上漲K + 下跌K，且區間觸及 box_bottom（含 retest_tolerance）

        停損（週線）：
        - 跌破(多)/站回(空)「第一個支撐/壓力」才停損
        - 第一個支撐/壓力 = 優先取「突破當週及突破後」最新的 WVA 支撐/壓力
            若不存在，退回「上一個箱子內、離突破週最近」的支撐/壓力

        停利（日線）：
        - 多：日K High >= (box_top + box_h) - tp_tolerance
        - 空：日K Low  <= (box_bottom - box_h) + tp_tolerance
        - 以目標價出場
        """

        # -----------------------------
        # 1) Load DK/WK
        # -----------------------------
        dk = pd.read_csv(daily_csv, encoding=encoding, parse_dates=["Date"])
        wk = pd.read_csv(weekly_csv, encoding=encoding, parse_dates=["Date"])

        for df in (dk, wk):
            df.columns = [c.strip() for c in df.columns]
            df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
            df.sort_values("Date", inplace=True)
            df.reset_index(drop=True, inplace=True)
            for col in ["Open", "High", "Low", "Close"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        dk = dk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).reset_index(drop=True)
        wk = wk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).reset_index(drop=True)

        wk_dates = np.array(sorted(pd.to_datetime(wk["Date"].values)))
        wk_close_map = dict(zip(wk["Date"].map(pd.Timestamp), wk["Close"].astype(float)))

        def map_week_end(d: pd.Timestamp) -> pd.Timestamp:
            pos = wk_dates.searchsorted(np.datetime64(d), side="left")
            if pos >= len(wk_dates):
                return pd.Timestamp(wk_dates[-1])
            return pd.Timestamp(wk_dates[pos])

        dk["week_end"] = dk["Date"].apply(map_week_end)

        # -----------------------------
        # 2) Normalize WVA (weekly_turns)
        # -----------------------------
        wva = weekly_turns.copy()
        wva.columns = [c.strip() for c in wva.columns]

        # TurnDetector 會有: tf,type,turn_date,value
        if "tf" in wva.columns:
            wva["tf"] = wva["tf"].astype(str).str.lower().str.strip()
            wva = wva[wva["tf"].isin(["week", "weekly", "w"])].copy()

        wva["type"] = wva["type"].astype(str).str.lower().str.strip()
        wva["turn_date"] = pd.to_datetime(wva["turn_date"], errors="coerce")
        wva["value"] = pd.to_numeric(wva["value"], errors="coerce")
        wva = wva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

        # -----------------------------
        # 3) Normalize boxes_df
        # -----------------------------
        bx = boxes_df.copy()
        bx.columns = [c.strip() for c in bx.columns]

        need = {"box_id", "trend", "start_date", "end_date", "box_top", "box_bottom", "box_h"}
        miss = need - set(bx.columns)
        if miss:
            raise ValueError(f"boxes_df missing columns: {miss}. Got: {list(bx.columns)}")

        bx["start_date"] = pd.to_datetime(bx["start_date"], errors="coerce")
        bx["end_date"] = pd.to_datetime(bx["end_date"], errors="coerce")
        bx["box_id"] = pd.to_numeric(bx["box_id"], errors="coerce")
        bx["box_top"] = pd.to_numeric(bx["box_top"], errors="coerce")
        bx["box_bottom"] = pd.to_numeric(bx["box_bottom"], errors="coerce")
        bx["box_h"] = pd.to_numeric(bx["box_h"], errors="coerce")
        bx["trend"] = bx["trend"].astype(str)

        bx = bx.dropna(subset=["box_id", "start_date", "end_date", "box_top", "box_bottom", "box_h"]) \
            .sort_values("start_date").reset_index(drop=True)

        boxes_by_id: Dict[int, pd.Series] = {int(r["box_id"]): r for _, r in bx.iterrows()}

        def active_box(date: pd.Timestamp) -> Optional[pd.Series]:
            m = bx[(bx["start_date"] <= date) & (bx["end_date"] >= date)]
            if not m.empty:
                return m.iloc[-1]
            m = bx[bx["start_date"] <= date]
            return None if m.empty else m.iloc[-1]

        # -----------------------------
        # 4) WVA "first support/resistance"
        # -----------------------------
        def wva_latest_since(level_type: str, breakout_week: pd.Timestamp, current_week: pd.Timestamp) -> Optional[Tuple[float, pd.Timestamp]]:
            cand = wva[(wva["type"] == level_type) & (wva["turn_date"] >= breakout_week) & (wva["turn_date"] <= current_week)]
            if not allow_sameweek_va:
                cand = cand[cand["turn_date"] > breakout_week]
            if cand.empty:
                return None
            r = cand.iloc[-1]
            return float(r["value"]), pd.Timestamp(r["turn_date"])

        def wva_prev_box_nearest(level_type: str, prev_box_id: Optional[int], breakout_week: pd.Timestamp) -> Optional[Tuple[float, pd.Timestamp]]:
            if prev_box_id is None or prev_box_id not in boxes_by_id:
                return None
            pb = boxes_by_id[prev_box_id]
            start = pd.Timestamp(pb["start_date"])
            end = pd.Timestamp(pb["end_date"])
            cand = wva[(wva["type"] == level_type) &
                    (wva["turn_date"] >= start) & (wva["turn_date"] <= end) &
                    (wva["turn_date"] <= breakout_week)]
            if cand.empty:
                return None
            r = cand.iloc[-1]  # prev box 裡最接近突破週的那筆（最新）
            return float(r["value"]), pd.Timestamp(r["turn_date"])

        def compute_first_level(side: str, breakout_week: pd.Timestamp, current_week: pd.Timestamp, prev_box_id: Optional[int]) -> Tuple[Optional[float], pd.Timestamp, str]:
            lt = "support" if side == "long" else "resistance"
            lv = wva_latest_since(lt, breakout_week, current_week)
            if lv is not None:
                return lv[0], lv[1], "WVA_since_breakout"
            pv = wva_prev_box_nearest(lt, prev_box_id, breakout_week)
            if pv is not None:
                return pv[0], pv[1], "WVA_prev_box"
            return None, pd.NaT, "NONE"

        # -----------------------------
        # 5) Retest detection (two candles)
        # -----------------------------
        def retest_ok_long(d1: pd.Series, d2: pd.Series, level: float) -> bool:
            if not (float(d1["Close"]) < float(d1["Open"]) and float(d2["Close"]) > float(d2["Open"])):
                return False
            low_min = min(float(d1["Low"]), float(d2["Low"]))
            high_max = max(float(d1["High"]), float(d2["High"]))
            return (low_min <= level + retest_tolerance) and (high_max >= level - retest_tolerance)

        def retest_ok_short(d1: pd.Series, d2: pd.Series, level: float) -> bool:
            if not (float(d1["Close"]) > float(d1["Open"]) and float(d2["Close"]) < float(d2["Open"])):
                return False
            high_max = max(float(d1["High"]), float(d2["High"]))
            low_min = min(float(d1["Low"]), float(d2["Low"]))
            return (high_max >= level - retest_tolerance) and (low_min <= level + retest_tolerance)

        # -----------------------------
        # 6) Weekly breakout signal
        # -----------------------------
        def weekly_signal(we: pd.Timestamp) -> Optional[dict[str, Any]]:
            idx = wk.index[wk["Date"].map(pd.Timestamp) == we]
            if len(idx) == 0:
                return None
            i = int(idx[0])
            if i == 0:
                return None

            prev_close = float(wk.loc[i - 1, "Close"])
            close_w = float(wk.loc[i, "Close"])

            b = active_box(we)
            if b is None:
                return None

            top = float(b["box_top"])
            bot = float(b["box_bottom"])
            trend = str(b["trend"])
            box_id = int(b["box_id"])
            box_h_local = float(b["box_h"])
            prev_box_id = box_id - 1 if (box_id - 1) in boxes_by_id else None

            # long breakout
            if (prev_close <= top) and (close_w > top):
                return {
                    "side": "long",
                    "box_id": box_id,
                    "box_trend": trend,
                    "breakout_week": we,
                    "break_level": top,
                    "tp_level": top + box_h_local,
                    "prev_box_id": prev_box_id,
                    "wk_close": close_w,
                }

            # short breakdown
            if (prev_close >= bot) and (close_w < bot):
                return {
                    "side": "short",
                    "box_id": box_id,
                    "box_trend": trend,
                    "breakout_week": we,
                    "break_level": bot,
                    "tp_level": bot - box_h_local,
                    "prev_box_id": prev_box_id,
                    "wk_close": close_w,
                }

            return None

        # -----------------------------
        # 7) Backtest loop
        # -----------------------------
        trades: list[dict[str, Any]] = []
        position: Optional[dict[str, Any]] = None
        pending: Optional[dict[str, Any]] = None  # waiting daily retest

        def open_pos(entry_date: pd.Timestamp, entry_price: float, side: str, entry_reason: str, setup: dict[str, Any]) -> None:
            nonlocal position
            position = {
                "side": side,
                "entry_date": pd.Timestamp(entry_date),
                "entry_price": float(entry_price),
                "entry_reason": entry_reason,
                **setup,
            }

        def close_pos(exit_date: pd.Timestamp, exit_price: float, exit_reason: str) -> None:
            nonlocal position, pending
            assert position is not None
            side = position["side"]
            ep = float(position["entry_price"])
            xp = float(exit_price)

            pnl = (xp / ep - 1.0) * 100.0 if side == "long" else (ep / xp - 1.0) * 100.0

            trades.append({
                "side": side,
                "entry_date": position["entry_date"],
                "entry_price": ep,
                "entry_reason": position["entry_reason"],
                "box_id": position["box_id"],
                "box_trend": position["box_trend"],
                "breakout_week": position["breakout_week"],
                "break_level": position["break_level"],
                "tp_level": position["tp_level"],
                "tp_tolerance": tp_tolerance,
                "first_level": position["first_level"],
                "first_level_date": position["first_level_date"],
                "first_level_source": position["first_level_source"],
                "exit_date": pd.Timestamp(exit_date),
                "exit_price": xp,
                "exit_reason": exit_reason,
                "pnl_pct": pnl,
                "holding_days": int((pd.Timestamp(exit_date) - pd.Timestamp(position["entry_date"])).days),
                "win": pnl > 0,
            })
            position = None
            if exit_reason == "TP":
                pending = None

        for i in range(len(dk)):
            r = dk.iloc[i]
            d = pd.Timestamp(r["Date"])
            we = pd.Timestamp(r["week_end"])
            o, h, l, c = float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"])

            # Daily TP (skip entry day)
            if position is not None and d > position["entry_date"]:
                if position["side"] == "long":
                    if h >= float(position["tp_level"]) - tp_tolerance:
                        close_pos(d, float(position["tp_level"]), "TP")
                        continue
                else:
                    if l <= float(position["tp_level"]) + tp_tolerance:
                        close_pos(d, float(position["tp_level"]), "TP")
                        continue

            # Weekly events at week_end
            if d == we:
                # Weekly SL
                sl_this_week = False
                if position is not None:
                    lvl, lvl_date, src = compute_first_level(
                        side=position["side"],
                        breakout_week=position["breakout_week"],
                        current_week=we,
                        prev_box_id=position["prev_box_id"],
                    )
                    if lvl is not None:
                        position["first_level"] = lvl
                        position["first_level_date"] = lvl_date
                        position["first_level_source"] = src

                    wclose = float(wk_close_map.get(we, c))
                    if position["side"] == "long" and position["first_level"] is not None and wclose < float(position["first_level"]):
                        close_pos(we, wclose, "SL")
                        pending = None
                        sl_this_week = True
                    if position["side"] == "short" and position["first_level"] is not None and wclose > float(position["first_level"]):
                        close_pos(we, wclose, "SL")
                        pending = None
                        sl_this_week = True
                    # if SL happened and you do NOT allow same-week SAR, then skip signal checks
                    if sl_this_week and (not allow_stop_and_reverse_sameweek):
                        continue
                    # else: DO NOT continue, so the code below can evaluate weekly breakout/breakdown
                # Cancel pending if breakout fails before entry
                if pending is not None:
                    wclose = float(wk_close_map.get(we, c))
                    if pending["side"] == "long" and wclose < float(pending["break_level"]):
                        pending = None
                    elif pending["side"] == "short" and wclose > float(pending["break_level"]):
                        pending = None

                # New breakout if flat
                if position is None and pending is None:
                    sig = weekly_signal(we)
                    if sig is not None:
                        lvl, lvl_date, src = compute_first_level(sig["side"], sig["breakout_week"], sig["breakout_week"], sig["prev_box_id"])
                        setup = {
                            "box_id": sig["box_id"],
                            "box_trend": sig["box_trend"],
                            "breakout_week": sig["breakout_week"],
                            "break_level": sig["break_level"],
                            "tp_level": sig["tp_level"],
                            "prev_box_id": sig["prev_box_id"],
                            "first_level": lvl,
                            "first_level_date": lvl_date,
                            "first_level_source": src,
                        }

                        # reverse boxes -> weekly immediate entry
                        if (sig["side"] == "long" and sig["box_trend"] == "reverse_up") or (sig["side"] == "short" and sig["box_trend"] == "reverse_down"):
                            open_pos(we, float(sig["wk_close"]), sig["side"], "WEEK_BREAK_REVERSE", setup)
                        else:
                            pending = {"side": sig["side"], **setup}

            # Daily retest entry for pending
            if position is None and pending is not None:
                if d > pd.Timestamp(pending["breakout_week"]) and i >= 1:
                    d1 = dk.iloc[i - 1]
                    d2 = dk.iloc[i]
                    if pending["side"] == "long":
                        if retest_ok_long(d1, d2, float(pending["break_level"])):
                            setup = {k: pending[k] for k in pending.keys() if k != "side"}
                            open_pos(d, c, "long", "DAILY_RETEST", setup)
                            pending = None
                    else:
                        if retest_ok_short(d1, d2, float(pending["break_level"])):
                            setup = {k: pending[k] for k in pending.keys() if k != "side"}
                            open_pos(d, c, "short", "DAILY_RETEST", setup)
                            pending = None

        # EOD close
        if position is not None:
            last_d = pd.Timestamp(dk.iloc[-1]["Date"])
            last_close = float(dk.iloc[-1]["Close"])
            close_pos(last_d, last_close, "EOD_EXIT")

        return pd.DataFrame(trades).sort_values("entry_date").reset_index(drop=True)

    def backtest_weekly_rsi_cross_long_short(weekly_csv, daily_csv, twii_wk_csv, show_summary=False):
        """
        進場: 週RSI5>RSI10做多且TWII收盤在週SMA5之上，RSI5<RSI10做空且TWII收盤在週SMA5之下
        出場: 週RSI5<RSI10 多單出場 週RSI5>RSI10 空單出場
        """
        import pandas as pd

        wk = pd.read_csv(weekly_csv, parse_dates=['Date'])
        dk = pd.read_csv(daily_csv, parse_dates=['Date'])
        twii = pd.read_csv(twii_wk_csv, parse_dates=['Date'])

        wk = wk.sort_values('Date').reset_index(drop=True)
        dk = dk.sort_values('Date').reset_index(drop=True)
        twii = twii.sort_values('Date').reset_index(drop=True)

        # RSI交叉
        wk['prev_Rsi5'] = wk['Rsi5'].shift(1)
        wk['prev_Rsi10'] = wk['Rsi10'].shift(1)
        wk['golden_cross'] = (wk['prev_Rsi5'] < wk['prev_Rsi10']) & (wk['Rsi5'] > wk['Rsi10'])
        wk['dead_cross']   = (wk['prev_Rsi5'] > wk['prev_Rsi10']) & (wk['Rsi5'] < wk['Rsi10'])

        trades = []
        position = None
        entry_row = None
        entry_type = None

        for idx, row in wk.iterrows():
            # 找下週第一個有交易的日線
            if idx + 1 < len(wk):
                next_week_start = wk.loc[idx, 'Date'] + pd.Timedelta(days=1)
                next_week_end = wk.loc[idx+1, 'Date']
                mask = (dk['Date'] >= next_week_start) & (dk['Date'] < next_week_end)
                next_week_dk = dk[mask]
            else:
                next_week_dk = dk[dk['Date'] > wk.loc[idx, 'Date']]

            if not next_week_dk.empty:
                next_open_row = next_week_dk.iloc[0]
                next_open_date = next_open_row['Date']
                next_open_price = next_open_row['Open']
            else:
                continue  # 無法找到下週開盤日，跳過

            # 找對應週的加權指數收盤和SMA5
            twii_row = twii[twii['Date'] == row['Date']]
            if twii_row.empty:
                continue  # 大盤無資料，跳過這週
            twii_close = twii_row.iloc[0]['Close']
            twii_sma5 = twii_row.iloc[0]['Sma5']

            # 多單需大盤站上週SMA5，空單需大盤跌破週SMA5
            if row['golden_cross']:
                if not (twii_close > twii_sma5):
                    continue  # 大盤未站上，不做多
                if position is None:
                    position = 'long'
                    entry_row = {'Date': next_open_date, 'Open': next_open_price}
                    entry_type = 'long'
                elif position == 'short':
                    # 空單反手平倉並做多
                    trades.append({
                        'direction': 'short',
                        'entry_date': entry_row['Date'],
                        'entry_price': entry_row['Open'],
                        'exit_date': next_open_date,
                        'exit_price': next_open_price,
                        'pnl': entry_row['Open'] - next_open_price,
                        'pnl_pct': (entry_row['Open'] - next_open_price) / entry_row['Open'] * 100
                    })
                    position = 'long'
                    entry_row = {'Date': next_open_date, 'Open': next_open_price}
                    entry_type = 'long'
                continue

            if row['dead_cross']:
                if not (twii_close < twii_sma5):
                    continue  # 大盤未跌破，不做空
                if position is None:
                    position = 'short'
                    entry_row = {'Date': next_open_date, 'Open': next_open_price}
                    entry_type = 'short'
                elif position == 'long':
                    # 多單反手平倉並做空
                    trades.append({
                        'direction': 'long',
                        'entry_date': entry_row['Date'],
                        'entry_price': entry_row['Open'],
                        'exit_date': next_open_date,
                        'exit_price': next_open_price,
                        'pnl': next_open_price - entry_row['Open'],
                        'pnl_pct': (next_open_price - entry_row['Open']) / entry_row['Open'] * 100
                    })
                    position = 'short'
                    entry_row = {'Date': next_open_date, 'Open': next_open_price}
                    entry_type = 'short'
                continue

        # 最後一筆未平倉
        if position is not None and entry_row is not None:
            last_row = dk[dk['Date'] >= entry_row['Date']].iloc[-1]
            trades.append({
                'direction': entry_type,
                'entry_date': entry_row['Date'],
                'entry_price': entry_row['Open'],
                'exit_date': last_row['Date'],
                'exit_price': last_row['Close'],
                'pnl': (last_row['Close'] - entry_row['Open']) if position == 'long' else (entry_row['Open'] - last_row['Close']),
                'pnl_pct': ((last_row['Close'] - entry_row['Open']) / entry_row['Open'] * 100) if position == 'long' else ((entry_row['Open'] - last_row['Close']) / entry_row['Open'] * 100)
            })

        trades_df = pd.DataFrame(trades)
        if not trades_df.empty:
            trades_df['holding_weeks'] = (trades_df['exit_date'] - trades_df['entry_date']).dt.days // 7
        if show_summary and not trades_df.empty:
            print("總交易次數:", len(trades_df))
            print("平均損益(%)", trades_df['pnl_pct'].mean())
            print("勝率:", (trades_df['pnl'] > 0).mean())
            print("平均持有週數:", trades_df['holding_weeks'].mean())
        return trades_df

    def _resample_ohlc(df, period):
        """Return OHLC dataframe resampled to period. period in {'D','W','M'}.
        For 'D' return original (assumes df has Date index or Date column)."""
        df2 = df.copy()
        df2 = df2.sort_values('Date').reset_index(drop=True)
        df2 = df2.set_index('Date')
        if period == 'D':
            out = df2[['Open','High','Low','Close']].copy()
        elif period == 'W':
            out = df2.resample('W-FRI').agg({'Open':'first','High':'max','Low':'min','Close':'last'})
        elif period == 'M':
            out = df2.resample('ME').agg({'Open':'first','High':'max','Low':'min','Close':'last'})
        else:
            raise ValueError("period must be one of 'D','W','M'")
        out = out.dropna(subset=['Close']).reset_index()
        return out

class VABatchParameterTester:
    """
    Batch-run every config under VA_para, rank results, and persist the best ones.

    Assumption:
      - each file under VA_para (e.g. NAS.txt) has a matching stock list file under stock_data.
      - collectdata.batch_backtest_strategy() remains the single source of truth for the VA run.
    """

    def __init__(
        self,
        base_dir: Optional[str] = None,
        param_dir: str = "VA_para",
        output_dir: str = "All_summary/VA_para_batch",
        strategy: str = "VA",
        d_entry: bool = True,
        score_column: str = "avg_pnl_per_trade_pct",
    ):
        self.base_dir = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent
        self.param_dir = self.base_dir / param_dir
        self.output_dir = self.base_dir / output_dir
        self.strategy = strategy
        self.d_entry = d_entry
        self.score_column = score_column
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _iter_param_files(self, pattern: str = "*.txt") -> list[Path]:
        return sorted(p for p in self.param_dir.glob(pattern) if p.is_file())

    @staticmethod
    def _json_safe_value(value: Any) -> Any:
        if isinstance(value, Path):
            return value.as_posix()
        if isinstance(value, (pd.Timestamp, datetime)):
            return pd.Timestamp(value).isoformat()
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, (list, tuple)):
            return [VABatchParameterTester._json_safe_value(v) for v in value]
        if isinstance(value, dict):
            return {str(k): VABatchParameterTester._json_safe_value(v) for k, v in value.items()}
        return value

    def _flatten_config(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        flat = {}
        for k, v in cfg.items():
            safe = self._json_safe_value(v)
            if isinstance(safe, (dict, list)):
                flat[f"cfg_{k}"] = json.dumps(safe, ensure_ascii=False)
            else:
                flat[f"cfg_{k}"] = safe
        return flat

    def _sort_results(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        sort_cols = []
        ascending = []
        for col in [self.score_column, "win_rate_pct", "sum_pnl_pct", "trades"]:
            if col in df.columns and col not in sort_cols:
                sort_cols.append(col)
                ascending.append(False)
        if not sort_cols:
            return df
        return df.sort_values(sort_cols, ascending=ascending, na_position="last").reset_index(drop=True)

    def _load_mode_summary(self, para_stem: str) -> pd.DataFrame:
        summary_path = self.base_dir / self.strategy / para_stem / "VA_entry_mode_summary.csv"
        if not summary_path.exists():
            raise FileNotFoundError(f"missing summary file: {summary_path}")

        df = pd.read_csv(summary_path)
        numeric_cols = ["trades", "win_rate_pct", "avg_pnl_per_trade_pct", "sum_pnl_pct", "compounded_ret_pct"]
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        return df

    def run_single(self, para_file: str | Path) -> Dict[str, Any]:
        para_path = Path(para_file)
        if not para_path.is_absolute():
            para_path = (self.param_dir / para_path).resolve()

        stock_file = self.base_dir / "stock_data" / para_path.name
        if not stock_file.exists():
            raise FileNotFoundError(f"missing stock_data file: {stock_file}")

        with open(para_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)

        started_at = pd.Timestamp.now()
        runner = collectdata(
            txt=para_path.name,
            strategy=self.strategy,
            d_entry=self.d_entry,
            base_dir=str(self.base_dir),
        )
        all_trades = runner.batch_backtest_strategy(export_dir=self.strategy)
        elapsed_sec = float((pd.Timestamp.now() - started_at).total_seconds())

        mode_summary = self._load_mode_summary(para_path.stem)
        if mode_summary.empty:
            raise ValueError(f"empty mode summary: {para_path.name}")

        mode_summary = mode_summary.copy()
        mode_summary["para_file"] = para_path.name
        mode_summary["para_name"] = para_path.stem
        mode_summary["stock_file"] = stock_file.name
        mode_summary["source_output_dir"] = (self.base_dir / self.strategy / para_path.stem).as_posix()
        mode_summary["run_seconds"] = elapsed_sec
        mode_summary["completed_rows"] = int(len(all_trades)) if isinstance(all_trades, pd.DataFrame) else 0

        cfg_cols = self._flatten_config(cfg)
        for col, value in cfg_cols.items():
            mode_summary[col] = value

        best_row = self._sort_results(mode_summary).head(1).copy()
        best_row["selected_score_column"] = self.score_column

        return {
            "mode_summary": mode_summary,
            "best_row": best_row,
            "config": cfg,
            "all_trades": all_trades,
        }

    def run_all(self, pattern: str = "*.txt") -> Dict[str, pd.DataFrame]:
        param_files = self._iter_param_files(pattern=pattern)
        if not param_files:
            raise FileNotFoundError(f"no VA param files found in {self.param_dir}")

        all_mode_frames = []
        best_rows = []
        failures = []
        best_config_payload = None

        for para_path in param_files:
            try:
                result = self.run_single(para_path)
                mode_df = result["mode_summary"]
                best_df = result["best_row"]
                all_mode_frames.append(mode_df)
                best_rows.append(best_df)

                top = best_df.iloc[0]
                print(
                    f"[VA-PARA] {para_path.name} best_mode={top.get('entry_mode', '')} "
                    f"{self.score_column}={float(top.get(self.score_column, 0.0) or 0.0):8.2f}"
                )

                if best_config_payload is None:
                    best_config_payload = {
                        "para_file": para_path.name,
                        "config": result["config"],
                        "best_result": top.to_dict(),
                    }
                else:
                    current_best = pd.DataFrame([best_config_payload["best_result"]])
                    challenger = pd.DataFrame([top.to_dict()])
                    ranked = self._sort_results(pd.concat([current_best, challenger], ignore_index=True))
                    if ranked.iloc[0].get("para_file") == para_path.name:
                        best_config_payload = {
                            "para_file": para_path.name,
                            "config": result["config"],
                            "best_result": top.to_dict(),
                        }
            except Exception as e:
                failures.append({
                    "para_file": para_path.name,
                    "error": str(e),
                })
                print(f"[VA-PARA-FAIL] {para_path.name}: {e}")

        all_modes_df = pd.concat(all_mode_frames, ignore_index=True) if all_mode_frames else pd.DataFrame()
        best_by_file_df = pd.concat(best_rows, ignore_index=True) if best_rows else pd.DataFrame()
        all_modes_df = self._sort_results(all_modes_df)
        best_by_file_df = self._sort_results(best_by_file_df)
        failures_df = pd.DataFrame(failures)

        if not all_modes_df.empty:
            all_modes_df.insert(0, "overall_rank", range(1, len(all_modes_df) + 1))
        if not best_by_file_df.empty:
            best_by_file_df.insert(0, "overall_rank", range(1, len(best_by_file_df) + 1))

        best_overall_df = best_by_file_df.head(1).copy() if not best_by_file_df.empty else pd.DataFrame()

        all_modes_path = self.output_dir / "va_para_mode_results.csv"
        best_by_file_path = self.output_dir / "va_para_best_by_file.csv"
        best_overall_path = self.output_dir / "va_para_best_overall.csv"
        failures_path = self.output_dir / "va_para_failures.csv"
        best_config_path = self.output_dir / "va_para_best_config.json"

        if not all_modes_df.empty:
            all_modes_df.to_csv(all_modes_path, index=False, encoding="utf-8-sig")
        if not best_by_file_df.empty:
            best_by_file_df.to_csv(best_by_file_path, index=False, encoding="utf-8-sig")
        if not best_overall_df.empty:
            best_overall_df.to_csv(best_overall_path, index=False, encoding="utf-8-sig")
        if not failures_df.empty:
            failures_df.to_csv(failures_path, index=False, encoding="utf-8-sig")
        if best_config_payload is not None:
            payload = {
                "score_column": self.score_column,
                "generated_at": pd.Timestamp.now().isoformat(),
                "para_file": best_config_payload["para_file"],
                "config": self._json_safe_value(best_config_payload["config"]),
                "best_result": self._json_safe_value(best_config_payload["best_result"]),
            }
            with open(best_config_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)

        print(f"[VA-PARA] wrote summary folder: {self.output_dir.as_posix()}")

        return {
            "all_modes": all_modes_df,
            "best_by_file": best_by_file_df,
            "best_overall": best_overall_df,
            "failures": failures_df,
        }


class VASingleSymbolParameterSearch:
    """
    Grid-search VA parameters for a single market config such as NAS.txt.

    Example:
        searcher = VASingleSymbolParameterSearch("NAS.txt")
        result = searcher.run_grid({
            "entry_mode": ["retest", "breakout"],
            "max_gap_weeks": range(1, 41),
        })
    """

    def __init__(
        self,
        para_file: str,
        base_dir: Optional[str] = None,
        output_dir: str = "All_summary/VA_grid_search",
        score_column: str = "avg_pnl_per_trade_pct",
    ):
        self.base_dir = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent
        self.para_file = para_file
        self.para_path = self.base_dir / "VA_para" / para_file
        self.score_column = score_column
        self.output_root = self.base_dir / output_dir / Path(para_file).stem
        self.prep_dir = self.output_root / "_prepared"
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.prep_dir.mkdir(parents=True, exist_ok=True)

        if not self.para_path.exists():
            raise FileNotFoundError(f"missing VA para file: {self.para_path}")

        self.collector = collectdata(
            txt=para_file,
            strategy="VA",
            d_entry=True,
            base_dir=str(self.base_dir),
        )
        if len(self.collector.stock_id) != 1:
            raise ValueError(
                f"{para_file} should resolve to exactly one symbol for single-symbol search; "
                f"got {self.collector.stock_id}"
            )

        self.symbol = str(self.collector.stock_id[0]).strip()
        self.daily_csv = Path(self.collector.DK_folder) / f"{self.symbol}.csv"
        self.weekly_csv = Path(self.collector.WK_folder) / f"{self.symbol}.csv"
        if not self.daily_csv.exists():
            raise FileNotFoundError(f"missing daily csv: {self.daily_csv}")
        if not self.weekly_csv.exists():
            raise FileNotFoundError(f"missing weekly csv: {self.weekly_csv}")

        with open(self.para_path, "r", encoding="utf-8") as f:
            self.base_cfg = json.load(f)

        self._prepared = False
        self._prepared_ctx: Dict[str, Any] = {}

    @property
    def market_name(self) -> str:
        return Path(self.para_file).stem

    @staticmethod
    def _json_safe_value(value: Any) -> Any:
        if isinstance(value, Path):
            return value.as_posix()
        if isinstance(value, (pd.Timestamp, datetime)):
            return pd.Timestamp(value).isoformat()
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, range):
            return list(value)
        if isinstance(value, (list, tuple)):
            return [VASingleSymbolParameterSearch._json_safe_value(v) for v in value]
        if isinstance(value, dict):
            return {str(k): VASingleSymbolParameterSearch._json_safe_value(v) for k, v in value.items()}
        return value

    @staticmethod
    def _normalize_grid_values(value: Any) -> list[Any]:
        if isinstance(value, range):
            return list(value)
        if isinstance(value, (list, tuple, set)):
            return list(value)
        return [value]

    def _sort_results(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        sort_spec = []
        for col in [self.score_column, "win_rate_pct", "sum_pnl_pct", "trades", "profit_factor"]:
            if col in df.columns:
                sort_spec.append((col, False))
        if "max_drawdown_pct" in df.columns:
            sort_spec.append(("max_drawdown_pct", True))
        if not sort_spec:
            return df.reset_index(drop=True)
        cols = [c for c, _ in sort_spec]
        asc = [a for _, a in sort_spec]
        return df.sort_values(cols, ascending=asc, na_position="last").reset_index(drop=True)

    def _prepare_shared_inputs(self) -> Dict[str, Any]:
        if self._prepared:
            return self._prepared_ctx

        if getattr(self.collector, "box_params", None):
            engine = Box.Box_generator.BoxEngine(**self.collector.box_params)
        else:
            engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")

        boxes_day, _ = engine.build_from_csv(str(self.daily_csv))
        boxes_week, _ = engine.build_from_csv(str(self.weekly_csv))

        boxes_day_df = collectdata._add_box_volume_stats(pd.DataFrame([b.__dict__ for b in boxes_day]), self.daily_csv)
        boxes_week_df = collectdata._add_box_volume_stats(pd.DataFrame([b.__dict__ for b in boxes_week]), self.daily_csv)
        boxes_day_csv = self.prep_dir / "boxes_out.csv"
        boxes_week_csv = self.prep_dir / "boxes_out_w.csv"
        boxes_day_df.to_csv(boxes_day_csv, index=False, encoding="utf-8-sig")
        boxes_week_df.to_csv(boxes_week_csv, index=False, encoding="utf-8-sig")

        td = Box.VA_detector.TurnDetector(Box.VA_detector.TurnDetectorConfig(value_scheme="classic"))
        daily_turns, weekly_turns, _ = td.detect_daily_weekly_from_csvs(
            daily_csv=str(self.daily_csv),
            weekly_csv=str(self.weekly_csv),
        )
        daily_va_csv = self.prep_dir / "D_VA.csv"
        weekly_va_csv = self.prep_dir / "W_VA.csv"
        daily_turns.to_csv(daily_va_csv, index=False, encoding="utf-8-sig")
        weekly_turns.to_csv(weekly_va_csv, index=False, encoding="utf-8-sig")

        rec = VA.breakouter.WeeklyVABreakoutRecorder(max_gap_weeks=None)
        breakout_csv = self.prep_dir / "breakouts_summary.csv"
        breakouts_df = rec.export_csv(
            va_csv=str(weekly_va_csv),
            weekly_csv=str(self.weekly_csv),
            out_csv=str(breakout_csv),
            only_broken=True,
        )

        self._prepared_ctx = {
            "boxes_day_csv": boxes_day_csv,
            "boxes_week_csv": boxes_week_csv,
            "daily_va_csv": daily_va_csv,
            "weekly_va_csv": weekly_va_csv,
            "breakout_excel": breakout_excel,
            "breakouts_df": breakouts_df,
        }
        self._prepared = True
        return self._prepared_ctx

    def _build_combo_frame(self, param_grid: Dict[str, Any]) -> pd.DataFrame:
        normalized = {k: self._normalize_grid_values(v) for k, v in param_grid.items()}
        if not normalized:
            return pd.DataFrame([{}])
        keys = list(normalized.keys())
        rows = [dict(zip(keys, vals)) for vals in product(*(normalized[k] for k in keys))]
        return pd.DataFrame(rows)

    def run_grid(
        self,
        param_grid: Dict[str, Any],
        *,
        fixed_overrides: Optional[Dict[str, Any]] = None,
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        ctx = self._prepare_shared_inputs()
        combo_df = self._build_combo_frame(param_grid)
        valid_cfg_fields = {f.name for f in dataclasses.fields(VA.VA_strategy_breakout.BreakoutSummaryBacktestConfig)}
        fixed_overrides = fixed_overrides or {}

        result_rows = []
        failures = []
        best_trades_df = None
        best_result = None
        total_combos = int(len(combo_df))

        print(
            f"[VA-GRID] start market={self.market_name} symbol={self.symbol} "
            f"combos={total_combos}"
        )

        for combo_idx, combo in enumerate(combo_df.to_dict(orient="records"), start=1):
            try:
                cfg_raw = deepcopy(self.base_cfg)
                cfg_raw.pop("entry_modes", None)
                cfg_raw.update(fixed_overrides)
                cfg_raw.update(combo)
                cfg_raw["symbol"] = self.symbol

                cfg_clean = {k: v for k, v in cfg_raw.items() if k in valid_cfg_fields}
                if "entry_mode" not in cfg_clean:
                    cfg_clean["entry_mode"] = "retest"

                cfg_obj = VA.VA_strategy_breakout.BreakoutSummaryBacktestConfig(**cfg_clean)
                bt = VA.VA_strategy_breakout.BreakoutSummaryBacktester(cfg_obj)
                box_tf_now = str(getattr(cfg_obj, "box_tf", "day")).lower()
                boxes_csv = ctx["boxes_week_csv"] if box_tf_now == "week" else ctx["boxes_day_csv"]
                trades_df = bt.run(
                    breakouts_summary=ctx["breakouts_df"],
                    daily_csv=str(self.daily_csv),
                    weekly_csv=str(self.weekly_csv),
                    boxes_csv=str(boxes_csv),
                    start_date=None,
                    end_date=None,
                )
                summary = VA.VA_strategy_breakout.summarize_trades(trades_df)

                row = {
                    "combo_id": combo_idx,
                    "para_file": self.para_file,
                    "market_name": Path(self.para_file).stem,
                    "symbol": self.symbol,
                    "score_column": self.score_column,
                    "box_tf_used": box_tf_now,
                }
                for k, v in combo.items():
                    row[k] = self._json_safe_value(v)
                for k, v in fixed_overrides.items():
                    row[f"fixed_{k}"] = self._json_safe_value(v)
                for k, v in cfg_obj.__dict__.items():
                    row[f"cfg_{k}"] = self._json_safe_value(v)
                for k, v in summary.items():
                    row[k] = self._json_safe_value(v)

                result_rows.append(row)

                candidate_df = pd.DataFrame([row])
                if best_result is None:
                    best_result = row
                    best_trades_df = trades_df.copy()
                else:
                    ranked = self._sort_results(pd.concat([pd.DataFrame([best_result]), candidate_df], ignore_index=True))
                    if int(ranked.iloc[0]["combo_id"]) == combo_idx:
                        best_result = row
                        best_trades_df = trades_df.copy()

                print(
                    f"[VA-GRID] market={self.market_name:8s} symbol={self.symbol:8s} "
                    f"combo={combo_idx:4d}/{total_combos:4d} "
                    f"entry_mode={cfg_obj.entry_mode:8s} "
                    f"max_gap_weeks={getattr(cfg_obj, 'max_gap_weeks', None)!s:>4s} "
                    f"retest_tol={float(getattr(cfg_obj, 'retest_tol', 0.0) or 0.0):6.4f} "
                    f"sl_tf={str(getattr(cfg_obj, 'sl_tf', '')):>4s} "
                    f"box_tf={str(getattr(cfg_obj, 'box_tf', '')):>4s} "
                    f"{self.score_column}={float(row.get(self.score_column, 0.0) or 0.0):8.2f}"
                )
            except Exception as e:
                fail_row = {
                    "combo_id": combo_idx,
                    "para_file": self.para_file,
                    "symbol": self.symbol,
                    "error": str(e),
                }
                fail_row.update({k: self._json_safe_value(v) for k, v in combo.items()})
                failures.append(fail_row)
                print(f"[VA-GRID-FAIL] market={self.market_name} symbol={self.symbol} combo={combo_idx}/{total_combos} {combo}: {e}")

        results_df = self._sort_results(pd.DataFrame(result_rows))
        failures_df = pd.DataFrame(failures)
        top_df = results_df.head(top_n).copy() if not results_df.empty else pd.DataFrame()
        best_df = results_df.head(1).copy() if not results_df.empty else pd.DataFrame()

        results_path = self.output_root / "grid_search_results.csv"
        top_path = self.output_root / "grid_search_top.csv"
        best_path = self.output_root / "grid_search_best.csv"
        failures_path = self.output_root / "grid_search_failures.csv"
        best_config_path = self.output_root / "grid_search_best_config.json"
        best_trades_path = self.output_root / "grid_search_best_trades.csv"

        if not results_df.empty:
            results_df.to_csv(results_path, index=False, encoding="utf-8-sig")
        if not top_df.empty:
            top_df.to_csv(top_path, index=False, encoding="utf-8-sig")
        if not best_df.empty:
            best_df.to_csv(best_path, index=False, encoding="utf-8-sig")
        if not failures_df.empty:
            failures_df.to_csv(failures_path, index=False, encoding="utf-8-sig")
        if best_result is not None:
            payload = {
                "generated_at": pd.Timestamp.now().isoformat(),
                "para_file": self.para_file,
                "symbol": self.symbol,
                "score_column": self.score_column,
                "base_config": self._json_safe_value(self.base_cfg),
                "best_result": self._json_safe_value(best_result),
            }
            with open(best_config_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        if isinstance(best_trades_df, pd.DataFrame) and not best_trades_df.empty:
            best_trades_df.to_csv(best_trades_path, index=False, encoding="utf-8-sig")

        print(f"[VA-GRID] wrote summary folder: {self.output_root.as_posix()}")

        return {
            "results": results_df,
            "top": top_df,
            "best": best_df,
            "failures": failures_df,
        }

    def run_entrymode_gap_scan(
        self,
        *,
        entry_modes: tuple[str, ...] = ("retest", "breakout"),
        max_gap_range: range = range(1, 41),
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        return self.run_grid(
            {
                "entry_mode": list(entry_modes),
                "max_gap_weeks": list(max_gap_range),
            },
            top_n=top_n,
        )

    def run_entrymode_gap_tol_scan(
        self,
        *,
        entry_modes: tuple[str, ...] = ("retest", "breakout"),
        max_gap_range: range = range(1, 41),
        retest_tols: tuple[float, ...] = (0.0, 0.0025, 0.005, 0.0075, 0.01, 0.015, 0.02),
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        return self.run_grid(
            {
                "entry_mode": list(entry_modes),
                "max_gap_weeks": list(max_gap_range),
                "retest_tol": list(retest_tols),
            },
            top_n=top_n,
        )

    def run_entrymode_gap_tol_sl_box_scan(
        self,
        *,
        entry_modes: tuple[str, ...] = ("retest", "breakout"),
        max_gap_range: range = range(1, 41),
        retest_tols: tuple[float, ...] = (0.0, 0.0025, 0.005, 0.0075, 0.01, 0.015, 0.02),
        sl_tfs: tuple[str, ...] = ("day", "week"),
        box_tfs: tuple[str, ...] = ("day", "week"),
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        return self.run_grid(
            {
                "entry_mode": list(entry_modes),
                "max_gap_weeks": list(max_gap_range),
                "retest_tol": list(retest_tols),
                "sl_tf": list(sl_tfs),
                "box_tf": list(box_tfs),
            },
            top_n=top_n,
        )


class VAMultiSymbolParameterSearch:
    """
    Run the same parameter grid across multiple market config files such as
    ["NAS.txt", "SP.txt", "DOW.txt"] and print progress in terminal.
    """

    def __init__(
        self,
        para_files: list[str],
        base_dir: Optional[str] = None,
        output_dir: str = "All_summary/VA_multi_grid_search",
        score_column: str = "avg_pnl_per_trade_pct",
    ):
        if not para_files:
            raise ValueError("para_files cannot be empty")

        self.base_dir = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent
        self.para_files = [f if str(f).lower().endswith(".txt") else f"{f}.txt" for f in para_files]
        self.output_dir = self.base_dir / output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.score_column = score_column

    def _sort_results(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        sort_spec = []
        for col in ["market_name", self.score_column, "win_rate_pct", "sum_pnl_pct", "trades"]:
            if col in df.columns and col != "market_name":
                sort_spec.append((col, False))
        if "market_name" in df.columns:
            sort_spec = [("market_name", True)] + sort_spec
        if not sort_spec:
            return df.reset_index(drop=True)
        cols = [c for c, _ in sort_spec]
        asc = [a for _, a in sort_spec]
        return df.sort_values(cols, ascending=asc, na_position="last").reset_index(drop=True)

    def run_grid(
        self,
        param_grid: Dict[str, Any],
        *,
        fixed_overrides: Optional[Dict[str, Any]] = None,
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        all_results = []
        best_rows = []
        failures = []
        total_symbols = len(self.para_files)

        for symbol_idx, para_file in enumerate(self.para_files, start=1):
            print(f"[VA-MULTI] start {symbol_idx}/{total_symbols} market={Path(para_file).stem}")
            try:
                searcher = VASingleSymbolParameterSearch(
                    para_file=para_file,
                    base_dir=str(self.base_dir),
                    output_dir=str(self.output_dir.relative_to(self.base_dir)),
                    score_column=self.score_column,
                )
                result = searcher.run_grid(
                    param_grid,
                    fixed_overrides=fixed_overrides,
                    top_n=top_n,
                )

                if not result["results"].empty:
                    all_results.append(result["results"].copy())
                if not result["best"].empty:
                    best_rows.append(result["best"].copy())
                    best_row = result["best"].iloc[0]
                    print(
                        f"[VA-MULTI] done  {symbol_idx}/{total_symbols} market={Path(para_file).stem} "
                        f"best_{self.score_column}={float(best_row.get(self.score_column, 0.0) or 0.0):8.3f}"
                    )
                if not result["failures"].empty:
                    failures.append(result["failures"].copy())
            except Exception as e:
                failures.append(pd.DataFrame([{
                    "para_file": para_file,
                    "market_name": Path(para_file).stem,
                    "error": str(e),
                }]))
                print(f"[VA-MULTI-FAIL] market={Path(para_file).stem}: {e}")

        all_results_df = pd.concat(all_results, ignore_index=True) if all_results else pd.DataFrame()
        best_by_symbol_df = pd.concat(best_rows, ignore_index=True) if best_rows else pd.DataFrame()
        failures_df = pd.concat(failures, ignore_index=True) if failures else pd.DataFrame()

        all_results_df = self._sort_results(all_results_df)
        best_by_symbol_df = self._sort_results(best_by_symbol_df)
        best_overall_df = pd.DataFrame()
        if not best_by_symbol_df.empty:
            best_overall_df = best_by_symbol_df.sort_values(
                [self.score_column, "win_rate_pct", "sum_pnl_pct", "trades"],
                ascending=[False, False, False, False],
                na_position="last",
            ).head(1).copy()

        all_results_path = self.output_dir / "multi_symbol_results.csv"
        best_by_symbol_path = self.output_dir / "multi_symbol_best_by_symbol.csv"
        best_overall_path = self.output_dir / "multi_symbol_best_overall.csv"
        failures_path = self.output_dir / "multi_symbol_failures.csv"

        if not all_results_df.empty:
            all_results_df.to_csv(all_results_path, index=False, encoding="utf-8-sig")
        if not best_by_symbol_df.empty:
            best_by_symbol_df.to_csv(best_by_symbol_path, index=False, encoding="utf-8-sig")
        if not best_overall_df.empty:
            best_overall_df.to_csv(best_overall_path, index=False, encoding="utf-8-sig")
        if not failures_df.empty:
            failures_df.to_csv(failures_path, index=False, encoding="utf-8-sig")

        print(f"[VA-MULTI] wrote summary folder: {self.output_dir.as_posix()}")

        return {
            "results": all_results_df,
            "best_by_symbol": best_by_symbol_df,
            "best_overall": best_overall_df,
            "failures": failures_df,
        }

    def run_entrymode_gap_tol_sl_box_scan(
        self,
        *,
        entry_modes: tuple[str, ...] = ("retest", "breakout"),
        max_gap_range: range = range(1, 41),
        retest_tols: tuple[float, ...] = (0.0, 0.0025, 0.005, 0.0075, 0.01, 0.015, 0.02),
        sl_tfs: tuple[str, ...] = ("day", "week"),
        box_tfs: tuple[str, ...] = ("day", "week"),
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        return self.run_grid(
            {
                "entry_mode": list(entry_modes),
                "max_gap_weeks": list(max_gap_range),
                "retest_tol": list(retest_tols),
                "sl_tf": list(sl_tfs),
                "box_tf": list(box_tfs),
            },
            top_n=top_n,
        )

    def run_entrymode_gap_tol_scan(
        self,
        *,
        entry_modes: tuple[str, ...] = ("retest", "breakout"),
        max_gap_range: range = range(1, 41),
        retest_tols: tuple[float, ...] = (0.0, 0.0025, 0.005, 0.0075, 0.01, 0.015, 0.02),
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        return self.run_grid(
            {
                "entry_mode": list(entry_modes),
                "max_gap_weeks": list(max_gap_range),
                "retest_tol": list(retest_tols),
            },
            top_n=top_n,
        )

    def run_entrymode_gap_tol_sl_box_scan(
        self,
        *,
        entry_modes: tuple[str, ...] = ("retest", "breakout"),
        max_gap_range: range = range(1, 41),
        retest_tols: tuple[float, ...] = (0.0, 0.0025),
        sl_tfs: tuple[str, ...] = ("day", "week"),
        box_tfs: tuple[str, ...] = ("day", "week"),
        top_n: int = 20,
    ) -> Dict[str, pd.DataFrame]:
        return self.run_grid(
            {
                "entry_mode": list(entry_modes),
                "max_gap_weeks": list(max_gap_range),
                "retest_tol": list(retest_tols),
                "sl_tf": list(sl_tfs),
                "box_tf": list(box_tfs),
            },
            top_n=top_n,
        )


if __name__ == "__main__":
    G_data=True 
    #False
    G_4H=True
    G_D2W=True
    G_sma_WeekDay=False
    Parasearch=False
    data=collectdata(txt="All.txt", strategy="VA", d_entry=True)#VA retest breakout
    if G_data==True:
        data.Get_data(weekly_mode="yahoo", h4_mode="yahoo" if G_4H else None)
    if G_4H==True and G_data==False:
        data.build_4h(h4_mode="yahoo")
    if G_D2W==True:
        data.D2W()
        data.D2M()
    if G_sma_WeekDay==True:
        #exit_mode="ma", ma_num exit_ma_days=20
        #exit_mode="tp_pct", tp_pct=0.02,
        data.A_period="week"
        data.B_period="day"
        data.exit_mode="tp_pct"
        data.ma_num=5
        data.percent=0.02
        data.gap_week=20
        data.batch_backtest_strategy()

    # Example:
    # tester = VABatchParameterTester()
    # tester.run_all()
    if Parasearch==True:
        searcher = VAMultiSymbolParameterSearch(["NAS", "SP", "DOW", "Gold", "Oil", "USI", "RUS"])
        #searcher = VAMultiSymbolParameterSearch(["NAS", "SP"])
        result = searcher.run_entrymode_gap_tol_sl_box_scan(
            entry_modes=("retest", "breakout"),
            max_gap_range=range(1, 41),
            retest_tols=(0.0, 0.01, 0.03, 0.05),
            sl_tfs=("day", "week"),
            box_tfs=("day", "week"),
            top_n=50,
        )
'''
# 設定股票代號
symbol = '2330.TW'  # 以台積電(2330)為例
# 使用yfinance套件抓取台股資料
stock = yf.Ticker(symbol)
# 設定開始和結束日期
start_date = '2018-01-01'
end_date = '2020-12-31'
# 抓取台股歷史價格資料
history = stock.history(start=start_date, end=end_date)
history['Date'] = history.index.strftime('%Y-%m-%d')
# 印出結果
history.to_csv('stock_data.csv')
'''
