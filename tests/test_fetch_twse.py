#!/usr/bin/env python3
"""
台股智選 TW-Screener v7.5 自動化單元與整合測試（tests/test_fetch_twse.py）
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


if __name__ == "__main__":
    unittest.main()
