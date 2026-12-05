#!/usr/bin/env python3
"""
台股智選 TW-Screener 每日盤後資料自動抓取腳本
資料來源（全官方免費、免 API Key）：
  - 上市行情：https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL
  - 上市估值：https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL
  - 上市三大法人：https://www.twse.com.tw/rwd/zh/fund/T86?response=json&date=YYYYMMDD&selectType=ALLBUT0999
  - 上櫃行情：https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes
  - 上櫃估值：https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis
  - 上櫃三大法人：https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

TZ_TW = timezone(timedelta(hours=8))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; TW-Screener-Bot/1.0; +https://github.com/)",
    "Accept": "application/json",
}
TIMEOUT = 30

# 常見指標股與 ETF 簡易產業對照（其餘標示為上市／上櫃一般股，使用者可自由擴充）
SECTOR_HINT = {
    "2330": "半導體", "2454": "半導體", "2303": "半導體", "3711": "半導體",
    "5274": "半導體", "3529": "半導體", "2379": "半導體", "3034": "半導體",
    "2317": "AI伺服器", "2382": "AI伺服器", "3231": "AI伺服器", "6669": "AI伺服器",
    "2308": "電子零組件", "3008": "電子零組件", "3017": "電子零組件", "8069": "電子零組件",
    "2357": "電腦及週邊", "6121": "電腦及週邊", "2353": "電腦及週邊", "2324": "電腦及週邊",
    "2345": "網通設備", "2881": "金融保險", "2882": "金融保險", "2891": "金融保險",
    "2886": "金融保險", "2884": "金融保險", "2885": "金融保險", "2892": "金融保險",
    "2603": "航運業", "2609": "航運業", "2615": "航運業", "2618": "航運業",
    "1519": "綠能重電", "1513": "綠能重電", "1503": "綠能重電", "1504": "綠能重電",
    "6446": "生技醫療", "6472": "生技醫療", "3293": "文化創意",
}


def to_float(val: Any) -> float:
    if val is None:
        return 0.0
    s = str(val).strip().replace(",", "").replace("+", "").replace("X", "")
    if not s or s in ("-", "--", "---", "N/A", "NaN"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def to_int(val: Any) -> int:
    return int(round(to_float(val)))


def roc_to_iso(roc_str: str) -> str:
    """Convert ROC date string like '1151204' or '115/12/04' to '2026-12-04'."""
    digits = re.sub(r"\D", "", str(roc_str or ""))
    if len(digits) == 7:
        year = int(digits[:3]) + 1911
        return f"{year:04d}-{digits[3:5]}-{digits[5:7]}"
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return datetime.now(TZ_TW).strftime("%Y-%m-%d")


def is_valid_symbol(code: str) -> bool:
    """保留一般 4 碼普通股與常見 ETF（00 開頭 4~6 碼）。"""
    c = code.strip()
    if re.fullmatch(r"[1-9]\d{3}", c):
        return True
    if re.fullmatch(r"00\d{2,4}[A-Z]?", c):
        return True
    return False


def safe_get_json(url: str, params: dict | None = None) -> Any:
    for attempt in range(2):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            print(f"[WARN] GET {url} failed (attempt {attempt + 1}): {exc}")
            time.sleep(2)
    return None


def fetch_twse_t86(trade_date_iso: str) -> dict[str, dict[str, int]]:
    """抓取上市三大法人買賣超（單位換算為張，避免外資／自營商子欄位重複加總）。"""
    base_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")
    payload = None
    for offset in range(5):
        dt = base_dt - timedelta(days=offset)
        ymd = dt.strftime("%Y%m%d")
        res = safe_get_json(
            "https://www.twse.com.tw/rwd/zh/fund/T86",
            params={"response": "json", "date": ymd, "selectType": "ALLBUT0999"},
        )
        if isinstance(res, dict) and res.get("stat") == "OK" and res.get("data"):
            payload = res
            print(f"[INFO] TWSE T86 loaded for {ymd} ({len(res['data'])} rows)")
            break
        time.sleep(1.5)

    if not payload:
        return {}

    fields = payload.get("fields", [])
    idx_code = 0
    # 依官方欄位名稱定位，避免寫死索引
    idx_f1 = next((i for i, f in enumerate(fields) if "外陸資買賣超股數" in f), 4)
    idx_f2 = next((i for i, f in enumerate(fields) if "外資自營商買賣超股數" in f), 7)
    idx_trust = next((i for i, f in enumerate(fields) if "投信買賣超股數" in f), 10)
    idx_dealer = next((i for i, f in enumerate(fields) if f == "自營商買賣超股數"), 11)
    idx_total = next((i for i, f in enumerate(fields) if "三大法人買賣超股數" in f), len(fields) - 1)

    result: dict[str, dict[str, int]] = {}
    for row in payload["data"]:
        if len(row) <= idx_total:
            continue
        code = str(row[idx_code]).strip()
        foreign_shares = to_float(row[idx_f1]) + to_float(row[idx_f2])
        trust_shares = to_float(row[idx_trust])
        dealer_shares = to_float(row[idx_dealer])
        total_shares = to_float(row[idx_total])
        result[code] = {
            "foreign": int(round(foreign_shares / 1000.0)),
            "trust": int(round(trust_shares / 1000.0)),
            "dealer": int(round(dealer_shares / 1000.0)),
            "instTotal": int(round(total_shares / 1000.0)),
        }
    return result


def fetch_twse_stocks() -> tuple[str, list[dict[str, Any]]]:
    day_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL") or []
    val_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL") or []

    val_map: dict[str, dict[str, float]] = {}
    for r in val_rows:
        code = str(r.get("Code", "")).strip()
        if code:
            val_map[code] = {
                "pe": to_float(r.get("PEratio")),
                "yield": to_float(r.get("DividendYield")),
                "pb": to_float(r.get("PBratio")),
            }

    trade_date = roc_to_iso(day_rows[0].get("Date", "")) if day_rows else datetime.now(TZ_TW).strftime("%Y-%m-%d")
    inst_map = fetch_twse_t86(trade_date)

    stocks: list[dict[str, Any]] = []
    for r in day_rows:
        code = str(r.get("Code", "")).strip()
        if not is_valid_symbol(code):
            continue
        close = to_float(r.get("ClosingPrice"))
        if close <= 0:
            continue
        change = to_float(r.get("Change"))
        prev_close = close - change
        change_pct = round((change / prev_close) * 100, 2) if prev_close > 0 else 0.0
        volume_lots = int(round(to_float(r.get("TradeVolume")) / 1000.0))
        turnover_yi = round(to_float(r.get("TradeValue")) / 1e8, 2)

        val = val_map.get(code, {})
        inst = inst_map.get(code, {"foreign": 0, "trust": 0, "dealer": 0, "instTotal": 0})
        sector = "ETF" if code.startswith("00") else SECTOR_HINT.get(code, "上市一般")

        stocks.append({
            "code": code,
            "name": str(r.get("Name", "")).strip(),
            "market": "TWSE",
            "sector": sector,
            "open": round(to_float(r.get("OpeningPrice")), 2),
            "high": round(to_float(r.get("HighestPrice")), 2),
            "low": round(to_float(r.get("LowestPrice")), 2),
            "close": round(close, 2),
            "change": round(change, 2),
            "changePct": change_pct,
            "volume": volume_lots,
            "turnover": turnover_yi,
            "pe": round(val.get("pe", 0.0), 2),
            "yield": round(val.get("yield", 0.0), 2),
            "pb": round(val.get("pb", 0.0), 2),
            **inst,
        })

    print(f"[INFO] TWSE parsed {len(stocks)} stocks for {trade_date}")
    return trade_date, stocks


def fetch_tpex_stocks() -> list[dict[str, Any]]:
    day_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes") or []
    val_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis") or []
    inst_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading") or []

    val_map: dict[str, dict[str, float]] = {}
    for r in val_rows:
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        if code:
            val_map[code] = {
                "pe": to_float(r.get("PriceEarningRatio")),
                "yield": to_float(r.get("YieldRatio")),
                "pb": to_float(r.get("PriceBookRatio")),
            }

    inst_map: dict[str, dict[str, int]] = {}
    for r in inst_rows:
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        if not code:
            continue
        # 依欄名關鍵字彈性擷取（TPEx 欄位偶有空白差異）
        f_net = sum(to_float(v) for k, v in r.items() if "ForeignInvestors" in k and "Net" in k)
        t_net = sum(to_float(v) for k, v in r.items() if "SecuritiesInvestmentTrustCompanies" in k and "Net" in k)
        d_net = sum(to_float(v) for k, v in r.items() if "Dealers" in k and "Net" in k and "Total" in k)
        tot = next((to_float(v) for k, v in r.items() if "Total" in k and "Net" in k and "Insti" in k), f_net + t_net + d_net)
        inst_map[code] = {
            "foreign": int(round(f_net / 1000.0)),
            "trust": int(round(t_net / 1000.0)),
            "dealer": int(round(d_net / 1000.0)),
            "instTotal": int(round(tot / 1000.0)),
        }

    stocks: list[dict[str, Any]] = []
    for r in day_rows:
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        if not is_valid_symbol(code):
            continue
        close = to_float(r.get("Close"))
        if close <= 0:
            continue
        change = to_float(r.get("Change"))
        prev_close = close - change
        change_pct = round((change / prev_close) * 100, 2) if prev_close > 0 else 0.0
        volume_lots = int(round(to_float(r.get("TradingShares")) / 1000.0))
        turnover_yi = round(to_float(r.get("TransactionAmount")) / 1e8, 2)

        val = val_map.get(code, {})
        inst = inst_map.get(code, {"foreign": 0, "trust": 0, "dealer": 0, "instTotal": 0})
        sector = "ETF" if code.startswith("00") else SECTOR_HINT.get(code, "上櫃一般")

        stocks.append({
            "code": code,
            "name": str(r.get("CompanyName", "")).strip(),
            "market": "TPEx",
            "sector": sector,
            "open": round(to_float(r.get("Open")), 2),
            "high": round(to_float(r.get("High")), 2),
            "low": round(to_float(r.get("Low")), 2),
            "close": round(close, 2),
            "change": round(change, 2),
            "changePct": change_pct,
            "volume": volume_lots,
            "turnover": turnover_yi,
            "pe": round(val.get("pe", 0.0), 2),
            "yield": round(val.get("yield", 0.0), 2),
            "pb": round(val.get("pb", 0.0), 2),
            **inst,
        })

    print(f"[INFO] TPEx parsed {len(stocks)} stocks")
    return stocks


def main() -> None:
    trade_date, twse_stocks = fetch_twse_stocks()
    tpex_stocks = fetch_tpex_stocks()
    all_stocks = twse_stocks + tpex_stocks

    if not all_stocks:
        raise RuntimeError("No stock data fetched from TWSE or TPEx; aborting write.")

    all_stocks.sort(key=lambda x: x["volume"], reverse=True)
    out_path = Path(__file__).resolve().parent.parent / "data" / "stocks.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "trade_date": trade_date,
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "source": "TWSE OpenAPI & TPEx OpenAPI",
        "is_demo": False,
        "count": len(all_stocks),
        "stocks": all_stocks,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[OK] Saved {len(all_stocks)} stocks to {out_path}")


if __name__ == "__main__":
    main()
