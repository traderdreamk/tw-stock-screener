#!/usr/bin/env python3
"""
台股智選 TW-Screener v7.0 自動化單元與整合測試（tests/test_fetch_twse.py）
執行方式：python3 -m unittest tests/test_fetch_twse.py -v
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "fetch_twse.py"
if not SCRIPT_PATH.exists():
    # 支援在開發輸出目錄旁直接執行
    ALT = Path(__file__).resolve().parent.parent / "fetch_twse.py"
    if ALT.exists():
        SCRIPT_PATH = ALT

spec = importlib.util.spec_from_file_location("fetch_twse", SCRIPT_PATH)
assert spec and spec.loader
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)


class TestDataQualityParsing(unittest.TestCase):
    """SC-A1: 嚴格區分真實零值與缺失／無效字串"""

    def test_to_float_opt_real_zero_vs_missing(self):
        self.assertEqual(ft.to_float_opt(0), 0.0)
        self.assertEqual(ft.to_float_opt("0"), 0.0)
        self.assertEqual(ft.to_float_opt("0.00%"), 0.0)
        self.assertEqual(ft.to_float_opt("1,234.5"), 1234.5)
        self.assertEqual(ft.to_float_opt("<p style=color:green>-12.5</p>"), -12.5)
        for bad in (None, "", "-", "--", "---", "X", "N/A", "NaN", "除息", float("nan"), float("inf"), True):
            self.assertIsNone(ft.to_float_opt(bad), f"Expected None for {bad!r}")


class TestTickSizeLimitUp(unittest.TestCase):
    """SC-B3: 台股 6 級距升降單位漲停價判斷"""

    def test_limit_up_price_all_tiers(self):
        self.assertEqual(ft._tw_limit_up_price(8.00), 8.80)      # <10: 0.01
        self.assertEqual(ft._tw_limit_up_price(25.00), 27.50)    # 10~50: 0.05
        self.assertEqual(ft._tw_limit_up_price(72.00), 79.20)    # 50~100: 0.1
        self.assertEqual(ft._tw_limit_up_price(210.0), 231.0)    # 100~500: 0.5
        self.assertEqual(ft._tw_limit_up_price(615.0), 676.0)    # 500~1000: 1.0 (676.5 -> 676)
        self.assertEqual(ft._tw_limit_up_price(1050.0), 1155.0)  # >=1000: 5.0

    def test_is_tw_limit_up_prevents_false_positive(self):
        # 前收 1000 -> 漲停 1100；收 1095 (+9.5%) 尚未觸及漲停價 1100，不應誤判漲停
        self.assertFalse(ft._is_tw_limit_up(1095.0, 1000.0, 9.5, is_etf=False))
        self.assertTrue(ft._is_tw_limit_up(1100.0, 1000.0, 10.0, is_etf=False))
        # 低價跨檔或取整導致實質漲幅 9.45% 但已達理論漲停價，應正確判為漲停
        self.assertTrue(ft._is_tw_limit_up(1155.0, 1050.0, 10.0, is_etf=False))


class TestTaiwanHolidayCalendar(unittest.TestCase):
    """SC-E3: 除息日前一營業日 fallback 須略過週末與台灣國定休市日"""

    def test_prev_weekday_skips_holidays_and_weekends(self):
        # 2026-01-02 (週五) 前一日為元旦 2026-01-01，應回推至 2025-12-31
        self.assertEqual(ft.prev_weekday_iso("2026-01-02"), "2025-12-31")
        # 2026-04-07 (週二) 前有清明連假 04-06、週日05、週六04、兒童節補假 04-03，應回推至 2026-04-02
        self.assertEqual(ft.prev_weekday_iso("2026-04-07"), "2026-04-02")
        # 2026-05-04 (週一) 前有週日、週六、五一勞動節 2026-05-01，應回推至 2026-04-30
        self.assertEqual(ft.prev_weekday_iso("2026-05-04"), "2026-04-30")


class TestVipBrokerDateAlignmentAndBacktest(unittest.TestCase):
    """SC-A4 / SC-C1 / SC-C3 / SC-C5: 分點日期不一致排除 + T+1 中位數與一字鎖統計"""

    def test_vip_broker_date_mismatch_excluded(self):
        orig_cfg = ft.VIP_BROKERS_CONFIG
        try:
            ft.VIP_BROKERS_CONFIG = [
                ("凱基-台北", "9200", "9268", "隔日沖"),
                ("美林", "1440", "1440", "外資券商"),
                ("高盛", "1480", "1480", "外資券商"),
            ]
            fake_rows = [{"code": "2330", "name": "台積電", "buy": 1000, "sell": 100, "net": 900}]
            # 2 家回傳 115/12/09，1 家落後在 115/12/08
            side_effects = [
                ("m1", "<html>ok</html>", "20261209", "張數"),
                ("m1", "<html>ok</html>", "20261209", "張數"),
                ("m1", "<html>stale</html>", "20261208", "張數"),
            ]
            with mock.patch.object(ft, "safe_get_dj_html", side_effect=side_effects), \
                 mock.patch.object(ft, "parse_dj_zgb_rows", return_value=(fake_rows, [])), \
                 mock.patch.object(ft.time, "sleep"):
                payload, smap = ft.fetch_vip_brokers("2026-12-09")

            self.assertEqual(payload["trade_date"], "2026-12-09")
            self.assertEqual(payload["quality"]["aligned_branches"], 2)
            self.assertEqual(payload["quality"]["mismatched_branches"], 1)
            # 2330 的合買名單只能有 2 家，日期落後的高盛不可混入
            names_in_consensus = [x["name"] for x in smap["2330"]["buy"]]
            self.assertEqual(sorted(names_in_consensus), ["凱基-台北", "美林"])
            self.assertNotIn("高盛", names_in_consensus)
        finally:
            ft.VIP_BROKERS_CONFIG = orig_cfg

    def test_backtest_median_locked_up_and_low_sample(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # 2 天歷史 K 線：2330 隔日一字漲停鎖死，2317 隔日小跌
            hist_by_code = {
                "2330": {
                    "2026-12-08": [100.0, 102.0, 99.0, 100.0, 5000, 1.0, 1000],
                    "2026-12-09": [110.0, 110.0, 110.0, 110.0, 8000, 10.0, 0],  # 一字鎖
                },
                "2317": {
                    "2026-12-08": [200.0, 202.0, 198.0, 200.0, 5000, 1.0, 600],
                    "2026-12-09": [199.0, 201.0, 197.0, 198.0, 4000, -1.0, 0],
                },
            }
            stocks = [
                {"code": "2330", "foreign": 100, "trust": 10, "instTotal": 110, "vipNetLots": 1000},
                {"code": "2317", "foreign": -50, "trust": 0, "instTotal": -50, "vipNetLots": 600},
            ]
            brokers_payload = {
                "trade_date": "2026-12-08",
                "branches": [
                    {"name": "凱基-台北", "status": "ok", "buy": [{"code": "2330", "net": 1000}, {"code": "2317", "net": 600}]},
                    {"name": "高盛", "status": "date_mismatch", "buy": [{"code": "2330", "net": 9999}]},
                ],
            }
            ft.update_chips_and_backtest("2026-12-08", stocks, brokers_payload, hist_by_code, d)
            bt = json.loads((d / "backtest.json").read_text(encoding="utf-8"))
            self.assertEqual(bt["window_days"], ft.MAX_CHIPS_DAYS)
            self.assertIn("價格事件統計", bt["methodology"])
            kgi = next(b for b in bt["branches"] if b["name"] == "凱基-台北")
            gs = next(b for b in bt["branches"] if b["name"] == "高盛")
            self.assertEqual(kgi["samples"], 2)
            self.assertTrue(kgi["lowSample"])
            self.assertEqual(kgi["lockedUpCount"], 1)
            self.assertEqual(kgi["medianClosePct"], 4.5)  # median([10.0, -1.0]) = 4.5
            self.assertEqual(gs["samples"], 0)  # date_mismatch excluded


class TestAtomicWriteAndVolRatioDays(unittest.TestCase):
    """SC-A2 / SC-B2: 原子寫入與量比有效樣本天數"""

    def test_atomic_write_json_clean(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "test.json"
            ft._atomic_write_json(target, {"ok": True, "val": 0})
            self.assertTrue(target.exists())
            self.assertFalse(target.with_suffix(".json.tmp").exists())
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True, "val": 0})

    def test_vol_ratio_requires_min_3_days(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # 僅 1 日歷史 -> volRatioDays=0, volRatio=0.0
            s1 = [{"code": "2330", "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "change": 1.0, "changePct": 1.0, "volume": 5000}]
            ft.update_history_and_compute_momentum("2026-12-01", s1, {}, d)
            self.assertEqual(s1[0]["volRatioDays"], 0)
            self.assertEqual(s1[0]["volRatio"], 0.0)
            # 累積滿 4 日（前 3 日有量）-> volRatioDays=3, volRatio 正常計算
            for day, vol in [("2026-12-02", 5000), ("2026-12-03", 5000), ("2026-12-04", 10000)]:
                row = [{"code": "2330", "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "change": 1.0, "changePct": 1.0, "volume": vol}]
                ft.update_history_and_compute_momentum(day, row, {}, d)
            self.assertEqual(row[0]["volRatioDays"], 3)
            self.assertEqual(row[0]["volRatio"], 2.0)


if __name__ == "__main__":
    unittest.main()
