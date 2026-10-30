# 策略進場、停利、停損說明

本文整理目前 `BackTest_GPT_20260223.py` 內 `batch_backtest_strategy()` 可切換的策略邏輯。實際可用策略由 `collectdata(..., strategy="...")` 的 `strategy` 字串決定。

目前主策略分支共有：

- `RSI`
- `SMA`
- `VA`
- `VAS`
- `BOX`
- `BOX_reverse`
- `WDVA`

> 注意：`VA` 目前主流程使用 `VA_mode = 0`，也就是 `VA/VA_strategy_breakout.py` 的 Breakout Summary 引擎。`VA_mode = 1` 的舊 `VA/VA_strategy.py` 引擎仍在程式內，但目前沒有啟用。

## RSI

來源：

- `BackTest_GPT_20260223.py`
- 函式：`backtest_weekly_rsi_cross_long_short()`

### 進場

使用週線 RSI5 / RSI10 交叉，並用加權指數 `^TWII` 的週 SMA5 做大盤過濾。

- 多單：
  - 週 RSI5 黃金交叉 RSI10。
  - 同一週 `^TWII` 收盤價 > `^TWII` 週 SMA5。
  - 進場價為下一週第一根日 K 的開盤價。
- 空單：
  - 週 RSI5 死亡交叉 RSI10。
  - 同一週 `^TWII` 收盤價 < `^TWII` 週 SMA5。
  - 進場價為下一週第一根日 K 的開盤價。

### 停利

此策略沒有獨立固定停利條件。

### 停損 / 出場

此策略用反向 RSI 交叉出場並反手。

- 多單出場：
  - 出現 RSI5 死亡交叉 RSI10。
  - 出場價為下一週第一根日 K 的開盤價。
  - 若條件成立，也會同時轉為空單。
- 空單出場：
  - 出現 RSI5 黃金交叉 RSI10。
  - 出場價為下一週第一根日 K 的開盤價。
  - 若條件成立，也會同時轉為多單。
- 回測結束仍持倉：
  - 用最後一筆日 K 收盤價強制出場。

## SMA

來源：

- `SMA/SMA_strategy.py`
- 函式：`backtest_weekly_only()`
- 參數檔：`SMA_para/*.txt`

### 進場

支援多空，可由參數控制 `enable_long` / `enable_short`。

`entry_selector_long` 與 `entry_selector_short` 可用：

- `weekly_cross`
- `weekly_above`
- `all`

#### `weekly_cross`

- 多單：
  - 前一週收盤價 <= 前一週 `weekly_ma_long`。
  - 本週收盤價 > 本週 `weekly_ma_long`。
  - 進場點為本週訊號後日線視窗中的第一根日 K，價格使用該日收盤價。
- 空單：
  - 前一週收盤價 >= 前一週 `weekly_ma_short`。
  - 本週收盤價 < 本週 `weekly_ma_short`。
  - 進場點為本週訊號後日線視窗中的第一根日 K，價格使用該日收盤價。

#### `weekly_above`

實際模式名稱會記為 `weekly_above_below_then_daily_retest_monthly`。

- 多單：
  - 週收盤價 > 週均線。
  - 在 `lookahead_weeks` 的日線視窗內，等待日線回測 `entry_monthly_ma_days_long` 均線。
  - 日低點觸及均線容忍區：`Low <= MA * (1 + entry_retest_tol_long)`。
  - 若 `entry_require_close_confirm_long = true`，收盤需重新站回：`Close >= MA * (1 - entry_retest_tol_long)`。
  - 進場價為觸發日收盤價。
- 空單：
  - 週收盤價 < 週均線。
  - 在 `lookahead_weeks` 的日線視窗內，等待日線回測 `entry_monthly_ma_days_short` 均線。
  - 日高點觸及均線容忍區：`High >= MA * (1 - entry_retest_tol_short)`。
  - 若 `entry_require_close_confirm_short = true`，收盤需重新跌回：`Close <= MA * (1 + entry_retest_tol_short)`。
  - 進場價為觸發日收盤價。

### 停利

由 `tp_mode` 控制。

#### `tp_mode = "pct"`

- 多單：`entry_price * (1 + tp_pct)`。
- 空單：`entry_price * (1 - tp_pct)`。

#### `tp_mode = "box"`

使用 `boxes_out_w.csv` 併入日線後的箱緣。

- 多單：目標為 `box_top * (1 - tp_box_buffer)`。
- 空單：目標為 `box_bottom * (1 + tp_box_buffer)`。

若同一根 K 同時碰到停利與停損，程式採用停損優先。

### 停損 / 出場

由 `sl_mode` 控制。

#### `sl_mode = "monthly_ma"`

- 多單：日低點 <= `SL_MA * (1 - sl_monthly_ma_buffer)`。
- 空單：日高點 >= `SL_MA * (1 + sl_monthly_ma_buffer)`。

#### `sl_mode = "weekly_va"`

使用訊號週對應的週 VA 支撐/壓力。

- 多單：日低點 <= `weekly_va_support * (1 - sl_weekly_va_buffer)`。
- 空單：日高點 >= `weekly_va_resistance * (1 + sl_weekly_va_buffer)`。

#### 時間出場

若沒有碰到 TP/SL，最多持有 `max_hold_days` 天，期滿用當日收盤價出場，`exit_reason = "TIME"`。

## VA

來源：

- `BackTest_GPT_20260223.py`
- `VA/VA_strategy_breakout.py`
- 參數檔：`VA_para/*.txt`

目前主流程 `VA_mode = 0`，使用週 VA 突破摘要。流程會先找週 VA level 是否被週收盤突破，再交給 `BreakoutSummaryBacktester` 回測。

### 進場

訊號來源：

- VA resistance 被週收盤突破，方向為多單。
- VA support 被週收盤跌破，方向為空單。
- 若 `max_gap_weeks` 有設定，突破距離 VA 形成週數超過上限則略過。

`entry_modes` 支援：

#### `breakout`

- 在 `breakout_week` 後的第一根日 K 進場。
- 進場價優先使用該日開盤價，若無開盤價則使用收盤價。

#### `retest`

突破後，在 `post_retest_lookahead_periods` 的日線視窗內等待回測原 VA level `L`。

- 多單回測 A：
  - `Low <= L * (1 + retest_tol)`。
  - `Close > Open`。
  - `Close > L`。
  - 進場價為觸發日收盤價。
- 空單回測 A：
  - `High >= L * (1 - retest_tol)`。
  - `Close < Open`。
  - `Close < L`。
  - 進場價為觸發日收盤價。
- 多單回測 B，兩日型：
  - 第一天黑 K 且收盤跌破 `L`。
  - 第二天紅 K 且收盤站回 `L`。
  - 進場價為第二天收盤價。
- 空單回測 B，兩日型：
  - 第一天紅 K 且收盤站上 `L`。
  - 第二天黑 K 且收盤跌回 `L`。
  - 進場價為第二天收盤價。

#### `new_high_breakout_else_retest`

自動判斷突破當週是否處在創新高/創新低狀態。

- 多單：
  - 若突破週的週線 `High` 高於先前所有週線 `High`，視為創新高。
  - 創新高時用 `breakout`：突破週後第一根日 K 開盤價進場。
  - 若不是創新高，改用 `retest`：等待原 VA resistance 回測後進場。
- 空單：
  - 為了保持多空對稱，程式使用創新低判斷。
  - 若跌破週的週線 `Low` 低於先前所有週線 `Low`，視為創新低。
  - 創新低時用 `breakout`：跌破週後第一根日 K 開盤價進場。
  - 若不是創新低，改用 `retest`：等待原 VA support 回測後進場。

交易結果會多輸出幾個欄位：

- `effective_entry_mode`：該筆實際使用 `breakout` 或 `retest`。
- `new_extreme_at_breakout`：是否創新高/創新低。
- `new_extreme_basis`：使用週線 high 或 low 判斷。
- `new_extreme_value` / `prior_extreme_value`：突破週極值與先前極值。

也可使用同義名稱 `new_extreme_breakout_else_retest`。

### 停利

由 `exit_mode` 控制。

#### `exit_mode = "box"`

- 多單：以進場日所在 box 的 `box_top` 為 TP。
- 空單：以進場日所在 box 的 `box_bottom` 為 TP。
- 若該 box 目標不在有利方向：
  - 多單 TP <= entry_price，或空單 TP >= entry_price。
  - 程式會往後找下一個目標在有利方向的 box。
- 多單用日高點觸及 TP 判斷，出場價使用該日收盤價。
- 空單用日低點觸及 TP 判斷，出場價使用該日收盤價。

#### `exit_mode = "tp_pct"`

- 多單：`entry_price * (1 + tp_pct)`。
- 空單：`entry_price * (1 - tp_pct)`。
- 使用日收盤價達標判斷，出場價為該日收盤價。

#### `exit_mode = "ma"`

- 多單：
  - 前一日收盤 >= 前一日出場均線。
  - 本日收盤 < 本日出場均線。
- 空單：
  - 前一日收盤 <= 前一日出場均線。
  - 本日收盤 > 本日出場均線。
- 出場均線天數由 `exit_ma_days` 控制。

### 停損

停損 level 為原始 VA level `L`。

由 `sl_tf` 控制停損檢查頻率：

- `sl_tf = "day"`：
  - 多單：日收盤 < `L`。
  - 空單：日收盤 > `L`。
- `sl_tf = "week"`：
  - 僅在週結束日檢查。
  - 多單：週結束日收盤 < `L`。
  - 空單：週結束日收盤 > `L`。

若沒有觸發 TP/SL/MA，最後用資料最後一日收盤價強制出場。

## VA Legacy

來源：

- `VA/VA_strategy.py`

目前 `BackTest_GPT_20260223.py` 內 `VA_mode = 0`，所以此引擎沒有被主流程啟用。若改成 `VA_mode = 1`，才會使用此邏輯。

### 進場

支援 `entry_mode`：

- `no_retest_strict`
- `va_retest`
- `breakout_body_retest`

共同訊號：

- resistance 被突破做多。
- support 被跌破做空。
- 可由 `use_levels_df_for_signals` 選擇使用 levels invalidation 表產生訊號。
- 可由 `multi_level_breakouts` 決定是否保留多層 level 訊號。

#### `no_retest_strict`

- 突破確認後，下一個訊號週期內第一根 K 以開盤價進場。
- 進場後若在觀察視窗內回測到原 VA level，該筆交易會被刪除。

#### `va_retest`

- 突破後等待原 VA level 回測。
- 可允許突破前 N 週已經發生過回測，然後於突破後第一根 K 開盤進場。
- 日線回測條件與 VA 主流程 `retest` 類似。

#### `breakout_body_retest`

- 回測 level 不使用原 VA level，而使用突破 K 的實體邊界：
  - 多單：`min(Open, Close)`。
  - 空單：`max(Open, Close)`。
- 其餘回測判斷與 `va_retest` 類似。

### 停利

同 VA 主流程，支援：

- `tp_pct`
- `ma`
- `box`

### 停損

停損 level 為原 VA level `L`，並由 `sl_tf` 決定日線或週線檢查。

## VAS

來源：

- `VAS/VAS_strategy.py`
- `BackTest_GPT_20260223.py` 的 `strategy == "VAS"`

此策略目前在主流程中硬性使用：

- `signal_tf = "week"`
- `retest_tf = "day"`
- `post_retest_lookahead_periods = 2`
- `retest_tol = 0.0`
- `exit_mode = "box"`
- `tp_method = "touch"`
- `sl_tf` 在核心內會強制改成 `"week"`

### 進場

VAS 不用突破進場，而是以 VA 支撐/壓力回測為主。

- 多單：
  - 週 VA 出現 `support`。
  - 在後續 `post_retest_lookahead_periods` 週的日線視窗內，必須同時滿足：
    - 視窗內有日線 VA low 事件。
    - 日線 `Low <= support level`。
    - 進場日所在 box 狀態允許多單：`up` 或 `reverse_up`。
  - 進場價為觸發日收盤價。
- 空單：
  - 週 VA 出現 `resistance`。
  - 在後續 `post_retest_lookahead_periods` 週的日線視窗內，必須同時滿足：
    - 視窗內有日線 VA high 事件。
    - 日線 `High >= resistance level`。
    - 進場日所在 box 狀態允許空單：`down` 或 `reverse_down`。
  - 進場價為觸發日收盤價。

### 停利

固定使用 box TP。

- 多單：進場日所在 box 的 `box_top`。
- 空單：進場日所在 box 的 `box_bottom`。
- `tp_method = "touch"` 時：
  - 多單日高點 >= TP，出場價為 TP level。
  - 空單日低點 <= TP，出場價為 TP level。
- `tp_method = "touch_close"` 時：
  - 多單日收盤 >= TP，出場價為收盤價。
  - 空單日收盤 <= TP，出場價為收盤價。

### 停損

固定週線停損。

- 多單：週結束日收盤 < 進場依據的 support level。
- 空單：週結束日收盤 > 進場依據的 resistance level。

若未觸發 TP/SL，最後用最後一筆日線收盤價強制出場。

## BOX

來源：

- `Box/BoxVA_strategy_boxloop.py`
- 參數檔：`BoxVA_para/*.txt`

核心概念：依 box 順序逐一處理，每個 box 找第一個週線突破，再決定是否立即進場或等待日線回測。

### 進場

#### 週線突破訊號

依 box 的 `box_top` / `box_bottom` 判斷。

- 多單突破：
  - 嚴格模式 `breakout_strict = true`：前一週收盤 <= `box_top` 且本週收盤 > `box_top`。
  - 非嚴格模式：前一週收盤 <= `box_top` 且本週收盤 >= `box_top`。
- 空單跌破：
  - 嚴格模式：前一週收盤 >= `box_bottom` 且本週收盤 < `box_bottom`。
  - 非嚴格模式：前一週收盤 >= `box_bottom` 且本週收盤 <= `box_bottom`。

`box_break_rule = "trend_direction_only"` 時：

- `up` / `reverse_up` 只允許多單。
- `down` / `reverse_down` 只允許空單。

#### 是否需要回測

由 `box_entry_rules` 控制每種 box trend 是否允許進場、是否需要回測。

- `require_retest = false`：
  - 週線突破當週直接用週收盤價進場。
  - 進場原因為 `WEEK_BREAK` 或 reverse box 的 `WEEK_BREAK_REVERSE`。
- `require_retest = true`：
  - 可先檢查突破前 `prev_retest_lookback_weeks` 週是否已有日線回測。
  - 若 `allow_prev_retest_entry = true` 且已有回測，突破當週用週收盤價進場，原因 `WEEK_BREAK_PREV_RETEST`。
  - 否則進入 pending，等待突破後日線回測。

#### 日線回測條件

多單回測：

- 取兩根日 K，可由 `retest_max_gap_days` 控制兩根 K 最大間隔。
- 第一根黑 K，第二根紅 K。
- 兩根 K 的最低/最高範圍觸及突破 level 附近：
  - `min(Low1, Low2) <= level + retest_tolerance`
  - `max(High1, High2) >= level - retest_tolerance`
- 進場價為第二根日 K 收盤價。

空單回測：

- 第一根紅 K，第二根黑 K。
- 兩根 K 的最高/最低範圍觸及突破 level 附近：
  - `max(High1, High2) >= level - retest_tolerance`
  - `min(Low1, Low2) <= level + retest_tolerance`
- 進場價為第二根日 K 收盤價。

#### Pending 失效

- 超過 `max_pending_weeks` 未回測進場，pending 取消。
- `pending_invalidation_on_week_end_only = true` 時只在週末檢查失效：
  - 多單 pending：週收盤 < 突破 level。
  - 空單 pending：週收盤 > 突破 level。

### 停利

TP level：

- 多單：
  - 若下一個 box 存在，且 `tp_next_box_requires_same_trend` 條件允許，TP 用下一個 box 的 `box_top`。
  - 否則用 `box_top + box_h`。
- 空單：
  - 若下一個 box 存在，且 `tp_next_box_requires_same_trend` 條件允許，TP 用下一個 box 的 `box_bottom`。
  - 否則用 `box_bottom - box_h`。

TP 判斷：

- 多單：日高點 >= `tp_level - tp_tolerance`。
- 空單：日低點 <= `tp_level + tp_tolerance`。

出場價：

- `TP_method = "touch_close"`：使用觸發日收盤價。
- `TP_method = "level"`：使用 TP level。

### 停損

由 `stop_loss_mode` 控制。

#### `weekly_va`

使用週 VA 第一個支撐/壓力，並在週線收盤檢查。

- 多單：週收盤 < first support。
- 空單：週收盤 > first resistance。

first support/resistance 來源優先順序：

1. 突破當週及突破後最新的週 VA 支撐/壓力。
2. 若沒有，使用前一個 box 內、距離突破週最近的週 VA 支撐/壓力。

#### `daily_retest_va`

回測進場後，停損 level 優先使用突破週到進場日之間最新的日 VA 支撐/壓力。

- 多單：日收盤 < 該支撐。
- 空單：日收盤 > 該壓力。
- 若找不到日 VA level，退回 `weekly_va`。

#### `retest_va`

回測進場後，停損 level 直接使用回測突破點。

- 多單：日收盤 < 回測 level。
- 空單：日收盤 > 回測 level。

#### 其他出場

- `use_ma5_exit_reentry = true` 時，支援 MA 出場與再進場：
  - 多單跌破 MA 出場，重新站上 MA 再進。
  - 空單站上 MA 出場，重新跌破 MA 再進。
- 若最後仍持倉且 `force_eod_exit = true`，用最後一日收盤價出場。

## BOX_reverse

來源：

- `Box/Box_reverse_strategy.py`
- 參數檔：`BoxReverse_para/*.txt`

核心概念：先找 box 原方向突破，再等待該方向被第一個週 VA 支撐/壓力反向打破，形成反向策略。

### 進場

#### 原方向突破

與 `BOX` 類似，先找 box 的第一個週線突破。

- 原本多方突破：週收盤突破 `box_top`。
- 原本空方跌破：週收盤跌破 `box_bottom`。

#### 反向觸發

先計算原方向的 first level：

- 原多方突破後，找第一個 support。
- 原空方跌破後，找第一個 resistance。

反向觸發：

- 原多方突破後，若後續週收盤 < first support，建立反向空單 setup。
- 原空方跌破後，若後續週收盤 > first resistance，建立反向多單 setup。

#### 反向日線回測進場

反向 setup 形成後進入 pending，等待日線回測 `reverse_level`。

- 多單回測：使用與 `BOX` 相同的兩根 K 回測邏輯。
- 空單回測：使用與 `BOX` 相同的兩根 K 回測邏輯。
- 進場價為觸發日收盤價。
- 進場原因為 `REVERSE_DAILY_RETEST`。

#### Pending 失效

- 超過 `reverse_max_pending_weeks` 未進場則取消。
- `reverse_invalidation_on_week_end_only = true` 時只在週末檢查：
  - 反向空單 pending：週收盤 > `reverse_level` 則取消。
  - 反向多單 pending：週收盤 < `reverse_level` 則取消。

### 停利

TP 來自反向方向的第一個相反 box。

- 反向多單：
  - 找 `up` / `reverse_up` box。
  - TP level 為該 box 的 `box_top`。
- 反向空單：
  - 找 `down` / `reverse_down` box。
  - TP level 為該 box 的 `box_bottom`。

TP 判斷：

- 多單：日高點 >= `tp_level - tp_tolerance`。
- 空單：日低點 <= `tp_level + tp_tolerance`。

出場價：

- `tp_method = "touch_close"`：使用觸發日收盤價。
- `tp_method = "level"`：使用 TP level。

### 停損

目前 `reverse_stop_on` 支援 `daily_close`。

- 反向多單：日收盤 < `reverse_level`。
- 反向空單：日收盤 > `reverse_level`。

若最後仍持倉且 `force_eod_exit = true`，用最後一日收盤價出場。

## WDVA

來源：

- `Box/WVA_breakout_DVA_tp.py`
- `BackTest_GPT_20260223.py` 的 `strategy == "WDVA"`

全名可理解為：Weekly VA breakout + Daily VA TP/re-entry + Box target。

### 進場

#### 趨勢啟動進場

以週 VA anchor 判斷突破。

- 多單：
  - 前一週收盤 <= 最近週 VA resistance。
  - 本週收盤 > 最近週 VA resistance。
  - 下一根日 K 開盤價進場。
- 空單：
  - 前一週收盤 >= 最近週 VA support。
  - 本週收盤 < 最近週 VA support。
  - 下一根日 K 開盤價進場。

#### Re-entry

TP 出場後會進入等待再進場狀態。

- 多單 re-entry：
  - 等待日線 VA support event。
  - 下一根日 K 開盤價進場。
  - re-entry 停損 level 為該日線 support。
- 空單 re-entry：
  - 等待日線 VA resistance event。
  - 下一根日 K 開盤價進場。
  - re-entry 停損 level 為該日線 resistance。

### 停利

TP target 優先使用進場日所在 box：

- 多單：進場 box 的 `box_top`。
- 空單：進場 box 的 `box_bottom`。

若找不到 box target，退回週 VA anchor 加減 `box_h_fallback`：

- 多單：`entry_weekly_support + box_h_fallback`。
- 空單：`entry_weekly_resistance - box_h_fallback`。

TP 不是觸及就立即出場，而是兩段式：

- 多單：
  - 日高點觸及 TP target 後，進入 `tp_watch`。
  - 之後出現日線 VA resistance event，下一根日 K 開盤價出場。
- 空單：
  - 日低點觸及 TP target 後，進入 `tp_watch`。
  - 之後出現日線 VA support event，下一根日 K 開盤價出場。

### 停損

#### 趨勢停損

使用週 VA。

- 多單：週收盤 < 最近週 VA support，下一根日 K 開盤價出場。
- 空單：週收盤 > 最近週 VA resistance，下一根日 K 開盤價出場。

#### Re-entry 停損

僅針對 re-entry 單。

- 多單 re-entry：日收盤 < re-entry support level，下一根日 K 開盤價出場。
- 空單 re-entry：日收盤 > re-entry resistance level，下一根日 K 開盤價出場。

若回測結束仍持倉且 `force_flat_at_end = true`，用最後一日收盤價出場。

## 目前主程式預設狀態

`BackTest_GPT_20260223.py` 最下方目前設定：

```python
data = collectdata(txt="SP.txt", strategy="VA", d_entry=True)
```

所以直接執行主程式時，目前會跑 `VA` 策略，且 `VA_para/SP.txt` 目前設定 `entry_modes = ["breakout"]`、`exit_mode = "box"`、`sl_tf = "week"`。

若要切換策略，需同時確認：

- `stock_data/*.txt` 是否存在。
- 對應策略參數檔是否存在，例如：
  - `VA_para/*.txt`
  - `SMA_para/*.txt`
  - `BoxVA_para/*.txt`
  - `BoxReverse_para/*.txt`
- BOX 類策略若使用 BOX config 格式，`stock_data/*.txt` 可能是四行格式：
  - symbol
  - box_h
  - anchor_date
  - initial_state

### BOX 大小設定

`stock_data/*.txt` 的 BOX config 現在支援兩種 box 大小模式。

固定點數模式，沿用原本格式：

```text
ES=F
200
20181221
up
```

百分比模式，可以直接在第二行加 `%`：

```text
ES=F
5%
20181221
up
```

也可以用第五行指定模式：

```text
ES=F
5
20181221
up
percent
```

百分比模式會在每個新 box 形成時，用該 box 的 anchor price 重新換算實際 `box_h`。例如 anchor price 為 `2500`、設定 `5%`，該 box 的 `box_h` 會是 `125`。輸出的 `boxes_out.csv` 仍會把換算後的實際高度寫在 `box_h` 欄位。
