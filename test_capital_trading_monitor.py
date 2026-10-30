from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd

import capital_trading_monitor as ctm


def _h1_rows(*rows: tuple[str, float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Date": timestamp,
                "Open": close - 1.0,
                "High": close + 1.0,
                "Low": close - 2.0,
                "Close": close,
                "Volume": 100,
                "Complete": True,
            }
            for timestamp, close in rows
        ]
    )


class CapitalOrderValidationTests(unittest.TestCase):
    def test_market_new_and_close_orders_do_not_require_price(self) -> None:
        base = {
            "login_id": "LOGIN",
            "account_type": "OF",
            "full_account": "OF000001",
            "product": "MNQ",
            "market_type": ctm.MARKET_OVERSEA_FUTURE,
            "capital_symbol": "MNQ",
            "exchange_no": "CME",
            "settle_ym": "202609",
            "side": "buy",
            "qty": 1,
            "price_type": ctm.PRICE_TYPE_MKT,
            "price": "",
            "trade_type": "ROD",
        }

        new_request = ctm.CapitalOrderRequest.from_dict({**base, "new_close": "new"})
        close_request = ctm.CapitalOrderRequest.from_dict({**base, "new_close": "close", "side": "sell"})

        self.assertEqual(ctm.validate_capital_order_request(new_request), [])
        self.assertEqual(ctm.validate_capital_order_request(close_request), [])

    def test_capital_flow_event_masks_account_and_details(self) -> None:
        request = ctm.CapitalOrderRequest(
            login_id="LOGIN123",
            account_type="OF",
            full_account="OF000001",
            product="MNQ",
            market_type=ctm.MARKET_OVERSEA_FUTURE,
            capital_symbol="MNQ",
            exchange_no="CME",
            settle_ym="202609",
            side="sell",
            qty=2,
            price_type=ctm.PRICE_TYPE_MKT,
            new_close="new",
        )
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            ctm.append_capital_order_flow_event(
                base_dir,
                source="market_entry",
                stage="ORDER_API_RESULT",
                request=request,
                status="ok",
                flow_id="flow-1",
                return_code=0,
                message="OK",
                details={"password": "secret", "full_account": "OF000001"},
            )
            df = ctm.load_capital_flow_events(base_dir)
            raw_text = ctm.capital_flow_events_path(base_dir).read_text(encoding="utf-8-sig")

        self.assertEqual(len(df), 1)
        row = df.iloc[0]
        self.assertEqual(row["source"], "market_entry")
        self.assertEqual(row["stage"], "ORDER_API_RESULT")
        self.assertEqual(row["account"], ctm.mask_capital_identifier("OF000001"))
        self.assertNotIn("secret", raw_text)
        self.assertNotIn("OF000001", raw_text)

    def test_smart_audit_event_is_mirrored_to_capital_flow_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            ctm.append_smart_order_audit_event(
                base_dir,
                "entry",
                "entry-1",
                "NO_FRESH_QUOTE",
                order_product="MNQ",
                signal_product="NAS",
                rule_status=ctm.SMART_STATUS_ARMED,
                message="尚未收到最新報價",
            )
            events = ctm.load_capital_flow_events(base_dir)

        self.assertEqual(len(events), 1)
        row = events.iloc[0]
        self.assertEqual(row["source"], "smart_entry")
        self.assertEqual(row["stage"], "NO_FRESH_QUOTE")
        self.assertEqual(row["flow_id"], "smart_entry:entry-1")
        self.assertEqual(row["rule_id"], "entry-1")


class CapitalSmartOrderActiveWindowTests(unittest.TestCase):
    def test_entry_and_exit_roundtrip_active_window(self) -> None:
        entry = ctm.CapitalSmartEntry(
            id="entry-1",
            active_from="2026-07-29 09:00:00",
            active_until="2026-07-30 09:00:00",
        )
        exit_order = ctm.CapitalSmartExit(
            id="exit-1",
            active_from="2026-07-29 10:00:00",
            active_until="2026-07-30 10:00:00",
        )

        restored_entry = ctm.CapitalSmartEntry.from_dict(entry.to_dict())
        restored_exit = ctm.CapitalSmartExit.from_dict(exit_order.to_dict())

        self.assertEqual(restored_entry.active_from, "2026-07-29 09:00:00")
        self.assertEqual(restored_entry.active_until, "2026-07-30 09:00:00")
        self.assertEqual(restored_entry.stop_at, restored_entry.active_until)
        self.assertEqual(restored_exit.active_from, "2026-07-29 10:00:00")
        self.assertEqual(restored_exit.active_until, "2026-07-30 10:00:00")
        self.assertEqual(restored_exit.stop_at, restored_exit.active_until)

    def test_legacy_stop_at_becomes_active_until(self) -> None:
        entry = ctm.CapitalSmartEntry.from_dict(
            {
                "id": "legacy",
                "enabled": True,
                "status": ctm.SMART_STATUS_ARMED,
                "breakout_enabled": True,
                "breakout_price": 100,
                "stop_at": "2026-07-30 10:00",
            }
        )
        unlimited = ctm.CapitalSmartEntry.from_dict(
            {
                "id": "older",
                "enabled": True,
                "status": ctm.SMART_STATUS_ARMED,
                "breakout_enabled": True,
                "breakout_price": 100,
            }
        )

        self.assertEqual(entry.active_until, "2026-07-30 10:00:00")
        self.assertEqual(entry.stop_at, entry.active_until)
        self.assertEqual(unlimited.active_from, "")
        self.assertEqual(unlimited.active_until, "")

    def test_entry_before_start_does_not_check_or_advance_bar(self) -> None:
        entry = ctm.CapitalSmartEntry(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            breakout_enabled=True,
            breakout_price=100,
            breakdown_enabled=False,
            last_checked_bar="2026-07-29 08:00:00",
            active_from="2026-07-29 10:00:00",
            active_until="2026-07-29 12:00:00",
        )
        bars = _h1_rows(("2026-07-29 09:00:00", 110))

        event = ctm.evaluate_capital_smart_entry(
            entry,
            bars,
            now="2026-07-29 09:30:00",
        )

        self.assertIsNone(event)
        self.assertEqual(entry.last_checked_bar, "2026-07-29 08:00:00")
        self.assertEqual(entry.status, ctm.SMART_STATUS_ARMED)

    def test_entry_triggers_only_for_completed_bar_in_active_window(self) -> None:
        entry = ctm.CapitalSmartEntry(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            breakout_enabled=True,
            breakout_price=100,
            breakdown_enabled=False,
            last_checked_bar="2026-07-29 09:00:00",
            active_from="2026-07-29 10:00:00",
            active_until="2026-07-29 12:00:00",
        )
        bars = _h1_rows(
            ("2026-07-29 09:00:00", 90),
            ("2026-07-29 10:00:00", 105),
        )

        event = ctm.evaluate_capital_smart_entry(
            entry,
            bars,
            now="2026-07-29 11:30:00",
        )

        self.assertIsNotNone(event)
        self.assertEqual(event.trigger_reason, ctm.SMART_ENTRY_TRIGGER_BREAKOUT)
        self.assertEqual(event.trigger_bar_time, "2026-07-29 10:00:00")

    def test_new_entry_uses_activation_bar_and_does_not_replay_history(self) -> None:
        baseline = ctm.smart_entry_activation_last_checked_bar("2026-07-29 01:10:00")
        entry = ctm.CapitalSmartEntry(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            breakout_enabled=False,
            breakdown_enabled=True,
            breakdown_price=28047,
            last_checked_bar=baseline,
            active_from="2026-07-29 01:10:00",
            active_until="2026-07-29 04:00:00",
        )
        old_bars = _h1_rows(
            ("2026-07-28 09:00:00", 28022),
            ("2026-07-29 00:00:00", 28000),
        )

        self.assertEqual(baseline, "2026-07-29 00:00:00")
        self.assertIsNone(
            ctm.evaluate_capital_smart_entry(
                entry,
                old_bars,
                now="2026-07-29 01:30:00",
            )
        )

        next_bar = pd.concat(
            [old_bars, _h1_rows(("2026-07-29 01:00:00", 27990))],
            ignore_index=True,
        )
        event = ctm.evaluate_capital_smart_entry(
            entry,
            next_bar,
            now="2026-07-29 02:05:00",
        )

        self.assertIsNotNone(event)
        self.assertEqual(event.trigger_reason, ctm.SMART_ENTRY_TRIGGER_BREAKDOWN)
        self.assertEqual(event.trigger_bar_time, "2026-07-29 01:00:00")

    def test_time_boundary_completes_stale_false_h1_at_two_oclock(self) -> None:
        bars = _h1_rows(
            ("2026-07-29 00:00:00", 28100),
            ("2026-07-29 01:00:00", 28020),
            ("2026-07-29 02:00:00", 27990),
        )
        bars["Complete"] = False

        completed = ctm.completed_h1_bars(bars, now="2026-07-29 02:05:00")

        self.assertEqual(
            completed["Date"].dt.strftime("%Y-%m-%d %H:%M:%S").tolist(),
            ["2026-07-29 00:00:00", "2026-07-29 01:00:00"],
        )

    def test_entry_uses_time_completed_bar_but_not_current_forming_bar(self) -> None:
        entry = ctm.CapitalSmartEntry(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            breakout_enabled=False,
            breakdown_enabled=True,
            breakdown_price=28047,
            last_checked_bar="2026-07-29 00:00:00",
            active_from="2026-07-29 01:57:59",
            active_until="2026-07-29 04:30:00",
        )
        bars = _h1_rows(
            ("2026-07-29 01:00:00", 28020),
            ("2026-07-29 02:00:00", 27990),
        )
        bars["Complete"] = False

        event = ctm.evaluate_capital_smart_entry(
            entry,
            bars,
            now="2026-07-29 02:05:00",
        )

        self.assertIsNotNone(event)
        self.assertEqual(event.trigger_bar_time, "2026-07-29 01:00:00")
        self.assertEqual(event.trigger_price, 28020)

    def test_position_status_001_no_data_is_not_an_error(self) -> None:
        account = ctm.CapitalAccount(account_type="OF", full_account="OF123456")
        errors = ctm._position_status_errors(
            account,
            [{"status": 1, "message": "001 查無資料"}],
            "position query",
        )
        self.assertEqual(errors, [])

    def test_active_until_is_exclusive_and_expires_without_order(self) -> None:
        entry = ctm.CapitalSmartEntry(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            breakout_enabled=True,
            breakout_price=100,
            active_from="2026-07-29 10:00:00",
            active_until="2026-07-29 12:00:00",
        )

        event = ctm.evaluate_capital_smart_entry(
            entry,
            _h1_rows(("2026-07-29 11:00:00", 110)),
            now="2026-07-29 12:00:00",
        )

        self.assertIsNone(event)
        self.assertFalse(entry.enabled)
        self.assertEqual(entry.status, ctm.SMART_STATUS_EXPIRED)
        self.assertEqual(entry.trigger_reason, ctm.SMART_TRIGGER_TIME_EXPIRED)

    def test_exit_time_close_triggers_inside_window(self) -> None:
        exit_order = ctm.CapitalSmartExit(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            tp_enabled=False,
            sl_enabled=False,
            time_close_enabled=True,
            auto_close_at="2026-07-29 11:00:00",
            active_from="2026-07-29 10:00:00",
            active_until="2026-07-29 12:00:00",
        )

        event = ctm.evaluate_capital_smart_exit(
            exit_order,
            pd.DataFrame(),
            now="2026-07-29 11:00:00",
        )

        self.assertIsNotNone(event)
        self.assertEqual(event.trigger_reason, ctm.SMART_TRIGGER_TIME_CLOSE)

    def test_exit_expires_without_late_time_close(self) -> None:
        exit_order = ctm.CapitalSmartExit(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            tp_enabled=False,
            sl_enabled=False,
            time_close_enabled=True,
            auto_close_at="2026-07-29 11:00:00",
            active_from="2026-07-29 10:00:00",
            active_until="2026-07-29 12:00:00",
        )

        event = ctm.evaluate_capital_smart_exit(
            exit_order,
            pd.DataFrame(),
            now="2026-07-29 12:00:00",
        )

        self.assertIsNone(event)
        self.assertFalse(exit_order.enabled)
        self.assertEqual(exit_order.status, ctm.SMART_STATUS_EXPIRED)

    def test_exit_time_close_must_be_strictly_before_active_until(self) -> None:
        exit_order = ctm.CapitalSmartExit(
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            tp_enabled=False,
            sl_enabled=False,
            time_close_enabled=True,
            auto_close_at="2026-07-29 12:00:00",
            active_from="2026-07-29 10:00:00",
            active_until="2026-07-29 12:00:00",
        )

        event = ctm.evaluate_capital_smart_exit(
            exit_order,
            pd.DataFrame(),
            now="2026-07-29 11:00:00",
        )

        self.assertIsNone(event)
        self.assertEqual(exit_order.status, ctm.SMART_STATUS_ERROR)


class CapitalSmartOrderH1KTests(unittest.TestCase):
    def _quote(self, price: float, received_at: str) -> ctm.CapitalQuoteSnapshot:
        return ctm.CapitalQuoteSnapshot(
            product="NAS",
            quote_symbol="NQ",
            price=price,
            received_at=received_at,
            source=ctm.SMART_QUOTE_SOURCE_CAPITAL,
        )

    def test_first_quote_creates_order_h1k_without_touching_formal_h1k(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base_dir = Path(temp_dir)
            order_id = "exit-first-quote"
            path = ctm.initialize_smart_order_h1k(base_dir, "exit", order_id, overwrite=True)

            initialized = pd.read_csv(path, encoding="utf-8-sig")
            self.assertEqual(list(initialized.columns), ctm.SMART_ORDER_H1K_COLUMNS)
            self.assertTrue(initialized.empty)

            h1_df, used, status = ctm.update_smart_order_h1k_from_quote(
                base_dir,
                "exit",
                order_id,
                self._quote(29344.5, "2026-08-20 22:16:19"),
                now="2026-08-20 22:16:18",
                active_from="2026-08-20 22:00:00",
                market_type=ctm.MARKET_OVERSEA_FUTURE,
            )

            self.assertTrue(used)
            self.assertEqual(status, "updated")
            self.assertEqual(len(h1_df), 1)
            row = h1_df.iloc[0]
            self.assertEqual(pd.Timestamp(row["Date"]), pd.Timestamp("2026-08-20 22:00:00"))
            self.assertEqual(float(row["Open"]), 29344.5)
            self.assertEqual(float(row["High"]), 29344.5)
            self.assertEqual(float(row["Low"]), 29344.5)
            self.assertEqual(float(row["Close"]), 29344.5)
            self.assertFalse(bool(row["Complete"]))
            self.assertEqual(row["Source"], ctm.SMART_QUOTE_SOURCE_CAPITAL)
            self.assertEqual(row["QuoteSymbol"], "NQ")
            self.assertEqual(row["FirstQuoteTime"], "2026-08-20 22:16:19")
            self.assertEqual(row["LastQuoteTime"], "2026-08-20 22:16:19")
            self.assertFalse(ctm.capital_h1k_path(base_dir, "NAS").exists())

    def test_same_hour_quotes_update_high_low_close(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base_dir = Path(temp_dir)
            order_id = "exit-same-hour"
            ctm.initialize_smart_order_h1k(base_dir, "exit", order_id, overwrite=True)

            for price, quote_time in (
                (100.0, "2026-08-20 22:16:00"),
                (95.0, "2026-08-20 22:20:00"),
                (105.0, "2026-08-20 22:30:00"),
            ):
                h1_df, used, _status = ctm.update_smart_order_h1k_from_quote(
                    base_dir,
                    "exit",
                    order_id,
                    self._quote(price, quote_time),
                    now=quote_time,
                    active_from="2026-08-20 22:00:00",
                    market_type=ctm.MARKET_OVERSEA_FUTURE,
                )
                self.assertTrue(used)

            self.assertEqual(len(h1_df), 1)
            row = h1_df.iloc[0]
            self.assertEqual(float(row["Open"]), 100.0)
            self.assertEqual(float(row["High"]), 105.0)
            self.assertEqual(float(row["Low"]), 95.0)
            self.assertEqual(float(row["Close"]), 105.0)
            self.assertEqual(row["FirstQuoteTime"], "2026-08-20 22:16:00")
            self.assertEqual(row["LastQuoteTime"], "2026-08-20 22:30:00")

    def test_quote_one_second_after_evaluation_time_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base_dir = Path(temp_dir)
            order_id = "exit-future-tolerance"
            ctm.initialize_smart_order_h1k(base_dir, "exit", order_id, overwrite=True)

            h1_df, used, status = ctm.update_smart_order_h1k_from_quote(
                base_dir,
                "exit",
                order_id,
                self._quote(101.0, "2026-08-20 22:16:19"),
                now="2026-08-20 22:16:18",
                active_from="2026-08-20 22:00:00",
                market_type=ctm.MARKET_OVERSEA_FUTURE,
            )

            self.assertTrue(used)
            self.assertEqual(status, "updated")
            self.assertEqual(float(h1_df.iloc[0]["Close"]), 101.0)

            h1_df, used, status = ctm.update_smart_order_h1k_from_quote(
                base_dir,
                "exit",
                order_id,
                self._quote(101.0, "2026-08-20 22:16:19"),
                now="2026-08-20 22:16:18",
                active_from="2026-08-20 22:00:00",
                market_type=ctm.MARKET_OVERSEA_FUTURE,
            )

            self.assertTrue(used)
            self.assertEqual(status, "unchanged")
            self.assertEqual(float(h1_df.iloc[0]["Close"]), 101.0)

    def test_long_sl_waits_for_h1_close_then_triggers_on_close_below_sl(self) -> None:
        exit_order = ctm.CapitalSmartExit(
            id="exit-long-sl",
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            product="MNQ",
            position_side=ctm.SIDE_LONG,
            tp_enabled=False,
            sl_enabled=True,
            sl_price=100.0,
            active_from="2026-08-20 22:16:00",
            active_until="2026-08-21 02:00:00",
        )
        bars = _h1_rows(("2026-08-20 22:00:00", 99.0))
        bars.loc[:, "Complete"] = False

        event = ctm.evaluate_capital_smart_exit(
            exit_order,
            bars,
            now="2026-08-20 22:30:00",
        )
        self.assertIsNone(event)
        self.assertTrue(exit_order.enabled)

        event = ctm.evaluate_capital_smart_exit(
            exit_order,
            bars,
            now="2026-08-20 23:00:00",
        )
        self.assertIsNotNone(event)
        self.assertEqual(event.trigger_reason, "SL")
        self.assertEqual(event.trigger_bar_time, "2026-08-20 22:00:00")
        self.assertEqual(event.trigger_price, 99.0)

    def test_short_sl_triggers_on_completed_h1_close_above_sl(self) -> None:
        exit_order = ctm.CapitalSmartExit(
            id="exit-short-sl",
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            product="MNQ",
            position_side=ctm.SIDE_SHORT,
            tp_enabled=False,
            sl_enabled=True,
            sl_price=100.0,
            active_from="2026-08-20 22:16:00",
            active_until="2026-08-21 02:00:00",
        )
        bars = _h1_rows(("2026-08-20 22:00:00", 101.0))
        bars.loc[:, "Complete"] = False

        event = ctm.evaluate_capital_smart_exit(
            exit_order,
            bars,
            now="2026-08-20 23:00:00",
        )

        self.assertIsNotNone(event)
        self.assertEqual(event.trigger_reason, "SL")
        self.assertEqual(event.trigger_bar_time, "2026-08-20 22:00:00")
        self.assertEqual(event.trigger_price, 101.0)


class CapitalSmartAuditTests(unittest.TestCase):
    def test_audit_files_persist_masked_metadata_and_changed_h1_revisions(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base_dir = Path(temp_dir)
            entry = ctm.CapitalSmartEntry(
                id="entry-audit-1",
                login_id="LOGIN1234",
                full_account="OF123456789",
                product="MNQ",
                created_at="2026-07-29 09:15:00",
                active_from="2026-07-29 09:15:00",
                active_until="2026-07-30 09:15:00",
                enabled=True,
                status=ctm.SMART_STATUS_ARMED,
            )

            metadata_path = ctm.initialize_smart_order_audit(
                base_dir,
                "entry",
                entry,
                signal_product="NAS",
                quote_symbol="CME,NQ0000",
            )
            metadata_text = metadata_path.read_text(encoding="utf-8")
            metadata = json.loads(metadata_text)
            self.assertEqual(metadata["signal_product"], "NAS")
            self.assertNotIn("LOGIN1234", metadata_text)
            self.assertNotIn("OF123456789", metadata_text)

            row = {
                "observed_at": "2026-07-29 10:30:00",
                "order_kind": "entry",
                "order_id": entry.id,
                "order_product": "MNQ",
                "signal_product": "NAS",
                "quote_symbol": "CME,NQ0000",
                "bar_time": "2026-07-29 10:00:00",
                "bar_status": "形成中",
                "open": 28000,
                "high": 28020,
                "low": 27990,
                "close": 28010,
                "volume": 100,
                "quote_price": 28010,
                "quote_time": "2026-07-29 10:30:00",
                "quote_source": "Capital",
                "evaluation_now": "2026-07-29 10:30:00",
                "last_checked_before": "2026-07-29 09:00:00",
                "last_checked_after": "2026-07-29 09:00:00",
                "decision": "WAITING_CLOSE",
                "decision_detail": "等待收 K",
                "rule_status": ctm.SMART_STATUS_ARMED,
            }
            self.assertTrue(ctm.append_smart_order_h1_audit(base_dir, "entry", entry.id, row))
            same = dict(row, observed_at="2026-07-29 10:31:00", evaluation_now="2026-07-29 10:31:00")
            self.assertFalse(ctm.append_smart_order_h1_audit(base_dir, "entry", entry.id, same))
            completed = dict(
                same,
                observed_at="2026-07-29 11:00:01",
                bar_status="已完成",
                close=28015,
                decision="NO_TRIGGER",
            )
            self.assertTrue(ctm.append_smart_order_h1_audit(base_dir, "entry", entry.id, completed))

            revisions = ctm.load_smart_order_h1_audit(
                base_dir, "entry", entry.id, latest_per_bar=False
            )
            latest = ctm.load_smart_order_h1_audit(base_dir, "entry", entry.id)
            self.assertEqual(len(revisions), 2)
            self.assertEqual(len(latest), 1)
            self.assertEqual(latest.iloc[0]["bar_status"], "已完成")

            self.assertTrue(
                ctm.append_smart_order_audit_event(
                    base_dir,
                    "entry",
                    entry.id,
                    "ARMED",
                    order_product="MNQ",
                    signal_product="NAS",
                    message="armed",
                )
            )
            self.assertFalse(
                ctm.append_smart_order_audit_event(
                    base_dir,
                    "entry",
                    entry.id,
                    "ARMED",
                    order_product="MNQ",
                    signal_product="NAS",
                    message="armed",
                )
            )
            self.assertEqual(len(ctm.load_smart_order_audit_events(base_dir, "entry", entry.id)), 1)
            audits = ctm.list_smart_order_audits(base_dir, "entry")
            self.assertEqual(audits[0]["order_id"], entry.id)

    def test_h1_audit_rows_start_at_activation_and_use_signal_product(self) -> None:
        entry = ctm.CapitalSmartEntry(
            id="entry-audit-2",
            product="MNQ",
            created_at="2026-07-29 09:15:00",
            active_from="2026-07-29 09:15:00",
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
        )
        bars = _h1_rows(
            ("2026-07-29 08:00:00", 27900),
            ("2026-07-29 09:00:00", 28000),
            ("2026-07-29 10:00:00", 28010),
        )
        bars.loc[bars["Date"] == "2026-07-29 10:00:00", "Complete"] = False
        audit = ctm.CapitalSmartEvaluationAudit(
            order_kind="entry",
            order_id=entry.id,
            order_product="MNQ",
            signal_product="NAS",
            evaluation_now="2026-07-29 10:30:00",
            latest_bar_time="2026-07-29 10:00:00",
            latest_completed_bar="2026-07-29 09:00:00",
            decision_bar_time="2026-07-29 09:00:00",
            decision="NO_TRIGGER",
            detail="Close 尚未達門檻",
            rule_status=ctm.SMART_STATUS_ARMED,
        )

        rows = ctm.smart_order_h1_audit_rows(
            entry,
            bars,
            audit,
            quote_snapshot={
                "price": 28012,
                "received_at": "2026-07-29 10:30:00",
                "quote_symbol": "CME,NQ0000",
                "source": "Capital",
            },
        )

        self.assertEqual([row["bar_time"] for row in rows], [
            "2026-07-29 09:00:00",
            "2026-07-29 10:00:00",
        ])
        self.assertTrue(all(row["signal_product"] == "NAS" for row in rows))
        self.assertEqual(rows[-1]["bar_status"], "形成中")
        self.assertEqual(rows[-1]["quote_price"], 28012)

    def test_quote_wait_audit_row_allows_missing_ohlcv(self) -> None:
        entry = ctm.CapitalSmartEntry(
            id="entry-wait-quote",
            product="MNQ",
            status=ctm.SMART_STATUS_ARMED,
            last_checked_bar="2026-07-30 00:00:00",
        )

        row = ctm.smart_order_quote_wait_audit_row(
            entry,
            order_kind="entry",
            signal_product="NAS",
            quote_symbol="NQ",
            quote_snapshot=None,
            evaluation_now="2026-07-30 01:22:18",
        )

        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            self.assertTrue(ctm.append_smart_order_h1_audit(base_dir, "entry", entry.id, row))
            loaded = ctm.load_smart_order_h1_audit(base_dir, "entry", entry.id)

        self.assertEqual(row["bar_time"], "2026-07-30 01:00:00")
        self.assertEqual(loaded.iloc[0]["bar_status"], "等待報價")
        self.assertEqual(loaded.iloc[0]["decision"], "NO_FRESH_QUOTE")
        self.assertTrue(pd.isna(loaded.iloc[0]["open"]))
        self.assertEqual(entry.last_checked_bar, "2026-07-30 00:00:00")

    def test_evaluation_audits_explain_entry_close_and_exit_forming_rules(self) -> None:
        entry = ctm.CapitalSmartEntry(
            id="entry-audit-3",
            product="MNQ",
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            breakout_enabled=True,
            breakout_price=28100,
            breakdown_enabled=True,
            breakdown_price=27900,
            last_checked_bar="2026-07-29 09:00:00",
        )
        entry_bars = _h1_rows(
            ("2026-07-29 09:00:00", 28000),
            ("2026-07-29 10:00:00", 28020),
        )
        entry_audit = ctm.build_smart_entry_evaluation_audit(
            entry,
            entry_bars,
            now="2026-07-29 11:05:00",
            last_checked_before="2026-07-29 09:00:00",
            signal_product="NAS",
        )
        self.assertEqual(entry_audit.decision, "NO_TRIGGER")
        self.assertIn("突破價", entry_audit.detail)
        self.assertIn("跌破價", entry_audit.detail)

        exit_order = ctm.CapitalSmartExit(
            id="exit-audit-1",
            product="MNQ",
            enabled=True,
            status=ctm.SMART_STATUS_ARMED,
            position_side=ctm.SIDE_LONG,
            tp_enabled=True,
            tp_price=28100,
            sl_enabled=True,
            sl_price=27900,
        )
        exit_bars = _h1_rows(("2026-07-29 10:00:00", 28020))
        exit_bars.loc[:, "Complete"] = False
        exit_audit = ctm.build_smart_exit_evaluation_audit(
            exit_order,
            exit_bars,
            now="2026-07-29 10:30:00",
            signal_product="NAS",
        )
        self.assertEqual(exit_audit.decision, "WAITING_H1_CLOSE")
        self.assertIn("High", exit_audit.detail)
        self.assertIn("等待 H1 收 K", exit_audit.detail)


if __name__ == "__main__":
    unittest.main()
