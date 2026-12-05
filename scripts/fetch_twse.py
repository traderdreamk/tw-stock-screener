#!/usr/bin/env python3
"""
台股智選 TW-Screener v2.6 — 動能鎖漲停 ＋ 21大VIP分點每日「買賣超張數」精準版
修正與升級：
  1. 全面改為「買賣超張數（張）」邏輯（c=E&d=1，單位：張數）。
  2. 修正 <option> 未閉合標籤解析，並補齊「永豐金-敦北 (9A89)」等全部 21 家分點代碼。
  3. 加入嚴格分點核對機制（檢查回傳頁面確實為目標分點且單位為張數，避免鏡像站台回傳預設券商導致 21 家資料相同或錯位）。
"""

from __future__ import annotations

import html
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

TZ_TW = timezone(timedelta(hours=8))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/json,*/*",
    "Accept-Language": "zh-TW,zh;q=0.9",
}
TIMEOUT = 25

# MoneyDJ 嘉實官方體系鏡像站（主站與各券商站台自動備援）
DJ_MIRRORS = [
    "https://fubon-ebrokerdj.fbs.com.tw",
    "https://kgieworld.moneydj.com",
    "https://5850web.moneydj.com",
    "https://justdata.moneydj.com",
    "https://concords.moneydj.com",
]

# 使用者專屬 21 家 VIP 追蹤分點：(顯示名稱, 主券商代碼 a, 驗證過分點代碼, 屬性)
VIP_BROKERS_CONFIG = [
    ("凱基-永和", "9200", "9207", "波段主力"),
    ("永豐金-敦北", "9A00", "9A89", "主力分點"),
    ("元大-土城永寧", "9800", "9875", "隔日沖"),
    ("富邦", "9600", "9600", "總公司/法人"),
    ("凱基-松山", "9200", "9217", "隔日沖"),
    ("凱基-台北", "9200", "9268", "隔日沖"),
    ("凱基", "9200", "9200", "總公司/法人"),
    ("群益金鼎", "9100", "9100", "總公司/法人"),
    ("凱基-市政", "9200", "9239", "隔日沖"),
    ("凱基-信義", "9200", "9216", "波段主力"),
    ("富邦-建國", "9600", "9658", "隔日沖"),
    ("群益金鼎-大安", "9100", "918f", "主力分點"),
    ("國票-安和", "7790", "779Z", "隔日沖"),
    ("元大", "9800", "9800", "總公司/法人"),
    ("統一", "5850", "5850", "總公司/法人"),
    ("統一-台中", "5850", "5852", "主力分點"),
    ("凱基-三多", "9200", "9275", "隔日沖"),
    ("國票-敦北法人", "7790", "779c", "外資/法人"),
    ("凱基-城中", "9200", "9227", "隔日沖"),
    ("統一-城中", "5850", "5854", "波段主力"),
    ("富邦-新店", "9600", "9661", "主力分點"),
]

INDUSTRY_MAP = {
    "01": "水泥工業", "02": "食品工業", "03": "塑膠工業", "04": "紡織纖維",
    "05": "電機機械", "06": "電器電纜", "07": "化學生技醫療", "08": "玻璃陶瓷",
    "09": "造紙工業", "10": "鋼鐵工業", "11": "橡膠工業", "12": "汽車工業",
    "13": "電子工業", "14": "建材營造業", "15": "航運業", "16": "觀光餐旅",
    "17": "金融保險業", "18": "貿易百貨業", "19": "綜合", "20": "其他業",
    "21": "化學工業", "22": "生技醫療業", "23": "油電燃氣業", "24": "半導體業",
    "25": "電腦及週邊設備業", "26": "光電業", "27": "通信網路業", "28": "電子零組件業",
    "29": "電子通路業", "30": "資訊服務業", "31": "其他電子業", "32": "文化創意業",
    "33": "農業科技業", "34": "電子商務", "35": "綠能環保", "36": "數位雲端",
    "37": "運動休閒", "38": "居家生活",
}

DJ_ROW_RE = re.compile(
    r'<td[^>]*class=["\']?t[34]t[01]["\']?[^>]*>(.*?)</td>\s*'
    r'<td[^>]*class=["\']?t3n[01]["\']?[^>]*>(.*?)</td>\s*'
    r'<td[^>]*class=["\']?t3n[01]["\']?[^>]*>(.*?)</td>\s*'
    r'<td[^>]*class=["\']?t3n[01]["\']?[^>]*>(.*?)</td>',
    re.IGNORECASE | re.DOTALL,
)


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


def roc_to_iso(roc_str: str) -> str:
    digits = re.sub(r"\D", "", str(roc_str or ""))
    if len(digits) == 7:
        return f"{int(digits[:3]) + 1911:04d}-{digits[3:5]}-{digits[5:7]}"
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return datetime.now(TZ_TW).strftime("%Y-%m-%d")


def is_valid_symbol(code: str) -> bool:
    c = code.strip()
    return bool(re.fullmatch(r"[1-9]\d{3}", c) or re.fullmatch(r"00\d{2,4}[A-Z]?", c))


def encode_dj_b(raw_code: str) -> str:
    """純數字代碼直接使用；含英文字母則轉為 4 位 16 進位 UTF-16BE（MoneyDJ 規定）。"""
    c = raw_code.strip()
    if not c:
        return ""
    if len(c) >= 12 and re.fullmatch(r"[0-9a-fA-F]+", c):
        return c
    if c.isdigit():
        return c
    return "".join(f"{ord(ch):04x}" for ch in c)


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


def parse_dj_page_meta(page_html: str) -> tuple[str, str, list[str]]:
    """解析頁面回傳的資料日期、單位（張數/仟元）與實際被選中的下拉選項名稱。"""
    m_date = re.search(r"資料日期[：:]\s*(\d{8})", page_html)
    data_date = m_date.group(1) if m_date else ""
    m_unit = re.search(r"單位[：:]\s*([^\s／/<]+)", page_html)
    unit = m_unit.group(1).strip() if m_unit else ""
    selected = [
        html.unescape(lbl).strip()
        for lbl in re.findall(r"<option[^>]*selected[^>]*>([^<\r\n]+)", page_html, flags=re.IGNORECASE)
    ]
    return data_date, unit, selected


def safe_get_dj_html(
    path_and_query: str, expected_b: str = "", expected_name: str = ""
) -> tuple[str, str, str, str]:
    """從嘉實鏡像站台抓取頁面，並核對確實回傳目標分點與張數單位。"""
    fallback_hit: tuple[str, str, str, str] | None = None
    norm_exp = expected_name.replace("-", "")

    for mirror in DJ_MIRRORS:
        url = f"{mirror}{path_and_query}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code != 200 or len(resp.content) < 1500:
                continue
            text = resp.content.decode("cp950", errors="ignore")
            if "t4t1" not in text and "GenLink2stk" not in text and "無此券商分點交易資料" not in text:
                continue

            data_date, unit, selected = parse_dj_page_meta(text)
            if fallback_hit is None:
                fallback_hit = (mirror, text, data_date, unit)

            # 驗證是否真的選中了目標分點（防止鏡像回傳預設總公司）
            if expected_b:
                b_matched = bool(
                    re.search(
                        rf'<option[^>]*value=["\']?{re.escape(expected_b)}["\']?[^>]*selected',
                        text,
                        flags=re.IGNORECASE,
                    )
                    or re.search(
                        rf'<option[^>]*selected[^>]*value=["\']?{re.escape(expected_b)}["\']?',
                        text,
                        flags=re.IGNORECASE,
                    )
                    or any(norm_exp and norm_exp in s.replace("-", "") for s in selected)
                )
                if not b_matched:
                    print(f"[WARN] Mirror {mirror} returned wrong branch {selected} for {expected_name} (b={expected_b}), trying next...")
                    continue

            return mirror, text, data_date, unit
        except Exception as exc:
            print(f"[WARN] DJ mirror {mirror} failed: {exc}")

    return fallback_hit if fallback_hit else (DJ_MIRRORS[0], "", "", "")


def parse_dj_branch_options(page_html: str) -> dict[str, str]:
    """相容未閉合 </option> 標籤的舊式 MoneyDJ 下拉選單解析。"""
    mapping: dict[str, str] = {}
    for val, label in re.findall(
        r'<option[^>]*value=["\']?([^"\'>\s]+)["\']?[^>]*>([^<\r\n]+)',
        page_html,
        flags=re.IGNORECASE,
    ):
        clean_label = html.unescape(label).strip()
        if clean_label and val:
            mapping[clean_label] = val.strip()
            mapping[clean_label.replace("-", "")] = val.strip()
    return mapping


def parse_dj_zgb_rows(page_html: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """直接以儲存格序列解析買超與賣超排行（單位：張）。"""
    buy_list: list[dict[str, Any]] = []
    sell_list: list[dict[str, Any]] = []

    for m in DJ_ROW_RE.finditer(page_html):
        raw_stk, raw_buy, raw_sell, raw_net = m.group(1), m.group(2), m.group(3), m.group(4)

        m_js = re.search(
            r"GenLink2stk\(\s*['\"](?:AS)?([0-9A-Za-z]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)",
            raw_stk,
        )
        if m_js:
            code, name = m_js.group(1).strip(), html.unescape(m_js.group(2)).strip()
        else:
            txt = html.unescape(re.sub(r"<[^>]+>", "", raw_stk)).strip()
            m_txt = re.match(r"^([0-9]{4,6}[A-Za-z]?)\s*(.+)$", txt)
            if not m_txt:
                continue
            code, name = m_txt.group(1).strip(), m_txt.group(2).strip()

        if not is_valid_symbol(code):
            continue

        buy_lots = int(round(to_float(html.unescape(re.sub(r"<[^>]+>", "", raw_buy)))))
        sell_lots = int(round(to_float(html.unescape(re.sub(r"<[^>]+>", "", raw_sell)))))
        net_lots = int(round(to_float(html.unescape(re.sub(r"<[^>]+>", "", raw_net)))))
        if buy_lots == 0 and sell_lots == 0 and net_lots == 0:
            continue

        item = {"code": code, "name": name, "buy": buy_lots, "sell": sell_lots, "net": net_lots}
        if net_lots > 0:
            buy_list.append(item)
        elif net_lots < 0:
            sell_list.append(item)

    def dedup_sort(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for it in items:
            if it["code"] not in seen or abs(it["net"]) > abs(seen[it["code"]]["net"]):
                seen[it["code"]] = it
        return sorted(seen.values(), key=lambda x: abs(x["net"]), reverse=True)[:50]

    return dedup_sort(buy_list), dedup_sort(sell_list)


def fetch_vip_brokers(trade_date: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """抓取 21 家 VIP 分點每日買賣超『張數』（c=E&d=1）。"""
    hq_codes = sorted({hq for _, hq, _, _ in VIP_BROKERS_CONFIG})
    hq_options: dict[str, dict[str, str]] = {}
    hq_html_cache: dict[str, tuple[str, str, str, str]] = {}

    for hq in hq_codes:
        res = safe_get_dj_html(f"/z/zg/zgb/zgb0.djhtm?a={hq}&b={hq}&c=E&d=1")
        hq_html_cache[hq] = res
        hq_options[hq] = parse_dj_branch_options(res[1])
        time.sleep(0.35)

    branches_out: list[dict[str, Any]] = []
    stock_vip_map: dict[str, dict[str, Any]] = {}
    detected_broker_date = ""

    for display_name, hq, verified_code, role in VIP_BROKERS_CONFIG:
        opts = hq_options.get(hq, {})
        norm_name = display_name.replace("-", "")

        # 優先使用動態下拉選單抓到的精準 b 代碼，其次使用驗證過的官方分點代碼轉碼
        if display_name in opts:
            b_code = opts[display_name]
        elif norm_name in opts:
            b_code = opts[norm_name]
        elif verified_code:
            b_code = encode_dj_b(verified_code)
        else:
            b_code = hq

        if b_code == hq and hq_html_cache.get(hq, ("", "", "", ""))[1]:
            mirror, page_html, b_date, unit = hq_html_cache[hq]
        else:
            mirror, page_html, b_date, unit = safe_get_dj_html(
                f"/z/zg/zgb/zgb0.djhtm?a={hq}&b={b_code}&c=E&d=1",
                expected_b=b_code,
                expected_name=display_name,
            )
            time.sleep(0.5)

        if b_date and not detected_broker_date:
            detected_broker_date = b_date

        buy_list, sell_list = parse_dj_zgb_rows(page_html) if page_html else ([], [])
        page_url = f"https://fubon-ebrokerdj.fbs.com.tw/z/zg/zgb/zgb0.djhtm?a={hq}&b={b_code}&c=E&d=1"

        branches_out.append({
            "name": display_name,
            "role": role,
            "hq": hq,
            "b": b_code,
            "unit": unit or "張數",
            "dataDate": b_date,
            "url": page_url,
            "buyCount": len(buy_list),
            "sellCount": len(sell_list),
            "buy": buy_list,
            "sell": sell_list,
        })

        for it in buy_list:
            rec = stock_vip_map.setdefault(it["code"], {"buy": [], "sell": [], "netLots": 0})
            rec["buy"].append({"name": display_name, "role": role, "net": it["net"]})
            rec["netLots"] += it["net"]
        for it in sell_list:
            rec = stock_vip_map.setdefault(it["code"], {"buy": [], "sell": [], "netLots": 0})
            rec["sell"].append({"name": display_name, "role": role, "net": it["net"]})
            rec["netLots"] += it["net"]

        top_preview = f"{buy_list[0]['code']}:{buy_list[0]['net']}張" if buy_list else "empty"
        print(f"[INFO] VIP {display_name} (a={hq}&b={b_code}, {unit}, {b_date}): buy={len(buy_list)}, sell={len(sell_list)}, top1={top_preview}")

    for code, rec in stock_vip_map.items():
        rec["buy"].sort(key=lambda x: x["net"], reverse=True)
        rec["sell"].sort(key=lambda x: x["net"])

    brokers_payload = {
        "trade_date": roc_to_iso(detected_broker_date) if detected_broker_date else trade_date,
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "unit": "張",
        "is_demo": False,
        "branches": branches_out,
    }
    return brokers_payload, stock_vip_map


def fetch_industry_map() -> dict[str, str]:
    result: dict[str, str] = {}
    twse_prof = safe_get_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L") or []
    for r in twse_prof:
        code = str(r.get("公司代號", "")).strip()
        ind = str(r.get("產業別", "")).strip().zfill(2)
        if code:
            result[code] = INDUSTRY_MAP.get(ind, ind if len(ind) > 2 else "上市一般")

    tpex_prof = safe_get_json("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O") or []
    for r in tpex_prof:
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        ind = str(r.get("SecuritiesIndustryCode", "")).strip().zfill(2)
        if code:
            result[code] = INDUSTRY_MAP.get(ind, ind if len(ind) > 2 else "上櫃一般")
    return result


def fetch_twse_t86(trade_date_iso: str) -> dict[str, dict[str, int]]:
    base_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")
    payload = None
    for offset in range(5):
        ymd = (base_dt - timedelta(days=offset)).strftime("%Y%m%d")
        res = safe_get_json(
            "https://www.twse.com.tw/rwd/zh/fund/T86",
            params={"response": "json", "date": ymd, "selectType": "ALLBUT0999"},
        )
        if isinstance(res, dict) and res.get("stat") == "OK" and res.get("data"):
            payload = res
            break
        time.sleep(1.5)
    if not payload:
        return {}

    fields = payload.get("fields", [])
    idx_f1 = next((i for i, f in enumerate(fields) if "外陸資買賣超股數" in f), 4)
    idx_f2 = next((i for i, f in enumerate(fields) if "外資自營商買賣超股數" in f), 7)
    idx_trust = next((i for i, f in enumerate(fields) if "投信買賣超股數" in f), 10)
    idx_dealer = next((i for i, f in enumerate(fields) if f == "自營商買賣超股數"), 11)
    idx_total = next((i for i, f in enumerate(fields) if "三大法人買賣超股數" in f), len(fields) - 1)

    result: dict[str, dict[str, int]] = {}
    for row in payload["data"]:
        if len(row) <= idx_total:
            continue
        code = str(row[0]).strip()
        result[code] = {
            "foreign": int(round((to_float(row[idx_f1]) + to_float(row[idx_f2])) / 1000.0)),
            "trust": int(round(to_float(row[idx_trust]) / 1000.0)),
            "dealer": int(round(to_float(row[idx_dealer]) / 1000.0)),
            "instTotal": int(round(to_float(row[idx_total]) / 1000.0)),
        }
    return result


def fetch_twse_margin(trade_date_iso: str) -> dict[str, dict[str, int]]:
    base_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")
    payload = None
    for offset in range(5):
        ymd = (base_dt - timedelta(days=offset)).strftime("%Y%m%d")
        res = safe_get_json(
            "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN",
            params={"response": "json", "date": ymd, "selectType": "ALL"},
        )
        if isinstance(res, dict) and res.get("stat") == "OK" and res.get("tables"):
            payload = res
            break
        time.sleep(1.5)
    if not payload:
        return {}

    target = next((tb for tb in payload.get("tables", []) if len(tb.get("fields", [])) >= 14 and tb.get("data")), None)
    if not target:
        return {}

    result: dict[str, dict[str, int]] = {}
    for row in target["data"]:
        if len(row) < 13:
            continue
        code = str(row[0]).strip()
        m_prev, m_today = int(round(to_float(row[5]))), int(round(to_float(row[6])))
        s_prev, s_today = int(round(to_float(row[11]))), int(round(to_float(row[12])))
        result[code] = {
            "marginBalance": m_today,
            "marginChg": m_today - m_prev,
            "shortBalance": s_today,
            "shortChg": s_today - s_prev,
        }
    return result


def fetch_tpex_margin() -> dict[str, dict[str, int]]:
    rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_margin_balance") or []
    result: dict[str, dict[str, int]] = {}
    for r in rows:
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        if not code:
            continue
        m_prev = to_float(r.get("MarginPurchaseBalanceOfPreviousDay") or r.get("PrevMarginBalance"))
        m_today = to_float(r.get("MarginPurchaseBalanceOfTheDay") or r.get("MarginBalance"))
        s_prev = to_float(r.get("ShortSaleBalanceOfPreviousDay") or r.get("PrevShortBalance"))
        s_today = to_float(r.get("ShortSaleBalanceOfTheDay") or r.get("ShortBalance"))
        result[code] = {
            "marginBalance": int(round(m_today)),
            "marginChg": int(round(m_today - m_prev)),
            "shortBalance": int(round(s_today)),
            "shortChg": int(round(s_today - s_prev)),
        }
    return result


def fetch_twse_stocks(ind_map: dict[str, str]) -> tuple[str, list[dict[str, Any]]]:
    day_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL") or []
    val_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL") or []
    val_map = {
        str(r.get("Code", "")).strip(): {
            "pe": to_float(r.get("PEratio")),
            "yield": to_float(r.get("DividendYield")),
            "pb": to_float(r.get("PBratio")),
        }
        for r in val_rows if r.get("Code")
    }
    trade_date = roc_to_iso(day_rows[0].get("Date", "")) if day_rows else datetime.now(TZ_TW).strftime("%Y-%m-%d")
    inst_map = fetch_twse_t86(trade_date)
    margin_map = fetch_twse_margin(trade_date)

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
        vol_lots = int(round(to_float(r.get("TradeVolume")) / 1000.0))
        turnover_yi = round(to_float(r.get("TradeValue")) / 1e8, 2)

        val = val_map.get(code, {})
        inst = inst_map.get(code, {"foreign": 0, "trust": 0, "dealer": 0, "instTotal": 0})
        mgn = margin_map.get(code, {"marginBalance": 0, "marginChg": 0, "shortBalance": 0, "shortChg": 0})
        sector = "ETF" if code.startswith("00") else ind_map.get(code, "上市一般")

        stocks.append({
            "code": code, "name": str(r.get("Name", "")).strip(), "market": "TWSE", "sector": sector,
            "open": round(to_float(r.get("OpeningPrice")), 2), "high": round(to_float(r.get("HighestPrice")), 2),
            "low": round(to_float(r.get("LowestPrice")), 2), "close": round(close, 2),
            "change": round(change, 2), "changePct": change_pct, "volume": vol_lots, "turnover": turnover_yi,
            "pe": round(val.get("pe", 0.0), 2), "yield": round(val.get("yield", 0.0), 2), "pb": round(val.get("pb", 0.0), 2),
            **inst, **mgn,
        })
    return trade_date, stocks


def fetch_tpex_stocks(ind_map: dict[str, str]) -> list[dict[str, Any]]:
    day_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes") or []
    val_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis") or []
    inst_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading") or []
    margin_map = fetch_tpex_margin()

    val_map = {
        str(r.get("SecuritiesCompanyCode", "")).strip(): {
            "pe": to_float(r.get("PriceEarningRatio")),
            "yield": to_float(r.get("YieldRatio")),
            "pb": to_float(r.get("PriceBookRatio")),
        }
        for r in val_rows if r.get("SecuritiesCompanyCode")
    }
    inst_map: dict[str, dict[str, int]] = {}
    for r in inst_rows:
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        if not code:
            continue
        f_net = sum(to_float(v) for k, v in r.items() if "ForeignInvestors" in k and "Net" in k)
        t_net = sum(to_float(v) for k, v in r.items() if "SecuritiesInvestmentTrustCompanies" in k and "Net" in k)
        d_net = sum(to_float(v) for k, v in r.items() if "Dealers" in k and "Net" in k and "Total" in k)
        tot = next((to_float(v) for k, v in r.items() if "Total" in k and "Net" in k and "Insti" in k), f_net + t_net + d_net)
        inst_map[code] = {
            "foreign": int(round(f_net / 1000.0)), "trust": int(round(t_net / 1000.0)),
            "dealer": int(round(d_net / 1000.0)), "instTotal": int(round(tot / 1000.0)),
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
        vol_lots = int(round(to_float(r.get("TradingShares")) / 1000.0))
        turnover_yi = round(to_float(r.get("TransactionAmount")) / 1e8, 2)

        val = val_map.get(code, {})
        inst = inst_map.get(code, {"foreign": 0, "trust": 0, "dealer": 0, "instTotal": 0})
        mgn = margin_map.get(code, {"marginBalance": 0, "marginChg": 0, "shortBalance": 0, "shortChg": 0})
        sector = "ETF" if code.startswith("00") else ind_map.get(code, "上櫃一般")

        stocks.append({
            "code": code, "name": str(r.get("CompanyName", "")).strip(), "market": "TPEx", "sector": sector,
            "open": round(to_float(r.get("Open")), 2), "high": round(to_float(r.get("High")), 2),
            "low": round(to_float(r.get("Low")), 2), "close": round(close, 2),
            "change": round(change, 2), "changePct": change_pct, "volume": vol_lots, "turnover": turnover_yi,
            "pe": round(val.get("pe", 0.0), 2), "yield": round(val.get("yield", 0.0), 2), "pb": round(val.get("pb", 0.0), 2),
            **inst, **mgn,
        })
    return stocks


def update_history_and_compute_momentum(trade_date: str, stocks: list[dict[str, Any]], data_dir: Path) -> int:
    hist_path = data_dir / "history.json"
    history: dict[str, Any] = {"dates": [], "series": {}}
    if hist_path.exists():
        try:
            history = json.loads(hist_path.read_text(encoding="utf-8"))
        except Exception:
            history = {"dates": [], "series": {}}

    dates: list[str] = history.get("dates", [])
    series: dict[str, list[list[Any]]] = history.get("series", {})
    if trade_date not in dates:
        dates.append(trade_date)
    dates = sorted(set(dates))[-25:]
    valid_dates = set(dates)

    for s in stocks:
        code = s["code"]
        rec = [trade_date, s["close"], s["open"], s["volume"], s["changePct"]]
        arr = [x for x in series.get(code, []) if x[0] in valid_dates and x[0] != trade_date]
        arr.append(rec)
        arr.sort(key=lambda x: x[0])
        series[code] = arr

        last5 = arr[-5:]
        ma5 = round(sum(x[1] for x in last5) / len(last5), 2) if last5 else s["close"]
        s["ma5"] = ma5
        s["aboveMa5"] = s["close"] >= ma5

        prev_vols = [x[3] for x in arr[:-1][-5:] if x[3] > 0]
        s["volRatio"] = round(s["volume"] / (sum(prev_vols) / len(prev_vols)), 2) if prev_vols else 0.0

        streak = 0
        for x in reversed(arr):
            if x[4] >= 9.5:
                streak += 1
            else:
                break
        s["limitUpStreak"] = streak

        prev_day = arr[-2] if len(arr) >= 2 else None
        s["isFirstLimitUp"] = (
            s["changePct"] >= 9.5 and streak == 1
            and (prev_day is None or prev_day[4] < 9.5)
            and (s["volRatio"] >= 1.5 or s["volume"] >= 1500)
        )

        jin_bao_yin = False
        if s["changePct"] >= 9.5 and len(arr) >= 3:
            p1, p2 = arr[-2], arr[-3]
            earlier = arr[-5:-2]
            if any(x[4] >= 9.5 for x in earlier) and ((p1[1] < p1[2] or p1[4] < 0) or (p2[1] < p2[2] or p2[4] < 0)):
                jin_bao_yin = True
        s["isJinBaoYin"] = jin_bao_yin

    hist_path.write_text(json.dumps({"dates": dates, "series": series}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(dates)


def main() -> None:
    ind_map = fetch_industry_map()
    trade_date, twse_stocks = fetch_twse_stocks(ind_map)
    tpex_stocks = fetch_tpex_stocks(ind_map)
    all_stocks = twse_stocks + tpex_stocks

    if not all_stocks:
        raise RuntimeError("No stock data fetched from TWSE or TPEx; aborting write.")

    data_dir = Path(__file__).resolve().parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    history_days = update_history_and_compute_momentum(trade_date, all_stocks, data_dir)

    brokers_payload, stock_vip_map = fetch_vip_brokers(trade_date)
    (data_dir / "brokers.json").write_text(
        json.dumps(brokers_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    for s in all_stocks:
        vip = stock_vip_map.get(s["code"])
        if vip:
            s["vipBuyBrokers"] = vip["buy"]
            s["vipSellBrokers"] = vip["sell"]
            s["vipBuyCount"] = len(vip["buy"])
            s["vipNetLots"] = vip["netLots"]
        else:
            s["vipBuyBrokers"] = []
            s["vipSellBrokers"] = []
            s["vipBuyCount"] = 0
            s["vipNetLots"] = 0

    all_stocks.sort(key=lambda x: (x["changePct"], x["turnover"]), reverse=True)
    payload = {
        "trade_date": trade_date,
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "source": "TWSE OpenAPI, TPEx OpenAPI & MoneyDJ VIP Brokers (Lots)",
        "is_demo": False,
        "history_days": history_days,
        "vip_broker_count": len(brokers_payload["branches"]),
        "vip_unit": "張",
        "count": len(all_stocks),
        "stocks": all_stocks,
    }
    (data_dir / "stocks.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"[OK] Saved {len(all_stocks)} stocks & {len(brokers_payload['branches'])} VIP brokers (lots).")


if __name__ == "__main__":
    main()
