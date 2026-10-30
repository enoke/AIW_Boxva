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
from copy import deepcopy
import Box.Box_generator
import Box.VA_detector
import Box.BoxVA_strategy
import Box.BoxVA_strategy_boxloop
import VA.VA_strategy
import Box.WVA_breakout_DVA_tp
import VAS.VAS_strategy
import SMA.SMA_strategy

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
    def __init__(self, txt="Crypto.txt", strategy=" ", d_entry=False, A_period=" ", B_period=" ", exit_mode="",ma_num=20,percent=0.02,gap_week=0):
        self.address_dir="C:/Users/HFLAB/Desktop/MRAM/AIW20251215/AIW_Boxva"
        self.DK_folder=self.address_dir+"/data_S/DK"
        self.WK_folder=self.address_dir+"/data_S/WK"
        self.MK_folder=self.address_dir+"/data_S/MK"
        self.BoxVA_para=self.address_dir+"/BoxVA_para"
        self.VA_para=self.address_dir+"/VA_para"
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
        #self.stock_id_data="C:/Users/HFLAB/Desktop/MRAM/AIW20241126/AIW/ETF50.txt"
        self.stock_id=[]
        #Test para
        self.teststock=""
        self.testtime=""
                # 取得股票ID
        os.makedirs(self.BoxVA_para, exist_ok=True)
        os.makedirs(self.VA_para, exist_ok=True)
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

        if self.teststock=="":
            with open(self.stock_id_data, 'r', encoding='utf-8', errors='ignore') as f:
                raw_lines = [ln.strip() for ln in f if ln.strip() != ""]

            # Detect BOX config file (e.g., USI.txt)
            if (len(raw_lines) >= 4
                and _is_number(raw_lines[1])
                and re.fullmatch(r"\d{8}", raw_lines[2])
                and raw_lines[3].strip().lower() in ("up", "down")):

                sym = raw_lines[0]
                box_h = float(raw_lines[1])
                ad = raw_lines[2]
                anchor_date = f"{ad[0:4]}-{ad[4:6]}-{ad[6:8]}"
                init_state = raw_lines[3].strip().lower()

                self.stock_id = [sym]
                self.box_params = {
                    'anchor_date': anchor_date,
                    'box_h': box_h,
                    'initial_state': init_state,
                }
            else:
                # Normal: treat each line as a symbol
                self.stock_id = raw_lines
        else:
            self.stock_id.append(self.teststock)
    def Get_data(self,
                 weekly_mode: str | None = None,
                 weekly_start_time: str = "2018-01-15",
                 weekly_lookback_days: int = 21,
                 keep_partial_last_week: bool = True):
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

        os.makedirs(temp_dir, exist_ok=True)
        os.makedirs(dk_dir, exist_ok=True)
        os.makedirs(self.DK_folder, exist_ok=True)

        forex_symbols = {
            "^TWII", "GBPUSD=X", "DX-Y.NYB", "USDCAD=X", "USDJPY=X", "EURUSD=X",
            "GC=F", "CL=F", "BZ=F", "ES=F", "NQ=F", "YM=F", "NIY=F",
            "BTC-USD", "ETH-USD", "JPY=X"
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
                fk_df_DK["Date"] = fk_df_DK["Date"].dt.tz_convert("Asia/Taipei").dt.strftime("%Y-%m-%d %H:%M:%S%z")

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
            parsed = pd.to_datetime(to_fix, utc=True, errors="coerce", infer_datetime_format=True)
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
                if not weekly_data.empty and weekly_data.index[-1] < df.index[-1]:
                    last_period = df[df.index > weekly_data.index[-1]]
                    if not last_period.empty:
                        extra = pd.DataFrame({
                            'Open':   [last_period['Open'].iloc[0]],
                            'High':   [last_period['High'].max()],
                            'Low':    [last_period['Low'].min()],
                            'Close':  [last_period['Close'].iloc[-1]],
                            'Volume': [last_period['Volume'].sum()]
                        }, index=[last_period.index[-1]])
                        weekly_data = pd.concat([weekly_data, extra])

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
                # 需要純年月日的話，打開下一行
                # weekly_data['Date'] = weekly_data['Date'].dt.strftime('%Y-%m-%d')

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
            "BTC-USD", "ETH-USD", "JPY=X"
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
                    wk_new["Date"] = wk_new["Date"].dt.tz_convert("UTC").dt.tz_localize(None) #"Asia/Taipei" "UTC"
                    wk_new = wk_new.dropna(subset=["Date"])

                    # optionally drop last partial week (heuristic)
                    if (not keep_partial_last_week) and len(wk_new) > 0:
                        # if the last bar date is within the current week window (<= 6 days ago), treat as partial
                        if (pd.Timestamp.now().normalize() - wk_new["Date"].max().normalize()) <= pd.Timedelta(days=6):
                            wk_new = wk_new[wk_new["Date"] < wk_new["Date"].max()]

                    if not df_old.empty and "Date" in df_old.columns:
                        df_old2 = df_old.copy()
                        df_old2["Date"] = pd.to_datetime(df_old2["Date"], errors="coerce")
                        # keep only OHLCV for clean recompute of indicators
                        cols_in_old = [c for c in ["Date","Open","High","Low","Close","Volume"] if c in df_old2.columns]
                        df_old2 = df_old2[cols_in_old]
                        wk = pd.concat([df_old2, wk_new], ignore_index=True)
                    else:
                        wk = wk_new

                # clean + de-dup
                for c in ["Open", "High", "Low", "Close", "Volume"]:
                    if c in wk.columns:
                        wk[c] = pd.to_numeric(wk[c], errors="coerce")
                wk = wk.dropna(subset=["Date", "Open", "High", "Low", "Close"])
                wk = wk.sort_values("Date")
                wk = wk.drop_duplicates(subset=["Date"], keep="last").reset_index(drop=True)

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

                wk.to_csv(wk_path, index=False, encoding="utf-8")

            except Exception as e:
                print(f"D2W_YAHOO_ERROR: {sid} error: {e}")
                continue

        # normalize dates like existing pipeline
        self.normalize_date_in_folder(self.WK_folder, inplace=True, recursive=True, save_report=False)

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
                monthly_data = df.resample('M', label='right', closed='right').agg({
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
                # 若你要只有年月日，打開下一行：
                # monthly_data['Date'] = monthly_data['Date'].dt.strftime('%Y-%m-%d')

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

        export_path = os.path.join(stockid_dir, 'all_symbols_trades.xlsx')
        summary_path = os.path.join(stockid_dir, 'latest_trades_summary.xlsx')
        summurized_path = os.path.join(stockid_dir, 'SSP.xlsx')
        levels_path = os.path.join(stockid_dir, 'turn_candle_summary.xlsx')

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
            if getattr(self, 'box_params', None):
                engine = Box.Box_generator.BoxEngine(**self.box_params)
            else:
                engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")
            boxes, daily_map = engine.build_from_csv(daily_csv)
            boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)
            # gap_week=0 視為不啟用過濾（None）
            # boxes -> List[Box]，轉 df
            boxes_df = pd.DataFrame([b.__dict__ for b in boxes])
            boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
            boxes_df_w = pd.DataFrame([c.__dict__ for c in boxes_w])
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

                cfg = SMA.SMA_strategy.WeeklyOnlyConfig(**cfg_json)
                trades_df = SMA.SMA_strategy.backtest_weekly_only(daily_csv, weekly_csv, cfg, weekly_va, boxes_path)
                print(trades_df.head())

            elif self.strategy == "VA":
                #engine = Box.Box_generator.BoxEngine(anchor_date="2018-12-28", box_h=200, initial_state="up")
                if getattr(self, 'box_params', None):
                    engine = Box.Box_generator.BoxEngine(**self.box_params)
                else:
                    engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")
                boxes, daily_map = engine.build_from_csv(daily_csv)
                boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)
                # gap_week=0 視為不啟用過濾（None）
                # boxes -> List[Box]，轉 df
                boxes_df = pd.DataFrame([b.__dict__ for b in boxes])
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = pd.DataFrame([c.__dict__ for c in boxes_w])
                boxes_df_w.to_csv(boxes_path_w, index=False, encoding="utf-8-sig")
                #VA detect
                td = Box.VA_detector.TurnDetector(Box.VA_detector.TurnDetectorConfig(value_scheme="classic")) #"classic"
                daily_turns, weekly_turns, all_turns = td.detect_daily_weekly_from_csvs(
                    daily_csv=daily_csv,
                    weekly_csv=weekly_csv,
                )
                daily_turns.to_csv(daily_va, index=False, encoding="utf-8-sig")
                weekly_turns.to_csv(weekly_va, index=False, encoding="utf-8-sig")
                '''
                cfg = VA.VA_strategy.VABacktestConfig(
                    symbol=symbol,
                    signal_tf=("week"), #突破週期
                    direct_entry_no_retest=False,  #True
                    retest_tf=("day"),  #回測週期
                    post_retest_lookahead_periods=1,
                    allow_prev_retest_entry=False, #找突破前的回測
                    prev_retest_lookback_weeks=1,  # 這裡改N
                    retest_tol=0.1,

                    exit_mode=("box"),#"tp_pct""box"
                    enforce_box_state_match = True, #reverse up -> up 
                    tp_pct=float(0.02),
                    boxes_csv=boxes_path,   #boxes_path boxes_path_w
                    exit_ma_days=int(self.ma_num),

                    sl_tf=("day"),

                    multi_level_breakouts=False,   # ✅ 開啟多 level突破保存 
                    use_levels_df_for_signals=True,#level(所有有效VA) turn(最新的VA)

                    max_gap_weeks=18,
                )
                '''
                with open(os.path.join(self.VA_para, self.txt), "r", encoding="utf-8") as f:
                    cfg_dict = json.load(f)

                # 動態欄位覆蓋（建議）
                cfg_dict["symbol"] = symbol
                cfg_dict["boxes_csv"] = boxes_path
                cfg_dict["exit_ma_days"] = int(self.ma_num)
                cfg_dict["copy_price_csv_dir"]=stockid_dir
                cfg = VA.VA_strategy.VABacktestConfig(**cfg_dict)
                va_engine = VA.VA_strategy.VA_strategy(cfg)
                trades_df, levels_df = va_engine.run(weekly_csv=weekly_csv, daily_csv=daily_csv, turns_df=weekly_turns)

                if isinstance(levels_df, pd.DataFrame) and (not levels_df.empty):
                    _lv = levels_df.copy()
                    _lv['symbol'] = symbol
                    levels_results.append(_lv)

            elif self.strategy == "VAS": #For JP
                #engine = Box.Box_generator.BoxEngine(anchor_date="2018-12-28", box_h=200, initial_state="up")
                if getattr(self, 'box_params', None):
                    engine = Box.Box_generator.BoxEngine(**self.box_params)
                else:
                    engine = Box.Box_generator.BoxEngine(anchor_date="2018-02-16", box_h=3, initial_state="up")
                boxes, daily_map = engine.build_from_csv(daily_csv)
                boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)
                # gap_week=0 視為不啟用過濾（None）
                # boxes -> List[Box]，轉 df
                boxes_df = pd.DataFrame([b.__dict__ for b in boxes])
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = pd.DataFrame([c.__dict__ for c in boxes_w])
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
                boxes_df = pd.DataFrame([b.__dict__ for b in boxes])
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = pd.DataFrame([c.__dict__ for c in boxes_w])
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
                    TP_method = "touch_close",     #TP_method="touch_close"（預設已是 touch_close）TP_method="level"
                    tp_next_box_requires_same_trend=True, #TP 的趨勢限制
                    tp_tolerance=0,

                    box_break_rule= "trend_direction_only",  #box_break_rule="trend_direction_only" box_break_rule="any"
                    allow_sameweek_va=True, #週VA支撐取點
                    box_entry_rules = box_entry_rules_,
                    allow_prev_retest_entry=False,  # 前一周有回測也算
                    prev_retest_lookback_weeks=1,
                    max_pending_weeks=10,

                    stop_loss_mode='weekly_va', #daily_retest_va weekly_va retest_va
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
                

            elif self.strategy == "WDVA":
                engine = Box.Box_generator.BoxEngine(anchor_date="2018-09-21", box_h=200, initial_state="down")#USI:3 20180216 up #SP 200 20180921 down #EU:0.022 20180216 down JP:5 20180323 down 
                boxes, daily_map = engine.build_from_csv(daily_csv)                                            
                boxes_w, daily_map_w = engine.build_from_csv(weekly_csv)
                # boxes -> List[Box]，轉 df
                boxes_df = pd.DataFrame([b.__dict__ for b in boxes])
                boxes_df.to_csv(boxes_path, index=False, encoding="utf-8-sig")
                boxes_df_w = pd.DataFrame([c.__dict__ for c in boxes_w])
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
            if isinstance(trades_df, pd.DataFrame) and (not trades_df.empty):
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
            all_boxes.to_excel(boxes_path, index=False)
            print(f'已存檔：{boxes_path}')

        if mini_results:
            all_mini = pd.concat(mini_results, ignore_index=True)
            all_mini = all_mini.apply(
                lambda x: x.dt.tz_localize(None) if pd.api.types.is_datetime64tz_dtype(x) else x
            )
            all_mini.to_excel(mini_path, index=False)
            print(f'已存檔：{mini_path}')

        # 沒有任何交易
        if not results:
            print('沒有符合條件的交易')
            return pd.DataFrame()

        all_trades = pd.concat(results, ignore_index=True)
        all_trades = all_trades.apply(
            lambda x: x.dt.tz_localize(None) if pd.api.types.is_datetime64tz_dtype(x) else x
        )

        # 全部交易明細
        all_trades.to_excel(export_path, index=False)
        print(f'\n--- 完成，已輸出至 {export_path} ---')

        # ===== 最新一筆 per symbol =====
        sort_cols = [c for c in ['symbol', 'entry_date'] if c in all_trades.columns]
        if sort_cols:
            all_trades_sorted = all_trades.sort_values(sort_cols)
            latest_trades = all_trades_sorted.groupby('symbol').tail(1)

            want_cols = ['symbol', 'entry_date', 'entry_price', 'exit_date', 'exit_price', 'direction', 'pnl', 'pnl_pct']
            exist_cols = [c for c in want_cols if c in latest_trades.columns]
            latest_trades_simple = latest_trades[exist_cols].copy()
            if 'direction' not in latest_trades_simple.columns:
                latest_trades_simple['direction'] = ''

            print("\n=== 每支股票最近一筆進出場資訊 ===")
            #print(latest_trades_simple)
            latest_trades_simple.to_excel(summary_path, index=False)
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

                symbol_stats = symbol_stats[
                    ['symbol','trades','wins','win_rate','compounded_ret_pct','total_pnl_pct_sum','avg_pnl_pct','median_pnl_pct']
                ].sort_values(['compounded_ret_pct','total_pnl_pct_sum','win_rate','trades'],
                            ascending=[False, False, False, False])

                symbol_stats.to_excel(summurized_path, index=False)
                ssp_csv_path = os.path.join(stockid_dir, 'SSP.csv')
                symbol_stats.to_csv(ssp_csv_path, index=False, encoding='utf-8-sig')

                print(f"已存檔：{summurized_path}")
                print(f"已存檔：{ssp_csv_path}")
                print("\n=== 每個 symbol 統計（Top 10 by compounded_ret_pct）===")
                print(symbol_stats.head(10).to_string(index=False))
            else:
                print("\n[提示] pnl_pct 全是空的，略過 per-symbol 統計。")
        else:
            print("\n[提示] 缺 symbol 或 pnl_pct 欄位，略過 per-symbol 統計。")

        # ===== levels 匯總 =====
        if levels_results:
            all_levels = pd.concat(levels_results, ignore_index=True)
            all_levels = all_levels.apply(
                lambda x: x.dt.tz_localize(None) if pd.api.types.is_datetime64tz_dtype(x) else x
            )
            all_levels.to_excel(levels_path, index=False)
            print(f'已存檔：{levels_path}')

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
            out = df2.resample('M').agg({'Open':'first','High':'max','Low':'min','Close':'last'})
        else:
            raise ValueError("period must be one of 'D','W','M'")
        out = out.dropna(subset=['Close']).reset_index()
        return out

    
G_data=False #False
G_D2W=False
G_sma_WeekDay=True
data=collectdata(txt="SP.txt", strategy="VA", d_entry=True)
if G_data==True:
    data.Get_data(weekly_mode="yahoo")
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
