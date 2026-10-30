from __future__ import annotations

import unittest
from unittest import mock

import recent_entry_scan as res


class RecentEntryScanEngineTests(unittest.TestCase):
    def test_strategy_engine_is_forwarded_to_serial_items(self) -> None:
        item = {"product": "SP", "strategy": "BOX"}
        with mock.patch(
            "recent_entry_scan._scan_recent_entry_item",
            return_value=[],
        ) as scan_item:
            result = res.scan_recent_entries(
                configs={"SP": {}},
                scan_items=[item],
                workers=1,
                strategy_engine="v2",
            )
        self.assertTrue(result.empty)
        self.assertEqual(scan_item.call_args.kwargs["strategy_engine"], "v2")

    def test_invalid_strategy_engine_is_rejected_before_work_starts(self) -> None:
        with self.assertRaises(ValueError):
            res.scan_recent_entries(
                configs={},
                scan_items=[],
                strategy_engine="unknown",
            )


if __name__ == "__main__":
    unittest.main()
