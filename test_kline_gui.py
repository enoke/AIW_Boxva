from __future__ import annotations

from pathlib import Path
from types import MethodType, SimpleNamespace
import inspect
import queue
import tempfile
import unittest
from unittest import mock

import pandas as pd

import kline_gui as kg
import strategy_overlay as so


class FakeVar:
    def __init__(self, value=None) -> None:
        self.value = value

    def get(self):
        return self.value

    def set(self, value) -> None:
        self.value = value


class FakeButton:
    def __init__(self) -> None:
        self.state = None

    def configure(self, **kwargs) -> None:
        if "state" in kwargs:
            self.state = kwargs["state"]


class FakeTree:
    def __init__(self, row_id: str = "0") -> None:
        self.row_id = row_id
        self.selected = []
        self.focused = ""
        self.headings: dict[str, str] = {}
        self.items: dict[str, tuple] = {}
        self.inserted: list[tuple[str, tuple]] = []

    def identify_row(self, _y):
        return self.row_id

    def selection_set(self, row_id) -> None:
        self.selected = [str(row_id)]

    def focus(self, row_id=None):
        if row_id is not None:
            self.focused = str(row_id)
        return self.focused

    def selection(self):
        return tuple(self.selected)

    def heading(self, column, option=None, **kwargs):
        if "text" in kwargs:
            self.headings[column] = kwargs["text"]
            return None
        if option == "text":
            return self.headings.get(column, column)
        return {"text": self.headings.get(column, column)}

    def get_children(self):
        return tuple(self.items)

    def delete(self, item) -> None:
        self.items.pop(str(item), None)

    def insert(self, _parent, _index, iid=None, values=()):
        item_id = str(iid if iid is not None else len(self.items))
        row_values = tuple(values)
        self.items[item_id] = row_values
        self.inserted.append((item_id, row_values))
        return item_id


class FakeMenu:
    def __init__(self) -> None:
        self.states: dict[int, str] = {}
        self.popup_args = None
        self.released = False

    def entryconfigure(self, index, **kwargs) -> None:
        if "state" in kwargs:
            self.states[int(index)] = kwargs["state"]

    def tk_popup(self, x_root, y_root) -> None:
        self.popup_args = (x_root, y_root)

    def grab_release(self) -> None:
        self.released = True


class CapitalMarketOrderTabTests(unittest.TestCase):
    def test_main_and_capital_notebooks_hide_removed_tabs(self) -> None:
        notebook_source = inspect.getsource(kg.KlineGui._build_notebook_widgets)
        capital_source = inspect.getsource(kg.KlineGui._build_capital_tab)
        opt_results_source = inspect.getsource(kg.KlineGui._build_opt_results_tab)
        opt_max_source = inspect.getsource(kg.KlineGui._build_opt_max_tab)
        recent_source = inspect.getsource(kg.KlineGui._build_recent_entries_tab)

        self.assertNotIn('text="當日交易"', notebook_source)
        self.assertNotIn("_build_day_trade_tab(self.day_trade_tab)", notebook_source)
        self.assertNotIn('text="手動下單"', capital_source)
        self.assertIn('text="市價進出場"', capital_source)
        self.assertIn('text="流程LOG"', capital_source)
        self.assertIn("_build_capital_flow_log_tab(self.capital_flow_log_tab)", capital_source)
        self.assertNotIn('text="傳送至當日交易"', opt_results_source)
        self.assertNotIn("opt_max_send_day_trade_button", opt_max_source)
        self.assertNotIn('label="傳送至當日交易"', recent_source)

    def test_capital_flow_log_ui_and_market_order_flow_hooks_exist(self) -> None:
        flow_source = inspect.getsource(kg.KlineGui._build_capital_flow_log_tab)
        market_entry_source = inspect.getsource(kg.KlineGui.send_capital_market_entry_order)
        market_exit_source = inspect.getsource(kg.KlineGui.send_capital_market_exit_order)
        market_poll_source = inspect.getsource(kg.KlineGui.poll_capital_market_order_job)

        self.assertIn("capital_flow_log_filter_var", flow_source)
        self.assertIn("capital_flow_log_tree", flow_source)
        self.assertIn("複製成文字", flow_source)
        self.assertIn('"BUTTON_CLICKED"', market_entry_source)
        self.assertIn('"QUEUED"', market_entry_source)
        self.assertIn('"PREFLIGHT_START"', inspect.getsource(kg.KlineGui._preflight_and_send_capital_market_exit))
        self.assertIn('"POSITION_RESULT"', inspect.getsource(kg.KlineGui._preflight_and_send_capital_market_exit))
        self.assertIn('"CONFIRM_ACCEPTED"', market_exit_source)
        self.assertIn('"GUI_DONE"', market_poll_source)

    def test_record_capital_flow_event_writes_request_row(self) -> None:
        request = kg.ctm.CapitalOrderRequest(
            login_id="LOGIN",
            account_type="OF",
            full_account="OF000001",
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            side="sell",
            qty=1,
            price_type=kg.ctm.PRICE_TYPE_MKT,
            new_close="close",
        )
        gui = SimpleNamespace(capital_log=mock.Mock())

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(kg, "BASE_DIR", Path(tmp)):
            kg.KlineGui.record_capital_flow_event(
                gui,
                "market_exit",
                "GUI_DONE",
                request=request,
                status="ok",
                flow_id="flow-test",
                request_id=7,
                return_code=0,
                message="OK",
            )
            df = kg.ctm.load_capital_flow_events(Path(tmp))

        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["source"], "market_exit")
        self.assertEqual(df.iloc[0]["stage"], "GUI_DONE")
        self.assertEqual(df.iloc[0]["account"], kg.ctm.mask_capital_identifier("OF000001"))
        self.assertEqual(str(df.iloc[0]["request_id"]), "7")

    def test_build_capital_market_entry_request_uses_mkt_new(self) -> None:
        product = kg.ctm.CapitalProductConfig(
            product="NAS",
            capital_symbol="NQ",
            settle_ym="202609",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            exchange_no="CME",
        )
        account = kg.ctm.CapitalAccount(login_id="LOGIN", account_type="OF", full_account="OF000001")
        gui = SimpleNamespace(
            capital_market_entry_product_var=FakeVar("NAS"),
            capital_market_entry_market_var=FakeVar(kg.ctm.MARKET_OVERSEA_FUTURE),
            capital_market_entry_symbol_var=FakeVar("NQ"),
            capital_market_entry_exchange_var=FakeVar("CME"),
            capital_market_entry_settle_ym_var=FakeVar("202609"),
            capital_market_entry_side_var=FakeVar("Buy"),
            capital_market_entry_qty_var=FakeVar("2"),
            capital_market_entry_day_trade_var=FakeVar(True),
            capital_market_entry_reserved_var=FakeVar(False),
            capital_product_by_name=mock.Mock(return_value=product),
            selected_capital_account_for_market_entry=mock.Mock(return_value=account),
        )

        request = kg.KlineGui.build_capital_market_entry_request(gui)

        self.assertIsNotNone(request)
        self.assertEqual(request.price_type, kg.ctm.PRICE_TYPE_MKT)
        self.assertEqual(request.new_close, "new")
        self.assertEqual(request.side, "buy")
        self.assertEqual(request.qty, 2)
        self.assertEqual(request.capital_symbol, "NQ")

    def test_build_capital_market_exit_request_maps_position_to_close_side(self) -> None:
        product = kg.ctm.CapitalProductConfig(
            product="MNQ",
            capital_symbol="MNQ",
            settle_ym="202609",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            exchange_no="CME",
        )
        account = kg.ctm.CapitalAccount(login_id="LOGIN", account_type="OF", full_account="OF000001")
        gui = SimpleNamespace(
            capital_market_exit_product_var=FakeVar("MNQ"),
            capital_market_exit_market_var=FakeVar(kg.ctm.MARKET_OVERSEA_FUTURE),
            capital_market_exit_symbol_var=FakeVar("MNQ"),
            capital_market_exit_exchange_var=FakeVar("CME"),
            capital_market_exit_settle_ym_var=FakeVar("202609"),
            capital_market_exit_position_var=FakeVar("Long"),
            capital_market_exit_qty_var=FakeVar("3"),
            capital_market_exit_day_trade_var=FakeVar(False),
            capital_market_exit_reserved_var=FakeVar(False),
            capital_product_by_name=mock.Mock(return_value=product),
            selected_capital_account_for_market_exit=mock.Mock(return_value=account),
        )

        request = kg.KlineGui.build_capital_market_exit_request(gui)

        self.assertIsNotNone(request)
        self.assertEqual(request.price_type, kg.ctm.PRICE_TYPE_MKT)
        self.assertEqual(request.new_close, "close")
        self.assertEqual(request.side, "sell")
        self.assertEqual(request.qty, 3)

    def test_market_exit_preflight_blocks_when_no_matching_position(self) -> None:
        account = kg.ctm.CapitalAccount(login_id="LOGIN", account_type="OF", full_account="OF000001")
        request = kg.ctm.CapitalOrderRequest(
            login_id="LOGIN",
            account_type="OF",
            full_account=account.full_account,
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            side="sell",
            qty=1,
            price_type=kg.ctm.PRICE_TYPE_MKT,
            new_close="close",
        )
        session = SimpleNamespace(
            accounts=[account],
            query_positions_and_active_orders=mock.Mock(
                return_value=kg.ctm.CapitalAccountSnapshotResult(ok=True, positions=[])
            ),
            send_future_order=mock.Mock(),
        )

        result = kg.KlineGui._preflight_and_send_capital_market_exit(
            session,
            request,
            kg.ctm.SIDE_LONG,
        )

        self.assertEqual(result["status"], "no_position")
        session.query_positions_and_active_orders.assert_called_once_with(accounts=[account])
        session.send_future_order.assert_not_called()

    def test_market_exit_preflight_sends_when_position_is_available(self) -> None:
        account = kg.ctm.CapitalAccount(login_id="LOGIN", account_type="OF", full_account="OF000001")
        request = kg.ctm.CapitalOrderRequest(
            login_id="LOGIN",
            account_type="OF",
            full_account=account.full_account,
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            side="sell",
            qty=1,
            price_type=kg.ctm.PRICE_TYPE_MKT,
            new_close="close",
        )
        row = kg.ctm.CapitalPositionRow(
            account_type="OF",
            account=kg.ctm.mask_capital_identifier(account.full_account),
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            product="MNQ",
            settle_ym="202609",
            side=kg.ctm.SIDE_LONG,
            qty="2",
        )
        order_result = kg.ctm.CapitalOrderResult(ok=True, code=0, message="OK", request=request)
        session = SimpleNamespace(
            accounts=[account],
            query_positions_and_active_orders=mock.Mock(
                return_value=kg.ctm.CapitalAccountSnapshotResult(ok=True, positions=[row])
            ),
            send_future_order=mock.Mock(return_value=order_result),
        )

        result = kg.KlineGui._preflight_and_send_capital_market_exit(
            session,
            request,
            kg.ctm.SIDE_LONG,
        )

        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["available_qty"], 2)
        session.send_future_order.assert_called_once_with(request)


class BoxIntervalH1SourceTests(unittest.TestCase):
    def test_box_interval_backtest_summary_shows_average_pnl_and_win_rate(self) -> None:
        gui = SimpleNamespace(box_interval_backtest_summary_var=FakeVar())
        summary = pd.DataFrame(
            [
                {
                    "strategy": "false_break_inside",
                    "trade_count": 139,
                    "total_pnl": 250.0,
                    "average_pnl": 1.8,
                    "win_rate_pct": 52.52,
                }
            ]
        )
        kg.KlineGui._set_box_interval_backtest_summary(gui, summary)
        self.assertEqual(
            gui.box_interval_backtest_summary_var.get(),
            "假突破回箱內: 139 筆, 損益 250.00, 平均損益 1.80, 勝率 52.52%",
        )

    def test_box_interval_backtest_summary_keeps_multiple_strategies_on_one_line(self) -> None:
        gui = SimpleNamespace(box_interval_backtest_summary_var=FakeVar())
        summary = pd.DataFrame(
            [
                {
                    "strategy": "false_break_inside",
                    "trade_count": 2,
                    "total_pnl": 1234.5,
                    "average_pnl": 617.25,
                    "win_rate_pct": 50.0,
                },
                {
                    "strategy": "outside_return",
                    "trade_count": 4,
                    "total_pnl": -20.0,
                    "average_pnl": -5.0,
                    "win_rate_pct": 25.0,
                },
            ]
        )
        kg.KlineGui._set_box_interval_backtest_summary(gui, summary)
        text = gui.box_interval_backtest_summary_var.get()
        self.assertEqual(text.count(" | "), 1)
        self.assertIn("損益 1,234.50, 平均損益 617.25, 勝率 50.00%", text)
        self.assertIn("箱外回箱: 4 筆, 損益 -20.00, 平均損益 -5.00, 勝率 25.00%", text)
        self.assertNotIn("\n", text)

    def test_box_interval_backtest_summary_formats_missing_values_as_zero(self) -> None:
        gui = SimpleNamespace(box_interval_backtest_summary_var=FakeVar())
        summary = pd.DataFrame(
            [
                {
                    "strategy": "false_break_inside",
                    "trade_count": 0,
                    "total_pnl": pd.NA,
                    "average_pnl": pd.NA,
                    "win_rate_pct": pd.NA,
                }
            ]
        )
        kg.KlineGui._set_box_interval_backtest_summary(gui, summary)
        self.assertEqual(
            gui.box_interval_backtest_summary_var.get(),
            "假突破回箱內: 0 筆, 損益 0.00, 平均損益 0.00, 勝率 0.00%",
        )

    def test_box_interval_builder_exposes_source_selector(self) -> None:
        wrapper_source = inspect.getsource(kg.KlineGui._build_box_interval_tab)
        source = inspect.getsource(kg.KlineGui._build_box_interval_single_tab)
        batch_source = inspect.getsource(kg.KlineGui._build_box_interval_batch_tab)
        self.assertIn('text="單品回測"', wrapper_source)
        self.assertIn('text="全部產品策略"', wrapper_source)
        self.assertIn('text="4HK RSI5/10"', wrapper_source)
        self.assertIn('text="長短週期 RSI"', wrapper_source)
        self.assertIn("_build_box_interval_single_tab", wrapper_source)
        self.assertIn("_build_box_interval_batch_tab", wrapper_source)
        self.assertIn("_build_h4_rsi_tab", wrapper_source)
        self.assertIn("_build_long_short_rsi_tab", wrapper_source)
        self.assertIn("_build_single_period_rsi_tab", wrapper_source)
        self.assertIn("單週期 RSI5/10", wrapper_source)
        self.assertIn("box_interval_h1_source_combo", source)
        self.assertIn("box_interval_period_combo", source)
        self.assertIn("BOX_INTERVAL_PERIOD_CHOICES", source)
        self.assertIn("on_box_interval_period_change", source)
        self.assertIn("BOX_INTERVAL_H1_SOURCE_CHOICES", source)
        self.assertIn("on_box_interval_h1_source_change", source)
        self.assertIn("box_interval_backtest_session_start_combo", source)
        self.assertIn("box_interval_backtest_session_end_combo", source)
        self.assertIn("box_interval_backtest_tp_mode_combo", source)
        self.assertIn("BOX_INTERVAL_TP_MODE_CHOICES", source)
        self.assertNotIn("box_interval_day_session_start_combo", source)
        self.assertNotIn("box_interval_night_session_start_combo", source)
        self.assertIn("box_interval_context_menu", source)
        self.assertIn('bind("<Button-3>"', source)
        self.assertIn("box_interval_backtest_context_menu", source)
        self.assertIn("on_box_interval_backtest_tree_right_click", source)
        self.assertIn("copy_box_interval_backtest_row_text", source)
        self.assertIn("box_interval_backtest_strategy_combo", source)
        self.assertIn("BOX_INTERVAL_BACKTEST_STRATEGY_CHOICES", source)
        self.assertIn("box_interval_backtest_strategy_var", source)
        self.assertNotIn("box_interval_backtest_false_break_reverse_var", source)
        self.assertNotIn("box_interval_backtest_breakout_retest_var", source)
        self.assertNotIn("box_interval_backtest_session_open_outside_retest_var", source)
        self.assertEqual(
            kg.BOX_INTERVAL_BACKTEST_STRATEGY_CHOICES,
            (
                "假突破回箱內",
                "假突破去箱外",
                "箱外回箱",
                "突破回測",
                "開盤箱外回踩",
                "假突破回箱（Legacy）",
                "假突破反向（Legacy）",
            ),
        )
        self.assertIn("顯示箱體", source)
        self.assertIn("box_interval_show_boxes_var", source)
        self.assertIn("顯示回測壓力支撐", source)
        self.assertIn("box_interval_show_backtest_levels_var", source)
        self.assertIn("box_interval_batch_tree", batch_source)
        self.assertIn("box_interval_batch_second_start_entry", batch_source)
        self.assertIn("box_interval_batch_second_end_entry", batch_source)
        self.assertIn("start_box_interval_batch_backtest", batch_source)
        self.assertIn("stop_box_interval_batch_backtest", batch_source)
        self.assertIn("save_box_interval_batch_results", batch_source)
        self.assertIn("load_box_interval_batch_results", batch_source)
        self.assertIn('text="儲存結果"', batch_source)
        self.assertIn('text="讀取結果"', batch_source)
        self.assertIn("bib.BATCH_RESULT_COLUMNS", batch_source)

    def test_h4_rsi_tab_exposes_chart_update_and_trade_details(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_h4_rsi_tab)

        self.assertIn("h4_rsi_product_combo", source)
        self.assertIn('text="載入 4HK"', source)
        self.assertIn('text="更新 4HK"', source)
        self.assertIn('text="執行 RSI 回測"', source)
        self.assertIn("h4_rsi_price_ax", source)
        self.assertIn("h4_rsi_indicator_ax", source)
        self.assertIn("h4_rsi_trade_tree", source)
        self.assertIn("on_h4_rsi_scroll", source)
        self.assertIn("copy_h4_rsi_trade_text", source)

    def test_h4_rsi_source_uses_h4k_product_alias(self) -> None:
        gui = SimpleNamespace(h4_rsi_product_var=FakeVar("SP"))

        actual_product, csv_path = kg.KlineGui.resolve_h4_rsi_source(gui)

        self.assertEqual(actual_product, "ES=F")
        self.assertEqual(csv_path, Path("data_S/H4K/ES=F.csv").resolve())

    def test_h4_rsi_update_drops_partial_last_bar(self) -> None:
        submitted_future = mock.Mock()
        executor = mock.Mock()
        executor.submit.return_value = submitted_future
        gui = SimpleNamespace(
            _closing=False,
            h4_rsi_future=None,
            h4_rsi_product_var=FakeVar("SP"),
            h4_rsi_request_id=0,
            h4_rsi_executor=executor,
            h4_rsi_status_var=FakeVar(""),
            box_interval_actual_symbol=mock.Mock(return_value="ES=F"),
            _set_h4_rsi_running=mock.Mock(),
            after=mock.Mock(),
        )

        kg.KlineGui.start_h4_rsi_update(gui)

        executor.submit.assert_called_once_with(
            kg.ku.update_4h_symbol,
            "ES=F",
            base_dir=kg.BASE_DIR,
            keep_partial_last_4h=False,
        )
        gui._set_h4_rsi_running.assert_called_once_with(True)
        self.assertEqual(gui.h4_rsi_request_id, 1)
        gui.after.assert_called_once()

    def test_h4_rsi_summary_and_cells_are_user_facing(self) -> None:
        gui = SimpleNamespace(h4_rsi_summary_var=FakeVar(""))
        kg.KlineGui._set_h4_rsi_summary(
            gui,
            {
                "trade_count": 2,
                "win_rate_pct": 50.0,
                "total_pnl": 12.5,
                "average_pnl": 6.25,
                "cumulative_return_pct": 3.5,
                "max_drawdown_pct": -1.25,
            },
        )

        self.assertIn("交易 2 筆", gui.h4_rsi_summary_var.get())
        self.assertIn("勝率 50.00%", gui.h4_rsi_summary_var.get())
        self.assertIn("最大回撤 -1.25%", gui.h4_rsi_summary_var.get())
        self.assertEqual(
            kg.KlineGui._format_h4_rsi_trade_cell("death_cross", "exit_reason"),
            "死亡交叉",
        )
        self.assertEqual(
            kg.KlineGui._format_h4_rsi_trade_cell(1.2345, "pnl_pct"),
            "1.23%",
        )

    def test_long_short_rsi_tab_exposes_chart_update_and_trade_details(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_long_short_rsi_tab)
        long_tab_source = inspect.getsource(kg.KlineGui._build_long_short_rsi_long_period_tab)
        load_source = inspect.getsource(kg.KlineGui.load_long_short_rsi_data)
        run_source = inspect.getsource(kg.KlineGui.run_long_short_rsi_backtest)
        short_chart_source = inspect.getsource(kg.KlineGui.redraw_long_short_rsi_chart)
        long_chart_source = inspect.getsource(kg.KlineGui.redraw_long_short_rsi_long_chart)

        self.assertIn("long_short_rsi_product_combo", source)
        self.assertIn("long_short_rsi_long_period_combo", source)
        self.assertIn("LONG_SHORT_RSI_LONG_PERIOD_CHOICES", source)
        self.assertIn("long_short_rsi_ma_window_entry", source)
        self.assertIn("long_short_rsi_fast_period_entry", source)
        self.assertIn("long_short_rsi_slow_period_entry", source)
        self.assertIn("long_short_rsi_take_profit_pct_entry", source)
        self.assertIn('text="TP %"', source)
        self.assertIn('text="載入資料"', source)
        self.assertIn('text="更新 DK+長週期"', source)
        self.assertIn('text="執行 RSI 回測"', source)
        self.assertIn("long_short_rsi_notebook", source)
        self.assertIn("long_short_rsi_short_tab", source)
        self.assertIn("long_short_rsi_long_tab", source)
        self.assertIn("long_short_rsi_trades_tab", source)
        self.assertIn("短週期（日線）", source)
        self.assertIn("長週期（週/月）", source)
        self.assertIn("交易明細", source)
        self.assertIn("long_short_rsi_price_ax", source)
        self.assertIn("long_short_rsi_indicator_ax", source)
        self.assertIn("long_short_rsi_daily_tree", inspect.getsource(kg.KlineGui._build_long_short_rsi_daily_data_table))
        self.assertIn("long_short_rsi_long_tree", long_tab_source)
        self.assertIn("long_short_rsi_long_price_ax", long_tab_source)
        self.assertIn("long_short_rsi_long_indicator_ax", long_tab_source)
        self.assertIn("long_short_rsi_long_canvas", long_tab_source)
        self.assertIn("long_short_rsi_trade_tree", source)
        self.assertIn("on_long_short_rsi_scroll", source)
        self.assertIn("copy_long_short_rsi_trade_text", source)
        self.assertIn("short_rsi_fast_period=short_rsi_fast_period", load_source)
        self.assertIn("short_rsi_slow_period=short_rsi_slow_period", load_source)
        self.assertIn("take_profit_pct=take_profit_pct", load_source)
        self.assertIn("short_rsi_fast_period=short_rsi_fast_period", run_source)
        self.assertIn("short_rsi_slow_period=short_rsi_slow_period", run_source)
        self.assertIn("take_profit_pct=take_profit_pct", run_source)
        self.assertIn("label=fast_label", short_chart_source)
        self.assertIn("label=slow_label", short_chart_source)
        self.assertIn('label="RSI5"', long_chart_source)
        self.assertIn('label="RSI10"', long_chart_source)

    def test_long_short_rsi_sources_use_daily_and_selected_long_period_aliases(self) -> None:
        gui = SimpleNamespace(
            long_short_rsi_product_var=FakeVar("SP"),
            long_short_rsi_long_period_var=FakeVar("週線"),
        )

        actual_daily, daily_csv, actual_long, long_csv = kg.KlineGui.resolve_long_short_rsi_sources(gui)

        self.assertEqual(actual_daily, "ES=F")
        self.assertEqual(daily_csv, Path("data_S/DK/ES=F.csv").resolve())
        self.assertEqual(actual_long, "ES=F")
        self.assertEqual(long_csv, Path("data_S/WK/ES=F.csv").resolve())

        gui.long_short_rsi_long_period_var.set("月線")
        _actual_daily, _daily_csv, actual_long, long_csv = kg.KlineGui.resolve_long_short_rsi_sources(gui)
        self.assertEqual(actual_long, "ES=F")
        self.assertEqual(long_csv, Path("data_S/MK/ES=F.csv").resolve())

    def test_long_short_rsi_update_resamples_selected_long_period(self) -> None:
        root = Path("tmp-base").resolve()
        with mock.patch.object(kg.ku, "update_daily_symbol", return_value={"status": "updated"}) as daily_update:
            with mock.patch.object(kg.ku, "resample_weekly", return_value="weekly") as weekly:
                with mock.patch.object(kg.ku, "resample_monthly", return_value="monthly") as monthly:
                    result = kg.KlineGui.update_long_short_rsi_symbol("ES=F", "MK", base_dir=root)

        daily_update.assert_called_once_with("ES=F", base_dir=root)
        weekly.assert_not_called()
        monthly.assert_called_once_with("ES=F", base_dir=root)
        self.assertEqual(result["long_period"], "MK")
        self.assertEqual(result["long"], "monthly")

    def test_long_short_rsi_start_update_submits_daily_and_long_worker(self) -> None:
        submitted_future = mock.Mock()
        executor = mock.Mock()
        executor.submit.return_value = submitted_future
        gui = SimpleNamespace(
            _closing=False,
            long_short_rsi_future=None,
            long_short_rsi_product_var=FakeVar("SP"),
            long_short_rsi_long_period_var=FakeVar("月線"),
            long_short_rsi_request_id=0,
            long_short_rsi_executor=executor,
            long_short_rsi_status_var=FakeVar(""),
            box_interval_actual_symbol=mock.Mock(return_value="ES=F"),
            _set_long_short_rsi_running=mock.Mock(),
            after=mock.Mock(),
        )

        kg.KlineGui.start_long_short_rsi_update(gui)

        executor.submit.assert_called_once_with(
            kg.KlineGui.update_long_short_rsi_symbol,
            "ES=F",
            "MK",
            base_dir=kg.BASE_DIR,
        )
        gui._set_long_short_rsi_running.assert_called_once_with(True)
        self.assertEqual(gui.long_short_rsi_request_id, 1)
        gui.after.assert_called_once()

    def test_long_short_rsi_summary_and_cells_are_user_facing(self) -> None:
        gui = SimpleNamespace(long_short_rsi_summary_var=FakeVar(""))
        kg.KlineGui._set_long_short_rsi_summary(
            gui,
            {
                "trade_count": 2,
                "long_count": 1,
                "short_count": 1,
                "win_rate_pct": 50.0,
                "total_pnl": 12.5,
                "average_pnl": 6.25,
                "cumulative_return_pct": 3.5,
                "max_drawdown_pct": -1.25,
                "long_win_rate_pct": 100.0,
                "long_total_pnl": 10.0,
                "long_cumulative_return_pct": 2.0,
                "long_max_drawdown_pct": 0.0,
                "short_win_rate_pct": 0.0,
                "short_total_pnl": 2.5,
                "short_cumulative_return_pct": 1.5,
                "short_max_drawdown_pct": -1.25,
            },
        )

        self.assertIn("交易 2 筆", gui.long_short_rsi_summary_var.get())
        self.assertIn("多 1 / 空 1", gui.long_short_rsi_summary_var.get())
        self.assertIn("勝率 50.00%", gui.long_short_rsi_summary_var.get())
        self.assertIn("最大回撤 -1.25%", gui.long_short_rsi_summary_var.get())
        self.assertIn("多單 1 筆", gui.long_short_rsi_summary_var.get())
        self.assertIn("空單 1 筆", gui.long_short_rsi_summary_var.get())
        self.assertIn("複利 +2.00%", gui.long_short_rsi_summary_var.get())
        self.assertEqual(
            kg.KlineGui._format_long_short_rsi_trade_cell("long", "side"),
            "多",
        )
        self.assertEqual(
            kg.KlineGui._format_long_short_rsi_trade_cell("rsi_cross", "exit_reason"),
            "RSI 反向交叉",
        )
        self.assertEqual(
            kg.KlineGui._format_long_short_rsi_trade_cell("take_profit", "exit_reason"),
            "停利",
        )
        self.assertEqual(
            kg.KlineGui._format_long_short_rsi_trade_cell(1.2345, "pnl_pct"),
            "1.23%",
        )
        self.assertEqual(kg.KlineGui._format_long_short_rsi_data_cell(True, "long_allowed"), "Y")
        self.assertEqual(kg.KlineGui._format_long_short_rsi_data_cell(False, "short_allowed"), "")

    def test_long_short_rsi_short_rsi_periods_and_dynamic_headings(self) -> None:
        daily_tree = FakeTree()
        trade_tree = FakeTree()
        gui = SimpleNamespace(
            long_short_rsi_fast_period_var=FakeVar("3"),
            long_short_rsi_slow_period_var=FakeVar("8"),
            long_short_rsi_daily_tree=daily_tree,
            long_short_rsi_trade_tree=trade_tree,
        )
        gui.long_short_rsi_short_rsi_periods = MethodType(
            kg.KlineGui.long_short_rsi_short_rsi_periods,
            gui,
        )
        gui._long_short_rsi_short_rsi_labels = MethodType(
            kg.KlineGui._long_short_rsi_short_rsi_labels,
            gui,
        )

        self.assertEqual(kg.KlineGui.long_short_rsi_short_rsi_periods(gui), (3, 8))
        kg.KlineGui._update_long_short_rsi_short_rsi_headings(gui)

        self.assertEqual(daily_tree.headings["Rsi5"], "RSI3")
        self.assertEqual(daily_tree.headings["Rsi10"], "RSI8")
        self.assertEqual(trade_tree.headings["entry_rsi5"], "進場 RSI3")
        self.assertEqual(trade_tree.headings["exit_rsi10"], "出場 RSI8")

        gui.long_short_rsi_fast_period_var.set("8")
        gui.long_short_rsi_slow_period_var.set("3")
        with self.assertRaises(ValueError):
            kg.KlineGui.long_short_rsi_short_rsi_periods(gui)

    def test_long_short_rsi_take_profit_label_and_running_state(self) -> None:
        tp_entry = FakeButton()
        gui = SimpleNamespace(
            long_short_rsi_take_profit_pct_var=FakeVar("5"),
            long_short_rsi_take_profit_pct_entry=tp_entry,
        )
        gui.long_short_rsi_take_profit_pct = MethodType(
            kg.KlineGui.long_short_rsi_take_profit_pct,
            gui,
        )

        self.assertEqual(kg.KlineGui.long_short_rsi_take_profit_pct(gui), 5.0)
        self.assertEqual(kg.KlineGui._long_short_rsi_take_profit_label(gui), "TP5%")

        gui.long_short_rsi_take_profit_pct_var.set("0")
        self.assertEqual(kg.KlineGui._long_short_rsi_take_profit_label(gui), "TP停用")

        gui.long_short_rsi_take_profit_pct_var.set("-1")
        with self.assertRaises(ValueError):
            kg.KlineGui.long_short_rsi_take_profit_pct(gui)

        kg.KlineGui._set_long_short_rsi_running(gui, True)
        self.assertEqual(tp_entry.state, kg.tk.DISABLED)
        kg.KlineGui._set_long_short_rsi_running(gui, False)
        self.assertEqual(tp_entry.state, kg.tk.NORMAL)

    def test_long_short_rsi_populates_daily_and_long_data_tables(self) -> None:
        daily_tree = FakeTree()
        long_tree = FakeTree()
        gui = SimpleNamespace(
            long_short_rsi_daily_tree=daily_tree,
            long_short_rsi_long_tree=long_tree,
            long_short_rsi_bars_df=pd.DataFrame(
                [
                    {
                        "Date": pd.Timestamp("2026-01-02"),
                        "Open": 100.0,
                        "High": 102.0,
                        "Low": 99.0,
                        "Close": 101.0,
                        "Volume": 1000,
                        "Rsi5": 55.5,
                        "Rsi10": 50.0,
                        "golden_cross": True,
                        "death_cross": False,
                        "trend_date": pd.Timestamp("2026-01-01"),
                        "trend_close": 12.0,
                        "trend_ma": 11.0,
                        "long_allowed": True,
                        "short_allowed": False,
                    }
                ]
            ),
            long_short_rsi_long_bars_df=pd.DataFrame(
                [
                    {
                        "Date": pd.Timestamp("2026-01-01"),
                        "Open": 10.0,
                        "High": 12.0,
                        "Low": 9.0,
                        "Close": 11.0,
                        "Volume": 2000,
                        "trend_ma": 10.5,
                        "Rsi5": 60.0,
                        "Rsi10": 52.0,
                        "golden_cross": False,
                        "death_cross": True,
                        "long_allowed": True,
                        "short_allowed": False,
                    }
                ]
            ),
            _format_long_short_rsi_data_cell=kg.KlineGui._format_long_short_rsi_data_cell,
        )
        gui._populate_long_short_rsi_data_tree = MethodType(
            kg.KlineGui._populate_long_short_rsi_data_tree,
            gui,
        )

        kg.KlineGui._populate_long_short_rsi_daily_tree(gui)
        kg.KlineGui._populate_long_short_rsi_long_tree(gui)

        self.assertEqual(len(daily_tree.inserted), 1)
        self.assertEqual(daily_tree.inserted[0][1][0], "2026-01-02")
        self.assertEqual(daily_tree.inserted[0][1][8], "Y")
        self.assertEqual(daily_tree.inserted[0][1][13], "Y")
        self.assertEqual(len(long_tree.inserted), 1)
        self.assertEqual(long_tree.inserted[0][1][0], "2026-01-01")
        self.assertEqual(long_tree.inserted[0][1][6], "10.50")
        self.assertEqual(long_tree.inserted[0][1][10], "Y")

    def test_long_short_rsi_trade_selection_redraws_and_positions_both_charts(self) -> None:
        tree = FakeTree()
        tree.selection_set("0")
        gui = SimpleNamespace(
            long_short_rsi_trade_tree=tree,
            long_short_rsi_trades_df=pd.DataFrame(
                [
                    {
                        "entry_signal_time": pd.Timestamp("2026-01-02"),
                        "entry_date": pd.Timestamp("2026-01-03"),
                        "exit_date": pd.Timestamp("2026-01-06"),
                    }
                ]
            ),
            long_short_rsi_bars_df=pd.DataFrame({"Date": pd.date_range("2026-01-01", periods=8, freq="D")}),
            long_short_rsi_long_bars_df=pd.DataFrame(
                {"Date": pd.to_datetime(["2026-01-01", "2026-01-08"])}
            ),
            redraw_long_short_rsi_chart=mock.Mock(),
            redraw_long_short_rsi_long_chart=mock.Mock(),
            _set_long_short_rsi_x_limits=mock.Mock(),
            _set_long_short_rsi_long_x_limits=mock.Mock(),
            _long_short_rsi_period_x_for_timestamp=kg.KlineGui._long_short_rsi_period_x_for_timestamp,
        )
        gui._selected_long_short_rsi_trade_index = MethodType(
            kg.KlineGui._selected_long_short_rsi_trade_index,
            gui,
        )

        kg.KlineGui.on_long_short_rsi_trade_select(gui)

        gui.redraw_long_short_rsi_chart.assert_called_once()
        gui.redraw_long_short_rsi_long_chart.assert_called_once()
        gui._set_long_short_rsi_x_limits.assert_called_once()
        gui._set_long_short_rsi_long_x_limits.assert_called_once()

    def test_single_period_rsi_tab_exposes_chart_update_and_trade_details(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_single_period_rsi_tab)
        load_source = inspect.getsource(kg.KlineGui.load_single_period_rsi_data)
        run_source = inspect.getsource(kg.KlineGui.run_single_period_rsi_backtest)
        chart_source = inspect.getsource(kg.KlineGui.redraw_single_period_rsi_chart)

        self.assertIn("single_period_rsi_product_combo", source)
        self.assertIn("single_period_rsi_period_combo", source)
        self.assertIn("SINGLE_PERIOD_RSI_PERIOD_CHOICES", source)
        self.assertIn("single_period_rsi_take_profit_pct_entry", source)
        self.assertIn('text="TP %"', source)
        self.assertIn('text="載入資料"', source)
        self.assertIn('text="更新週期資料"', source)
        self.assertIn('text="執行 RSI 回測"', source)
        self.assertIn("single_period_rsi_price_ax", source)
        self.assertIn("single_period_rsi_indicator_ax", source)
        self.assertIn("single_period_rsi_canvas", source)
        self.assertIn("single_period_rsi_trade_tree", source)
        self.assertIn("on_single_period_rsi_scroll", source)
        self.assertIn("copy_single_period_rsi_trade_text", source)
        self.assertIn("take_profit_pct=take_profit_pct", load_source)
        self.assertIn("take_profit_pct=take_profit_pct", run_source)
        self.assertIn("single_period_rsi_bars_df = result.bars.copy()", run_source)
        self.assertIn("single_period_rsi_trades_df = result.trades.copy()", run_source)
        self.assertIn("single_period_rsi_summary = dict(result.summary)", run_source)
        self.assertIn('label="RSI5"', chart_source)
        self.assertIn('label="RSI10"', chart_source)

    def test_single_period_rsi_sources_use_selected_period_alias(self) -> None:
        gui = SimpleNamespace(
            single_period_rsi_product_var=FakeVar("SP"),
            single_period_rsi_period_var=FakeVar("DK"),
        )

        actual, csv_path = kg.KlineGui.resolve_single_period_rsi_source(gui)
        self.assertEqual(actual, "ES=F")
        self.assertEqual(csv_path, Path("data_S/DK/ES=F.csv").resolve())

        for label, folder in (("4HK", "H4K"), ("WK", "WK"), ("MK", "MK")):
            with self.subTest(label=label):
                gui.single_period_rsi_period_var.set(label)
                actual, csv_path = kg.KlineGui.resolve_single_period_rsi_source(gui)
                self.assertEqual(actual, "ES=F")
                self.assertEqual(csv_path, Path(f"data_S/{folder}/ES=F.csv").resolve())

    def test_single_period_rsi_update_uses_period_specific_flow(self) -> None:
        root = Path("tmp-base").resolve()

        with mock.patch.object(kg.ku, "update_daily_symbol", return_value="daily") as daily_update:
            with mock.patch.object(kg.ku, "update_4h_symbol", return_value="h4") as h4_update:
                with mock.patch.object(kg.ku, "resample_weekly", return_value="weekly") as weekly:
                    with mock.patch.object(kg.ku, "resample_monthly", return_value="monthly") as monthly:
                        result = kg.KlineGui.update_single_period_rsi_symbol("ES=F", "DK", base_dir=root)
                        self.assertEqual(result, {"period": "DK", "source": "daily"})
                        daily_update.assert_called_once_with("ES=F", base_dir=root)
                        h4_update.assert_not_called()
                        weekly.assert_not_called()
                        monthly.assert_not_called()

        with mock.patch.object(kg.ku, "update_daily_symbol", return_value="daily") as daily_update:
            with mock.patch.object(kg.ku, "update_4h_symbol", return_value="h4") as h4_update:
                with mock.patch.object(kg.ku, "resample_weekly", return_value="weekly") as weekly:
                    with mock.patch.object(kg.ku, "resample_monthly", return_value="monthly") as monthly:
                        result = kg.KlineGui.update_single_period_rsi_symbol("ES=F", "4HK", base_dir=root)
                        self.assertEqual(result, {"period": "H4K", "source": "h4"})
                        daily_update.assert_not_called()
                        h4_update.assert_called_once_with(
                            "ES=F",
                            base_dir=root,
                            keep_partial_last_4h=False,
                        )
                        weekly.assert_not_called()
                        monthly.assert_not_called()

        with mock.patch.object(kg.ku, "update_daily_symbol", return_value="daily") as daily_update:
            with mock.patch.object(kg.ku, "update_4h_symbol", return_value="h4") as h4_update:
                with mock.patch.object(kg.ku, "resample_weekly", return_value="weekly") as weekly:
                    with mock.patch.object(kg.ku, "resample_monthly", return_value="monthly") as monthly:
                        result = kg.KlineGui.update_single_period_rsi_symbol("ES=F", "WK", base_dir=root)
                        self.assertEqual(result, {"period": "WK", "daily": "daily", "source": "weekly"})
                        daily_update.assert_called_once_with("ES=F", base_dir=root)
                        h4_update.assert_not_called()
                        weekly.assert_called_once_with("ES=F", base_dir=root)
                        monthly.assert_not_called()

        with mock.patch.object(kg.ku, "update_daily_symbol", return_value="daily") as daily_update:
            with mock.patch.object(kg.ku, "update_4h_symbol", return_value="h4") as h4_update:
                with mock.patch.object(kg.ku, "resample_weekly", return_value="weekly") as weekly:
                    with mock.patch.object(kg.ku, "resample_monthly", return_value="monthly") as monthly:
                        result = kg.KlineGui.update_single_period_rsi_symbol("ES=F", "MK", base_dir=root)
                        self.assertEqual(result, {"period": "MK", "daily": "daily", "source": "monthly"})
                        daily_update.assert_called_once_with("ES=F", base_dir=root)
                        h4_update.assert_not_called()
                        weekly.assert_not_called()
                        monthly.assert_called_once_with("ES=F", base_dir=root)

    def test_single_period_rsi_start_update_submits_selected_period_worker(self) -> None:
        submitted_future = mock.Mock()
        executor = mock.Mock()
        executor.submit.return_value = submitted_future
        gui = SimpleNamespace(
            _closing=False,
            single_period_rsi_future=None,
            single_period_rsi_product_var=FakeVar("SP"),
            single_period_rsi_period_var=FakeVar("4HK"),
            single_period_rsi_request_id=0,
            single_period_rsi_executor=executor,
            single_period_rsi_status_var=FakeVar(""),
            box_interval_actual_symbol=mock.Mock(return_value="ES=F"),
            _set_single_period_rsi_running=mock.Mock(),
            after=mock.Mock(),
        )

        kg.KlineGui.start_single_period_rsi_update(gui)

        executor.submit.assert_called_once_with(
            kg.KlineGui.update_single_period_rsi_symbol,
            "ES=F",
            "H4K",
            base_dir=kg.BASE_DIR,
        )
        gui._set_single_period_rsi_running.assert_called_once_with(True)
        self.assertEqual(gui.single_period_rsi_request_id, 1)
        gui.after.assert_called_once()

    def test_single_period_rsi_summary_and_cells_are_user_facing(self) -> None:
        gui = SimpleNamespace(single_period_rsi_summary_var=FakeVar(""))
        kg.KlineGui._set_single_period_rsi_summary(
            gui,
            {
                "trade_count": 2,
                "long_count": 1,
                "short_count": 1,
                "win_rate_pct": 50.0,
                "total_pnl": 12.5,
                "average_pnl": 6.25,
                "cumulative_return_pct": 3.5,
                "max_drawdown_pct": -1.25,
                "long_win_rate_pct": 100.0,
                "long_total_pnl": 10.0,
                "long_cumulative_return_pct": 2.0,
                "long_max_drawdown_pct": 0.0,
                "short_win_rate_pct": 0.0,
                "short_total_pnl": 2.5,
                "short_cumulative_return_pct": 1.5,
                "short_max_drawdown_pct": -1.25,
            },
        )

        self.assertIn("交易 2 筆", gui.single_period_rsi_summary_var.get())
        self.assertIn("多 1 / 空 1", gui.single_period_rsi_summary_var.get())
        self.assertIn("勝率 50.00%", gui.single_period_rsi_summary_var.get())
        self.assertIn("多單 1 筆", gui.single_period_rsi_summary_var.get())
        self.assertIn("空單 1 筆", gui.single_period_rsi_summary_var.get())
        self.assertIn("複利 +2.00%", gui.single_period_rsi_summary_var.get())
        self.assertEqual(
            kg.KlineGui._format_single_period_rsi_trade_cell("long", "side"),
            "多",
        )
        self.assertEqual(
            kg.KlineGui._format_single_period_rsi_trade_cell("rsi_cross", "exit_reason"),
            "RSI 反向交叉",
        )
        self.assertEqual(
            kg.KlineGui._format_single_period_rsi_trade_cell("take_profit", "exit_reason"),
            "停利",
        )
        self.assertEqual(
            kg.KlineGui._format_single_period_rsi_trade_cell(1.2345, "pnl_pct"),
            "1.23%",
        )

    def test_single_period_rsi_take_profit_label_and_running_state(self) -> None:
        tp_entry = FakeButton()
        period_combo = FakeButton()
        start_entry = FakeButton()
        end_entry = FakeButton()
        gui = SimpleNamespace(
            single_period_rsi_take_profit_pct_var=FakeVar("5"),
            single_period_rsi_take_profit_pct_entry=tp_entry,
            single_period_rsi_period_combo=period_combo,
            single_period_rsi_start_entry=start_entry,
            single_period_rsi_end_entry=end_entry,
        )
        gui.single_period_rsi_take_profit_pct = MethodType(
            kg.KlineGui.single_period_rsi_take_profit_pct,
            gui,
        )

        self.assertEqual(kg.KlineGui.single_period_rsi_take_profit_pct(gui), 5.0)
        self.assertEqual(kg.KlineGui._single_period_rsi_take_profit_label(gui), "TP5%")

        gui.single_period_rsi_take_profit_pct_var.set("0")
        self.assertEqual(kg.KlineGui._single_period_rsi_take_profit_label(gui), "TP停用")

        gui.single_period_rsi_take_profit_pct_var.set("-1")
        with self.assertRaises(ValueError):
            kg.KlineGui.single_period_rsi_take_profit_pct(gui)

        kg.KlineGui._set_single_period_rsi_running(gui, True)
        self.assertEqual(tp_entry.state, kg.tk.DISABLED)
        self.assertEqual(period_combo.state, kg.tk.DISABLED)
        self.assertEqual(start_entry.state, kg.tk.DISABLED)
        self.assertEqual(end_entry.state, kg.tk.DISABLED)
        kg.KlineGui._set_single_period_rsi_running(gui, False)
        self.assertEqual(tp_entry.state, kg.tk.NORMAL)
        self.assertEqual(period_combo.state, "readonly")

    def test_single_period_rsi_populates_trade_tree_and_copy_uses_headings(self) -> None:
        tree = FakeTree()
        tree.heading("side", text="方向")
        tree.heading("exit_reason", text="出場原因")
        gui = SimpleNamespace(
            single_period_rsi_trade_tree=tree,
            single_period_rsi_context_row_id="0",
            single_period_rsi_status_var=FakeVar(""),
            single_period_rsi_trades_df=pd.DataFrame(
                [
                    {
                        "side": "long",
                        "entry_signal_time": pd.Timestamp("2026-01-02"),
                        "entry_date": pd.Timestamp("2026-01-03"),
                        "entry_price": 100.0,
                        "entry_rsi5": 60.0,
                        "entry_rsi10": 50.0,
                        "exit_signal_time": pd.Timestamp("2026-01-04"),
                        "exit_date": pd.Timestamp("2026-01-05"),
                        "exit_price": 105.0,
                        "exit_rsi5": 45.0,
                        "exit_rsi10": 50.0,
                        "exit_reason": "take_profit",
                        "holding_bars": 2,
                        "pnl": 5.0,
                        "pnl_pct": 5.0,
                    }
                ]
            ),
            clipboard_clear=mock.Mock(),
            clipboard_append=mock.Mock(),
        )
        gui._selected_single_period_rsi_trade_row_id = MethodType(
            kg.KlineGui._selected_single_period_rsi_trade_row_id,
            gui,
        )
        gui._format_single_period_rsi_trade_cell = kg.KlineGui._format_single_period_rsi_trade_cell

        kg.KlineGui._populate_single_period_rsi_trade_tree(gui)
        self.assertEqual(len(tree.inserted), 1)
        self.assertEqual(tree.inserted[0][1][0], "多")
        self.assertEqual(tree.inserted[0][1][11], "停利")

        result = kg.KlineGui.copy_single_period_rsi_trade_text(gui)

        self.assertEqual(result, "break")
        gui.clipboard_clear.assert_called_once()
        copied = gui.clipboard_append.call_args.args[0]
        self.assertIn("方向: 多", copied)
        self.assertIn("出場原因: 停利", copied)
        self.assertIn("已複製單週期 RSI 交易第 1 筆", gui.single_period_rsi_status_var.get())

    def test_single_period_rsi_trade_selection_redraws_and_positions_chart(self) -> None:
        tree = FakeTree()
        tree.selection_set("0")
        gui = SimpleNamespace(
            single_period_rsi_trade_tree=tree,
            single_period_rsi_trades_df=pd.DataFrame(
                [
                    {
                        "entry_signal_time": pd.Timestamp("2026-01-02"),
                        "entry_date": pd.Timestamp("2026-01-03"),
                        "exit_date": pd.Timestamp("2026-01-06"),
                    }
                ]
            ),
            single_period_rsi_bars_df=pd.DataFrame({"Date": pd.date_range("2026-01-01", periods=8, freq="D")}),
            redraw_single_period_rsi_chart=mock.Mock(),
            _set_single_period_rsi_x_limits=mock.Mock(),
        )
        gui._selected_single_period_rsi_trade_index = MethodType(
            kg.KlineGui._selected_single_period_rsi_trade_index,
            gui,
        )

        kg.KlineGui.on_single_period_rsi_trade_select(gui)

        gui.redraw_single_period_rsi_chart.assert_called_once()
        gui._set_single_period_rsi_x_limits.assert_called_once()

    def test_box_interval_batch_product_names_follow_parameter_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("SP", "NAS", "Unknown"):
                (root / f"{name}.txt").write_text("{}", encoding="utf-8")
            gui = SimpleNamespace(box_configs={"SP": {}, "NAS": {}, "DOW": {}})
            with mock.patch("kline_gui.BOX_INTERVAL_PARAM_DIR", root):
                products = kg.KlineGui.box_interval_batch_product_names(gui)
        self.assertEqual(products, ["NAS", "SP"])

    def test_box_interval_batch_formats_result_metrics(self) -> None:
        self.assertEqual(
            kg.KlineGui._format_box_interval_batch_cell(
                "false_break_inside",
                "strategy",
            ),
            "假突破回箱內",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_batch_cell(1234.5, "period1_total_pnl"),
            "1,234.50",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_batch_cell(52.5, "period2_win_rate_pct"),
            "52.50%",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_batch_cell(-12.5, "diff_total_pnl"),
            "-12.50",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_batch_cell("", "period2_trade_count"),
            "",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_batch_cell("error", "status"),
            "失敗",
        )

    def test_box_interval_batch_collects_two_date_periods(self) -> None:
        gui = SimpleNamespace(
            box_interval_batch_start_var=FakeVar("2026-07-01"),
            box_interval_batch_end_var=FakeVar("2026-07-10"),
            box_interval_batch_second_start_var=FakeVar("2026-08-01"),
            box_interval_batch_second_end_var=FakeVar("2026-08-10"),
            box_interval_batch_period_var=FakeVar(kg.BOX_INTERVAL_PERIOD_H1),
            box_interval_batch_tp_mode_var=FakeVar(kg.dts.BOX_INTERVAL_TP_MODE_BOX_EDGE),
            box_interval_batch_priority_var=FakeVar("tp_first"),
        )

        config = kg.KlineGui.collect_box_interval_batch_config(gui)

        self.assertEqual(config.start_date, "2026-07-01")
        self.assertEqual(config.end_date, "2026-07-10")
        self.assertEqual(config.second_start_date, "2026-08-01")
        self.assertEqual(config.second_end_date, "2026-08-10")
        self.assertEqual(config.same_bar_exit_priority, "tp_first")

    def test_box_interval_batch_rejects_invalid_second_period(self) -> None:
        gui = SimpleNamespace(
            box_interval_batch_start_var=FakeVar("2026-07-01"),
            box_interval_batch_end_var=FakeVar("2026-07-10"),
            box_interval_batch_second_start_var=FakeVar("2026-08-10"),
            box_interval_batch_second_end_var=FakeVar("2026-08-01"),
            box_interval_batch_period_var=FakeVar(kg.BOX_INTERVAL_PERIOD_H1),
            box_interval_batch_tp_mode_var=FakeVar(kg.dts.BOX_INTERVAL_TP_MODE_BOX_EDGE),
            box_interval_batch_priority_var=FakeVar("sl_first"),
        )

        with self.assertRaises(ValueError):
            kg.KlineGui.collect_box_interval_batch_config(gui)

    def test_box_interval_batch_uses_independent_async_state(self) -> None:
        start_source = inspect.getsource(
            kg.KlineGui.start_box_interval_batch_backtest
        )
        poll_source = inspect.getsource(
            kg.KlineGui.poll_box_interval_batch_backtest
        )
        self.assertIn("box_interval_batch_executor.submit", start_source)
        self.assertIn("box_interval_batch_queue.put", start_source)
        self.assertIn("box_interval_batch_cancel_event", start_source)
        self.assertIn("box_interval_batch_request_id", start_source)
        self.assertIn("request_id != self.box_interval_batch_request_id", poll_source)
        self.assertNotIn("box_interval_h1_df =", start_source)
        self.assertNotIn("box_interval_backtest_df =", start_source)

    def test_box_interval_batch_save_uses_helper(self) -> None:
        result = pd.DataFrame(
            [
                {
                    "product": "SP",
                    "strategy": "false_break_inside",
                    "trade_count": 1,
                    "total_pnl": 2.0,
                    "average_pnl": 2.0,
                    "win_rate_pct": 100.0,
                    "status": "success",
                    "error": "",
                }
            ],
            columns=kg.bib.BATCH_RESULT_COLUMNS,
        )
        config = kg.bib.BoxIntervalBatchConfig(
            start_date="2026-07-01",
            end_date="2026-07-10",
        )
        gui = SimpleNamespace(
            box_interval_batch_is_running=mock.Mock(return_value=False),
            box_interval_batch_results_df=result,
            collect_box_interval_batch_config=mock.Mock(return_value=config),
            box_interval_batch_product_specs=mock.Mock(return_value=["SP"]),
            box_interval_batch_status_var=FakeVar(),
        )
        with mock.patch.object(kg.bib, "save_box_interval_batch_result", return_value=Path("run-dir")) as save, mock.patch(
            "kline_gui.messagebox.showinfo"
        ) as showinfo:
            kg.KlineGui.save_box_interval_batch_results(gui)

        save.assert_called_once()
        showinfo.assert_called_once()
        self.assertIn("已儲存", gui.box_interval_batch_status_var.get())

    def test_box_interval_batch_save_without_results_does_not_create_run(self) -> None:
        gui = SimpleNamespace(
            box_interval_batch_is_running=mock.Mock(return_value=False),
            box_interval_batch_results_df=pd.DataFrame(columns=kg.bib.BATCH_RESULT_COLUMNS),
            box_interval_batch_status_var=FakeVar(),
        )
        with mock.patch.object(kg.bib, "save_box_interval_batch_result") as save, mock.patch(
            "kline_gui.messagebox.showinfo"
        ) as showinfo:
            kg.KlineGui.save_box_interval_batch_results(gui)

        save.assert_not_called()
        showinfo.assert_called_once()
        self.assertIn("沒有可儲存", gui.box_interval_batch_status_var.get())

    def test_box_interval_batch_loaded_metadata_updates_controls(self) -> None:
        gui = SimpleNamespace(
            box_interval_batch_start_var=FakeVar(),
            box_interval_batch_end_var=FakeVar(),
            box_interval_batch_second_start_var=FakeVar(),
            box_interval_batch_second_end_var=FakeVar(),
            box_interval_batch_period_var=FakeVar(),
            box_interval_batch_tp_mode_var=FakeVar(),
            box_interval_batch_priority_var=FakeVar(),
            box_interval_batch_products_var=FakeVar(),
        )

        kg.KlineGui.apply_box_interval_batch_loaded_metadata(
            gui,
            {
                "start_date": "2026-07-01",
                "end_date": "2026-07-10",
                "second_start_date": "2026-08-01",
                "second_end_date": "2026-08-10",
                "period": "DK",
                "tp_mode": kg.dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
                "same_bar_exit_priority": "tp_first",
                "products": ["SP", "NAS"],
                "strategies": ["false_break_inside"],
            },
        )

        self.assertEqual(gui.box_interval_batch_start_var.get(), "2026-07-01")
        self.assertEqual(gui.box_interval_batch_end_var.get(), "2026-07-10")
        self.assertEqual(gui.box_interval_batch_second_start_var.get(), "2026-08-01")
        self.assertEqual(gui.box_interval_batch_second_end_var.get(), "2026-08-10")
        self.assertEqual(gui.box_interval_batch_period_var.get(), "日K")
        self.assertEqual(gui.box_interval_batch_tp_mode_var.get(), "放到收盤")
        self.assertEqual(gui.box_interval_batch_priority_var.get(), "tp_first")
        self.assertIn("SP, NAS", gui.box_interval_batch_products_var.get())

    def test_box_interval_batch_load_failure_preserves_existing_results(self) -> None:
        previous = pd.DataFrame(
            [{"product": "SP", "strategy": "false_break_inside"}],
        )
        gui = SimpleNamespace(
            box_interval_batch_is_running=mock.Mock(return_value=False),
            box_interval_batch_results_df=previous.copy(),
            _populate_box_interval_batch_tree=mock.Mock(),
            box_interval_batch_status_var=FakeVar(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bad_csv = base / "bad.csv"
            bad_csv.write_text("", encoding="utf-8")
            with mock.patch.object(kg, "BASE_DIR", base), mock.patch(
                "kline_gui.filedialog.askopenfilename",
                return_value=str(bad_csv),
            ), mock.patch("kline_gui.filedialog.askdirectory") as askdir, mock.patch(
                "kline_gui.messagebox.showerror"
            ) as showerror:
                kg.KlineGui.load_box_interval_batch_results(gui)

        askdir.assert_not_called()
        showerror.assert_called_once()
        self.assertEqual(gui.box_interval_batch_results_df.iloc[0]["product"], "SP")
        self.assertIn("讀取全部產品策略結果失敗", gui.box_interval_batch_status_var.get())

    def test_old_box_interval_config_defaults_to_yahoo(self) -> None:
        gui = SimpleNamespace(default_day_trade_session_config=lambda product: {})
        config = kg.KlineGui.default_box_interval_config(gui, "SP")
        self.assertEqual(config["h1_source"], kg.BOX_INTERVAL_H1_SOURCE_YAHOO)
        self.assertEqual(config["kline_period"], kg.BOX_INTERVAL_PERIOD_H1)
        self.assertEqual(config["backtest_session_start"], kg.BOX_INTERVAL_BACKTEST_SESSION_START)
        self.assertEqual(config["backtest_session_end"], kg.BOX_INTERVAL_BACKTEST_SESSION_END)
        self.assertEqual(config["box_backtest_tp_mode"], kg.dts.BOX_INTERVAL_TP_MODE_BOX_EDGE)
        self.assertEqual(
            config["box_backtest_strategy"],
            kg.dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
        )
        self.assertTrue(config["box_chart_show_boxes"])
        self.assertTrue(config["box_chart_show_backtest_levels"])

    def test_box_interval_daily_source_uses_yahoo_dk(self) -> None:
        expected = Path("data_S/DK/ES=F.csv")
        with mock.patch("kline_gui.kv.resolve_csv_path", return_value=("ES=F", expected)) as resolve:
            source = kg.resolve_box_interval_h1_source(
                "SP",
                kg.BOX_INTERVAL_H1_SOURCE_DATABENTO,
                period=kg.BOX_INTERVAL_PERIOD_DAILY,
            )
        resolve.assert_called_once_with("SP", "DK")
        self.assertEqual(source.source, kg.BOX_INTERVAL_H1_SOURCE_YAHOO)
        self.assertEqual(source.actual_product, "ES=F")
        self.assertEqual(source.csv_path, expected)
        self.assertTrue(source.update_allowed)

    def test_box_interval_daily_diagnostic_dispatches_to_weekly_builder(self) -> None:
        gui = SimpleNamespace()
        cfg = {
            "start_date": "2026-07-01",
            "end_date": "2026-07-31",
            "kline_period": kg.BOX_INTERVAL_PERIOD_DAILY,
        }
        expected = SimpleNamespace()
        with mock.patch("kline_gui.dts.calculate_box_weekly_diagnostics", return_value=expected) as calculate:
            actual = kg.KlineGui._calculate_box_interval_diagnostic_result(gui, pd.DataFrame(), cfg)
        self.assertIs(actual, expected)
        calculate.assert_called_once()

    def test_box_interval_tp_mode_helper_accepts_display_label(self) -> None:
        gui = SimpleNamespace(
            box_interval_backtest_tp_mode_var=FakeVar(
                kg.BOX_INTERVAL_TP_MODE_LABELS[kg.dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE]
            )
        )
        self.assertEqual(
            kg.KlineGui._box_interval_backtest_tp_mode(gui),
            kg.dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
        )

    def test_box_interval_strategy_helper_accepts_display_label(self) -> None:
        gui = SimpleNamespace(
            box_interval_backtest_strategy_var=FakeVar("假突破去箱外")
        )
        self.assertEqual(
            kg.KlineGui._box_interval_backtest_strategy(gui),
            kg.dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
        )

    def test_old_box_interval_controls_default_to_new_inside_strategy(self) -> None:
        gui = SimpleNamespace(
            box_interval_start_var=FakeVar(),
            box_interval_end_var=FakeVar(),
            box_interval_kline_period_var=FakeVar(),
            box_interval_h1_source_var=FakeVar(),
            box_interval_session_timezone_var=FakeVar(),
            box_interval_box_session_mode_var=FakeVar(),
            box_interval_box_session_start_var=FakeVar(),
            box_interval_box_session_end_var=FakeVar(),
            box_interval_box_market_timezone_var=FakeVar(),
            box_interval_box_market_start_var=FakeVar(),
            box_interval_box_market_end_var=FakeVar(),
            box_interval_backtest_session_mode_var=FakeVar(),
            box_interval_backtest_session_start_var=FakeVar(),
            box_interval_backtest_session_end_var=FakeVar(),
            box_interval_backtest_market_timezone_var=FakeVar(),
            box_interval_backtest_market_start_var=FakeVar(),
            box_interval_backtest_market_end_var=FakeVar(),
            box_interval_backtest_strategy_var=FakeVar(),
            sync_box_interval_source_controls=lambda: None,
        )
        kg.KlineGui.apply_box_interval_config_to_controls(gui, {})
        self.assertEqual(
            gui.box_interval_backtest_strategy_var.get(),
            "假突破回箱內",
        )
        kg.KlineGui.apply_box_interval_config_to_controls(
            gui,
            {"box_backtest_strategy": "false_break_outside"},
        )
        self.assertEqual(
            gui.box_interval_backtest_strategy_var.get(),
            "假突破去箱外",
        )

    def test_box_interval_backtest_run_passes_tp_mode(self) -> None:
        source = inspect.getsource(kg.KlineGui.run_box_interval_backtest)
        self.assertIn('"tp_mode": str(cfg["box_backtest_tp_mode"])', source)
        self.assertIn('"strategy": selected_strategy', source)
        self.assertNotIn('"false_break_reverse_enabled"', source)
        self.assertNotIn('"breakout_retest_enabled"', source)

    def test_box_interval_reverse_strategy_has_gui_labels(self) -> None:
        self.assertEqual(
            kg.KlineGui._format_box_interval_backtest_cell("false_break_reverse", "strategy"),
            "假突破反向（Legacy）",
        )
        gui = SimpleNamespace(box_interval_backtest_summary_var=FakeVar())
        summary = pd.DataFrame(
            [
                {
                    "strategy": "false_break_reverse",
                    "trade_count": 3,
                    "total_pnl": 12.0,
                    "average_pnl": 4.0,
                    "win_rate_pct": 66.67,
                }
            ]
        )
        kg.KlineGui._set_box_interval_backtest_summary(gui, summary)
        self.assertEqual(
            gui.box_interval_backtest_summary_var.get(),
            "假突破反向（Legacy）: 3 筆, 損益 12.00, 平均損益 4.00, 勝率 66.67%",
        )

    def test_box_interval_breakout_retest_strategy_has_gui_labels(self) -> None:
        self.assertEqual(
            kg.KlineGui._format_box_interval_backtest_cell("breakout_retest", "strategy"),
            "突破回測",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_backtest_cell("breakout_retest", "signal_pattern"),
            "突破回測",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_backtest_cell("breakdown_retest", "signal_pattern"),
            "跌破回測",
        )
        gui = SimpleNamespace(box_interval_backtest_summary_var=FakeVar())
        summary = pd.DataFrame(
            [
                {
                    "strategy": "breakout_retest",
                    "trade_count": 2,
                    "total_pnl": 30.0,
                    "average_pnl": 15.0,
                    "win_rate_pct": 50.0,
                }
            ]
        )
        kg.KlineGui._set_box_interval_backtest_summary(gui, summary)
        self.assertEqual(
            gui.box_interval_backtest_summary_var.get(),
            "突破回測: 2 筆, 損益 30.00, 平均損益 15.00, 勝率 50.00%",
        )

    def test_box_interval_session_open_outside_retest_has_gui_labels(self) -> None:
        self.assertEqual(
            kg.KlineGui._format_box_interval_backtest_cell(
                "session_open_outside_retest",
                "strategy",
            ),
            "開盤箱外回踩",
        )
        self.assertEqual(
            kg.KlineGui._format_box_interval_backtest_cell(
                "outside_open_retest",
                "signal_pattern",
            ),
            "開盤箱外回踩",
        )
        gui = SimpleNamespace(box_interval_backtest_summary_var=FakeVar())
        summary = pd.DataFrame(
            [
                {
                    "strategy": "session_open_outside_retest",
                    "trade_count": 2,
                    "total_pnl": 18.0,
                    "average_pnl": 9.0,
                    "win_rate_pct": 50.0,
                }
            ]
        )
        kg.KlineGui._set_box_interval_backtest_summary(gui, summary)
        self.assertEqual(
            gui.box_interval_backtest_summary_var.get(),
            "開盤箱外回踩: 2 筆, 損益 18.00, 平均損益 9.00, 勝率 50.00%",
        )

    def test_box_interval_h1_cache_avoids_reloading_csv(self) -> None:
        signature = ("SP", "ES=F", "file.csv", "start", "end", "21:00", "03:00", "databento")
        gui = SimpleNamespace(
            box_interval_ax=object(),
            box_interval_future=None,
            current_box_interval_h1_signature=mock.Mock(return_value=signature),
            box_interval_h1_ready_for_signature=mock.Mock(return_value=True),
            load_box_interval_h1_chart=mock.Mock(),
        )
        loaded = kg.KlineGui.ensure_box_interval_h1_loaded(gui, force=False, silent=True)
        self.assertTrue(loaded)
        gui.load_box_interval_h1_chart.assert_not_called()

    def test_box_interval_backtest_auto_prepares_h1_and_recalculates_ranges(self) -> None:
        h1 = pd.DataFrame(
            [
                {
                    "Date": pd.Timestamp("2026-07-10 21:00"),
                    "Open": 100.0,
                    "High": 101.0,
                    "Low": 99.0,
                    "Close": 100.5,
                    "Volume": 1,
                }
            ]
        )
        ranges = pd.DataFrame(
            [
                {
                    "market_date": "2026-07-10",
                    "display_start": pd.Timestamp("2026-07-10 21:00"),
                    "display_end": pd.Timestamp("2026-07-11 03:00"),
                }
            ]
        )
        diagnostic_result = SimpleNamespace(h1=h1.copy(), ranges=ranges.copy())
        backtest_result = SimpleNamespace(
            trades=pd.DataFrame(columns=kg.dts.BOX_INTERVAL_BACKTEST_COLUMNS),
            summary=pd.DataFrame(),
        )
        cfg = {
            "box_backtest_tp_mode": kg.dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            "backtest_session_start": "21:00",
            "backtest_session_end": "03:00",
        }
        status = FakeVar()
        stages: list[str] = []
        gui = SimpleNamespace(
            _closing=False,
            box_interval_future=None,
            box_interval_status_var=status,
            box_interval_h1_df=h1.copy(),
            box_interval_df=pd.DataFrame([{"market_date": "old"}]),
            box_interval_backtest_df=pd.DataFrame(columns=kg.dts.BOX_INTERVAL_BACKTEST_COLUMNS),
            box_interval_backtest_selected_index=None,
            _box_interval_backtest_strategy=lambda: kg.dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            _box_interval_backtest_priority=lambda: "sl_first",
            update_idletasks=lambda: stages.append(status.get()),
            ensure_box_interval_h1_loaded=mock.Mock(return_value=True),
            collect_box_interval_config=mock.Mock(return_value=cfg),
            _calculate_box_interval_diagnostic_result=mock.Mock(return_value=diagnostic_result),
            _set_box_interval_backtest_summary=mock.Mock(),
            _populate_box_interval_backtest_tree=mock.Mock(),
            clear_box_interval_results=mock.Mock(),
            current_box_interval_h1_source_key=lambda: kg.BOX_INTERVAL_H1_SOURCE_DATABENTO,
            redraw_box_interval_chart=mock.Mock(),
        )

        def apply_result(result, *, select_latest=True):
            gui.box_interval_h1_df = result.h1.copy()
            gui.box_interval_df = result.ranges.copy()

        gui._apply_box_interval_diagnostic_result = mock.Mock(side_effect=apply_result)
        with mock.patch(
            "kline_gui.dts.backtest_box_interval_strategies",
            return_value=backtest_result,
        ) as backtest:
            kg.KlineGui.run_box_interval_backtest(gui)

        gui.ensure_box_interval_h1_loaded.assert_called_once_with(force=False, silent=True)
        gui._calculate_box_interval_diagnostic_result.assert_called_once()
        gui._apply_box_interval_diagnostic_result.assert_called_once_with(diagnostic_result)
        self.assertEqual(gui.box_interval_df.iloc[0]["market_date"], "2026-07-10")
        backtest.assert_called_once()
        self.assertEqual(
            backtest.call_args.kwargs["strategy"],
            kg.dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
        )
        self.assertEqual(
            stages,
            [
                "BOX 回測：正在準備 K線…",
                "BOX 回測：正在計算 BOX 區間…",
                "BOX 回測：正在執行 BOX 回測…",
            ],
        )
        self.assertEqual(status.get(), "BOX 回測完成: Databento | 1 個箱體 | 0 筆交易")

    def test_box_interval_backtest_h1_failure_clears_stale_results(self) -> None:
        status = FakeVar()
        stale_h1 = pd.DataFrame([{"Date": pd.Timestamp("2026-07-10 21:00")}])
        gui = SimpleNamespace(
            _closing=False,
            box_interval_future=None,
            box_interval_status_var=status,
            box_interval_h1_df=stale_h1,
            _box_interval_backtest_strategy=lambda: kg.dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            update_idletasks=lambda: None,
            ensure_box_interval_h1_loaded=mock.Mock(return_value=False),
            clear_box_interval_results=mock.Mock(),
        )
        with mock.patch("kline_gui.dts.backtest_box_interval_strategies") as backtest:
            kg.KlineGui.run_box_interval_backtest(gui)
        gui.clear_box_interval_results.assert_called_once_with(clear_h1=True)
        backtest.assert_not_called()
        self.assertIn("BOX 回測失敗（準備 K線）", status.get())

    def test_manual_diagnostic_and_backtest_share_calculation_helper(self) -> None:
        diagnostic_source = inspect.getsource(kg.KlineGui.run_box_interval_diagnostic)
        backtest_source = inspect.getsource(kg.KlineGui.run_box_interval_backtest)
        self.assertIn("_calculate_box_interval_diagnostic_result", diagnostic_source)
        self.assertIn("_calculate_box_interval_diagnostic_result", backtest_source)

    def test_databento_resolves_sp_nas_and_dow_files(self) -> None:
        expected = {
            "SP": "ES=F.csv",
            "NAS": "NQ=F.csv",
            "DOW": "YM=F.csv",
        }
        for product, filename in expected.items():
            with self.subTest(product=product):
                source = kg.resolve_box_interval_h1_source(
                    product,
                    "Databento",
                    base_dir=kg.BASE_DIR,
                )
                self.assertEqual(source.source, kg.BOX_INTERVAL_H1_SOURCE_DATABENTO)
                self.assertEqual(source.csv_path.name, filename)
                self.assertFalse(source.update_allowed)

    def test_yahoo_uses_existing_h1_resolver(self) -> None:
        expected_path = Path("data_S/H1K/ES=F.csv")
        with mock.patch(
            "kline_gui.kv.resolve_csv_path",
            return_value=("ES=F", expected_path),
        ) as resolve:
            source = kg.resolve_box_interval_h1_source("SP", "yahoo")
        resolve.assert_called_once_with("SP", "H1K")
        self.assertEqual(source.actual_product, "ES=F")
        self.assertEqual(source.csv_path, expected_path)
        self.assertTrue(source.update_allowed)

    def test_missing_databento_file_does_not_fallback_to_yahoo(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch(
            "kline_gui.kv.read_stock_data_product",
            return_value="GC=F",
        ), mock.patch("kline_gui.kv.resolve_csv_path") as yahoo_resolver:
            with self.assertRaisesRegex(kg.kv.KlineError, "Databento H1K"):
                kg.resolve_box_interval_h1_source(
                    "Gold",
                    "databento",
                    base_dir=Path(temp_dir),
                )
        yahoo_resolver.assert_not_called()

    def test_databento_timezone_and_instrument_id_are_preserved_on_load(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "ES=F.csv"
            pd.DataFrame(
                [
                    {
                        "Date": "2026-07-20 21:00:00+0800",
                        "Open": 6200.0,
                        "High": 6202.0,
                        "Low": 6198.0,
                        "Close": 6201.0,
                        "Volume": 1234,
                        "instrument_id": 99,
                    }
                ]
            ).to_csv(csv_path, index=False)
            frame = kg.kv.load_ohlcv(csv_path)
        self.assertEqual(frame.loc[0, "Date"], pd.Timestamp("2026-07-20 21:00:00"))
        self.assertEqual(frame.loc[0, "instrument_id"], 99)

    def test_source_change_invalidates_loaded_h1_and_running_job(self) -> None:
        future = mock.Mock()
        future.done.return_value = False
        gui = SimpleNamespace(
            box_interval_h1_source_var=FakeVar("Databento"),
            box_interval_request_id=7,
            box_interval_future=future,
            box_interval_job_kind="update_h1",
            box_interval_h1_loaded_signature=("old",),
            box_interval_pending_h1_signature=("pending",),
            box_interval_status_var=FakeVar(),
            clear_box_interval_results=mock.Mock(),
            set_box_interval_buttons_running=mock.Mock(),
        )
        gui.current_box_interval_h1_source_key = lambda: kg.KlineGui.current_box_interval_h1_source_key(gui)
        kg.KlineGui.on_box_interval_h1_source_change(gui)
        self.assertEqual(gui.box_interval_request_id, 8)
        future.cancel.assert_called_once()
        self.assertIsNone(gui.box_interval_future)
        self.assertIsNone(gui.box_interval_h1_loaded_signature)
        self.assertIsNone(gui.box_interval_pending_h1_signature)
        gui.clear_box_interval_results.assert_called_once_with(clear_h1=True)
        self.assertIn("Databento", gui.box_interval_status_var.get())

    def test_update_button_is_disabled_for_databento(self) -> None:
        button = FakeButton()
        gui = SimpleNamespace(
            box_interval_h1_source_var=FakeVar("Databento"),
            box_interval_update_h1_button=button,
            box_interval_future=None,
            box_interval_box_session_mode_var=FakeVar(
                kg.BOX_INTERVAL_SESSION_MODE_LABELS[kg.dts.BOX_INTERVAL_SESSION_MODE_FIXED]
            ),
            box_interval_backtest_session_mode_var=FakeVar(
                kg.BOX_INTERVAL_SESSION_MODE_LABELS[kg.dts.BOX_INTERVAL_SESSION_MODE_FIXED]
            ),
        )
        gui.current_box_interval_h1_source_key = lambda: kg.KlineGui.current_box_interval_h1_source_key(gui)
        kg.KlineGui.sync_box_interval_source_controls(gui)
        self.assertEqual(button.state, kg.tk.DISABLED)

        gui.box_interval_h1_source_var.set("Yahoo")
        kg.KlineGui.sync_box_interval_source_controls(gui)
        self.assertEqual(button.state, kg.tk.NORMAL)

    def test_box_interval_signature_contains_source(self) -> None:
        source = kg.BoxIntervalH1Source(
            source="databento",
            label="Databento",
            actual_product="ES=F",
            csv_path=Path("databento/ES=F.csv"),
            update_allowed=False,
        )
        gui = SimpleNamespace(
            box_interval_product_var=FakeVar("SP"),
            box_interval_start_var=FakeVar("2026-07-01"),
            box_interval_end_var=FakeVar("2026-07-20"),
            box_interval_backtest_session_start_var=FakeVar("04:00"),
            box_interval_backtest_session_end_var=FakeVar("03:00"),
            current_box_interval_h1_source=lambda: source,
        )
        signature = kg.KlineGui.current_box_interval_h1_signature(gui)
        self.assertEqual(
            signature,
            (
                "SP",
                "H1K",
                "ES=F",
                str(Path("databento/ES=F.csv")),
                pd.Timestamp("2026-07-01").isoformat(),
                pd.Timestamp("2026-07-20 23:59:59.999999999").isoformat(),
                "04:00",
                "03:00",
                "databento",
            ),
        )

    def test_box_interval_backtest_level_specs_include_reference_lines(self) -> None:
        dates = pd.Series(
            pd.to_datetime(
                [
                    "2026-07-02 03:00",
                    "2026-07-02 04:00",
                    "2026-07-02 05:00",
                    "2026-07-03 03:00",
                ]
            )
        )
        ranges = pd.DataFrame(
            [
                {
                    "display_end": pd.Timestamp("2026-07-02 03:00"),
                    "box_render_mode": "support_resistance",
                    "range_high": 110.0,
                    "range_low": 90.0,
                    "complete": True,
                },
                {
                    "display_end": pd.Timestamp("2026-07-02 03:00"),
                    "box_render_mode": "resistance_reference",
                    "range_high": 120.0,
                    "range_low": pd.NA,
                    "complete": True,
                },
            ]
        )
        h1_dates = pd.date_range("2026-07-02 03:00", "2026-07-03 03:00", freq="h")
        h1 = pd.DataFrame(
            {
                "Date": h1_dates,
                "Open": 100.0,
                "High": 101.0,
                "Low": 99.0,
                "Close": 100.0,
            }
        )
        window_kwargs = {
            "backtest_session_start": "04:00",
            "backtest_session_end": "03:00",
            "backtest_session_mode": kg.dts.BOX_INTERVAL_SESSION_MODE_FIXED,
            "display_timezone": kg.dts.TAIPEI_TIMEZONE,
            "backtest_market_session_timezone": kg.dts.US_MARKET_TIMEZONE,
            "backtest_market_session_start": "09:30",
            "backtest_market_session_end": "16:00",
            "backtest_h1_alignment": kg.dts.BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
        }
        gui = SimpleNamespace(
            box_interval_backtest_session_start_var=FakeVar("04:00"),
            box_interval_backtest_session_end_var=FakeVar("03:00"),
            _box_interval_complete_flag=kg.KlineGui._box_interval_complete_flag,
            _box_interval_backtest_window_kwargs=lambda: window_kwargs,
            _box_interval_chart_data=lambda: {"h1": h1},
        )
        specs = kg.KlineGui._box_interval_backtest_level_specs(gui, dates, ranges, (-1.0, 10.0))
        self.assertEqual(len(specs), 2)
        self.assertEqual(specs[0]["high"], 110.0)
        self.assertEqual(specs[0]["low"], 90.0)
        self.assertEqual(specs[0]["trade_start"], pd.Timestamp("2026-07-02 04:00"))
        self.assertEqual(specs[0]["trade_end"], pd.Timestamp("2026-07-03 03:00"))
        self.assertEqual(specs[1]["render_mode"], "resistance_reference")
        self.assertEqual(specs[1]["high"], 120.0)
        self.assertTrue(pd.isna(specs[1]["low"]))

    def test_daily_box_interval_level_specs_span_following_week(self) -> None:
        dates = pd.Series(
            pd.to_datetime(
                [
                    "2026-07-10",
                    "2026-07-13",
                    "2026-07-14",
                    "2026-07-16",
                ]
            )
        )
        ranges = pd.DataFrame(
            [
                {
                    "display_start": pd.Timestamp("2026-07-06"),
                    "display_end": pd.Timestamp("2026-07-10"),
                    "box_render_mode": "support_resistance",
                    "range_high": 110.0,
                    "range_low": 90.0,
                    "complete": True,
                }
            ]
        )
        gui = SimpleNamespace(
            box_interval_kline_period_var=FakeVar("日K"),
            box_interval_backtest_session_start_var=FakeVar("04:00"),
            box_interval_backtest_session_end_var=FakeVar("03:00"),
            _box_interval_complete_flag=kg.KlineGui._box_interval_complete_flag,
            _box_interval_backtest_window_kwargs=lambda: {},
            _box_interval_chart_data=lambda: {"h1": pd.DataFrame({"Date": dates})},
        )
        specs = kg.KlineGui._box_interval_backtest_level_specs(gui, dates, ranges, (-1.0, 10.0))
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]["trade_start"], pd.Timestamp("2026-07-13"))
        self.assertEqual(specs[0]["trade_end"], pd.Timestamp("2026-07-17"))
        self.assertEqual(specs[0]["left"], 0.5)
        self.assertEqual(specs[0]["right"], 3.5)

    def test_box_interval_overlay_visibility_controls_are_independent(self) -> None:
        gui = SimpleNamespace(
            box_interval_ax=object(),
            box_interval_volume_ax=object(),
            box_interval_x_limits=(-1.0, 10.0),
            box_interval_show_boxes_var=FakeVar(False),
            box_interval_show_backtest_levels_var=FakeVar(True),
            _clear_box_interval_box_artists=mock.Mock(),
            _box_interval_chart_data=mock.Mock(return_value={"dates": pd.Series(dtype="datetime64[ns]")}),
            _box_interval_ranges_frame=mock.Mock(return_value=pd.DataFrame()),
            _box_interval_visible_box_specs=mock.Mock(return_value=[{"high": 110.0, "low": 90.0}]),
            _draw_box_interval_boxes=mock.Mock(),
            _box_interval_backtest_level_specs=mock.Mock(return_value=[{"high": 110.0, "low": 90.0}]),
            _draw_box_interval_backtest_level_lines=mock.Mock(),
        )
        kg.KlineGui._refresh_box_interval_box_artists(gui)
        gui._draw_box_interval_boxes.assert_not_called()
        gui._draw_box_interval_backtest_level_lines.assert_called_once()

        gui.box_interval_show_boxes_var.set(True)
        gui.box_interval_show_backtest_levels_var.set(False)
        kg.KlineGui._refresh_box_interval_box_artists(gui)
        gui._draw_box_interval_boxes.assert_called_once()
        self.assertEqual(gui._draw_box_interval_backtest_level_lines.call_count, 1)

    def test_overlay_visibility_change_only_refreshes_chart_artists(self) -> None:
        canvas = SimpleNamespace(draw_idle=mock.Mock())
        gui = SimpleNamespace(
            box_interval_ax=object(),
            box_interval_canvas=canvas,
            _refresh_box_interval_box_artists=mock.Mock(),
            _autoscale_box_interval_y=mock.Mock(),
            ensure_box_interval_h1_loaded=mock.Mock(),
            run_box_interval_diagnostic=mock.Mock(),
            run_box_interval_backtest=mock.Mock(),
        )
        kg.KlineGui.on_box_interval_overlay_visibility_change(gui)
        gui._refresh_box_interval_box_artists.assert_called_once()
        gui._autoscale_box_interval_y.assert_called_once()
        canvas.draw_idle.assert_called_once()
        gui.ensure_box_interval_h1_loaded.assert_not_called()
        gui.run_box_interval_diagnostic.assert_not_called()
        gui.run_box_interval_backtest.assert_not_called()

    def test_box_interval_builder_adds_va_trend_tab(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_box_interval_tab)
        self.assertIn("self.va_trend_tab", source)
        self.assertIn('text="趨勢測試"', source)
        self.assertIn("_build_va_trend_tab", source)

    def test_box_interval_builder_adds_vas_tab(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_box_interval_tab)
        self.assertIn("self.vas_tab", source)
        self.assertIn('text="VAS"', source)
        self.assertIn("_build_vas_tab", source)

    def test_box_interval_builder_adds_range_detection_tab(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_box_interval_tab)
        self.assertIn("self.range_detection_tab", source)
        self.assertIn('text="區間抓取"', source)
        self.assertIn("_build_range_detection_tab", source)

    def test_range_detection_builder_exposes_controls(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_range_detection_tab)
        self.assertIn("range_detection_product_combo", source)
        self.assertIn("range_detection_window_var", source)
        self.assertIn("range_detection_atr_period_var", source)
        self.assertIn("range_detection_adx_period_var", source)
        self.assertIn("range_detection_max_width_atr_var", source)
        self.assertIn("range_detection_max_width_pct_var", source)
        self.assertIn("range_detection_max_adx_var", source)
        self.assertIn("range_detection_min_touches_var", source)
        self.assertIn("range_detection_breakout_lookahead_var", source)
        self.assertIn("load_range_detection_data", source)
        self.assertIn("run_range_detection_test", source)
        self.assertIn("reset_range_detection_view", source)
        self.assertIn("range_detection_tree", source)

    def test_va_trend_builder_exposes_controls(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_va_trend_tab)
        self.assertIn("va_trend_product_combo", source)
        self.assertIn("va_trend_period_combo", source)
        self.assertIn("VA_TREND_PERIOD_CHOICES", source)
        self.assertIn("load_va_trend_data", source)
        self.assertIn("run_va_trend_test", source)
        self.assertIn("reset_va_trend_view", source)
        self.assertIn("va_trend_tree", source)

    def test_vas_builder_exposes_controls(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_vas_tab)
        self.assertIn("vas_product_combo", source)
        self.assertIn("vas_start_var", source)
        self.assertIn("vas_end_var", source)
        self.assertIn("vas_result_notebook", source)
        self.assertIn("vas_chart_tab", source)
        self.assertIn("vas_trades_tab", source)
        self.assertIn('text="Chart"', source)
        self.assertIn('text="TRADES"', source)
        self.assertIn("vas_daily_price_ax", source)
        self.assertIn("vas_weekly_price_ax", source)
        self.assertIn("load_vas_data", source)
        self.assertIn("run_vas_test", source)
        self.assertIn("reset_vas_view", source)
        self.assertIn("vas_tree", source)

    def test_vas_load_tracks_daily_and_weekly_sources(self) -> None:
        source = inspect.getsource(kg.KlineGui.load_vas_data)
        self.assertIn("resolve_vas_sources", source)
        self.assertIn("vas_weekly_source_df", source)
        self.assertIn("vas_weekly_bars_df", source)
        self.assertIn("vas_weekly_csv_path", source)

    def test_vas_chart_uses_date_axis_for_daily_and_weekly(self) -> None:
        source = inspect.getsource(kg.KlineGui.redraw_vas_chart)
        self.assertIn("vas_daily_price_ax", source)
        self.assertIn("vas_daily_volume_ax", source)
        self.assertIn("vas_weekly_price_ax", source)
        self.assertIn("vas_weekly_volume_ax", source)
        self.assertIn("_format_vas_date_axes", source)
        self.assertIn("candle_width=3.5", source)

    def test_vas_display_trades_filters_by_entry_date_and_adds_holding_days(self) -> None:
        trades = pd.DataFrame(
            [
                {
                    "entry_date": "2025-12-31",
                    "exit_date": "2026-01-03",
                    "entry_price": 100.0,
                },
                {
                    "side": "long",
                    "first_level_date": "2026-01-02",
                    "break_level": 100.0,
                    "retest_date": "2026-01-06",
                    "entry_date": "2026-01-06",
                    "entry_price": 101.0,
                    "tp_level": 110.0,
                    "exit_date": "2026-01-09",
                    "exit_price": 110.0,
                    "exit_reason": "TP",
                    "pnl_pct": 8.91,
                },
            ]
        )

        out = kg.KlineGui._vas_display_trades(
            trades,
            pd.Timestamp("2026-01-01"),
            pd.Timestamp("2026-01-31"),
        )

        self.assertEqual(len(out), 1)
        self.assertEqual(list(out.columns), kg.VAS_TRADE_COLUMNS)
        self.assertEqual(out.loc[0, "side"], "long")
        self.assertEqual(out.loc[0, "holding_days"], 3)

    def test_va_trend_chart_draws_state_distribution(self) -> None:
        bars = pd.DataFrame(
            [
                {
                    "Date": pd.Timestamp("2026-01-01"),
                    "Open": 100.0,
                    "High": 102.0,
                    "Low": 99.0,
                    "Close": 101.0,
                    "Volume": 100,
                    "trend_state": "ranging",
                    "latest_support": pd.NA,
                    "latest_resistance": pd.NA,
                    "active_level": pd.NA,
                },
                {
                    "Date": pd.Timestamp("2026-01-02"),
                    "Open": 101.0,
                    "High": 106.0,
                    "Low": 100.0,
                    "Close": 105.0,
                    "Volume": 120,
                    "trend_state": "bullish",
                    "latest_support": 98.0,
                    "latest_resistance": 104.0,
                    "active_level": 104.0,
                },
                {
                    "Date": pd.Timestamp("2026-01-03"),
                    "Open": 105.0,
                    "High": 106.0,
                    "Low": 96.0,
                    "Close": 97.0,
                    "Volume": 130,
                    "trend_state": "bearish",
                    "latest_support": 98.0,
                    "latest_resistance": 104.0,
                    "active_level": 98.0,
                },
            ]
        )
        segments = pd.DataFrame(
            [
                {"state": "ranging", "start_date": pd.Timestamp("2026-01-01"), "end_date": pd.Timestamp("2026-01-01")},
                {"state": "bullish", "start_date": pd.Timestamp("2026-01-02"), "end_date": pd.Timestamp("2026-01-02")},
                {"state": "bearish", "start_date": pd.Timestamp("2026-01-03"), "end_date": pd.Timestamp("2026-01-03")},
            ]
        )
        fig = kg.Figure(figsize=(4, 3))
        grid = fig.add_gridspec(2, 1)
        gui = SimpleNamespace(
            va_trend_fig=fig,
            va_trend_price_ax=fig.add_subplot(grid[0, 0]),
            va_trend_volume_ax=fig.add_subplot(grid[1, 0]),
            va_trend_canvas=SimpleNamespace(draw_idle=mock.Mock()),
            va_trend_bars_df=bars,
            va_trend_segments_df=segments,
            va_trend_product_var=FakeVar("SP"),
            va_trend_period_var=FakeVar("DK"),
            va_trend_actual_product="SP",
            va_trend_x_limits=None,
            va_trend_slider=None,
        )
        for name in (
            "current_va_trend_period",
            "_va_trend_period_label",
            "_draw_va_trend_segments",
            "_draw_box_interval_candles_from_cache",
            "_draw_box_interval_volume_from_cache",
            "_draw_va_trend_level_lines",
            "_set_va_trend_x_limits",
            "_sync_va_trend_slider",
        ):
            setattr(gui, name, MethodType(getattr(kg.KlineGui, name), gui))

        kg.KlineGui.redraw_va_trend_chart(gui, reset_view=True)

        gids = [artist.get_gid() for artist in gui.va_trend_price_ax.patches]
        self.assertIn("va_trend_segment_ranging", gids)
        self.assertIn("va_trend_segment_bullish", gids)
        self.assertIn("va_trend_segment_bearish", gids)
        line_gids = [line.get_gid() for line in gui.va_trend_price_ax.lines]
        self.assertIn("va_trend_resistance_line", line_gids)
        self.assertIn("va_trend_support_line", line_gids)

    def test_range_detection_chart_draws_detected_range(self) -> None:
        bars = pd.DataFrame(
            [
                {"Date": pd.Timestamp("2026-01-01"), "Open": 100.0, "High": 103.0, "Low": 98.0, "Close": 101.0, "Volume": 100},
                {"Date": pd.Timestamp("2026-01-02"), "Open": 101.0, "High": 102.0, "Low": 97.0, "Close": 99.0, "Volume": 120},
                {"Date": pd.Timestamp("2026-01-03"), "Open": 99.0, "High": 103.0, "Low": 98.0, "Close": 102.0, "Volume": 130},
                {"Date": pd.Timestamp("2026-01-04"), "Open": 103.0, "High": 107.0, "Low": 102.0, "Close": 106.0, "Volume": 180},
            ]
        )
        ranges = pd.DataFrame(
            [
                {
                    "range_id": "R001",
                    "start_date": pd.Timestamp("2026-01-01"),
                    "end_date": pd.Timestamp("2026-01-03"),
                    "bar_count": 3,
                    "range_high": 103.0,
                    "range_low": 97.0,
                    "range_width": 6.0,
                    "width_pct": 5.88,
                    "width_atr": 1.2,
                    "avg_adx": 12.0,
                    "last_adx": 10.0,
                    "top_touch_count": 2,
                    "bottom_touch_count": 1,
                    "volume_sum": 350,
                    "obv_change": 30,
                    "bias": kg.rdt.RANGE_BIAS_ACCUMULATION,
                    "breakout_direction": kg.rdt.RANGE_BREAKOUT_UP,
                    "breakout_date": pd.Timestamp("2026-01-04"),
                    "breakout_close": 106.0,
                    "score": 80.0,
                }
            ],
            columns=kg.rdt.RANGE_DETECTION_RANGE_COLUMNS,
        )
        fig = kg.Figure(figsize=(4, 3))
        grid = fig.add_gridspec(2, 1)
        gui = SimpleNamespace(
            range_detection_fig=fig,
            range_detection_price_ax=fig.add_subplot(grid[0, 0]),
            range_detection_volume_ax=fig.add_subplot(grid[1, 0]),
            range_detection_canvas=SimpleNamespace(draw_idle=mock.Mock()),
            range_detection_bars_df=bars,
            range_detection_ranges_df=ranges,
            range_detection_selected_index=0,
            range_detection_product_var=FakeVar("SP"),
            range_detection_actual_product="SP",
            range_detection_x_limits=None,
            range_detection_slider=None,
        )
        for name in (
            "_draw_range_detection_ranges",
            "_draw_box_interval_candles_from_cache",
            "_draw_box_interval_volume_from_cache",
            "_set_range_detection_x_limits",
            "_sync_range_detection_slider",
        ):
            setattr(gui, name, MethodType(getattr(kg.KlineGui, name), gui))
        gui._range_detection_x_for_timestamp = kg.KlineGui._range_detection_x_for_timestamp

        kg.KlineGui.redraw_range_detection_chart(gui, reset_view=True)

        gids = [artist.get_gid() for artist in gui.range_detection_price_ax.patches]
        self.assertIn("range_detection_range_span", gids)
        self.assertIn("range_detection_selected_range_span", gids)
        line_gids = [line.get_gid() for line in gui.range_detection_price_ax.lines]
        self.assertIn("range_detection_range_high_line", line_gids)
        self.assertIn("range_detection_range_low_line", line_gids)
        collection_gids = [artist.get_gid() for artist in gui.range_detection_price_ax.collections]
        self.assertIn("range_detection_breakout_marker", collection_gids)

    def test_box_interval_right_click_selects_row_and_opens_context_menu(self) -> None:
        tree = FakeTree("2")
        menu = FakeMenu()
        gui = SimpleNamespace(
            box_interval_tree=tree,
            box_interval_context_menu=menu,
            box_interval_context_row_id="",
            box_interval_status_var=FakeVar(),
        )
        event = SimpleNamespace(y=10, x_root=100, y_root=200)
        result = kg.KlineGui.on_box_interval_tree_right_click(gui, event)
        self.assertEqual(result, "break")
        self.assertEqual(tree.selection(), ("2",))
        self.assertEqual(tree.focus(), "2")
        self.assertEqual(gui.box_interval_context_row_id, "2")
        self.assertEqual(menu.states[0], kg.tk.NORMAL)
        self.assertEqual(menu.popup_args, (100, 200))
        self.assertTrue(menu.released)

    def test_copy_box_interval_row_text_uses_headings_and_formatted_values(self) -> None:
        tree = FakeTree()
        tree.headings = {
            "market_date": "日期",
            "display_start": "箱體開始",
            "display_end": "箱體結束",
            "range_high": "箱頂",
            "range_low": "箱底",
        }
        clipboard: list[str] = []
        gui = SimpleNamespace(
            box_interval_tree=tree,
            box_interval_context_row_id="0",
            box_interval_status_var=FakeVar(),
            box_interval_df=pd.DataFrame(
                [
                    {
                        "market_date": pd.Timestamp("2026-07-22"),
                        "display_start": pd.Timestamp("2026-07-21 21:00"),
                        "display_end": pd.Timestamp("2026-07-22 03:00"),
                        "range_high": 7561.0,
                        "range_low": 7541.75,
                    }
                ],
                columns=kg.dts.BOX_INTERVAL_DIAGNOSTIC_COLUMNS,
            ),
            clipboard_clear=lambda: clipboard.clear(),
            clipboard_append=lambda text: clipboard.append(text),
        )
        gui._selected_box_interval_context_row_id = lambda: kg.KlineGui._selected_box_interval_context_row_id(gui)
        gui._box_interval_row_text = lambda row_id: kg.KlineGui._box_interval_row_text(gui, row_id)
        gui._format_day_trade_box_interval_cell = kg.KlineGui._format_day_trade_box_interval_cell
        result = kg.KlineGui.copy_box_interval_row_text(gui)
        self.assertEqual(result, "break")
        self.assertEqual(len(clipboard), 1)
        self.assertIn("日期: 2026-07-22", clipboard[0])
        self.assertIn("箱體開始: 2026-07-21 21:00", clipboard[0])
        self.assertIn("箱體結束: 2026-07-22 03:00", clipboard[0])
        self.assertIn("箱頂: 7,561.00", clipboard[0])
        self.assertIn("箱底: 7,541.75", clipboard[0])
        self.assertIn("已複製箱體資料第 1 筆", gui.box_interval_status_var.get())

    def test_copy_box_interval_row_text_handles_empty_selection(self) -> None:
        clipboard: list[str] = []
        gui = SimpleNamespace(
            box_interval_tree=FakeTree(),
            box_interval_context_row_id="",
            box_interval_status_var=FakeVar(),
            box_interval_df=pd.DataFrame(columns=kg.dts.BOX_INTERVAL_DIAGNOSTIC_COLUMNS),
            clipboard_clear=lambda: clipboard.clear(),
            clipboard_append=lambda text: clipboard.append(text),
        )
        gui._selected_box_interval_context_row_id = lambda: kg.KlineGui._selected_box_interval_context_row_id(gui)
        gui._box_interval_row_text = lambda row_id: kg.KlineGui._box_interval_row_text(gui, row_id)
        result = kg.KlineGui.copy_box_interval_row_text(gui)
        self.assertEqual(result, "break")
        self.assertEqual(clipboard, [])
        self.assertIn("請先選取箱體資料", gui.box_interval_status_var.get())


    def test_box_interval_backtest_right_click_selects_row_and_opens_context_menu(self) -> None:
        tree = FakeTree("1")
        menu = FakeMenu()
        gui = SimpleNamespace(
            box_interval_backtest_tree=tree,
            box_interval_backtest_context_menu=menu,
            box_interval_backtest_context_row_id="",
            box_interval_status_var=FakeVar(),
        )
        event = SimpleNamespace(y=12, x_root=101, y_root=202)
        result = kg.KlineGui.on_box_interval_backtest_tree_right_click(gui, event)
        self.assertEqual(result, "break")
        self.assertEqual(tree.selection(), ("1",))
        self.assertEqual(tree.focus(), "1")
        self.assertEqual(gui.box_interval_backtest_context_row_id, "1")
        self.assertEqual(menu.states[0], kg.tk.NORMAL)
        self.assertEqual(menu.popup_args, (101, 202))
        self.assertTrue(menu.released)

    def test_copy_box_interval_backtest_row_text_uses_headings_and_formatted_values(self) -> None:
        tree = FakeTree()
        tree.headings = {
            "market_date": "來源箱體日期",
            "signal_boundary": "訊號邊界",
            "signal_pattern": "訊號型態",
            "signal_level": "訊號價",
            "entry_date": "進場時間",
            "side": "方向",
            "entry_price": "進場價",
            "tp_level": "TP",
            "sl_level": "SL",
            "pnl": "損益",
        }
        clipboard: list[str] = []
        gui = SimpleNamespace(
            box_interval_backtest_tree=tree,
            box_interval_backtest_context_row_id="0",
            box_interval_status_var=FakeVar(),
            box_interval_backtest_df=pd.DataFrame(
                [
                    {
                        "strategy": "false_break_return",
                        "box_index": 0,
                        "market_date": pd.Timestamp("2026-07-21"),
                        "display_start": pd.Timestamp("2026-07-21 21:00"),
                        "display_end": pd.Timestamp("2026-07-22 03:00"),
                        "trade_start": pd.Timestamp("2026-07-22 21:00"),
                        "trade_end": pd.Timestamp("2026-07-23 03:00"),
                        "side": "short",
                        "signal_boundary": "box_top",
                        "signal_pattern": "false_breakout",
                        "signal_level": 7550.5,
                        "entry_date": pd.Timestamp("2026-07-23 01:00"),
                        "entry_price": 7547.5,
                        "exit_date": pd.Timestamp("2026-07-23 03:00"),
                        "exit_price": 7536.75,
                        "tp_level": pd.NA,
                        "sl_level": 7550.5,
                        "exit_reason": "TRADE_SESSION_CLOSE",
                        "pnl": 10.75,
                        "pnl_pct": 0.14,
                    }
                ],
                columns=kg.dts.BOX_INTERVAL_BACKTEST_COLUMNS,
            ),
            clipboard_clear=lambda: clipboard.clear(),
            clipboard_append=lambda text: clipboard.append(text),
        )
        gui._selected_box_interval_backtest_context_row_id = (
            lambda: kg.KlineGui._selected_box_interval_backtest_context_row_id(gui)
        )
        gui._box_interval_backtest_row_text = lambda row_id: kg.KlineGui._box_interval_backtest_row_text(gui, row_id)
        gui._format_box_interval_backtest_cell = kg.KlineGui._format_box_interval_backtest_cell
        result = kg.KlineGui.copy_box_interval_backtest_row_text(gui)
        self.assertEqual(result, "break")
        self.assertEqual(len(clipboard), 1)
        self.assertIn("來源箱體日期: 2026-07-21", clipboard[0])
        self.assertIn("訊號邊界: 箱頂", clipboard[0])
        self.assertIn("訊號型態: 假突破", clipboard[0])
        self.assertIn("訊號價: 7,550.50", clipboard[0])
        self.assertIn("進場時間: 2026-07-23 01:00", clipboard[0])
        self.assertIn("進場價: 7,547.50", clipboard[0])
        self.assertIn("TP: ", clipboard[0])
        self.assertIn("SL: 7,550.50", clipboard[0])
        self.assertIn("損益: 10.75", clipboard[0])
        self.assertIn("已複製回測交易第 1 筆", gui.box_interval_status_var.get())

    def test_copy_box_interval_backtest_row_text_handles_empty_selection(self) -> None:
        clipboard: list[str] = []
        gui = SimpleNamespace(
            box_interval_backtest_tree=FakeTree(),
            box_interval_backtest_context_row_id="",
            box_interval_status_var=FakeVar(),
            box_interval_backtest_df=pd.DataFrame(columns=kg.dts.BOX_INTERVAL_BACKTEST_COLUMNS),
            clipboard_clear=lambda: clipboard.clear(),
            clipboard_append=lambda text: clipboard.append(text),
        )
        gui._selected_box_interval_backtest_context_row_id = (
            lambda: kg.KlineGui._selected_box_interval_backtest_context_row_id(gui)
        )
        gui._box_interval_backtest_row_text = lambda row_id: kg.KlineGui._box_interval_backtest_row_text(gui, row_id)
        result = kg.KlineGui.copy_box_interval_backtest_row_text(gui)
        self.assertEqual(result, "break")
        self.assertEqual(clipboard, [])
        self.assertIn("請先選取回測交易資料", gui.box_interval_status_var.get())

    def test_box_interval_backtest_entry_specs_include_all_entries_without_selection(self) -> None:
        dates = pd.Series(pd.to_datetime(["2026-07-23 01:00", "2026-07-23 02:00", "2026-07-23 03:00"]))
        gui = SimpleNamespace(
            box_interval_backtest_df=pd.DataFrame(
                [
                    {"side": "short", "entry_date": pd.Timestamp("2026-07-23 01:00"), "entry_price": 7547.5},
                    {
                        "side": "long",
                        "strategy": "breakout_retest",
                        "entry_date": pd.Timestamp("2026-07-23 02:00"),
                        "entry_price": 7541.75,
                    },
                ]
            ),
            box_interval_backtest_selected_index=None,
            _box_interval_x_for_timestamp=kg.KlineGui._box_interval_x_for_timestamp,
        )
        specs = kg.KlineGui._box_interval_backtest_entry_specs(gui, dates)
        self.assertEqual(len(specs), 2)
        self.assertEqual([spec["side"] for spec in specs], ["short", "long"])
        self.assertEqual(specs[1]["y"], 7541.75)
        self.assertFalse(any(spec["selected"] for spec in specs))

    def test_draw_box_interval_backtest_markers_keeps_all_entries_with_selected_detail(self) -> None:
        dates = pd.Series(pd.to_datetime(["2026-07-23 01:00", "2026-07-23 02:00", "2026-07-23 03:00"]))
        trades = pd.DataFrame(
            [
                {
                    "side": "short",
                    "strategy": "false_break_return",
                    "signal_boundary": "box_top",
                    "signal_pattern": "false_breakout",
                    "entry_date": pd.Timestamp("2026-07-23 01:00"),
                    "entry_price": 7547.5,
                    "exit_date": pd.Timestamp("2026-07-23 03:00"),
                    "exit_price": 7536.75,
                    "tp_level": pd.NA,
                    "sl_level": 7550.5,
                },
                {
                    "side": "long",
                    "strategy": "false_break_reverse",
                    "signal_boundary": "box_bottom",
                    "signal_pattern": "false_breakdown",
                    "entry_date": pd.Timestamp("2026-07-23 02:00"),
                    "entry_price": 7542.0,
                    "exit_date": pd.Timestamp("2026-07-23 03:00"),
                    "exit_price": 7548.0,
                    "tp_level": 7561.0,
                    "sl_level": 7541.75,
                },
            ]
        )
        gui = SimpleNamespace(
            box_interval_backtest_df=trades,
            box_interval_backtest_selected_index=1,
            box_interval_backtest_artists=[],
            _box_interval_x_for_timestamp=kg.KlineGui._box_interval_x_for_timestamp,
        )
        gui._box_interval_backtest_entry_specs = lambda dates_arg: kg.KlineGui._box_interval_backtest_entry_specs(
            gui, dates_arg
        )
        gui._selected_box_interval_backtest_trade = lambda: kg.KlineGui._selected_box_interval_backtest_trade(gui)
        fig = kg.Figure(figsize=(4, 3))
        ax = fig.add_subplot(111)
        kg.KlineGui._draw_box_interval_backtest_markers(gui, ax, {"dates": dates})
        gids = [artist.get_gid() for artist in gui.box_interval_backtest_artists]
        self.assertIn("box_interval_backtest_entries", gids)
        self.assertIn("box_interval_backtest_selected_entry", gids)
        self.assertIn("box_interval_backtest_selected_signal", gids)
        self.assertIn("box_interval_backtest_exit", gids)
        self.assertIn("box_interval_backtest_tp_sl", gids)
        selected_signal = next(
            artist
            for artist in gui.box_interval_backtest_artists
            if artist.get_gid() == "box_interval_backtest_selected_signal"
        )
        self.assertIn("假突破反向", selected_signal.get_text())


class StrategyEngineGuiTests(unittest.TestCase):
    def test_active_chart_builder_initializes_both_engine_controls(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_chart_tab)
        self.assertIn(
            "self.strategy_engine_var = tk.StringVar(value=so.STRATEGY_ENGINE_V2)",
            source,
        )
        self.assertIn("value=so.STRATEGY_ENGINE_V2", source)
        self.assertIn("value=so.STRATEGY_ENGINE_LEGACY", source)

    def test_current_strategy_engine_defaults_to_v2(self) -> None:
        gui = SimpleNamespace()
        self.assertEqual(
            kg.KlineGui.current_strategy_engine(gui),
            so.STRATEGY_ENGINE_V2,
        )

    def test_engine_change_clears_cache_and_invalidates_requests(self) -> None:
        gui = SimpleNamespace(
            strategy_engine_var=FakeVar("legacy"),
            strategy_request_id=4,
            strategy_cache={"old": object()},
            strategy_results={"BOX": object()},
            strategy_loading={"BOX"},
            strategy_status_var=FakeVar(),
            schedule_strategy_load=mock.Mock(),
        )
        gui.current_strategy_engine = lambda: kg.KlineGui.current_strategy_engine(gui)
        kg.KlineGui.on_strategy_engine_change(gui)
        self.assertEqual(gui.strategy_request_id, 5)
        self.assertEqual(gui.strategy_cache, {})
        self.assertEqual(gui.strategy_results, {})
        self.assertEqual(gui.strategy_loading, set())
        self.assertIn("LEGACY", gui.strategy_status_var.get())
        gui.schedule_strategy_load.assert_called_once()

    def test_recent_entry_job_passes_snapshotted_engine(self) -> None:
        gui = SimpleNamespace(
            recent_entries_progress_queue=queue.Queue(),
            recent_entries_stop_requested=False,
        )
        with mock.patch(
            "kline_gui.res.scan_recent_entries",
            return_value=pd.DataFrame(),
        ) as scan:
            kg.KlineGui._run_recent_entries_scan_job(
                gui,
                7,
                {"SP": {}},
                [{"product": "SP", "strategy": "BOX"}],
                1,
                None,
                None,
                "v2",
            )
        self.assertEqual(scan.call_args.kwargs["strategy_engine"], "v2")

    def test_day_trade_htf_passes_snapshotted_engine(self) -> None:
        gui = SimpleNamespace(
            box_configs={"SP": {}},
            day_trade_opt_max_source_matches=lambda *args, **kwargs: False,
            strategy_param_path=lambda strategy, product: Path("unused.txt"),
        )
        gui.normalize_day_trade_htf_strategy = (
            lambda value: str(value)
        )
        trades = pd.DataFrame(columns=so.STANDARD_COLUMNS)
        with (
            mock.patch("kline_gui.read_strategy_config_file", return_value={}),
            mock.patch(
                "kline_gui.so.load_strategy_overlays",
                return_value={
                    "BOX": so.StrategyRunResult("BOX", trades)
                },
            ) as load,
        ):
            result = kg.KlineGui.build_day_trade_direction_events(
                gui,
                product="SP",
                actual_product="ES=F",
                end_ts=None,
                cfg={
                    "higher_timeframe_strategy": "BOX",
                    "higher_timeframe_entry_mode": "retest",
                    "_strategy_engine": "v2",
                },
            )
        self.assertTrue(result.empty)
        self.assertEqual(load.call_args.kwargs["engine"], "v2")


class OptEngineGuiTests(unittest.TestCase):
    def test_opt_builder_defaults_to_v2_and_keeps_legacy_fallback(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_opt_tab)
        self.assertIn('self.opt_engine_var = tk.StringVar(value="V2")', source)
        self.assertIn('values=("V2", "Legacy")', source)

    def test_opt_job_passes_snapshotted_engine_to_optimizer(self) -> None:
        source = inspect.getsource(kg.KlineGui._run_opt_scan_job)
        self.assertIn("engine=engine", source)

    def test_opt_results_resolve_compact_case_trade_file(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            case_dir = Path(raw) / "runs" / "mode" / "5pct"
            case_dir.mkdir(parents=True)
            trades_path = case_dir / "all_symbols_trades.csv"
            pd.DataFrame(
                [{"entry_date": "2026-01-01", "pnl_pct": 1.0}]
            ).to_csv(trades_path, index=False)
            row = pd.Series({"boxed_output_dir": str(case_dir)})
            gui = SimpleNamespace()
            resolved = kg.KlineGui._opt_result_trades_path(gui, row)
        self.assertEqual(resolved, trades_path)


class CapitalSmartActiveWindowGuiTests(unittest.TestCase):
    def _bind_market_smart_methods(self, gui: SimpleNamespace, *names: str) -> None:
        for name in names:
            setattr(gui, name, MethodType(getattr(kg.KlineGui, name), gui))

    def test_default_window_ends_24_hours_later(self) -> None:
        now = pd.Timestamp("2026-07-29 08:15:30", tz="Asia/Taipei")
        self.assertEqual(
            kg.default_smart_order_active_until(now),
            "2026-07-30 08:15:30",
        )

    def test_immediate_option_is_available_only_for_active_start(self) -> None:
        now = pd.Timestamp("2026-07-29 08:15:30", tz="Asia/Taipei")
        start_options = kg.smart_order_active_time_options(
            now,
            selected_values=(kg.SMART_ORDER_TIME_IMMEDIATE_LABEL,),
            include_immediate=True,
        )
        end_options = kg.smart_order_active_time_options(
            now,
            selected_values=(kg.SMART_ORDER_TIME_IMMEDIATE_LABEL,),
        )
        self.assertEqual(start_options.count(kg.SMART_ORDER_TIME_IMMEDIATE_LABEL), 1)
        self.assertNotIn(kg.SMART_ORDER_TIME_IMMEDIATE_LABEL, end_options)

    def test_resolve_window_supports_immediate_and_rejects_invalid_range(self) -> None:
        active_from, active_until = kg.resolve_smart_order_active_window(
            kg.SMART_ORDER_TIME_IMMEDIATE_LABEL,
            "2026-07-30 08:00:00",
            now="2026-07-29 08:00:00",
        )
        self.assertEqual(active_from, "2026-07-29 08:00:00")
        self.assertEqual(active_until, "2026-07-30 08:00:00")
        with self.assertRaises(ValueError):
            kg.resolve_smart_order_active_window(
                "2026-07-30 08:00:00",
                "2026-07-30 08:00:00",
            )

    def test_capital_smart_builder_has_independent_entry_and_exit_controls(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_capital_monitor_tab)
        for name in (
            "capital_smart_exit_active_from_combo",
            "capital_smart_exit_active_until_combo",
            "capital_smart_entry_active_from_combo",
            "capital_smart_entry_active_until_combo",
        ):
            self.assertIn(name, source)
        self.assertIn('text="有效開始"', source)
        self.assertIn('text="有效結束"', source)

    def test_smart_order_builders_store_active_window(self) -> None:
        entry_source = inspect.getsource(kg.KlineGui._build_capital_smart_entry_from_form)
        exit_source = inspect.getsource(kg.KlineGui.build_capital_smart_exit)
        exit_settings_source = inspect.getsource(kg.KlineGui._capital_smart_exit_settings_from_form)
        self.assertIn("resolve_smart_order_active_window", entry_source)
        self.assertIn("resolve_smart_order_active_window", exit_settings_source)
        self.assertIn("active_from=active_from", entry_source)
        self.assertIn("active_until=active_until", entry_source)
        self.assertIn("stop_at=active_until", entry_source)
        self.assertIn('active_from=str(settings["active_from"])', exit_source)
        self.assertIn('active_until=str(settings["active_until"])', exit_source)
        self.assertIn('stop_at=str(settings["active_until"])', exit_source)
        self.assertIn("auto_close_ts >= pd.Timestamp(active_until)", exit_settings_source)

    def test_market_smart_entry_exit_tab_and_hooks_exist(self) -> None:
        monitor_source = inspect.getsource(kg.KlineGui._build_capital_monitor_tab)
        tab_source = inspect.getsource(kg.KlineGui._build_capital_market_smart_entry_exit_tab)
        trigger_source = inspect.getsource(kg.KlineGui.handle_capital_smart_entry_trigger)
        poll_source = inspect.getsource(kg.KlineGui.poll_capital_smart_entry_order)
        auto_source = inspect.getsource(kg.KlineGui._auto_arm_capital_market_smart_exit_for_entry)

        self.assertIn('text="市價智慧進場出場"', monitor_source)
        self.assertIn("capital_market_smart_campaign_tree", tab_source)
        self.assertIn("handle_capital_market_smart_entry_triggered", trigger_source)
        self.assertIn("handle_capital_market_smart_entry_order_accepted", poll_source)
        self.assertIn("handle_capital_market_smart_entry_order_failed", poll_source)
        self.assertIn("confirm=False", auto_source)
        self.assertIn('"AUTO_EXIT_ARMED"', auto_source)

    def test_market_smart_feature_change_refreshes_states(self) -> None:
        gui = SimpleNamespace(refresh_capital_smart_feature_states=mock.Mock())

        kg.KlineGui.on_capital_market_smart_feature_change(gui)

        gui.refresh_capital_smart_feature_states.assert_called_once_with()

    def test_market_smart_form_uses_independent_draft_vars_and_one_direction(self) -> None:
        variable_source = inspect.getsource(kg.KlineGui._init_capital_ui_vars)
        tab_source = inspect.getsource(kg.KlineGui._build_capital_market_smart_entry_exit_tab)

        self.assertIn("self.capital_smart_entry_product_var = tk.StringVar", variable_source)
        self.assertIn("self.capital_market_smart_entry_product_var = tk.StringVar", variable_source)
        self.assertIn("self.capital_market_smart_exit_tp_var = tk.StringVar", variable_source)
        self.assertIn("textvariable=self.capital_market_smart_entry_product_var", tab_source)
        self.assertIn("textvariable=self.capital_market_smart_exit_tp_var", tab_source)
        self.assertNotIn("textvariable=self.capital_smart_entry_product_var", tab_source)
        self.assertNotIn("textvariable=self.capital_smart_tp_var", tab_source)
        self.assertIn("MARKET_SMART_ENTRY_BREAKOUT_LABEL", tab_source)
        self.assertIn("MARKET_SMART_ENTRY_BREAKDOWN_LABEL", tab_source)
        self.assertIn("capital_market_smart_contract_summary_var", tab_source)

    def test_market_smart_protection_must_cover_entry_and_time_close(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-guard",
            real_trade=False,
            login_id="LOGIN",
            account_type="OF",
            full_account="OF000001",
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            entry_side=kg.ctm.SIDE_LONG,
            position_side=kg.ctm.SIDE_LONG,
            qty=2,
            active_from="2026-09-01 09:00:00",
            active_until="2026-09-01 10:00:00",
            stop_at="2026-09-01 10:00:00",
        )
        base_template = {
            "tp_enabled": True,
            "sl_enabled": True,
            "time_close_enabled": False,
            "tp_price": 28200,
            "sl_price": 28000,
            "auto_close_at": "",
            "active_from": "2026-09-01 08:00:00",
            "active_until": "2026-09-01 11:00:00",
            "trade_type": "ROD",
            "day_trade": False,
            "reserved": False,
            "check_interval_seconds": 60,
        }
        gui = SimpleNamespace(
            latest_capital_smart_completed_bar=mock.Mock(return_value="2026-09-01 08:00:00")
        )
        self._bind_market_smart_methods(gui, "build_capital_market_smart_exit_from_template")

        valid = kg.KlineGui.validate_capital_market_smart_protection(
            gui, entry, dict(base_template), now="2026-09-01 08:30:00"
        )
        ends_too_early = kg.KlineGui.validate_capital_market_smart_protection(
            gui,
            entry,
            {**base_template, "active_until": entry.active_until},
            now="2026-09-01 08:30:00",
        )
        close_before_entry_ends = kg.KlineGui.validate_capital_market_smart_protection(
            gui,
            entry,
            {
                **base_template,
                "time_close_enabled": True,
                "auto_close_at": "2026-09-01 09:30:00",
            },
            now="2026-09-01 08:30:00",
        )

        self.assertEqual(valid, "")
        self.assertTrue(ends_too_early)
        self.assertTrue(close_before_entry_ends)

    def test_market_smart_exit_from_template_uses_entry_context_and_mkt_close(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-1",
            real_trade=True,
            login_id="LOGIN",
            account_type="OF",
            full_account="OF000001",
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            entry_side=kg.ctm.SIDE_SHORT,
            position_side=kg.ctm.SIDE_SHORT,
            qty=2,
            check_interval_seconds=60,
            trade_type="ROD",
        )
        template = {
            "tp_enabled": True,
            "sl_enabled": True,
            "time_close_enabled": False,
            "tp_price": 28000,
            "sl_price": 28200,
            "auto_close_at": "",
            "active_from": kg.SMART_ORDER_TIME_IMMEDIATE_LABEL,
            "active_until": "2026-07-30 10:00:00",
            "trade_type": "ROD",
            "day_trade": False,
            "check_interval_seconds": 10,
            "reserved": False,
        }
        gui = SimpleNamespace(latest_capital_smart_completed_bar=mock.Mock(return_value="2026-07-29 09:00:00"))

        smart_exit, error = kg.KlineGui.build_capital_market_smart_exit_from_template(
            gui,
            entry,
            template,
            now="2026-07-29 10:00:00",
        )

        self.assertEqual(error, "")
        self.assertIsNotNone(smart_exit)
        assert smart_exit is not None
        self.assertEqual(smart_exit.position_side, kg.ctm.SIDE_SHORT)
        self.assertEqual(smart_exit.qty, 2)
        self.assertEqual(smart_exit.login_id, entry.login_id)
        self.assertEqual(smart_exit.account_type, entry.account_type)
        self.assertEqual(smart_exit.full_account, entry.full_account)
        self.assertEqual(smart_exit.product, entry.product)
        self.assertEqual(smart_exit.capital_symbol, entry.capital_symbol)
        self.assertEqual(smart_exit.exchange_no, entry.exchange_no)
        self.assertEqual(smart_exit.settle_ym, entry.settle_ym)
        self.assertEqual(smart_exit.check_interval_seconds, 10)
        self.assertEqual(smart_exit.last_checked_bar, "2026-07-29 09:00:00")
        request = kg.ctm.build_smart_exit_close_order(smart_exit)
        self.assertEqual(request.price_type, kg.ctm.PRICE_TYPE_MKT)
        self.assertEqual(request.new_close, "close")
        self.assertEqual(request.side, "buy")

    def test_market_smart_auto_exit_is_armed_after_entry_accept(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-1",
            real_trade=True,
            login_id="LOGIN",
            account_type="OF",
            full_account="OF000001",
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            entry_side=kg.ctm.SIDE_LONG,
            position_side=kg.ctm.SIDE_LONG,
            qty=1,
            check_interval_seconds=30,
        )
        event = kg.ctm.CapitalSmartEntryEvent(
            smart_entry_id=entry.id,
            product="MNQ",
            entry_side=kg.ctm.SIDE_LONG,
            qty=1,
            trigger_reason=kg.ctm.SMART_ENTRY_TRIGGER_BREAKOUT,
            trigger_price=28100,
        )
        template = {
            "tp_enabled": True,
            "sl_enabled": True,
            "time_close_enabled": False,
            "tp_price": 28200,
            "sl_price": 28000,
            "auto_close_at": "",
            "active_from": kg.SMART_ORDER_TIME_IMMEDIATE_LABEL,
            "active_until": "2026-12-30 10:00:00",
            "trade_type": "ROD",
            "day_trade": False,
            "reserved": False,
        }
        captured: list[kg.ctm.CapitalSmartExit] = []

        def activate(smart_exit, **_kwargs):
            captured.append(smart_exit)
            gui.capital_smart_exits[smart_exit.id] = smart_exit
            return True

        gui = SimpleNamespace(
            capital_market_smart_campaigns={
                "campaign-1": {
                    "id": "campaign-1",
                    "status": "entry_order_accepted",
                    "entry_id": entry.id,
                    "exit_id": "",
                    "exit_template": template,
                }
            },
            capital_market_smart_entry_to_campaign={entry.id: "campaign-1"},
            capital_market_smart_selected_campaign_id="campaign-1",
            capital_market_smart_status_var=FakeVar(),
            capital_smart_exits={},
            capital_smart_entries={entry.id: entry},
            latest_capital_smart_completed_bar=mock.Mock(return_value="2026-07-29 09:00:00"),
            _activate_capital_smart_exit_order=mock.Mock(side_effect=activate),
            refresh_capital_market_smart_campaign_list=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            record_capital_flow_event=mock.Mock(),
            capital_log=mock.Mock(),
        )
        self._bind_market_smart_methods(
            gui,
            "_ensure_capital_market_smart_campaign_state",
            "_capital_market_smart_campaign_for_entry",
            "_update_capital_market_smart_campaign",
            "_market_smart_campaign_status_label",
            "build_capital_market_smart_exit_from_template",
            "smart_exit_feature_summary",
        )

        smart_exit = kg.KlineGui._auto_arm_capital_market_smart_exit_for_entry(
            gui,
            entry,
            event,
            real_trade=True,
            accepted_message="OK",
        )

        self.assertIsNotNone(smart_exit)
        self.assertEqual(captured, [smart_exit])
        self.assertEqual(gui.capital_market_smart_campaigns["campaign-1"]["status"], "auto_exit_armed")
        self.assertEqual(gui.capital_market_smart_campaigns["campaign-1"]["exit_id"], smart_exit.id)
        request = kg.ctm.build_smart_exit_close_order(smart_exit)
        self.assertEqual(request.price_type, kg.ctm.PRICE_TYPE_MKT)
        self.assertEqual(request.new_close, "close")
        gui.record_capital_flow_event.assert_any_call(
            "market_smart_entry_exit",
            "AUTO_EXIT_ARMED",
            smart_order=smart_exit,
            status="armed",
            flow_id="market_smart_entry_exit:campaign-1",
            rule_id="campaign-1",
            message="OK",
            details=mock.ANY,
        )

    def test_real_entry_accept_waits_for_position_without_arming_exit(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-wait",
            real_trade=True,
            product="MNQ",
            entry_side=kg.ctm.SIDE_LONG,
            position_side=kg.ctm.SIDE_LONG,
            qty=2,
        )
        event = kg.ctm.CapitalSmartEntryEvent(
            smart_entry_id=entry.id,
            product=entry.product,
            entry_side=kg.ctm.SIDE_LONG,
            qty=entry.qty,
        )
        gui = SimpleNamespace(
            capital_market_smart_campaigns={
                "campaign-wait": {
                    "id": "campaign-wait",
                    "status": "entry_triggered",
                    "entry_id": entry.id,
                    "exit_id": "",
                    "exit_template": {"active_until": "2099-01-01 00:00:00"},
                }
            },
            capital_market_smart_entry_to_campaign={entry.id: "campaign-wait"},
            capital_market_smart_selected_campaign_id="campaign-wait",
            capital_market_smart_status_var=FakeVar(),
            capital_smart_entries={entry.id: entry},
            capital_smart_exits={},
            refresh_capital_market_smart_campaign_list=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            record_capital_flow_event=mock.Mock(),
            schedule_capital_market_smart_position_poll=mock.Mock(),
        )
        self._bind_market_smart_methods(
            gui,
            "_ensure_capital_market_smart_campaign_state",
            "_capital_market_smart_campaign_for_entry",
            "_update_capital_market_smart_campaign",
            "_market_smart_campaign_status_label",
        )
        order_result = SimpleNamespace(code=0, message="OK", order_message="accepted")

        kg.KlineGui.handle_capital_market_smart_entry_order_accepted(
            gui, entry, event, order_result
        )

        campaign = gui.capital_market_smart_campaigns["campaign-wait"]
        self.assertEqual(campaign.status, "waiting_position")
        self.assertTrue(campaign.accepted_at)
        self.assertEqual(gui.capital_smart_exits, {})
        gui.schedule_capital_market_smart_position_poll.assert_called_once_with(
            kg.MARKET_SMART_POSITION_FAST_POLL_MS
        )
        self.assertEqual(
            [call.args[1] for call in gui.record_capital_flow_event.call_args_list],
            ["ENTRY_ORDER_ACCEPTED", "WAITING_POSITION"],
        )

    def test_waiting_position_arms_exit_once_when_position_appears(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-position",
            real_trade=True,
            login_id="LOGIN",
            account_type="OF",
            full_account="OF000001",
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            entry_side=kg.ctm.SIDE_LONG,
            position_side=kg.ctm.SIDE_LONG,
            qty=3,
        )
        smart_exit = kg.ctm.CapitalSmartExit(id="exit-position", qty=3)
        gui = SimpleNamespace(
            capital_market_smart_campaigns={
                "campaign-position": {
                    "id": "campaign-position",
                    "status": "waiting_position",
                    "entry_id": entry.id,
                    "exit_id": "",
                    "qty": entry.qty,
                    "exit_template": {"active_until": "2099-01-01 00:00:00"},
                }
            },
            capital_market_smart_entry_to_campaign={entry.id: "campaign-position"},
            capital_market_smart_selected_campaign_id="campaign-position",
            capital_market_smart_status_var=FakeVar(),
            capital_smart_entries={entry.id: entry},
            capital_smart_exits={},
            refresh_capital_market_smart_campaign_list=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            record_capital_flow_event=mock.Mock(),
            schedule_capital_market_smart_position_poll=mock.Mock(),
        )

        def arm_exit(*_args, **_kwargs):
            campaign = gui.capital_market_smart_campaigns["campaign-position"]
            campaign.status = "auto_exit_armed"
            campaign.exit_id = smart_exit.id
            gui.capital_smart_exits[smart_exit.id] = smart_exit
            return smart_exit

        gui._auto_arm_capital_market_smart_exit_for_entry = mock.Mock(side_effect=arm_exit)
        gui.matching_capital_position_qty = kg.KlineGui.matching_capital_position_qty
        self._bind_market_smart_methods(
            gui,
            "_ensure_capital_market_smart_campaign_state",
            "_update_capital_market_smart_campaign",
            "_market_smart_campaign_status_label",
        )
        no_position = kg.ctm.CapitalAccountSnapshotResult(ok=True, positions=[])
        position = kg.ctm.CapitalPositionRow(
            account_type=entry.account_type,
            account=kg.ctm.mask_capital_identifier(entry.full_account),
            market_type=entry.market_type,
            product=entry.capital_symbol,
            settle_ym=entry.settle_ym,
            side=entry.entry_side,
            qty="1",
        )
        with_position = kg.ctm.CapitalAccountSnapshotResult(ok=True, positions=[position])

        kg.KlineGui.reconcile_capital_market_smart_waiting_positions(gui, no_position)
        self.assertEqual(gui._auto_arm_capital_market_smart_exit_for_entry.call_count, 0)
        gui.schedule_capital_market_smart_position_poll.assert_called_with(
            kg.MARKET_SMART_POSITION_FAST_POLL_MS
        )

        kg.KlineGui.reconcile_capital_market_smart_waiting_positions(gui, with_position)
        kg.KlineGui.reconcile_capital_market_smart_waiting_positions(gui, with_position)

        campaign = gui.capital_market_smart_campaigns["campaign-position"]
        self.assertEqual(campaign.confirmed_qty, 1)
        self.assertEqual(campaign.qty, 3)
        self.assertEqual(campaign.status, "auto_exit_armed")
        self.assertEqual(gui._auto_arm_capital_market_smart_exit_for_entry.call_count, 1)

    def test_waiting_position_switches_to_slow_retry_and_expires(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-retry",
            account_type="OF",
            full_account="OF000001",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            settle_ym="202609",
            entry_side=kg.ctm.SIDE_LONG,
        )

        def make_gui(active_until: str) -> SimpleNamespace:
            gui = SimpleNamespace(
                capital_market_smart_campaigns={
                    "campaign-retry": {
                        "id": "campaign-retry",
                        "status": "waiting_position",
                        "entry_id": entry.id,
                        "exit_template": {"active_until": active_until},
                    }
                },
                capital_market_smart_entry_to_campaign={entry.id: "campaign-retry"},
                capital_market_smart_selected_campaign_id="campaign-retry",
                capital_market_smart_position_wait_started={"campaign-retry": 1.0},
                capital_market_smart_status_var=FakeVar(),
                capital_smart_entries={entry.id: entry},
                refresh_capital_market_smart_campaign_list=mock.Mock(),
                refresh_capital_smart_buttons=mock.Mock(),
                record_capital_flow_event=mock.Mock(),
                schedule_capital_market_smart_position_poll=mock.Mock(),
                matching_capital_position_qty=kg.KlineGui.matching_capital_position_qty,
                _auto_arm_capital_market_smart_exit_for_entry=mock.Mock(),
            )
            self._bind_market_smart_methods(
                gui,
                "_ensure_capital_market_smart_campaign_state",
                "_update_capital_market_smart_campaign",
                "_market_smart_campaign_status_label",
            )
            return gui

        failed_snapshot = kg.ctm.CapitalAccountSnapshotResult(
            ok=False, errors=["temporary query failure"]
        )
        slow_gui = make_gui("2099-01-01 00:00:00")
        with mock.patch.object(kg.time, "monotonic", return_value=32.0):
            kg.KlineGui.reconcile_capital_market_smart_waiting_positions(
                slow_gui, failed_snapshot
            )
        self.assertEqual(
            slow_gui.capital_market_smart_campaigns["campaign-retry"].status,
            "waiting_position_slow",
        )
        slow_gui.schedule_capital_market_smart_position_poll.assert_called_once_with(
            kg.MARKET_SMART_POSITION_SLOW_POLL_MS
        )

        expired_gui = make_gui("2000-01-01 00:00:00")
        kg.KlineGui.reconcile_capital_market_smart_waiting_positions(
            expired_gui, failed_snapshot
        )
        self.assertEqual(
            expired_gui.capital_market_smart_campaigns["campaign-retry"].status,
            "expired",
        )
        expired_gui.schedule_capital_market_smart_position_poll.assert_called_once_with(0)
        self.assertEqual(
            expired_gui.record_capital_flow_event.call_args.args[1],
            "CAMPAIGN_EXPIRED",
        )

    def test_simulated_pair_arms_exit_immediately_and_blocks_on_failure(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-sim",
            real_trade=False,
            product="MNQ",
            entry_side=kg.ctm.SIDE_LONG,
            position_side=kg.ctm.SIDE_LONG,
            qty=1,
        )
        event = kg.ctm.CapitalSmartEntryEvent(
            smart_entry_id=entry.id,
            product=entry.product,
            entry_side=entry.entry_side,
        )
        smart_exit = kg.ctm.CapitalSmartExit(id="exit-sim", real_trade=False)
        gui = SimpleNamespace(
            capital_market_smart_campaigns={
                "campaign-sim": {
                    "id": "campaign-sim",
                    "status": "armed",
                    "entry_id": entry.id,
                    "exit_template": {"active_until": "2099-01-01 00:00:00"},
                }
            },
            capital_market_smart_entry_to_campaign={entry.id: "campaign-sim"},
            capital_market_smart_selected_campaign_id="campaign-sim",
            capital_market_smart_status_var=FakeVar(),
            refresh_capital_market_smart_campaign_list=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            record_capital_flow_event=mock.Mock(),
            capital_market_smart_entry_protection_ready=mock.Mock(return_value=(True, "")),
            _auto_arm_capital_market_smart_exit_for_entry=mock.Mock(return_value=smart_exit),
        )
        self._bind_market_smart_methods(
            gui,
            "_ensure_capital_market_smart_campaign_state",
            "_capital_market_smart_campaign_for_entry",
            "_update_capital_market_smart_campaign",
            "_market_smart_campaign_status_label",
        )

        self.assertTrue(
            kg.KlineGui.handle_capital_market_smart_entry_triggered(gui, entry, event)
        )
        gui._auto_arm_capital_market_smart_exit_for_entry.assert_called_once_with(
            entry,
            event,
            real_trade=False,
            accepted_message="模擬進場觸發，自動啟用模擬智慧出場",
        )

        gui._auto_arm_capital_market_smart_exit_for_entry.reset_mock(return_value=True)
        gui._auto_arm_capital_market_smart_exit_for_entry.return_value = None
        blocked_event = kg.ctm.CapitalSmartEntryEvent(
            smart_entry_id=entry.id,
            product=entry.product,
            entry_side=entry.entry_side,
        )
        self.assertFalse(
            kg.KlineGui.handle_capital_market_smart_entry_triggered(
                gui, entry, blocked_event
            )
        )
        self.assertIn("已阻擋模擬進場", blocked_event.return_message)

    def test_disabling_paired_exit_from_standard_page_cascades_to_pair(self) -> None:
        smart_exit = kg.ctm.CapitalSmartExit(
            id="exit-disarm",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
        )
        gui = SimpleNamespace(
            capital_smart_exits={smart_exit.id: smart_exit},
            capital_smart_exit=smart_exit,
            capital_smart_selected_exit_id=smart_exit.id,
            capital_smart_last_schedule_delay_ms=None,
            capital_smart_status_var=FakeVar(),
            capital_smart_trigger_var=FakeVar(),
            capital_market_smart_campaigns={
                "campaign-disarm": {
                    "id": "campaign-disarm",
                    "entry_id": "entry-disarm",
                    "exit_id": smart_exit.id,
                }
            },
            capital_market_smart_entry_to_campaign={"entry-disarm": "campaign-disarm"},
            capital_market_smart_exit_to_campaign={smart_exit.id: "campaign-disarm"},
            capital_market_smart_selected_campaign_id="campaign-disarm",
            capital_market_smart_disarm_in_progress=set(),
            _ensure_capital_smart_exit_state=mock.Mock(),
            selected_capital_smart_exit_id=mock.Mock(return_value=smart_exit.id),
            cancel_capital_smart_exit_schedule=mock.Mock(),
            record_capital_smart_audit_event=mock.Mock(),
            sync_capital_market_smart_campaign_from_exit=mock.Mock(),
            disarm_capital_market_smart_campaign=mock.Mock(),
            refresh_capital_smart_exit_list=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            refresh_capital_smart_chart=mock.Mock(),
            capital_log=mock.Mock(),
        )
        self._bind_market_smart_methods(
            gui,
            "_ensure_capital_market_smart_campaign_state",
            "_capital_market_smart_campaign_for_exit",
        )

        kg.KlineGui.disarm_capital_smart_exit(gui, smart_exit.id)

        self.assertFalse(smart_exit.enabled)
        self.assertEqual(smart_exit.status, kg.ctm.SMART_STATUS_IDLE)
        gui.disarm_capital_market_smart_campaign.assert_called_once_with(
            "campaign-disarm"
        )
        self.assertIn(
            "delete_selected_capital_market_smart_campaign",
            inspect.getsource(kg.KlineGui.delete_selected_capital_smart_exit),
        )

    def test_market_smart_entry_order_failure_marks_campaign_error(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(id="entry-1", product="MNQ")
        event = kg.ctm.CapitalSmartEntryEvent(smart_entry_id=entry.id, product="MNQ")
        gui = SimpleNamespace(
            capital_market_smart_campaigns={
                "campaign-1": {
                    "id": "campaign-1",
                    "status": "entry_triggered",
                    "entry_id": entry.id,
                    "exit_id": "",
                    "exit_template": {},
                }
            },
            capital_market_smart_entry_to_campaign={entry.id: "campaign-1"},
            capital_market_smart_selected_campaign_id="campaign-1",
            capital_market_smart_status_var=FakeVar(),
            refresh_capital_market_smart_campaign_list=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            record_capital_flow_event=mock.Mock(),
        )
        self._bind_market_smart_methods(
            gui,
            "_ensure_capital_market_smart_campaign_state",
            "_capital_market_smart_campaign_for_entry",
            "_update_capital_market_smart_campaign",
            "_market_smart_campaign_status_label",
        )

        kg.KlineGui.handle_capital_market_smart_entry_order_failed(
            gui,
            entry,
            event,
            message="reject",
            return_code=999,
        )

        self.assertEqual(gui.capital_market_smart_campaigns["campaign-1"]["status"], "error")
        self.assertNotIn("exit_id", {k: v for k, v in gui.capital_market_smart_campaigns["campaign-1"].items() if v})
        gui.record_capital_flow_event.assert_called_once()
        self.assertEqual(gui.record_capital_flow_event.call_args.args[:2], ("market_smart_entry_exit", "CAMPAIGN_ERROR"))

    def test_new_smart_entry_ignores_stale_form_last_checked_bar(self) -> None:
        source = inspect.getsource(kg.KlineGui._build_capital_smart_entry_from_form)
        self.assertIn("smart_entry_activation_last_checked_bar", source)
        self.assertNotIn("capital_smart_entry_last_checked_var.get()", source)

    def test_smart_entry_handler_uses_event_time_and_submits_real_order(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-1",
            enabled=False,
            real_trade=True,
            status=kg.ctm.SMART_STATUS_TRIGGERED,
            product="MNQ",
        )
        event = kg.ctm.CapitalSmartEntryEvent(
            smart_entry_id=entry.id,
            product="MNQ",
            entry_side=kg.ctm.SIDE_SHORT,
            trigger_reason=kg.ctm.SMART_ENTRY_TRIGGER_BREAKDOWN,
            trigger_bar_time="2026-07-29 01:00:00",
            trigger_price=28022,
            event_time="2026-07-29 02:00:01",
        )
        gui = SimpleNamespace(
            capital_smart_entries={entry.id: entry},
            capital_smart_entry=entry,
            capital_smart_selected_entry_id="",
            _ensure_capital_smart_entry_state=mock.Mock(),
            selected_capital_smart_entry_id=mock.Mock(return_value=entry.id),
            refresh_capital_smart_entry_list=mock.Mock(),
            capital_log=mock.Mock(),
            upsert_capital_smart_entry=mock.Mock(),
            submit_capital_smart_entry_order=mock.Mock(),
        )

        kg.KlineGui.handle_capital_smart_entry_trigger(gui, event, entry_id=entry.id)

        self.assertEqual(entry.trigger_time, event.event_time)
        self.assertEqual(entry.entry_side, kg.ctm.SIDE_SHORT)
        gui.submit_capital_smart_entry_order.assert_called_once_with(event, entry_id=entry.id)

    def test_smart_entry_trigger_handler_failure_marks_rule_error(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-1",
            enabled=False,
            real_trade=True,
            status=kg.ctm.SMART_STATUS_TRIGGERED,
            product="MNQ",
        )
        event = kg.ctm.CapitalSmartEntryEvent(
            smart_entry_id=entry.id,
            product="MNQ",
            trigger_reason=kg.ctm.SMART_ENTRY_TRIGGER_BREAKDOWN,
            trigger_price=28022,
            event_time="2026-07-29 02:00:01",
        )
        gui = SimpleNamespace(
            capital_smart_entries={entry.id: entry},
            capital_smart_entry=entry,
            _ensure_capital_smart_entry_state=mock.Mock(),
            selected_capital_smart_entry_id=mock.Mock(return_value=entry.id),
            handle_capital_smart_entry_trigger=mock.Mock(side_effect=RuntimeError("handler failed")),
            upsert_capital_smart_entry=mock.Mock(),
            capital_smart_entry_status_var=FakeVar(),
            capital_log=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
        )

        with mock.patch.object(kg.ctm, "write_capital_file_log") as write_log:
            kg.KlineGui.dispatch_capital_smart_entry_trigger(gui, event, entry_id=entry.id)

        self.assertFalse(entry.enabled)
        self.assertEqual(entry.status, kg.ctm.SMART_STATUS_ERROR)
        self.assertEqual(entry.trigger_time, event.event_time)
        self.assertIn("觸發處理失敗", gui.capital_smart_entry_status_var.get())
        self.assertEqual(
            [call.args[1] for call in write_log.call_args_list],
            ["smart_entry_trigger_detected", "smart_entry_trigger_handler_error"],
        )

    def test_entry_preflight_queries_only_selected_account_and_sends_mnq_short(self) -> None:
        other_account = kg.ctm.CapitalAccount(
            login_id="LOGIN",
            account_type="TF",
            full_account="TF000001",
        )
        selected_account = kg.ctm.CapitalAccount(
            login_id="LOGIN",
            account_type="OF",
            full_account="OF000002",
        )
        snapshot = kg.ctm.CapitalAccountSnapshotResult(
            True,
            message="No position.",
            positions=[],
            errors=[],
        )
        order_result = kg.ctm.CapitalOrderResult(True, code=0, message="OK")
        session = SimpleNamespace(
            base_dir=None,
            accounts=[other_account, selected_account],
            query_positions_and_active_orders=mock.Mock(return_value=snapshot),
            send_future_order=mock.Mock(return_value=order_result),
        )
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-1",
            enabled=False,
            real_trade=True,
            login_id="LOGIN",
            account_type="OF",
            full_account=selected_account.full_account,
            product="MNQ",
            market_type=kg.ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            entry_side=kg.ctm.SIDE_SHORT,
            position_side=kg.ctm.SIDE_SHORT,
            qty=6,
        )

        result = kg.KlineGui._preflight_and_send_capital_smart_entry(session, entry)

        self.assertEqual(result["status"], "sent")
        session.query_positions_and_active_orders.assert_called_once_with(accounts=[selected_account])
        request = session.send_future_order.call_args.args[0]
        self.assertEqual(request.capital_symbol, "MNQ")
        self.assertEqual(request.side, "sell")
        self.assertEqual(request.price_type, kg.ctm.PRICE_TYPE_MKT)
        self.assertEqual(request.new_close, "new")

    def test_preflight_blocks_entry_and_exit_after_expiry(self) -> None:
        session = mock.Mock()
        expired_entry = kg.ctm.CapitalSmartEntry(
            active_from="2000-01-01 00:00:00",
            active_until="2000-01-02 00:00:00",
        )
        expired_exit = kg.ctm.CapitalSmartExit(
            active_from="2000-01-01 00:00:00",
            active_until="2000-01-02 00:00:00",
        )

        entry_result = kg.KlineGui._preflight_and_send_capital_smart_entry(
            session,
            expired_entry,
        )
        exit_result = kg.KlineGui._preflight_and_send_capital_smart_exit(
            session,
            expired_exit,
        )

        self.assertEqual(entry_result["status"], "active_window_inactive")
        self.assertEqual(exit_result["status"], "active_window_inactive")
        session.query_positions_and_active_orders.assert_not_called()

    def test_smart_entry_and_exit_build_audit_tabs_instead_of_visible_charts(self) -> None:
        monitor_source = inspect.getsource(kg.KlineGui._build_capital_monitor_tab)
        panel_source = inspect.getsource(kg.KlineGui._build_capital_smart_audit_panel)

        self.assertIn(
            'self._build_capital_smart_audit_panel(\n            self.capital_smart_exit_tab',
            monitor_source,
        )
        self.assertIn(
            'self._build_capital_smart_audit_panel(\n            self.capital_smart_entry_tab',
            monitor_source,
        )
        self.assertIn('text="K棒紀錄"', panel_source)
        self.assertIn('text="執行LOG"', panel_source)
        self.assertIn('"bar_status"', panel_source)
        self.assertIn('"decision_detail"', panel_source)
        self.assertIn('"ORDER_ACCEPTED"', inspect.getsource(kg.KlineGui.poll_capital_smart_entry_order))
        self.assertNotIn("FigureCanvasTkAgg", panel_source)

    def test_persist_smart_evaluation_audit_writes_changed_bar_and_decision(self) -> None:
        gui = SimpleNamespace(
            capital_smart_audit_selected_ids={"entry": ""},
            refresh_capital_smart_audit_options=mock.Mock(),
        )
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-audit",
            product="MNQ",
            status=kg.ctm.SMART_STATUS_ARMED,
        )
        result = {
            "audit": {
                "signal_product": "NAS",
                "decision": "NO_TRIGGER",
                "decision_bar_time": "2026-07-29 10:00:00",
                "decision_price": 28000,
                "detail": "Close 尚未達門檻",
                "triggered": False,
            },
            "audit_rows": [
                {
                    "signal_product": "NAS",
                    "bar_time": "2026-07-29 10:00:00",
                    "bar_status": "已完成",
                    "open": 27990,
                    "high": 28010,
                    "low": 27980,
                    "close": 28000,
                    "volume": 123,
                    "decision": "NO_TRIGGER",
                    "decision_detail": "Close 尚未達門檻",
                }
            ],
        }

        with mock.patch.object(
            kg.ctm, "append_smart_order_h1_audit", return_value=True
        ) as append_h1, mock.patch.object(
            kg.ctm, "append_smart_order_audit_event", return_value=True
        ) as append_event:
            kg.KlineGui.persist_capital_smart_evaluation_audit(
                gui, "entry", entry, result
            )

        append_h1.assert_called_once()
        event_names = [call.args[3] for call in append_event.call_args_list]
        self.assertEqual(event_names, ["K_COMPLETED", "NO_TRIGGER"])
        self.assertEqual(gui.capital_smart_audit_selected_ids["entry"], entry.id)
        gui.refresh_capital_smart_audit_options.assert_called_once_with(
            "entry",
            preferred_id=entry.id,
            reload_view=True,
        )

    def test_record_smart_entry_no_fresh_quote_writes_audit_row_and_log(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-no-quote",
            product="MNQ",
            status=kg.ctm.SMART_STATUS_ARMED,
            last_checked_bar="2026-07-30 00:00:00",
        )
        gui = SimpleNamespace(
            capital_smart_entry_status_var=FakeVar(),
            refresh_capital_smart_audit_options=mock.Mock(),
            capital_smart_entry_quote_gate_context=mock.Mock(),
        )
        context = {
            "signal_product": SimpleNamespace(product="NAS"),
            "quote_symbol": "NQ",
            "quote_payload": None,
        }

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(kg, "BASE_DIR", Path(tmp)):
            kg.KlineGui.record_capital_smart_entry_no_fresh_quote(
                gui,
                entry,
                context=context,
                evaluation_now="2026-07-30 01:22:18",
            )
            h1 = kg.ctm.load_smart_order_h1_audit(Path(tmp), "entry", entry.id)
            events = kg.ctm.load_smart_order_audit_events(Path(tmp), "entry", entry.id)

        self.assertEqual(h1.iloc[0]["bar_status"], "等待報價")
        self.assertEqual(h1.iloc[0]["decision"], "NO_FRESH_QUOTE")
        self.assertIn("尚未收到最新報價", events.iloc[-1]["message"])
        self.assertEqual(entry.last_checked_bar, "2026-07-30 00:00:00")
        gui.refresh_capital_smart_audit_options.assert_called_once_with(
            "entry",
            preferred_id=entry.id,
            reload_view=True,
        )

    def test_wait_smart_entry_fresh_quote_runs_check_after_quote_ready(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-ready",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
            product="MNQ",
            quote_source=kg.ctm.SMART_QUOTE_SOURCE_CAPITAL,
            breakout_enabled=True,
            breakout_price=28000,
        )
        gui = SimpleNamespace(
            _closing=False,
            capital_smart_entries={entry.id: entry},
            capital_smart_entry=entry,
            _ensure_capital_smart_entry_state=mock.Mock(),
            selected_capital_smart_entry_id=mock.Mock(return_value=entry.id),
            smart_exit_evaluation_now_from_var=mock.Mock(return_value="2026-07-30 01:22:18"),
            capital_smart_entry_quote_gate_context=mock.Mock(
                return_value={
                    "fresh": True,
                    "quote": kg.ctm.CapitalQuoteSnapshot(
                        price=28010,
                        received_at="2026-07-30 01:22:17",
                    ),
                }
            ),
            record_capital_smart_audit_event=mock.Mock(),
            after=mock.Mock(),
            run_capital_smart_entry_once=mock.Mock(),
        )

        kg.KlineGui.wait_capital_smart_entry_fresh_quote(gui, entry.id)

        gui.record_capital_smart_audit_event.assert_called_once()
        self.assertEqual(gui.record_capital_smart_audit_event.call_args.args[2], "QUOTE_READY")
        delay, callback = gui.after.call_args.args
        self.assertEqual(delay, 0)
        callback()
        gui.run_capital_smart_entry_once.assert_called_once_with(entry.id)

    def test_wait_smart_entry_fresh_quote_timeout_records_and_schedules(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-wait",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
            product="MNQ",
            quote_source=kg.ctm.SMART_QUOTE_SOURCE_CAPITAL,
            breakout_enabled=True,
            breakout_price=28000,
        )
        gui = SimpleNamespace(
            _closing=False,
            capital_smart_entries={entry.id: entry},
            capital_smart_entry=entry,
            _ensure_capital_smart_entry_state=mock.Mock(),
            selected_capital_smart_entry_id=mock.Mock(return_value=entry.id),
            smart_exit_evaluation_now_from_var=mock.Mock(return_value="2026-07-30 01:22:18"),
            capital_smart_entry_quote_gate_context=mock.Mock(
                return_value={
                    "fresh": False,
                    "signal_product": SimpleNamespace(product="NAS"),
                    "quote_symbol": "NQ",
                    "quote_payload": None,
                }
            ),
            capital_smart_entry_status_var=FakeVar(),
            refresh_capital_smart_audit_options=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            schedule_next_capital_smart_entry=mock.Mock(),
        )
        gui.record_capital_smart_entry_no_fresh_quote = (
            lambda *args, **kwargs: kg.KlineGui.record_capital_smart_entry_no_fresh_quote(
                gui,
                *args,
                **kwargs,
            )
        )

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(kg, "BASE_DIR", Path(tmp)):
            kg.KlineGui.wait_capital_smart_entry_fresh_quote(
                gui,
                entry.id,
                deadline_monotonic=0.0,
            )
            h1 = kg.ctm.load_smart_order_h1_audit(Path(tmp), "entry", entry.id)

        self.assertEqual(h1.iloc[0]["decision"], "NO_FRESH_QUOTE")
        gui.schedule_next_capital_smart_entry.assert_called_once_with(entry.id)

    def test_run_smart_entry_once_without_fresh_quote_does_not_submit_job(self) -> None:
        entry = kg.ctm.CapitalSmartEntry(
            id="entry-guard",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
            product="MNQ",
            quote_source=kg.ctm.SMART_QUOTE_SOURCE_CAPITAL,
            breakout_enabled=True,
            breakout_price=28000,
        )
        executor = mock.Mock()
        gui = SimpleNamespace(
            _closing=False,
            capital_smart_entries={entry.id: entry},
            capital_smart_entry=entry,
            capital_smart_entry_futures={},
            capital_smart_entry_order_future=None,
            capital_smart_entry_pending_checks={},
            capital_smart_entry_request_ids={},
            capital_smart_entry_request_id=0,
            capital_smart_selected_entry_id="",
            capital_smart_source_generation=0,
            capital_smart_entry_status_var=FakeVar(),
            _ensure_capital_smart_entry_state=mock.Mock(),
            selected_capital_smart_entry_id=mock.Mock(return_value=entry.id),
            smart_exit_evaluation_now_from_var=mock.Mock(return_value="2026-07-30 01:22:18"),
            capital_smart_order_product_for_smart_order=mock.Mock(
                return_value=SimpleNamespace(product="MNQ")
            ),
            capital_smart_signal_product_for=mock.Mock(
                return_value=(SimpleNamespace(product="NAS"), "")
            ),
            capital_smart_entry_quote_gate_context=mock.Mock(return_value={"fresh": False}),
            record_capital_smart_entry_no_fresh_quote=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            schedule_next_capital_smart_entry=mock.Mock(),
            capital_executor=executor,
        )

        kg.KlineGui.run_capital_smart_entry_once(gui, entry.id)

        executor.submit.assert_not_called()
        gui.record_capital_smart_entry_no_fresh_quote.assert_called_once()
        gui.schedule_next_capital_smart_entry.assert_called_once_with(entry.id)

    def test_record_smart_exit_no_fresh_quote_writes_audit_row_and_log(self) -> None:
        smart_exit = kg.ctm.CapitalSmartExit(
            id="exit-no-quote",
            product="MNQ",
            status=kg.ctm.SMART_STATUS_ARMED,
            last_checked_bar="2026-07-30 00:00:00",
        )
        gui = SimpleNamespace(
            capital_smart_status_var=FakeVar(),
            refresh_capital_smart_audit_options=mock.Mock(),
            capital_smart_exit_quote_gate_context=mock.Mock(),
        )
        context = {
            "signal_product": SimpleNamespace(product="NAS"),
            "quote_symbol": "NQ",
            "quote_payload": None,
        }

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(kg, "BASE_DIR", Path(tmp)):
            kg.KlineGui.record_capital_smart_exit_no_fresh_quote(
                gui,
                smart_exit,
                context=context,
                evaluation_now="2026-07-30 01:22:18",
            )
            h1 = kg.ctm.load_smart_order_h1_audit(Path(tmp), "exit", smart_exit.id)
            events = kg.ctm.load_smart_order_audit_events(Path(tmp), "exit", smart_exit.id)

        self.assertEqual(h1.iloc[0]["bar_status"], "等待報價")
        self.assertEqual(h1.iloc[0]["decision"], "NO_FRESH_QUOTE")
        self.assertIn("尚未收到最新報價", events.iloc[-1]["message"])
        self.assertEqual(smart_exit.last_checked_bar, "2026-07-30 00:00:00")
        gui.refresh_capital_smart_audit_options.assert_called_once_with(
            "exit",
            preferred_id=smart_exit.id,
            reload_view=True,
        )

    def test_wait_smart_exit_fresh_quote_runs_check_after_quote_ready(self) -> None:
        smart_exit = kg.ctm.CapitalSmartExit(
            id="exit-ready",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
            product="MNQ",
            quote_source=kg.ctm.SMART_QUOTE_SOURCE_CAPITAL,
            tp_enabled=True,
            tp_price=28100,
            sl_enabled=False,
        )
        gui = SimpleNamespace(
            _closing=False,
            capital_smart_exits={smart_exit.id: smart_exit},
            capital_smart_exit=smart_exit,
            _ensure_capital_smart_exit_state=mock.Mock(),
            selected_capital_smart_exit_id=mock.Mock(return_value=smart_exit.id),
            smart_exit_evaluation_now_from_var=mock.Mock(return_value="2026-07-30 01:22:18"),
            capital_smart_exit_quote_gate_context=mock.Mock(
                return_value={
                    "fresh": True,
                    "quote": kg.ctm.CapitalQuoteSnapshot(
                        price=28010,
                        received_at="2026-07-30 01:22:17",
                    ),
                }
            ),
            record_capital_smart_audit_event=mock.Mock(),
            after=mock.Mock(),
            run_capital_smart_exit_once=mock.Mock(),
        )

        kg.KlineGui.wait_capital_smart_exit_fresh_quote(gui, smart_exit.id)

        gui.record_capital_smart_audit_event.assert_called_once()
        self.assertEqual(gui.record_capital_smart_audit_event.call_args.args[2], "QUOTE_READY")
        delay, callback = gui.after.call_args.args
        self.assertEqual(delay, 0)
        callback()
        gui.run_capital_smart_exit_once.assert_called_once_with(smart_exit.id)

    def test_wait_smart_exit_fresh_quote_timeout_records_and_schedules(self) -> None:
        smart_exit = kg.ctm.CapitalSmartExit(
            id="exit-wait",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
            product="MNQ",
            quote_source=kg.ctm.SMART_QUOTE_SOURCE_CAPITAL,
            tp_enabled=True,
            tp_price=28100,
            sl_enabled=False,
        )
        gui = SimpleNamespace(
            _closing=False,
            capital_smart_exits={smart_exit.id: smart_exit},
            capital_smart_exit=smart_exit,
            _ensure_capital_smart_exit_state=mock.Mock(),
            selected_capital_smart_exit_id=mock.Mock(return_value=smart_exit.id),
            smart_exit_evaluation_now_from_var=mock.Mock(return_value="2026-07-30 01:22:18"),
            capital_smart_exit_quote_gate_context=mock.Mock(
                return_value={
                    "fresh": False,
                    "signal_product": SimpleNamespace(product="NAS"),
                    "quote_symbol": "NQ",
                    "quote_payload": None,
                }
            ),
            capital_smart_status_var=FakeVar(),
            refresh_capital_smart_audit_options=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            schedule_next_capital_smart_exit=mock.Mock(),
        )
        gui.record_capital_smart_exit_no_fresh_quote = (
            lambda *args, **kwargs: kg.KlineGui.record_capital_smart_exit_no_fresh_quote(
                gui,
                *args,
                **kwargs,
            )
        )

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(kg, "BASE_DIR", Path(tmp)):
            kg.KlineGui.wait_capital_smart_exit_fresh_quote(
                gui,
                smart_exit.id,
                deadline_monotonic=0.0,
            )
            h1 = kg.ctm.load_smart_order_h1_audit(Path(tmp), "exit", smart_exit.id)

        self.assertEqual(h1.iloc[0]["decision"], "NO_FRESH_QUOTE")
        gui.schedule_next_capital_smart_exit.assert_called_once_with(smart_exit.id)

    def test_run_smart_exit_once_without_fresh_quote_still_submits_job(self) -> None:
        smart_exit = kg.ctm.CapitalSmartExit(
            id="exit-guard",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
            product="MNQ",
            quote_source=kg.ctm.SMART_QUOTE_SOURCE_CAPITAL,
            tp_enabled=True,
            tp_price=28100,
            sl_enabled=False,
        )
        executor = mock.Mock()
        gui = SimpleNamespace(
            _closing=False,
            capital_smart_exits={smart_exit.id: smart_exit},
            capital_smart_exit=smart_exit,
            capital_smart_futures={},
            capital_smart_order_future=None,
            capital_smart_pending_checks={},
            capital_smart_pending_check=False,
            capital_smart_request_ids={},
            capital_smart_request_id=0,
            capital_smart_selected_exit_id="",
            capital_smart_source_generation=0,
            capital_smart_status_var=FakeVar(),
            capital_smart_quote_status_var=FakeVar(),
            _ensure_capital_smart_exit_state=mock.Mock(),
            selected_capital_smart_exit_id=mock.Mock(return_value=smart_exit.id),
            smart_exit_evaluation_now_from_var=mock.Mock(return_value="2026-07-30 01:22:18"),
            capital_smart_order_product_for_smart_order=mock.Mock(
                return_value=SimpleNamespace(
                    product="MNQ",
                    to_dict=mock.Mock(return_value={"product": "MNQ"}),
                )
            ),
            capital_smart_signal_product_for=mock.Mock(
                return_value=(
                    SimpleNamespace(
                        product="NAS",
                        to_dict=mock.Mock(return_value={"product": "NAS"}),
                    ),
                    "",
                )
            ),
            capital_smart_exit_quote_gate_context=mock.Mock(return_value={"fresh": False}),
            record_capital_smart_exit_no_fresh_quote=mock.Mock(),
            record_capital_smart_audit_event=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            schedule_next_capital_smart_exit=mock.Mock(),
            chart_quote_payload=mock.Mock(return_value=None),
            _run_capital_smart_exit_job=mock.Mock(),
            after=mock.Mock(),
            poll_capital_smart_exit_job=mock.Mock(),
            capital_executor=executor,
        )

        kg.KlineGui.run_capital_smart_exit_once(gui, smart_exit.id)

        executor.submit.assert_called_once()
        gui.record_capital_smart_exit_no_fresh_quote.assert_not_called()
        gui.schedule_next_capital_smart_exit.assert_not_called()
        gui.after.assert_called_once()

    def test_time_only_smart_exit_bypasses_fresh_quote_gate(self) -> None:
        smart_exit = kg.ctm.CapitalSmartExit(
            id="exit-time-only",
            enabled=True,
            status=kg.ctm.SMART_STATUS_ARMED,
            product="MNQ",
            quote_source=kg.ctm.SMART_QUOTE_SOURCE_CAPITAL,
            tp_enabled=False,
            sl_enabled=False,
            time_close_enabled=True,
            auto_close_at="2026-07-30 04:00:00",
        )
        future = SimpleNamespace(done=lambda: False)
        executor = mock.Mock()
        executor.submit.return_value = future
        gui = SimpleNamespace(
            _closing=False,
            capital_smart_exits={smart_exit.id: smart_exit},
            capital_smart_exit=smart_exit,
            capital_smart_futures={},
            capital_smart_future=None,
            capital_smart_order_future=None,
            capital_smart_pending_checks={},
            capital_smart_pending_check=False,
            capital_smart_request_ids={},
            capital_smart_request_id=0,
            capital_smart_selected_exit_id="",
            capital_smart_source_generation=0,
            capital_smart_status_var=FakeVar(),
            capital_smart_quote_status_var=FakeVar(),
            _ensure_capital_smart_exit_state=mock.Mock(),
            selected_capital_smart_exit_id=mock.Mock(return_value=smart_exit.id),
            smart_exit_evaluation_now_from_var=mock.Mock(return_value="2026-07-30 01:22:18"),
            capital_smart_order_product_for_smart_order=mock.Mock(
                return_value=SimpleNamespace(product="MNQ", to_dict=mock.Mock(return_value={"product": "MNQ"}))
            ),
            capital_smart_signal_product_for=mock.Mock(
                return_value=(SimpleNamespace(product="NAS", to_dict=mock.Mock(return_value={"product": "NAS"})), "")
            ),
            capital_smart_exit_quote_gate_context=mock.Mock(),
            record_capital_smart_exit_no_fresh_quote=mock.Mock(),
            refresh_capital_smart_buttons=mock.Mock(),
            after=mock.Mock(),
            poll_capital_smart_exit_job=mock.Mock(),
            _run_capital_smart_exit_job=mock.Mock(),
            capital_executor=executor,
        )

        kg.KlineGui.run_capital_smart_exit_once(gui, smart_exit.id)

        executor.submit.assert_called_once()
        gui.capital_smart_exit_quote_gate_context.assert_not_called()
        gui.record_capital_smart_exit_no_fresh_quote.assert_not_called()

    def test_smart_audit_lifecycle_contains_disarm_delete_and_order_stages(self) -> None:
        entry_delete = inspect.getsource(kg.KlineGui.delete_selected_capital_smart_entry)
        exit_delete = inspect.getsource(kg.KlineGui.delete_selected_capital_smart_exit)
        entry_disarm = inspect.getsource(kg.KlineGui.disarm_capital_smart_entry)
        exit_disarm = inspect.getsource(kg.KlineGui.disarm_capital_smart_exit)
        entry_preflight = inspect.getsource(kg.KlineGui._preflight_and_send_capital_smart_entry)
        exit_preflight = inspect.getsource(kg.KlineGui._preflight_and_send_capital_smart_exit)

        self.assertIn('"DELETED"', entry_delete)
        self.assertIn('"DELETED"', exit_delete)
        self.assertIn('"DISARMED"', entry_disarm)
        self.assertIn('"DISARMED"', exit_disarm)
        self.assertIn('"PREFLIGHT_START"', entry_preflight)
        self.assertIn('"POSITION_RESULT"', entry_preflight)
        self.assertIn('"PREFLIGHT_START"', exit_preflight)
        self.assertIn('"POSITION_RESULT"', exit_preflight)


if __name__ == "__main__":
    unittest.main()
