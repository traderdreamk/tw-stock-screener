#!/usr/bin/env python3
"""
台股智選 TW-Screener v3.5 — 動能鎖漲停 × 21大VIP分點 × 注意/處置雷達 × ETF配息與折溢價
新增 ETF 專屬自動抓取：
  1. TWSE 除權息計算結果表（TWT49U，一次抓取近 365 天全市場除息紀錄）→ 自動算出每檔 ETF 近一年真實年化殖利率、配息次數、自動判定「月配／季配／半年配／年配」。
  2. TWSE MIS ETF 淨值與折溢價（all_etf.txt）→ 自動偵測 ETF 溢價過高風險。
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

DJ_MIRRORS = [
    "https://fubon-ebrokerdj.fbs.com.tw",
    "https://kgieworld.moneydj.com",
    "https://5850web.moneydj.com",
    "https://justdata.moneydj.com",
    "https://concords.moneydj.com",
]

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
    ("群益金鼎-大安", "9100", "918e", "主力分點"),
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

# 常見熱門 ETF 配息頻率備援對照（補齊上櫃債券 ETF 或新掛牌未滿一年者）
ETF_FREQ_HINT = {
    "0050": "半年配", "006208": "半年配", "0056": "季配", "00878": "季配",
    "00919": "季配", "00713": "季配", "00918": "季配", "00915": "季配",
    "00929": "月配", "00940": "月配", "00939": "月配", "00934": "月配",
    "00936": "月配", "00944": "月配", "00946": "月配", "00900": "月配",
    "00881": "半年配", "00891": "季配", "00892": "半年配", "00922": "半年配",
    "00923": "半年配", "00927": "季配", "00757": "不配息", "00662": "不配息",
    "00830": "年配", "00631L": "不配息", "00632R": "不配息", "00675L": "不配息",
    "00685L": "不配息", "00679B": "季配", "00687B": "季配", "00720B": "季配",
    "00751B": "季配", "00937B": "月配", "00933B": "月配", "00948B": "月配",
    "00953B": "月配", "00931B": "季配", "00712": "季配", "00981A": "季配",
    "00991A": "季配",
}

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
    s = str(val).strip().replace(",", "").replace("+", "").replace("X", "").replace("%", "")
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
    c = raw_code.strip()
    if not c:
        return ""
    if len(c) >= 12 and re.fullmatch(r"[0-9a-fA-F]+", c):
        return c
    if c.isdigit():
        return c
    return "".join(f"{ord(ch):04x}" for ch in c)


def classify_etf(code: str, name: str) -> str:
    if code.endswith(("L", "R")) or "正2" in name or "反1" in name:
        return "槓桿/反向"
    if code.endswith("B") or "債" in name:
        return "美債/債券"
    if code.endswith("A") or "主動" in name:
        return "主動式"
    if any(k in name for k in ("高股息", "高息", "優息", "息收", "填息", "股利", "低波")):
        return "高股息"
    if any(k in name for k in ("半導體", "科技", "AI", "5G", "電動車", "關鍵", "IC", "FANG")):
        return "科技/半導體"
    if any(k in name for k in ("台灣50", "台50", "市值", "領袖", "ESG", "TOP50", "中型100", "臺灣50")):
        return "市值型"
    return "主題/海外"


def infer_freq_from_count(code: str, name: str, count_1y: int) -> str:
    if code.endswith(("L", "R")) or "正2" in name or "反1" in name:
        return "不配息"
    if count_1y >= 9:
        return "月配"
    if 3 <= count_1y <= 5:
        return "季配"
    if count_1y == 2:
        return "半年配"
    if count_1y == 1:
        return "年配"
    if code in ETF_FREQ_HINT:
        return ETF_FREQ_HINT[code]
    return "不配息/新掛牌"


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


def _accumulate_div(div_map: dict[str, dict[str, Any]], code: str, ex_date: str, div_val: float, seen: set[tuple[str, str]]) -> None:
    if not code.startswith("00") or div_val <= 0:
        return
    norm_date = roc_to_iso(ex_date) if ex_date else ""
    key = (code, norm_date)
    if norm_date and key in seen:
        return
    seen.add(key)
    rec = div_map.setdefault(code, {"count": 0, "sum": 0.0, "lastDiv": 0.0, "lastDate": ""})
    rec["count"] += 1
    rec["sum"] += div_val
    if norm_date >= rec["lastDate"]:
        rec["lastDate"] = norm_date
        rec["lastDiv"] = round(div_val, 4)


def fetch_etf_dividends_1y(trade_date_iso: str) -> dict[str, dict[str, Any]]:
    """三源合一抓取近 365 天上市＋上櫃 ETF 除息紀錄（TWSE etfDiv + TWSE TWT49U + TPEx exDailyQ）。"""
    end_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")
    start_dt = end_dt - timedelta(days=365)
    start_ymd, end_ymd = start_dt.strftime("%Y%m%d"), end_dt.strftime("%Y%m%d")

    div_map: dict[str, dict[str, Any]] = {}
    seen: set[tuple[str, str]] = set()

    # 1. 上市 ETF 專屬收益分配端點 (TWSE etfDiv)
    res_etf = safe_get_json(
        "https://www.twse.com.tw/rwd/zh/ETF/etfDiv",
        params={"stkNo": "", "startDate": start_ymd, "endDate": end_ymd, "response": "json"},
    )
    cnt_etfdiv = 0
    if isinstance(res_etf, dict) and res_etf.get("stat") == "OK" and res_etf.get("data"):
        fields = res_etf.get("fields", [])
        idx_code = next((i for i, f in enumerate(fields) if "代號" in f), 0)
        idx_date = next((i for i, f in enumerate(fields) if "除息" in f), 2)
        idx_div = next((i for i, f in enumerate(fields) if "分配金額" in f or "金額" in f or "息值" in f), 5)
        for row in res_etf["data"]:
            if len(row) <= max(idx_code, idx_date, idx_div):
                continue
            c = str(row[idx_code]).strip()
            val = to_float(row[idx_div])
            if c.startswith("00") and val > 0:
                _accumulate_div(div_map, c, str(row[idx_date]), val, seen)
                cnt_etfdiv += 1
    print(f"[INFO] TWSE etfDiv rows={cnt_etfdiv}, unique ETFs={len(div_map)}")

    # 2. 上市除權息計算結果表 (TWSE TWT49U — 修正參數名為 startDate)
    res_49 = safe_get_json(
        "https://www.twse.com.tw/rwd/zh/exRight/TWT49U",
        params={"startDate": start_ymd, "endDate": end_ymd, "response": "json"},
    )
    cnt_49 = 0
    if isinstance(res_49, dict) and res_49.get("stat") == "OK" and res_49.get("data"):
        fields = res_49.get("fields", [])
        idx_date = next((i for i, f in enumerate(fields) if "資料日期" in f or "日期" in f), 0)
        idx_code = next((i for i, f in enumerate(fields) if "代號" in f), 1)
        idx_div = next((i for i, f in enumerate(fields) if "權值+息值" in f or "息值" in f), 5)
        for row in res_49["data"]:
            if len(row) <= max(idx_code, idx_date, idx_div):
                continue
            c = str(row[idx_code]).strip()
            val = to_float(row[idx_div])
            if c.startswith("00") and val > 0:
                _accumulate_div(div_map, c, str(row[idx_date]), val, seen)
                cnt_49 += 1
    print(f"[INFO] TWSE TWT49U rows={cnt_49}, total unique ETFs={len(div_map)}")

    # 3. 上櫃除權息計算結果表 (TPEx exDailyQ — 涵蓋 00679B/00687B/00937B 等上櫃債券 ETF)
    res_tpex = safe_get_json(
        "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ",
        params={
            "startDate": start_dt.strftime("%Y/%m/%d"),
            "endDate": end_dt.strftime("%Y/%m/%d"),
            "response": "json",
        },
    )
    cnt_tpex = 0
    if isinstance(res_tpex, dict):
        tables = res_tpex.get("tables") or []
        t_fields = tables[0].get("fields", []) if tables else res_tpex.get("fields", [])
        t_data = tables[0].get("data", []) if tables else res_tpex.get("aaData", [])
        if t_data:
            idx_date = next((i for i, f in enumerate(t_fields) if "日期" in f), 0)
            idx_code = next((i for i, f in enumerate(t_fields) if "代號" in f), 1)
            idx_div = next((i for i, f in enumerate(t_fields) if "息值" in f or "現金股利" in f or "權值+息值" in f), 5)
            for row in t_data:
                if len(row) <= max(idx_code, idx_date, idx_div):
                    continue
                c = str(row[idx_code]).strip()
                val = to_float(row[idx_div])
                if c.startswith("00") and val > 0:
                    _accumulate_div(div_map, c, str(row[idx_date]), val, seen)
                    cnt_tpex += 1
    print(f"[INFO] TPEx exDailyQ rows={cnt_tpex}, final unique ETFs={len(div_map)}")
    return div_map


def fetch_etf_nav_premium() -> dict[str, dict[str, float]]:
    """抓取 TWSE MIS 免費公開的 ETF 預估淨值與折溢價率。"""
    nav_map: dict[str, dict[str, float]] = {}
    try:
        resp = requests.get("https://mis.twse.com.tw/stock/data/all_etf.txt", headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code == 200:
            data = resp.json()
            for group in data.get("a1", []):
                for item in group.get("msgArray", []):
                    code = str(item.get("a", "")).strip()
                    nav = to_float(item.get("f"))  # 預估淨值
                    prem = to_float(item.get("g"))  # 折溢價幅度(%)
                    price = to_float(item.get("e"))
                    if code and nav > 0:
                        if prem == 0.0 and price > 0:
                            prem = ((price - nav) / nav) * 100.0
                        nav_map[code] = {"nav": round(nav, 2), "premium": round(prem, 2)}
    except Exception as exc:
        print(f"[WARN] ETF NAV fetch skipped: {exc}")
    print(f"[INFO] TWSE MIS ETF NAV/Premium loaded: {len(nav_map)} ETFs")
    return nav_map


def safe_get_dj_html(path_and_query: str) -> tuple[str, str, str, str]:
    for mirror in DJ_MIRRORS:
        url = f"{mirror}{path_and_query}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code != 200 or len(resp.content) < 1500:
                continue
            text = resp.content.decode("cp950", errors="ignore")
            if "t4t1" in text or "GenLink2stk" in text or "無此券商分點交易資料" in text:
                m_date = re.search(r"資料日期[：:]\s*(\d{8})", text)
                m_unit = re.search(r"單位[：:]\s*([^\s／/<]+)", text)
                return mirror, text, (m_date.group(1) if m_date else ""), (m_unit.group(1).strip() if m_unit else "張數")
        except Exception as exc:
            print(f"[WARN] DJ mirror {mirror} failed: {exc}")
    return DJ_MIRRORS[0], "", "", "張數"


def parse_dj_zgb_rows(page_html: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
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
    branches_out: list[dict[str, Any]] = []
    stock_vip_map: dict[str, dict[str, Any]] = {}
    detected_broker_date = ""

    for display_name, hq, verified_code, role in VIP_BROKERS_CONFIG:
        b_code = encode_dj_b(verified_code) if verified_code else hq
        mirror, page_html, b_date, unit = safe_get_dj_html(f"/z/zg/zgb/zgb0.djhtm?a={hq}&b={b_code}&c=E&d=1")
        time.sleep(0.35)
        if b_date and not detected_broker_date:
            detected_broker_date = b_date

        buy_list, sell_list = parse_dj_zgb_rows(page_html) if page_html else ([], [])
        page_url = f"https://fubon-ebrokerdj.fbs.com.tw/z/zg/zgb/zgb0.djhtm?a={hq}&b={b_code}&c=E&d=1"

        branches_out.append({
            "name": display_name, "role": role, "hq": hq, "b": b_code,
            "unit": unit or "張數", "dataDate": b_date, "url": page_url,
            "buyCount": len(buy_list), "sellCount": len(sell_list),
            "buy": buy_list, "sell": sell_list,
        })

        for it in buy_list:
            rec = stock_vip_map.setdefault(it["code"], {"buy": [], "sell": [], "netLots": 0})
            rec["buy"].append({"name": display_name, "role": role, "net": it["net"]})
            rec["netLots"] += it["net"]
        for it in sell_list:
            rec = stock_vip_map.setdefault(it["code"], {"buy": [], "sell": [], "netLots": 0})
            rec["sell"].append({"name": display_name, "role": role, "net": it["net"]})
            rec["netLots"] += it["net"]

    for rec in stock_vip_map.values():
        rec["buy"].sort(key=lambda x: x["net"], reverse=True)
        rec["sell"].sort(key=lambda x: x["net"])

    return {
        "trade_date": roc_to_iso(detected_broker_date) if detected_broker_date else trade_date,
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "unit": "張", "is_demo": False, "branches": branches_out,
    }, stock_vip_map


def fetch_notice_and_disposal() -> tuple[dict[str, str], dict[str, str]]:
    notice_map: dict[str, str] = {}
    disposal_map: dict[str, str] = {}

    def extract_code(row: dict[str, Any]) -> str:
        for k, v in row.items():
            if any(tok in k for tok in ("Code", "代號")) and v:
                c = str(v).strip()
                if is_valid_symbol(c):
                    return c
        return ""

    def extract_text(row: dict[str, Any], keywords: tuple[str, ...]) -> str:
        return "｜".join(str(v).strip() for k, v in row.items() if any(tok in k for tok in keywords) and v)[:160]

    for r in (safe_get_json("https://openapi.twse.com.tw/v1/announcement/notice") or []):
        if isinstance(r, dict) and (c := extract_code(r)):
            notice_map[c] = extract_text(r, ("TradingInfo", "注意", "Reason", "Info")) or "證交所公布注意股"
    for r in (safe_get_json("https://openapi.twse.com.tw/v1/announcement/punish") or []):
        if isinstance(r, dict) and (c := extract_code(r)):
            disposal_map[c] = extract_text(r, ("Period", "Measures", "起迄", "處置", "Disposition")) or "證交所處置中"
    for r in (safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_trading_warning_information") or []):
        if isinstance(r, dict) and (c := extract_code(r)):
            notice_map[c] = extract_text(r, ("TradingInfo", "Warning", "Reason", "注意")) or "櫃買中心公布注意股"
    for r in (safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_disposal_information") or []):
        if isinstance(r, dict) and (c := extract_code(r)):
            disposal_map[c] = extract_text(r, ("Period", "Disposition", "處置", "Measures")) or "櫃買中心處置中"
    return notice_map, disposal_map


def fetch_industry_map() -> dict[str, str]:
    result: dict[str, str] = {}
    for r in (safe_get_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L") or []):
        code = str(r.get("公司代號", "")).strip()
        ind = str(r.get("產業別", "")).strip().zfill(2)
        if code:
            result[code] = INDUSTRY_MAP.get(ind, ind if len(ind) > 2 else "上市一般")
    for r in (safe_get_json("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O") or []):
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
        res = safe_get_json("https://www.twse.com.tw/rwd/zh/fund/T86", params={"response": "json", "date": ymd, "selectType": "ALLBUT0999"})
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
    return {
        str(row[0]).strip(): {
            "foreign": int(round((to_float(row[idx_f1]) + to_float(row[idx_f2])) / 1000.0)),
            "trust": int(round(to_float(row[idx_trust]) / 1000.0)),
            "dealer": int(round(to_float(row[idx_dealer]) / 1000.0)),
            "instTotal": int(round(to_float(row[idx_total]) / 1000.0)),
        }
        for row in payload["data"] if len(row) > idx_total
    }


def fetch_twse_margin(trade_date_iso: str) -> dict[str, dict[str, int]]:
    base_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")
    payload = None
    for offset in range(5):
        ymd = (base_dt - timedelta(days=offset)).strftime("%Y%m%d")
        res = safe_get_json("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN", params={"response": "json", "date": ymd, "selectType": "ALL"})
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
        result[code] = {"marginBalance": m_today, "marginChg": m_today - m_prev, "shortBalance": s_today, "shortChg": s_today - s_prev}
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
        result[code] = {"marginBalance": int(round(m_today)), "marginChg": int(round(m_today - m_prev)), "shortBalance": int(round(s_today)), "shortChg": int(round(s_today - s_prev))}
    return result


def fetch_twse_stocks(ind_map: dict[str, str]) -> tuple[str, list[dict[str, Any]]]:
    day_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL") or []
    val_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL") or []
    val_map = {
        str(r.get("Code", "")).strip(): {"pe": to_float(r.get("PEratio")), "yield": to_float(r.get("DividendYield")), "pb": to_float(r.get("PBratio"))}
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
        str(r.get("SecuritiesCompanyCode", "")).strip(): {"pe": to_float(r.get("PriceEarningRatio")), "yield": to_float(r.get("YieldRatio")), "pb": to_float(r.get("PriceBookRatio"))}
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
        inst_map[code] = {"foreign": int(round(f_net / 1000.0)), "trust": int(round(t_net / 1000.0)), "dealer": int(round(d_net / 1000.0)), "instTotal": int(round(tot / 1000.0))}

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
    (data_dir / "brokers.json").write_text(json.dumps(brokers_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    notice_map, disposal_map = fetch_notice_and_disposal()
    etf_div_map = fetch_etf_dividends_1y(trade_date)
    etf_nav_map = fetch_etf_nav_premium()

    for s in all_stocks:
        code = s["code"]
        vip = stock_vip_map.get(code)
        s["vipBuyBrokers"] = vip["buy"] if vip else []
        s["vipSellBrokers"] = vip["sell"] if vip else []
        s["vipBuyCount"] = len(vip["buy"]) if vip else 0
        s["vipNetLots"] = vip["netLots"] if vip else 0

        s["isNotice"] = code in notice_map
        s["noticeInfo"] = notice_map.get(code, "")
        s["isDisposal"] = code in disposal_map
        s["disposalInfo"] = disposal_map.get(code, "")

        # ETF 專屬資料補齊：類型、配息頻率、近1年累計配息與年化殖利率、淨值與折溢價
        if code.startswith("00"):
            dinfo = etf_div_map.get(code, {"count": 0, "sum": 0.0, "lastDiv": 0.0, "lastDate": ""})
            ninfo = etf_nav_map.get(code, {})
            div_sum = round(dinfo["sum"], 3)
            etf_yield = round((div_sum / s["close"]) * 100, 2) if (div_sum > 0 and s["close"] > 0) else s.get("yield", 0.0)
            s["yield"] = etf_yield
            s["etfCategory"] = classify_etf(code, s["name"])
            s["etfFreq"] = infer_freq_from_count(code, s["name"], dinfo["count"])
            s["etfDivCount1Y"] = dinfo["count"]
            s["etfDivSum1Y"] = div_sum
            s["etfLastDiv"] = dinfo["lastDiv"]
            s["etfLastExDate"] = dinfo["lastDate"]
            s["etfNav"] = ninfo.get("nav", 0.0)
            s["etfPremium"] = ninfo.get("premium", 0.0)

    all_stocks.sort(key=lambda x: (x["changePct"], x["turnover"]), reverse=True)
    payload = {
        "trade_date": trade_date,
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "source": "TWSE OpenAPI, TPEx OpenAPI, MIS ETF NAV & 21 VIP Brokers",
        "is_demo": False,
        "history_days": history_days,
        "vip_broker_count": len(brokers_payload["branches"]),
        "vip_unit": "張",
        "notice_count": len(notice_map),
        "disposal_count": len(disposal_map),
        "count": len(all_stocks),
        "stocks": all_stocks,
    }
    (data_dir / "stocks.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[OK] Saved {len(all_stocks)} stocks/ETFs with full ETF dividends & NAV.")


if __name__ == "__main__":
    main()