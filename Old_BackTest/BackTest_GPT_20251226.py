import yfinance as yf
import os
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import mplfinance as mpf
import numpy as np
import talib
from datetime import datetime,timedelta
import copy
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
from typing import Iterable, Tuple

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
        self.address_dir="C:/Users/enoke/Desktop/MRAM/AIW20251215/AIW"
        self.DK_folder=self.address_dir+"/data_S/DK"
        self.WK_folder=self.address_dir+"/data_S/WK"
        self.MK_folder=self.address_dir+"/data_S/MK"
        self.TWII_wk_csv=self.address_dir+"/data_S/WK/^TWII.csv"
        self.txt=txt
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
        #取得股票ID
        if self.teststock=="":
            address=open(self.stock_id_data,"r")
            for line in address:
                self.stock_id.append(str(line.split('\n')[0]))
            address.close()
        else:
            self.stock_id.append(self.teststock)
    def Get_data(self):       
        if not os.path.exists(self.address_dir+"/data_S"):
            os.mkdir(self.address_dir+"/data_S")
        if not os.path.exists(self.address_dir+"/data_S/Temp"):
            os.mkdir(self.address_dir+"/data_S/Temp")
        if not os.path.exists(self.address_dir+"/data_S/DK"):
            os.mkdir(self.address_dir+"/data_S/DK")
        for i in range(len(self.stock_id)):
            if(os.path.isfile(self.address_dir+"data_S/DK"+"/"+self.stock_id[i]+".csv")):
                self.df_old = pd.read_csv(self.address_dir+"data_S/DK"+"/"+self.stock_id[i]+".csv")
                last_date=self.df_old['Date'][len(self.df_old['Date'])-1]
                last_datetime=datetime.strptime(last_date,'%Y-%m-%d %H:%M:%S%z')
                #last_datetime_Day=last_datetime.strftime('%Y-%m-%d')
                last_datetime_weekday=last_datetime.weekday()
                if(last_datetime_weekday==6):
                    self.start_time=datetime.strftime((last_datetime+timedelta(days=2)),'%Y-%m-%d %H:%M:%S%z')
                elif(last_datetime_weekday==5):
                    self.start_time=datetime.strftime((last_datetime+timedelta(days=3)),'%Y-%m-%d %H:%M:%S%z')
                else:
                    self.start_time=datetime.strftime((last_datetime+timedelta(days=1)),'%Y-%m-%d %H:%M:%S%z')
                #將start_time從"0000-00-00"轉為"0000-00-00 00:00:00"
                input_format = "%Y-%m-%d %H:%M:%S%z"
                # 解析输入字符串为日期时间对象
                dt = datetime.strptime(self.start_time, input_format)
                # 格式化日期时间对象为所需的输出字符串
                output_format = "%Y-%m-%d"
                self.start_time = dt.strftime(output_format)
            else:
                self.start_time="2018-01-15"           
            self.end_time=datetime.strftime(datetime.today(),'%Y-%m-%d')
            #contract = self.api.Contracts.Stocks[self.stock_id[i]]
            #1.確定有無前資料2.從最後一天開始取資料
            #kbars = self.api.kbars(self.api.Contracts.Stocks[self.stock_id[i]], start=self.start_time, end=self.end_time)
            #df = pd.DataFrame({**kbars})
            #df.ts = pd.to_datetime(df.ts)
            #df.index = pd.to_datetime(df.ts)
            #建立DK
            #df_DK=copy.deepcopy(df)
            #df_DK.ts = df_DK.ts.dt.date
            #df_DK.index = pd.to_datetime(df_DK.ts)
            #fk_df_DK = df_DK.resample('D',label='right',closed='right').agg({'Open': 'first', 'High': 'max', 'Low': 'min', 'Close': 'last', 'Volume': 'sum'}).dropna()
            # 設定股票代號
            #symbol = '2330.TW'  # 以台積電(2330)為例
            #^TWII：台灣加權股價指數（TAIEX / TSEC Weighted Index）。
            #GBPUSD=X：英鎊/美元 即期匯率（1 GBP 等於多少 USD）。
            #DX-Y.NYB：ICE 美元指數（DX）連續合約／近月報價，常見別名是 DXY（期貨報價與現貨指數會有微差）。
            #USDCAD=X：美元/加幣 即期匯率（1 USD 等於多少 CAD）。
            #USDJPY=X：美元/日圓 即期匯率（1 USD 等於多少 JPY）。
            #EURUSD=X：歐元/美元 即期匯率（1 EUR 等於多少 USD）。
            #GC=F：COMEX 黃金期貨（美元/每金衡盎司）。
            #CL=F：NYMEX 西德州原油 WTI 期貨（美元/每桶）。
            #BZ=F：ICE 布蘭特原油 Brent 期貨（美元/每桶）。
            #ES=F：標普。
            #NQ=F：那斯達克。
            #YM=F：道瓊。
            #NIY=F：小日經。
            # 使用yfinance套件抓取台股資料
            forex_symbols = {
                "^TWII",
                "GBPUSD=X",
                "DX-Y.NYB",
                "USDCAD=X",
                "USDJPY=X",
                "EURUSD=X",
                "GC=F",
                "CL=F",
                "BZ=F",
                "ES=F",
                "NQ=F",
                "YM=F",
                "NIY=F",
                "BTC-USD",
                "ETH-USD"
            }
            symbol = self.stock_id[i]
            if symbol in forex_symbols:
                stock = yf.Ticker(symbol)
            else:
                stock = yf.Ticker(symbol + ".tw")
            history = stock.history(start=self.start_time, end=self.end_time)
            fk_df_DK=copy.deepcopy(history)
            if(os.path.isfile(self.address_dir+"data_S/DK"+"/"+self.stock_id[i]+".csv")):
                fk_df_DK.to_csv('./data_S/Temp/'+self.stock_id[i]+'.csv')
                fk_df_DK=pd.read_csv('./data_S/Temp/'+self.stock_id[i]+'.csv')
                aaa=pd.concat([self.df_old['Date'],self.df_old['Open']],axis=1,join='outer')
                aaa=pd.concat([aaa,self.df_old['High']],axis=1,join='outer')
                aaa=pd.concat([aaa,self.df_old['Low']],axis=1,join='outer')
                aaa=pd.concat([aaa,self.df_old['Close']],axis=1,join='outer')
                aaa=pd.concat([aaa,self.df_old['Volume']],axis=1,join='outer')
                bbb=pd.concat([fk_df_DK['Date'],fk_df_DK['Open']],axis=1,join='outer')
                bbb=pd.concat([bbb,fk_df_DK['High']],axis=1,join='outer')
                bbb=pd.concat([bbb,fk_df_DK['Low']],axis=1,join='outer')
                bbb=pd.concat([bbb,fk_df_DK['Close']],axis=1,join='outer')
                bbb=pd.concat([bbb,fk_df_DK['Volume']],axis=1,join='outer')
                fk_df_DK=pd.concat([aaa,bbb])
            try:
                sma5 = talib.SMA(fk_df_DK['Close'],5)
                fk_df_DK["Sma5"]=sma5
                sma10 = talib.SMA(fk_df_DK['Close'],10)
                fk_df_DK["Sma10"]=sma10
                sma20 = talib.SMA(fk_df_DK['Close'],20)
                fk_df_DK["Sma20"]=sma20
                sma40 = talib.SMA(fk_df_DK['Close'],40)
                fk_df_DK["Sma40"]=sma40
                sma60 = talib.SMA(fk_df_DK['Close'],60)
                fk_df_DK["Sma60"]=sma60   
                sma80 = talib.SMA(fk_df_DK['Close'],80)
                fk_df_DK["Sma80"]=sma80                       
                sma120 = talib.SMA(fk_df_DK['Close'],120)
                fk_df_DK["Sma120"]=sma120
                sma150 = talib.SMA(fk_df_DK['Close'],150)
                fk_df_DK["Sma150"]=sma150
                vol5 = talib.SMA(fk_df_DK['Volume'],5)
                fk_df_DK["Vol5"]=vol5
                vol10 = talib.SMA(fk_df_DK['Volume'],10)
                fk_df_DK["Vol10"]=vol10
                vol20 = talib.SMA(fk_df_DK['Volume'],20)
                fk_df_DK["Vol20"]=vol20
                rsi5 = talib.RSI(fk_df_DK['Close'],5)
                fk_df_DK["Rsi5"]=rsi5
                rsi10 = talib.RSI(fk_df_DK['Close'],10)
                fk_df_DK["Rsi10"]=rsi10
                K9,D9 = talib.STOCH(fk_df_DK['High'],fk_df_DK['Low'],fk_df_DK['Close'],fastk_period=9,slowk_period=5,slowk_matype=1,slowd_period=5,slowd_matype=1)
                fk_df_DK["K9"]=K9
                fk_df_DK["D9"]=D9   
                fk_df_DK.to_csv(self.DK_folder+'/'+self.stock_id[i]+'.csv')     
                #將DK與WK分開  或以DK轉WK    
                #建立WK
                #將最後一行刪除 並接上新的資料 日期為禮拜日 將爬蟲起始往回6天                                 
            except Exception as e:
                print(f"GetData_ERROR: {self.stock_id[i]} error: {e}")
                continue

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
        boxes_path = os.path.join(stockid_dir, 'box_summary.xlsx')
        mini_path  = os.path.join(stockid_dir, 'box_mini.xlsx')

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

            if self.strategy == "RSI":
                trades_df = collectdata.backtest_weekly_rsi_cross_long_short(
                    weekly_csv, daily_csv, self.TWII_wk_csv, show_summary=False
                )

            elif self.strategy == "SMA":
                trades_df = collectdata.backtest_sma_strategy(
                    weekly_csv, daily_csv, show_summary=False
                )

            elif self.strategy == "VA":
                trades_df, levels_df = collectdata.backtest_candle_turn_strategy_v6(
                    weekly_csv, daily_csv,
                    signal_tf=self.A_period,
                    max_gap_weeks=self.gap_week,
                    retest_tf=self.B_period,
                    tp_pct=self.percent,
                    exit_mode=self.exit_mode,
                    exit_ma_days=self.ma_num,
                    monthly_csv=monthly_csv,
                    direct_entry_no_retest=self.d_entry
                )
                if isinstance(levels_df, pd.DataFrame) and (not levels_df.empty):
                    _lv = levels_df.copy()
                    _lv['symbol'] = symbol
                    levels_results.append(_lv)

            elif self.strategy == "BOX":
                trades_df, mini_df, boxes_df = collectdata.backtest_box_trend_strategy_v15_tp_at_next_box_wait_next_retest(
                    weekly_csv=weekly_csv,
                    daily_csv=daily_csv,
                    symbol=symbol,

                    box_mode=getattr(self, "box_mode", "pts"),
                    box_pts=getattr(self, "box_pts", 3.0),
                    box_pct=getattr(self, "box_pct", 0.03),

                    anchor_date=getattr(self, "anchor_date", "2024-09-27"),
                    anchor_tf=getattr(self, "anchor_tf", "day"),
                    anchor_lookahead_days=getattr(self, "anchor_lookahead_days", 0),

                    retest_days=getattr(self, "retest_days", 7),
                    retest_touch_tol_pts=getattr(self, "tolerance", 0.5),

                    reentry_logic=getattr(self, "reentry_logic", "daily_break"),  # daily_break / weekly_break_then_retest
                    daily_break_ref=getattr(self, "daily_break_ref", "close"),
                    daily_break_entry_at=getattr(self, "daily_break_entry_at", "close"),

                    show_summary=False,
                )

                # 收集 BOX 表
                if isinstance(boxes_df, pd.DataFrame) and (not boxes_df.empty):
                    _b = boxes_df.copy()
                    _b["symbol"] = symbol
                    boxes_results.append(_b)

                if isinstance(mini_df, pd.DataFrame) and (not mini_df.empty):
                    _m = mini_df.copy()
                    _m["symbol"] = symbol
                    mini_results.append(_m)

            elif self.strategy == "NVA":
                trades_df, levels_df = collectdata.backtest_candle_turn_strategy_v7(
                    weekly_csv, daily_csv,
                    signal_tf=self.A_period,
                    max_gap_weeks=self.gap_week,
                    tp_pct=self.percent,
                    exit_mode=self.exit_mode,
                    exit_ma_days=self.ma_num,
                    monthly_csv=monthly_csv
                )
                if isinstance(levels_df, pd.DataFrame) and (not levels_df.empty):
                    _lv = levels_df.copy()
                    _lv['symbol'] = symbol
                    levels_results.append(_lv)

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
            print(latest_trades_simple)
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

    def backtest_sma_strategy(weekly_csv, daily_csv,
                         X_period='W', y_ma=5,
                         pullback_option=True, Z_period='D', w_ma=20,
                         V_period='D', c_ma=20,
                         show_summary=False):
        """
        通用版 SMA 回測
        進場: X 週期的 close 與 X 週期的 y_ma 發生突破（由下往上為多，由上往下為空）
            並且（選項）在下一個 X 週期區間內，Z 週期有回測到 w_ma 並符合反彈/反壓條件
        出場: V 週期的 close 跌破/突破 V 週期的 c_ma（多單跌破；空單突破）
        回傳 trades DataFrame
        """
        wk = pd.read_csv(weekly_csv, parse_dates=['Date'])
        dk = pd.read_csv(daily_csv, parse_dates=['Date'])
        wk = wk.sort_values('Date').reset_index(drop=True)
        dk = dk.sort_values('Date').reset_index(drop=True)

        # helper: build period dataframes with MA
        def build_period_df(base_df, period, ma_len):
            p_df = collectdata._resample_ohlc(base_df, period)
            p_df = p_df.sort_values('Date').reset_index(drop=True)
            p_df[f'SMA_{ma_len}'] = p_df['Close'].rolling(ma_len).mean()
            p_df['prev_Close'] = p_df['Close'].shift(1)
            p_df[f'prev_SMA_{ma_len}'] = p_df[f'SMA_{ma_len}'].shift(1)
            return p_df

        # X 週期（判斷突破）
        X_df = build_period_df(dk, X_period, y_ma)

        # Z 週期（回測檢查）與 V 週期（出場檢查）
        Z_df = build_period_df(dk, Z_period, w_ma)
        V_df = build_period_df(dk, V_period, c_ma)

        trades = []

        # 找出 X 週期的突破（cross）
        X_df['cross_up'] = (X_df['prev_Close'] <= X_df[f'prev_SMA_{y_ma}']) & (X_df['Close'] > X_df[f'SMA_{y_ma}'])
        X_df['cross_down'] = (X_df['prev_Close'] >= X_df[f'prev_SMA_{y_ma}']) & (X_df['Close'] < X_df[f'SMA_{y_ma}'])

        # iterate each cross
        for i, xr in X_df[(X_df['cross_up']) | (X_df['cross_down'])].iterrows():
            direction = 'long' if xr['cross_up'] else 'short'
            # 下一個 X 週期的時間區間：從這個 X 週期的 Date + 1 day 到下一個 X 週期的 Date（含）
            # 找 X_df 的下一列作為下一個 X 週期結束日；若沒有下一列，則以最後日資料為止
            this_period_end = xr['Date']
            # next period start = this_period_end + 1 day
            next_start = this_period_end + pd.Timedelta(days=1)
            # next period end = next X_df Date if exists else last daily date
            if i+1 < len(X_df):
                next_end = X_df.loc[i+1, 'Date']
            else:
                next_end = dk['Date'].iloc[-1]

            # 在 next_start ~ next_end 之間，用 Z 週期尋找回測或進場訊號
            mask_z = (Z_df['Date'] >= next_start) & (Z_df['Date'] <= next_end)
            z_window = Z_df[mask_z].copy()
            if z_window.empty:
                continue

            entry_row = None
            # 如果要求回測：尋找「先觸及/跌破 w_ma（回測）再反彈/反壓」的模式
            if pullback_option:
                if direction == 'long':
                    # 找到一個 z bar 其 Close <= SMA_w（觸及或跌破），且之後有 z bar Close > SMA_w（反彈）
                    touched_idx = z_window[z_window['Close'] <= z_window[f'SMA_{w_ma}']].index
                    for t_idx in touched_idx:
                        later = z_window[z_window['Date'] > z_window.loc[t_idx, 'Date']]
                        bounce = later[later['Close'] > later[f'SMA_{w_ma}']]
                        if not bounce.empty:
                            entry_row = bounce.iloc[0]
                            break
                else:  # short
                    touched_idx = z_window[z_window['Close'] >= z_window[f'SMA_{w_ma}']].index
                    for t_idx in touched_idx:
                        later = z_window[z_window['Date'] > z_window.loc[t_idx, 'Date']]
                        bounce = later[later['Close'] < later[f'SMA_{w_ma}']]
                        if not bounce.empty:
                            entry_row = bounce.iloc[0]
                            break
            else:
                # 不要求回測：直接以 Z 週期內第一根符合方向的 K 棒進場
                if direction == 'long':
                    cand = z_window[z_window['Close'] > z_window[f'SMA_{w_ma}']]
                else:
                    cand = z_window[z_window['Close'] < z_window[f'SMA_{w_ma}']]
                if not cand.empty:
                    entry_row = cand.iloc[0]

            if entry_row is None:
                continue

            entry_date = entry_row['Date']
            entry_price = entry_row['Close']

            # 出場：在 entry_date 之後，尋找 V 週期第一個符合出場條件的 bar
            mask_v = V_df['Date'] > entry_date
            v_future = V_df[mask_v].copy()
            exit_row = None
            if not v_future.empty:
                if direction == 'long':
                    cond = (v_future['prev_Close'] >= v_future[f'prev_SMA_{c_ma}']) & (v_future['Close'] < v_future[f'SMA_{c_ma}'])
                else:
                    cond = (v_future['prev_Close'] <= v_future[f'prev_SMA_{c_ma}']) & (v_future['Close'] > v_future[f'SMA_{c_ma}'])
                hits = v_future[cond]
                if not hits.empty:
                    exit_row = hits.iloc[0]
                else:
                    # 若 V 週期沒有符合條件，則以最後可得的日資料作為出場（取 daily 最後一日）
                    exit_date = dk['Date'].iloc[-1]
                    exit_price = dk.loc[dk['Date'] == exit_date, 'Close'].iloc[0]
            else:
                # 沒有未來 V 週期資料，跳過
                continue

            if exit_row is not None:
                exit_date = exit_row['Date']
                exit_price = exit_row['Close']

            # 計算 PnL
            if direction == 'long':
                pnl = exit_price - entry_price
                pnl_pct = (exit_price - entry_price) / entry_price * 100
            else:
                pnl = entry_price - exit_price
                pnl_pct = (entry_price - exit_price) / entry_price * 100

            trades.append({
                'entry_date': entry_date,
                'entry_price': entry_price,
                'exit_date': exit_date,
                'exit_price': exit_price,
                'direction': direction,
                'pnl': pnl,
                'pnl_pct': pnl_pct
            })

        trades_df = pd.DataFrame(trades)
        if not trades_df.empty:
            trades_df['holding_days'] = (trades_df['exit_date'] - trades_df['entry_date']).dt.days

        if show_summary and not trades_df.empty:
            total = trades_df['pnl'].sum()
            win_rate = (trades_df['pnl'] > 0).mean()
            avg_pct = trades_df['pnl_pct'].mean()
            print(f"trades: {len(trades_df)}, total pnl: {total:.2f}, win rate: {win_rate:.2%}, avg pct: {avg_pct:.2f}%")

        return trades_df

    def backtest_candle_turn_strategy_v6(
            weekly_csv,
            daily_csv,
            *,
            symbol=None,
            tp_pct: float = 0.03,         # 停利 %（當 exit_mode='tp_pct' 時生效）
            retest_tol: float = 0.0,      # 觸碰容忍 (比例)，例 0.001=0.1%
            show_summary: bool = False,
            direct_entry_no_retest: bool = True,
            signal_tf: str = "week",      # 'week' 或 'month'：突破K用的時間框架
            retest_tf: str = "day",       # 'day' 或 'week'：回測K用的時間框架（相容 'daily'/'weekly'）
            monthly_csv = None,           # signal_tf='month' 時可提供月K；未提供則用日線重採樣
            exit_mode: str = "tp_pct",    # ★ 出場模式：'tp_pct' 或 'ma'
            exit_ma_days: int = 20,       # ★ 出場用的日均線長度（exit_mode='ma' 時生效）
            max_gap_weeks: int | None = None,  # ★ 新增：轉折→首次突破/跌破 相隔超過幾週就忽略（None=不篩）
            export_excel_path: str | None = None,  # ★ 新增：若提供路徑，輸出 trades/levels/summary 到一個 Excel
        ):
        """
        出場條件（擇一）：
        - exit_mode='tp_pct' ：價格相對進場價達到 tp_pct 就出場（多頭：>=；空頭：<=）
        - exit_mode='ma'     ：日線對 SMA(exit_ma_days) 發生反向交叉（多頭：跌破；空頭：突破）
                                * 使用「交叉」避免噪音：prev 在均線同側、當日收盤跨到另一側
        其他邏輯：
        - 以 signal_tf（週/月）偵測『顏色翻轉』求轉折價 L（沿用你的 max/min 寫法）
        - 找到首次「收盤突破/跌破 L」的訊號期 → 僅在「下一個訊號期」內用 retest_tf（日/週）找觸發
        - direct_entry_no_retest=True：不回測，於下一期第一根（retest_tf 粒度）收盤進場

        ★ 新增功能：
        - 記錄 gap_weeks：轉折點到首次突破/跌破之間相隔幾週
        * signal_tf='week'：gap_weeks = 訊號K期數差（即週數）
        * signal_tf='month'：gap_weeks = floor((breakout_date - turn_date).days / 7)
        - 以 max_gap_weeks 篩選：若 gap_weeks > max_gap_weeks，忽略該轉折（不產生交易）
        - 匯出 Excel（trades/levels/summary），並在 summary/終端輸出 gap_weeks 統計
        """
        import pandas as pd
        import numpy as np
        from pathlib import Path

        # ---------- 讀入日線（並預先算出 exit 用的 SMA） ----------
        dk = pd.read_csv(daily_csv, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
        dk[f'EXIT_SMA{exit_ma_days}']      = dk['Close'].rolling(exit_ma_days, min_periods=exit_ma_days).mean()
        dk['prev_Close']                   = dk['Close'].shift(1)
        dk[f'prev_EXIT_SMA{exit_ma_days}'] = dk[f'EXIT_SMA{exit_ma_days}'].shift(1)

        # ---------- 讀入週/月線作為「訊號週期」 ----------
        signal_tf = (signal_tf or "week").lower()
        if signal_tf not in ("week", "month"):
            raise ValueError("signal_tf 必須為 'week' 或 'month'")

        if signal_tf == "week":
            sig = pd.read_csv(weekly_csv, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
        else:
            if monthly_csv:
                sig = pd.read_csv(monthly_csv, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
            else:
                _d = dk.set_index('Date')
                sig = _d.resample('M', label='right', closed='right').agg({
                    'Open':'first','High':'max','Low':'min','Close':'last','Volume':'sum'
                }).dropna(subset=['Open','High','Low','Close']).reset_index()

        # ---------- 由日線重採樣成周線（供 retest_tf='week' 用） ----------
        wk_from_d = dk.set_index('Date').resample('W-FRI', label='right', closed='right').agg({
            'Open':'first','High':'max','Low':'min','Close':'last','Volume':'sum'
        }).dropna(subset=['Open','High','Low','Close']).reset_index()

        # ---------- 轉折偵測（顏色翻轉 → L） ----------
        def _find_candle_turns(df: pd.DataFrame) -> pd.DataFrame:
            turns = []
            for i in range(1, len(df)):
                prev = df.loc[i-1]
                curr = df.loc[i]
                prev_up   = prev['Close'] > prev['Open']
                prev_down = prev['Close'] < prev['Open']
                curr_up   = curr['Close'] > curr['Open']
                curr_down = curr['Close'] < curr['Open']

                if prev_up and curr_down:
                    L = float(max(prev['Close'], curr['Open']))
                    turns.append({'date': curr['Date'], 'type': 'high', 'price': L})
                if prev_down and curr_up:
                    L = float(min(prev['Close'], curr['Open']))
                    turns.append({'date': curr['Date'], 'type': 'low',  'price': L})
            return pd.DataFrame(turns, columns=['date','type','price']) if len(turns) else pd.DataFrame(columns=['date','type','price'])

        turns = _find_candle_turns(sig)

        # ---------- 失效表（以 signal_tf 收盤判定） ----------
        def _build_levels_table(px: pd.DataFrame, turns_df: pd.DataFrame) -> pd.DataFrame:
            rows = []
            idx_map = {px.loc[i, 'Date']: i for i in range(len(px))}
            for _, t in turns_df.iterrows():
                t_date = pd.to_datetime(t['date'])
                level_type = 'resistance' if t['type']=='high' else 'support'
                L = float(t['price'])
                i0 = idx_map.get(t_date, None)
                invalid_week = pd.NaT
                invalid_reason = ""
                if i0 is not None:
                    for j in range(i0+1, len(px)):
                        c = float(px.loc[j, 'Close'])
                        d = px.loc[j, 'Date']
                        if level_type == 'support':
                            if c < L:
                                invalid_week = d; invalid_reason='close_below_support'; break
                        else:
                            if c > L:
                                invalid_week = d; invalid_reason='close_above_resistance'; break
                rows.append({
                    'turn_week_date': t_date,        # 名稱沿用（即使 signal_tf=month）
                    'level_type': level_type,
                    'level_price': L,
                    'invalid_week': invalid_week,
                    'invalid_reason': invalid_reason,
                    'still_valid': pd.isna(invalid_week)
                })
            return pd.DataFrame(rows).sort_values('turn_week_date').reset_index(drop=True)

        levels_df = _build_levels_table(sig, turns)

        # ---------- 推斷 symbol ----------
        def _infer_symbol(sym, wk_path, dk_path):
            if sym: return str(sym)
            for p in [wk_path, dk_path]:
                try:
                    name = Path(p).stem
                    if name: return name
                except:
                    pass
            return ""
        sym = _infer_symbol(symbol, weekly_csv, daily_csv)

        # ---------- 「下一個訊號期」邊界 + 日/週窗 ----------
        def _next_signal_bounds(i):
            if i + 1 >= len(sig): return None, None
            return sig.loc[i, 'Date'], sig.loc[i+1, 'Date']

        def _days_in_next_period(i):
            b = _next_signal_bounds(i)
            if b == (None, None): return None
            start, end = b
            return dk[(dk['Date'] > start) & (dk['Date'] <= end)].copy()

        def _weeks_in_next_period(i):
            b = _next_signal_bounds(i)
            if b == (None, None): return None
            start, end = b
            return wk_from_d[(wk_from_d['Date'] > start) & (wk_from_d['Date'] <= end)].copy()

        # ---------- 正規化 retest_tf ----------
        _rt = (retest_tf or "day").strip().lower()
        if _rt in ("day", "daily", "d"):
            norm_retest_tf = "day"
        elif _rt in ("week", "weekly", "w"):
            norm_retest_tf = "week"
        else:
            raise ValueError("retest_tf 必須為 'day' 或 'week'（也相容 'daily'/'weekly'）")

        # ---------- 出場邏輯（兩種擇一） ----------
        exit_mode = (exit_mode or "tp_pct").strip().lower()
        if exit_mode not in ("tp_pct", "ma"):
            raise ValueError("exit_mode 必須是 'tp_pct' 或 'ma'")

        def _exit_by_tp(entry_date: pd.Timestamp, side: str, entry_price: float, sl_level: float):
            future = dk[dk['Date'] > entry_date].copy()
            if future.empty: return None
            target = entry_price * (1.0 + float(tp_pct)) if side == 'long' else entry_price * (1.0 - float(tp_pct))

            for _, r in future.iterrows():
                c = float(r['Close'])
                # 先停損、後停利 —— 與 V3 同序
                if side == 'long':
                    if c < sl_level:
                        return (r['Date'], c, 'SL_turn_level_break')
                    if c >= target:
                        return (r['Date'], c, 'TP_pct')
                else:
                    if c > sl_level:
                        return (r['Date'], c, 'SL_turn_level_break')
                    if c <= target:
                        return (r['Date'], c, 'TP_pct')
            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST')

        def _exit_by_ma(entry_date: pd.Timestamp, side: str, sl_level: float = None):
            col_s  = f'EXIT_SMA{exit_ma_days}'
            col_ps = f'prev_EXIT_SMA{exit_ma_days}'
            future = dk[dk['Date'] > entry_date].copy()
            if future.empty: return None

            for _, r in future.iterrows():
                c  = float(r['Close'])
                pc = float(r['prev_Close']) if not np.isnan(r['prev_Close']) else None
                s  = float(r[col_s])  if not np.isnan(r[col_s])  else None
                ps = float(r[col_ps]) if not np.isnan(r[col_ps]) else None
                if sl_level is not None:
                    if (side == 'long' and c < sl_level) or (side == 'short' and c > sl_level):
                        return (r['Date'], c, 'SL_turn_level_break')
                if s is None or ps is None or pc is None:
                    continue
                if side == 'long':
                    if (pc >= ps) and (c < s):
                        return (r['Date'], c, f'MA{exit_ma_days}_cross')
                else:
                    if (pc <= ps) and (c > s):
                        return (r['Date'], c, f'MA{exit_ma_days}_cross')
            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST')

        # ---------- 主流程 ----------
        trades = []
        tol_up = 1.0 + float(retest_tol)
        tol_dn = 1.0 - float(retest_tol)

        for _, t in turns.iterrows():
            turn_period_end = pd.to_datetime(t['date'])
            turn_type = t['type']          # 'high' / 'low'
            L = float(t['price'])

            sig_row = sig[sig['Date'] == turn_period_end]
            if sig_row.empty: 
                continue
            idx = sig_row.index[0]
            if idx + 1 >= len(sig): 
                continue

            future_sig = sig.iloc[idx+1:].copy()
            if turn_type == 'high':
                hit_sig = future_sig[future_sig['Close'] > L]; side='long'
            else:
                hit_sig = future_sig[future_sig['Close'] < L]; side='short'
            if hit_sig.empty: 
                continue

            breakout_period_end = pd.to_datetime(hit_sig.iloc[0]['Date'])
            breakout_idx = hit_sig.index[0]

            if signal_tf == 'week':
                gap_weeks = int(breakout_idx - idx)  # 期數差 = 週數
            else:
                gap_weeks = int((breakout_period_end - turn_period_end).days // 7)

            if (max_gap_weeks is not None) and (gap_weeks > int(max_gap_weeks)):
                continue

            window = (_days_in_next_period(hit_sig.index[0]) if norm_retest_tf=='day'
                    else _weeks_in_next_period(hit_sig.index[0]))
            if window is None or window.empty: 
                continue

            if direct_entry_no_retest:
                d0 = window.iloc[0]
                trigger_date = d0['Date']
                retest_mode  = 'NO_RETEST_DIRECT'
                entry_date   = trigger_date
                entry_price  = float(d0['Close'])
            else:
                entry_date = None
                entry_price = None
                trigger_date = None
                if norm_retest_tf == 'day':
                    if side == 'long':
                        condA = (window['Low']  <= L * tol_up) & (window['Close'] > window['Open']) & (window['Close'] > L)
                    else:
                        condA = (window['High'] >= L * tol_dn) & (window['Close'] < window['Open']) & (window['Close'] < L)
                    if condA.any():
                        r = window[condA].iloc[0]
                        trigger_date = r['Date']; entry_date = r['Date']; entry_price = float(r['Close'])
                        retest_mode = 'A_touch_bounce'
                    else:
                        found = False
                        for i2 in range(len(window)-1):
                            d1 = window.iloc[i2]; d2 = window.iloc[i2+1]
                            if side == 'long':
                                if (d1['Open'] > d1['Close'] and d1['Close'] < L) and (d2['Open'] < d2['Close'] and d2['Close'] > L):
                                    trigger_date = d2['Date']; entry_date = d2['Date']; entry_price = float(d2['Close'])
                                    retest_mode = 'B_two_day'; found = True; break
                            else:
                                if (d1['Open'] < d1['Close'] and d1['Close'] > L) and (d2['Open'] > d2['Close'] and d2['Close'] < L):
                                    trigger_date = d2['Date']; entry_date = d2['Date']; entry_price = float(d2['Close'])
                                    retest_mode = 'B_two_day'; found = True; break
                        if not found:
                            continue
                else:
                    if side == 'long':
                        condW = (window['Low']  <= L * tol_up) & (window['Close'] > window['Open']) & (window['Close'] > L)
                    else:
                        condW = (window['High'] >= L * tol_dn) & (window['Close'] < window['Open']) & (window['Close'] < L)
                    ok = window[condW]
                    if ok.empty: 
                        continue
                    r = ok.iloc[0]
                    trigger_date = r['Date']; entry_date = r['Date']; entry_price = float(r['Close'])
                    retest_mode = 'W_touch_bounce'

            if exit_mode == 'tp_pct':
                exit_pack = _exit_by_tp(entry_date, side, entry_price, L)
            else:
                exit_pack = _exit_by_ma(entry_date, side, sl_level=L)
            if exit_pack is None:
                continue
            exit_date, exit_price, exit_reason = exit_pack

            pnl     = (exit_price - entry_price) if side == 'long' else (entry_price - exit_price)
            pnl_pct = (pnl / entry_price) * 100.0

            trades.append({
                'symbol': sym,
                'turn_week_date': turn_period_end,
                'turn_type': t['type'],
                'turn_price': L,
                'breakout_week': breakout_period_end,
                'gap_weeks_from_turn_to_breakout': int(gap_weeks),  # ★ 新增欄位
                'retest_tf': norm_retest_tf,
                'retest_mode': 'NO_RETEST_DIRECT' if direct_entry_no_retest else retest_mode,
                'trigger_date': trigger_date,
                'direction': side,
                'entry_date': entry_date,
                'entry_price': float(entry_price),
                'exit_mode': exit_mode,
                'exit_ma_days': (exit_ma_days if exit_mode=='ma' else None),
                'tp_pct': (float(tp_pct) if exit_mode=='tp_pct' else None),
                'exit_date': exit_date,
                'exit_price': float(exit_price),
                'exit_reason': exit_reason,
                'pnl': float(pnl),
                'pnl_pct': float(pnl_pct),
            })

        # ---------- 收尾 ----------
        trades_df = pd.DataFrame(trades)
        if trades_df.empty:
            if show_summary:
                print(f"[{sym}] No trades generated. (levels: {len(levels_df)})")
            # 即使無交易，也可選擇輸出 levels/summary（此處簡化為只回傳）
            return trades_df, levels_df

        trades_df = trades_df.sort_values(['entry_date','exit_date']).reset_index(drop=True)
        trades_df['holding_days'] = (trades_df['exit_date'] - trades_df['entry_date']).dt.days

        # === 新增：gap_weeks 的統計摘要 ===
        gap_col = 'gap_weeks_from_turn_to_breakout'
        gap_stats = {}
        try:
            g = trades_df[gap_col].dropna().astype(int)
            if len(g) > 0:
                gap_stats = {
                    'count': int(g.count()),
                    'min': int(g.min()),
                    'max': int(g.max()),
                    'mean': float(g.mean()),
                    'median': float(g.median()),
                }
            else:
                gap_stats = {'count': 0, 'min': None, 'max': None, 'mean': None, 'median': None}
        except Exception:
            gap_stats = {'count': 0, 'min': None, 'max': None, 'mean': None, 'median': None}

        # 分佈區間（可依需求調整）
        def _bucket(x: int):
            if x <= 2: return '0-2'
            if x <= 4: return '3-4'
            if x <= 8: return '5-8'
            return '9+'
        try:
            dist = trades_df[gap_col].dropna().astype(int).map(_bucket).value_counts().to_dict()
        except Exception:
            dist = {}

        # 總績效
        n_trades = len(trades_df)
        win_rate = (trades_df['pnl'] > 0).mean()
        total_ret = (1 + trades_df['pnl_pct']/100).prod() - 1
        long_n = int((trades_df['direction']=='long').sum())
        short_n = n_trades - long_n

        # 額外：依勝敗的 gap 平均
        try:
            gap_by_win = trades_df.assign(win=(trades_df['pnl']>0)).groupby('win')[gap_col].mean().to_dict()
        except Exception:
            gap_by_win = {}

        if show_summary:
            print(
                f"[{sym}] Trades: {n_trades}, WinRate: {win_rate:.2%}, TotalRet: {total_ret:.2%}  "
                f"(long={long_n}, short={short_n})"
            )
            print(f"gap_weeks: count={gap_stats['count']}, min={gap_stats['min']}, "
                f"median={gap_stats['median']}, mean={gap_stats['mean']:.2f} if not None else None, "
                f"max={gap_stats['max']}")
            if dist:
                print(f"gap buckets: {dist}")
            if gap_by_win:
                print(f"avg gap by win/loss: {gap_by_win}")

        # === 新增：輸出 Excel（trades/levels/summary 三工作表） ===
        if export_excel_path:
            summary_rows = [
                {'metric': 'symbol', 'value': sym},
                {'metric': 'trades', 'value': n_trades},
                {'metric': 'win_rate', 'value': f"{win_rate:.4f}"},
                {'metric': 'total_ret', 'value': f"{total_ret:.6f}"},
                {'metric': 'long_trades', 'value': long_n},
                {'metric': 'short_trades', 'value': short_n},
                {'metric': 'max_gap_weeks_filter', 'value': max_gap_weeks},
                {'metric': 'gap_count', 'value': gap_stats.get('count')},
                {'metric': 'gap_min', 'value': gap_stats.get('min')},
                {'metric': 'gap_median', 'value': gap_stats.get('median')},
                {'metric': 'gap_mean', 'value': gap_stats.get('mean')},
                {'metric': 'gap_max', 'value': gap_stats.get('max')},
            ]
            # 把分佈也攤平存進 summary
            for k, v in dist.items():
                summary_rows.append({'metric': f'gap_bucket_{k}', 'value': v})
            # 勝敗各自的平均 gap
            for k, v in gap_by_win.items():
                label = 'win_true' if k is True else 'win_false'
                summary_rows.append({'metric': f'avg_gap_{label}', 'value': v})

            summary_df = pd.DataFrame(summary_rows, columns=['metric','value'])

            # 寫入一個檔案三個 sheet
            with pd.ExcelWriter(export_excel_path) as xw:
                trades_df.to_excel(xw, index=False, sheet_name='trades')
                levels_df.to_excel(xw, index=False, sheet_name='levels')
                summary_df.to_excel(xw, index=False, sheet_name='summary')

        return trades_df, levels_df

    def backtest_candle_turn_strategy_v7(
            weekly_csv,
            daily_csv,
            *,
            symbol=None,
            tp_pct: float = 0.03,
            show_summary: bool = False,
            signal_tf: str = "week",
            monthly_csv = None,
            exit_mode: str = "tp_pct",
            exit_ma_days: int = 20,
            max_gap_weeks: int | None = None,
            export_excel_path: str | None = None,
        ):
        dk = pd.read_csv(daily_csv, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
        dk[f'EXIT_SMA{exit_ma_days}']      = dk['Close'].rolling(exit_ma_days, min_periods=exit_ma_days).mean()
        dk['prev_Close']                   = dk['Close'].shift(1)
        dk[f'prev_EXIT_SMA{exit_ma_days}'] = dk[f'EXIT_SMA{exit_ma_days}'].shift(1)

        signal_tf_l = (signal_tf or "week").lower()
        if signal_tf_l not in ("week", "month"):
            raise ValueError("signal_tf 必須為 'week' 或 'month'")

        if signal_tf_l == "week":
            sig = pd.read_csv(weekly_csv, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
        else:
            if monthly_csv:
                sig = pd.read_csv(monthly_csv, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
            else:
                _d = dk.set_index('Date')
                sig = _d.resample('M', label='right', closed='right').agg({
                    'Open':'first','High':'max','Low':'min','Close':'last','Volume':'sum'
                }).dropna(subset=['Open','High','Low','Close']).reset_index()

        def _find_candle_turns(df: pd.DataFrame) -> pd.DataFrame:
            turns = []
            for i in range(1, len(df)):
                prev = df.loc[i-1]
                curr = df.loc[i]
                prev_up   = prev['Close'] > prev['Open']
                prev_down = prev['Close'] < prev['Open']
                curr_up   = curr['Close'] > curr['Open']
                curr_down = curr['Close'] < curr['Open']
                if prev_up and curr_down:
                    L = float(max(prev['Close'], curr['Open']))
                    turns.append({'date': curr['Date'], 'type': 'high', 'price': L})
                if prev_down and curr_up:
                    L = float(min(prev['Close'], curr['Open']))
                    turns.append({'date': curr['Date'], 'type': 'low',  'price': L})
            return pd.DataFrame(turns, columns=['date','type','price']) if len(turns) else pd.DataFrame(columns=['date','type','price'])

        turns = _find_candle_turns(sig)

        def _build_levels_table(px: pd.DataFrame, turns_df: pd.DataFrame) -> pd.DataFrame:
            rows = []
            idx_map = {px.loc[i, 'Date']: i for i in range(len(px))}
            for _, t in turns_df.iterrows():
                t_date = pd.to_datetime(t['date'])
                level_type = 'resistance' if t['type']=='high' else 'support'
                L = float(t['price'])
                i0 = idx_map.get(t_date, None)
                invalid_week = pd.NaT
                invalid_reason = ""
                if i0 is not None:
                    for j in range(i0+1, len(px)):
                        c = float(px.loc[j, 'Close'])
                        d = px.loc[j, 'Date']
                        if level_type == 'support':
                            if c < L:
                                invalid_week = d; invalid_reason='close_below_support'; break
                        else:
                            if c > L:
                                invalid_week = d; invalid_reason='close_above_resistance'; break
                rows.append({
                    'turn_week_date': t_date,
                    'level_type': level_type,
                    'level_price': L,
                    'invalid_week': invalid_week,
                    'invalid_reason': invalid_reason,
                    'still_valid': pd.isna(invalid_week)
                })
            return pd.DataFrame(rows).sort_values('turn_week_date').reset_index(drop=True)

        levels_df = _build_levels_table(sig, turns)

        def _infer_symbol(sym, wk_path, dk_path):
            if sym: return str(sym)
            for p in [wk_path, dk_path]:
                try:
                    name = Path(p).stem
                    if name: return name
                except Exception:
                    pass
            return ""
        sym = _infer_symbol(symbol, weekly_csv, daily_csv)

        trades = []
        for _, t in turns.iterrows():
            turn_period_end = pd.to_datetime(t['date'])
            turn_type = t['type']
            L = float(t['price'])

            sig_row = sig[sig['Date'] == turn_period_end]
            if sig_row.empty:
                continue
            idx = sig_row.index[0]
            if idx + 2 > len(sig) - 0:
                continue

            future_sig = sig.iloc[idx+1:].copy()
            if turn_type == 'high':
                hit_sig = future_sig[future_sig['Close'] > L]; initial_break='up'
            else:
                hit_sig = future_sig[future_sig['Close'] < L]; initial_break='down'
            if hit_sig.empty:
                continue

            breakout_idx = hit_sig.index[0]
            breakout_period_end = pd.to_datetime(sig.loc[breakout_idx, 'Date'])

            if signal_tf_l == 'week':
                gap_weeks = int(breakout_idx - idx)
            else:
                gap_weeks = int((breakout_period_end - turn_period_end).days // 7)

            if (max_gap_weeks is not None) and (gap_weeks > int(max_gap_weeks)):
                continue

            next_idx = breakout_idx + 1
            if next_idx >= len(sig):
                continue
            next_row   = sig.loc[next_idx]
            next_close = float(next_row['Close'])
            next_date  = pd.to_datetime(next_row['Date'])

            enter = False
            side  = None
            if initial_break == 'up' and next_close < L:
                enter = True; side = 'short'
            elif initial_break == 'down' and next_close > L:
                enter = True; side = 'long'
            if not enter:
                continue

            entry_date  = next_date
            entry_price = next_close
            trigger_date = next_date
            retest_mode  = 'NEXT_PERIOD_OPPOSITE_WEEKLY_CLOSE'

            # exits using daily series
            def _exit_by_tp(entry_date: pd.Timestamp, side: str, entry_price: float, sl_level: float):
                future = dk[dk['Date'] > entry_date].copy()
                if future.empty: return None
                target = entry_price * (1.0 + float(tp_pct)) if side == 'long' else entry_price * (1.0 - float(tp_pct))
                for _, r in future.iterrows():
                    c = float(r['Close'])
                    if side == 'long':
                        if c < sl_level:
                            return (r['Date'], c, 'SL_turn_level_break')
                        if c >= target:
                            return (r['Date'], c, 'TP_pct')
                    else:
                        if c > sl_level:
                            return (r['Date'], c, 'SL_turn_level_break')
                        if c <= target:
                            return (r['Date'], c, 'TP_pct')
                r = future.iloc[-1]
                return (r['Date'], float(r['Close']), 'FORCED_LAST')

            def _exit_by_ma(entry_date: pd.Timestamp, side: str, sl_level: float = None):
                col_s  = f'EXIT_SMA{exit_ma_days}'
                col_ps = f'prev_EXIT_SMA{exit_ma_days}'
                future = dk[dk['Date'] > entry_date].copy()
                if future.empty: return None
                for _, r in future.iterrows():
                    c  = float(r['Close'])
                    pc = float(r['prev_Close']) if not np.isnan(r['prev_Close']) else None
                    s  = float(r[col_s])  if not np.isnan(r[col_s])  else None
                    ps = float(r[col_ps]) if not np.isnan(r[col_ps]) else None
                    if sl_level is not None:
                        if (side == 'long' and c < sl_level) or (side == 'short' and c > sl_level):
                            return (r['Date'], c, 'SL_turn_level_break')
                    if s is None or ps is None or pc is None:
                        continue
                    if side == 'long':
                        if (pc >= ps) and (c < s):
                            return (r['Date'], c, f'MA{exit_ma_days}_cross')
                    else:
                        if (pc <= ps) and (c > s):
                            return (r['Date'], c, f'MA{exit_ma_days}_cross')
                r = future.iloc[-1]
                return (r['Date'], float(r['Close']), 'FORCED_LAST')

            if exit_mode == 'tp_pct':
                exit_pack = _exit_by_tp(entry_date, side, entry_price, L)
            else:
                exit_pack = _exit_by_ma(entry_date, side, sl_level=L)
            if exit_pack is None:
                continue
            exit_date, exit_price, exit_reason = exit_pack

            pnl     = (exit_price - entry_price) if side == 'long' else (entry_price - exit_price)
            pnl_pct = (pnl / entry_price) * 100.0

            trades.append({
                'symbol': sym,
                'turn_week_date': turn_period_end,
                'turn_type': turn_type,
                'turn_price': L,
                'breakout_week': pd.to_datetime(breakout_period_end),
                'gap_weeks_from_turn_to_breakout': int(gap_weeks),
                'retest_tf': 'signal_tf_only',
                'retest_mode': retest_mode,
                'trigger_date': trigger_date,
                'direction': side,
                'entry_date': entry_date,
                'entry_price': float(entry_price),
                'exit_mode': exit_mode,
                'exit_ma_days': (exit_ma_days if exit_mode=='ma' else None),
                'tp_pct': (float(tp_pct) if exit_mode=='tp_pct' else None),
                'exit_date': exit_date,
                'exit_price': float(exit_price),
                'exit_reason': exit_reason,
                'pnl': float(pnl),
                'pnl_pct': float(pnl_pct),
            })

        trades_df = pd.DataFrame(trades)
        if trades_df.empty:
            if show_summary:
                print(f"[{sym}] No trades generated. (levels: {len(levels_df)})")
            return trades_df, levels_df

        trades_df = trades_df.sort_values(['entry_date','exit_date']).reset_index(drop=True)
        trades_df['holding_days'] = (trades_df['exit_date'] - trades_df['entry_date']).dt.days

        gap_col = 'gap_weeks_from_turn_to_breakout'
        gap_stats = {}
        try:
            g = trades_df[gap_col].dropna().astype(int)
            if len(g) > 0:
                gap_stats = {
                    'count': int(g.count()),
                    'min': int(g.min()),
                    'max': int(g.max()),
                    'mean': float(g.mean()),
                    'median': float(g.median()),
                }
            else:
                gap_stats = {'count': 0, 'min': None, 'max': None, 'mean': None, 'median': None}
        except Exception:
            gap_stats = {'count': 0, 'min': None, 'max': None, 'mean': None, 'median': None}

        def _bucket(x: int):
            if x <= 2: return '0-2'
            if x <= 4: return '3-4'
            if x <= 8: return '5-8'
            return '9+'
        try:
            dist = trades_df[gap_col].dropna().astype(int).map(_bucket).value_counts().to_dict()
        except Exception:
            dist = {}

        n_trades = len(trades_df)
        win_rate = (trades_df['pnl'] > 0).mean()
        total_ret = (1 + trades_df['pnl_pct']/100).prod() - 1
        long_n = int((trades_df['direction']=='long').sum())
        short_n = n_trades - long_n

        try:
            gap_by_win = trades_df.assign(win=(trades_df['pnl']>0)).groupby('win')[gap_col].mean().to_dict()
        except Exception:
            gap_by_win = {}

        if show_summary:
            print(
                f"[{sym}] Trades: {n_trades}, WinRate: {win_rate:.2%}, TotalRet: {total_ret:.2%}  "
                f"(long={long_n}, short={short_n})"
            )
            mean_str = f"{gap_stats['mean']:.2f}" if gap_stats.get('mean') is not None else "None"
            print(f"gap_weeks: count={gap_stats.get('count')}, min={gap_stats.get('min')}, "
                f"median={gap_stats.get('median')}, mean={mean_str}, max={gap_stats.get('max')}")
            if dist:
                print(f"gap buckets: {dist}")
            if gap_by_win:
                print(f"avg gap by win/loss: {gap_by_win}")

        if export_excel_path:
            summary_rows = [
                {'metric': 'symbol', 'value': sym},
                {'metric': 'trades', 'value': n_trades},
                {'metric': 'win_rate', 'value': f"{win_rate:.4f}"},
                {'metric': 'total_ret', 'value': f"{total_ret:.6f}"},
                {'metric': 'long_trades', 'value': long_n},
                {'metric': 'short_trades', 'value': short_n},
                {'metric': 'max_gap_weeks_filter', 'value': max_gap_weeks},
                {'metric': 'gap_count', 'value': gap_stats.get('count')},
                {'metric': 'gap_min', 'value': gap_stats.get('min')},
                {'metric': 'gap_median', 'value': gap_stats.get('median')},
                {'metric': 'gap_mean', 'value': gap_stats.get('mean')},
                {'metric': 'gap_max', 'value': gap_stats.get('max')},
            ]
            for k, v in dist.items():
                summary_rows.append({'metric': f'gap_bucket_{k}', 'value': v})
            for k, v in gap_by_win.items():
                label = 'win_true' if k is True else 'win_false'
                summary_rows.append({'metric': f'avg_gap_{label}', 'value': v})

            summary_df = pd.DataFrame(summary_rows, columns=['metric','value'])

            with pd.ExcelWriter(export_excel_path) as xw:
                trades_df.to_excel(xw, index=False, sheet_name='trades')
                levels_df.to_excel(xw, index=False, sheet_name='levels')
                summary_df.to_excel(xw, index=False, sheet_name='summary')

        return trades_df, levels_df

    def backtest_box_trend_strategy_v15_tp_at_next_box_wait_next_retest(
        weekly_csv,
        daily_csv,
        *,
        symbol=None,

        # ===== box size =====
        box_mode: str = "pts",      # 'pts' or 'pct'
        box_pts: float = 3.0,
        box_pct: float = 0.03,

        # ===== anchor =====
        anchor_date="2024-09-27",
        anchor_tf: str = "day",          # 'day' or 'week'
        anchor_lookahead_days: int = 0,

        # ===== retest =====
        retest_days: int = 7,
        retest_touch_tol_pts: float = 0.0,
        require_touch_candle_color: bool = True,
        require_reclaim_candle_color: bool = True,

        # ===== reentry after SL =====
        reentry_logic: str = "daily_break",     # 'daily_break' / 'weekly_break_then_retest'
        daily_break_ref: str = "close",         # 'close' or 'high'/'low'
        daily_break_entry_at: str = "close",    # 'close' or 'level'

        # ===== step7 reversal (no new break/retest; drop from peak) =====
        enable_reversal: bool = True,

        # ===== guards =====
        max_trades: int = 200,
        show_summary: bool = False,
        ):
        import pandas as pd
        import numpy as np
        from pathlib import Path

        dk = pd.read_csv(daily_csv, parse_dates=["Date"]).sort_values("Date").reset_index(drop=True)
        wk = pd.read_csv(weekly_csv, parse_dates=["Date"]).sort_values("Date").reset_index(drop=True)

        if symbol is None:
            try:
                symbol = Path(daily_csv).stem
            except Exception:
                symbol = ""

        # ---------- validate ----------
        box_mode = (box_mode or "pts").strip().lower()
        if box_mode not in ("pts", "pct"):
            raise ValueError("box_mode must be 'pts' or 'pct'")

        anchor_tf = (anchor_tf or "day").strip().lower()
        if anchor_tf not in ("day", "week"):
            raise ValueError("anchor_tf must be 'day' or 'week'")

        reentry_logic = (reentry_logic or "daily_break").strip().lower()
        if reentry_logic not in ("daily_break", "weekly_break_then_retest"):
            raise ValueError("reentry_logic must be 'daily_break' or 'weekly_break_then_retest'")

        daily_break_ref = (daily_break_ref or "close").strip().lower()
        if daily_break_ref not in ("close", "high", "low"):
            raise ValueError("daily_break_ref must be 'close'/'high'/'low'")

        daily_break_entry_at = (daily_break_entry_at or "close").strip().lower()
        if daily_break_entry_at not in ("close", "level"):
            raise ValueError("daily_break_entry_at must be 'close' or 'level'")

        tol = float(retest_touch_tol_pts)
        retest_days = int(retest_days)
        max_trades = int(max_trades)

        # ---------- helpers ----------
        def box_size_from(price: float) -> float:
            return float(box_pts) if box_mode == "pts" else float(price) * float(box_pct)

        def get_anchor_low_high(ad):
            ad = pd.to_datetime(ad)
            if anchor_tf == "week":
                w = wk[wk["Date"] >= ad].copy()
                if w.empty:
                    raise ValueError("anchor_date beyond weekly data range")
                r = w.iloc[0]
                return pd.to_datetime(r["Date"]), float(r["Low"]), float(r["High"])

            d = dk[dk["Date"] >= ad].copy()
            if d.empty:
                raise ValueError("anchor_date beyond daily data range")

            if int(anchor_lookahead_days) <= 0:
                r = d.iloc[0]
                return pd.to_datetime(r["Date"]), float(r["Low"]), float(r["High"])

            end = pd.to_datetime(d.iloc[0]["Date"]) + pd.Timedelta(days=int(anchor_lookahead_days))
            w = d[d["Date"] <= end].copy()
            if w.empty:
                r = d.iloc[0]
                return pd.to_datetime(r["Date"]), float(r["Low"]), float(r["High"])

            return pd.to_datetime(w.iloc[0]["Date"]), float(w["Low"].min()), float(w["High"].max())

        def weekly_breakout_after(after_date: pd.Timestamp, direction: str, level: float):
            future = wk[wk["Date"] > pd.to_datetime(after_date)].copy()
            if future.empty:
                return None
            if direction == "long":
                hit = future[future["Close"] > level]
            else:
                hit = future[future["Close"] < level]
            if hit.empty:
                return None
            return pd.to_datetime(hit.iloc[0]["Date"])

        def weekly_confirm_from_anchor(after_date: pd.Timestamp, bull_top: float, bear_bottom: float):
            future = wk[wk["Date"] > pd.to_datetime(after_date)].copy()
            if future.empty:
                return None, None

            hit_long = future[future["Close"] > bull_top]
            hit_short = future[future["Close"] < bear_bottom]

            d_long = pd.to_datetime(hit_long.iloc[0]["Date"]) if not hit_long.empty else None
            d_short = pd.to_datetime(hit_short.iloc[0]["Date"]) if not hit_short.empty else None

            if d_long is None and d_short is None:
                return None, None
            if d_long is None:
                return "short", d_short
            if d_short is None:
                return "long", d_long
            return ("long", d_long) if d_long <= d_short else ("short", d_short)

        def find_retest_entry_after(breakout_date: pd.Timestamp, direction: str, level: float):
            after = dk[dk["Date"] > pd.to_datetime(breakout_date)].copy()
            if after.empty:
                return None

            if direction == "long":
                touch = after[after["Low"] <= (level + tol)].copy()
                if require_touch_candle_color:
                    touch = touch[touch["Close"] < touch["Open"]]  # bearish
                if touch.empty:
                    return None
                t0 = touch.iloc[0]
                touch_date = pd.to_datetime(t0["Date"])
                deadline = touch_date + pd.Timedelta(days=retest_days)

                window = after[(after["Date"] > touch_date) & (after["Date"] <= deadline)].copy()
                reclaim = window[window["Close"] > level].copy()
                if require_reclaim_candle_color:
                    reclaim = reclaim[reclaim["Close"] > reclaim["Open"]]  # bullish
                if reclaim.empty:
                    return None

                r0 = reclaim.iloc[0]
                return pd.to_datetime(r0["Date"]), float(r0["Close"]), touch_date

            # short
            touch = after[after["High"] >= (level - tol)].copy()
            if require_touch_candle_color:
                touch = touch[touch["Close"] > touch["Open"]]  # bullish
            if touch.empty:
                return None
            t0 = touch.iloc[0]
            touch_date = pd.to_datetime(t0["Date"])
            deadline = touch_date + pd.Timedelta(days=retest_days)

            window = after[(after["Date"] > touch_date) & (after["Date"] <= deadline)].copy()
            reclaim = window[window["Close"] < level].copy()
            if require_reclaim_candle_color:
                reclaim = reclaim[reclaim["Close"] < reclaim["Open"]]  # bearish
            if reclaim.empty:
                return None

            r0 = reclaim.iloc[0]
            return pd.to_datetime(r0["Date"]), float(r0["Close"]), touch_date

        def swing_extreme_between(d0: pd.Timestamp, d1: pd.Timestamp, direction: str):
            w = dk[(dk["Date"] >= pd.to_datetime(d0)) & (dk["Date"] <= pd.to_datetime(d1))].copy()
            if w.empty:
                return None
            return float(w["Low"].min()) if direction == "long" else float(w["High"].max())

        def daily_rebreak_after(after_date: pd.Timestamp, direction: str, level: float):
            future = dk[dk["Date"] > pd.to_datetime(after_date)].copy()
            if future.empty:
                return None

            if direction == "long":
                col = "Close" if daily_break_ref == "close" else ("High" if daily_break_ref == "high" else "Close")
                hit = future[future[col] > level]
            else:
                col = "Close" if daily_break_ref == "close" else ("Low" if daily_break_ref == "low" else "Close")
                hit = future[future[col] < level]

            if hit.empty:
                return None

            r0 = hit.iloc[0]
            entry_date = pd.to_datetime(r0["Date"])
            entry_price = float(r0["Close"]) if daily_break_entry_at == "close" else float(level)
            return entry_date, entry_price

        def check_reversal_from_breakout(breakout_date: pd.Timestamp, direction: str, drop_size: float):
            """
            Step7: 若無再突破/回測，從突破後的 peak(多頭高點/空頭低點) 回撤 drop_size -> 反轉
            """
            w = dk[dk["Date"] >= pd.to_datetime(breakout_date)].copy()
            if w.empty:
                return False, None

            if direction == "long":
                peak = float(w.iloc[0]["High"])
                for _, r in w.iterrows():
                    peak = max(peak, float(r["High"]))
                    thr = peak - drop_size
                    if float(r["Low"]) <= thr:
                        return True, (pd.to_datetime(r["Date"]), thr)
                return False, None

            trough = float(w.iloc[0]["Low"])
            for _, r in w.iterrows():
                trough = min(trough, float(r["Low"]))
                thr = trough + drop_size
                if float(r["High"]) >= thr:
                    return True, (pd.to_datetime(r["Date"]), thr)
            return False, None

        def exit_sl_tp(entry_date: pd.Timestamp, direction: str, breakout_level: float, tp_target: float):
            """
            你要的：回測成功後，漲到「下一個箱頂/箱底」就停利
            SL：回測後若日線 Close 跌破 breakout_level (long) / 突破 breakout_level (short)
            順序：SL 先、TP 後（你之前的 1.Close<level 2.High>=TP_price）
            """
            future = dk[dk["Date"] > pd.to_datetime(entry_date)].copy()
            if future.empty:
                return None

            for _, r in future.iterrows():
                d = pd.to_datetime(r["Date"])
                c = float(r["Close"])
                h = float(r["High"])
                lo = float(r["Low"])

                if direction == "long":
                    if c < breakout_level:
                        return d, c, "SL"
                    if h >= tp_target:
                        return d, float(r["Close"]), "TP"
                else:
                    if c > breakout_level:
                        return d, c, "SL"
                    if lo <= tp_target:
                        return d, float(r["Close"]), "TP"

            last = future.iloc[-1]
            return pd.to_datetime(last["Date"]), float(last["Close"]), "FORCED_LAST"

        # ========== Step1: from anchor build candidate boxes ==========
        anchor_eff, anchor_low, anchor_high = get_anchor_low_high(anchor_date)

        bull_size = box_size_from(anchor_low)
        bull_bottom = float(anchor_low)
        bull_top = float(anchor_low + bull_size)

        bear_size = box_size_from(anchor_high)
        bear_top = float(anchor_high)
        bear_bottom = float(anchor_high - bear_size)

        # ========== Step2: weekly close breaks -> confirm trend ==========
        direction, week_break = weekly_confirm_from_anchor(anchor_eff, bull_top, bear_bottom)
        if direction is None:
            return (pd.DataFrame(), pd.DataFrame(), pd.DataFrame())

        # current box + breakout_level
        if direction == "long":
            curr_bottom, curr_top = bull_bottom, bull_top
            breakout_level = curr_top
            drop_size = bull_size
        else:
            curr_top, curr_bottom = bear_top, bear_bottom
            breakout_level = curr_bottom
            drop_size = bear_size

        last_week_break_date = week_break

        trades = []
        boxes = []
        box_index = 1

        boxes.append({
            "symbol": symbol,
            "box_index": box_index,
            "direction": direction,
            "box_bottom": float(curr_bottom),
            "box_top": float(curr_top),
            "breakout_level": float(breakout_level),
            "week_break_date": pd.to_datetime(last_week_break_date),
            "note": "INIT_CONFIRMED",
        })

        trade_guard = 0

        # ========== Main loop: box -> weekly break -> daily retest -> TP at next box edge -> wait next retest ==========
        while trade_guard < max_trades:
            trade_guard += 1

            # Step3: wait daily retest after weekly breakout
            ep = find_retest_entry_after(last_week_break_date, direction, breakout_level)
            if ep is None:
                # Step7: no retest; check reversal
                if enable_reversal:
                    rev, info = check_reversal_from_breakout(last_week_break_date, direction, drop_size)
                    if rev:
                        break
                break

            entry_date, entry_price, touch_date = ep

            # Step4: build NEXT box using swing extreme between (weekly breakout -> retest success)
            extreme = swing_extreme_between(last_week_break_date, entry_date, direction)
            if extreme is None:
                break

            # next box boundaries (used for TP target)
            if direction == "long":
                next_bottom = float(extreme)
                next_size = box_size_from(next_bottom)
                next_top = float(next_bottom + next_size)
                tp_target = next_top
                drop_size = next_size
            else:
                next_top = float(extreme)
                next_size = box_size_from(next_top)
                next_bottom = float(next_top - next_size)
                tp_target = next_bottom
                drop_size = next_size

            # record next box (formed after retest)
            boxes.append({
                "symbol": symbol,
                "box_index": box_index + 1,
                "direction": direction,
                "box_bottom": float(next_bottom),
                "box_top": float(next_top),
                "breakout_level": (float(next_top) if direction == "long" else float(next_bottom)),
                "week_break_date": pd.to_datetime(last_week_break_date),
                "note": "BOX_FORMED_AFTER_RETEST",
                "ref_entry_date": pd.to_datetime(entry_date),
                "swing_extreme": float(extreme),
            })

            # Step5 + 新增TP：exit SL or TP(next box edge)
            ex = exit_sl_tp(entry_date, direction, breakout_level, tp_target)
            if ex is None:
                break
            exit_date, exit_price, exit_reason = ex

            pnl = (exit_price - entry_price) if direction == "long" else (entry_price - exit_price)
            pnl_pct = (pnl / entry_price) * 100.0 if entry_price else np.nan

            trades.append({
                "symbol": symbol,
                "anchor_date": pd.to_datetime(anchor_date),
                "direction": direction,

                "box_index": box_index,
                "week_break_date": pd.to_datetime(last_week_break_date),
                "breakout_level": float(breakout_level),
                "touch_date": pd.to_datetime(touch_date),

                "entry_date": pd.to_datetime(entry_date),
                "entry_price": float(entry_price),

                "exit_date": pd.to_datetime(exit_date),
                "exit_price": float(exit_price),
                "exit_reason": exit_reason,

                "tp_date": pd.to_datetime(exit_date) if exit_reason == "TP" else pd.NaT,
                "sl_date": pd.to_datetime(exit_date) if exit_reason == "SL" else pd.NaT,

                "pnl": float(pnl),
                "pnl_pct": float(pnl_pct),

                "curr_box_bottom": float(curr_bottom),
                "curr_box_top": float(curr_top),

                "next_box_bottom": float(next_bottom),
                "next_box_top": float(next_top),
                "tp_target": float(tp_target),
            })

            if exit_reason == "FORCED_LAST":
                break

            # ========== If TP: move to NEXT box, but WAIT for next weekly breakout THEN next retest ==========
            if exit_reason == "TP":
                # 推進到下一箱：當前箱子 = next box
                box_index += 1
                curr_bottom, curr_top = next_bottom, next_top
                breakout_level = (curr_top if direction == "long" else curr_bottom)

                # 注意：你說「停利後等待下一次回測成功時進場」
                # 但回測必須建立在「週線突破」之後，所以這裡回到等待「下一次週突破」。
                wb2 = weekly_breakout_after(exit_date, direction, breakout_level)
                if wb2 is None:
                    break

                last_week_break_date = wb2
                boxes.append({
                    "symbol": symbol,
                    "box_index": box_index,
                    "direction": direction,
                    "box_bottom": float(curr_bottom),
                    "box_top": float(curr_top),
                    "breakout_level": float(breakout_level),
                    "week_break_date": pd.to_datetime(last_week_break_date),
                    "note": "NEXT_BOX_WEEK_BREAK_CONFIRMED",
                })
                continue

            # ========== If SL: Step6 reentry on same breakout_level; if rebreak -> rebuild next box; then wait weekly break ==========
            if exit_reason == "SL":
                sl_date = exit_date

                while trade_guard < max_trades:
                    trade_guard += 1

                    # Step7 reversal check while waiting
                    if enable_reversal:
                        rev, info = check_reversal_from_breakout(last_week_break_date, direction, drop_size)
                        if rev:
                            trade_guard = max_trades
                            break

                    if reentry_logic == "daily_break":
                        rb = daily_rebreak_after(sl_date, direction, breakout_level)
                        if rb is None:
                            trade_guard = max_trades
                            break

                        re_date, re_price = rb

                        # Step6: 用「週突破日 -> 這次再突破」區間的極值當新波段點，畫下一箱
                        extreme2 = swing_extreme_between(last_week_break_date, re_date, direction)
                        if extreme2 is None:
                            trade_guard = max_trades
                            break

                        if direction == "long":
                            curr_bottom = float(extreme2)
                            curr_top = float(curr_bottom + box_size_from(curr_bottom))
                            breakout_level = curr_top
                            drop_size = box_size_from(curr_bottom)
                        else:
                            curr_top = float(extreme2)
                            curr_bottom = float(curr_top - box_size_from(curr_top))
                            breakout_level = curr_bottom
                            drop_size = box_size_from(curr_top)

                        box_index += 1
                        boxes.append({
                            "symbol": symbol,
                            "box_index": box_index,
                            "direction": direction,
                            "box_bottom": float(curr_bottom),
                            "box_top": float(curr_top),
                            "breakout_level": float(breakout_level),
                            "week_break_date": pd.to_datetime(last_week_break_date),
                            "note": "SL_REBREAK_DAILY_BUILD_NEXT_BOX",
                            "ref_date": pd.to_datetime(re_date),
                            "swing_extreme": float(extreme2),
                        })

                        # 再次等待「週線突破新箱」→ 下一次回測成功才進
                        wb = weekly_breakout_after(re_date, direction, breakout_level)
                        if wb is None:
                            trade_guard = max_trades
                            break
                        last_week_break_date = wb
                        boxes.append({
                            "symbol": symbol,
                            "box_index": box_index,
                            "direction": direction,
                            "box_bottom": float(curr_bottom),
                            "box_top": float(curr_top),
                            "breakout_level": float(breakout_level),
                            "week_break_date": pd.to_datetime(last_week_break_date),
                            "note": "AFTER_SL_NEXT_BOX_WEEK_BREAK_CONFIRMED",
                        })
                        break

                    # weekly_break_then_retest
                    wb = weekly_breakout_after(sl_date, direction, breakout_level)
                    if wb is None:
                        trade_guard = max_trades
                        break

                    ep2 = find_retest_entry_after(wb, direction, breakout_level)
                    if ep2 is None:
                        sl_date = wb
                        last_week_break_date = wb
                        continue

                    re_entry_date, re_entry_price, _ = ep2
                    extreme2 = swing_extreme_between(wb, re_entry_date, direction)
                    if extreme2 is None:
                        trade_guard = max_trades
                        break

                    if direction == "long":
                        curr_bottom = float(extreme2)
                        curr_top = float(curr_bottom + box_size_from(curr_bottom))
                        breakout_level = curr_top
                        drop_size = box_size_from(curr_bottom)
                    else:
                        curr_top = float(extreme2)
                        curr_bottom = float(curr_top - box_size_from(curr_top))
                        breakout_level = curr_bottom
                        drop_size = box_size_from(curr_top)

                    box_index += 1
                    last_week_break_date = wb
                    boxes.append({
                        "symbol": symbol,
                        "box_index": box_index,
                        "direction": direction,
                        "box_bottom": float(curr_bottom),
                        "box_top": float(curr_top),
                        "breakout_level": float(breakout_level),
                        "week_break_date": pd.to_datetime(last_week_break_date),
                        "note": "SL_REBREAK_WEEKLY_RETEST_BUILD_NEXT_BOX",
                        "ref_date": pd.to_datetime(re_entry_date),
                        "swing_extreme": float(extreme2),
                    })
                    break

                continue

            # 其他 exit_reason：先停
            break

        trades_df = pd.DataFrame(trades)
        boxes_df = pd.DataFrame(boxes)

        mini_cols = ["symbol", "anchor_date", "entry_date", "exit_date", "exit_reason", "pnl", "pnl_pct"]
        mini_df = trades_df.reindex(columns=mini_cols).copy()

        if show_summary:
            print(f"[{symbol}] trades={len(trades_df)} boxes={boxes_df['box_index'].nunique() if not boxes_df.empty else 0}")
            if not mini_df.empty:
                print(mini_df.tail(20).to_string(index=False))

        return trades_df, mini_df, boxes_df
    
    def backtest_box_trend_strategy_v16_tp_at_next_box_wait_next_retest(
        weekly_csv,
        daily_csv,
        *,
        symbol=None,

        # ===== box size =====
        box_mode: str = "pts",      # 'pts' or 'pct'
        box_pts: float = 3.0,
        box_pct: float = 0.03,

        # ===== anchor =====
        anchor_date="2024-09-27",
        anchor_tf: str = "day",          # 保留參數，但這版箱子引擎以 day 為主（week 你可之後再接）
        anchor_lookahead_days: int = 0,  # 保留參數（本版不使用 lookahead，避免跟你新的 anchor 規則衝突）

        # ===== retest =====
        retest_days: int = 7,
        retest_touch_tol_pts: float = 0.0,
        require_touch_candle_color: bool = True,
        require_reclaim_candle_color: bool = True,

        # ===== reentry after SL =====
        reentry_logic: str = "daily_break",
        daily_break_ref: str = "close",
        daily_break_entry_at: str = "close",

        # ===== step7 reversal =====
        enable_reversal: bool = True,

        # ===== guards =====
        max_trades: int = 200,
        show_summary: bool = False,

        # ===== NEW: plug-in entry algorithm =====
        entry_fn=None,  # callable(dk_df, wk_df, boxes_df, mini_df, **params) -> trades_df
        ):
        """
        這版 v15：改成「先用箱子引擎產 boxes_df + daily mini_df」，再交給 entry_fn(可選) 做進出場。
        若 entry_fn=None：trades_df 回傳空表，但 boxes_df/mini_df 會完整輸出，方便你後面回測讀取。
        """
        import pandas as pd
        import numpy as np
        from pathlib import Path

        # ---------- load data ----------
        dk = pd.read_csv(daily_csv, parse_dates=["Date"]).sort_values("Date").reset_index(drop=True)
        wk = pd.read_csv(weekly_csv, parse_dates=["Date"]).sort_values("Date").reset_index(drop=True)

        if symbol is None:
            try:
                symbol = Path(daily_csv).stem
            except Exception:
                symbol = ""

        # ---------- validate ----------
        box_mode = (box_mode or "pts").strip().lower()
        if box_mode not in ("pts", "pct"):
            raise ValueError("box_mode must be 'pts' or 'pct'")

        # 這版箱子引擎的 box_h 需要一個「固定點數」
        # - pts：直接用 box_pts
        # - pct：用 anchor 當天的價格 * box_pct 換算成點數（固定 box_h）
        anchor_date_ts = pd.to_datetime(anchor_date)

        # 找 anchor 實際落在哪一天（>=anchor_date 的第一根日K）
        dk2 = dk[dk["Date"] >= anchor_date_ts].copy()
        if dk2.empty:
            return (pd.DataFrame(), pd.DataFrame(), pd.DataFrame())

        anchor_eff = pd.to_datetime(dk2.iloc[0]["Date"])
        anchor_low = float(dk2.iloc[0]["Low"])
        anchor_high = float(dk2.iloc[0]["High"])

        if box_mode == "pts":
            box_h = float(box_pts)
        else:
            # 以 up 初始化，採用 anchor_low 作為百分比換算基準
            box_h = float(anchor_low) * float(box_pct)

        # ---------- build boxes (your state-machine engine) ----------
        # 注意：你先前的檔案路徑是 /mnt/data/box_engine_touch_break_prevtop_prevbottom.py
        # 在你專案內，你應該把它放在專案可 import 的位置，例如同層目錄。
        from box_engine_touch_break_prevtop_prevbottom import build_boxes

        # 轉成引擎吃的 df(index=Date)
        dk_for_engine = dk.copy()
        dk_for_engine = dk_for_engine.set_index("Date").sort_index()

        boxes_df, mini_df = build_boxes(
            dk_for_engine,
            anchor_date=str(anchor_eff.date()),
            box_h=box_h,
            initial_state="up",
        )

        # 補 symbol 欄位，方便 batch 收集
        if not boxes_df.empty:
            boxes_df = boxes_df.reset_index()
            boxes_df["symbol"] = symbol
        else:
            boxes_df = pd.DataFrame()

        if not mini_df.empty:
            mini_df = mini_df.reset_index()
            mini_df["symbol"] = symbol
        else:
            mini_df = pd.DataFrame()

        # ---------- trades (optional) ----------
        if entry_fn is None:
            trades_df = pd.DataFrame(columns=[
                "symbol","entry_date","entry_price","exit_date","exit_price",
                "direction","pnl","pnl_pct","exit_reason"
            ])
        else:
            # 你之後寫進場演算法時，把它接上來即可
            trades_df = entry_fn(
                dk, wk, boxes_df, mini_df,
                symbol=symbol,
                retest_days=retest_days,
                retest_touch_tol_pts=retest_touch_tol_pts,
                reentry_logic=reentry_logic,
                daily_break_ref=daily_break_ref,
                daily_break_entry_at=daily_break_entry_at,
                enable_reversal=enable_reversal,
                max_trades=max_trades,
            )
            if isinstance(trades_df, pd.DataFrame) and (not trades_df.empty) and "symbol" not in trades_df.columns:
                trades_df = trades_df.copy()
                trades_df["symbol"] = symbol

        if show_summary:
            print(f"[{symbol}] boxes={len(boxes_df)} mini_rows={len(mini_df)} trades={len(trades_df)}")
            if not boxes_df.empty:
                print(boxes_df.tail(5).to_string(index=False))

        return trades_df, mini_df, boxes_df
 

G_data=False
G_D2W=False
G_Test=False
G_sma_WeekDay=True
G_VA_WeekDay=False
data=collectdata(txt="USI.txt", strategy="VA", d_entry=True)
if G_data==True:
    data.Get_data()
if G_D2W==True:
    data.D2W()
    data.D2M()
if G_Test==True:
    #data.VVWM("DK")
    data.SMA("WK")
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
