from __future__ import annotations

from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest import mock

import pandas as pd

import kline_gui as kg
import mw_pattern_detection as mw
from test_mw_pattern_detection import M_CANDLES, candles


class MwTabHarness(kg.KlineGui):
    """Build only this tab; never start brokerage or data-update services."""

    def __init__(self):
        tk.Tk.__init__(self)
        self.withdraw()
        self.bold_font = ("Microsoft JhengHei", 10, "bold")
        self.box_configs = {"ALIAS": {}}
        self._closing = False
        frame = ttk.Frame(self)
        frame.pack(fill=tk.BOTH, expand=True)
        self._build_mw_pattern_tab(frame)


class MwPatternGuiTests(unittest.TestCase):
    def setUp(self):
        self.gui = MwTabHarness()
        self.addCleanup(self.gui.destroy)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        for period in ("DK", "WK"):
            folder = self.base / "data_S" / period
            folder.mkdir(parents=True)
            candles(M_CANDLES + [(105, 104), (104, 103)], weekly=period == "WK").to_csv(folder / "REAL.csv", index=False)
        mapping = self.base / "stock_data"
        mapping.mkdir()
        (mapping / "ALIAS.txt").write_text("REAL\n", encoding="utf-8")
        self.data_patch = mock.patch.object(kg.kv, "DATA_DIR", self.base / "data_S")
        self.stock_patch = mock.patch.object(kg.kv, "STOCK_DATA_DIR", mapping)
        self.error_patch = mock.patch.object(kg.messagebox, "showerror")
        self.data_patch.start()
        self.stock_patch.start()
        self.error = self.error_patch.start()
        self.addCleanup(self.data_patch.stop)
        self.addCleanup(self.stock_patch.stop)
        self.addCleanup(self.error_patch.stop)
        self.gui.mw_product_var.set("ALIAS")
        self.gui.mw_start_var.set("2020-01-01")
        self.gui.mw_end_var.set("2026-12-31")

    def test_actual_widgets_load_alias_and_detect_daily_and_weekly(self):
        for label, period in (("日線", "DK"), ("週線", "WK")):
            self.gui.mw_period_var.set(label)
            self.gui.on_mw_period_change()
            actual, path = self.gui.resolve_mw_source()
            self.assertEqual(actual, "REAL")
            self.assertEqual(path.parent.name, period)
            self.gui.run_mw_pattern_detection()
            self.assertEqual(self.gui.mw_actual_product, "REAL")
            self.assertEqual(self.gui.mw_patterns_df.period.tolist(), [period])
            self.assertEqual(self.gui.mw_patterns_df.status.tolist(), ["confirmed"])
            self.assertEqual(len(self.gui.mw_tree.get_children()), 1)
            self.assertIn("已確認 1", self.gui.mw_summary_var.get())
        self.error.assert_not_called()

    def test_independent_parameter_drafts_survive_switch_and_results_clear(self):
        self.gui.run_mw_pattern_detection()
        self.gui.mw_max_difference_pct_var.set("2.5")
        self.gui.mw_confirmation_wait_bars_var.set("bad draft")
        self.gui.mw_period_var.set("週線")
        self.gui.on_mw_period_change()
        self.assertEqual(self.gui.mw_min_depth_pct_var.get(), "3.0")
        self.assertEqual(self.gui.mw_confirmation_wait_bars_var.get(), "12")
        self.assertTrue(self.gui.mw_patterns_df.empty)
        self.assertTrue(self.gui.mw_source_df.empty)
        self.assertFalse(self.gui.mw_tree.get_children())
        self.gui.mw_max_difference_pct_var.set("4.0")
        self.gui.mw_period_var.set("日線")
        self.gui.on_mw_period_change()
        self.assertEqual(self.gui.mw_max_difference_pct_var.get(), "2.5")
        self.assertEqual(self.gui.mw_confirmation_wait_bars_var.get(), "bad draft")
        self.gui.mw_period_var.set("週線")
        self.gui.on_mw_period_change()
        self.assertEqual(self.gui.mw_max_difference_pct_var.get(), "4.0")

    def test_product_change_and_load_failure_clear_stale_results(self):
        self.gui.run_mw_pattern_detection()
        self.gui.mw_product_var.set("MISSING")
        self.gui.on_mw_product_change()
        self.assertTrue(self.gui.mw_patterns_df.empty)
        self.assertTrue(self.gui.mw_bars_df.empty)
        self.assertFalse(self.gui.load_mw_pattern_data(silent=True))
        self.assertIn("載入失敗", self.gui.mw_status_var.get())
        self.assertEqual(self.gui.mw_actual_product, "")

    def test_invalid_controls_and_date_errors_are_visible(self):
        self.gui.run_mw_pattern_detection()
        self.gui.mw_min_depth_pct_var.set("nan")
        self.gui.run_mw_pattern_detection()
        self.error.assert_called_once()
        self.assertTrue(self.gui.mw_patterns_df.empty)
        self.assertIn("參數錯誤", self.gui.mw_status_var.get())
        self.gui.mw_min_depth_pct_var.set("1")
        self.gui.mw_start_var.set("2030-01-01")
        self.gui.run_mw_pattern_detection()
        self.assertIn("開始日期不可晚於結束日期", self.gui.mw_status_var.get())

    def test_real_chart_artists_and_selection_focus_for_m_and_w(self):
        for kind in ("M", "W"):
            source = candles(M_CANDLES + [(105, 104), (104, 103)] + [(104, 103)] * 30, kind=kind)
            source.to_csv(self.base / "data_S" / "DK" / "REAL.csv", index=False)
            self.gui.run_mw_pattern_detection()
            self.assertEqual(self.gui.mw_patterns_df.pattern_type.tolist(), [kind])
            pattern_id = self.gui.mw_patterns_df.iloc[0].pattern_id
            gids = {artist.get_gid() for artist in self.gui.mw_price_ax.get_children()}
            for prefix in ("mw_pattern_", "mw_neckline_", "mw_candidate_", "mw_confirmation_"):
                self.assertIn(prefix + pattern_id, gids)
            self.gui.mw_tree.selection_set("0")
            self.gui.on_mw_pattern_select()
            self.assertEqual(self.gui.mw_selected_index, 0)
            left, right = self.gui.mw_x_limits
            self.assertLess(right - left, len(source))
            self.assertLessEqual(left, 1)
            self.assertGreaterEqual(right, 6)
            self.gui.mw_canvas.draw()
            self.gui.reset_mw_pattern_view()
            self.assertEqual(self.gui.mw_x_limits, (-1, float(len(source))))
        self.error.assert_not_called()

    def test_cross_start_chart_context_and_load_preview(self):
        self.gui.mw_start_var.set("2025-01-07")
        self.assertTrue(self.gui.load_mw_pattern_data())
        self.assertEqual(len(self.gui.mw_bars_df), 1)
        self.assertTrue(self.gui.mw_patterns_df.empty)
        self.gui.run_mw_pattern_detection()
        self.assertEqual(self.gui.mw_bars_df.Date.min(), pd.Timestamp("2025-01-02"))
        self.gui.mw_tree.selection_set("0")
        self.gui.on_mw_pattern_select()
        self.gui.mw_canvas.draw()
        self.error.assert_not_called()


if __name__ == "__main__":
    unittest.main()
