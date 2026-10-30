# `kline_gui.py` 完整程式架構

> 快照：2026-08-13。本文件描述目前程式，不代表尚未實作的未來架構。
> 內容由 [`tools/generate_kline_gui_architecture.py`](../tools/generate_kline_gui_architecture.py) 依 AST 產生。

詳細資料：[完整函式與參數索引](kline_gui_function_reference.md)｜[互動函式瀏覽器](kline_gui_function_reference.html)｜[主 Chart 專用架構](kline_gui_chart_architecture.md)

## 結論

`kline_gui.py` 的 UI 功能分區清楚，但 `KlineGui` 同時擁有畫面、共享狀態、檔案 I/O、背景 executor、Tk `after()`、圖表互動與群益 COM 生命週期。現在共有 **1,274** 個 callable，其中 `KlineGui` 方法 **1,185** 個、`self.*` 狀態 **2,217** 個，不適合再直接把新功能堆入同一個 class。

## 系統分層

```mermaid
flowchart LR
    U[使用者 / Tk 事件] --> N[主 Notebook / 13 個 TAB]
    N --> K[KlineGui 方法]
    K --> S[共享 self state / Tk vars / DataFrames]
    K --> A[同步流程]
    K --> Q[after / callback / poll]
    K --> E[ThreadPoolExecutor]
    A --> D[Domain modules]
    E --> D
    Q --> R[Treeview / Matplotlib 重畫]
    D --> F[CSV / JSON / TXT]
    D --> X[Yahoo / Futu / Capital SKCOM / TWSE / TPEx]
    F --> R
    X --> R
```

## 功能心智圖

```mermaid
mindmap
  root((KlineGui))
    App_Shell
      callable_32
    Chart
      callable_83
    融資
      callable_58
    Strategy_Help
      callable_16
    當日交易
      callable_141
    BOX
      callable_125
    OPT
      callable_143
    Recent_Entries
      callable_76
    Correlation
      callable_17
    Trades
      callable_2
    群益
      callable_516
    Portable
      callable_19
    共用與_Provider
      callable_46
```

## 子系統責任

| 子系統 | callable | 主要責任 |
|---|---:|---|
| [App Shell](kline_gui_function_reference.md#app-shell) | 32 | 主視窗、Notebook、共用生命週期與關閉流程。 |
| [Chart](kline_gui_function_reference.md#chart) | 83 | 主 Chart TAB 的 CSV、BOX、策略 overlay、繪圖與互動。 |
| [融資](kline_gui_function_reference.md#融資) | 58 | 市場融資維持率、個股融資資料與圖表。 |
| [Strategy Help](kline_gui_function_reference.md#strategy-help) | 16 | 策略說明、參數摘要與說明畫面。 |
| [當日交易](kline_gui_function_reference.md#當日交易) | 141 | H1K 載入、事件分析、交易明細與相關設定。 |
| [BOX](kline_gui_function_reference.md#box) | 125 | BOX 區間診斷、繪圖互動與箱體策略回測。 |
| [OPT](kline_gui_function_reference.md#opt) | 143 | 最佳化工作、結果瀏覽與 OPT MAX。 |
| [Recent Entries](kline_gui_function_reference.md#recent-entries) | 76 | 近期進場掃描與結果呈現。 |
| [Correlation](kline_gui_function_reference.md#correlation) | 17 | 策略相關性、重疊交易與同商品分析。 |
| [Trades](kline_gui_function_reference.md#trades) | 2 | 交易彙整、篩選與匯出。 |
| [群益](kline_gui_function_reference.md#群益) | 516 | SKCOM 登入、報價、下單、智慧單與相關圖表。 |
| [Portable](kline_gui_function_reference.md#portable) | 19 | 可攜式封裝、上傳與背景工作。 |
| [共用與 Provider](kline_gui_function_reference.md#共用與-provider) | 46 | 模組層 helper、報價 provider 與跨功能工具。 |

## 同步與非同步關係

| 關係 | 目前數量 | 說明 |
|---|---:|---|
| Tk `bind()` | 85 | Tk widget event callback |
| Matplotlib `mpl_connect()` | 24 | hover、scroll、click、leave 等圖表事件 |
| executor `submit()` | 42 | I/O、策略、最佳化、報價與封裝背景工作 |
| Tk `after()` | 114 | future polling、週期刷新、排程與 stale-result 防護 |

```mermaid
sequenceDiagram
    participant U as User/Tk
    participant G as KlineGui
    participant E as Executor/COM worker
    participant D as Domain/API/CSV
    participant V as Treeview/Chart
    U->>G: command / bind / mpl event
    alt 同步工作
        G->>D: load / filter / calculate
        D-->>G: DataFrame / result
        G->>V: redraw / populate
    else 背景工作
        G->>E: submit(request_id, inputs)
        E->>D: API / file / strategy
        G->>G: after(... poll future)
        E-->>G: result
        G->>G: 驗證 request_id
        G->>V: 更新狀態與重畫
    end
```

## 關鍵資料流

- **Chart**：Tk 查詢變數 → `update_chart()` → `kline_viewer`／CSV → BOX 與 strategy overlay → `redraw()`。
- **BOX**：獨立商品／時段 → H1K → 區間診斷 → chart cache／hover／回測。
- **OPT**：參數組合 → executor workers → 結果 CSV／DataFrame → OPT Results／OPT MAX。
- **群益**：單一 Capital COM worker → 登入／報價／下單 → quote book → 智慧進出場圖表與規則。
- **融資**：TWSE／TPEx 或快取 → 市場／個股資料 → Matplotlib 雙軸與維持率估算。
- **Portable**：封裝設定 → 背景 packager → portable output 與進度狀態。

## 架構風險

1. `KlineGui` 集中擁有跨 TAB 狀態，命名碰撞與誤清除風險高。
2. 114 個 `after()` 與多組 future/request ID 分散管理，關閉與取消流程難驗證。
3. UI builder、資料服務、renderer、broker session 與 domain orchestration 沒有一致邊界。
4. 部分 CSV 載入與 DataFrame 整理仍在 Tk thread，資料量大時會阻塞畫面。
5. `_build_widgets()` 的 early return 後仍保留不可達舊 UI 程式，增加閱讀干擾。
6. 目前有 3 個同名舊方法會被後續定義覆蓋，函式瀏覽器已標示實際生效版本。

## 建議目標架構

```mermaid
flowchart TB
    APP[AppShell] --> V[Feature Views]
    APP --> TM[TaskManager / AfterScheduler]
    V --> C[Feature Controllers]
    C --> ST[Typed Feature State]
    C --> DS[Data / Config Services]
    C --> CR[ChartRenderer / Interaction]
    C --> TM
    DS --> DOMAIN[既有 Domain Modules]
    DS --> BROKER[MarketData / Capital Session]
```

優先順序：先建立 characterization tests 與集中排程管理，再拆 state、renderer、資料服務；群益最後拆分並維持單一 COM thread。

## 文件導航

- [完整函式與參數索引](kline_gui_function_reference.md)
- [互動函式瀏覽器](kline_gui_function_reference.html)
- [主 Chart 專用 Markdown](kline_gui_chart_architecture.md)
- [主 Chart 互動架構](kline_gui_chart_architecture.html)
