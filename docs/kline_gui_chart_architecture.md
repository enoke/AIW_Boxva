# Main `Chart` Tab Architecture

Complete function reference: [Markdown](kline_gui_function_reference.md) | [Interactive browser](kline_gui_function_reference.html)


> Snapshot: 2026-07-25. Scope is limited to the top-level `Chart` tab in `kline_gui.py`.

[Back to the full `KlineGui` architecture](kline_gui_architecture.md)

## Verdict

**The Chart pipeline is understandable, but its ownership is not well bounded.**

Data normalization and strategy calculations already live in dedicated modules. The rendering pipeline also has a clear order. The main issue is that `KlineGui` owns the form, DataFrames, overlay cache, executors, polling, artists, hover, zoom, slider, config persistence and status messages.

The feature should be extracted incrementally. It does not need a rewrite.

## Current Chart Mind Map

```mermaid
mindmap
  root((Main Chart Tab))
    Market controls
      Product
      Period
        DK
        WK
        MK
        H4K
        H1K
      Start and End
      Anchor
      Box H
      Mode
      Initial
    View controls
      Show BOX
      Box ID
      Show MA
      Show Volume
      Hover Price
    Actions
      Update
      Reset View
      Load Config
      Update All K
    Strategy controls
      Off
      BOX
      BOX_day
      VA
      MVA
      BOX_reverse
      SMA
      Param Product
      Entry Mode
      Workers
      Edit Params
    Chart state
      plot_df
      daily_plot_df
      box_df
      strategy cache and results
      price daily volume axes
      x limits and slider
      hover annotation and price lines
      future request ID and loading state
    Output
      Price candles
      Weekly daily panel
      Volume
      BOX overlays
      Moving averages
      Strategy trades
      Legends
      Strategy trade table
      Status messages
```

The active UI is created by [`_build_chart_tab()` at line 2,657](../kline_gui.py#L2657). A legacy Chart builder remains after the unconditional `return` in [`_build_widgets()` at line 2,475](../kline_gui.py#L2475), so that old block is unreachable.

## Data And Execution Flow

```mermaid
flowchart LR
    UI[Market and view controls] --> UPDATE[update_chart]
    UPDATE --> VALIDATE[Validate product period and dates]
    VALIDATE --> PATH[kline_viewer.resolve_csv_path]
    PATH --> LOAD[kline_viewer.load_ohlcv]
    LOAD --> FILTER[filter_by_date]
    FILTER --> PREPARE[prepare_plot_data]
    PREPARE --> MAIN[plot_df]

    UPDATE -->|WK| DAILY[Load DK CSV]
    DAILY --> DAILYDF[daily_plot_df]

    UPDATE --> BOXLOAD[_load_boxes]
    BOXLOAD --> BOXENGINE[build_box_dataframe]
    BOXENGINE --> BOXDF[box_df]

    MAIN --> AXES[_configure_axes]
    DAILYDF --> AXES
    AXES --> REDRAW[redraw]
    BOXDF --> REDRAW
    REDRAW --> RENDER[Matplotlib canvas]

    UPDATE --> STRATEGY[schedule_strategy_load]
    STRATEGY --> CACHE{Overlay cache hit}
    CACHE -->|Yes| RESULT[strategy_results]
    CACHE -->|No| EXEC[strategy_executor]
    EXEC --> OVERLAY[strategy_overlay.load_strategy_overlays]
    OVERLAY --> POLL[after poll_strategy_load]
    POLL --> RESULT
    RESULT --> REDRAW
```

### Update All K Flow

```mermaid
flowchart LR
    BUTTON[Update All K] --> START[start_update_all_k]
    START --> EXEC[kline_update_executor]
    EXEC --> ALL[kline_data_updater.update_all_symbols]
    ALL --> QUEUE[Progress queue]
    QUEUE --> POLL[after poll_kline_update]
    POLL --> STATUS[Status label]
    POLL -->|Complete| UPDATE[update_chart]
```

## Render And Interaction Pipeline

`redraw()` clears and reconstructs the axes in this order:

1. BOX spans and boundaries.
2. Candles.
3. SMA5, SMA10 and SMA20.
4. Strategy entry, exit and trade paths.
5. Optional DK panel for weekly view.
6. BOX and strategy legends.
7. Optional volume bars.
8. Titles, labels, ticks, x limits and visible y autoscale.

```mermaid
flowchart TB
    DATA[plot_df / daily_plot_df / box_df / strategy_results]
    DATA --> REDRAW[redraw]
    REDRAW --> BOX[_draw_boxes]
    REDRAW --> CANDLES[_draw_candles]
    REDRAW --> MA[_draw_mas]
    REDRAW --> TRADES[_draw_strategy_trades]
    REDRAW --> DAILY[_draw_daily_panel]
    REDRAW --> VOLUME[_draw_volume]
    REDRAW --> LEGEND[BOX and strategy legends]
    REDRAW --> LIMITS[_set_x_limits and autoscale]

    EVENT[Mouse and slider events] --> SCROLL[on_scroll]
    EVENT --> SLIDER[on_view_slider]
    EVENT --> HOVER[on_mouse_move]
    EVENT --> RESET[reset_view]
    SCROLL --> LIMITS
    SLIDER --> LIMITS
    RESET --> LIMITS
    HOVER --> ANNOTATION[OHLCV annotation and price lines]
```

Zoom and slider operations update limits without rerunning CSV loading or strategy calculations. This is a good performance boundary.

## State Ownership

| State group | Current members | Current owner |
|---|---|---|
| Query | `product_var`, `period_var`, `start_var`, `end_var` | `KlineGui` |
| BOX parameters | `anchor_var`, `box_h_var`, `box_mode_var`, `initial_state_var` | `KlineGui` |
| View options | BOX, ID, MA, volume and hover Tk variables | `KlineGui` |
| Plot data | `plot_df`, `daily_plot_df`, `box_df` | `KlineGui` |
| Strategy | selected strategy, parameter product, entry mode, config overrides | `KlineGui` |
| Strategy runtime | `strategy_cache`, `strategy_results`, loading set, request ID, future | `KlineGui` |
| K-line update | executor, future, progress queue | `KlineGui` |
| Rendering | figure, price/daily/volume axes, canvas, toolbar | `KlineGui` |
| Interaction | x limits, slider, hover annotation, hover state and price lines | `KlineGui` |

## Reasonableness Assessment

### Good Boundaries

- `kline_viewer` owns product validation, CSV resolution, OHLCV loading, date filtering and plot-data preparation.
- `kline_data_updater` owns bulk K-line updates.
- `strategy_overlay` owns strategy calculations and standardized trade results.
- The strategy cache avoids repeated overlay work for identical inputs.
- Request IDs prevent stale strategy futures from repainting the current chart.
- Zoom and slider operations reuse loaded data and only update visible limits.

### Risks

| Severity | Finding | Impact |
|---|---|---|
| High | CSV load, filtering, preparation and BOX construction run synchronously in `update_chart()` | Large files can freeze the Tk thread |
| High | View, state, services, background jobs and rendering share `KlineGui` | Changes cannot be isolated or tested independently |
| Medium | Candles are created one artist at a time | Large intraday datasets produce many Matplotlib objects |
| Medium | `redraw()` clears and rebuilds every chart artist | Overlay changes are more expensive than necessary |
| Medium | Strategy task lifecycle is feature-specific | Cancellation and shutdown repeat the application-wide pattern |
| Low | Unreachable legacy UI remains after `_build_widgets()` returns | Duplicate controls confuse maintenance and code search |

## Recommended Chart Architecture

```mermaid
flowchart TB
    FEATURE[ChartFeature]
    FEATURE --> VIEW[ChartView]
    FEATURE --> CONTROLLER[ChartController]
    FEATURE --> STATE[ChartState]

    CONTROLLER --> DATA[ChartDataService]
    CONTROLLER --> BOX[BoxOverlayService]
    CONTROLLER --> STRATEGY[StrategyOverlayService]
    CONTROLLER --> TASK[Shared TaskManager]

    VIEW --> RENDERER[ChartRenderer]
    VIEW --> INTERACTION[ChartInteractionController]
    RENDERER --> STATE
    INTERACTION --> STATE

    DATA --> KV[kline_viewer]
    DATA --> KU[kline_data_updater]
    BOX --> BOXDOMAIN[BoxEngine / box config]
    STRATEGY --> SODOMAIN[strategy_overlay / entry_modes]
    TASK --> DATA
    TASK --> STRATEGY
```

### Proposed Responsibilities

| Component | Owns |
|---|---|
| `ChartView` | Widgets, labels, canvas and user events |
| `ChartController` | Input validation, commands and feature orchestration |
| `ChartState` | Typed query, data, overlay, selection and view state |
| `ChartDataService` | CSV baseline loading, date filtering, DK companion data and bulk-update requests |
| `BoxOverlayService` | BOX config resolution and visible BOX data |
| `StrategyOverlayService` | Overlay cache key, loading, results and summary |
| `ChartRenderer` | Collections, axes, overlays, legends and draw lifecycle |
| `ChartInteractionController` | Hover, zoom, slider, reset and visible-range autoscale |
| `TaskManager` | Submit, request generation, polling, cancellation and shutdown |

## Incremental Extraction Order

1. Remove the unreachable legacy Chart UI after the early `return`.
2. Introduce `ChartState` while retaining existing `KlineGui` method names.
3. Extract `ChartRenderer` and `ChartInteractionController`; preserve current canvas behavior.
4. Replace per-candle artists with Matplotlib collections after renderer tests exist.
5. Move CSV, DK and BOX preparation into `ChartDataService` and run expensive loading through `TaskManager`.
6. Move strategy cache and executor orchestration into `StrategyOverlayService`.
7. Leave compatibility delegates in `KlineGui` until all callers and tests use `ChartController`.

Each step should preserve the existing tab layout, keyboard/mouse behavior, strategy results and CSV formats.

## Source Map

| Area | Current source |
|---|---|
| Chart state and executors | [`kline_gui.py:2129`](../kline_gui.py#L2129) |
| Unreachable legacy builder | [`kline_gui.py:2475`](../kline_gui.py#L2475) |
| Active Chart builder | [`kline_gui.py:2657`](../kline_gui.py#L2657) |
| Dynamic axes | [`kline_gui.py:23522`](../kline_gui.py#L23522) |
| Update All K | [`kline_gui.py:24346`](../kline_gui.py#L24346) |
| CSV and BOX loading | [`kline_gui.py:24419`](../kline_gui.py#L24419) |
| Strategy scheduling | [`kline_gui.py:29750`](../kline_gui.py#L29750) |
| Main redraw | [`kline_gui.py:30196`](../kline_gui.py#L30196) |
| X limits and slider | [`kline_gui.py:30693`](../kline_gui.py#L30693) |
| Hover | [`kline_gui.py:30912`](../kline_gui.py#L30912) |
| Scroll and reset | [`kline_gui.py:31151`](../kline_gui.py#L31151) |
