#!/usr/bin/env python3
"""
台股智選 TW-Screener v7.8 自動化單元與整合測試（tests/test_fetch_twse.py）
執行方式：python3 -m unittest tests/test_fetch_twse.py -v
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import math
import tempfile
import re
import unittest
from datetime import datetime, timedelta, timezone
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




class TestInstitutionalQuantIndicatorsAndTdccArchive(unittest.TestCase):
    def test_atr14_wilder_exact_and_insufficient_bars(self):
        # Fewer than 15 bars must return (None, None)
        self.assertEqual(ft._compute_atr14([10]*14, [9]*14, [9.5]*14), (None, None))
        # Constant daily range = 2.0 (H=102, L=100, C=101) for 20 bars -> ATR14 = 2.0, ATR% = 1.98%
        highs = [102.0] * 20
        lows = [100.0] * 20
        closes = [101.0] * 20
        atr, atr_pct = ft._compute_atr14(highs, lows, closes)
        self.assertEqual(atr, 2.0)
        self.assertAlmostEqual(atr_pct, 1.98, places=2)

    def test_bb_width_squeeze_and_insufficient_bars(self):
        self.assertIsNone(ft._compute_bb_width([100.0] * 19, 20))
        # Flat prices -> bandwidth == 0.0
        self.assertEqual(ft._compute_bb_width([50.0] * 20, 20), 0.0)
        # Alternating 98 and 102 -> mean=100, std=2 -> 4*2/100*100 = 8.0%
        alt = [98.0 if i % 2 == 0 else 102.0 for i in range(20)]
        self.assertEqual(ft._compute_bb_width(alt, 20), 8.0)

    def test_tdcc_weekly_archive_accepts_iso_hyphen_weeks(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            arch_root = data_dir / "archive"
            data_dir.mkdir(parents=True)
            tdcc_payload = {
                "weeks": ["2026-12-04", "2026-12-11"],
                "series": {
                    "2330": {
                        "2026-12-04": [86.4, 84.1, 1420000],
                        "2026-12-11": [86.8, 84.5, 1415000],
                    }
                },
            }
            (data_dir / "tdcc_history.json").write_text(json.dumps(tdcc_payload), encoding="utf-8")
            latest_wk, stored_wks, total_bytes = ft._archive_tdcc_weeks(data_dir, arch_root)
            self.assertEqual(latest_wk, "20261211")
            self.assertEqual(stored_wks, ["20261204", "20261211"])
            self.assertGreater(total_bytes, 0)
            self.assertTrue((arch_root / "tdcc" / "20261204.json.gz").exists())
            self.assertTrue((arch_root / "tdcc" / "20261211.json.gz").exists())




class TestV72HeavyMaintenanceRegressions(unittest.TestCase):
    def test_parse_tw_date_iso_ad_before_roc(self) -> None:
        self.assertEqual(ft.parse_tw_date_iso("2026-12-15"), "2026-12-15")
        self.assertEqual(ft.parse_tw_date_iso("2099-05-01"), "2099-05-01")
        self.assertEqual(ft.parse_tw_date_iso("115/12/15"), "2026-12-15")
        self.assertEqual(ft.parse_tw_date_iso("115年03月05日"), "2026-03-05")

    def test_ex_dividend_change_pct_preserved_and_sign_flip_repaired(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            # Day1 close=100, Day2 ex-div close=96 with official +1.05% (filled dividend), Day3 corrupted sign-flip +3.12% when close dropped 96->93 (-3.12%)
            hist_seed = {
                "v": 2,
                "dates": ["2026-12-10", "2026-12-11", "2026-12-14"],
                "series": {
                    "2330": [
                        [0, 100.0, 101.0, 99.0, 100.0, 1000, 0.0, 0],
                        [1, 95.0, 96.5, 94.5, 96.0, 1200, 1.05, 0],
                        [2, 95.0, 95.5, 92.5, 93.0, 1100, 3.12, 0],
                    ]
                },
            }
            (data_dir / "history.json").write_text(json.dumps(hist_seed), encoding="utf-8")
            stocks = [{
                "code": "2330", "name": "台積電", "market": "TWSE", "sector": "半導體業",
                "open": 93.0, "high": 94.0, "low": 92.5, "close": 93.5,
                "change": 0.5, "changePct": 0.54, "volume": 1000, "turnover": 0.93,
            }]
            _, by_code = ft.update_history_and_compute_momentum("2026-12-15", stocks, {}, data_dir)
            # Ex-dividend Day2 (+1.05%) MUST be preserved, NOT overwritten to -4.0%
            self.assertEqual(by_code["2330"]["2026-12-11"][5], 1.05)
            # Sign-flipped Day3 (+3.12% vs raw -3.12%) MUST be repaired to -3.12%
            self.assertEqual(by_code["2330"]["2026-12-14"][5], -3.12)

    def test_ex_dividend_today_limit_up_uses_official_ref_price(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            # Yesterday close=100; today went ex-div 10 -> ref=90, limit-up=99.0 (+10.0%)
            hist_seed = {
                "v": 2,
                "dates": ["2026-12-14"],
                "series": {"2454": [[0, 100.0, 100.0, 100.0, 100.0, 1000, 0.0, 0]]},
            }
            (data_dir / "history.json").write_text(json.dumps(hist_seed), encoding="utf-8")
            stocks = [{
                "code": "2454", "name": "聯發科", "market": "TWSE", "sector": "半導體業",
                "open": 95.0, "high": 99.0, "low": 95.0, "close": 99.0,
                "change": 9.0, "changePct": 10.0, "volume": 2000, "turnover": 1.98,
            }]
            ft.update_history_and_compute_momentum("2026-12-15", stocks, {}, data_dir)
            self.assertTrue(stocks[0]["isLimitUp"])

    def test_inst_streak_preserved_when_inst_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            chips_seed = {
                "dates": ["2026-12-11", "2026-12-14"],
                "inst": {"2330": {"2026-12-11": [500, 100, 600, 200], "2026-12-14": [800, 200, 1000, 300]}},
                "branchBuys": {},
            }
            (data_dir / "chips_history.json").write_text(json.dumps(chips_seed), encoding="utf-8")
            stocks = [{
                "code": "2330", "foreign": 0, "trust": 0, "instTotal": 0,
                "vipNetLots": 0, "instAvailable": False,
            }]
            ft.update_chips_and_backtest("2026-12-15", stocks, {"trade_date": "2026-12-15", "branches": []}, {}, data_dir)
            self.assertEqual(stocks[0]["foreignStreak"], 2)
            self.assertEqual(stocks[0]["instStreak"], 2)

    def test_strict_same_day_t86_and_daytrade_no_stale_fallback(self) -> None:
        calls = []
        def fake_get(url, params=None, **kwargs):
            calls.append((url, params))
            return {"stat": "很抱歉，沒有符合條件的資料!"}
        orig = ft.safe_get_json
        ft.safe_get_json = fake_get
        try:
            self.assertEqual(ft.fetch_twse_t86("2026-12-15"), {})
            self.assertEqual(ft.fetch_twse_day_trade("2026-12-15"), {})
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][1]["date"], "20261215")
            self.assertEqual(calls[1][1]["date"], "20261215")
        finally:
            ft.safe_get_json = orig

    def test_backfill_tpex_negative_change_not_double_negated(self) -> None:
        import importlib.util
        bf_spec = importlib.util.spec_from_file_location("backfill_history", Path(__file__).resolve().parent.parent / "scripts/backfill_history.py")
        bf = importlib.util.module_from_spec(bf_spec)
        bf_spec.loader.exec_module(bf)
        diff_raw = "-1.50"
        is_neg = bool(re.search(r"[-－▼▽]", diff_raw))
        diff = -abs(bf.to_float(diff_raw)) if is_neg else abs(bf.to_float(diff_raw))
        self.assertEqual(diff, -1.5)


class TestV73DeepAuditRegressions(unittest.TestCase):
    """v7.3 全站深度檢修回歸測試（P0 資料鍵名與跨日隔離 + P1/P2 指標與邊界防禦）"""

    def test_tpex_3insti_parses_official_difference_keys_and_enforces_same_day(self) -> None:
        # 實測 TPEx OpenAPI 真實鍵名（含空白拼字 "Include Mainland" 與 "-Difference"）
        rows = [
            {
                "Date": "1151222",
                "SecuritiesCompanyCode": "6488",
                "ForeignInvestorsInclude MainlandAreaInvestors-Difference": "123000",
                "SecuritiesInvestmentTrustCompanies-Difference": "-50000",
                "Dealers-Difference": "27000",
                "TotalDifference": "100000",
            },
            {
                "Date": "1151221",  # 落後前一日，應被嚴格排除
                "SecuritiesCompanyCode": "8069",
                "ForeignInvestorsInclude MainlandAreaInvestors-Difference": "999000",
                "SecuritiesInvestmentTrustCompanies-Difference": "0",
                "Dealers-Difference": "0",
                "TotalDifference": "999000",
            },
        ]
        parsed = ft._parse_tpex_3insti_rows(rows, target_date_iso="2026-12-22")
        self.assertIn("6488", parsed)
        self.assertEqual(parsed["6488"], {"foreign": 123, "trust": -50, "dealer": 27, "instTotal": 100})
        self.assertNotIn("8069", parsed)

    def test_tpex_margin_parses_official_keys_and_enforces_same_day(self) -> None:
        # 實測 TPEx OpenAPI 融資券真實鍵名（不含 Of）
        live_rows = [{
            "Date": "1151222",
            "SecuritiesCompanyCode": "6488",
            "MarginPurchaseBalancePreviousDay": "1,000",
            "MarginPurchaseBalance": "1,250",
            "ShortSaleBalancePreviousDay": "80",
            "ShortSaleBalance": "50",
        }]
        with mock.patch.object(ft, "safe_get_json", return_value=live_rows):
            res_ok = ft.fetch_tpex_margin("2026-12-22")
            res_stale = ft.fetch_tpex_margin("2026-12-23")
        self.assertEqual(res_ok["6488"], {"marginBalance": 1250, "marginChg": 250, "shortBalance": 50, "shortChg": -30})
        self.assertEqual(res_stale, {})

    def test_tpex_prepost_exright_date_typo_key(self) -> None:
        # 實測 TPEx 除權息預告鍵名含雙 r 拼字 "ExRrightsExDividendDate"
        def fake_get(url, params=None, **kwargs):
            if "tpex_exright_prepost" in url:
                return [{
                    "SecuritiesCompanyCode": "00942B",
                    "ExRrightsExDividendDate": "1151225",
                    "CashDividend": "0.10",
                }]
            return {}
        with mock.patch.object(ft, "safe_get_json", side_effect=fake_get):
            raw_map = ft.fetch_etf_dividends_1y("2026-12-22")
        self.assertIn("00942B", raw_map)
        self.assertIn("2026-12-25", raw_map["00942B"])
        self.assertAlmostEqual(raw_map["00942B"]["2026-12-25"]["div"], 0.1, places=4)

    def test_tpex_stale_date_triggers_rwd_fallback_and_history_not_duplicated(self) -> None:
        # Part A: OpenAPI 上櫃報價雖有 >=200 筆但日期落後上市主交易日，必須觸發 RWD 備援升級至當日
        stale_rows = [
            {
                "Date": "1151221", "SecuritiesCompanyCode": f"{3000 + i}", "CompanyName": f"測試{i}",
                "Open": "50", "High": "51", "Low": "49", "Close": "50.5", "Change": "+0.5",
                "TradingShares": "500000", "TransactionAmount": "25000000",
            }
            for i in range(210)
        ]
        fresh_rows = [
            {
                "Date": "1151222", "SecuritiesCompanyCode": "6488", "CompanyName": "環球晶",
                "Open": "400", "High": "410", "Low": "398", "Close": "408", "Change": "+8",
                "TradingShares": "1000000", "TransactionAmount": "408000000",
            }
        ]
        def fake_get(url, params=None, **kwargs):
            if "tpex_mainboard_daily_close_quotes" in url:
                return stale_rows
            return []
        with mock.patch.object(ft, "safe_get_json", side_effect=fake_get), \
             mock.patch.object(ft, "_fetch_tpex_rwd_fallback", return_value=("2026-12-22", fresh_rows)) as mock_fb:
            tpex_date, tpex_stocks, _ = ft.fetch_tpex_stocks({}, ref_trade_date="2026-12-22")
        mock_fb.assert_called_once_with("2026-12-22")
        self.assertEqual(tpex_date, "2026-12-22")
        self.assertEqual(len(tpex_stocks), 1)
        self.assertEqual(tpex_stocks[0]["code"], "6488")

        # Part B: 若上櫃備援仍落後，history.json 不得將前日上櫃 K 線複製成今日
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            hist_seed = {
                "v": 2,
                "dates": ["2026-12-21"],
                "series": {
                    "2330": [[0, 1000.0, 1010.0, 995.0, 1005.0, 20000, 0.5, 0]],
                    "6488": [[0, 400.0, 405.0, 395.0, 402.0, 3000, 0.5, 0]],
                },
            }
            (data_dir / "history.json").write_text(json.dumps(hist_seed), encoding="utf-8")
            stocks = [
                {"code": "2330", "market": "TWSE", "open": 1010.0, "high": 1020.0, "low": 1005.0, "close": 1015.0, "change": 10.0, "changePct": 1.0, "volume": 25000},
                {"code": "6488", "market": "TPEx", "open": 400.0, "high": 405.0, "low": 395.0, "close": 402.0, "change": 2.0, "changePct": 0.5, "volume": 3000},
            ]
            _, by_code = ft.update_history_and_compute_momentum(
                "2026-12-22", stocks, {}, data_dir,
                market_dates={"TWSE": "2026-12-22", "TPEx": "2026-12-21"},
            )
            self.assertIn("2026-12-22", by_code["2330"])
            self.assertNotIn("2026-12-22", by_code["6488"])

    def test_vip_unaligned_does_not_contaminate_chips_history_or_streak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            chips_seed = {
                "dates": ["2026-12-18", "2026-12-21"],
                "inst": {
                    "2330": {
                        "2026-12-18": [500, 100, 600, 200],
                        "2026-12-21": [800, 200, 1000, 300],
                    }
                },
                "branchBuys": {
                    "2026-12-21": {
                        "凱基-台北": [["2330", 800]],
                        "美林": [["2330", 600]],
                    }
                },
            }
            (data_dir / "chips_history.json").write_text(json.dumps(chips_seed), encoding="utf-8")
            stocks = [{
                "code": "2330", "foreign": 400, "trust": 50, "instTotal": 450,
                "vipNetLots": 999, "instAvailable": True,
            }]
            # 16:30 班次情境：三大法人已更新至 12-22，但 VIP 分點仍停在 12-21 且暫缺一家分點
            unaligned_brokers = {
                "trade_date": "2026-12-21",
                "date_aligned_with_market": False,
                "branches": [
                    {"name": "凱基-台北", "status": "ok", "buy": [{"code": "2330", "net": 800}]},
                ],
            }
            ft.update_chips_and_backtest("2026-12-22", stocks, unaligned_brokers, {}, data_dir)
            # 法人連買升級至 3 日，但 VIP 必須維持前日 2 連買與 5 日淨買 500 張（不可歸零或重複加計 999）
            self.assertEqual(stocks[0]["instStreak"], 3)
            self.assertEqual(stocks[0]["vipStreak"], 2)
            self.assertEqual(stocks[0]["vip5dNet"], 500)
            saved = json.loads((data_dir / "chips_history.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["inst"]["2330"]["2026-12-22"][3], 0)
            # 前一日 branchBuys 不可被不完整抓取覆寫縮水
            self.assertEqual(len(saved["branchBuys"]["2026-12-21"]), 2)

    def test_ipo_no_limit_not_marked_limit_up_and_exdiv_history_streak_preserved(self) -> None:
        # 新上市櫃前 5 日無漲跌幅限制（例如 7801 +28.69%）不可誤判為漲停
        self.assertFalse(ft._is_tw_limit_up(91.5, 71.1, 28.69, is_etf=False))
        # 驗證歷史除息日收漲停 + 今日再收漲停，limitUpStreak 應連續計為 2
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            # Day0 close=100; Day1 除息 10 元 -> 平盤參考 90，漲停價 99.0 (+10.0%)
            hist_seed = {
                "v": 2,
                "dates": ["2026-12-18", "2026-12-21"],
                "series": {
                    "2454": [
                        [0, 100.0, 100.0, 100.0, 100.0, 1000, 0.0, 0],
                        [1, 95.0, 99.0, 95.0, 99.0, 2000, 10.0, 0],
                    ]
                },
            }
            (data_dir / "history.json").write_text(json.dumps(hist_seed), encoding="utf-8")
            # Day2 參考價 99.0 -> 理論漲停價 108.5 (99*1.1=108.9 -> tick 0.5 -> 108.5)
            stocks = [{
                "code": "2454", "market": "TWSE",
                "open": 105.0, "high": 108.5, "low": 104.5, "close": 108.5,
                "change": 9.5, "changePct": 9.60, "volume": 2500,
            }]
            ft.update_history_and_compute_momentum("2026-12-22", stocks, {}, data_dir)
            self.assertTrue(stocks[0]["isLimitUp"])
            self.assertEqual(stocks[0]["limitUpStreak"], 2)

    def test_rsi14_flat_prices_returns_50_and_atr14_skips_zero_bars(self) -> None:
        # 連續平盤無漲跌時，RSI14 應為中性 50.0 而非超買 100.0
        self.assertEqual(ft._compute_rsi14([100.0] * 20), 50.0)
        # 停牌零價 K 棒不應製造偽造跳空拉爆 ATR14
        highs = [102.0] * 10 + [0.0] + [102.0] * 10
        lows = [100.0] * 10 + [0.0] + [100.0] * 10
        closes = [101.0] * 10 + [0.0] + [101.0] * 10
        atr, atr_pct = ft._compute_atr14(highs, lows, closes)
        self.assertEqual(atr, 2.0)
        self.assertAlmostEqual(atr_pct, 1.98, places=2)

    def test_backtest_locked_up_requires_exact_limit_up_and_zero_range(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            hist_by_code = {
                "2330": {  # 真一字漲停鎖死：ref 100 -> 110, H==L==O==110
                    "2026-12-21": [100.0, 100.0, 100.0, 100.0, 5000, 0.0, 800],
                    "2026-12-22": [110.0, 110.0, 110.0, 110.0, 6000, 10.0, 0],
                },
                "2317": {  # 開在 +9.5% 但未達 110.0 漲停價，即使 H==L 也不算鎖漲停
                    "2026-12-21": [100.0, 100.0, 100.0, 100.0, 5000, 0.0, 800],
                    "2026-12-22": [109.5, 109.5, 109.5, 109.5, 6000, 9.5, 0],
                },
                "2454": {  # 高價股 500->550 開漲停但盤中曾回落 1 檔至 549，有打開不計一字鎖
                    "2026-12-21": [500.0, 500.0, 500.0, 500.0, 5000, 0.0, 800],
                    "2026-12-22": [550.0, 550.0, 549.0, 550.0, 6000, 10.0, 0],
                },
            }
            stocks = [
                {"code": c, "foreign": 0, "trust": 0, "instTotal": 0, "vipNetLots": 800}
                for c in ("2330", "2317", "2454")
            ]
            brokers_payload = {
                "trade_date": "2026-12-21",
                "branches": [
                    {
                        "name": "凱基-台北",
                        "status": "ok",
                        "buy": [{"code": "2330", "net": 800}, {"code": "2317", "net": 800}, {"code": "2454", "net": 800}],
                    }
                ],
            }
            ft.update_chips_and_backtest("2026-12-21", stocks, brokers_payload, hist_by_code, d)
            bt = json.loads((d / "backtest.json").read_text(encoding="utf-8"))
            kgi = next(b for b in bt["branches"] if b["name"] == "凱基-台北")
            self.assertEqual(kgi["samples"], 3)
            self.assertEqual(kgi["lockedUpCount"], 1)

    def test_etf_nav_missing_premium_stays_none_not_zero(self) -> None:
        fake_resp = mock.MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "a1": [{
                "msgArray": [
                    {"a": "0050", "f": "195.0", "g": "", "e": ""},
                    {"a": "0056", "f": "37.0", "g": "0.00", "e": "37.0"},
                ]
            }]
        }
        with mock.patch.object(ft.HTTP_SESSION, "get", return_value=fake_resp):
            nav_map = ft.fetch_etf_nav_premium()
        self.assertEqual(nav_map["0050"]["nav"], 195.0)
        self.assertIsNone(nav_map["0050"]["premium"])
        self.assertEqual(nav_map["0056"]["premium"], 0.0)

    def test_us_macro_prefers_previous_close_over_chart_previous_close(self) -> None:
        fake_resp = mock.MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "chart": {
                "result": [{
                    "meta": {
                        "regularMarketPrice": 102.0,
                        "previousClose": 100.0,
                        "chartPreviousClose": 90.0,
                    },
                    "timestamp": [1734739200],
                    "indicators": {"quote": [{"close": [102.0]}]},
                }]
            }
        }
        with mock.patch.object(ft.requests, "get", return_value=fake_resp), \
             mock.patch.object(ft.time, "sleep"):
            snap = ft.fetch_us_macro_snapshot()
        sox = next((x for x in snap.get("symbols", []) if x.get("short") == "SOX"), None)
        self.assertIsNotNone(sox)
        self.assertEqual(sox["changePct"], 2.0)


class TestV74QuantAndTaifexUpgrades(unittest.TestCase):
    """v7.4 量化口徑對齊（6 級距跌停、MA5 滿 5 日）與期交所雙源免費 CSV 備援測試"""

    def test_limit_down_price_all_tiers_and_ipo_exclusion(self) -> None:
        # 驗證全部 6 級距升降單位跌停價（無條件進位，確保跌幅不超過 10%）
        self.assertEqual(ft._tw_limit_down_price(8.00), 7.20)      # <10: 0.01
        self.assertEqual(ft._tw_limit_down_price(11.15), 10.05)    # 10~50: 0.05 (10.035 -> 10.05)
        self.assertEqual(ft._tw_limit_down_price(11.10), 9.99)     # 跨10元邊界 (<10: 0.01)
        self.assertEqual(ft._tw_limit_down_price(55.60), 50.10)    # 50~100: 0.1 (50.04 -> 50.10)
        self.assertEqual(ft._tw_limit_down_price(111.5), 100.5)    # 100~500: 0.5 (100.35 -> 100.5)
        self.assertEqual(ft._tw_limit_down_price(556.0), 501.0)    # 500~1000: 1.0 (500.4 -> 501.0)
        self.assertEqual(ft._tw_limit_down_price(1115.0), 1005.0)  # >=1000: 5.0 (1003.5 -> 1005.0)
        self.assertEqual(ft._tw_limit_down_price(1110.0), 999.0)   # 跨1000邊界 (<1000: 1.0)
        self.assertEqual(ft._tw_limit_down_price(1000.0), 900.0)   # 整數邊界不誤進位

        # 千金股跌 -9.5% (1000 -> 905) 未觸跌停價 900，不應誤判跌停；觸 900 才判跌停
        self.assertFalse(ft._is_tw_limit_down(905.0, 1000.0, -9.5, is_etf=False))
        self.assertTrue(ft._is_tw_limit_down(900.0, 1000.0, -10.0, is_etf=False))
        # 新股前 5 日無漲跌幅大跌 -28% 不可誤判跌停
        self.assertFalse(ft._is_tw_limit_down(72.0, 100.0, -28.0, is_etf=False))

    def test_ma5_requires_min_5_trading_days_and_sets_is_limit_down(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            # 第 1~4 個交易日：ma5 必為 None，aboveMa5 必為 False
            for idx, day in enumerate(("2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"), start=1):
                s = [{"code": "7801", "market": "TPEx", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0 + idx, "change": 1.0, "changePct": 1.0, "volume": 1000}]
                ft.update_history_and_compute_momentum(day, s, {}, d)
                self.assertIsNone(s[0]["ma5"], f"Day {idx} should have ma5=None")
                self.assertFalse(s[0]["aboveMa5"])
                self.assertEqual(s[0]["maAlign"], "neutral")
                self.assertFalse(s[0]["isLimitDown"])
            # 第 5 個交易日（跌停：前收 104.0 -> 跌停 93.60）：ma5 開始生效，isLimitDown 為 True
            s5 = [{"code": "7801", "market": "TPEx", "open": 95.0, "high": 95.0, "low": 93.6, "close": 93.6, "change": -10.4, "changePct": -10.0, "volume": 2000}]
            ft.update_history_and_compute_momentum("2026-12-21", s5, {}, d)
            expected_ma5 = round((101.0 + 102.0 + 103.0 + 104.0 + 93.6) / 5.0, 2)
            self.assertEqual(s5[0]["ma5"], expected_ma5)
            self.assertFalse(s5[0]["aboveMa5"])
            self.assertTrue(s5[0]["isLimitDown"])

    def test_taifex_fut_daily_oi_csv_fallback_parses_general_session_only(self) -> None:
        # 驗證 futDataDown 僅加總「一般」時段且排除價差月份（含 '/'）
        csv_body = (
            "交易日期,契約,到期月份(週別),開盤價,最高價,最低價,收盤價,漲跌價,漲跌%,成交量,結算價,未沖銷契約數,交易時段\n"
            "2026/12/22,MTX,202701,23000,23100,22900,23050,50,0.2,1000,23050,20000,一般\n"
            "2026/12/22,MTX,202702,23010,23110,22910,23060,50,0.2,500,23060,7675,一般\n"
            "2026/12/22,MTX,202701/202702,10,10,10,10,0,0,50,10,9999,一般\n"
            "2026/12/22,MTX,202701,23000,23000,23000,23000,0,0,200,23000,8888,盤後\n"
        ).encode("cp950")
        def fake_post(url, data=None, **kwargs):
            resp = mock.MagicMock()
            resp.raise_for_status.return_value = None
            cid = (data or {}).get("commodity_id", "")
            resp.content = csv_body.replace(b"MTX", cid.encode("ascii")) if cid in ("TX", "MTX", "TMF") else b""
            return resp
        with mock.patch.object(ft.requests, "post", side_effect=fake_post), \
             mock.patch.object(ft.time, "sleep"):
            oi_map = ft._fetch_taifex_fut_daily_oi_csv(ft.datetime(2026, 12, 18), ft.datetime(2026, 12, 22))
        self.assertIn("2026-12-22", oi_map)
        self.assertEqual(oi_map["2026-12-22"]["MTX"], 27675)
        self.assertEqual(oi_map["2026-12-22"]["TX"], 27675)

    def test_taifex_opt_cp_csv_fallback_parses_calls_and_puts(self) -> None:
        csv_body = (
            "日期,商品名稱,買賣權別,身份別,買方交易口數,買方交易契約金額(千元),賣方交易口數,賣方交易契約金額(千元),交易口數買賣淨額,交易契約金額買賣淨額(千元),買方未平倉口數,買方未平倉契約金額(千元),賣方未平倉口數,賣方未平倉契約金額(千元),未平倉口數買賣淨額,未平倉契約金額買賣淨額(千元)\n"
            "2026/12/22,臺指選擇權,CALL,外資及陸資,100,1000,50,500,50,500,30000,1400000,15000,400000,15000,1000000\n"
            "2026/12/22,臺指選擇權,PUT,外資及陸資,100,1000,50,500,50,500,10000,300000,12000,400000,-2000,-100000\n"
        ).encode("cp950")
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_resp.content = csv_body
        with mock.patch.object(ft.requests, "post", return_value=fake_resp):
            rows = ft._fetch_taifex_opt_cp_csv(ft.datetime(2026, 12, 18), ft.datetime(2026, 12, 22))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["CallPut"], "CALL")
        self.assertEqual(rows[0]["OpenInterest(Net)"], "15000")
        self.assertEqual(rows[1]["CallPut"], "PUT")
        self.assertEqual(rows[1]["ContractValueofOpenInterest(Net)(Thousands)"], "-100000")

    def test_fetch_and_update_macro_recovers_mtx_ratio_and_txo_via_csv_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            # 先種子一份前一日缺少 mtxTotalOI / mtxRetailRatio 與 txoForeignCallOiNet 的 macro.json
            seed = {
                "version": "6.0",
                "trade_date": "2026-12-21",
                "history": [
                    {"date": "2026-12-21", "taiex": 23000.0, "txForeignOiNet": -40000, "mtxRetailNet": 5600, "tmfRetailNet": 14000}
                ],
            }
            (data_dir / "macro.json").write_text(json.dumps(seed), encoding="utf-8")

            fi_csv_rows = [
                {"Date": "2026/12/22", "ContractCode": "臺股期貨", "Item": "外資及陸資", "OpenInterest(Net)": "-42000", "OpenInterest(Long)": "10000", "OpenInterest(Short)": "52000", "TradingVolume(Net)": "-2000"},
                {"Date": "2026/12/22", "ContractCode": "小型臺指期貨", "Item": "外資及陸資", "OpenInterest(Net)": "-3000", "OpenInterest(Long)": "0", "OpenInterest(Short)": "3000", "TradingVolume(Net)": "0"},
                {"Date": "2026/12/22", "ContractCode": "小型臺指期貨", "Item": "投信", "OpenInterest(Net)": "0", "OpenInterest(Long)": "0", "OpenInterest(Short)": "0", "TradingVolume(Net)": "0"},
                {"Date": "2026/12/22", "ContractCode": "小型臺指期貨", "Item": "自營商", "OpenInterest(Net)": "0", "OpenInterest(Long)": "0", "OpenInterest(Short)": "0", "TradingVolume(Net)": "0"},
                {"Date": "2026/12/22", "ContractCode": "微型臺指期貨", "Item": "外資及陸資", "OpenInterest(Net)": "-7500", "OpenInterest(Long)": "0", "OpenInterest(Short)": "7500", "TradingVolume(Net)": "0"},
            ]
            daily_oi_csv = {
                "2026-12-21": {"TX": 120000, "MTX": 28000, "TMF": 70000},
                "2026-12-22": {"TX": 124000, "MTX": 30000, "TMF": 75000},
            }
            opt_cp_csv = [
                {"Date": "2026/12/21", "ContractCode": "臺指選擇權", "CallPut": "CALL", "Item": "外資及陸資", "OpenInterest(Net)": "12000", "ContractValueofOpenInterest(Net)(Thousands)": "800000"},
                {"Date": "2026/12/22", "ContractCode": "臺指選擇權", "CallPut": "CALL", "Item": "外資及陸資", "OpenInterest(Net)": "16000", "ContractValueofOpenInterest(Net)(Thousands)": "1000000"},
                {"Date": "2026/12/22", "ContractCode": "臺指選擇權", "CallPut": "PUT", "Item": "外資及陸資", "OpenInterest(Net)": "-1500", "ContractValueofOpenInterest(Net)(Thousands)": "-50000"},
            ]
            # 模擬 TAIFEX OpenAPI 全數限流失敗（回傳 []），完全仰賴免費 CSV 備援復原
            with mock.patch.object(ft, "fetch_us_macro_snapshot", return_value={"updated_at": "2026-12-22T20:00:00+08:00", "symbols": []}), \
                 mock.patch.object(ft, "safe_get_json", return_value={}), \
                 mock.patch.object(ft, "_safe_get_taifex_rows", return_value=[]), \
                 mock.patch.object(ft, "_fetch_taifex_fut_insti_csv", return_value=fi_csv_rows), \
                 mock.patch.object(ft, "_fetch_taifex_fut_daily_oi_csv", return_value=daily_oi_csv), \
                 mock.patch.object(ft, "_fetch_taifex_opt_cp_csv", return_value=opt_cp_csv), \
                 mock.patch.object(ft.time, "sleep"):
                out = ft.fetch_and_update_macro("2026-12-22", data_dir)

            self.assertTrue(out["source_status"]["taifex_fut"])
            self.assertTrue(out["source_status"]["taifex_opt"])
            # 當日 12-22 復原成功（retail_mtx = +3000 / 30000 = +10.0%）
            self.assertEqual(out["latest"]["mtxRetailRatio"], 10.0)
            self.assertEqual(out["latest"]["tmfRetailRatio"], 10.0)
            self.assertEqual(out["latest"]["txoForeignCallOiNet"], 16000)
            self.assertEqual(out["latest"]["txoForeignPutOiNet"], -1500)
            self.assertEqual(out["field_dates"]["mtxRetailRatio"], "2026-12-22")
            self.assertEqual(out["field_dates"]["txoForeignCallOiNet"], "2026-12-22")
            # 前一日 12-21 缺口亦自動回補（5600 / 28000 = 20.0%）
            d21 = next(r for r in out["history"] if r["date"] == "2026-12-21")
            self.assertEqual(d21["mtxRetailRatio"], 20.0)
            self.assertEqual(d21["txoForeignCallOiNet"], 12000)


class TestV76PropDeskUpgrades(unittest.TestCase):
    """v7.6 小型自營交易室盤後決策系統：上櫃當沖、借券與時間閘門、十大特定法人期貨、90 日總經與 RS Rating"""

    def test_fetch_tpex_day_trade_exact_date_and_shares_to_lots(self):
        class _DummyResp:
            def __init__(self, payload):
                self._p = payload
            def raise_for_status(self):
                return None
            def json(self):
                return self._p

        ok_payload = {
            "stat": "ok",
            "date": "20261222",
            "tables": [
                {"fields": ["市場彙總"], "data": [["合計", "100"]]},
                {
                    "date": "115/12/22",
                    "fields": ["證券代號", "證券名稱", "暫停現股賣出後現股當沖註記", "當日沖銷交易成交股數", "當日沖銷交易買進成交金額", "當日沖銷交易賣出成交金額"],
                    "data": [
                        ["4979", "華星光", "", "2,840,000", "550,000,000", "551,000,000"],
                        ["8299", "群聯", "", "500,600", "250,000,000", "251,000,000"],
                        ["BAD", "無效代號", "", "1,000,000", "1", "1"],
                    ],
                },
            ],
        }
        with mock.patch.object(ft.HTTP_SESSION, "post", return_value=_DummyResp(ok_payload)):
            dt = ft.fetch_tpex_day_trade("2026-12-22")
        self.assertEqual(dt["4979"]["dayTradeLots"], 2840)
        self.assertEqual(dt["8299"]["dayTradeLots"], 501)
        self.assertEqual(dt["4979"]["dayTradeDate"], "20261222")
        self.assertNotIn("BAD", dt)

        # 根日期或表內日期不符（前日資料）必須嚴格拒絕回傳 {}
        stale_root = {**ok_payload, "date": "20261221"}
        with mock.patch.object(ft.HTTP_SESSION, "post", return_value=_DummyResp(stale_root)):
            self.assertEqual(ft.fetch_tpex_day_trade("2026-12-22"), {})

        stale_table = {
            "stat": "ok",
            "date": "20261222",
            "tables": [ok_payload["tables"][0], {**ok_payload["tables"][1], "date": "115/12/21"}],
        }
        with mock.patch.object(ft.HTTP_SESSION, "post", return_value=_DummyResp(stale_table)):
            self.assertEqual(ft.fetch_tpex_day_trade("2026-12-22"), {})

    def test_should_fetch_sbl_time_gate(self):
        tz = timezone(timedelta(hours=8))
        # 同日早班 14:30 / 18:00 / 19:59 一律跳過
        self.assertFalse(ft.should_fetch_sbl("2026-12-22", now_tw=datetime(2026, 12, 22, 14, 30, tzinfo=tz), force_full=False))
        self.assertFalse(ft.should_fetch_sbl("2026-12-22", now_tw=datetime(2026, 12, 22, 18, 0, tzinfo=tz), force_full=False))
        self.assertFalse(ft.should_fetch_sbl("2026-12-22", now_tw=datetime(2026, 12, 22, 19, 59, tzinfo=tz), force_full=False))
        # 同日 >= 20:00 放行
        self.assertTrue(ft.should_fetch_sbl("2026-12-22", now_tw=datetime(2026, 12, 22, 20, 0, tzinfo=tz), force_full=False))
        self.assertTrue(ft.should_fetch_sbl("2026-12-22", now_tw=datetime(2026, 12, 22, 21, 30, tzinfo=tz), force_full=False))
        # 隔日或歷史補跑 (trade_date < today_tw) 即使上午也放行
        self.assertTrue(ft.should_fetch_sbl("2026-12-21", now_tw=datetime(2026, 12, 22, 9, 0, tzinfo=tz), force_full=False))
        # 手動 full 模式 (force_full=True) 任何時段皆放行
        self.assertTrue(ft.should_fetch_sbl("2026-12-22", now_tw=datetime(2026, 12, 22, 14, 30, tzinfo=tz), force_full=True))

    def test_fetch_twse_and_tpex_sbl_shares_to_lots_and_duplicate_headers(self):
        # 15 欄真實官方表頭（含重複之「前日餘額」與「當日餘額」分別屬於融券與借券）
        fields15 = [
            "股票代號", "股票名稱",
            "前日餘額", "賣出", "買進", "現券", "當日餘額", "限額",
            "前日餘額", "當日賣出", "當日還券", "當日調整", "當日餘額", "次一營業日可限額", "備註",
        ]
        # 測試股數相減（含調整）：前日 5,000,400 股、當日賣出 100,000、當日還券 450,000、調整 -50,000 -> 當日餘額 4,600,400 股 -> 差額 -400,000 股 = -400 張
        twse_payload = {
            "stat": "OK",
            "date": "20261222",
            "fields": fields15,
            "data": [
                ["2330", "台積電", "100", "10", "5", "0", "105", "999", "5,000,400", "100,000", "450,000", "-50,000", "4,600,400", "9,999,000", ""],
            ],
        }
        with mock.patch.object(ft, "safe_get_json", return_value=twse_payload):
            tw = ft.fetch_twse_sbl("2026-12-22")
        self.assertEqual(tw["2330"]["sblBalance"], 4600)
        self.assertEqual(tw["2330"]["sblChg"], -400)
        self.assertEqual(tw["2330"]["sblSell"], 100)
        self.assertEqual(tw["2330"]["sblReturn"], 450)

        # 上市日期不符回傳 {}
        with mock.patch.object(ft, "safe_get_json", return_value={**twse_payload, "date": "20261221"}):
            self.assertEqual(ft.fetch_twse_sbl("2026-12-22"), {})

        class _DummyResp:
            def __init__(self, payload):
                self._p = payload
            def raise_for_status(self):
                return None
            def json(self):
                return self._p

        tpex_payload = {
            "stat": "ok",
            "date": "20261222",
            "tables": [{
                "date": "115/12/22",
                "fields": fields15,
                "data": [
                    ["4979", "華星光", "50", "1", "2", "0", "49", "500", "2,000,000", "520,000", "120,000", "0", "2,400,000", "5,000,000", ""],
                ],
            }],
        }
        with mock.patch.object(ft.HTTP_SESSION, "post", return_value=_DummyResp(tpex_payload)):
            otc = ft.fetch_tpex_sbl("2026-12-22")
        self.assertEqual(otc["4979"]["sblBalance"], 2400)
        self.assertEqual(otc["4979"]["sblChg"], 400)
        self.assertEqual(otc["4979"]["sblSell"], 520)
        self.assertEqual(otc["4979"]["sblReturn"], 120)

    def test_taifex_large_traders_filters_tx_spec_weekly_and_all_month_codes(self):
        # 1. CSV 格式（含空白補齊、非 TX、交易人類別 0、週約 666666、近月/次月與全月 999999）
        csv_rows = [
            {"日期": "2026/12/22", "商品(契約)": "MTX    ", "到期月份(週別)": "202701  ", "交易人類別": "1", "前五大交易人買方": "999", "前五大交易人賣方": "1", "前十大交易人買方": "999", "前十大交易人賣方": "1"},
            {"日期": "2026/12/22", "商品(契約)": "TX     ", "到期月份(週別)": "202701  ", "交易人類別": "0", "前五大交易人買方": "888", "前五大交易人賣方": "1", "前十大交易人買方": "888", "前十大交易人賣方": "1"},
            {"日期": "2026/12/22", "商品(契約)": "TX     ", "到期月份(週別)": "666666  ", "交易人類別": "1", "前五大交易人買方": "777", "前五大交易人賣方": "1", "前十大交易人買方": "777", "前十大交易人賣方": "1"},
            {"日期": "2026/12/22", "商品(契約)": "TX     ", "到期月份(週別)": "202702  ", "交易人類別": "1", "前五大交易人買方": "100", "前五大交易人賣方": "200", "前十大交易人買方": "300", "前十大交易人賣方": "400"},
            {"日期": "2026/12/22", "商品(契約)": "TX     ", "到期月份(週別)": "202701  ", "交易人類別": "1", "前五大交易人買方": "50000", "前五大交易人賣方": "40000", "前十大交易人買方": "98000", "前十大交易人賣方": "90000"},
            {"日期": "2026/12/22", "商品(契約)": "TX     ", "到期月份(週別)": "999999  ", "交易人類別": "1", "前五大交易人買方": "52000", "前五大交易人賣方": "41000", "前十大交易人買方": "105000", "前十大交易人賣方": "99000"},
        ]
        parsed_csv = ft._parse_taifex_large_traders_rows(csv_rows)
        d22 = parsed_csv["2026-12-22"]
        self.assertEqual(d22["top10SpecNearBuy"], 98000)
        self.assertEqual(d22["top10SpecNearSell"], 90000)
        self.assertEqual(d22["top10SpecNearNet"], 8000)
        self.assertEqual(d22["top5SpecNearNet"], 10000)
        self.assertEqual(d22["top10SpecAllNet"], 6000)

        # 2. OpenAPI 格式（全月代碼為 999912）
        api_rows = [
            {"Date": "20261221", "Contract": "TX", "SettlementMonth": "666666", "TypeOfTraders": "1", "Top5Buy": "50", "Top5Sell": "10", "Top10Buy": "50", "Top10Sell": "10"},
            {"Date": "20261221", "Contract": "TX", "SettlementMonth": "202701", "TypeOfTraders": "1", "Top5Buy": "30000", "Top5Sell": "35000", "Top10Buy": "70000", "Top10Sell": "74500"},
            {"Date": "20261221", "Contract": "TX", "SettlementMonth": "999912", "TypeOfTraders": "1", "Top5Buy": "31000", "Top5Sell": "36000", "Top10Buy": "75000", "Top10Sell": "81000"},
        ]
        parsed_api = ft._parse_taifex_large_traders_rows(api_rows)
        d21 = parsed_api["2026-12-21"]
        self.assertEqual(d21["top10SpecNearNet"], -4500)
        self.assertEqual(d21["top5SpecNearNet"], -5000)
        self.assertEqual(d21["top10SpecAllNet"], -6000)

    def test_macro_large_traders_openapi_fallback_90d_retention_and_taiex_months(self):
        # _taiex_months_to_fetch：<62 日自動補前 3 個月；>=62 日只抓當月
        ref_dt = datetime(2026, 12, 22, tzinfo=timezone(timedelta(hours=8)))
        m_short = ft._taiex_months_to_fetch({"2026-12-01": {"taiex": 23000}}, ref_dt)
        self.assertEqual([m.strftime("%Y-%m") for m in m_short], ["2026-09", "2026-10", "2026-11", "2026-12"])
        full_hist = {f"2026-09-{i:02d}": {"taiex": 23000 + i} for i in range(1, 31)}
        full_hist.update({f"2026-10-{i:02d}": {"taiex": 23100 + i} for i in range(1, 32)})
        full_hist.update({f"2026-11-{i:02d}": {"taiex": 23200 + i} for i in range(1, 5)})
        m_full = ft._taiex_months_to_fetch(full_hist, ref_dt)
        self.assertEqual([m.strftime("%Y-%m") for m in m_full], ["2026-12"])

        # macro.json 90 日滾動保留 + 十大特定法人 CSV 失敗時降級至 OpenAPI
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            # 預填 105 筆舊歷史驗證截斷保留最新 90 筆
            seed_hist = []
            base_day = datetime(2026, 8, 1)
            for idx in range(105):
                d_str = (base_day + timedelta(days=idx)).strftime("%Y-%m-%d")
                seed_hist.append({"date": d_str, "taiex": 22000.0 + idx})
            (data_dir / "macro.json").write_text(json.dumps({"history": seed_hist}), encoding="utf-8")

            api_lt_rows = [
                {"Date": "20261222", "Contract": "TX", "SettlementMonth": "202701", "TypeOfTraders": "1", "Top5Buy": "40000", "Top5Sell": "35000", "Top10Buy": "88000", "Top10Sell": "82000"},
                {"Date": "20261222", "Contract": "TX", "SettlementMonth": "999912", "TypeOfTraders": "1", "Top5Buy": "41000", "Top5Sell": "36000", "Top10Buy": "91000", "Top10Sell": "84000"},
            ]

            def fake_taifex(url):
                if "OpenInterestOfLargeTradersFutures" in url:
                    return api_lt_rows
                return []

            with mock.patch.object(ft, "fetch_us_macro_snapshot", return_value={"updated_at": "2026-12-22T20:00:00+08:00", "symbols": []}), \
                 mock.patch.object(ft, "safe_get_json", return_value={}), \
                 mock.patch.object(ft, "_safe_get_taifex_rows", side_effect=fake_taifex), \
                 mock.patch.object(ft, "_fetch_taifex_fut_insti_csv", return_value=[]), \
                 mock.patch.object(ft, "_fetch_taifex_fut_daily_oi_csv", return_value=[]), \
                 mock.patch.object(ft, "_fetch_taifex_opt_cp_csv", return_value=[]), \
                 mock.patch.object(ft, "_fetch_taifex_large_traders_csv", return_value=[]), \
                 mock.patch.object(ft.time, "sleep"):
                out = ft.fetch_and_update_macro("2026-12-22", data_dir)

            self.assertEqual(len(out["history"]), 90)
            self.assertTrue(out["source_status"]["taifex_large"])
            self.assertEqual(out["latest"]["top10SpecNearNet"], 6000)
            self.assertEqual(out["latest"]["top10SpecAllNet"], 7000)
            self.assertEqual(out["latest"]["top5SpecNearNet"], 5000)
            self.assertEqual(out["field_dates"]["top10SpecNearNet"], "2026-12-22")

    def test_compute_rs_ratings_percentile_etf_exclusion_and_short_history(self):
        # 建立 65 個日期（對應索引 0..64；valid[-21] 為 20 日前、valid[-61] 為 60 日前）
        dates = [(datetime(2026, 9, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(65)]
        # 大盤：d_60=100 -> d_20=105 -> d_now=110 (taiex r20=+4.7619%, r60=+10.0%)
        taiex_map = {d: 100.0 for d in dates}
        taiex_map[dates[-21]] = 105.0
        taiex_map[dates[-1]] = 110.0

        def mk_bars(c60, c20, cnow, count=65):
            sub = dates[-count:]
            out = {}
            for dk in sub:
                out[dk] = [100.0, 100.0, 100.0, 100.0, 1000]
            if count >= 61:
                out[sub[-61]] = [c60, c60, c60, c60, 1000]
            if count >= 21:
                out[sub[-21]] = [c20, c20, c20, c20, 1000]
            out[sub[-1]] = [cnow, cnow, cnow, cnow, 1000]
            return out

        stocks = [
            {"code": "2330", "close": 160.0},  # 最強：r20=+60%, r60=+60% -> RS 99
            {"code": "2454", "close": 120.0},  # 次強（25根，僅20日 r20=+20%）-> rsDays=20
            {"code": "2317", "close": 120.0},  # 與 2454 同分平手（25根 r20=+20%）
            {"code": "3026", "close": 80.0},   # 最弱：r20=-20%, r60=-20% -> RS 1
            {"code": "0050", "close": 190.0},  # ETF 排除 -> None
            {"code": "6999", "close": 50.0},   # 新股僅 15 根 (<21) -> None
            {"code": "9999", "close": 0.0},    # 停牌零價排除 -> None
        ]
        hist = {
            "2330": mk_bars(100.0, 100.0, 160.0, 65),
            "2454": mk_bars(100.0, 100.0, 120.0, 25),
            "2317": mk_bars(100.0, 100.0, 120.0, 25),
            "3026": mk_bars(100.0, 100.0, 80.0, 65),
            "0050": mk_bars(100.0, 100.0, 190.0, 65),
            "6999": mk_bars(50.0, 50.0, 50.0, 15),
            "9999": mk_bars(100.0, 100.0, 100.0, 65),
        }
        stats = ft.compute_rs_ratings(stocks, hist, taiex_map)
        by_code = {s["code"]: s for s in stocks}
        self.assertEqual(stats["rated"], 4)
        self.assertEqual(by_code["2330"]["rsRating"], 99)
        self.assertEqual(by_code["2330"]["rsDays"], 60)
        self.assertAlmostEqual(by_code["2330"]["rs60Pct"], 50.0, places=2)
        self.assertEqual(by_code["3026"]["rsRating"], 1)
        # 2454 與 2317 平手且取平均名次（idx 1 & 2 -> avg 1.5 / 3 -> 50）
        self.assertEqual(by_code["2454"]["rsRating"], by_code["2317"]["rsRating"])
        self.assertEqual(by_code["2454"]["rsRating"], 50)
        self.assertEqual(by_code["2454"]["rsDays"], 20)
        self.assertIsNone(by_code["2454"]["rs60Pct"])
        self.assertIsNotNone(by_code["2454"]["rs20Pct"])
        # 排除項目全部為 None
        for skip_code in ("0050", "6999", "9999"):
            self.assertIsNone(by_code[skip_code]["rsRating"])
            self.assertIsNone(by_code[skip_code]["rsDays"])

    def test_compute_rs_ratings_graceful_degradation_when_taiex_missing_60d(self):
        dates = [(datetime(2026, 9, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(65)]
        # 模擬 FMTQIK 補抓失敗：TAIEX 僅有最近 25 日（缺少 60 日前點位）
        taiex_partial = {d: 20000.0 for d in dates[-25:]}
        taiex_partial[dates[-1]] = 21000.0  # taiex r20 = +5.0%

        bars_strong = {d: [100.0, 100.0, 100.0, 100.0, 1000] for d in dates}
        bars_strong[dates[-1]] = [130.0, 130.0, 130.0, 130.0, 1000]
        bars_weak = {d: [100.0, 100.0, 100.0, 100.0, 1000] for d in dates}
        bars_weak[dates[-1]] = [95.0, 95.0, 95.0, 95.0, 1000]

        stocks = [{"code": "2330", "close": 130.0}, {"code": "2303", "close": 95.0}]
        ft.compute_rs_ratings(stocks, {"2330": bars_strong, "2303": bars_weak}, taiex_partial)
        self.assertEqual(stocks[0]["rsRating"], 99)
        self.assertEqual(stocks[1]["rsRating"], 1)
        self.assertAlmostEqual(stocks[0]["rs20Pct"], 25.0, places=2)
        # 60 日 TAIEX 缺失時，僅 rs60Pct 優雅降級為 None，不影響 rsRating 與 rs20Pct
        self.assertIsNone(stocks[0]["rs60Pct"])
        self.assertEqual(stocks[0]["rsDays"], 60)


class TestV78QuarterlyFundamentals(unittest.TestCase):
    """v7.8: 上市／上櫃季財報 EPS 與三率解析、金融業例外、週更快取與跨季三率三升"""

    def test_parse_twse_and_tpex_fundamentals_keys_and_ytd_period(self):
        self.assertEqual(ft._parse_fin_period("115", "1"), ("2026-Q1", "2026 Q1"))
        self.assertEqual(ft._parse_fin_period("115", "2"), ("2026-Q2", "2026 Q1\u2013Q2 累計"))
        self.assertEqual(ft._parse_fin_period("115", "3"), ("2026-Q3", "2026 Q1\u2013Q3 累計"))
        self.assertEqual(ft._parse_fin_period("115", "4"), ("2026-Q4", "2026 Q1\u2013Q4 累計"))
        self.assertEqual(ft._parse_fin_period("115", "5"), ("", ""))

        twse_eps_rows = [
            {"年度": "115", "季別": "3", "公司代號": "2330", "基本每股盈餘(元)": "78.75"},
            {"年度": "115", "季別": "3", "公司代號": "0050", "基本每股盈餘(元)": "1.20"},  # ETF 排除
            {"年度": "115", "季別": "3", "公司代號": "1234", "基本每股盈餘(元)": "0.00"},  # 真實零保留 0.0
        ]
        twse_eps = ft.parse_fundamentals_eps_rows(twse_eps_rows, "TWSE")
        self.assertEqual(twse_eps["2330"]["finPeriod"], "2026 Q1\u2013Q3 累計")
        self.assertEqual(twse_eps["2330"]["epsYtd"], 78.75)
        self.assertEqual(twse_eps["1234"]["epsYtd"], 0.0)
        self.assertNotIn("0050", twse_eps)

        twse_rates_rows = [
            {
                "年度": "115", "季別": "3", "公司代號": "2330",
                "毛利率(%)(營業毛利)/(營業收入)": "66.79",
                "營業利益率(%)(營業利益)/(營業收入)": "59.05",
                "稅後純益率(%)(稅後純益)/(營業收入)": "52.40",
            },
            {
                "年度": "115", "季別": "3", "公司代號": "1234",
                "毛利率(%)(營業毛利)/(營業收入)": "0.00",
                "營業利益率(%)(營業利益)/(營業收入)": "--",
                "稅後純益率(%)(稅後純益)/(營業收入)": "",
            },
        ]
        twse_rates = ft.parse_fundamentals_rates_rows(twse_rates_rows, "TWSE")
        self.assertEqual(twse_rates["2330"]["grossMargin"], 66.79)
        self.assertEqual(twse_rates["2330"]["opMargin"], 59.05)
        self.assertEqual(twse_rates["2330"]["netMargin"], 52.40)
        self.assertEqual(twse_rates["1234"]["grossMargin"], 0.0)
        self.assertIsNone(twse_rates["1234"]["opMargin"])
        self.assertIsNone(twse_rates["1234"]["netMargin"])

        # TPEx 官方混雜中英鍵名（mopsfin_t187ap14_O & mopsfin_187ap17_O 少了字母 t）
        self.assertIn("mopsfin_187ap17_O", ft.FUNDAMENTALS_ENDPOINTS["tpex_rates"])
        tpex_eps = ft.parse_fundamentals_eps_rows(
            [{"Year": "115", "季別": "3", "SecuritiesCompanyCode": "3293", "基本每股盈餘": "35.24"}],
            "TPEx",
        )
        tpex_rates = ft.parse_fundamentals_rates_rows(
            [{"Year": "115", "季別": "3", "SecuritiesCompanyCode": "3293", "毛利率": "97.74", "營業利益率": "59.95", "稅後純益率": "51.12"}],
            "TPEx",
        )
        self.assertEqual(tpex_eps["3293"]["epsYtd"], 35.24)
        self.assertEqual(tpex_rates["3293"]["grossMargin"], 97.74)
        self.assertEqual(tpex_rates["3293"]["opMargin"], 59.95)
        self.assertEqual(tpex_rates["3293"]["netMargin"], 51.12)

    def test_financial_stock_eps_without_three_rates_returns_none(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            def fake_get(url, params=None, *, retries=3, timeout=None):
                if "t187ap14_L" in url:
                    return [
                        {"年度": "115", "季別": "3", "公司代號": "2881", "基本每股盈餘(元)": "8.80"},
                        {"年度": "115", "季別": "3", "公司代號": "2816", "基本每股盈餘(元)": "3.20"},
                    ]
                if "t187ap17_L" in url:
                    return [
                        # 2881 富邦金未出現於 t187ap17_L；2816 旺旺保出現但全為空字串
                        {
                            "年度": "115", "季別": "3", "公司代號": "2816",
                            "毛利率(%)(營業毛利)/(營業收入)": "",
                            "營業利益率(%)(營業利益)/(營業收入)": "",
                            "稅後純益率(%)(稅後純益)/(營業收入)": "",
                        },
                    ]
                return []

            with mock.patch.object(ft, "safe_get_json", side_effect=fake_get):
                fmap, meta = ft.fetch_or_load_fundamentals(d, force=True, now_tw=datetime(2026, 12, 23, 21, 0, tzinfo=ft.TZ_TW))
            self.assertTrue(meta["ok"])
            self.assertEqual(fmap["2881"]["epsYtd"], 8.80)
            self.assertIsNone(fmap["2881"]["grossMargin"])
            self.assertIsNone(fmap["2881"]["opMargin"])
            self.assertIsNone(fmap["2881"]["netMargin"])
            self.assertIsNone(fmap["2881"]["threeRatesUp"])
            self.assertEqual(fmap["2816"]["epsYtd"], 3.20)
            self.assertIsNone(fmap["2816"]["grossMargin"])
            self.assertIsNone(fmap["2816"]["opMargin"])
            self.assertIsNone(fmap["2816"]["netMargin"])

    def test_should_refresh_fundamentals_weekly_cadence_and_force(self):
        now = datetime(2026, 12, 23, 12, 0, tzinfo=ft.TZ_TW)
        self.assertTrue(ft.should_refresh_fundamentals(None, now_tw=now))
        self.assertTrue(ft.should_refresh_fundamentals({"updated_at": now.isoformat(), "stocks": {}}, now_tw=now))
        self.assertTrue(ft.should_refresh_fundamentals({"updated_at": "bad-date", "stocks": {"2330": {}}}, now_tw=now))

        d3 = (now - timedelta(days=3)).isoformat(timespec="seconds")
        d6_9 = (now - timedelta(days=6, hours=23)).isoformat(timespec="seconds")
        d7 = (now - timedelta(days=7)).isoformat(timespec="seconds")
        self.assertFalse(ft.should_refresh_fundamentals({"updated_at": d3, "stocks": {"2330": {}}}, now_tw=now))
        self.assertFalse(ft.should_refresh_fundamentals({"updated_at": d6_9, "stocks": {"2330": {}}}, now_tw=now))
        self.assertTrue(ft.should_refresh_fundamentals({"updated_at": d7, "stocks": {"2330": {}}}, now_tw=now))
        self.assertTrue(ft.should_refresh_fundamentals({"updated_at": d3, "stocks": {"2330": {}}}, now_tw=now, force=True))

    def test_fetch_or_load_fundamentals_skips_network_when_cache_fresh(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            now = datetime(2026, 12, 23, 18, 0, tzinfo=ft.TZ_TW)
            cached = {
                "schema_version": "1.0",
                "updated_at": (now - timedelta(days=2)).isoformat(timespec="seconds"),
                "latest_period": "2026 Q1\u2013Q3 累計",
                "endpoints": {"twse_eps": True, "twse_rates": True, "tpex_eps": True, "tpex_rates": True},
                "stocks": {
                    "2330": {"market": "TWSE", "periodKey": "2026-Q3", "finPeriod": "2026 Q1\u2013Q3 累計", "epsYtd": 78.75, "grossMargin": 66.79, "opMargin": 59.05, "netMargin": 52.40}
                },
            }
            (d / "fundamentals_cache.json").write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(ft, "safe_get_json") as m_get:
                fmap, meta = ft.fetch_or_load_fundamentals(d, now_tw=now)
            self.assertEqual(m_get.call_count, 0)
            self.assertEqual(meta["status"], "cached")
            self.assertFalse(meta["fetched_live"])
            self.assertEqual(fmap["2330"]["epsYtd"], 78.75)
            self.assertIsNone(fmap["2330"]["threeRatesUp"])

    def test_three_rates_up_cross_quarter_history_and_8q_retention(self):
        # 無前期快照 -> None（絕不臆測）
        self.assertIsNone(ft.compute_three_rates_up("2330", "2026-Q3", 60.0, 50.0, 45.0, {}))
        snaps = {
            "2026-Q2": {
                "2330": [50.0, 58.0, 48.0, 42.0],
                "2454": [40.0, 50.0, 25.0, 20.0],
                "2881": [5.0, None, None, None],
            }
        }
        # 三率皆嚴格成長 -> True
        self.assertTrue(ft.compute_three_rates_up("2330", "2026-Q3", 58.1, 48.1, 42.1, snaps))
        # 其中一率持平或下滑 -> False
        self.assertFalse(ft.compute_three_rates_up("2454", "2026-Q3", 51.0, 25.0, 22.0, snaps))
        # 金融股前期／本期任一為 None -> None
        self.assertIsNone(ft.compute_three_rates_up("2881", "2026-Q3", None, None, None, snaps))

        # 滾動保留最近 8 季快照（寫入 10 季僅留最新 8 季）
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            seed_snaps = {
                f"{y}-Q{q}": {"2330": [10.0, 50.0, 40.0, 35.0]}
                for y, q in [
                    (2024, 1), (2024, 2), (2024, 3), (2024, 4),
                    (2025, 1), (2025, 2), (2025, 3), (2025, 4),
                    (2026, 1),
                ]
            }
            (d / "fundamentals_history.json").write_text(
                json.dumps({"schema_version": "1.0", "quarters": sorted(seed_snaps.keys()), "snapshots": seed_snaps}),
                encoding="utf-8",
            )
            hist_out = ft.update_fundamentals_history(
                d,
                {"2330": {"periodKey": "2026-Q2", "epsYtd": 20.0, "grossMargin": 52.0, "opMargin": 42.0, "netMargin": 37.0}},
                "2026-12-23T21:00:00+08:00",
            )
            self.assertEqual(len(hist_out["quarters"]), 8)
            self.assertEqual(hist_out["quarters"][0], "2024-Q3")
            self.assertEqual(hist_out["quarters"][-1], "2026-Q2")
            self.assertNotIn("2024-Q1", hist_out["snapshots"])
            self.assertNotIn("2024-Q2", hist_out["snapshots"])

    def test_single_endpoint_timeout_preserves_old_cache_without_wiping(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_cache = {
                "schema_version": "1.0",
                "updated_at": "2026-12-01T12:00:00+08:00",
                "latest_period": "2026 Q1\u2013Q3 累計",
                "stocks": {
                    "3293": {"market": "TPEx", "periodKey": "2026-Q3", "finPeriod": "2026 Q1\u2013Q3 累計", "epsYtd": 35.0, "grossMargin": 97.5, "opMargin": 59.5, "netMargin": 50.8},
                },
            }
            cache_path = d / "fundamentals_cache.json"
            cache_path.write_text(json.dumps(old_cache, ensure_ascii=False), encoding="utf-8")

            # 模擬 TPEx 三率逾時（回傳 None），其他 3 支正常
            def partial_get(url, params=None, *, retries=3, timeout=None):
                self.assertEqual(timeout, ft.FUNDAMENTALS_TIMEOUT)
                if "t187ap14_L" in url:
                    return [{"年度": "115", "季別": "3", "公司代號": "2330", "基本每股盈餘(元)": "78.75"}]
                if "t187ap17_L" in url:
                    return [{"年度": "115", "季別": "3", "公司代號": "2330", "毛利率(%)(營業毛利)/(營業收入)": "66.79", "營業利益率(%)(營業利益)/(營業收入)": "59.05", "稅後純益率(%)(稅後純益)/(營業收入)": "52.40"}]
                if "mopsfin_t187ap14_O" in url:
                    return [{"Year": "115", "季別": "3", "SecuritiesCompanyCode": "3293", "基本每股盈餘": "35.24"}]
                return None  # mopsfin_187ap17_O timeout!

            with mock.patch.object(ft, "safe_get_json", side_effect=partial_get):
                fmap, meta = ft.fetch_or_load_fundamentals(d, now_tw=datetime(2026, 12, 23, 21, 0, tzinfo=ft.TZ_TW))
            self.assertEqual(meta["status"], "partial")
            self.assertFalse(meta["endpoints"]["tpex_rates"])
            self.assertEqual(fmap["2330"]["grossMargin"], 66.79)
            # 3293 EPS 更新為 35.24，但三率保留舊快取未清空！
            self.assertEqual(fmap["3293"]["epsYtd"], 35.24)
            self.assertEqual(fmap["3293"]["grossMargin"], 97.5)
            self.assertEqual(fmap["3293"]["opMargin"], 59.5)
            self.assertEqual(fmap["3293"]["netMargin"], 50.8)

            # 模擬 4 支端點全部失敗：絕不覆蓋既有快取檔
            raw_before = cache_path.read_text(encoding="utf-8")
            with mock.patch.object(ft, "safe_get_json", return_value=None):
                fmap_fb, meta_fb = ft.fetch_or_load_fundamentals(d, force=True, now_tw=datetime(2026, 12, 24, 21, 0, tzinfo=ft.TZ_TW))
            self.assertEqual(meta_fb["status"], "cached_fallback")
            self.assertEqual(cache_path.read_text(encoding="utf-8"), raw_before)
            self.assertEqual(fmap_fb["3293"]["grossMargin"], 97.5)


class TestV712aSingleSourceSync(unittest.TestCase):
    """v7.12a: 2026–2027 台灣休市日曆官方勘誤同步 ＋ 27 家 VIP 分點原 role 契約保護"""

    def test_tw_market_holidays_2026_2027_official_errata(self):
        # 與 tw-macro-pulse 單一真實來源完全一致（36 日，不含純週末）
        self.assertEqual(len(ft.TW_MARKET_HOLIDAYS), 36)
        # 2026 新增教師節與光復節補假，且不含純週末 02-28 / 10-10
        for must_have in (
            "2026-09-28", "2026-10-26",
            "2027-02-02", "2027-02-03",  # 結算無交易（2/1 封關）
            "2027-02-04", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10",
            "2027-09-28", "2027-10-25", "2027-12-24",
        ):
            self.assertIn(must_have, ft.TW_MARKET_HOLIDAYS, f"Missing official holiday {must_have}")
        for must_not_have in (
            "2026-02-28", "2026-10-10",  # 純週六不列入
            "2027-02-11", "2027-02-12",  # 2027-02-11(四) 開紅盤照常交易
            "2027-02-26",                # 2027-02-26(五) 照常交易
        ):
            self.assertNotIn(must_not_have, ft.TW_MARKET_HOLIDAYS, f"Unexpected holiday {must_not_have}")

        # 驗證 prev_weekday_iso 跨連假與開紅盤行為正確
        # 2026-09-29(二) 前有 09-28 教師節、週末 27/26、09-25 中秋 -> 回推至 2026-09-24
        self.assertEqual(ft.prev_weekday_iso("2026-09-29"), "2026-09-24")
        # 2026-10-27(二) 前有 10-26 光復節補假與週末 -> 回推至 2026-10-23
        self.assertEqual(ft.prev_weekday_iso("2026-10-27"), "2026-10-23")
        # 2027-02-11(四) 開紅盤前一交易日須略過 02-10..02-02 全部休市與週末 -> 回推至 2027-02-01 封關日
        self.assertEqual(ft.prev_weekday_iso("2027-02-11"), "2027-02-01")
        # 2027-03-02(二) 前有 03-01 和平紀念日補假與週末，2027-02-26 照常交易 -> 回推至 2027-02-26
        self.assertEqual(ft.prev_weekday_iso("2027-03-02"), "2027-02-26")

    def test_vip_brokers_27_backend_role_contract_unchanged(self):
        # 後端維持 27 家原 role 契約不動（外資券商 5 / 波段型分點 3 / 隔日沖 19，含 5 家總公司）
        self.assertEqual(len(ft.VIP_BROKERS_CONFIG), 27)
        role_counts: dict[str, int] = {}
        by_name: dict[str, str] = {}
        for name, _b_id, _branch_id, role in ft.VIP_BROKERS_CONFIG:
            role_counts[role] = role_counts.get(role, 0) + 1
            by_name[name] = role
        self.assertEqual(role_counts, {"外資券商": 5, "波段型分點": 3, "隔日沖": 19})
        # 5 家總公司在後端契約須維持 '隔日沖'，切分由前端 BROKER_HQ_NAMES 執行
        for hq_name in ("凱基", "元大", "富邦", "統一", "群益金鼎"):
            self.assertEqual(by_name.get(hq_name), "隔日沖", f"Backend role contract changed for {hq_name}")


class TestV712bCrossSiteReadOnlyContracts(unittest.TestCase):
    """v7.12b: 跨站唯讀契約守衛測試（守護動能站與基本面站讀取之 stocks.json / brokers.json / macro.json 核心欄位）"""

    STOCKS_TOP_REQUIRED = {
        "trade_date", "updated_at", "version", "schema_version",
        "data_quality", "count", "stocks",
    }
    STOCKS_ITEM_REQUIRED = {
        "code", "name", "market", "sector", "open", "high", "low", "close",
        "change", "changePct", "volume", "turnover",
        "ma5", "ma10", "ma20", "ma60", "volRatio", "rsi14", "atr14", "rsRating",
        "instAvailable", "foreign", "trust", "dealer", "instTotal",
        "marginAvailable", "marginBalance", "marginChg", "shortBalance", "shortChg",
        "dayTradeAvailable", "dayTradeLots", "dayTradeRatio",
        "sblAvailable", "sblBalance", "sblChg",
        "vipBuyCount", "vipNetLots", "vipBuyBrokers", "vipSellBrokers",
        "isLimitUp", "isLimitDown", "isDisposal", "isNotice",
        "finPeriod", "epsYtd", "grossMargin", "opMargin", "netMargin", "threeRatesUp",
        "pe", "pb", "yield",
    }
    BROKERS_TOP_REQUIRED = {
        "trade_date", "market_trade_date", "date_aligned_with_market",
        "updated_at", "unit", "quality", "branches",
    }
    BROKERS_ITEM_REQUIRED = {
        "name", "b", "hq", "role", "status", "dataDate", "dataDateIso",
        "buy", "sell", "buyCount", "sellCount",
    }
    MACRO_TOP_REQUIRED = {
        "version", "trade_date", "updated_at", "is_demo",
        "source_status", "field_dates", "latest", "us_market", "history",
    }
    MACRO_LATEST_REQUIRED = {
        "taiex", "taiexChg", "taiexPct", "taiexTurnoverYi",
        "otc", "otcChg", "otcPct",
        "twseForeignYi", "twseTrustYi", "twseDealerYi", "twseInstTotalYi",
        "otcForeignYi", "otcTrustYi", "otcDealerYi", "otcInstTotalYi",
        "txForeignOiNet", "pcOiRatio", "top10SpecNearNet",
    }

    def test_fetch_twse_source_declares_all_cross_site_contract_keys(self):
        src = SCRIPT_PATH.read_text(encoding="utf-8")
        # 驗證 payload 結構鍵名未遭更名或刪除（同時支援 dict 字面量 `"key":` 與索引賦值 `["key"] =`）
        for label, keys in (
            ("stocks.json top", self.STOCKS_TOP_REQUIRED),
            ("stocks.json item", self.STOCKS_ITEM_REQUIRED),
            ("brokers.json top", self.BROKERS_TOP_REQUIRED),
            ("brokers.json branch", self.BROKERS_ITEM_REQUIRED),
            ("macro.json top", self.MACRO_TOP_REQUIRED),
        ):
            for k in sorted(keys):
                found = re.search(rf'"{re.escape(k)}"\s*[:\]]', src) is not None
                self.assertTrue(found, f"{label} key missing in fetch_twse.py: {k}")
        for k in sorted(self.MACRO_LATEST_REQUIRED):
            found = re.search(rf'"{re.escape(k)}"', src) is not None
            self.assertTrue(found, f"macro.json latest/history key missing in fetch_twse.py: {k}")

    def test_live_or_snapshot_data_json_satisfies_cross_site_contracts(self):
        data_dir = SCRIPT_PATH.parent.parent / "data"
        if not data_dir.exists():
            self.skipTest("data/ directory not present")

        stocks_path = data_dir / "stocks.json"
        if stocks_path.exists():
            sp = json.loads(stocks_path.read_text(encoding="utf-8"))
            self.assertTrue(self.STOCKS_TOP_REQUIRED.issubset(sp.keys()),
                            f"stocks.json missing top keys: {self.STOCKS_TOP_REQUIRED - set(sp.keys())}")
            self.assertIsInstance(sp["stocks"], list)
            if sp["stocks"]:
                sample = sp["stocks"][0]
                self.assertTrue(self.STOCKS_ITEM_REQUIRED.issubset(sample.keys()),
                                f"stocks.json item missing keys: {self.STOCKS_ITEM_REQUIRED - set(sample.keys())}")

        brokers_path = data_dir / "brokers.json"
        if brokers_path.exists():
            bp = json.loads(brokers_path.read_text(encoding="utf-8"))
            self.assertTrue(self.BROKERS_TOP_REQUIRED.issubset(bp.keys()),
                            f"brokers.json missing top keys: {self.BROKERS_TOP_REQUIRED - set(bp.keys())}")
            self.assertIsInstance(bp["branches"], list)
            if bp["branches"]:
                br = bp["branches"][0]
                self.assertTrue(self.BROKERS_ITEM_REQUIRED.issubset(br.keys()),
                                f"brokers.json branch missing keys: {self.BROKERS_ITEM_REQUIRED - set(br.keys())}")

        macro_path = data_dir / "macro.json"
        if macro_path.exists():
            mp = json.loads(macro_path.read_text(encoding="utf-8"))
            self.assertTrue(self.MACRO_TOP_REQUIRED.issubset(mp.keys()),
                            f"macro.json missing top keys: {self.MACRO_TOP_REQUIRED - set(mp.keys())}")
            self.assertIsInstance(mp["history"], list)
            self.assertIsInstance(mp["latest"], dict)
            self.assertTrue(self.MACRO_LATEST_REQUIRED.issubset(mp["latest"].keys()) or
                            all(k in (mp["history"][-1] if mp["history"] else {}) or k in mp["latest"]
                                for k in ("taiex", "otc", "twseInstTotalYi", "otcInstTotalYi")),
                            "macro.json missing core market keys")


class TestV714MacdKdAndNewHigh(unittest.TestCase):
    """v7.14: 標準 MACD(12,26,9)、昨日 KD9 與 20/60 日創高旗標（純本地運算零額外請求）"""

    def test_compute_macd_requires_min_35_bars(self):
        closes_34 = [100.0 + i * 0.5 for i in range(34)]
        self.assertEqual(ft._compute_macd(closes_34), (None, None, None, None))
        dif, dem, osc, prev_osc = ft._compute_macd(closes_34 + [117.0])
        for v in (dif, dem, osc, prev_osc):
            self.assertIsNotNone(v)
        self.assertAlmostEqual(osc, round(dif - dem, 3), places=2)

    def test_compute_macd_gold_cross_and_above_zero_alignment(self):
        # 構造先緩漲（維持零軸上）、回檔（轉綠柱）、再急拉（綠轉紅且 DIF > 0）
        closes = [100.0 + i * 0.6 for i in range(30)]
        closes += [118.0 - i * 0.9 for i in range(12)]
        # 找翻紅第 1 天
        found_gold_above0 = False
        found_any_gold = False
        for step in range(1, 15):
            closes.append(closes[-1] + 2.2)
            dif, dem, osc, prev_osc = ft._compute_macd(closes)
            self.assertIsNotNone(osc)
            self.assertIsNotNone(prev_osc)
            if prev_osc <= 0 and osc > 0:
                found_any_gold = True
                if dif > 0:
                    found_gold_above0 = True
                # 驗證與前端 calcMacdSeries 相同的 EMA 公式與精度（3 位小數）
                ema12 = ft._ema_vals(closes, 12)
                ema26 = ft._ema_vals(closes, 26)
                dif_vals = [ema12[i] - ema26[i] for i in range(len(closes))]
                dem_vals = ft._ema_vals(dif_vals, 9)
                self.assertEqual(dif, round(dif_vals[-1], 3))
                self.assertEqual(dem, round(dem_vals[-1], 3))
                self.assertEqual(osc, round(dif_vals[-1] - dem_vals[-1], 3))
                self.assertEqual(prev_osc, round(dif_vals[-2] - dem_vals[-2], 3))
                break
        self.assertTrue(found_any_gold, "Expected MACD green-to-red gold cross on rebound")
        self.assertTrue(found_gold_above0, "Expected MACD gold cross above zero axis")

    def test_compute_kd9_with_prev_precision_and_backward_compat(self):
        # 僅 9 根：當日 k9/d9 有效，但無昨日值 -> (None, None)
        h9 = [105.0 + i for i in range(9)]
        l9 = [95.0 + i for i in range(9)]
        c9 = [100.0 + i for i in range(9)]
        k9, d9, pk9, pd9 = ft._compute_kd9_with_prev(h9, l9, c9)
        self.assertGreater(k9, 0.0)
        self.assertIsNone(pk9)
        self.assertIsNone(pd9)
        self.assertEqual(ft._compute_kd9(h9, l9, c9), (k9, d9))

        # 滿 10 根：prevK9/prevD9 精準等於前 9 根之 k9/d9
        h10 = h9 + [120.0]
        l10 = l9 + [108.0]
        c10 = c9 + [118.0]
        k10, d10, pk10, pd10 = ft._compute_kd9_with_prev(h10, l10, c10)
        self.assertEqual(pk10, k9)
        self.assertEqual(pd10, d9)
        self.assertGreater(k10, pk10)
        self.assertEqual(ft._compute_kd9(h10, l10, c10), (k10, d10))

    def test_is_new_high_20_and_60_strict_breakout_and_flat_not_triggered(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            base_dates = [(datetime(2026, 9, 1) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(60)]
            # 前 59 天最高收盤 = 120.0
            series_rows = []
            for idx, _dt in enumerate(base_dates[:-1]):
                c = 120.0 if idx == 45 else 100.0 + (idx % 10)
                series_rows.append([idx, c, c + 1.0, c - 1.0, c, 1000, 0.0, 0])
            (d / "history.json").write_text(
                json.dumps({"v": 2, "dates": base_dates[:-1], "series": {"2330": series_rows}}),
                encoding="utf-8",
            )
            # 平盤等於前高 120.0 -> 嚴格大於才算創高，因此不可誤觸！
            flat_row = [{"code": "2330", "name": "台積電", "market": "TWSE", "open": 120.0, "high": 121.0, "low": 119.0, "close": 120.0, "change": 0.0, "changePct": 0.0, "volume": 1200}]
            ft.update_history_and_compute_momentum(base_dates[-1], flat_row, {}, d)
            self.assertFalse(flat_row[0]["isNewHigh20"])
            self.assertFalse(flat_row[0]["isNewHigh60"])

            # 嚴格突破 120.0 -> 121.0，同時觸發 20 日與 60 日新高（且含 MACD/prevKD 欄位）
            brk_row = [{"code": "2330", "name": "台積電", "market": "TWSE", "open": 120.0, "high": 122.0, "low": 119.5, "close": 121.0, "change": 1.0, "changePct": 0.83, "volume": 1500}]
            ft.update_history_and_compute_momentum(base_dates[-1], brk_row, {}, d)
            self.assertTrue(brk_row[0]["isNewHigh20"])
            self.assertTrue(brk_row[0]["isNewHigh60"])
            for key in ("macdDif", "macdDem", "macdOsc", "macdPrevOsc", "prevK9", "prevD9"):
                self.assertIn(key, brk_row[0])
                self.assertIsNotNone(brk_row[0][key])


class TestV821CrossYear2027(unittest.TestCase):
    """v8.2.1: 2026→2027（民國 115→116）跨年邊界單元測試"""

    def test_roc_116_jan_04_date_parsers(self):
        self.assertEqual(ft.parse_tw_date_iso("116/01/04"), "2027-01-04")
        self.assertEqual(ft.parse_tw_date_iso("1160104"), "2027-01-04")
        self.assertEqual(ft.parse_tw_date_iso("116年1月4日"), "2027-01-04")
        self.assertEqual(ft.roc_to_iso("1160104"), "2027-01-04")
        self.assertEqual(ft._roc_or_ymd_to_iso("116/01/04"), "2027-01-04")
        self.assertEqual(ft._parse_fin_period("115", "4"), ("2026-Q4", "2026 Q1\u2013Q4 累計"))
        self.assertEqual(ft._parse_fin_period("116", "1"), ("2027-Q1", "2027 Q1"))

    def test_2027_all_18_holidays_and_trading_day_step(self):
        h2027 = sorted(d for d in ft.TW_MARKET_HOLIDAYS if d.startswith("2027-"))
        self.assertEqual(len(h2027), 18)
        self.assertIn("2027-01-01", ft.TW_MARKET_HOLIDAYS)
        self.assertNotIn("2027-01-04", ft.TW_MARKET_HOLIDAYS)
        # 2027-01-04 (週一) 前一交易日應略過週末與元旦回到 2026-12-31
        self.assertEqual(ft.prev_weekday_iso("2027-01-04"), "2026-12-31")
        # 2027-02-11 (開紅盤) 前一交易日應略過春節與結算日回到 2027-02-01 (封關)
        self.assertEqual(ft.prev_weekday_iso("2027-02-11"), "2027-02-01")
        self.assertEqual(ft.next_weekday_dt(datetime(2027, 1, 1)).strftime("%Y-%m-%d"), "2027-01-04")

    def test_fetch_monthly_revenue_parses_roc_11512_and_11601(self):
        fake_twse = [
            {"公司代號": "2330", "資料年月": "11512", "營業收入-上月比較增減(%)": "2.5", "營業收入-去年同月增減(%)": "30.1", "累計營業收入-前期比較增減(%)": "28.4", "營業收入-當月營收": "280000000"},
        ]
        fake_tpex = [
            {"SecuritiesCompanyCode": "4979", "資料年月": "11601", "營業收入-上月比較增減(%)": "1.2", "營業收入-去年同月增減(%)": "18.5", "累計營業收入-前期比較增減(%)": "18.5", "營業收入-當月營收": "350000"},
        ]
        def fake_get(url, **kwargs):
            return fake_twse if "t187ap05_L" in url else fake_tpex
        with mock.patch.object(ft, "safe_get_json", side_effect=fake_get):
            rev = ft.fetch_monthly_revenue()
        self.assertEqual(rev["2330"]["revYm"], "2026-12")
        self.assertEqual(rev["4979"]["revYm"], "2027-01")

    def test_etf_dividend_annualization_cross_year_2026_to_2027(self):
        raw_by_date = {
            "2026-01-16": {"exDate": "2026-01-16", "payDate": "2026-02-11", "div": 0.5},
            "2026-04-16": {"exDate": "2026-04-16", "payDate": "2026-05-12", "div": 0.5},
            "2026-07-16": {"exDate": "2026-07-16", "payDate": "2026-08-11", "div": 0.5},
            "2026-10-16": {"exDate": "2026-10-16", "payDate": "2026-11-11", "div": 0.5},
            "2027-01-15": {"exDate": "2027-01-15", "payDate": "2027-02-15", "div": 0.55},
        }
        res = ft.build_etf_dividend_fields("0056", "元大高股息", 40.0, 4.0, "2027-01-04", raw_by_date)
        self.assertEqual(res["etfFreq"], "季配")
        self.assertEqual(res["etfDivCount1Y"], 4)
        self.assertEqual(res["etfNextExDate"], "2027-01-15")
        self.assertEqual(res["etfNextLastBuy"], "2027-01-14")
        self.assertAlmostEqual(res["yield"], 5.0, places=2)


if __name__ == "__main__":
    unittest.main()
