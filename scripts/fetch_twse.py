#!/usr/bin/env python3
"""
台股智選 TW-Screener v7.8 — 全功能自用版（含每日稀缺資料冷備份 data/archive/*.json.gz × 季財報 EPS 與三率週更快取 × 總經期權十大特定法人 × 90日K線與 RS 1–99 × 上市櫃當沖＆借券賣出 × 官方重訊＆RSS新聞 × 集保/營收 × VIP分點回測）
ETF 專屬自動抓取（四源合一）：
  1. TWSE 上市 ETF 收益分配（etfDiv，含除息日、發放日、每單位精準分配金額）。
  2. TWSE 除權息計算結果表（TWT49U，上市近一年補齊）。
  3. TPEx 上櫃除權息計算結果表（exDailyQ，涵蓋上櫃債券 ETF）。
  4. TWSE 除權除息預告表（TWT48U，官方已公告之即將除息日與最後買進日）。
  5. TWSE MIS ETF 淨值與折溢價（all_etf.txt）。
自動輸出每檔 ETF 精準配息月份、單次配息金額（保留 4 位小數）、近一年逐筆配息明細、官方預告或歷史推估之下次除息日／最後買進日。
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import io
import json
import os
import math
import re
import statistics
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

TZ_TW = timezone(timedelta(hours=8))
HEADERS = {
    "User-Agent": os.getenv("TW_SCREENER_UA") or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/json,*/*",
    "Accept-Language": "zh-TW,zh;q=0.9",
}
TIMEOUT = 25
HTTP_SESSION = requests.Session()
HTTP_SESSION.headers.update(HEADERS)

DJ_MIRRORS = [
    "https://fubon-ebrokerdj.fbs.com.tw",
    "https://kgieworld.moneydj.com",
    "https://5850web.moneydj.com",
    "https://justdata.moneydj.com",
    "https://concords.moneydj.com",
]

VIP_BROKERS_CONFIG = [
    # ── 外資券商（5 家）──
    ("美林", "1440", "1440", "外資券商"),
    ("大摩-摩根士丹利", "1470", "1470", "外資券商"),
    ("小摩-摩根大通", "8440", "8440", "外資券商"),
    ("高盛", "1480", "1480", "外資券商"),
    ("瑞銀", "1650", "1650", "外資券商"),
    # ── 波段型分點（3 家）──
    ("凱基-信義", "9200", "9216", "波段型分點"),
    ("富邦-新店", "9600", "9661", "波段型分點"),
    ("凱基-三多", "9200", "9275", "波段型分點"),
    # ── 隔日沖（19 家）──
    ("凱基-台北", "9200", "9268", "隔日沖"),
    ("凱基-松山", "9200", "9217", "隔日沖"),
    ("凱基-市政", "9200", "9239", "隔日沖"),
    ("凱基-站前", "9200", "920F", "隔日沖"),
    ("凱基-永和", "9200", "9207", "隔日沖"),
    ("凱基-城中", "9200", "9227", "隔日沖"),
    ("凱基", "9200", "9200", "隔日沖"),
    ("元大-土城永寧", "9800", "9875", "隔日沖"),
    ("元大", "9800", "9800", "隔日沖"),
    ("富邦-建國", "9600", "9658", "隔日沖"),
    ("富邦", "9600", "9600", "隔日沖"),
    ("國票-安和", "7790", "779Z", "隔日沖"),
    ("國票-敦北法人", "7790", "779c", "隔日沖"),
    ("永豐金-敦北", "9A00", "9A89", "隔日沖"),
    ("群益金鼎-大安", "9100", "918e", "隔日沖"),
    ("群益金鼎", "9100", "9100", "隔日沖"),
    ("統一-台中", "5850", "5852", "隔日沖"),
    ("統一-城中", "5850", "5854", "隔日沖"),
    ("統一", "5850", "5850", "隔日沖"),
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
    "00991A": "季配", "00930": "雙月配", "00907": "雙月配", "00850": "季配",
    "00701": "半年配", "00730": "月配", "00731": "季配", "00896": "季配",
}

ETF_MONTHS_HINT = {
    "0050": [1, 7], "006208": [7, 11], "0056": [1, 4, 7, 10],
    "00878": [2, 5, 8, 11], "00919": [3, 6, 9, 12], "00713": [3, 6, 9, 12],
    "00918": [3, 6, 9, 12], "00915": [3, 6, 9, 12], "00850": [2, 5, 8, 11],
    "00891": [2, 5, 8, 11], "00927": [1, 4, 7, 10], "00930": [1, 3, 5, 7, 9, 11],
    "00907": [2, 4, 6, 8, 10, 12], "00679B": [2, 5, 8, 11], "00687B": [3, 6, 9, 12],
    "00720B": [1, 4, 7, 10], "00751B": [3, 6, 9, 12], "00712": [3, 6, 9, 12],
}

FREQ_EXPECTED_TIMES = {
    "月配": 12,
    "雙月配": 6,
    "季配": 4,
    "半年配": 2,
    "年配": 1,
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


def to_float_opt(val: Any) -> float | None:
    """嚴格數值解析：真實 0 回傳 0.0；缺失／無效字串（--、X、N/A、NaN、None）回傳 None，避免缺值偽裝成零。"""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return None if (math.isnan(val) or math.isinf(val)) else float(val)
    s = html.unescape(re.sub(r"<[^>]+>", "", str(val))).strip()
    if not s or s.upper() in ("-", "--", "---", "N/A", "NAN", "NONE", "NULL", "X", "除息", "除權"):
        return None
    s = s.replace(",", "").replace("+", "").replace("%", "").strip()
    if not s or s in ("-", "--", "---"):
        return None
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def to_float(val: Any) -> float:
    v = to_float_opt(val)
    return 0.0 if v is None else v


def _atomic_write_json(target_path: Path, payload: Any, *, indent: int | None = None) -> None:
    """原子寫入 JSON：先寫入暫存檔再 os.replace，避免寫入中斷導致資料檔毀損。"""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if indent is not None:
        text = json.dumps(payload, ensure_ascii=False, indent=indent) + "\n"
    else:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    tmp_path = target_path.with_suffix(target_path.suffix + ".tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(target_path)


# 台灣證券交易所 2026–2027 國定休市日（與 tw-macro-pulse 官方勘誤版單一真實來源同步；不含純週末）
TW_MARKET_HOLIDAYS: set[str] = {
    "2026-01-01",
    "2026-02-12", "2026-02-13", "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20",
    "2026-02-27",
    "2026-04-03", "2026-04-06", "2026-05-01",
    "2026-06-19", "2026-09-25", "2026-09-28", "2026-10-09", "2026-10-26", "2026-12-25",
    "2027-01-01",
    "2027-02-02", "2027-02-03",  # 無交易，僅辦理結算交割作業（2027-02-01 封關）
    "2027-02-04", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10",  # 2027-02-11(四) 開紅盤
    "2027-03-01",
    "2027-04-02", "2027-04-05", "2027-04-30",
    "2027-06-09", "2027-09-15", "2027-09-28", "2027-10-11", "2027-10-25", "2027-12-24",
}


def _tw_tick_size(price: float) -> float:
    """證交所／櫃買中心普通股標準升降單位（Tick Size）。"""
    if price < 10.0:
        return 0.01
    if price < 50.0:
        return 0.05
    if price < 100.0:
        return 0.1
    if price < 500.0:
        return 0.5
    if price < 1000.0:
        return 1.0
    return 5.0


def _tw_limit_up_price(prev_close: float) -> float:
    """依台股 10% 漲跌幅與升降單位無條件捨去計算普通股理論漲停價。"""
    if prev_close <= 0:
        return 0.0
    raw = prev_close * 1.10
    tick = _tw_tick_size(raw)
    floored = math.floor((raw + 1e-9) / tick) * tick
    return round(floored, 2)


def _is_tw_limit_up(close: float, prev_close: float, pct: float, is_etf: bool = False) -> bool:
    """判斷是否漲停：普通股以官方 6 級距漲停價精準比對（排除新股前 5 日無漲跌幅誤判）；ETF 或無前收時採 9.5%–10.5% 區間。"""
    if close <= 0:
        return False
    if not is_etf and prev_close > 0:
        lu_px = _tw_limit_up_price(prev_close)
        if lu_px > 0 and abs(close - lu_px) <= 1e-6 and pct >= 9.0:
            return True
        return False
    return 9.5 <= pct <= 10.5


def _tw_limit_down_price(prev_close: float) -> float:
    """依台股 10% 漲跌幅與升降單位無條件進位計算普通股理論跌停價（確保跌幅不超過 10%）。"""
    if prev_close <= 0:
        return 0.0
    raw = prev_close * 0.90
    tick = _tw_tick_size(raw)
    ceiled = math.ceil((raw - 1e-9) / tick) * tick
    return round(ceiled, 2)


def _is_tw_limit_down(close: float, prev_close: float, pct: float, is_etf: bool = False) -> bool:
    """判斷是否跌停：普通股以官方 6 級距跌停價精準比對（排除新股前 5 日無漲跌幅誤判）；ETF 或無前收時採 -10.5% 至 -9.5% 區間。"""
    if close <= 0:
        return False
    if not is_etf and prev_close > 0:
        ld_px = _tw_limit_down_price(prev_close)
        if ld_px > 0 and abs(close - ld_px) <= 1e-6 and pct <= -9.0:
            return True
        return False
    return -10.5 <= pct <= -9.5


def parse_tw_date_iso(raw: Any) -> str:
    """嚴格解析民國/西元日期為 YYYY-MM-DD；無法解析時回傳空字串（避免誤判為今天）。"""
    text = html.unescape(re.sub(r"<[^>]+>", "", str(raw or ""))).strip()
    if not text:
        return ""
    m_ad = re.search(r"(?<!\d)(20\d{2})\s*[年/.-]\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})", text)
    if m_ad:
        y, mo, d = int(m_ad.group(1)), int(m_ad.group(2)), int(m_ad.group(3))
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    m_roc = re.search(r"(?<!\d)(\d{2,3})\s*[年/.-]\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})", text)
    if m_roc:
        y, mo, d = int(m_roc.group(1)) + 1911, int(m_roc.group(2)), int(m_roc.group(3))
        if 2000 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            try:
                return datetime(y, mo, d).strftime("%Y-%m-%d")
            except ValueError:
                return ""
    digits = re.sub(r"\D", "", text)
    if len(digits) == 7:
        y, mo, d = int(digits[:3]) + 1911, int(digits[3:5]), int(digits[5:7])
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    if len(digits) == 8 and digits.startswith("20"):
        y, mo, d = int(digits[:4]), int(digits[4:6]), int(digits[6:8])
        try:
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    return ""


def prev_weekday_iso(iso_date: str) -> str:
    """回傳除息日前一個台灣交易營業日（略過週六日與 2026–2027 國定休市日）。"""
    if not iso_date:
        return ""
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d") - timedelta(days=1)
        while dt.weekday() >= 5 or dt.strftime("%Y-%m-%d") in TW_MARKET_HOLIDAYS:
            dt -= timedelta(days=1)
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return ""


def next_weekday_dt(dt: datetime) -> datetime:
    while dt.weekday() >= 5 or dt.strftime("%Y-%m-%d") in TW_MARKET_HOLIDAYS:
        dt += timedelta(days=1)
    return dt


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


def infer_etf_freq(code: str, name: str, past_dates: list[str], all_dates: list[str]) -> str:
    """依實際除息日間隔中位數判定精準配息頻率（支援月配／雙月配／季配／半年配／年配）。"""
    if code.endswith(("L", "R")) or "正2" in name or "反1" in name:
        return "不配息"

    uniq = sorted(set(d for d in all_dates if d))
    if len(uniq) >= 2:
        dts = [datetime.strptime(d, "%Y-%m-%d") for d in uniq]
        gaps = sorted((dts[i] - dts[i - 1]).days for i in range(1, len(dts)) if (dts[i] - dts[i - 1]).days >= 12)
        if gaps:
            med_gap = gaps[len(gaps) // 2]
            if med_gap <= 42:
                return "月配"
            if med_gap <= 72:
                return "雙月配"
            if med_gap <= 125:
                return "季配"
            if med_gap <= 230:
                return "半年配"
            return "年配"

    cnt = len(set(past_dates))
    if cnt >= 9:
        return "月配"
    if cnt in (6, 7):
        return "雙月配"
    if 3 <= cnt <= 5:
        return "季配"
    if code in ETF_FREQ_HINT:
        return ETF_FREQ_HINT[code]
    if cnt == 2:
        return "半年配"
    if cnt == 1:
        return "年配"
    return "不配息/新掛牌"


def infer_etf_months(code: str, freq: str, observed_months: list[int]) -> list[int]:
    """推算精準除息月份陣列（1~12），優先使用真實除息月份並於週期明確時補齊全年月份。"""
    obs = sorted(set(m for m in observed_months if 1 <= m <= 12))
    if freq in ("不配息", "不配息/新掛牌"):
        return obs
    if freq == "月配":
        return list(range(1, 13))
    if not obs:
        return list(ETF_MONTHS_HINT.get(code, []))
    if freq == "雙月配":
        parities = set(m % 2 for m in obs)
        if len(parities) == 1:
            return [1, 3, 5, 7, 9, 11] if 1 in parities else [2, 4, 6, 8, 10, 12]
        return obs
    if freq == "季配":
        if len(obs) >= 4:
            return obs[:4]
        mods = set(m % 3 for m in obs)
        if len(mods) == 1:
            base = next(iter(mods)) or 3
            return sorted([base, base + 3, base + 6, base + 9])
        if code in ETF_MONTHS_HINT and len(ETF_MONTHS_HINT[code]) == 4:
            return list(ETF_MONTHS_HINT[code])
        return obs
    if freq == "半年配":
        if len(obs) >= 2:
            return obs[:2]
        if code in ETF_MONTHS_HINT and len(ETF_MONTHS_HINT[code]) == 2:
            return list(ETF_MONTHS_HINT[code])
        m0 = obs[0]
        m1 = ((m0 + 5) % 12) + 1
        return sorted([m0, m1])
    return obs


def safe_get_json(url: str, params: dict | None = None, *, retries: int = 3, timeout: int | None = None) -> Any:
    req_timeout = TIMEOUT if timeout is None else timeout
    for attempt in range(retries):
        try:
            resp = HTTP_SESSION.get(url, params=params, headers=HEADERS, timeout=req_timeout)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                wait_s = 1.5 * (attempt + 1)
                print(f"[WARN] GET {url} HTTP {resp.status_code} (attempt {attempt + 1}/{retries}); retrying in {wait_s:.1f}s")
                time.sleep(wait_s)
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            print(f"[WARN] GET {url} failed (attempt {attempt + 1}/{retries}): {exc}")
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    return None


def _record_div(
    raw_map: dict[str, dict[str, dict[str, Any]]],
    code: str,
    ex_date_raw: Any,
    div_val: float,
    trade_date_iso: str,
    pay_date_raw: Any = "",
    allow_zero_future: bool = False,
) -> bool:
    c = str(code or "").strip()
    if not c.startswith("00"):
        return False
    ex_iso = parse_tw_date_iso(ex_date_raw)
    if not ex_iso:
        return False
    is_future = ex_iso > trade_date_iso
    if div_val <= 0 and not (allow_zero_future and is_future):
        return False
    pay_iso = parse_tw_date_iso(pay_date_raw)
    bucket = raw_map.setdefault(c, {})
    prev = bucket.get(ex_iso)
    if prev is None:
        bucket[ex_iso] = {"exDate": ex_iso, "payDate": pay_iso, "div": round(max(div_val, 0.0), 4)}
        return True
    if div_val > 0 and prev["div"] <= 0:
        prev["div"] = round(div_val, 4)
    if pay_iso and not prev["payDate"]:
        prev["payDate"] = pay_iso
    return False


def fetch_etf_dividends_1y(trade_date_iso: str) -> dict[str, dict[str, dict[str, Any]]]:
    """四源合一抓取近一年上市＋上櫃 ETF 除息明細與官方預告（etfDiv + TWT49U + exDailyQ + TWT48U）。"""
    end_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")
    start_dt = end_dt - timedelta(days=375)
    future_dt = end_dt + timedelta(days=60)
    start_ymd = start_dt.strftime("%Y%m%d")
    end_ymd = end_dt.strftime("%Y%m%d")
    future_ymd = future_dt.strftime("%Y%m%d")

    raw_map: dict[str, dict[str, dict[str, Any]]] = {}

    # 1. 上市 ETF 專屬收益分配端點 (TWSE etfDiv — 含發放日與精準分配金額，先試 +60 天抓預告，若無資料自動退回交易日)
    res_etf = safe_get_json(
        "https://www.twse.com.tw/rwd/zh/ETF/etfDiv",
        params={"stkNo": "", "startDate": start_ymd, "endDate": future_ymd, "response": "json"},
    )
    if not (isinstance(res_etf, dict) and res_etf.get("stat") == "OK" and res_etf.get("data")):
        res_etf = safe_get_json(
            "https://www.twse.com.tw/rwd/zh/ETF/etfDiv",
            params={"stkNo": "", "startDate": start_ymd, "endDate": end_ymd, "response": "json"},
        )
    cnt_etfdiv = 0
    if isinstance(res_etf, dict) and res_etf.get("stat") == "OK" and res_etf.get("data"):
        fields = res_etf.get("fields", [])
        idx_code = next((i for i, f in enumerate(fields) if "代號" in f), 0)
        idx_date = next((i for i, f in enumerate(fields) if "除息" in f), 2)
        idx_pay = next((i for i, f in enumerate(fields) if "發放" in f), -1)
        idx_div = next((i for i, f in enumerate(fields) if "分配金額" in f or "金額" in f or "息值" in f), 5)
        for row in res_etf["data"]:
            if len(row) <= max(idx_code, idx_date, idx_div):
                continue
            pay_raw = row[idx_pay] if (0 <= idx_pay < len(row)) else ""
            if _record_div(raw_map, row[idx_code], row[idx_date], to_float(row[idx_div]), trade_date_iso, pay_raw, allow_zero_future=True):
                cnt_etfdiv += 1
    print(f"[INFO] TWSE etfDiv rows={cnt_etfdiv}, unique ETFs={len(raw_map)}")

    # 2. 上市除權息計算結果表 (TWSE TWT49U)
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
            if _record_div(raw_map, row[idx_code], row[idx_date], to_float(row[idx_div]), trade_date_iso):
                cnt_49 += 1
    print(f"[INFO] TWSE TWT49U new_rows={cnt_49}, total unique ETFs={len(raw_map)}")

    # 3. 上櫃除權息計算結果表 (TPEx exDailyQ — 涵蓋上櫃債券 ETF)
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
                if _record_div(raw_map, row[idx_code], row[idx_date], to_float(row[idx_div]), trade_date_iso):
                    cnt_tpex += 1
    print(f"[INFO] TPEx exDailyQ new_rows={cnt_tpex}, total unique ETFs={len(raw_map)}")

    # 4. 上市除權除息預告表 (TWSE TWT48U — 抓已公告即將除息日與金額/待公告)
    res_48 = safe_get_json(
        "https://www.twse.com.tw/rwd/zh/exRight/TWT48U",
        params={"response": "json"},
    )
    cnt_48 = 0
    if isinstance(res_48, dict) and str(res_48.get("stat", "")).upper() == "OK" and res_48.get("data"):
        fields = res_48.get("fields", [])
        idx_date = next((i for i, f in enumerate(fields) if "日期" in f), 0)
        idx_code = next((i for i, f in enumerate(fields) if "代號" in f), 1)
        idx_div = next((i for i, f in enumerate(fields) if "現金股利" in f or "股利" in f or "息" in f and i >= 4), 7)
        for row in res_48["data"]:
            if len(row) <= max(idx_code, idx_date, idx_div):
                continue
            ex_iso = parse_tw_date_iso(row[idx_date])
            if not ex_iso:
                continue
            val = to_float(row[idx_div])
            if ex_iso > trade_date_iso or val > 0:
                if _record_div(raw_map, row[idx_code], ex_iso, val, trade_date_iso, allow_zero_future=True):
                    cnt_48 += 1
    print(f"[INFO] TWSE TWT48U upcoming ETF rows={cnt_48}, unique ETFs={len(raw_map)}")

    # 5. 上櫃除權除息預告表 (TPEx OpenAPI tpex_exright_prepost — 補齊上櫃債券 ETF 預告)
    res_tpex_pre = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost")
    cnt_tpex_pre = 0
    if isinstance(res_tpex_pre, list):
        for r in res_tpex_pre:
            if not isinstance(r, dict):
                continue
            code = str(r.get("SecuritiesCompanyCode") or r.get("Code") or r.get("證券代號") or "").strip()
            if not code.startswith("00"):
                continue
            ex_raw = (
                r.get("ExRrightsExDividendDate")
                or r.get("ExRightsExDividendDate")
                or r.get("ExdividendDate")
                or r.get("ExDate")
                or r.get("Date")
                or r.get("除權除息日期")
                or ""
            )
            div_raw = r.get("CashDividend") or r.get("Dividend") or r.get("現金股利") or 0
            ex_iso = parse_tw_date_iso(ex_raw)
            if ex_iso and (ex_iso > trade_date_iso or to_float(div_raw) > 0):
                if _record_div(raw_map, code, ex_iso, to_float(div_raw), trade_date_iso, allow_zero_future=True):
                    cnt_tpex_pre += 1
    print(f"[INFO] TPEx prepost ETF rows={cnt_tpex_pre}, final unique ETFs={len(raw_map)}")
    return raw_map


def build_etf_dividend_fields(
    code: str,
    name: str,
    close: float,
    fallback_yield: float,
    trade_date_iso: str,
    raw_by_date: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """計算單檔 ETF 精準配息頻率、月份、單次配息、近一年明細與下次除息／最後買進日。"""
    trade_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")
    cutoff_iso = (trade_dt - timedelta(days=370)).strftime("%Y-%m-%d")

    records = list(raw_by_date.values())
    past = sorted([r for r in records if r["exDate"] <= trade_date_iso and r["div"] > 0], key=lambda x: x["exDate"], reverse=True)
    upcoming = sorted([r for r in records if r["exDate"] > trade_date_iso], key=lambda x: x["exDate"])

    past_dates = [r["exDate"] for r in past]
    all_dates = past_dates + [r["exDate"] for r in upcoming[:2]]
    freq = infer_etf_freq(code, name, past_dates, all_dates)
    expected_times = FREQ_EXPECTED_TIMES.get(freq, 0)

    # 近一年實配（上限為該頻率全年次數，避免週年重疊重複多算 1 次）
    past_1y = [r for r in past if r["exDate"] >= cutoff_iso]
    if expected_times > 0 and len(past_1y) > expected_times:
        past_1y = past_1y[:expected_times]

    div_count = len(past_1y)
    div_sum = round(sum(r["div"] for r in past_1y), 4)
    last_div = round(past[0]["div"], 4) if past else 0.0
    avg_div = round(div_sum / div_count, 4) if div_count > 0 else 0.0
    last_ex = past[0]["exDate"] if past else ""
    last_pay = past[0]["payDate"] if past else ""

    obs_months = [int(r["exDate"][5:7]) for r in past_1y] + [int(r["exDate"][5:7]) for r in upcoming[:2]]
    div_months = infer_etf_months(code, freq, obs_months)

    typical_day = 0
    if past:
        days_sorted = sorted(int(r["exDate"][8:10]) for r in past[:6])
        typical_day = days_sorted[len(days_sorted) // 2]

    # 下次除息日與最後買進日（優先用官方預告；否則依歷史除息月份與常見日期推估）
    next_ex = ""
    next_lb = ""
    next_div = 0.0
    next_pay = ""
    next_confirmed = False
    if upcoming:
        u = upcoming[0]
        next_ex = u["exDate"]
        next_lb = prev_weekday_iso(next_ex)
        next_div = round(u["div"], 4)
        next_pay = u.get("payDate", "")
        next_confirmed = True
    elif div_months:
        est_day = min(max(typical_day or 18, 1), 28)
        paid_ym = {(int(r["exDate"][:4]), int(r["exDate"][5:7])) for r in past[:4]}
        for offset in range(0, 14):
            total_m = (trade_dt.year * 12 + (trade_dt.month - 1)) + offset
            y, m = divmod(total_m, 12)
            m += 1
            if m not in div_months:
                continue
            if (y, m) in paid_ym:
                continue
            cand = next_weekday_dt(datetime(y, m, est_day))
            if cand > trade_dt:
                next_ex = cand.strftime("%Y-%m-%d")
                next_lb = prev_weekday_iso(next_ex)
                break

    trailing_yield = round((div_sum / close) * 100, 2) if (div_sum > 0 and close > 0) else round(fallback_yield, 2)
    ref_div = next_div if next_div > 0 else last_div
    est_yield = round((ref_div * expected_times / close) * 100, 2) if (ref_div > 0 and expected_times > 0 and close > 0) else trailing_yield

    history_compact = [
        {
            "ex": r["exDate"],
            "lb": prev_weekday_iso(r["exDate"]),
            "pay": r.get("payDate", ""),
            "d": round(r["div"], 4),
        }
        for r in past[:12]
    ]

    return {
        "yield": trailing_yield,
        "etfEstYield": est_yield,
        "etfCategory": classify_etf(code, name),
        "etfFreq": freq,
        "etfDivTimes": expected_times,
        "etfDivMonths": div_months,
        "etfTypicalDay": typical_day,
        "etfDivCount1Y": div_count,
        "etfDivSum1Y": div_sum,
        "etfLastDiv": last_div,
        "etfAvgDiv": avg_div,
        "etfLastExDate": last_ex,
        "etfLastPayDate": last_pay,
        "etfNextExDate": next_ex,
        "etfNextLastBuy": next_lb,
        "etfNextDiv": next_div,
        "etfNextPayDate": next_pay,
        "etfNextConfirmed": next_confirmed,
        "etfDivHistory": history_compact,
    }


def fetch_etf_nav_premium() -> dict[str, dict[str, float | None]]:
    """抓取 TWSE MIS 免費公開的 ETF 預估淨值與折溢價率。"""
    nav_map: dict[str, dict[str, float | None]] = {}
    for attempt in range(2):
        try:
            resp = HTTP_SESSION.get("https://mis.twse.com.tw/stock/data/all_etf.txt", headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code == 200:
                data = resp.json()
                for group in data.get("a1", []):
                    for item in group.get("msgArray", []):
                        code = str(item.get("a", "")).strip()
                        nav = to_float(item.get("f"))  # 預估淨值
                        prem_opt = to_float_opt(item.get("g"))  # 折溢價幅度(%)
                        price = to_float(item.get("e"))
                        if code and nav > 0:
                            if prem_opt is not None:
                                prem: float | None = round(prem_opt, 2)
                            elif price > 0:
                                prem = round(((price - nav) / nav) * 100.0, 2)
                            else:
                                prem = None
                            nav_map[code] = {"nav": round(nav, 2), "premium": prem}
                break
        except Exception as exc:
            print(f"[WARN] ETF NAV fetch failed (attempt {attempt + 1}/2): {exc}")
            if attempt == 0:
                time.sleep(1.5)
    print(f"[INFO] TWSE MIS ETF NAV/Premium loaded: {len(nav_map)} ETFs")
    return nav_map


def safe_get_dj_html(path_and_query: str) -> tuple[str, str, str, str]:
    for mirror in DJ_MIRRORS:
        url = f"{mirror}{path_and_query}"
        try:
            resp = HTTP_SESSION.get(url, headers=HEADERS, timeout=TIMEOUT)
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
    date_counts: dict[str, int] = {}

    for display_name, hq, verified_code, role in VIP_BROKERS_CONFIG:
        b_code = encode_dj_b(verified_code) if verified_code else hq
        mirror, page_html, b_date, unit = safe_get_dj_html(f"/z/zg/zgb/zgb0.djhtm?a={hq}&b={b_code}&c=E&d=1")
        time.sleep(0.35)
        b_iso = roc_to_iso(b_date) if b_date else ""
        buy_list, sell_list = parse_dj_zgb_rows(page_html) if page_html else ([], [])
        page_url = f"https://fubon-ebrokerdj.fbs.com.tw/z/zg/zgb/zgb0.djhtm?a={hq}&b={b_code}&c=E&d=1"

        if b_iso and (buy_list or sell_list):
            date_counts[b_iso] = date_counts.get(b_iso, 0) + 1

        branches_out.append({
            "name": display_name, "role": role, "hq": hq, "b": b_code,
            "sourceMirror": mirror or "",
            "unit": unit or "張數", "dataDate": b_date, "dataDateIso": b_iso,
            "status": "pending", "url": page_url,
            "buyCount": len(buy_list), "sellCount": len(sell_list),
            "buy": buy_list, "sell": sell_list,
        })

    if date_counts:
        broker_trade_date = max(date_counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
    else:
        broker_trade_date = trade_date

    aligned_cnt = 0
    mismatched_cnt = 0
    empty_cnt = 0
    for br in branches_out:
        has_rows = bool(br["buy"] or br["sell"])
        if not has_rows:
            br["status"] = "empty"
            empty_cnt += 1
            continue
        if br["dataDateIso"] and br["dataDateIso"] != broker_trade_date:
            br["status"] = "date_mismatch"
            mismatched_cnt += 1
            print(f"[WARN] VIP broker {br['name']} date mismatch ({br['dataDateIso']} != {broker_trade_date}); excluded from consensus.")
            continue
        br["status"] = "ok"
        aligned_cnt += 1
        for it in br["buy"]:
            rec = stock_vip_map.setdefault(it["code"], {"buy": [], "sell": [], "netLots": 0})
            rec["buy"].append({"name": br["name"], "role": br["role"], "net": it["net"]})
            rec["netLots"] += it["net"]
        for it in br["sell"]:
            rec = stock_vip_map.setdefault(it["code"], {"buy": [], "sell": [], "netLots": 0})
            rec["sell"].append({"name": br["name"], "role": br["role"], "net": it["net"]})
            rec["netLots"] += it["net"]

    for rec in stock_vip_map.values():
        rec["buy"].sort(key=lambda x: x["net"], reverse=True)
        rec["sell"].sort(key=lambda x: x["net"])

    return {
        "trade_date": broker_trade_date,
        "market_trade_date": trade_date,
        "date_aligned_with_market": (broker_trade_date == trade_date),
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "unit": "張", "is_demo": False,
        "quality": {
            "total_branches": len(branches_out),
            "aligned_branches": aligned_cnt,
            "mismatched_branches": mismatched_cnt,
            "empty_branches": empty_cnt,
            "dates_seen": date_counts,
        },
        "branches": branches_out,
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
    """抓取 TWSE 嚴格同日三大法人買賣超 (T86)；尚未公布時回傳空 dict，絕不混入前一日籌碼。"""
    ymd = trade_date_iso.replace("-", "")
    res = safe_get_json(
        "https://www.twse.com.tw/rwd/zh/fund/T86",
        params={"response": "json", "date": ymd, "selectType": "ALLBUT0999"},
    )
    if not (isinstance(res, dict) and res.get("stat") == "OK" and res.get("data")):
        print(f"[INFO] TWSE T86 ({ymd}) not published yet; skipping stale fallback.")
        return {}
    payload = res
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


LAST_TWSE_MARGIN_SUMMARY: dict[str, Any] = {}


def _parse_twse_margin_summary(payload: dict[str, Any], ymd: str = "") -> dict[str, Any]:
    tables = payload.get("tables") or []
    summary_tb = next((tb for tb in tables if tb.get("data") and any("融資金額" in str(r[0]) for r in tb.get("data", []) if r)), None)
    if not summary_tb:
        return {}
    out: dict[str, Any] = {}
    if ymd and len(ymd) == 8:
        out["date"] = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
    elif payload.get("date") and len(str(payload["date"])) == 8:
        d = str(payload["date"])
        out["date"] = f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    for row in summary_tb.get("data", []):
        if len(row) < 6:
            continue
        lbl = str(row[0]).strip()
        prev_v = to_float(row[4])
        today_v = to_float(row[5])
        if "融資金額" in lbl:
            # 單位：仟元 -> 除以 100,000 得「億元」
            out["marginBalYi"] = round(today_v / 100000.0, 2)
            out["marginChgYi"] = round((today_v - prev_v) / 100000.0, 2)
        elif lbl.startswith("融資("):
            out["marginLots"] = int(round(today_v))
            out["marginLotsChg"] = int(round(today_v - prev_v))
        elif lbl.startswith("融券("):
            out["shortLots"] = int(round(today_v))
            out["shortLotsChg"] = int(round(today_v - prev_v))
    return out


def fetch_twse_margin(trade_date_iso: str) -> dict[str, dict[str, int]]:
    """抓取 TWSE 嚴格同日融資融券 (MI_MARGN)；尚未公布時回傳空 dict，絕不混入前一日餘額。"""
    global LAST_TWSE_MARGIN_SUMMARY
    ymd = trade_date_iso.replace("-", "")
    res = safe_get_json(
        "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN",
        params={"response": "json", "date": ymd, "selectType": "ALL"},
    )
    if not (isinstance(res, dict) and res.get("stat") == "OK" and res.get("tables")):
        print(f"[INFO] TWSE MI_MARGN ({ymd}) not published yet; skipping stale fallback.")
        return {}
    payload = res
    parsed_sum = _parse_twse_margin_summary(res, ymd)
    if parsed_sum.get("marginBalYi"):
        LAST_TWSE_MARGIN_SUMMARY = parsed_sum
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


def fetch_tpex_margin(trade_date_iso: str = "") -> dict[str, dict[str, int]]:
    rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_margin_balance") or []
    result: dict[str, dict[str, int]] = {}
    seen_dates: set[str] = set()
    for r in rows:
        if not isinstance(r, dict):
            continue
        row_date = parse_tw_date_iso(r.get("Date", ""))
        if row_date:
            seen_dates.add(row_date)
        if trade_date_iso and row_date != trade_date_iso:
            continue
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        if not code:
            continue
        m_prev = to_float(
            r.get("MarginPurchaseBalancePreviousDay")
            or r.get("MarginPurchaseBalanceOfPreviousDay")
            or r.get("PrevMarginBalance")
        )
        m_today = to_float(
            r.get("MarginPurchaseBalance")
            or r.get("MarginPurchaseBalanceOfTheDay")
            or r.get("MarginBalance")
        )
        s_prev = to_float(
            r.get("ShortSaleBalancePreviousDay")
            or r.get("ShortSaleBalanceOfPreviousDay")
            or r.get("PrevShortBalance")
        )
        s_today = to_float(
            r.get("ShortSaleBalance")
            or r.get("ShortSaleBalanceOfTheDay")
            or r.get("ShortBalance")
        )
        result[code] = {
            "marginBalance": int(round(m_today)),
            "marginChg": int(round(m_today - m_prev)),
            "shortBalance": int(round(s_today)),
            "shortChg": int(round(s_today - s_prev)),
        }
    if rows and not result and trade_date_iso:
        print(f"[WARN] TPEx margin date mismatch (want {trade_date_iso}, got {sorted(seen_dates) or 'unknown'}); skipped stale rows.")
    return result


def _parse_tpex_3insti_rows(inst_rows: list[Any], target_date_iso: str = "") -> dict[str, dict[str, int]]:
    """解析櫃買中心三大法人 OpenAPI（相容官方 Difference 鍵名與空白拼字差異），並嚴格對齊當日交易日。"""
    inst_map: dict[str, dict[str, int]] = {}
    seen_dates: set[str] = set()
    for r in inst_rows:
        if not isinstance(r, dict):
            continue
        row_date = parse_tw_date_iso(r.get("Date", ""))
        if row_date:
            seen_dates.add(row_date)
        if target_date_iso and row_date != target_date_iso:
            continue
        code = str(r.get("SecuritiesCompanyCode", "")).strip()
        if not code:
            continue
        norm = {re.sub(r"\s+", "", str(k)).lower(): v for k, v in r.items()}

        # 外資及陸資合計（優先取官方總計鍵，避免與不含外資自營商子項重複加總）
        f_total_raw = norm.get("foreigninvestorsincludemainlandareainvestors-difference")
        if f_total_raw is not None:
            f_net = to_float(f_total_raw)
        else:
            f_excl = norm.get("foreigninvestorsincludemainlandareainvestors(foreigndealersexcluded)-difference")
            f_dlr = norm.get("foreigndealers-difference")
            if f_excl is not None or f_dlr is not None:
                f_net = to_float(f_excl) + to_float(f_dlr)
            else:
                f_net = sum(to_float(v) for nk, v in norm.items() if "foreigninvestors" in nk and "net" in nk)

        # 投信
        t_raw = norm.get("securitiesinvestmenttrustcompanies-difference")
        if t_raw is not None:
            t_net = to_float(t_raw)
        else:
            t_net = sum(to_float(v) for nk, v in norm.items() if "securitiesinvestmenttrustcompanies" in nk and "net" in nk)

        # 自營商合計
        d_raw = norm.get("dealers-difference")
        if d_raw is not None:
            d_net = to_float(d_raw)
        else:
            d_net = sum(to_float(v) for nk, v in norm.items() if "dealers" in nk and "net" in nk and "total" in nk)

        # 三大法人合計
        tot_raw = norm.get("totaldifference")
        if tot_raw is not None:
            tot = to_float(tot_raw)
        else:
            tot = next(
                (to_float(v) for nk, v in norm.items() if "total" in nk and "net" in nk and "insti" in nk),
                f_net + t_net + d_net,
            )

        inst_map[code] = {
            "foreign": int(round(f_net / 1000.0)),
            "trust": int(round(t_net / 1000.0)),
            "dealer": int(round(d_net / 1000.0)),
            "instTotal": int(round(tot / 1000.0)),
        }
    if inst_rows and not inst_map and target_date_iso:
        print(f"[WARN] TPEx 3-insti date mismatch (want {target_date_iso}, got {sorted(seen_dates) or 'unknown'}); skipped stale rows.")
    return inst_map


def _fetch_twse_mi_index_latest() -> tuple[str, list[dict[str, Any]]]:
    """Primary TWSE close source: RWD MI_INDEX (updates ~14:15 TW; avoids stale OpenAPI STOCK_DAY_ALL cache)."""
    now_tw = datetime.now(TZ_TW)
    for offset in range(14):
        dt = now_tw - timedelta(days=offset)
        if dt.weekday() >= 5 or dt.strftime("%Y-%m-%d") in TW_MARKET_HOLIDAYS:
            continue
        ymd = dt.strftime("%Y%m%d")
        res = safe_get_json(
            "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
            params={"response": "json", "date": ymd, "type": "ALLBUT0999"},
        )
        if not isinstance(res, dict) or res.get("stat") != "OK":
            continue
        tb = next(
            (
                t for t in (res.get("tables") or [])
                if t.get("data") and len(t.get("data")) > 500 and len(t.get("fields") or []) >= 11
                and "證券代號" in str((t.get("fields") or [""])[0])
            ),
            None,
        )
        if not tb:
            continue
        iso = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
        rows: list[dict[str, Any]] = []
        for r in tb["data"]:
            if len(r) < 11:
                continue
            code = str(r[0]).strip()
            name = str(r[1]).strip()
            sign_raw = str(r[9])
            diff = to_float(r[10])
            if "-" in sign_raw and "+" not in sign_raw:
                chg = -abs(diff)
            elif "+" in sign_raw:
                chg = abs(diff)
            else:
                chg = 0.0
            close_v = to_float(r[8])
            open_v = to_float(r[5]) or close_v
            high_v = to_float(r[6]) or close_v
            low_v = to_float(r[7]) or close_v
            rows.append({
                "Date": ymd,
                "Code": code,
                "Name": name,
                "TradeVolume": r[2],
                "TradeValue": r[4],
                "OpeningPrice": open_v,
                "HighestPrice": high_v,
                "LowestPrice": low_v,
                "ClosingPrice": close_v,
                "Change": chg,
            })
        if rows:
            print(f"[INFO] TWSE MI_INDEX loaded: {iso} ({len(rows)} rows)")
            return iso, rows
    return "", []


def fetch_twse_stocks(ind_map: dict[str, str]) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    mi_date, mi_rows = _fetch_twse_mi_index_latest()
    oa_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL") or []
    oa_date = roc_to_iso(oa_rows[0].get("Date", "")) if oa_rows else ""

    if mi_rows and (not oa_date or mi_date >= oa_date):
        trade_date, day_rows = mi_date, mi_rows
        if oa_date and mi_date > oa_date:
            print(f"[INFO] Preferring fresher TWSE MI_INDEX ({mi_date}) over stale OpenAPI STOCK_DAY_ALL ({oa_date}).")
    elif oa_rows:
        trade_date, day_rows = oa_date or datetime.now(TZ_TW).strftime("%Y-%m-%d"), oa_rows
        print(f"[INFO] TWSE OpenAPI STOCK_DAY_ALL loaded: {trade_date} ({len(day_rows)} rows)")
    else:
        trade_date, day_rows = datetime.now(TZ_TW).strftime("%Y-%m-%d"), []

    val_rows = safe_get_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL") or []
    val_map = {
        str(r.get("Code", "")).strip(): {"pe": to_float(r.get("PEratio")), "yield": to_float(r.get("DividendYield")), "pb": to_float(r.get("PBratio"))}
        for r in val_rows if r.get("Code")
    }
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
            "instAvailable": bool(inst_map), "marginAvailable": bool(margin_map),
            **inst, **mgn,
        })
    twse_meta = {
        "trade_date": trade_date,
        "quote_source": "MI_INDEX" if (mi_rows and (not oa_date or mi_date >= oa_date)) else ("STOCK_DAY_ALL" if oa_rows else "none"),
        "quotes_count": len(stocks),
        "val_count": len(val_map),
        "inst_count": len(inst_map),
        "margin_count": len(margin_map),
    }
    return trade_date, stocks, twse_meta


def _fetch_tpex_rwd_fallback(target_date_iso: str = "") -> tuple[str, list[dict[str, Any]]]:
    """TPEx 備援行情：當 OpenAPI 暫時異常或回傳不足時，自動切換櫃買 RWD 收盤表。"""
    base_dt = datetime.strptime(target_date_iso, "%Y-%m-%d") if re.match(r"^\d{4}-\d{2}-\d{2}$", target_date_iso) else datetime.now(TZ_TW)
    for offset in range(10):
        dt = base_dt - timedelta(days=offset)
        if dt.weekday() >= 5 or dt.strftime("%Y-%m-%d") in TW_MARKET_HOLIDAYS:
            continue
        ad_slash = dt.strftime("%Y/%m/%d")
        res = safe_get_json(
            "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc",
            params={"date": ad_slash, "type": "EW", "response": "json"},
            retries=2,
        )
        if not isinstance(res, dict):
            continue
        tables = res.get("tables") or []
        if not (tables and tables[0].get("data") and len(tables[0]["data"]) >= 200):
            continue
        fields = tables[0].get("fields") or []
        rows_raw = tables[0]["data"]
        i_code = next((i for i, f in enumerate(fields) if "代號" in f), 0)
        i_name = next((i for i, f in enumerate(fields) if "名稱" in f), 1)
        i_close = next((i for i, f in enumerate(fields) if "收盤" in f), 2)
        i_diff = next((i for i, f in enumerate(fields) if "漲跌" in f), 3)
        i_open = next((i for i, f in enumerate(fields) if "開盤" in f), 4)
        i_high = next((i for i, f in enumerate(fields) if "最高" in f), 5)
        i_low = next((i for i, f in enumerate(fields) if "最低" in f), 6)
        i_vol = next((i for i, f in enumerate(fields) if "成交股數" in f), 7)
        i_val = next((i for i, f in enumerate(fields) if "成交金額" in f), 8)
        iso = dt.strftime("%Y-%m-%d")
        out_rows: list[dict[str, Any]] = []
        for r in rows_raw:
            if len(r) <= max(i_code, i_close, i_vol):
                continue
            diff_raw = html.unescape(re.sub(r"<[^>]+>", "", str(r[i_diff]))).strip()
            is_neg = bool(re.search(r"[-－▼▽]", diff_raw))
            chg = -abs(to_float(diff_raw)) if is_neg else abs(to_float(diff_raw))
            out_rows.append({
                "Date": dt.strftime("%Y%m%d"),
                "SecuritiesCompanyCode": str(r[i_code]).strip(),
                "CompanyName": str(r[i_name]).strip(),
                "Close": r[i_close],
                "Change": chg,
                "Open": r[i_open],
                "High": r[i_high],
                "Low": r[i_low],
                "TradingShares": r[i_vol],
                "TransactionAmount": r[i_val] if len(r) > i_val else 0,
            })
        if len(out_rows) >= 200:
            print(f"[INFO] TPEx RWD fallback loaded: {iso} ({len(out_rows)} rows)")
            return iso, out_rows
    return "", []


def fetch_tpex_stocks(ind_map: dict[str, str], ref_trade_date: str = "") -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    day_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes") or []
    tpex_date = ""
    for r in day_rows[:10]:
        if isinstance(r, dict) and r.get("Date"):
            tpex_date = parse_tw_date_iso(r.get("Date", ""))
            if tpex_date:
                break
    if len(day_rows) < 200 or (ref_trade_date and tpex_date and tpex_date < ref_trade_date):
        reason = f"insufficient ({len(day_rows)} rows)" if len(day_rows) < 200 else f"stale ({tpex_date} < {ref_trade_date})"
        print(f"[WARN] TPEx OpenAPI quotes {reason}; attempting RWD fallback...")
        fb_date, fb_rows = _fetch_tpex_rwd_fallback(ref_trade_date)
        if fb_rows and (len(day_rows) < 200 or (fb_date and (not tpex_date or fb_date > tpex_date))):
            tpex_date, day_rows = fb_date, fb_rows
    target_tpex_date = ref_trade_date or tpex_date
    val_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis") or []
    inst_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading") or []
    margin_map = fetch_tpex_margin(target_tpex_date)

    val_map = {
        str(r.get("SecuritiesCompanyCode", "")).strip(): {"pe": to_float(r.get("PriceEarningRatio")), "yield": to_float(r.get("YieldRatio")), "pb": to_float(r.get("PriceBookRatio"))}
        for r in val_rows if r.get("SecuritiesCompanyCode")
    }
    inst_map = _parse_tpex_3insti_rows(inst_rows, target_tpex_date)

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
            "instAvailable": bool(inst_map), "marginAvailable": bool(margin_map),
            **inst, **mgn,
        })
    tpex_meta = {
        "trade_date": tpex_date,
        "quotes_count": len(stocks),
        "val_count": len(val_map),
        "inst_count": len(inst_map),
        "margin_count": len(margin_map),
    }
    return tpex_date, stocks, tpex_meta


MAX_HISTORY_DAYS = 90
MAX_CHIPS_DAYS = 20
MAX_TDCC_WEEKS = 8
BACKTEST_MIN_LOTS = 500


def fetch_monthly_revenue() -> dict[str, dict[str, Any]]:
    """抓取 TWSE (t187ap05_L) 與 TPEx (mopsfin_t187ap05_O) 官方免費最新一期月營收 YoY / MoM。"""
    rev_map: dict[str, dict[str, Any]] = {}
    endpoints = [
        ("TWSE", "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"),
        ("TPEx", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"),
    ]
    for label, url in endpoints:
        rows = safe_get_json(url)
        if not isinstance(rows, list):
            continue
        cnt = 0
        for r in rows:
            if not isinstance(r, dict):
                continue
            code = str(r.get("公司代號") or r.get("SecuritiesCompanyCode") or "").strip()
            if not code or not is_valid_symbol(code):
                continue
            ym_raw = re.sub(r"\D", "", str(r.get("資料年月") or ""))
            ym_fmt = ""
            if len(ym_raw) == 5:
                ym_fmt = f"{int(ym_raw[:3]) + 1911:04d}-{ym_raw[3:5]}"
            elif len(ym_raw) == 6:
                ym_fmt = f"{ym_raw[:4]}-{ym_raw[4:6]}"
            mom = to_float(r.get("營業收入-上月比較增減(%)"))
            yoy = to_float(r.get("營業收入-去年同月增減(%)"))
            cum_yoy = to_float(r.get("累計營業收入-前期比較增減(%)"))
            rev_k = to_float(r.get("營業收入-當月營收"))
            rev_map[code] = {
                "revYm": ym_fmt,
                "revYi": round(rev_k / 1e5, 2),  # 仟元 -> 億元
                "revMom": round(mom, 2),
                "revYoy": round(yoy, 2),
                "revCumYoy": round(cum_yoy, 2),
            }
            cnt += 1
        print(f"[INFO] {label} monthly revenue loaded: {cnt} stocks")
    return rev_map


def fetch_twse_day_trade(trade_date_iso: str) -> dict[str, dict[str, Any]]:
    """抓取 TWSE 嚴格同日當日沖銷交易統計 (TWTB4U)；尚未公布時回傳空 dict（前端顯示 N/A），絕不拿前一日當沖張數除以今日成交量。"""
    used_ymd = trade_date_iso.replace("-", "")
    res = safe_get_json(
        "https://www.twse.com.tw/exchangeReport/TWTB4U",
        params={"response": "json", "date": used_ymd, "selectType": "All"},
    )
    payload = None
    if isinstance(res, dict) and str(res.get("stat", "")).upper() == "OK":
        tables = res.get("tables") or []
        if (tables and any(tb.get("data") for tb in tables)) or res.get("data"):
            payload = res
    if not payload:
        print(f"[INFO] TWSE TWTB4U day-trade ({used_ymd}) not published yet; skipping stale fallback.")
        return {}

    tables = payload.get("tables") or []
    if tables:
        target = max(tables, key=lambda tb: len(tb.get("data") or []))
        fields = target.get("fields") or []
        data_rows = target.get("data") or []
    else:
        fields = payload.get("fields") or []
        data_rows = payload.get("data") or []

    idx_code = next((i for i, f in enumerate(fields) if "代號" in f), 0)
    idx_shares = next((i for i, f in enumerate(fields) if "成交股數" in f), 3)
    dt_map: dict[str, dict[str, Any]] = {}
    for row in data_rows:
        if len(row) <= max(idx_code, idx_shares):
            continue
        code = str(row[idx_code]).strip()
        if not is_valid_symbol(code):
            continue
        shares = to_float(row[idx_shares])
        if shares > 0:
            dt_map[code] = {"dayTradeLots": int(round(shares / 1000.0)), "dayTradeDate": used_ymd}
    print(f"[INFO] TWSE TWTB4U day-trade ({used_ymd}) loaded: {len(dt_map)} symbols")
    return dt_map


def fetch_tpex_day_trade(trade_date_iso: str) -> dict[str, dict[str, Any]]:
    """抓取櫃買中心 (TPEx) 嚴格同日個股現股當沖統計（POST /www/zh-tw/intraday/stat, type=Daily）。
    實測單位為「股」（與上市 TWTB4U 同口徑），除 1000 轉「張」；日期不符或未公布時回傳空 dict（前端顯示 N/A）。
    """
    if not trade_date_iso or len(trade_date_iso) < 10:
        return {}
    used_ymd = trade_date_iso.replace("-", "")
    roc_parts = trade_date_iso.split("-")
    date_slash = f"{roc_parts[0]}/{roc_parts[1]}/{roc_parts[2]}"
    try:
        r = HTTP_SESSION.post(
            "https://www.tpex.org.tw/www/zh-tw/intraday/stat",
            data={"type": "Daily", "date": date_slash, "id": "", "response": "json"},
            headers={
                **HEADERS,
                "Referer": "https://www.tpex.org.tw/zh-tw/mainboard/trading/day-trading/statistics/day.html",
            },
            timeout=22,
        )
        r.raise_for_status()
        res = r.json()
    except Exception as exc:
        print(f"[WARN] TPEx intraday/stat day-trade ({used_ymd}) fetch failed: {exc}")
        return {}

    if not isinstance(res, dict) or str(res.get("stat", "")).lower() != "ok":
        print(f"[INFO] TPEx intraday/stat day-trade ({used_ymd}) not ready (stat={res.get('stat') if isinstance(res, dict) else 'invalid'}).")
        return {}

    resp_iso = parse_tw_date_iso(res.get("date", ""))
    if resp_iso != trade_date_iso:
        print(f"[WARN] TPEx intraday/stat date mismatch (want {trade_date_iso}, got {resp_iso or res.get('date')}); skipped.")
        return {}

    tables = res.get("tables") or []
    target = None
    for tb in tables:
        flds = tb.get("fields") or []
        if any("代號" in str(f) for f in flds) and any("成交股數" in str(f) for f in flds):
            target = tb
            break
    if target is None and len(tables) >= 2:
        target = tables[1]
    if not target or not target.get("data"):
        print(f"[INFO] TPEx intraday/stat day-trade ({used_ymd}) has no per-stock rows yet.")
        return {}

    tb_iso = parse_tw_date_iso(target.get("date", ""))
    if tb_iso and tb_iso != trade_date_iso:
        print(f"[WARN] TPEx intraday/stat table date mismatch (want {trade_date_iso}, got {tb_iso}); skipped.")
        return {}

    fields = [str(f) for f in (target.get("fields") or [])]
    idx_code = next((i for i, f in enumerate(fields) if "代號" in f), 0)
    idx_shares = next((i for i, f in enumerate(fields) if "成交股數" in f), 3)

    dt_map: dict[str, dict[str, Any]] = {}
    for row in target.get("data") or []:
        if len(row) <= max(idx_code, idx_shares):
            continue
        code = str(row[idx_code]).strip()
        if not is_valid_symbol(code):
            continue
        shares = to_float(row[idx_shares])
        if shares > 0:
            dt_map[code] = {"dayTradeLots": int(round(shares / 1000.0)), "dayTradeDate": used_ymd}
    print(f"[INFO] TPEx intraday/stat day-trade ({used_ymd}) loaded: {len(dt_map)} symbols")
    return dt_map


def should_fetch_sbl(
    trade_date_iso: str,
    now_tw: datetime | None = None,
    force_full: bool = False,
) -> bool:
    """借券賣出餘額時間閘門：官方於每日 ~20:30 首次公布。
    僅於「隔日／歷史補跑 (trade_date < today_tw)」、「台灣時間 >= 20:00」或「手動 full 模式」時抓取；
    14:30 / 16:30 / 18:00 盤中／盤後早班自動跳過，避免無效請求與前日混算。
    """
    if force_full:
        return True
    now = now_tw if now_tw is not None else datetime.now(TZ_TW)
    today_tw = now.strftime("%Y-%m-%d")
    if trade_date_iso and trade_date_iso < today_tw:
        return True
    return now.hour >= 20


def _parse_sbl_table_rows(
    fields: list[str],
    data_rows: list[list[Any]],
    used_ymd: str,
) -> dict[str, dict[str, Any]]:
    """解析上市 TWT93U / 上櫃 margin/sbl 共用 15 欄借券賣出明細表（所有原始數值皆為「股」，精準計算後除 1000 轉「張」）。"""
    flds = [str(f).strip() for f in fields]
    idx_code = next((i for i, f in enumerate(flds) if "代號" in f), 0)
    # 欄位 2–7 為融券、欄位 8–12 為借券賣出；以「當日賣出」為唯一錨點避免前日餘額/當日餘額同名衝突
    idx_sell = next((i for i, f in enumerate(flds) if "當日賣出" in f), 9)
    idx_prev = idx_sell - 1 if idx_sell > 0 else 8
    idx_ret = next((i for i, f in enumerate(flds) if i > idx_sell and "還券" in f), idx_sell + 1)
    idx_bal = next(
        (i for i, f in enumerate(flds) if i > idx_sell and ("當日餘額" in f or "今日餘額" in f)),
        idx_sell + 3,
    )
    need_len = max(idx_code, idx_prev, idx_sell, idx_ret, idx_bal) + 1

    out: dict[str, dict[str, Any]] = {}
    for row in data_rows:
        if len(row) < need_len:
            continue
        code = str(row[idx_code]).strip()
        if not is_valid_symbol(code):
            continue
        prev_sh = to_float(row[idx_prev])
        sell_sh = to_float(row[idx_sell])
        ret_sh = to_float(row[idx_ret])
        bal_sh = to_float(row[idx_bal])
        # 以股數計算「當日餘額 - 前日餘額」（含當日調整）再換算為張，避免先捨入造成差額漂移
        out[code] = {
            "sblBalance": int(round(bal_sh / 1000.0)),
            "sblChg": int(round((bal_sh - prev_sh) / 1000.0)),
            "sblSell": int(round(sell_sh / 1000.0)),
            "sblReturn": int(round(ret_sh / 1000.0)),
            "sblDate": used_ymd,
        }
    return out


def fetch_twse_sbl(trade_date_iso: str) -> dict[str, dict[str, Any]]:
    """抓取證交所 (TWSE) 嚴格同日借券賣出餘額表 (TWT93U RWD)；未公布或日期不符回傳空 dict。"""
    if not trade_date_iso or len(trade_date_iso) < 10:
        return {}
    used_ymd = trade_date_iso.replace("-", "")
    res = safe_get_json(
        "https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U",
        params={"response": "json", "date": used_ymd},
    )
    if not isinstance(res, dict) or str(res.get("stat", "")).upper() != "OK":
        print(f"[INFO] TWSE TWT93U SBL ({used_ymd}) not published yet.")
        return {}
    resp_iso = parse_tw_date_iso(res.get("date", ""))
    if resp_iso != trade_date_iso:
        print(f"[WARN] TWSE TWT93U SBL date mismatch (want {trade_date_iso}, got {resp_iso or res.get('date')}); skipped.")
        return {}
    data_rows = res.get("data") or []
    fields = res.get("fields") or []
    if not data_rows:
        return {}
    sbl_map = _parse_sbl_table_rows(fields, data_rows, used_ymd)
    print(f"[INFO] TWSE TWT93U SBL ({used_ymd}) loaded: {len(sbl_map)} symbols")
    return sbl_map


def fetch_tpex_sbl(trade_date_iso: str) -> dict[str, dict[str, Any]]:
    """抓取櫃買中心 (TPEx) 嚴格同日借券賣出餘額表 (POST /www/zh-tw/margin/sbl)；不走易逾時的 OpenAPI。"""
    if not trade_date_iso or len(trade_date_iso) < 10:
        return {}
    used_ymd = trade_date_iso.replace("-", "")
    parts = trade_date_iso.split("-")
    date_slash = f"{parts[0]}/{parts[1]}/{parts[2]}"
    try:
        r = HTTP_SESSION.post(
            "https://www.tpex.org.tw/www/zh-tw/margin/sbl",
            data={"date": date_slash, "id": "", "response": "json"},
            headers={
                **HEADERS,
                "Referer": "https://www.tpex.org.tw/zh-tw/mainboard/trading/margin-transactions/sbl.html",
            },
            timeout=20,
        )
        r.raise_for_status()
        res = r.json()
    except Exception as exc:
        print(f"[WARN] TPEx margin/sbl ({used_ymd}) fetch failed: {exc}")
        return {}

    if not isinstance(res, dict) or str(res.get("stat", "")).lower() != "ok":
        print(f"[INFO] TPEx margin/sbl ({used_ymd}) not published yet.")
        return {}
    resp_iso = parse_tw_date_iso(res.get("date", ""))
    if resp_iso != trade_date_iso:
        print(f"[WARN] TPEx margin/sbl date mismatch (want {trade_date_iso}, got {resp_iso or res.get('date')}); skipped.")
        return {}

    tables = res.get("tables") or []
    if not tables or not tables[0].get("data"):
        return {}
    tb = tables[0]
    tb_iso = parse_tw_date_iso(tb.get("date", ""))
    if tb_iso and tb_iso != trade_date_iso:
        print(f"[WARN] TPEx margin/sbl table date mismatch (want {trade_date_iso}, got {tb_iso}); skipped.")
        return {}
    sbl_map = _parse_sbl_table_rows(tb.get("fields") or [], tb.get("data") or [], used_ymd)
    print(f"[INFO] TPEx margin/sbl ({used_ymd}) loaded: {len(sbl_map)} symbols")
    return sbl_map


def fetch_tdcc_big_holders(data_dir: Path) -> dict[str, dict[str, Any]]:
    """抓取集保結算所每週公開 CSV (400張/1000張大戶持股比與股東人數)，滾動存 8 週計算週增減。"""
    tdcc_path = data_dir / "tdcc_history.json"
    store: dict[str, Any] = {"weeks": [], "series": {}}
    if tdcc_path.exists():
        try:
            store = json.loads(tdcc_path.read_text(encoding="utf-8"))
        except Exception:
            store = {"weeks": [], "series": {}}

    latest_week = ""
    current_snap: dict[str, list[Any]] = {}  # code -> [big400Pct, big1000Pct, holders]
    used_tdcc_url = ""
    agg: dict[str, dict[str, float]] = {}

    def _add_tdcc_row(w_raw: Any, code_raw: Any, lvl_raw: Any, holders_raw: Any, pct_raw: Any) -> None:
        nonlocal latest_week
        code = str(code_raw or "").strip()
        if not code or not is_valid_symbol(code):
            return
        w_date = parse_tw_date_iso(w_raw)
        if w_date and not latest_week:
            latest_week = w_date
        lvl = int(round(to_float(lvl_raw)))
        if lvl == 16 or lvl <= 0:  # 差異數調整列略過
            return
        holders = to_float(holders_raw)
        pct = to_float(pct_raw)
        b = agg.setdefault(code, {"b400": 0.0, "b1000": 0.0, "h_sum": 0.0, "h_tot": 0.0})
        if lvl in (12, 13, 14, 15):
            b["b400"] += pct
        if lvl == 15:
            b["b1000"] += pct
        if 1 <= lvl <= 15:
            b["h_sum"] += holders
        elif lvl == 17:
            b["h_tot"] = holders

    # 強制優先走 IPv4，避免 GitHub Actions 無 IPv6 路由觸發 Errno 101 Network is unreachable
    import socket
    try:
        import urllib3.util.connection as _u3conn
        _orig_gai = _u3conn.allowed_gai_family
        _u3conn.allowed_gai_family = lambda: socket.AF_INET
    except Exception:
        _u3conn = None
        _orig_gai = None

    tdcc_sources = [
        ("csv", "https://opendata.tdcc.com.tw/getOD.ashx?id=1-5"),
        ("json", "https://openapi.tdcc.com.tw/v1/opendata/1-5"),
        ("csv", "https://smart.tdcc.com.tw/opendata/getOD.ashx?id=1-5"),
    ]
    try:
        for fmt, url in tdcc_sources:
            try:
                resp = requests.get(url, headers=HEADERS, timeout=45)
                if resp.status_code != 200 or len(resp.content) < 5000:
                    continue
                agg.clear()
                latest_week = ""
                if fmt == "csv":
                    reader = csv.reader(io.StringIO(resp.text.lstrip("\ufeff")))
                    header = next(reader, [])
                    if len(header) >= 6:
                        for row in reader:
                            if len(row) >= 6:
                                _add_tdcc_row(row[0], row[1], row[2], row[3], row[5])
                else:
                    jrows = resp.json()
                    if isinstance(jrows, list):
                        for r in jrows:
                            if isinstance(r, dict):
                                vals = list(r.values())
                                if len(vals) >= 6:
                                    _add_tdcc_row(
                                        r.get("資料日期", vals[0]),
                                        r.get("證券代號", vals[1]),
                                        r.get("持股分級", vals[2]),
                                        r.get("人數", vals[3]),
                                        r.get("占集保庫存數比例%", r.get("佔集保庫存數比例%", vals[5])),
                                    )
                if agg:
                    used_tdcc_url = url
                    for code, b in agg.items():
                        h_final = int(round(b["h_tot"] if b["h_tot"] > 0 else b["h_sum"]))
                        current_snap[code] = [round(b["b400"], 2), round(b["b1000"], 2), h_final]
                    print(f"[INFO] TDCC source ok: {used_tdcc_url} ({len(current_snap)} symbols)")
                    break
            except Exception as exc:
                print(f"[WARN] TDCC source {url} failed: {exc}")
    finally:
        if _u3conn is not None and _orig_gai is not None:
            _u3conn.allowed_gai_family = _orig_gai

    weeks: list[str] = list(store.get("weeks", []))
    series: dict[str, dict[str, list[Any]]] = store.get("series", {})
    if latest_week and current_snap:
        if latest_week not in weeks:
            weeks.append(latest_week)
        weeks = sorted(set(weeks))[-MAX_TDCC_WEEKS:]
        valid_w = set(weeks)
        for code, vals in current_snap.items():
            entry = {k: v for k, v in series.get(code, {}).items() if k in valid_w}
            entry[latest_week] = vals
            series[code] = entry
        # 清理舊週
        for code in list(series.keys()):
            if code not in current_snap:
                series[code] = {k: v for k, v in series[code].items() if k in valid_w}
                if not series[code]:
                    del series[code]
        _atomic_write_json(tdcc_path, {"weeks": weeks, "series": series})
        print(f"[INFO] TDCC big holders ({latest_week}) loaded: {len(current_snap)} symbols (stored {len(weeks)} weeks)")
    else:
        print(f"[INFO] TDCC big holders using cached weeks={len(weeks)}")

    result: dict[str, dict[str, Any]] = {}
    if not weeks:
        return result
    cur_w = weeks[-1]
    prev_w = weeks[-2] if len(weeks) >= 2 else ""
    for code, entry in series.items():
        cur_v = entry.get(cur_w)
        if not cur_v:
            continue
        prev_v = entry.get(prev_w) if prev_w else None
        result[code] = {
            "tdccDate": cur_w,
            "big400Pct": cur_v[0],
            "big400Chg": round(cur_v[0] - prev_v[0], 2) if prev_v else 0.0,
            "big1000Pct": cur_v[1],
            "big1000Chg": round(cur_v[1] - prev_v[1], 2) if prev_v else 0.0,
            "holders": cur_v[2],
            "holderChg": int(cur_v[2] - prev_v[2]) if prev_v else 0,
        }
    return result


# ==================== v7.8 季財報 EPS 與三率（週更快取＋跨季快照） ====================
FUNDAMENTALS_CACHE_DAYS = 7
MAX_FUNDAMENTALS_QUARTERS = 8
FUNDAMENTALS_TIMEOUT = 22
FUNDAMENTALS_ENDPOINTS = {
    "twse_eps": "https://openapi.twse.com.tw/v1/opendata/t187ap14_L",
    "twse_rates": "https://openapi.twse.com.tw/v1/opendata/t187ap17_L",
    "tpex_eps": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap14_O",
    # 注意：櫃買中心官方三率路徑為 mopsfin_187ap17_O（少了 t）且鍵名中英混雜
    "tpex_rates": "https://www.tpex.org.tw/openapi/v1/mopsfin_187ap17_O",
}


def _parse_fin_period(year_raw: Any, quarter_raw: Any) -> tuple[str, str]:
    """將民國／西元年度與季別轉為 (periodKey, YTD 累計期別文字)，例如 ('2026-Q3', '2026 Q1–Q3 累計')。"""
    y_digits = re.sub(r"\D", "", str(year_raw or ""))
    q_digits = re.sub(r"\D", "", str(quarter_raw or ""))
    if not y_digits or not q_digits:
        return "", ""
    y_num = int(y_digits)
    ad_year = y_num + 1911 if y_num < 1900 else y_num
    q_num = int(q_digits)
    if not (2000 <= ad_year <= 2100) or not (1 <= q_num <= 4):
        return "", ""
    period_key = f"{ad_year}-Q{q_num}"
    if q_num == 1:
        fin_period = f"{ad_year} Q1"
    else:
        fin_period = f"{ad_year} Q1\u2013Q{q_num} 累計"
    return period_key, fin_period


def _pick_row_val(
    row: dict[str, Any],
    exact_keys: tuple[str, ...],
    prefixes: tuple[str, ...] = (),
) -> Any:
    """依序從 dict 讀取第一個非空值；保留 '0' 與 0.0，不使用 `or` 短路避免誤略零值。"""
    for k in exact_keys:
        if k in row and row[k] is not None and str(row[k]).strip() != "":
            return row[k]
    if prefixes:
        for k, v in row.items():
            ks = str(k)
            if any(ks.startswith(p) for p in prefixes) and v is not None and str(v).strip() != "":
                return v
    return None


def _quarter_sort_key(q_key: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{4})-Q([1-4])", str(q_key or "").strip())
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2)))


def parse_fundamentals_eps_rows(rows: Any, market: str) -> dict[str, dict[str, Any]]:
    """解析上市 t187ap14_L 或上櫃 mopsfin_t187ap14_O 的累計 EPS（排除 ETF 與無效代號）。"""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, list):
        return out
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(_pick_row_val(r, ("公司代號", "SecuritiesCompanyCode")) or "").strip()
        if not code or not is_valid_symbol(code) or code.startswith("00"):
            continue
        year_raw = _pick_row_val(r, ("年度", "Year"))
        q_raw = _pick_row_val(r, ("季別", "Quarter"))
        period_key, fin_period = _parse_fin_period(year_raw, q_raw)
        if not period_key:
            continue
        eps_v = to_float_opt(_pick_row_val(r, ("基本每股盈餘(元)", "基本每股盈餘"), ("基本每股盈餘",)))
        out[code] = {
            "market": market,
            "periodKey": period_key,
            "finPeriod": fin_period,
            "epsYtd": round(eps_v, 2) if eps_v is not None else None,
        }
    return out


def parse_fundamentals_rates_rows(rows: Any, market: str) -> dict[str, dict[str, Any]]:
    """解析上市 t187ap17_L 或上櫃 mopsfin_187ap17_O 的累計三率（缺值維持 None，真實 0 維持 0.0）。"""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, list):
        return out
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(_pick_row_val(r, ("公司代號", "SecuritiesCompanyCode")) or "").strip()
        if not code or not is_valid_symbol(code) or code.startswith("00"):
            continue
        year_raw = _pick_row_val(r, ("年度", "Year"))
        q_raw = _pick_row_val(r, ("季別", "Quarter"))
        period_key, fin_period = _parse_fin_period(year_raw, q_raw)
        if not period_key:
            continue
        gm = to_float_opt(_pick_row_val(r, ("毛利率(%)(營業毛利)/(營業收入)", "毛利率"), ("毛利率",)))
        om = to_float_opt(_pick_row_val(r, ("營業利益率(%)(營業利益)/(營業收入)", "營業利益率"), ("營業利益率",)))
        nm = to_float_opt(_pick_row_val(r, ("稅後純益率(%)(稅後純益)/(營業收入)", "稅後純益率"), ("稅後純益率",)))
        out[code] = {
            "market": market,
            "periodKey": period_key,
            "finPeriod": fin_period,
            "grossMargin": round(gm, 2) if gm is not None else None,
            "opMargin": round(om, 2) if om is not None else None,
            "netMargin": round(nm, 2) if nm is not None else None,
        }
    return out


def should_refresh_fundamentals(
    cache_payload: Any,
    *,
    now_tw: datetime | None = None,
    force: bool = False,
    max_age_days: int = FUNDAMENTALS_CACHE_DAYS,
) -> bool:
    """週更判斷：僅在缺快取、快取已滿 7 天、時間格式損毀或指定 force=True 時向官方抓取。"""
    if force:
        return True
    if not isinstance(cache_payload, dict):
        return True
    stocks = cache_payload.get("stocks")
    if not isinstance(stocks, dict) or not stocks:
        return True
    updated_raw = str(cache_payload.get("updated_at") or "").strip()
    if not updated_raw:
        return True
    try:
        updated_dt = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
        if updated_dt.tzinfo is None:
            updated_dt = updated_dt.replace(tzinfo=TZ_TW)
    except ValueError:
        return True
    now = now_tw if now_tw is not None else datetime.now(TZ_TW)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TZ_TW)
    return (now - updated_dt) >= timedelta(days=max_age_days)


def compute_three_rates_up(
    code: str,
    cur_period_key: str,
    cur_gm: float | None,
    cur_om: float | None,
    cur_nm: float | None,
    snapshots: dict[str, dict[str, Any]] | None,
) -> bool | None:
    """僅當歷史快照存在前一期可比三率且毛利率／營益率／淨利率同步嚴格成長時回傳 True；無前期或缺值一律回傳 None。"""
    if not cur_period_key or cur_gm is None or cur_om is None or cur_nm is None:
        return None
    if not isinstance(snapshots, dict) or not snapshots:
        return None
    cur_key = _quarter_sort_key(cur_period_key)
    if cur_key == (0, 0):
        return None
    prev_quarters = sorted(
        (qk for qk in snapshots.keys() if (0, 0) < _quarter_sort_key(qk) < cur_key),
        key=_quarter_sort_key,
        reverse=True,
    )
    for pq in prev_quarters:
        q_map = snapshots.get(pq)
        if not isinstance(q_map, dict):
            continue
        arr = q_map.get(code)
        if not isinstance(arr, (list, tuple)) or len(arr) < 4:
            continue
        p_gm = to_float_opt(arr[1])
        p_om = to_float_opt(arr[2])
        p_nm = to_float_opt(arr[3])
        if p_gm is None or p_om is None or p_nm is None:
            continue
        return bool(cur_gm > p_gm and cur_om > p_om and cur_nm > p_nm)
    return None


def update_fundamentals_history(
    data_dir: Path,
    merged_stocks: dict[str, dict[str, Any]],
    now_iso: str,
) -> dict[str, Any]:
    """依 YYYY-Q# 原子維護 data/fundamentals_history.json，滾動保留最近 8 季快照。"""
    hist_path = data_dir / "fundamentals_history.json"
    old_hist = _load_json_safe(hist_path)
    snapshots: dict[str, dict[str, list[float | None]]] = {}
    if isinstance(old_hist, dict) and isinstance(old_hist.get("snapshots"), dict):
        for qk, q_map in old_hist["snapshots"].items():
            if _quarter_sort_key(str(qk)) != (0, 0) and isinstance(q_map, dict):
                snapshots[str(qk)] = dict(q_map)

    for code, item in merged_stocks.items():
        if not isinstance(item, dict):
            continue
        pk = str(item.get("periodKey") or "").strip()
        if _quarter_sort_key(pk) == (0, 0):
            continue
        snapshots.setdefault(pk, {})[code] = [
            item.get("epsYtd"),
            item.get("grossMargin"),
            item.get("opMargin"),
            item.get("netMargin"),
        ]

    keep_quarters = sorted(
        (qk for qk in snapshots.keys() if _quarter_sort_key(qk) != (0, 0)),
        key=_quarter_sort_key,
    )[-MAX_FUNDAMENTALS_QUARTERS:]
    trimmed_snaps = {qk: dict(sorted(snapshots[qk].items())) for qk in keep_quarters}
    hist_payload = {
        "schema_version": "1.0",
        "updated_at": now_iso,
        "quarters": keep_quarters,
        "snapshots": trimmed_snaps,
    }
    _atomic_write_json(hist_path, hist_payload)
    return hist_payload


def fetch_or_load_fundamentals(
    data_dir: Path,
    *,
    force: bool = False,
    now_tw: datetime | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """讀取或週更抓取上市／上櫃季財報 EPS 與三率（平日讀快取 0 外部請求，單源逾時保留舊快取不清空）。"""
    cache_path = data_dir / "fundamentals_cache.json"
    hist_path = data_dir / "fundamentals_history.json"
    old_cache = _load_json_safe(cache_path)
    old_hist = _load_json_safe(hist_path)
    old_stocks: dict[str, dict[str, Any]] = (
        old_cache.get("stocks")
        if isinstance(old_cache, dict) and isinstance(old_cache.get("stocks"), dict)
        else {}
    )
    old_snaps: dict[str, dict[str, Any]] = (
        old_hist.get("snapshots")
        if isinstance(old_hist, dict) and isinstance(old_hist.get("snapshots"), dict)
        else {}
    )
    old_quarters = (
        old_hist.get("quarters")
        if isinstance(old_hist, dict) and isinstance(old_hist.get("quarters"), list)
        else sorted(old_snaps.keys(), key=_quarter_sort_key)
    )

    now = now_tw if now_tw is not None else datetime.now(TZ_TW)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TZ_TW)
    now_iso = now.isoformat(timespec="seconds")

    if not should_refresh_fundamentals(old_cache, now_tw=now, force=force):
        out_cached: dict[str, dict[str, Any]] = {}
        for code, rec in old_stocks.items():
            if not isinstance(rec, dict):
                continue
            item = dict(rec)
            item["threeRatesUp"] = compute_three_rates_up(
                code,
                str(item.get("periodKey") or ""),
                to_float_opt(item.get("grossMargin")),
                to_float_opt(item.get("opMargin")),
                to_float_opt(item.get("netMargin")),
                old_snaps,
            )
            out_cached[code] = item
        latest_period = str((old_cache or {}).get("latest_period") or "")
        print(f"[INFO] Fundamentals loaded from weekly cache: {len(out_cached)} stocks ({latest_period or 'cached'}, 0 live requests).")
        return out_cached, {
            "ok": bool(out_cached),
            "status": "cached",
            "fetched_live": False,
            "updated_at": str((old_cache or {}).get("updated_at") or ""),
            "period": latest_period,
            "count": len(out_cached),
            "quarters_stored": len(old_quarters),
            "endpoints": (old_cache or {}).get("endpoints") or {},
        }

    # 需要週更抓取或強制重抓：4 支端點各自獨立逾時與容錯
    twse_eps = parse_fundamentals_eps_rows(
        safe_get_json(FUNDAMENTALS_ENDPOINTS["twse_eps"], retries=3, timeout=FUNDAMENTALS_TIMEOUT),
        "TWSE",
    )
    twse_rates = parse_fundamentals_rates_rows(
        safe_get_json(FUNDAMENTALS_ENDPOINTS["twse_rates"], retries=3, timeout=FUNDAMENTALS_TIMEOUT),
        "TWSE",
    )
    tpex_eps = parse_fundamentals_eps_rows(
        safe_get_json(FUNDAMENTALS_ENDPOINTS["tpex_eps"], retries=3, timeout=FUNDAMENTALS_TIMEOUT),
        "TPEx",
    )
    tpex_rates = parse_fundamentals_rates_rows(
        safe_get_json(FUNDAMENTALS_ENDPOINTS["tpex_rates"], retries=3, timeout=FUNDAMENTALS_TIMEOUT),
        "TPEx",
    )
    ep_ok = {
        "twse_eps": bool(twse_eps),
        "twse_rates": bool(twse_rates),
        "tpex_eps": bool(tpex_eps),
        "tpex_rates": bool(tpex_rates),
    }

    if not any(ep_ok.values()):
        print("[WARN] All 4 fundamentals endpoints unavailable; preserving existing cache without overwriting.")
        if old_stocks:
            out_fb: dict[str, dict[str, Any]] = {}
            for code, rec in old_stocks.items():
                if not isinstance(rec, dict):
                    continue
                item = dict(rec)
                item["threeRatesUp"] = compute_three_rates_up(
                    code,
                    str(item.get("periodKey") or ""),
                    to_float_opt(item.get("grossMargin")),
                    to_float_opt(item.get("opMargin")),
                    to_float_opt(item.get("netMargin")),
                    old_snaps,
                )
                out_fb[code] = item
            latest_period = str((old_cache or {}).get("latest_period") or "")
            return out_fb, {
                "ok": True,
                "status": "cached_fallback",
                "fetched_live": False,
                "updated_at": str((old_cache or {}).get("updated_at") or ""),
                "period": latest_period,
                "count": len(out_fb),
                "quarters_stored": len(old_quarters),
                "endpoints": ep_ok,
            }
        return {}, {
            "ok": False,
            "status": "unavailable",
            "fetched_live": True,
            "updated_at": "",
            "period": "",
            "count": 0,
            "quarters_stored": len(old_quarters),
            "endpoints": ep_ok,
        }

    # 深拷貝舊快取：單支端點失敗時保留該市場該欄位舊值，絕不覆蓋清空
    merged: dict[str, dict[str, Any]] = {
        str(k): dict(v) for k, v in old_stocks.items() if isinstance(v, dict)
    }

    for market, eps_dict, rates_dict, eps_ok, rates_ok in (
        ("TWSE", twse_eps, twse_rates, ep_ok["twse_eps"], ep_ok["twse_rates"]),
        ("TPEx", tpex_eps, tpex_rates, ep_ok["tpex_eps"], ep_ok["tpex_rates"]),
    ):
        existing_mkt_codes = {c for c, v in merged.items() if v.get("market") == market}
        target_codes = existing_mkt_codes | set(eps_dict.keys()) | set(rates_dict.keys())
        for code in sorted(target_codes):
            prev = merged.get(code) or {}
            e = eps_dict.get(code) if eps_ok else None
            r = rates_dict.get(code) if rates_ok else None

            # 決定本股目標財報期別（若 EPS 與三率皆有值但期別不同，採較新期別且不混算舊期別數值）
            if e and r:
                if _quarter_sort_key(e["periodKey"]) >= _quarter_sort_key(r["periodKey"]):
                    target_pk, target_fp = e["periodKey"], e["finPeriod"]
                else:
                    target_pk, target_fp = r["periodKey"], r["finPeriod"]
            elif e:
                target_pk, target_fp = e["periodKey"], e["finPeriod"]
            elif r:
                target_pk, target_fp = r["periodKey"], r["finPeriod"]
            else:
                target_pk = str(prev.get("periodKey") or "")
                target_fp = str(prev.get("finPeriod") or "")

            if eps_ok:
                if e and e["periodKey"] == target_pk:
                    eps_val = e["epsYtd"]
                elif r:
                    eps_val = None
                else:
                    eps_val = to_float_opt(prev.get("epsYtd"))
            else:
                eps_val = to_float_opt(prev.get("epsYtd"))

            if rates_ok:
                # 若三率端點成功但該股未出現（例：富邦金等金融／金控業），如實輸出 None
                if r and r["periodKey"] == target_pk:
                    gm_val = r["grossMargin"]
                    om_val = r["opMargin"]
                    nm_val = r["netMargin"]
                elif e:
                    gm_val = None
                    om_val = None
                    nm_val = None
                else:
                    gm_val = to_float_opt(prev.get("grossMargin"))
                    om_val = to_float_opt(prev.get("opMargin"))
                    nm_val = to_float_opt(prev.get("netMargin"))
            else:
                # 三率端點失敗／逾時：保留舊快取既有數值，避免清空
                gm_val = to_float_opt(prev.get("grossMargin"))
                om_val = to_float_opt(prev.get("opMargin"))
                nm_val = to_float_opt(prev.get("netMargin"))

            merged[code] = {
                "market": market,
                "periodKey": target_pk,
                "finPeriod": target_fp,
                "epsYtd": eps_val,
                "grossMargin": gm_val,
                "opMargin": om_val,
                "netMargin": nm_val,
            }

    hist_payload = update_fundamentals_history(data_dir, merged, now_iso)
    snaps = hist_payload.get("snapshots") or {}

    best_pk = ""
    best_fp = ""
    for code, item in merged.items():
        pk = str(item.get("periodKey") or "")
        if _quarter_sort_key(pk) > _quarter_sort_key(best_pk):
            best_pk = pk
            best_fp = str(item.get("finPeriod") or "")
        item["threeRatesUp"] = compute_three_rates_up(
            code,
            pk,
            item.get("grossMargin"),
            item.get("opMargin"),
            item.get("netMargin"),
            snaps,
        )

    is_partial = not all(ep_ok.values())
    cache_payload = {
        "schema_version": "1.0",
        "updated_at": now_iso,
        "latest_period": best_fp,
        "latest_period_key": best_pk,
        "endpoints": ep_ok,
        "partial": is_partial,
        "count": len(merged),
        "stocks": dict(sorted(merged.items())),
    }
    _atomic_write_json(cache_path, cache_payload)
    print(
        f"[INFO] Fundamentals refreshed ({'partial' if is_partial else 'ok'}): "
        f"{len(merged)} stocks, period={best_fp or 'N/A'}, quarters={len(hist_payload.get('quarters') or [])}, endpoints={ep_ok}"
    )
    return merged, {
        "ok": True,
        "status": "partial" if is_partial else "ok",
        "fetched_live": True,
        "updated_at": now_iso,
        "period": best_fp,
        "count": len(merged),
        "quarters_stored": len(hist_payload.get("quarters") or []),
        "endpoints": ep_ok,
    }


def _load_history_v2(hist_path: Path) -> tuple[list[str], dict[str, dict[str, list[Any]]]]:
    """載入 data/history.json，自動相容舊版 v1 ([date,c,o,v,pct]) 與新版 v2 ([di,o,h,l,c,v,pct,vip])。"""
    if not hist_path.exists():
        return [], {}
    try:
        raw = json.loads(hist_path.read_text(encoding="utf-8"))
    except Exception:
        return [], {}
    old_dates: list[str] = raw.get("dates", [])
    old_series: dict[str, list[list[Any]]] = raw.get("series", {})
    by_code: dict[str, dict[str, list[Any]]] = {}
    is_v2 = raw.get("v") == 2
    for code, rows in old_series.items():
        dmap: dict[str, list[Any]] = {}
        for r in rows:
            if not r:
                continue
            if is_v2 and isinstance(r[0], int) and 0 <= r[0] < len(old_dates):
                d_str = old_dates[r[0]]
                o, h, l, c, v, pct = r[1], r[2], r[3], r[4], r[5], r[6]
                vip = r[7] if len(r) > 7 else 0
                dmap[d_str] = [o, h, l, c, v, pct, vip]
            elif isinstance(r[0], str) and len(r) >= 5:
                d_str = r[0]
                c, o, v, pct = r[1], r[2], r[3], r[4]
                h, l = max(o, c), min(o, c)
                dmap[d_str] = [o, h, l, c, v, pct, 0]
        if dmap:
            by_code[code] = dmap
    return old_dates, by_code


def _compute_rsi14(closes: list[float]) -> float:
    if len(closes) < 15:
        return 0.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_g = sum(gains[:14]) / 14.0
    avg_l = sum(losses[:14]) / 14.0
    for i in range(14, len(gains)):
        avg_g = (avg_g * 13.0 + gains[i]) / 14.0
        avg_l = (avg_l * 13.0 + losses[i]) / 14.0
    if avg_l == 0:
        return 50.0 if avg_g == 0 else 100.0
    rs = avg_g / avg_l
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def _compute_kd9_with_prev(
    highs: list[float], lows: list[float], closes: list[float]
) -> tuple[float, float, float | None, float | None]:
    """計算 KD(9,3,3) 與前一日 (prevK9, prevD9)；不足 9 根回 (0,0,None,None)，滿 10 根才回傳昨日值。"""
    n = len(closes)
    if n < 9:
        return 0.0, 0.0, None, None
    k, d = 50.0, 50.0
    prev_k: float | None = None
    prev_d: float | None = None
    for i in range(8, n):
        if i == n - 1 and n >= 10:
            prev_k, prev_d = round(k, 1), round(d, 1)
        hh = max(highs[i - 8 : i + 1])
        ll = min(lows[i - 8 : i + 1])
        rsv = ((closes[i] - ll) / (hh - ll) * 100.0) if hh > ll else 50.0
        k = (2.0 / 3.0) * k + (1.0 / 3.0) * rsv
        d = (2.0 / 3.0) * d + (1.0 / 3.0) * k
    return round(k, 1), round(d, 1), prev_k, prev_d


def _compute_kd9(highs: list[float], lows: list[float], closes: list[float]) -> tuple[float, float]:
    k9, d9, _, _ = _compute_kd9_with_prev(highs, lows, closes)
    return k9, d9


def _ema_vals(vals: list[float], period: int) -> list[float]:
    """與前端 calcEmaVals() 完全對齊之 EMA 計算（首筆以 vals[0] 初始化）。"""
    out: list[float] = []
    if not vals:
        return out
    mult = 2.0 / (period + 1.0)
    prev = float(vals[0])
    for i, raw in enumerate(vals):
        v = float(raw)
        prev = v if i == 0 else (v - prev) * mult + prev
        out.append(prev)
    return out


def _compute_macd(closes: list[float]) -> tuple[float | None, float | None, float | None, float | None]:
    """標準 MACD(12, 26, 9)（對齊前端 calcMacdSeries）；不足 35 根 K 線回傳 (None, None, None, None)。"""
    if len(closes) < 35:
        return None, None, None, None
    ema12 = _ema_vals(closes, 12)
    ema26 = _ema_vals(closes, 26)
    dif_vals = [ema12[i] - ema26[i] for i in range(len(closes))]
    dem_vals = _ema_vals(dif_vals, 9)
    dif_now = dif_vals[-1]
    dem_now = dem_vals[-1]
    osc_now = dif_now - dem_now
    osc_prev = dif_vals[-2] - dem_vals[-2]
    return round(dif_now, 3), round(dem_now, 3), round(osc_now, 3), round(osc_prev, 3)


def _compute_atr14(highs: list[float], lows: list[float], closes: list[float]) -> tuple[float | None, float | None]:
    """Wilder 標準 14 日真實波動幅度 (ATR14) 與百分比 (ATR%)；不足 15 根 K 線回傳 (None, None)。"""
    n = len(closes)
    if n < 15 or len(highs) != n or len(lows) != n:
        return None, None
    trs: list[float] = []
    for i in range(1, n):
        hi, lo, pc = float(highs[i]), float(lows[i]), float(closes[i - 1])
        if pc <= 0 or hi <= 0 or lo <= 0:
            continue
        tr = max(hi - lo, abs(hi - pc), abs(lo - pc))
        trs.append(max(0.0, tr))
    if len(trs) < 14:
        return None, None
    atr = sum(trs[:14]) / 14.0
    for tr in trs[14:]:
        atr = (atr * 13.0 + tr) / 14.0
    last_c = float(closes[-1])
    atr_pct = round((atr / last_c) * 100.0, 2) if last_c > 0 else None
    return round(atr, 2), atr_pct


def _compute_bb_width(closes: list[float], period: int = 20) -> float | None:
    """20 日布林通道帶寬百分比 (4 * sigma / MA20 * 100)；不足 20 日回傳 None。"""
    if len(closes) < period:
        return None
    win = [float(x) for x in closes[-period:]]
    mean = sum(win) / period
    if mean <= 0:
        return None
    var = sum((x - mean) ** 2 for x in win) / period
    std = var ** 0.5
    return round(((4.0 * std) / mean) * 100.0, 2)


def update_history_and_compute_momentum(
    trade_date: str,
    stocks: list[dict[str, Any]],
    stock_vip_map: dict[str, dict[str, Any]],
    data_dir: Path,
    market_dates: dict[str, str] | None = None,
) -> tuple[int, dict[str, dict[str, list[Any]]]]:
    """更新 90 日精簡索引 OHLCV K線檔 (v2)，並計算均線、量比、漲停連板、RSI14、KD9。"""
    hist_path = data_dir / "history.json"
    old_dates, by_code = _load_history_v2(hist_path)

    all_dates = set(old_dates)
    all_dates.add(trade_date)
    dates = sorted(all_dates)[-MAX_HISTORY_DAYS:]
    date_to_idx = {d: i for i, d in enumerate(dates)}

    for s in stocks:
        code = s["code"]
        o = s["open"] if s["open"] > 0 else s["close"]
        h = max(s["high"], o, s["close"])
        l = min(s["low"] if s["low"] > 0 else s["close"], o, s["close"])
        vip_net = stock_vip_map.get(code, {}).get("netLots", 0)
        mkt_date = (market_dates or {}).get(str(s.get("market", "")), trade_date)
        bar_date = mkt_date if (mkt_date and mkt_date <= trade_date) else trade_date

        dmap = by_code.setdefault(code, {})
        if bar_date == trade_date:
            dmap[trade_date] = [round(o, 2), round(h, 2), round(l, 2), round(s["close"], 2), int(s["volume"]), round(s["changePct"], 2), int(vip_net)]
        elif bar_date not in dmap and bar_date in date_to_idx:
            # 若該市場行情日期落後於大盤（如上櫃尚未更新），絕不重複寫入 trade_date 汙染 K 線
            dmap[bar_date] = [round(o, 2), round(h, 2), round(l, 2), round(s["close"], 2), int(s["volume"]), round(s["changePct"], 2), 0]
        ordered_dates = [d for d in dates if d in dmap]
        dmap_trim = {d: dmap[d] for d in ordered_dates}
        # 僅修復舊回補檔正負號反轉異常（不覆蓋合法的除權息官方漲跌幅）
        for i_d in range(1, len(ordered_dates)):
            dk = ordered_dates[i_d]
            if dk == bar_date:
                continue
            prev_c = float(dmap_trim[ordered_dates[i_d - 1]][3])
            cur_c = float(dmap_trim[dk][3])
            if prev_c > 0 and cur_c > 0:
                raw_pct = round(((cur_c - prev_c) / prev_c) * 100.0, 2)
                stored_pct = float(dmap_trim[dk][5])
                if stored_pct > 0.5 and raw_pct < -0.5 and abs(stored_pct + raw_pct) <= 0.35:
                    dmap_trim[dk][5] = raw_pct
        by_code[code] = dmap_trim

        arr = [dmap_trim[d] for d in ordered_dates]
        closes = [x[3] for x in arr]
        highs = [x[1] for x in arr]
        lows = [x[2] for x in arr]

        ma5 = round(sum(closes[-5:]) / 5.0, 2) if len(closes) >= 5 else None
        s["ma5"] = ma5
        s["ma10"] = round(sum(closes[-10:]) / len(closes[-10:]), 2) if len(closes) >= 10 else 0.0
        s["ma20"] = round(sum(closes[-20:]) / len(closes[-20:]), 2) if len(closes) >= 20 else 0.0
        s["ma60"] = round(sum(closes[-60:]) / len(closes[-60:]), 2) if len(closes) >= 60 else 0.0
        s["aboveMa5"] = bool(ma5 is not None and s["close"] >= ma5)

        prev_vols = [x[4] for x in arr[:-1][-5:] if x[4] > 0]
        s["volRatioDays"] = len(prev_vols)
        s["volRatio"] = round(s["volume"] / (sum(prev_vols) / len(prev_vols)), 2) if len(prev_vols) >= 3 else 0.0

        is_etf_sym = code.startswith("00")
        lu_flags = []
        for idx_b, bar in enumerate(arr):
            b_close = float(bar[3])
            b_pct = float(bar[5])
            if idx_b == len(arr) - 1 and (not ordered_dates or ordered_dates[idx_b] == bar_date):
                official_ref = float(s["close"]) - float(s.get("change", 0.0))
                prev_c_b = official_ref if official_ref > 0 else (float(arr[idx_b - 1][3]) if idx_b >= 1 else 0.0)
            else:
                prev_c_b = float(arr[idx_b - 1][3]) if idx_b >= 1 else 0.0
                # 若歷史 K 棒為除權息日（官方漲跌幅與未還原收盤漲跌幅差異 > 1%），改以官方漲跌幅反推參考價
                if prev_c_b > 0 and b_close > 0 and b_pct > -99.0:
                    raw_pct_b = ((b_close - prev_c_b) / prev_c_b) * 100.0
                    if abs(b_pct - raw_pct_b) > 1.0:
                        inferred_ref = round(b_close / (1.0 + b_pct / 100.0), 2)
                        if inferred_ref > 0:
                            prev_c_b = inferred_ref
            lu_flags.append(_is_tw_limit_up(b_close, prev_c_b, b_pct, is_etf=is_etf_sym))
        official_ref_now = float(s["close"]) - float(s.get("change", 0.0))
        if official_ref_now <= 0 and len(arr) >= 2:
            official_ref_now = float(arr[-2][3])
        if lu_flags:
            is_lu_today = lu_flags[-1]
        else:
            is_lu_today = _is_tw_limit_up(float(s["close"]), official_ref_now, float(s.get("changePct", 0.0)), is_etf=is_etf_sym)
        s["isLimitUp"] = is_lu_today
        s["isLimitDown"] = _is_tw_limit_down(float(s["close"]), official_ref_now, float(s.get("changePct", 0.0)), is_etf=is_etf_sym)

        streak = 0
        for flg in reversed(lu_flags):
            if flg:
                streak += 1
            else:
                break
        s["limitUpStreak"] = streak

        prev_was_lu = lu_flags[-2] if len(lu_flags) >= 2 else False
        s["isFirstLimitUp"] = (
            is_lu_today and streak == 1
            and (not prev_was_lu)
            and (s["volRatio"] >= 1.5 or s["volume"] >= 1500)
        )

        jin_bao_yin = False
        if is_lu_today and len(arr) >= 3:
            p1, p2 = arr[-2], arr[-3]
            earlier_lu = lu_flags[-5:-2]
            if any(earlier_lu) and ((p1[3] < p1[0] or p1[5] < 0) or (p2[3] < p2[0] or p2[5] < 0)):
                jin_bao_yin = True
        s["isJinBaoYin"] = jin_bao_yin

        s["rsi14"] = _compute_rsi14(closes)
        k9, d9, prev_k9, prev_d9 = _compute_kd9_with_prev(highs, lows, closes)
        s["k9"], s["d9"] = k9, d9
        s["prevK9"], s["prevD9"] = prev_k9, prev_d9
        macd_dif, macd_dem, macd_osc, macd_prev_osc = _compute_macd(closes)
        s["macdDif"] = macd_dif
        s["macdDem"] = macd_dem
        s["macdOsc"] = macd_osc
        s["macdPrevOsc"] = macd_prev_osc
        s["isNewHigh20"] = bool(len(closes) >= 20 and closes[-1] > 0 and closes[-1] > max(closes[-20:-1]))
        s["isNewHigh60"] = bool(len(closes) >= 60 and closes[-1] > 0 and closes[-1] > max(closes[-60:-1]))
        atr14, atr_pct = _compute_atr14(highs, lows, closes)
        s["atr14"] = atr14
        s["atrPct"] = atr_pct
        s["bbWidthPct"] = _compute_bb_width(closes, 20)
        ma10_v, ma20_v = s["ma10"], s["ma20"]
        s["distMa20Pct"] = round(((s["close"] - ma20_v) / ma20_v) * 100.0, 2) if ma20_v > 0 else None
        if ma5 is not None and ma5 > 0 and ma10_v > 0 and ma20_v > 0:
            if s["close"] > ma5 > ma10_v > ma20_v:
                s["maAlign"] = "bull"
            elif s["close"] < ma5 < ma10_v < ma20_v:
                s["maAlign"] = "bear"
            else:
                s["maAlign"] = "neutral"
        else:
            s["maAlign"] = "neutral"

    # 寫出精簡索引格式 v2（大幅縮小體積，利於 GitHub Pages 秒開）
    compact_series: dict[str, list[list[Any]]] = {}
    for code, dmap in by_code.items():
        rows = [[date_to_idx[d], *dmap[d]] for d in dates if d in dmap]
        if rows:
            compact_series[code] = rows

    _atomic_write_json(hist_path, {"v": 2, "dates": dates, "series": compact_series})
    print(f"[INFO] history.json v2 saved: {len(dates)} trading days, {len(compact_series)} symbols")
    return len(dates), by_code


def _lookup_taiex_close(taiex_by_date: dict[str, float], target_iso: str) -> float | None:
    """依交易日查詢加權指數收盤價；若當日缺值，允許往前找 4 日內最近有效交易日（不前視未來）。"""
    if not taiex_by_date or not target_iso:
        return None
    v = taiex_by_date.get(target_iso)
    if v is not None and v > 0:
        return float(v)
    try:
        dt = datetime.strptime(target_iso[:10], "%Y-%m-%d")
    except Exception:
        return None
    for delta in range(1, 5):
        cand = (dt - timedelta(days=delta)).strftime("%Y-%m-%d")
        cv = taiex_by_date.get(cand)
        if cv is not None and cv > 0:
            return float(cv)
    return None


def compute_rs_ratings(
    stocks: list[dict[str, Any]],
    hist_by_code: dict[str, dict[str, list[Any]]],
    taiex_by_date: dict[str, float] | None = None,
) -> dict[str, int]:
    """計算 20/60 日相對大盤強弱評分（RS Rating 1–99 與超額報酬 %，未還原股價口徑）。
    - 排除 ETF（00 開頭）與停牌零價股；需至少 21 根有效收盤 K 棒才給評分（不足為 None）。
    - 滿 61 根 K 棒採複合加權 0.6×r20 + 0.4×r60（rsDays=60）；21～60 根採 r20（rsDays=20）。
    - 橫斷面百分位排名（1–99 整數，平手採平均名次）；TAIEX 歷史不足時 rsRating 照常產出，僅對應超額報酬為 None。
    """
    tmap = {str(k)[:10]: float(v) for k, v in (taiex_by_date or {}).items() if v is not None and float(v) > 0}
    eligible: list[tuple[dict[str, Any], float]] = []

    for s in stocks:
        code = str(s.get("code", "")).strip()
        s["rsRating"] = None
        s["rs20Pct"] = None
        s["rs60Pct"] = None
        s["rsDays"] = None

        if not code or code.startswith("00") or float(s.get("close") or 0) <= 0:
            continue
        dmap = hist_by_code.get(code)
        if not isinstance(dmap, dict) or len(dmap) < 21:
            continue

        valid: list[tuple[str, float]] = []
        for dk in sorted(dmap.keys()):
            bar = dmap[dk]
            if isinstance(bar, (list, tuple)) and len(bar) >= 4:
                c = float(bar[3] or 0)
                if c > 0:
                    valid.append((dk, c))
        if len(valid) < 21:
            continue

        d_now, c_now = valid[-1]
        d_20, c_20 = valid[-21]
        r20 = ((c_now / c_20) - 1.0) * 100.0

        t_now = _lookup_taiex_close(tmap, d_now)
        t_20 = _lookup_taiex_close(tmap, d_20)
        if t_now and t_20:
            taiex_r20 = ((t_now / t_20) - 1.0) * 100.0
            s["rs20Pct"] = round(r20 - taiex_r20, 2)

        if len(valid) >= 61:
            d_60, c_60 = valid[-61]
            r60 = ((c_now / c_60) - 1.0) * 100.0
            raw_score = 0.6 * r20 + 0.4 * r60
            s["rsDays"] = 60
            t_60 = _lookup_taiex_close(tmap, d_60)
            if t_now and t_60:
                taiex_r60 = ((t_now / t_60) - 1.0) * 100.0
                s["rs60Pct"] = round(r60 - taiex_r60, 2)
        else:
            raw_score = r20
            s["rsDays"] = 20

        eligible.append((s, raw_score))

    n = len(eligible)
    if n == 1:
        eligible[0][0]["rsRating"] = 50
    elif n >= 2:
        eligible.sort(key=lambda pair: pair[1])
        i = 0
        while i < n:
            j = i
            while j + 1 < n and abs(eligible[j + 1][1] - eligible[i][1]) <= 1e-9:
                j += 1
            avg_rank = (i + j) / 2.0
            rating = max(1, min(99, 1 + int(round(98.0 * avg_rank / (n - 1)))))
            for k in range(i, j + 1):
                eligible[k][0]["rsRating"] = rating
            i = j + 1

    rs60_cnt = sum(1 for s, _ in eligible if s.get("rs60Pct") is not None)
    rs20_cnt = sum(1 for s, _ in eligible if s.get("rs20Pct") is not None)
    print(f"[INFO] RS Rating (1-99) computed: {n} common stocks (rs20Pct={rs20_cnt}, rs60Pct={rs60_cnt})")
    return {"rated": n, "rs20": rs20_cnt, "rs60": rs60_cnt}


def _calc_streak(vals: list[int]) -> int:
    """回傳連買(+N)或連賣(-N)天數。"""
    if not vals or vals[-1] == 0:
        return 0
    sign = 1 if vals[-1] > 0 else -1
    cnt = 0
    for v in reversed(vals):
        if (v > 0 and sign > 0) or (v < 0 and sign < 0):
            cnt += 1
        else:
            break
    return cnt * sign


def update_chips_and_backtest(
    trade_date: str,
    stocks: list[dict[str, Any]],
    brokers_payload: dict[str, Any],
    hist_by_code: dict[str, dict[str, list[Any]]],
    data_dir: Path,
) -> None:
    """累積近 20 日法人/VIP 籌碼算連買與 5 日累計，並自動回測 VIP 分點重押(>=500張)隔日勝率。"""
    chips_path = data_dir / "chips_history.json"
    store: dict[str, Any] = {"dates": [], "inst": {}, "branchBuys": {}}
    if chips_path.exists():
        try:
            store = json.loads(chips_path.read_text(encoding="utf-8"))
        except Exception:
            store = {"dates": [], "inst": {}, "branchBuys": {}}

    dates = sorted(set(store.get("dates", []) + [trade_date]))[-MAX_CHIPS_DAYS:]
    valid_d = set(dates)
    inst_store: dict[str, dict[str, list[int]]] = store.get("inst", {})
    branch_store: dict[str, dict[str, list[list[Any]]]] = store.get("branchBuys", {})
    b_date = brokers_payload.get("trade_date") or trade_date
    vip_avail = bool(brokers_payload.get("date_aligned_with_market", b_date == trade_date))

    # 記錄今日法人與 VIP 淨買賣超（只保留有量變化或 VIP 參與的標的節省空間；未對齊當日之 VIP 絕不混寫）
    for s in stocks:
        code = s["code"]
        entry = {d: v for d, v in inst_store.get(code, {}).items() if d in valid_d}
        inst_avail = bool(s.get("instAvailable", True))
        f, t, tot = int(s["foreign"]), int(s["trust"]), int(s["instTotal"])
        vn = int(s.get("vipNetLots", 0)) if vip_avail else 0
        if inst_avail:
            prev_vn = entry[trade_date][3] if trade_date in entry else 0
            write_vn = vn if vip_avail else prev_vn
            if f or t or tot or write_vn or entry:
                entry[trade_date] = [f, t, tot, write_vn]
                inst_store[code] = entry
        elif vip_avail and (vn or trade_date in entry):
            prev_day_row = entry.get(trade_date)
            if prev_day_row:
                entry[trade_date] = [prev_day_row[0], prev_day_row[1], prev_day_row[2], vn]
                inst_store[code] = entry

        inst_ordered = [entry[d] for d in dates if d in entry and (inst_avail or d != trade_date)]
        vip_ordered = [entry[d] for d in dates if d in entry and (vip_avail or d != trade_date)]
        if vip_avail and not inst_avail and trade_date not in entry and vn:
            vip_ordered = vip_ordered + [[0, 0, 0, vn]]
        s["foreignStreak"] = _calc_streak([x[0] for x in inst_ordered])
        s["trustStreak"] = _calc_streak([x[1] for x in inst_ordered])
        s["instStreak"] = _calc_streak([x[2] for x in inst_ordered])
        s["vipStreak"] = _calc_streak([x[3] for x in vip_ordered])
        s["vip5dNet"] = sum(x[3] for x in vip_ordered[-5:])

    # 記錄今日日期對齊之 VIP 分點 >=500 張重押名單供隔日價格事件統計
    day_heavy: dict[str, list[list[Any]]] = {}
    for br in brokers_payload.get("branches", []):
        if br.get("status") not in (None, "ok"):
            continue
        picks = [[it["code"], int(it["net"])] for it in br.get("buy", []) if int(it.get("net", 0)) >= BACKTEST_MIN_LOTS]
        if picks:
            day_heavy[br["name"]] = picks
    if day_heavy:
        existing_bday = branch_store.get(b_date)
        if b_date == trade_date or not existing_bday or len(day_heavy) >= len(existing_bday):
            branch_store[b_date] = day_heavy
    branch_store = {d: v for d, v in branch_store.items() if d in valid_d}

    _atomic_write_json(chips_path, {"dates": dates, "inst": inst_store, "branchBuys": branch_store})

    # 計算 VIP 分點隔日 (T+1) 價格事件統計（含中位數、一字漲停鎖死次數、小樣本警示）
    all_hist_dates = sorted({d for dmap in hist_by_code.values() for d in dmap.keys()})
    next_date_map = {all_hist_dates[i]: all_hist_dates[i + 1] for i in range(len(all_hist_dates) - 1)}

    stats: dict[str, dict[str, Any]] = {
        name: {
            "name": name, "role": role, "samples": 0, "winClose": 0, "winOpen": 0,
            "sumOpenPct": 0.0, "sumClosePct": 0.0, "closePcts": [], "lockedUpCount": 0,
        }
        for name, _, _, role in VIP_BROKERS_CONFIG
    }
    evaluated_days = 0
    for d, bmap in sorted(branch_store.items()):
        nd = next_date_map.get(d)
        if not nd:
            continue
        evaluated_days += 1
        for bname, picks in bmap.items():
            st = stats.get(bname)
            if not st:
                continue
            for code, _lots in picks:
                r0 = hist_by_code.get(code, {}).get(d)
                r1 = hist_by_code.get(code, {}).get(nd)
                if not r0 or not r1 or r0[3] <= 0:
                    continue
                c0 = float(r0[3])
                o1, h1, l1, c1 = float(r1[0]), float(r1[1]), float(r1[2]), float(r1[3])
                open_pct = ((o1 - c0) / c0) * 100.0
                close_pct = ((c1 - c0) / c0) * 100.0
                st["samples"] += 1
                st["sumOpenPct"] += open_pct
                st["sumClosePct"] += close_pct
                st["closePcts"].append(close_pct)
                if _is_tw_limit_up(o1, c0, open_pct, is_etf=code.startswith("00")) and abs(h1 - l1) <= 1e-6:
                    st["lockedUpCount"] += 1
                if open_pct > 0:
                    st["winOpen"] += 1
                if close_pct > 0:
                    st["winClose"] += 1

    out_rows = []
    for st in stats.values():
        n = st["samples"]
        med_close = round(statistics.median(st["closePcts"]), 2) if n else 0.0
        out_rows.append({
            "name": st["name"],
            "role": st["role"],
            "samples": n,
            "lowSample": n < 10,
            "lockedUpCount": st["lockedUpCount"],
            "winOpenRate": round((st["winOpen"] / n) * 100, 1) if n > 0 else 0.0,
            "winCloseRate": round((st["winClose"] / n) * 100, 1) if n > 0 else 0.0,
            "avgOpenPct": round(st["sumOpenPct"] / n, 2) if n > 0 else 0.0,
            "avgClosePct": round(st["sumClosePct"] / n, 2) if n > 0 else 0.0,
            "medianClosePct": med_close,
        })
    out_rows.sort(key=lambda x: (x["samples"] >= 10, x["samples"] > 0, x["avgClosePct"], x["samples"]), reverse=True)
    bt_payload = {
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "trade_date": trade_date,
        "window_days": MAX_CHIPS_DAYS,
        "min_lots": BACKTEST_MIN_LOTS,
        "methodology": "T+1 價格事件統計（訊號日收盤至隔日開／收價差，未扣稅費與滑價，非實盤可成交保證）",
        "evaluated_days": evaluated_days,
        "tracked_chip_days": len(branch_store),
        "branches": out_rows,
    }
    _atomic_write_json(data_dir / "backtest.json", bt_payload)
    print(f"[INFO] chips_history ({len(dates)}d) & backtest.json ({evaluated_days} eval days) saved.")


MAX_NEWS_DAYS = 7
MAX_MOPS_ITEMS = 1400
MAX_RSS_ITEMS = 180

AMBIGUOUS_STOCK_NAMES = {
    "世界", "全新", "第一", "中華", "統一", "大成", "大田", "大力", "大眾", "安心",
    "亞太", "全國", "和平", "幸福", "建國", "正大", "正義", "美好", "自由", "萬年",
    "豐年", "大中", "宏大", "國產", "中興", "大同", "台肥", "開發", "中鋼", "台船",
    "新光", "遠東", "華南", "永豐", "兆豐", "中信", "國泰", "富邦", "元大", "凱基",
    "群益", "玉山", "台新", "合庫", "彰銀", "聯邦", "上海", "臺企", "三商", "中租",
}

RSS_FEEDS = [
    ("Google新聞・台股", "https://news.google.com/rss/search?q=%E5%8F%B0%E8%82%A1+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
    ("Google新聞・漲停法說", "https://news.google.com/rss/search?q=%E5%8F%B0%E8%82%A1+%E6%BC%B2%E5%81%9C+OR+%E6%B3%95%E8%AA%AA+OR+%E7%87%9F%E6%94%B6+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
    ("Google新聞・ETF配息", "https://news.google.com/rss/search?q=ETF+%E9%85%8D%E6%81%AF+OR+%E9%99%A4%E6%81%AF+when:3d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
    ("Yahoo股市", "https://tw.stock.yahoo.com/rss?category=tw-market"),
]


def classify_news_tag(title: str) -> str:
    t = str(title or "")
    if any(k in t for k in ("配息", "除息", "除權", "股利", "收益分配", "發放日", "配發")):
        return "配息"
    if any(k in t for k in ("法說", "法人說明會", "業績發表")):
        return "法說"
    if any(k in t for k in ("庫藏股", "買回本公司", "買回股份")):
        return "庫藏股"
    if any(k in t for k in ("自結", "EPS", "每股盈餘", "財務報告", "合併營收", "月營收", "獲利", "虧損")):
        return "自結/財報"
    if any(k in t for k in ("處置", "注意交易", "異常波動", "達公布注意")):
        return "注意/處置"
    if any(k in t for k in ("增資", "可轉債", "公司債", "發行新股", "私募", "減資")):
        return "增資/CB"
    if any(k in t for k in ("併購", "收購", "合資", "策略聯盟", "簽約", "得標", "訂單", "取得專利")):
        return "併購/訂單"
    if any(k in t for k in ("股東會", "股東常會", "臨時會", "董事長", "總經理", "董事異動", "發言人")):
        return "人事/股東會"
    return "重訊"


def _build_symbol_matcher(symbol_list: list[tuple[str, str]]) -> tuple[set[str], list[tuple[str, str]]]:
    valid_codes = {c for c, _ in symbol_list if c}
    name_pairs: list[tuple[str, str]] = []
    for c, nm in symbol_list:
        clean = re.sub(r"[-－]KY$|\*$", "", str(nm or "").strip())
        if len(clean) >= 3 and clean not in AMBIGUOUS_STOCK_NAMES:
            name_pairs.append((clean, c))
        elif len(clean) == 2 and not c.startswith("00") and clean not in AMBIGUOUS_STOCK_NAMES and re.fullmatch(r"[一-鿿]{2}", clean):
            # 2字精準簡稱（排除常見通用詞彙）
            name_pairs.append((clean, c))
    # 長名稱優先，減少誤配
    name_pairs.sort(key=lambda x: len(x[0]), reverse=True)
    return valid_codes, name_pairs


def match_codes_in_title(title: str, valid_codes: set[str], name_pairs: list[tuple[str, str]]) -> list[str]:
    found: list[str] = []
    seen_c: set[str] = set()
    for m in re.finditer(r"(?<![0-9A-Za-z])(00\d{2,4}[A-Z]?|[1-9]\d{3})(?![0-9A-Za-z])", title):
        c = m.group(1)
        if c in valid_codes and c not in seen_c:
            seen_c.add(c)
            found.append(c)
    for nm, c in name_pairs:
        if c in seen_c:
            continue
        if nm in title:
            seen_c.add(c)
            found.append(c)
            if len(found) >= 5:
                break
    return found[:5]


def _parse_rss_items(xml_text: str, default_source: str, valid_codes: set[str], name_pairs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text.strip().lstrip("\ufeff"))
    except Exception:
        return items
    for el in root.findall(".//item")[:50]:
        raw_title = html.unescape((el.findtext("title") or "").strip())
        link = (el.findtext("link") or "").strip()
        if not raw_title or not link.startswith("http"):
            continue
        src_el = el.find("source")
        src_name = html.unescape((src_el.text or "").strip()) if (src_el is not None and src_el.text) else default_source
        # Google News 標題常附 " - 媒體名稱"，清理尾端避免重複
        title = re.sub(r"\s*[-–—]\s*" + re.escape(src_name) + r"$", "", raw_title).strip() if src_name else raw_title
        pub_raw = (el.findtext("pubDate") or "").strip()
        pub_date = datetime.now(TZ_TW).strftime("%Y-%m-%d")
        pub_time = ""
        if pub_raw:
            try:
                dt = parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                dt_tw = dt.astimezone(TZ_TW)
                pub_date = dt_tw.strftime("%Y-%m-%d")
                pub_time = dt_tw.strftime("%H:%M")
            except Exception:
                pass
        codes = match_codes_in_title(title, valid_codes, name_pairs)
        items.append({
            "kind": "rss",
            "date": pub_date,
            "time": pub_time,
            "tag": classify_news_tag(title) if classify_news_tag(title) != "重訊" else ("ETF" if any(c.startswith("00") for c in codes) or "ETF" in title.upper() else "新聞"),
            "source": src_name[:24],
            "title": title[:160],
            "url": link,
            "codes": codes,
        })
    return items


def fetch_mops_announcements_and_news(symbol_list: list[tuple[str, str]], data_dir: Path) -> dict[str, int]:
    """抓取 TWSE/TPEx 官方每日重大訊息 + 公開財經 RSS 標題連結，滾動保留近 7 天寫入 data/news.json。"""
    news_path = data_dir / "news.json"
    old_mops: list[dict[str, Any]] = []
    old_rss: list[dict[str, Any]] = []
    if news_path.exists():
        try:
            old = json.loads(news_path.read_text(encoding="utf-8"))
            old_mops = list(old.get("mops") or [])
            old_rss = list(old.get("rss") or [])
        except Exception:
            pass

    cutoff_iso = (datetime.now(TZ_TW) - timedelta(days=MAX_NEWS_DAYS)).strftime("%Y-%m-%d")
    mops_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for it in old_mops:
        if (it.get("date") or "") >= cutoff_iso:
            k = (str(it.get("code", "")), str(it.get("date", "")), str(it.get("title", ""))[:40])
            mops_by_key[k] = it

    # 1. 官方上市櫃每日重大訊息（TWSE t187ap04_L + TPEx mopsfin_t187ap04_O）
    mops_sources = [
        ("TWSE", "https://openapi.twse.com.tw/v1/opendata/t187ap04_L"),
        ("TPEx", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O"),
    ]
    cnt_mops_new = 0
    for mkt, url in mops_sources:
        rows = safe_get_json(url)
        if not isinstance(rows, list):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            code = str(r.get("公司代號") or r.get("SecuritiesCompanyCode") or r.get("Code") or "").strip()
            if not code or not is_valid_symbol(code):
                continue
            name = str(r.get("公司名稱") or r.get("CompanyName") or "").strip()
            d_iso = parse_tw_date_iso(r.get("發言日期") or r.get("Date") or r.get("出表日期") or "")
            if not d_iso:
                d_iso = datetime.now(TZ_TW).strftime("%Y-%m-%d")
            if d_iso < cutoff_iso:
                continue
            t_raw = re.sub(r"\D", "", str(r.get("發言時間") or r.get("Time") or ""))
            t_fmt = f"{t_raw[:2]}:{t_raw[2:4]}" if len(t_raw) >= 4 else ""
            title = html.unescape(str(r.get("主旨") or r.get("Subject") or "")).strip()
            title = re.sub(r"\s+", " ", title)
            if not title:
                continue
            body = html.unescape(str(r.get("說明") or r.get("Description") or "")).strip()
            body = body.replace("\r\n", "\n").replace("\r", "\n")[:600]
            k = (code, d_iso, title[:40])
            if k not in mops_by_key:
                cnt_mops_new += 1
            mops_by_key[k] = {
                "kind": "mops",
                "market": mkt,
                "code": code,
                "name": name,
                "date": d_iso,
                "time": t_fmt,
                "tag": classify_news_tag(title),
                "title": title[:180],
                "body": body,
                "codes": [code],
            }

    mops_list = sorted(mops_by_key.values(), key=lambda x: (x.get("date", ""), x.get("time", "")), reverse=True)[:MAX_MOPS_ITEMS]
    print(f"[INFO] MOPS announcements: new={cnt_mops_new}, rolling_7d={len(mops_list)}")

    # 2. 公開財經 RSS 標題與原文連結（僅存標題/來源/時間/連結，不搬運全文）
    valid_codes, name_pairs = _build_symbol_matcher(symbol_list)
    rss_by_title: dict[str, dict[str, Any]] = {}
    for it in old_rss:
        if (it.get("date") or "") >= cutoff_iso:
            tk = re.sub(r"\W+", "", str(it.get("title", "")))[:36]
            if tk:
                rss_by_title[tk] = it

    cnt_rss_new = 0
    for feed_name, feed_url in RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=HEADERS, timeout=15)
            if resp.status_code != 200 or len(resp.content) < 300:
                continue
            parsed = _parse_rss_items(resp.text, feed_name, valid_codes, name_pairs)
            for it in parsed:
                if it["date"] < cutoff_iso:
                    continue
                tk = re.sub(r"\W+", "", it["title"])[:36]
                if not tk:
                    continue
                if tk not in rss_by_title:
                    cnt_rss_new += 1
                    rss_by_title[tk] = it
        except Exception as exc:
            print(f"[WARN] RSS feed {feed_name} skipped: {exc}")

    rss_list = sorted(rss_by_title.values(), key=lambda x: (x.get("date", ""), x.get("time", "")), reverse=True)[:MAX_RSS_ITEMS]
    print(f"[INFO] Finance RSS headlines: new={cnt_rss_new}, rolling_7d={len(rss_list)}")

    payload = {
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "days": MAX_NEWS_DAYS,
        "mops_count": len(mops_list),
        "rss_count": len(rss_list),
        "mops": mops_list,
        "rss": rss_list,
    }
    _atomic_write_json(news_path, payload)

    # 計算每檔股票近 7 日重訊+新聞總筆數
    counts: dict[str, int] = {}
    for it in mops_list:
        c = it.get("code", "")
        if c:
            counts[c] = counts.get(c, 0) + 1
    for it in rss_list:
        for c in it.get("codes", []):
            counts[c] = counts.get(c, 0) + 1
    return counts


def send_notifications(trade_date: str, all_stocks: list[dict[str, Any]]) -> None:
    """選用免費推播：若有設定 GitHub Secrets (Telegram / Discord)，自動發送今日盤後重點摘要。"""
    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    dc_hook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    site_url = os.environ.get("SITE_URL", "https://traderdreamk.github.io/tw-stock-screener/").strip()
    if not ((tg_token and tg_chat) or dc_hook):
        print("[INFO] Notifications not configured; skipping.")
        return

    normal = [s for s in all_stocks if not s["code"].startswith("00")]
    limit_ups = [s for s in normal if s.get("isLimitUp")]
    first_lus = [s for s in normal if s.get("isFirstLimitUp")][:5]
    vip_multi = sorted(
        [s for s in normal if sum(1 for b in s.get("vipBuyBrokers", []) if b["net"] >= BACKTEST_MIN_LOTS) >= 2],
        key=lambda x: x.get("vipNetLots", 0),
        reverse=True,
    )[:5]

    lines = [
        f"📊 台股智選 v7.8 盤後戰報（{trade_date}）",
        f"• 今日上市櫃普通股鎖漲停：{len(limit_ups)} 檔",
    ]
    if vip_multi:
        lines.append("\n🔥 VIP ≥500張 多分點合買 Top5：")
        for s in vip_multi:
            cnt = sum(1 for b in s["vipBuyBrokers"] if b["net"] >= BACKTEST_MIN_LOTS)
            lines.append(f"  - {s['code']} {s['name']} ({s['changePct']:+.2f}%)｜{cnt}家合買 +{s['vipNetLots']:,}張")
    if first_lus:
        lines.append("\n⚡ 底部放量首根漲停：")
        for s in first_lus:
            lines.append(f"  - {s['code']} {s['name']} 收 {s['close']:.2f}｜量 {s['volume']:,}張")
    lines.append(f"\n🔗 開啟戰情室：{site_url}")
    msg = "\n".join(lines)

    if tg_token and tg_chat:
        try:
            requests.post(
                f"https://api.telegram.org/bot{tg_token}/sendMessage",
                json={"chat_id": tg_chat, "text": msg, "disable_web_page_preview": True},
                timeout=15,
            )
            print("[INFO] Telegram summary sent.")
        except Exception as exc:
            print(f"[WARN] Telegram notify failed: {exc}")

    if dc_hook:
        try:
            requests.post(dc_hook, json={"content": msg}, timeout=15)
            print("[INFO] Discord summary sent.")
        except Exception as exc:
            print(f"[WARN] Discord notify failed: {exc}")


# ==================== v6.0 MACRO & DERIVATIVES ENGINE ====================
US_MACRO_SYMBOLS = [
    ("^SOX", "費城半導體", "SOX", "pts"),
    ("^IXIC", "那斯達克", "NASDAQ", "pts"),
    ("^GSPC", "標普 500", "S&P500", "pts"),
    ("^DJI", "道瓊工業", "DOW", "pts"),
    ("TSM", "台積電 ADR", "TSM", "usd"),
    ("NVDA", "輝達", "NVDA", "usd"),
    ("^VIX", "VIX 恐慌指數", "VIX", "idx"),
    ("^TNX", "美債10Y殖利率", "US10Y", "pct"),
    ("TWD=X", "美元／台幣", "USDTWD", "fx"),
]


def _roc_or_ymd_to_iso(raw: str) -> str:
    s = str(raw or "").strip()
    m = re.match(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m2 = re.match(r"^(\d{2,3})[/-](\d{1,2})[/-](\d{1,2})$", s)
    if m2:
        yr = int(m2.group(1)) + 1911
        return f"{yr:04d}-{int(m2.group(2)):02d}-{int(m2.group(3)):02d}"
    return ""


def _safe_get_text(url: str, timeout: int = 18) -> str:
    for attempt in range(3):
        try:
            r = requests.get(
                url,
                headers={**HEADERS, "Accept": "application/json, text/csv, */*", "Cache-Control": "no-cache"},
                timeout=timeout,
            )
            r.raise_for_status()
            txt = r.content.decode("utf-8-sig", errors="replace").strip()
            if txt:
                return txt
            raise ValueError(f"empty body (HTTP {r.status_code})")
        except Exception as exc:
            if attempt == 2:
                print(f"[WARN] GET text {url} failed: {exc}")
            else:
                time.sleep(2.0 * (attempt + 1))
    return ""


def _safe_get_taifex_rows(url: str, timeout: int = 20) -> list[dict[str, Any]]:
    """Fetch TAIFEX OpenAPI endpoint with retry backoff and auto JSON/CSV detection."""
    taifex_headers = {**HEADERS, "Accept": "application/json, text/csv, */*", "Cache-Control": "no-cache"}
    for attempt in range(3):
        try:
            r = requests.get(url, headers=taifex_headers, timeout=timeout)
            r.raise_for_status()
            raw = r.content
            if not raw or not raw.strip():
                raise ValueError(f"empty response (HTTP {r.status_code})")
            txt = raw.decode("utf-8-sig", errors="replace").strip()
            if txt.startswith("[") or txt.startswith("{"):
                parsed = json.loads(txt)
                if isinstance(parsed, list):
                    return parsed
                raise ValueError("JSON root is not list")
            if txt.startswith("<"):
                head = re.sub(r"\s+", " ", txt[:80])
                raise ValueError(f"HTML response (HTTP {r.status_code}): {head}")
            # CSV fallback (TAIFEX sometimes serves CSV with UTF-8 BOM or CP950)
            if "," in txt.splitlines()[0]:
                rows = list(csv.DictReader(io.StringIO(txt)))
                if rows:
                    return rows
            raise ValueError(f"unrecognized payload head={txt[:60]!r}")
        except Exception as exc:
            print(f"[WARN] TAIFEX {url.rsplit('/', 1)[-1]} attempt {attempt + 1}/3: {exc}")
            if attempt < 2:
                time.sleep(2.0 * (attempt + 1))
    return []


def _fetch_taifex_fut_insti_csv(start_dt: datetime, end_dt: datetime) -> list[dict[str, Any]]:
    """Official TAIFEX CSV download fallback & multi-day history for futures institutional OI."""
    form = {
        "queryStartDate": start_dt.strftime("%Y/%m/%d"),
        "queryEndDate": end_dt.strftime("%Y/%m/%d"),
        "commodityId": "",
    }
    try:
        r = requests.post(
            "https://www.taifex.com.tw/cht/3/futContractsDateDown",
            data=form,
            headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded", "Referer": "https://www.taifex.com.tw/cht/3/futContractsDate"},
            timeout=20,
        )
        r.raise_for_status()
        txt = r.content.decode("cp950", errors="replace").strip()
        if not txt or txt.startswith("<") or "," not in txt.splitlines()[0]:
            return []
        rows = list(csv.DictReader(io.StringIO(txt)))
        out: list[dict[str, Any]] = []
        for row in rows:
            out.append({
                "Date": (row.get("日期") or "").strip(),
                "ContractCode": (row.get("商品名稱") or "").strip(),
                "Item": (row.get("身份別") or "").strip(),
                "TradingVolume(Net)": (row.get("多空交易口數淨額") or "0").strip(),
                "OpenInterest(Long)": (row.get("多方未平倉口數") or "0").strip(),
                "OpenInterest(Short)": (row.get("空方未平倉口數") or "0").strip(),
                "OpenInterest(Net)": (row.get("多空未平倉口數淨額") or "0").strip(),
            })
        return out
    except Exception as exc:
        print(f"[WARN] TAIFEX futContractsDateDown fallback failed: {exc}")
        return []


def _fetch_taifex_fut_daily_oi_csv(start_dt: datetime, end_dt: datetime) -> dict[str, dict[str, int]]:
    """Official TAIFEX CSV download fallback for TX/MTX/TMF daily total OI (futDataDown)."""
    oi_by_date: dict[str, dict[str, int]] = {}
    for idx_c, cid in enumerate(("TX", "MTX", "TMF")):
        form = {
            "down_type": "1",
            "commodity_id": cid,
            "queryStartDate": start_dt.strftime("%Y/%m/%d"),
            "queryEndDate": end_dt.strftime("%Y/%m/%d"),
        }
        try:
            r = requests.post(
                "https://www.taifex.com.tw/cht/3/futDataDown",
                data=form,
                headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded", "Referer": "https://www.taifex.com.tw/cht/3/futDailyMarketReport"},
                timeout=20,
            )
            r.raise_for_status()
            txt = r.content.decode("cp950", errors="replace").strip()
            if not txt or txt.startswith("<") or "," not in txt.splitlines()[0]:
                continue
            for row in csv.DictReader(io.StringIO(txt)):
                c = (row.get("契約") or row.get("Contract") or "").strip()
                if c != cid:
                    continue
                cm = (row.get("到期月份(週別)") or row.get("ContractMonth(Week)") or "").strip()
                if "/" in cm:
                    continue
                sess = (row.get("交易時段") or row.get("TradingSession") or "").strip()
                if sess != "一般":
                    continue
                oi_val = to_float(row.get("未沖銷契約數") or row.get("OpenInterest"))
                d_iso = _roc_or_ymd_to_iso(row.get("交易日期") or row.get("Date") or "")
                if d_iso and oi_val > 0:
                    bucket = oi_by_date.setdefault(d_iso, {"TX": 0, "MTX": 0, "TMF": 0})
                    bucket[cid] += int(round(oi_val))
        except Exception as exc:
            print(f"[WARN] TAIFEX futDataDown ({cid}) fallback failed: {exc}")
        if idx_c < 2:
            time.sleep(0.35)
    return oi_by_date


def _fetch_taifex_opt_cp_csv(start_dt: datetime, end_dt: datetime) -> list[dict[str, Any]]:
    """Official TAIFEX CSV download fallback for TXO institutional Call/Put OI (callsAndPutsDateDown)."""
    form = {
        "queryStartDate": start_dt.strftime("%Y/%m/%d"),
        "queryEndDate": end_dt.strftime("%Y/%m/%d"),
        "commodityId": "TXO",
    }
    try:
        r = requests.post(
            "https://www.taifex.com.tw/cht/3/callsAndPutsDateDown",
            data=form,
            headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded", "Referer": "https://www.taifex.com.tw/cht/3/callsAndPutsDate"},
            timeout=20,
        )
        r.raise_for_status()
        txt = r.content.decode("cp950", errors="replace").strip()
        if not txt or txt.startswith("<") or "," not in txt.splitlines()[0]:
            return []
        rows = list(csv.DictReader(io.StringIO(txt)))
        out: list[dict[str, Any]] = []
        for row in rows:
            out.append({
                "Date": (row.get("日期") or "").strip(),
                "ContractCode": (row.get("商品名稱") or "").strip(),
                "CallPut": (row.get("買賣權別") or row.get("權別") or "").strip(),
                "Item": (row.get("身份別") or "").strip(),
                "OpenInterest(Net)": (row.get("未平倉口數買賣淨額") or row.get("多空未平倉口數淨額") or "0").strip(),
                "ContractValueofOpenInterest(Net)(Thousands)": (
                    row.get("未平倉契約金額買賣淨額(千元)") or row.get("多空未平倉契約金額淨額(千元)") or "0"
                ).strip(),
            })
        return out
    except Exception as exc:
        print(f"[WARN] TAIFEX callsAndPutsDateDown fallback failed: {exc}")
        return []


def _parse_taifex_large_traders_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """解析期交所「大額交易人未沖銷部位結構表」（同時相容 CP950 CSV 與 OpenAPI 欄位）。
    嚴格規則：
    - 僅保留契約 == 'TX'（臺股期貨）且交易人類別 == '1'（特定法人）。
    - 排除 '666666'（週契約），不誤當近月。
    - 近月取所有 6 碼 YYYYMM 中最小者（最近到期月）；全月相容 CSV '999999' 與 OpenAPI '999912'。
    """
    by_date_near: dict[str, list[tuple[str, int, int, int, int]]] = {}
    by_date_all: dict[str, tuple[int, int]] = {}

    for r in rows or []:
        contract = str(r.get("Contract") or r.get("商品(契約)") or "").strip().upper()
        if contract != "TX":
            continue
        trader_type = str(r.get("TypeOfTraders") or r.get("交易人類別") or "").strip()
        if trader_type != "1":
            continue
        d_iso = _roc_or_ymd_to_iso(str(r.get("Date") or r.get("日期") or ""))
        if not d_iso:
            continue
        month_code = str(r.get("SettlementMonth") or r.get("到期月份(週別)") or "").strip()
        if not month_code or month_code == "666666":
            continue

        top5_buy = int(round(to_float(r.get("Top5Buy") if r.get("Top5Buy") is not None else r.get("前五大交易人買方"))))
        top5_sell = int(round(to_float(r.get("Top5Sell") if r.get("Top5Sell") is not None else r.get("前五大交易人賣方"))))
        top10_buy = int(round(to_float(r.get("Top10Buy") if r.get("Top10Buy") is not None else r.get("前十大交易人買方"))))
        top10_sell = int(round(to_float(r.get("Top10Sell") if r.get("Top10Sell") is not None else r.get("前十大交易人賣方"))))

        if month_code in ("999999", "999912"):
            by_date_all[d_iso] = (top10_buy, top10_sell)
        elif re.fullmatch(r"20\d{4}", month_code):
            by_date_near.setdefault(d_iso, []).append((month_code, top5_buy, top5_sell, top10_buy, top10_sell))

    out: dict[str, dict[str, Any]] = {}
    all_dates = sorted(set(by_date_near.keys()) | set(by_date_all.keys()))
    for d_iso in all_dates:
        rec: dict[str, Any] = {}
        near_list = by_date_near.get(d_iso) or []
        if near_list:
            near_list.sort(key=lambda x: x[0])  # 取最小 YYYYMM 作為近月契約
            _, t5b, t5s, t10b, t10s = near_list[0]
            rec["top10SpecNearBuy"] = t10b
            rec["top10SpecNearSell"] = t10s
            rec["top10SpecNearNet"] = t10b - t10s
            rec["top5SpecNearNet"] = t5b - t5s
        if d_iso in by_date_all:
            a10b, a10s = by_date_all[d_iso]
            rec["top10SpecAllNet"] = a10b - a10s
        if rec:
            out[d_iso] = rec
    return out


def _fetch_taifex_large_traders_csv(ref_dt: datetime) -> list[dict[str, Any]]:
    """期交所免費官方 CSV 主源（largeTraderFutDown，CP950 編碼，通常較 OpenAPI 早 1 日更新）。"""
    start_dt = ref_dt - timedelta(days=6)
    form = {
        "queryStartDate": start_dt.strftime("%Y/%m/%d"),
        "queryEndDate": ref_dt.strftime("%Y/%m/%d"),
    }
    try:
        r = requests.post(
            "https://www.taifex.com.tw/cht/3/largeTraderFutDown",
            data=form,
            headers={
                **HEADERS,
                "Content-Type": "application/x-www-form-urlencoded",
                "Referer": "https://www.taifex.com.tw/cht/3/largeTraderFutQry",
            },
            timeout=18,
        )
        r.raise_for_status()
        txt = r.content.decode("cp950", errors="replace").strip()
        if not txt or txt.startswith("<") or "," not in txt.splitlines()[0]:
            return []
        return list(csv.DictReader(io.StringIO(txt)))
    except Exception as exc:
        print(f"[WARN] TAIFEX largeTraderFutDown CSV failed: {exc}")
        return []


def _taiex_months_to_fetch(hist_map: dict[str, dict[str, Any]], ref_dt: datetime) -> list[datetime]:
    """決定 FMTQIK 要抓幾個月份：若既有 TAIEX 收盤日不足 62 交易日，自動一次性往前補抓 3 個月以支撐 60 日 RS；達標後日跑僅抓當月。"""
    taiex_days = sum(1 for r in (hist_map or {}).values() if float(r.get("taiex") or 0) > 0)
    cur_m = ref_dt.replace(day=1)
    months = [cur_m]
    if taiex_days < 62:
        m = cur_m
        for _ in range(3):
            m = (m - timedelta(days=1)).replace(day=1)
            months.insert(0, m)
    return months


def _parse_bfi82u_payload(res: Any) -> dict[str, Any]:
    if not isinstance(res, dict) or res.get("stat") != "OK" or not res.get("data"):
        return {}
    iso = _roc_or_ymd_to_iso(res.get("date", ""))
    out: dict[str, Any] = {"date": iso} if iso else {}
    for row in res.get("data", []):
        if len(row) < 4:
            continue
        name = str(row[0]).strip()
        net_yi = round(to_float(row[3]) / 1e8, 2)
        if "外資及陸資" in name and "不含" in name:
            out["twseForeignYi"] = net_yi
        elif name == "投信":
            out["twseTrustYi"] = net_yi
        elif "自營商" in name and "自行" in name:
            out["twseDealerSelfYi"] = net_yi
        elif "自營商" in name and "避險" in name:
            out["twseDealerHedgeYi"] = net_yi
        elif name == "合計":
            out["twseInstTotalYi"] = net_yi
    if "twseDealerSelfYi" in out or "twseDealerHedgeYi" in out:
        out["twseDealerYi"] = round((out.get("twseDealerSelfYi") or 0.0) + (out.get("twseDealerHedgeYi") or 0.0), 2)
    return out


def _parse_tpex_3insti_summary(res: Any) -> dict[str, Any]:
    if not isinstance(res, dict) or not res.get("tables"):
        return {}
    tb = res["tables"][0]
    rows = tb.get("data") or []
    if not rows:
        return {}
    iso = _roc_or_ymd_to_iso(tb.get("date") or res.get("date") or "")
    out: dict[str, Any] = {"date": iso} if iso else {}
    for row in rows:
        if len(row) < 4:
            continue
        name = str(row[0]).replace("\u3000", "").strip()
        net_yi = round(to_float(row[3]) / 1e8, 2)
        if name.startswith("外資及陸資合計"):
            out["otcForeignYi"] = net_yi
        elif name == "投信":
            out["otcTrustYi"] = net_yi
        elif name.startswith("自營商合計"):
            out["otcDealerYi"] = net_yi
        elif "自營商" in name and "自行" in name:
            out["otcDealerSelfYi"] = net_yi
        elif "自營商" in name and "避險" in name:
            out["otcDealerHedgeYi"] = net_yi
        elif name.startswith("三大法人合計"):
            out["otcInstTotalYi"] = net_yi
    return out


def fetch_us_macro_snapshot() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for sym, label, short_tag, unit in US_MACRO_SYMBOLS:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(sym, safe='')}?interval=1d&range=5d"
        try:
            r = requests.get(url, headers={**HEADERS, "Accept": "application/json"}, timeout=10)
            if r.status_code != 200:
                continue
            j = r.json()
            res = ((j.get("chart") or {}).get("result") or [None])[0]
            if not res:
                continue
            meta = res.get("meta") or {}
            closes = [c for c in (((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []) if c is not None]
            timestamps = res.get("timestamp") or []
            price = meta.get("regularMarketPrice")
            if price is None and closes:
                price = closes[-1]
            if price is None:
                continue
            prev = None
            if len(closes) >= 2:
                # Use the prior daily close (skip duplicate if regularMarketPrice matches last bar)
                prev = closes[-2]
            if prev is None or prev == 0:
                prev = meta.get("previousClose") or meta.get("chartPreviousClose")
            chg = (float(price) - float(prev)) if (prev is not None and float(prev) != 0) else 0.0
            pct = (chg / float(prev) * 100.0) if (prev is not None and float(prev) != 0) else 0.0
            mkt_ts = meta.get("regularMarketTime") or (timestamps[-1] if timestamps else None)
            dt_str = ""
            if mkt_ts:
                dt_str = datetime.fromtimestamp(int(mkt_ts), tz=TZ_TW).strftime("%m/%d %H:%M")
            dec = 3 if unit == "fx" else 2
            items.append({
                "symbol": sym,
                "short": short_tag,
                "name": label,
                "unit": unit,
                "price": round(float(price), dec),
                "change": round(chg, dec),
                "changePct": round(pct, 2),
                "timeTw": dt_str,
            })
        except Exception as exc:
            print(f"[WARN] US macro {sym} skipped: {exc}")
        time.sleep(0.12)
    return {
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "symbols": items,
    }


def fetch_and_update_macro(
    trade_date_iso: str,
    data_dir: Path,
    twse_margin_summary: dict[str, Any] | None = None,
    us_only: bool = False,
) -> dict[str, Any]:
    """Fetch official TWSE / TPEx / TAIFEX macro & derivatives + US overnight snapshot into data/macro.json (rolling 60d)."""
    macro_path = data_dir / "macro.json"
    existing: dict[str, Any] = {}
    if macro_path.exists():
        try:
            existing = json.loads(macro_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    hist_map: dict[str, dict[str, Any]] = {}
    for row in (existing.get("history") or []):
        d = _roc_or_ymd_to_iso(row.get("date", ""))
        if d:
            hist_map[d] = dict(row, date=d)

    def merge_day(iso: str, fields: dict[str, Any]) -> None:
        if not iso:
            return
        cur = hist_map.setdefault(iso, {"date": iso})
        for k, v in fields.items():
            if k == "date" or v is None:
                continue
            cur[k] = v

    # US overnight snapshot (always refreshed when reachable; keeps prior cache if unreachable)
    us_snap = fetch_us_macro_snapshot()
    if not us_snap.get("symbols") and existing.get("us_market"):
        us_snap = existing["us_market"]

    if us_only:
        out_payload = dict(existing) if existing else {
            "version": "6.0",
            "trade_date": trade_date_iso,
            "is_demo": False,
            "latest": {},
            "history": [],
        }
        out_payload["version"] = "6.0"
        out_payload["updated_at"] = datetime.now(TZ_TW).isoformat(timespec="seconds")
        out_payload["us_market"] = us_snap
        _atomic_write_json(macro_path, out_payload)
        print(f"[INFO] macro.json updated (US overnight only: {len(us_snap.get('symbols', []))} symbols).")
        return out_payload

    status: dict[str, bool] = {}
    ref_dt = datetime.strptime(trade_date_iso, "%Y-%m-%d")

    # 1. TWSE FMTQIK (TAIEX index + total market turnover in 億元; auto-backfills 3 prior months when < 62d for 60d RS)
    try:
        months_to_fetch = _taiex_months_to_fetch(hist_map, ref_dt)
        fmt_ok = False
        for mdt in months_to_fetch:
            res = safe_get_json("https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK", params={"response": "json", "date": mdt.strftime("%Y%m%d")})
            if isinstance(res, dict) and res.get("stat") == "OK" and res.get("data"):
                for row in res["data"]:
                    if len(row) < 6:
                        continue
                    iso = _roc_or_ymd_to_iso(row[0])
                    if not iso:
                        continue
                    turn_yi = round(to_float(row[2]) / 1e8, 1)
                    idx_close = round(to_float(row[4]), 2)
                    idx_chg = round(to_float(row[5]), 2)
                    prev_close = idx_close - idx_chg
                    idx_pct = round((idx_chg / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
                    merge_day(iso, {
                        "taiex": idx_close,
                        "taiexChg": idx_chg,
                        "taiexPct": idx_pct,
                        "taiexTurnoverYi": turn_yi,
                    })
                    fmt_ok = True
            time.sleep(0.3)
        status["taiex"] = fmt_ok
    except Exception as exc:
        print(f"[WARN] FMTQIK failed: {exc}")
        status["taiex"] = False

    # 2. TPEx Index (tpex_index -> recent ~4-5 trading days)
    try:
        otc_rows = safe_get_json("https://www.tpex.org.tw/openapi/v1/tpex_index") or []
        otc_ok = False
        if isinstance(otc_rows, list):
            for r in otc_rows:
                iso = _roc_or_ymd_to_iso(r.get("Date", ""))
                if not iso:
                    continue
                c = round(to_float(r.get("Close")), 2)
                chg = round(to_float(r.get("Change")), 2)
                prev_c = c - chg
                pct = round((chg / prev_c) * 100.0, 2) if prev_c > 0 else 0.0
                if c > 0:
                    merge_day(iso, {"otc": c, "otcChg": chg, "otcPct": pct})
                    otc_ok = True
        status["otc"] = otc_ok
    except Exception as exc:
        print(f"[WARN] TPEx index failed: {exc}")
        status["otc"] = False

    # 3. TWSE BFI82U (三大法人買賣金額 億元 — auto-fill up to 8 recent missing trading days on initial bootstrap)
    try:
        bfi_ok = False
        candidate_dates = sorted([d for d in hist_map.keys() if d <= trade_date_iso], reverse=True)
        if trade_date_iso not in candidate_dates:
            candidate_dates.insert(0, trade_date_iso)
        need_dates = [candidate_dates[0]] + [d for d in candidate_dates[1:10] if "twseInstTotalYi" not in hist_map.get(d, {})][:7]
        for idx_i, iso in enumerate(need_dates):
            ymd = iso.replace("-", "")
            res = safe_get_json("https://www.twse.com.tw/rwd/zh/fund/BFI82U", params={"response": "json", "dayDate": ymd, "type": "day"})
            parsed = _parse_bfi82u_payload(res)
            if parsed.get("twseInstTotalYi") is not None:
                target_iso = parsed.get("date") or iso
                merge_day(target_iso, parsed)
                if idx_i == 0:
                    bfi_ok = True
            if len(need_dates) > 1:
                time.sleep(0.35)
        status["twse_insti_amt"] = bfi_ok
    except Exception as exc:
        print(f"[WARN] TWSE BFI82U failed: {exc}")
        status["twse_insti_amt"] = False

    # 4. TPEx 三大法人買賣金額彙總表 (latest trade date + up to 4 recent missing dates)
    try:
        otc_i_ok = False
        latest_iso = sorted([d for d in hist_map.keys() if d <= trade_date_iso], reverse=True)[:5] or [trade_date_iso]
        need_otc = [latest_iso[0]] + [d for d in latest_iso[1:] if "otcInstTotalYi" not in hist_map.get(d, {})][:3]
        for idx_i, iso in enumerate(need_otc):
            d_slash = iso.replace("-", "/")
            res = safe_get_json(
                "https://www.tpex.org.tw/www/zh-tw/insti/summary",
                params={"type": "Daily", "date": d_slash, "response": "json"},
            )
            parsed = _parse_tpex_3insti_summary(res)
            if parsed.get("otcInstTotalYi") is not None:
                merge_day(parsed.get("date") or iso, parsed)
                if idx_i == 0:
                    otc_i_ok = True
            if len(need_otc) > 1:
                time.sleep(0.25)
        status["otc_insti_amt"] = otc_i_ok
    except Exception as exc:
        print(f"[WARN] TPEx insti summary failed: {exc}")
        status["otc_insti_amt"] = False

    # 5. TWSE 大盤信用交易總表 (融資餘額金額 億元 — reuse LAST_TWSE_MARGIN_SUMMARY if already fetched)
    try:
        ms = dict(twse_margin_summary or LAST_TWSE_MARGIN_SUMMARY or {})
        if not ms.get("marginBalYi"):
            for off in range(4):
                ymd = (ref_dt - timedelta(days=off)).strftime("%Y%m%d")
                res = safe_get_json("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN", params={"response": "json", "date": ymd, "selectType": "MS"})
                if isinstance(res, dict) and res.get("stat") == "OK" and res.get("tables"):
                    ms = _parse_twse_margin_summary(res, ymd)
                    if ms.get("marginBalYi"):
                        break
                time.sleep(0.3)
        if ms.get("marginBalYi"):
            merge_day(ms.get("date") or trade_date_iso, ms)
            status["margin_amt"] = True
        else:
            status["margin_amt"] = False
        # Initial bootstrap: fill up to 7 recent missing trading days of TWSE margin balance (fast ~2s)
        cand_m = sorted([d for d in hist_map.keys() if d <= trade_date_iso], reverse=True)[1:10]
        miss_m = [d for d in cand_m if "marginBalYi" not in hist_map.get(d, {})][:7]
        for miso in miss_m:
            mymd = miso.replace("-", "")
            mres = safe_get_json("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN", params={"response": "json", "date": mymd, "selectType": "MS"})
            if isinstance(mres, dict) and mres.get("stat") == "OK" and mres.get("tables"):
                mp = _parse_twse_margin_summary(mres, mymd)
                if mp.get("marginBalYi"):
                    merge_day(mp.get("date") or miso, mp)
            time.sleep(0.28)
    except Exception as exc:
        print(f"[WARN] TWSE margin summary failed: {exc}")
        status["margin_amt"] = False

    # 6. TAIFEX Futures Institutional OI (TX 大台 / MTX 小台 / TMF 微台) + Total Market OI -> Retail Long/Short Ratio
    try:
        cname_map = {"臺股期貨": "tx", "小型臺指期貨": "mtx", "微型臺指期貨": "tmf"}
        role_map = {"外資及陸資": "foreign", "投信": "trust", "自營商": "dealer"}

        # If fewer than 8 days of TX foreign OI exist, pull 18-day range via official CSV in 1 single request!
        existing_tx_days = sum(1 for v in hist_map.values() if v.get("txForeignOiNet") is not None)
        if existing_tx_days < 8:
            csv_hist_rows = _fetch_taifex_fut_insti_csv(ref_dt - timedelta(days=20), ref_dt)
            by_date_csv: dict[str, dict[str, dict[str, int]]] = {}
            for r in csv_hist_rows:
                d_iso = _roc_or_ymd_to_iso(r.get("Date", ""))
                ck = cname_map.get(str(r.get("ContractCode", "")).strip())
                rk = role_map.get(str(r.get("Item", "")).strip())
                if not d_iso or not ck or not rk:
                    continue
                bucket = by_date_csv.setdefault(d_iso, {"tx": {}, "mtx": {}, "tmf": {}})
                bucket[ck][f"{rk}OiNet"] = int(round(to_float(r.get("OpenInterest(Net)"))))
                bucket[ck][f"{rk}TradeNet"] = int(round(to_float(r.get("TradingVolume(Net)"))))
            for d_iso, bd in by_date_csv.items():
                if bd["tx"]:
                    patch: dict[str, Any] = {
                        "txForeignOiNet": bd["tx"].get("foreignOiNet"),
                        "txForeignTradeNet": bd["tx"].get("foreignTradeNet"),
                        "txTrustOiNet": bd["tx"].get("trustOiNet"),
                        "txDealerOiNet": bd["tx"].get("dealerOiNet"),
                    }
                    if bd["mtx"]:
                        patch["mtxRetailNet"] = -(bd["mtx"].get("foreignOiNet", 0) + bd["mtx"].get("trustOiNet", 0) + bd["mtx"].get("dealerOiNet", 0))
                    if bd["tmf"]:
                        patch["tmfRetailNet"] = -(bd["tmf"].get("foreignOiNet", 0) + bd["tmf"].get("trustOiNet", 0) + bd["tmf"].get("dealerOiNet", 0))
                    merge_day(d_iso, patch)
            if by_date_csv:
                time.sleep(0.8)

        fi_rows = _safe_get_taifex_rows("https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate")
        if not fi_rows:
            # Dual-source fallback: official TAIFEX CSV download
            fi_rows = _fetch_taifex_fut_insti_csv(ref_dt - timedelta(days=5), ref_dt)
            if fi_rows:
                # Keep only the latest trading date from fallback rows
                valid_ds = sorted({_roc_or_ymd_to_iso(r.get("Date", "")) for r in fi_rows if _roc_or_ymd_to_iso(r.get("Date", ""))})
                if valid_ds:
                    newest_d = valid_ds[-1]
                    fi_rows = [r for r in fi_rows if _roc_or_ymd_to_iso(r.get("Date", "")) == newest_d]
                    print(f"[INFO] TAIFEX FutInsti recovered via official CSV fallback ({newest_d}).")

        time.sleep(1.2)
        df_rows = _safe_get_taifex_rows("https://openapi.taifex.com.tw/v1/DailyMarketReportFut")
        df_date = ""
        oi_by_code = {"TX": 0, "MTX": 0, "TMF": 0}
        for r in df_rows:
            c = str(r.get("Contract") or r.get("契約") or "").strip()
            if c not in oi_by_code:
                continue
            cm = str(r.get("ContractMonth(Week)") or r.get("到期月份(週別)") or "")
            if "/" in cm:
                continue
            sess = str(r.get("TradingSession") or r.get("交易時段") or "").strip()
            if sess != "一般":
                continue
            oi_val = to_float(r.get("OpenInterest") or r.get("未沖銷契約數"))
            if oi_val > 0:
                oi_by_code[c] += int(round(oi_val))
                if not df_date:
                    df_date = _roc_or_ymd_to_iso(r.get("Date") or r.get("交易日期") or "")

        fut_date = ""
        fut_data: dict[str, dict[str, int]] = {"tx": {}, "mtx": {}, "tmf": {}}
        for r in fi_rows:
            ck = cname_map.get(str(r.get("ContractCode") or r.get("商品名稱") or "").strip())
            rk = role_map.get(str(r.get("Item") or r.get("身份別") or "").strip())
            if not ck or not rk:
                continue
            if not fut_date:
                fut_date = _roc_or_ymd_to_iso(r.get("Date") or r.get("日期") or "")
            fut_data[ck][f"{rk}OiNet"] = int(round(to_float(r.get("OpenInterest(Net)") or r.get("多空未平倉口數淨額"))))
            fut_data[ck][f"{rk}OiLong"] = int(round(to_float(r.get("OpenInterest(Long)") or r.get("多方未平倉口數"))))
            fut_data[ck][f"{rk}OiShort"] = int(round(to_float(r.get("OpenInterest(Short)") or r.get("空方未平倉口數"))))
            fut_data[ck][f"{rk}TradeNet"] = int(round(to_float(r.get("TradingVolume(Net)") or r.get("多空交易口數淨額"))))

        # Dual-source fallback for TX/MTX/TMF daily total OI (recovers mtxRetailRatio / tmfRetailRatio when OpenAPI rate-limits)
        recent_dates_oi = sorted(hist_map.keys())[-10:]
        has_recent_oi_gaps = any(
            hist_map[d].get("mtxRetailNet") is not None and hist_map[d].get("mtxRetailRatio") is None
            for d in recent_dates_oi
        )
        need_oi_csv = (
            oi_by_code["MTX"] <= 0
            or (fut_date and df_date and df_date != fut_date)
            or has_recent_oi_gaps
        )
        if need_oi_csv:
            csv_oi_by_date = _fetch_taifex_fut_daily_oi_csv(
                ref_dt - timedelta(days=18 if has_recent_oi_gaps else 5),
                ref_dt,
            )
            if csv_oi_by_date:
                for d_iso, c_oi in csv_oi_by_date.items():
                    oi_patch: dict[str, Any] = {}
                    if c_oi.get("TX", 0) > 0:
                        oi_patch["txTotalOI"] = c_oi["TX"]
                    if c_oi.get("MTX", 0) > 0:
                        oi_patch["mtxTotalOI"] = c_oi["MTX"]
                        rm_net = hist_map.get(d_iso, {}).get("mtxRetailNet")
                        if rm_net is not None:
                            oi_patch["mtxRetailRatio"] = round((float(rm_net) / c_oi["MTX"]) * 100.0, 2)
                    if c_oi.get("TMF", 0) > 0:
                        oi_patch["tmfTotalOI"] = c_oi["TMF"]
                        rt_net = hist_map.get(d_iso, {}).get("tmfRetailNet")
                        if rt_net is not None:
                            oi_patch["tmfRetailRatio"] = round((float(rt_net) / c_oi["TMF"]) * 100.0, 2)
                    if oi_patch:
                        merge_day(d_iso, oi_patch)
                pick_oi_d = fut_date if (fut_date and fut_date in csv_oi_by_date) else sorted(csv_oi_by_date.keys())[-1]
                if pick_oi_d and (oi_by_code["MTX"] <= 0 or (fut_date and df_date != fut_date)):
                    oi_by_code = dict(csv_oi_by_date[pick_oi_d])
                    df_date = pick_oi_d
                    print(f"[INFO] TAIFEX FutDailyOI recovered via official futDataDown CSV fallback ({pick_oi_d}).")

        target_fut_date = fut_date or df_date
        if target_fut_date and fut_data["tx"]:
            day_f: dict[str, Any] = {
                "txForeignOiNet": fut_data["tx"].get("foreignOiNet"),
                "txForeignTradeNet": fut_data["tx"].get("foreignTradeNet"),
                "txTrustOiNet": fut_data["tx"].get("trustOiNet"),
                "txDealerOiNet": fut_data["tx"].get("dealerOiNet"),
            }
            same_oi_day = (not df_date) or (df_date == target_fut_date)
            if same_oi_day and oi_by_code["TX"] > 0:
                day_f["txTotalOI"] = oi_by_code["TX"]
            if fut_data["mtx"]:
                retail_mtx = -(
                    fut_data["mtx"].get("foreignOiNet", 0)
                    + fut_data["mtx"].get("trustOiNet", 0)
                    + fut_data["mtx"].get("dealerOiNet", 0)
                )
                day_f["mtxRetailNet"] = retail_mtx
                mtx_oi = oi_by_code["MTX"] if (same_oi_day and oi_by_code["MTX"] > 0) else hist_map.get(target_fut_date, {}).get("mtxTotalOI", 0)
                if mtx_oi and mtx_oi > 0:
                    day_f["mtxTotalOI"] = mtx_oi
                    day_f["mtxRetailRatio"] = round((retail_mtx / mtx_oi) * 100.0, 2)
            if fut_data["tmf"]:
                retail_tmf = -(
                    fut_data["tmf"].get("foreignOiNet", 0)
                    + fut_data["tmf"].get("trustOiNet", 0)
                    + fut_data["tmf"].get("dealerOiNet", 0)
                )
                day_f["tmfRetailNet"] = retail_tmf
                tmf_oi = oi_by_code["TMF"] if (same_oi_day and oi_by_code["TMF"] > 0) else hist_map.get(target_fut_date, {}).get("tmfTotalOI", 0)
                if tmf_oi and tmf_oi > 0:
                    day_f["tmfTotalOI"] = tmf_oi
                    day_f["tmfRetailRatio"] = round((retail_tmf / tmf_oi) * 100.0, 2)
            merge_day(target_fut_date, day_f)
            status["taifex_fut"] = True
        else:
            status["taifex_fut"] = False
    except Exception as exc:
        print(f"[WARN] TAIFEX futures OI failed: {exc}")
        status["taifex_fut"] = False

    # 7. TAIFEX Put/Call Ratio (returns ~23 trading days at once!)
    try:
        time.sleep(1.2)
        pc_rows = _safe_get_taifex_rows("https://openapi.taifex.com.tw/v1/PutCallRatio")
        pc_ok = False
        for r in pc_rows:
            iso = _roc_or_ymd_to_iso(r.get("Date") or r.get("日期") or "")
            if not iso:
                continue
            oi_ratio = round(to_float(r.get("PutCallOIRatio%") or r.get("買賣權未平倉量比率%")), 2)
            vol_ratio = round(to_float(r.get("PutCallVolumeRatio%") or r.get("買賣權成交量比率%")), 2)
            if oi_ratio > 0:
                merge_day(iso, {
                    "pcOiRatio": oi_ratio,
                    "pcVolRatio": vol_ratio,
                    "putOI": int(round(to_float(r.get("PutOI") or r.get("賣權未平倉量")))),
                    "callOI": int(round(to_float(r.get("CallOI") or r.get("買權未平倉量")))),
                })
                pc_ok = True
        status["taifex_pc"] = pc_ok
    except Exception as exc:
        print(f"[WARN] TAIFEX PutCallRatio failed: {exc}")
        status["taifex_pc"] = False

    # 8. TAIFEX TXO Options Institutional CALL / PUT OI (with official callsAndPutsDateDown CSV fallback)
    try:
        time.sleep(1.2)
        ocp_rows = _safe_get_taifex_rows("https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfCallsAndPutsBytheDate")
        recent_dates_opt = sorted(hist_map.keys())[-10:]
        has_recent_opt_gaps = any(
            hist_map[d].get("txForeignOiNet") is not None and hist_map[d].get("txoForeignCallOiNet") is None
            for d in recent_dates_opt
        )
        all_ocp_rows: list[dict[str, Any]] = []
        if not ocp_rows or has_recent_opt_gaps:
            csv_ocp_rows = _fetch_taifex_opt_cp_csv(
                ref_dt - timedelta(days=18 if has_recent_opt_gaps else 5),
                ref_dt,
            )
            if csv_ocp_rows:
                all_ocp_rows.extend(csv_ocp_rows)
                if not ocp_rows:
                    print(f"[INFO] TAIFEX TXO options recovered via official callsAndPutsDateDown CSV fallback ({len(csv_ocp_rows)} rows).")
        if ocp_rows:
            all_ocp_rows.extend(ocp_rows)

        by_txo_date: dict[str, dict[str, Any]] = {}
        for r in all_ocp_rows:
            if str(r.get("ContractCode") or r.get("商品名稱") or "").strip() != "臺指選擇權":
                continue
            if str(r.get("Item") or r.get("身份別") or "").strip() != "外資及陸資":
                continue
            cp = str(r.get("CallPut") or r.get("買賣權別") or r.get("權別") or "").strip().upper()
            d_iso = _roc_or_ymd_to_iso(r.get("Date") or r.get("日期") or "")
            if not d_iso:
                continue
            tf = by_txo_date.setdefault(d_iso, {})
            if cp in ("CALL", "買權"):
                tf["txoForeignCallOiNet"] = int(round(to_float(r.get("OpenInterest(Net)") or r.get("未平倉口數買賣淨額") or r.get("多空未平倉口數淨額"))))
                tf["txoForeignCallValYi"] = round(
                    to_float(r.get("ContractValueofOpenInterest(Net)(Thousands)") or r.get("未平倉契約金額買賣淨額(千元)") or r.get("多空未平倉契約金額淨額(千元)")) / 100000.0,
                    2,
                )
            elif cp in ("PUT", "賣權"):
                tf["txoForeignPutOiNet"] = int(round(to_float(r.get("OpenInterest(Net)") or r.get("未平倉口數買賣淨額") or r.get("多空未平倉口數淨額"))))
                tf["txoForeignPutValYi"] = round(
                    to_float(r.get("ContractValueofOpenInterest(Net)(Thousands)") or r.get("未平倉契約金額買賣淨額(千元)") or r.get("多空未平倉契約金額淨額(千元)")) / 100000.0,
                    2,
                )
        for d_iso, tf in sorted(by_txo_date.items()):
            if tf:
                merge_day(d_iso, tf)
        status["taifex_opt"] = bool(by_txo_date)
    except Exception as exc:
        print(f"[WARN] TAIFEX TXO options failed: {exc}")
        status["taifex_opt"] = False

    # 9. TAIFEX Daily Foreign Exchange Rates (auto handles both UTF-8-BOM CSV & JSON + Yahoo TWD=X fallback!)
    try:
        time.sleep(1.2)
        fx_rows = _safe_get_taifex_rows("https://openapi.taifex.com.tw/v1/DailyForeignExchangeRates")
        fx_ok = False
        for r in fx_rows:
            iso = _roc_or_ymd_to_iso(r.get("日期") or r.get("Date") or "")
            usd_twd = 0.0
            for k, v in r.items():
                ks = str(k or "").strip()
                if ks in ("美元_新台幣(匯率)", "美元／新台幣", "USD/NTD", "USD/TWD") or ("美元" in ks and "新台幣" in ks):
                    usd_twd = to_float(v)
                    if usd_twd > 10:
                        break
            if iso and usd_twd > 10:
                merge_day(iso, {"usdTwd": round(usd_twd, 3)})
                fx_ok = True
        if not fx_ok:
            # Fallback to Yahoo TWD=X if already fetched
            yfx = next((x for x in (us_snap.get("symbols") or []) if x.get("symbol") == "TWD=X" and (x.get("price") or 0) > 10), None)
            if yfx:
                merge_day(trade_date_iso, {"usdTwd": round(float(yfx["price"]), 3)})
                fx_ok = True
                print(f"[INFO] FX USD/TWD recovered via TWD=X fallback ({yfx['price']}).")
        status["taifex_fx"] = fx_ok
    except Exception as exc:
        print(f"[WARN] TAIFEX FX failed: {exc}")
        status["taifex_fx"] = False

    # 10. TAIFEX Top-10 Specific Institutional Traders Futures OI (CSV primary -> OpenAPI fallback; newer date wins)
    try:
        csv_large_rows = _fetch_taifex_large_traders_csv(ref_dt)
        by_large_date = _parse_taifex_large_traders_rows(csv_large_rows)
        newest_csv_date = max(by_large_date.keys()) if by_large_date else ""
        if not by_large_date or newest_csv_date < trade_date_iso:
            time.sleep(1.2)
            oa_large_rows = _safe_get_taifex_rows("https://openapi.taifex.com.tw/v1/OpenInterestOfLargeTradersFutures")
            oa_parsed = _parse_taifex_large_traders_rows(oa_large_rows)
            for d_iso, rec in oa_parsed.items():
                if d_iso not in by_large_date:
                    by_large_date[d_iso] = rec
            if oa_parsed and not csv_large_rows:
                print(f"[INFO] TAIFEX Top-10 Specific Traders recovered via OpenAPI fallback ({len(oa_parsed)}d).")
        for d_iso, rec in sorted(by_large_date.items()):
            if rec:
                merge_day(d_iso, rec)
        status["taifex_large"] = bool(by_large_date)
    except Exception as exc:
        print(f"[WARN] TAIFEX Top-10 Specific Traders failed: {exc}")
        status["taifex_large"] = False

    # Keep rolling 90 most recent trading days (supports 60-day RS excess return vs TAIEX)
    sorted_dates = sorted(hist_map.keys())[-90:]
    history_list = [hist_map[d] for d in sorted_dates]
    prev_tx_f = None
    prev_fx = None
    for row in history_list:
        cur_tx_f = row.get("txForeignOiNet")
        if cur_tx_f is not None and prev_tx_f is not None:
            row["txForeignOiChg"] = int(cur_tx_f) - int(prev_tx_f)
        if cur_tx_f is not None:
            prev_tx_f = int(cur_tx_f)
        cur_fx = row.get("usdTwd")
        if cur_fx is not None and prev_fx is not None:
            row["usdTwdChg"] = round(float(cur_fx) - float(prev_fx), 3)
        if cur_fx is not None:
            prev_fx = float(cur_fx)

    # Latest consolidated snapshot (pick newest available value per metric in case 14:30/16:30/21:30 release at different times)
    latest_date = trade_date_iso
    if sorted_dates:
        # Prefer newest date that has core index or futures data
        core_dates = [d for d in sorted_dates if hist_map[d].get("taiex") or hist_map[d].get("txForeignOiNet")]
        latest_date = core_dates[-1] if core_dates else sorted_dates[-1]

    latest: dict[str, Any] = {"date": latest_date}
    if latest_date in hist_map:
        latest.update(hist_map[latest_date])
    # Carry-forward margin balance/FX if intraday run (e.g. 14:30/16:30) precedes 21:30 credit release
    field_dates: dict[str, str] = {}
    for key in [
        "taiex", "otc", "twseInstTotalYi", "otcInstTotalYi", "marginBalYi",
        "txForeignOiNet", "mtxRetailRatio", "pcOiRatio", "txoForeignCallOiNet",
        "top10SpecNearNet", "usdTwd",
    ]:
        for d in reversed(sorted_dates):
            if hist_map[d].get(key) is not None:
                field_dates[key] = d
                if latest.get(key) is None:
                    # Copy related group of keys from that newest available day
                    group_map = {
                        "taiex": ["taiex", "taiexChg", "taiexPct", "taiexTurnoverYi"],
                        "otc": ["otc", "otcChg", "otcPct"],
                        "twseInstTotalYi": ["twseForeignYi", "twseTrustYi", "twseDealerSelfYi", "twseDealerHedgeYi", "twseDealerYi", "twseInstTotalYi"],
                        "otcInstTotalYi": ["otcForeignYi", "otcTrustYi", "otcDealerSelfYi", "otcDealerHedgeYi", "otcDealerYi", "otcInstTotalYi"],
                        "marginBalYi": ["marginBalYi", "marginChgYi", "marginLots", "marginLotsChg", "shortLots", "shortLotsChg"],
                        "txForeignOiNet": ["txTotalOI", "txForeignOiNet", "txForeignOiChg", "txForeignTradeNet", "txTrustOiNet", "txDealerOiNet"],
                        "mtxRetailRatio": ["mtxTotalOI", "mtxRetailNet", "mtxRetailRatio", "tmfTotalOI", "tmfRetailNet", "tmfRetailRatio"],
                        "pcOiRatio": ["pcOiRatio", "pcVolRatio", "putOI", "callOI"],
                        "txoForeignCallOiNet": ["txoForeignCallOiNet", "txoForeignCallValYi", "txoForeignPutOiNet", "txoForeignPutValYi"],
                        "top10SpecNearNet": ["top10SpecNearNet", "top10SpecAllNet", "top5SpecNearNet", "top10SpecNearBuy", "top10SpecNearSell"],
                        "usdTwd": ["usdTwd", "usdTwdChg"],
                    }
                    for gk in group_map[key]:
                        if hist_map[d].get(gk) is not None:
                            latest[gk] = hist_map[d][gk]
                break

    out_payload = {
        "version": "6.0",
        "trade_date": latest_date,
        "updated_at": datetime.now(TZ_TW).isoformat(timespec="seconds"),
        "is_demo": False,
        "source_status": status,
        "field_dates": field_dates,
        "latest": latest,
        "us_market": us_snap,
        "history": history_list,
    }
    _atomic_write_json(macro_path, out_payload)
    ok_cnt = sum(1 for v in status.values() if v)
    print(f"[INFO] macro.json saved: {len(history_list)}d history, {ok_cnt}/{len(status)} TW feeds ok, {len(us_snap.get('symbols', []))} US symbols.")
    return out_payload



# ─────────────────────────────────────────────────────────────────────────────
# v6.6 每日稀缺資料冷備份（VIP 分點／注意處置／總經期權／重訊新聞／全市場精簡行情／集保週快照）
# 存檔路徑：
#   data/archive/YYYY-MM/YYYY-MM-DD.json.gz  （每交易日最多 1 份，gzip level 9 + mtime=0）
#   data/archive/tdcc/YYYYMMDD.json.gz       （每週集保 400/1000 張大戶快照，每週只存 1 份不重複）
#   data/archive/index.json                  （輕量目錄，含天數、檔案大小、SHA-256、結算狀態）
# ─────────────────────────────────────────────────────────────────────────────
ARCHIVE_SCHEMA_VERSION = "1.0"
ARCHIVE_STOCK_COLS = [
    "code", "name", "market", "sector",
    "o", "h", "l", "c", "chg", "pct", "vol", "turn",
    "pe", "yld", "pb",
    "f", "t", "d", "inst",
    "mb", "mc", "sb", "sc",
    "dtLots", "dtRatio",
    "vipCnt", "vipNet",
    "big400Pct", "big1000Pct", "holders",
    "revYm", "revYi", "revMom", "revYoy", "revCumYoy",
]


def _write_deterministic_gzip(target_path: Path, raw_bytes: bytes) -> int:
    """以 gzip compresslevel=9 與固定 mtime=0 寫入，確保相同內容產生完全一致的二進位檔。"""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=buf, mtime=0) as gz:
        gz.write(raw_bytes)
    gz_bytes = buf.getvalue()
    tmp_path = target_path.with_suffix(target_path.suffix + ".tmp")
    tmp_path.write_bytes(gz_bytes)
    tmp_path.replace(target_path)
    return len(gz_bytes)


def _load_json_safe(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] Could not read {path.name} for archive: {exc}")
        return None


def _pack_stock_row(s: dict[str, Any]) -> list[Any]:
    return [
        s.get("code", ""),
        s.get("name", ""),
        s.get("market", ""),
        s.get("sector", ""),
        s.get("open", 0.0),
        s.get("high", 0.0),
        s.get("low", 0.0),
        s.get("close", 0.0),
        s.get("change", 0.0),
        s.get("changePct", 0.0),
        s.get("volume", 0),
        s.get("turnover", 0.0),
        s.get("pe", 0.0),
        s.get("yield", 0.0),
        s.get("pb", 0.0),
        s.get("foreign", 0),
        s.get("trust", 0),
        s.get("dealer", 0),
        s.get("instTotal", 0),
        s.get("marginBalance", 0),
        s.get("marginChg", 0),
        s.get("shortBalance", 0),
        s.get("shortChg", 0),
        s.get("dayTradeLots", 0),
        s.get("dayTradeRatio", 0.0),
        s.get("vipBuyCount", 0),
        s.get("vipNetLots", 0),
        s.get("big400Pct", 0.0),
        s.get("big1000Pct", 0.0),
        s.get("holders", 0),
        s.get("revYm", ""),
        s.get("revYi", 0.0),
        s.get("revMom", 0.0),
        s.get("revYoy", 0.0),
        s.get("revCumYoy", 0.0),
    ]


def _archive_tdcc_weeks(data_dir: Path, archive_root: Path) -> tuple[str, list[str], int]:
    """將 tdcc_history.json 內尚未封存的每一週分別壓縮至 data/archive/tdcc/<week>.json.gz（每週僅存一次）。"""
    tdcc_dir = archive_root / "tdcc"
    tdcc_raw = _load_json_safe(data_dir / "tdcc_history.json")
    latest_week = ""
    if isinstance(tdcc_raw, dict):
        raw_weeks = [str(w).strip() for w in (tdcc_raw.get("weeks") or []) if str(w).strip()]
        week_pairs: list[tuple[str, str]] = []  # (compact_8digit, raw_key)
        for rw in raw_weeks:
            compact = rw.replace("-", "").replace("/", "")
            if re.match(r"^\d{8}$", compact):
                week_pairs.append((compact, rw))
        series = tdcc_raw.get("series") or {}
        if week_pairs and isinstance(series, dict):
            week_pairs = sorted(dict(week_pairs).items())
            latest_week = week_pairs[-1][0]
            for wk, raw_wk in week_pairs:
                out_file = tdcc_dir / f"{wk}.json.gz"
                if out_file.exists():
                    continue
                wk_map: dict[str, list[Any]] = {}
                for code, entry in series.items():
                    if isinstance(entry, dict):
                        val = entry.get(raw_wk) if raw_wk in entry else entry.get(wk)
                        if val is not None:
                            wk_map[code] = val
                if not wk_map:
                    continue
                wk_payload = {
                    "schema_version": ARCHIVE_SCHEMA_VERSION,
                    "week": wk,
                    "cols": ["big400Pct", "big1000Pct", "holders"],
                    "count": len(wk_map),
                    "series": dict(sorted(wk_map.items())),
                }
                raw = json.dumps(wk_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                sz = _write_deterministic_gzip(out_file, raw)
                print(f"[ARCHIVE] Saved weekly TDCC snapshot {wk} ({len(wk_map)} symbols, {sz:,} bytes)")

    stored_weeks: list[str] = []
    tdcc_bytes = 0
    if tdcc_dir.exists():
        for fp in sorted(tdcc_dir.glob("*.json.gz")):
            stem = fp.name[:-8]
            if re.match(r"^\d{8}$", stem):
                stored_weeks.append(stem)
                tdcc_bytes += fp.stat().st_size
    if not latest_week and stored_weeks:
        latest_week = stored_weeks[-1]
    return latest_week, stored_weeks, tdcc_bytes


def save_daily_archive(
    data_dir: Path,
    *,
    only_if_missing: bool = False,
    force: bool = False,
    settled: bool | None = None,
    reason: str = "settled",
) -> dict[str, Any] | None:
    """
    將目前 data/ 內的盤後稀缺資料打包為單日壓縮冷備份：
      data/archive/YYYY-MM/YYYY-MM-DD.json.gz
    並更新 data/archive/index.json。

    防 Git 膨脹機制：
      1. 僅在內容 SHA-256（不含 archived_at）有變動、或 settled 由 False 升級為 True、或 force=True 時才寫入 .gz。
      2. 若 only_if_missing=True（例如覆寫前搶救前一日未封存資料），檔案已存在即直接略過。
      3. 拒存示範資料（is_demo=True）或日期格式不合法之快照。
    """
    stocks_payload = _load_json_safe(data_dir / "stocks.json")
    if not isinstance(stocks_payload, dict) or stocks_payload.get("is_demo"):
        print("[ARCHIVE] Skip: data/stocks.json missing or demo data.")
        return None

    trade_date = str(stocks_payload.get("trade_date") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", trade_date):
        print(f"[ARCHIVE] Skip: invalid trade_date={trade_date!r}.")
        return None

    stocks_list = stocks_payload.get("stocks") or []
    if not isinstance(stocks_list, list) or not stocks_list:
        print("[ARCHIVE] Skip: stocks list empty.")
        return None

    archive_root = data_dir / "archive"
    ym = trade_date[:7]
    rel_file = f"{ym}/{trade_date}.json.gz"
    target_path = archive_root / rel_file
    index_path = archive_root / "index.json"

    if only_if_missing and target_path.exists():
        return None

    # 1. 集保週快照（每週獨立存一次，不重複塞進每日檔）
    latest_tdcc_week, stored_tdcc_weeks, tdcc_bytes = _archive_tdcc_weeks(data_dir, archive_root)

    # 2. VIP 分點完整原始資料（最稀缺）
    brokers_raw = _load_json_safe(data_dir / "brokers.json")
    brokers_clean: dict[str, Any] = {}
    broker_date = ""
    broker_branches = 0
    if isinstance(brokers_raw, dict) and not brokers_raw.get("is_demo"):
        branches = brokers_raw.get("branches") or []
        broker_date = str(brokers_raw.get("trade_date") or "").strip()
        broker_branches = len(branches)
        brokers_clean = {
            "trade_date": broker_date,
            "unit": brokers_raw.get("unit", "張"),
            "branches": branches,
        }

    # 3. 注意／處置股完整公告文字 + 全市場精簡欄位（依 code 排序以確保雜湊穩定）
    notice_dict: dict[str, str] = {}
    disposal_dict: dict[str, str] = {}
    etf_nav_dict: dict[str, list[float | None]] = {}
    packed_stocks: list[list[Any]] = []
    for s in sorted(stocks_list, key=lambda x: str(x.get("code", ""))):
        code = str(s.get("code", "")).strip()
        if not code:
            continue
        packed_stocks.append(_pack_stock_row(s))
        if s.get("isNotice"):
            notice_dict[code] = str(s.get("noticeInfo") or "")
        if s.get("isDisposal"):
            disposal_dict[code] = str(s.get("disposalInfo") or "")
        if code.startswith("00") and to_float(s.get("etfNav")) > 0:
            prem_opt = to_float_opt(s.get("etfPremium"))
            etf_nav_dict[code] = [round(to_float(s.get("etfNav")), 4), round(prem_opt, 4) if prem_opt is not None else None]

    # 4. 總經＆期權未平倉＆美股隔夜（僅存當日快照，不重複 60 日 history）
    macro_raw = _load_json_safe(data_dir / "macro.json")
    macro_snap: dict[str, Any] = {}
    if isinstance(macro_raw, dict) and not macro_raw.get("is_demo"):
        # 若 history 中有精準對應 trade_date 的列也一併保留
        day_row = None
        for hrow in (macro_raw.get("history") or []):
            if isinstance(hrow, dict) and hrow.get("date") == trade_date:
                day_row = hrow
                break
        macro_snap = {
            "trade_date": macro_raw.get("trade_date", ""),
            "source_status": macro_raw.get("source_status") or {},
            "field_dates": macro_raw.get("field_dates") or {},
            "day": day_row if day_row is not None else (macro_raw.get("latest") or {}),
            "latest": macro_raw.get("latest") or {},
            "us_market": macro_raw.get("us_market") or {},
        }

    # 5. 當日重訊（MOPS）與財經 RSS 標題（只收 date == trade_date，避免 7 日滾動重複備份）
    news_raw = _load_json_safe(data_dir / "news.json")
    mops_day: list[dict[str, Any]] = []
    rss_day: list[dict[str, Any]] = []
    if isinstance(news_raw, dict):
        mops_day = [it for it in (news_raw.get("mops") or []) if isinstance(it, dict) and str(it.get("date") or "") == trade_date]
        rss_day = [it for it in (news_raw.get("rss") or []) if isinstance(it, dict) and str(it.get("date") or "") == trade_date]

    now_tw = datetime.now(TZ_TW)
    if settled is None:
        is_settled = (now_tw.strftime("%Y-%m-%d") > trade_date) or (now_tw.hour >= 20)
    else:
        is_settled = bool(settled)

    # 計算內容雜湊（排除 archived_at 時間戳，確保相同資料不重複寫檔）
    core_payload = {
        "schema_version": ARCHIVE_SCHEMA_VERSION,
        "trade_date": trade_date,
        "settled": is_settled,
        "counts": {
            "stocks": len(packed_stocks),
            "broker_branches": broker_branches,
            "notice": len(notice_dict),
            "disposal": len(disposal_dict),
            "mops": len(mops_day),
            "rss": len(rss_day),
            "etf_nav": len(etf_nav_dict),
        },
        "tdcc_week": latest_tdcc_week,
        "brokers": brokers_clean,
        "notice": notice_dict,
        "disposal": disposal_dict,
        "macro": macro_snap,
        "news": {"mops": mops_day, "rss": rss_day},
        "etf_nav": etf_nav_dict,
        "stock_cols": ARCHIVE_STOCK_COLS,
        "stocks": packed_stocks,
    }
    core_bytes = json.dumps(core_payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    content_sha = hashlib.sha256(core_bytes).hexdigest()[:16]

    # 載入既有 index.json 檢查是否完全無異動
    old_index = _load_json_safe(index_path)
    days_map: dict[str, dict[str, Any]] = {}
    if isinstance(old_index, dict):
        for item in (old_index.get("days") or []):
            if isinstance(item, dict) and item.get("date"):
                days_map[str(item["date"])] = item

    prev_meta = days_map.get(trade_date)
    if (
        not force
        and target_path.exists()
        and isinstance(prev_meta, dict)
        and prev_meta.get("sha256") == content_sha
        and (bool(prev_meta.get("settled")) or not is_settled)
    ):
        print(f"[ARCHIVE] Unchanged for {trade_date} (sha={content_sha}); skipped rewrite.")
        return prev_meta

    archived_at = now_tw.isoformat(timespec="seconds")
    full_payload = {
        "archived_at": archived_at,
        "sha256": content_sha,
        **core_payload,
    }
    raw_bytes = json.dumps(full_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz_size = _write_deterministic_gzip(target_path, raw_bytes)
    ratio = (gz_size / len(raw_bytes) * 100.0) if raw_bytes else 0.0

    meta = {
        "date": trade_date,
        "file": rel_file,
        "bytes": gz_size,
        "raw_bytes": len(raw_bytes),
        "sha256": content_sha,
        "stocks": len(packed_stocks),
        "broker_date": broker_date,
        "broker_branches": broker_branches,
        "notice": len(notice_dict),
        "disposal": len(disposal_dict),
        "mops": len(mops_day),
        "rss": len(rss_day),
        "settled": is_settled,
        "tdcc_week": latest_tdcc_week,
        "reason": reason,
        "archived_at": archived_at,
    }
    days_map[trade_date] = meta

    # 同步掃描磁碟確保 index 不含已手動刪除的幽靈條目
    valid_days: list[dict[str, Any]] = []
    daily_bytes = 0
    for d_key in sorted(days_map.keys()):
        entry = days_map[d_key]
        fp = archive_root / str(entry.get("file") or f"{d_key[:7]}/{d_key}.json.gz")
        if fp.exists():
            entry["bytes"] = fp.stat().st_size
            daily_bytes += entry["bytes"]
            valid_days.append(entry)

    index_payload = {
        "schema_version": ARCHIVE_SCHEMA_VERSION,
        "updated_at": archived_at,
        "total_days": len(valid_days),
        "first_date": valid_days[0]["date"] if valid_days else "",
        "last_date": valid_days[-1]["date"] if valid_days else "",
        "daily_bytes": daily_bytes,
        "tdcc_bytes": tdcc_bytes,
        "total_bytes": daily_bytes + tdcc_bytes,
        "tdcc_weeks": stored_tdcc_weeks,
        "days": valid_days,
    }
    index_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(index_path, index_payload, indent=2)
    print(
        f"[ARCHIVE] Saved {rel_file}: {gz_size:,} bytes (raw {len(raw_bytes):,}, {ratio:.1f}%), "
        f"stocks={len(packed_stocks)}, brokers={broker_branches}({broker_date}), "
        f"mops={len(mops_day)}, rss={len(rss_day)}, settled={is_settled}, reason={reason}"
    )
    return meta


def _safety_archive_previous_day(data_dir: Path, incoming_trade_date: str) -> None:
    """覆寫 data/ 前檢查：若既有 stocks.json 屬於更早交易日且尚未封存，先搶救存檔避免漏天。"""
    prev_sp = _load_json_safe(data_dir / "stocks.json")
    if not isinstance(prev_sp, dict) or prev_sp.get("is_demo"):
        return
    prev_date = str(prev_sp.get("trade_date") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", prev_date):
        return
    if prev_date < incoming_trade_date:
        target = data_dir / "archive" / prev_date[:7] / f"{prev_date}.json.gz"
        if not target.exists():
            print(f"[ARCHIVE] Previous day {prev_date} not yet archived before writing {incoming_trade_date}; saving now...")
            save_daily_archive(data_dir, only_if_missing=True, settled=True, reason="pre_overwrite_catchup")


def main() -> None:
    ap = argparse.ArgumentParser(description="TW-Screener v7.8 Daily Fetch, Quarterly Fundamentals & Cold Archive")
    ap.add_argument("--news-only", action="store_true", help="Refresh official MOPS announcements, RSS news & US overnight macro (fast pre-market run)")
    ap.add_argument("--macro-only", action="store_true", help="Only refresh Taiwan macro, TAIFEX futures/options OI & US overnight snapshot (data/macro.json)")
    ap.add_argument("--archive", action="store_true", help="Write/update compressed daily cold archive (data/archive/YYYY-MM/YYYY-MM-DD.json.gz) after full fetch")
    ap.add_argument("--archive-only", action="store_true", help="Archive current data/*.json snapshot immediately without scraping live APIs")
    ap.add_argument("--force-archive", action="store_true", help="Force rewriting today's .json.gz archive even if content SHA-256 is unchanged")
    ap.add_argument("--force-sbl", action="store_true", help="Force fetching TWSE/TPEx SBL short-sell balance regardless of TW time gate")
    ap.add_argument("--force-fundamentals", action="store_true", help="Force refreshing weekly-cached TWSE/TPEx quarterly fundamentals (EPS & three margins)")
    args = ap.parse_args()

    data_dir = Path(__file__).resolve().parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    if args.archive_only:
        meta = save_daily_archive(data_dir, only_if_missing=False, force=args.force_archive, reason="manual_archive_only")
        if meta:
            print(f"[OK] Archive-only complete: {meta['file']} ({meta['bytes']:,} bytes).")
        else:
            print("[WARN] Archive-only skipped (no valid non-demo data/stocks.json found).")
        return

    if args.news_only:
        stocks_path = data_dir / "stocks.json"
        sym_list: list[tuple[str, str]] = []
        if stocks_path.exists():
            try:
                sp = json.loads(stocks_path.read_text(encoding="utf-8"))
                sym_list = [(str(x.get("code", "")), str(x.get("name", ""))) for x in (sp.get("stocks") or [])]
            except Exception:
                sym_list = []
        counts = fetch_mops_announcements_and_news(sym_list, data_dir)
        try:
            td_guess = datetime.now(TZ_TW).strftime("%Y-%m-%d")
            fetch_and_update_macro(td_guess, data_dir, us_only=True)
        except Exception as exc:
            print(f"[WARN] Pre-market US macro refresh skipped: {exc}")
        print(f"[OK] Pre-market news + US macro refresh done (matched symbols={len(counts)}).")
        return

    if args.macro_only:
        td_ref = datetime.now(TZ_TW).strftime("%Y-%m-%d")
        stocks_path = data_dir / "stocks.json"
        if stocks_path.exists():
            try:
                sp = json.loads(stocks_path.read_text(encoding="utf-8"))
                if sp.get("trade_date"):
                    td_ref = str(sp["trade_date"])
            except Exception:
                pass
        fetch_and_update_macro(td_ref, data_dir, us_only=False)
        print(f"[OK] Macro-only refresh done (ref_date={td_ref}).")
        return

    ind_map = fetch_industry_map()
    trade_date, twse_stocks, twse_meta = fetch_twse_stocks(ind_map)
    tpex_date, tpex_stocks, tpex_meta = fetch_tpex_stocks(ind_map, ref_trade_date=trade_date)
    all_stocks = twse_stocks + tpex_stocks

    # v7.0 核心行情完整性守門：任一主板異常短少時中止覆寫，完整保留前一份有效資料
    if len(twse_stocks) < 400 or len(tpex_stocks) < 200:
        raise RuntimeError(
            f"Core market quotes incomplete (TWSE={len(twse_stocks)}, TPEx={len(tpex_stocks)}); "
            "aborting overwrite to preserve previous valid data."
        )

    date_aligned = (not tpex_date) or (tpex_date == trade_date)
    if not date_aligned:
        print(f"[WARN] Cross-market date mismatch: TWSE={trade_date} vs TPEx={tpex_date} (marked partial in data_quality).")

    # v6.6 覆寫前安全網：若前一個交易日尚未封存（如昨晚 21:30 排程失敗），先立即搶救封存
    try:
        _safety_archive_previous_day(data_dir, trade_date)
    except Exception as exc:
        print(f"[WARN] Pre-overwrite archive safety net skipped: {exc}")

    # 先抓 VIP 分點，僅於基準日與大盤同步時才合入當日 K 線與 stocks.json（避免盤初把昨日分點混算進今日）
    brokers_payload, stock_vip_map = fetch_vip_brokers(trade_date)
    _atomic_write_json(data_dir / "brokers.json", brokers_payload)
    vip_aligned = bool(brokers_payload.get("date_aligned_with_market", True))
    aligned_vip_map = stock_vip_map if vip_aligned else {}

    history_days, hist_by_code = update_history_and_compute_momentum(
        trade_date,
        all_stocks,
        aligned_vip_map,
        data_dir,
        market_dates={"TWSE": trade_date, "TPEx": tpex_date or trade_date},
    )

    notice_map, disposal_map = fetch_notice_and_disposal()
    etf_div_map = fetch_etf_dividends_1y(trade_date)
    etf_nav_map = fetch_etf_nav_premium()
    rev_map = fetch_monthly_revenue()
    twse_daytrade_map = fetch_twse_day_trade(trade_date)
    tpex_daytrade_map = fetch_tpex_day_trade(tpex_date or trade_date)
    daytrade_map = {**twse_daytrade_map, **tpex_daytrade_map}

    # v7.6 上市／上櫃借券賣出餘額（官方 ~20:30 公布；時間閘門避免早班徒增延遲或混算前日）
    sbl_force = bool(args.force_sbl or os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch")
    sbl_due = should_fetch_sbl(trade_date, force_full=sbl_force)
    twse_sbl_map: dict[str, dict[str, Any]] = {}
    tpex_sbl_map: dict[str, dict[str, Any]] = {}
    if sbl_due:
        twse_sbl_map = fetch_twse_sbl(trade_date)
        tpex_sbl_map = fetch_tpex_sbl(tpex_date or trade_date)
    else:
        print(f"[INFO] SBL fetch deferred until >=20:00 TW (trade_date={trade_date}); sblAvailable=False.")
    sbl_map = {**twse_sbl_map, **tpex_sbl_map}

    tdcc_map = fetch_tdcc_big_holders(data_dir)
    try:
        fund_map, fund_meta = fetch_or_load_fundamentals(data_dir, force=bool(args.force_fundamentals))
    except Exception as exc:
        print(f"[WARN] Fundamentals fetch/load skipped (main pipeline unaffected): {exc}")
        fund_map = {}
        fund_meta = {"ok": False, "status": "unavailable", "fetched_live": False, "updated_at": "", "period": "", "count": 0, "quarters_stored": 0, "endpoints": {}}

    for s in all_stocks:
        code = s["code"]
        vip = aligned_vip_map.get(code)
        s["vipBuyBrokers"] = vip["buy"] if vip else []
        s["vipSellBrokers"] = vip["sell"] if vip else []
        s["vipBuyCount"] = len(vip["buy"]) if vip else 0
        s["vipNetLots"] = vip["netLots"] if vip else 0
        s["vipConcPct"] = round((s["vipNetLots"] / s["volume"]) * 100.0, 1) if (vip_aligned and s["volume"] > 0) else None

        s["isNotice"] = code in notice_map
        s["noticeInfo"] = notice_map.get(code, "")
        s["isDisposal"] = code in disposal_map
        s["disposalInfo"] = disposal_map.get(code, "")

        # 月營收 YoY / MoM
        rv = rev_map.get(code)
        if rv:
            s.update(rv)

        # 當沖比 (%)（v7.6 涵蓋上市 TWSE + 上櫃 TPEx）：嚴格區分「未公布 (None)」與「已公布但該股真實為 0」
        dt_feed_ok = bool(twse_daytrade_map) if s["market"] == "TWSE" else bool(tpex_daytrade_map)
        dt = daytrade_map.get(code)
        if dt and s["volume"] > 0:
            s["dayTradeLots"] = dt["dayTradeLots"]
            s["dayTradeRatio"] = round(min(100.0, (dt["dayTradeLots"] / s["volume"]) * 100.0), 1)
            s["dayTradeAvailable"] = True
        elif dt_feed_ok:
            s["dayTradeLots"] = 0
            s["dayTradeRatio"] = 0.0
            s["dayTradeAvailable"] = True
        else:
            s["dayTradeLots"] = None
            s["dayTradeRatio"] = None
            s["dayTradeAvailable"] = False

        # v7.6 借券賣出餘額與當日增減／還券（單位：張；嚴格同日，未達 20:00 或未公布時為 None）
        sbl_feed_ok = bool(twse_sbl_map) if s["market"] == "TWSE" else bool(tpex_sbl_map)
        sbl = sbl_map.get(code)
        if sbl:
            s["sblBalance"] = sbl["sblBalance"]
            s["sblChg"] = sbl["sblChg"]
            s["sblSell"] = sbl["sblSell"]
            s["sblReturn"] = sbl["sblReturn"]
            s["sblAvailable"] = True
        elif sbl_feed_ok:
            s["sblBalance"] = 0
            s["sblChg"] = 0
            s["sblSell"] = 0
            s["sblReturn"] = 0
            s["sblAvailable"] = True
        else:
            s["sblBalance"] = None
            s["sblChg"] = None
            s["sblSell"] = None
            s["sblReturn"] = None
            s["sblAvailable"] = False

        # 集保 400張 / 1000張 大戶持股比與週變化
        td = tdcc_map.get(code)
        if td:
            s.update(td)

        # v7.8 季財報 EPS 與三率（YTD 累計；ETF 或缺值一律 None，不偽裝成 0）
        fd = None if code.startswith("00") else fund_map.get(code)
        if isinstance(fd, dict):
            s["finPeriod"] = fd.get("finPeriod") or None
            s["epsYtd"] = fd.get("epsYtd")
            s["grossMargin"] = fd.get("grossMargin")
            s["opMargin"] = fd.get("opMargin")
            s["netMargin"] = fd.get("netMargin")
            s["threeRatesUp"] = fd.get("threeRatesUp")
        else:
            s["finPeriod"] = None
            s["epsYtd"] = None
            s["grossMargin"] = None
            s["opMargin"] = None
            s["netMargin"] = None
            s["threeRatesUp"] = None

        # ETF 專屬資料補齊：淨值缺失時設為 None（前端顯示 N/A，不補假 0）
        if code.startswith("00"):
            ninfo = etf_nav_map.get(code)
            etf_fields = build_etf_dividend_fields(
                code=code,
                name=s["name"],
                close=s["close"],
                fallback_yield=s.get("yield", 0.0),
                trade_date_iso=trade_date,
                raw_by_date=etf_div_map.get(code, {}),
            )
            s.update(etf_fields)
            if ninfo and (ninfo.get("nav") or 0.0) > 0:
                nav_v = float(ninfo["nav"])
                prem_v = ninfo.get("premium")
                if prem_v is None and s["close"] > 0:
                    prem_v = round(((s["close"] - nav_v) / nav_v) * 100.0, 2)
                s["etfNav"] = nav_v
                s["etfPremium"] = prem_v
                s["etfNavAvailable"] = True
            else:
                s["etfNav"] = None
                s["etfPremium"] = None
                s["etfNavAvailable"] = False

    # 多日連買統計 + VIP 分點隔日勝率回測
    update_chips_and_backtest(trade_date, all_stocks, brokers_payload, hist_by_code, data_dir)

    # 官方每日重大訊息 + 公開財經 RSS 新聞速看 (data/news.json)
    sym_pairs = [(s["code"], s["name"]) for s in all_stocks]
    news_counts = fetch_mops_announcements_and_news(sym_pairs, data_dir)
    for s in all_stocks:
        s["newsCount"] = news_counts.get(s["code"], 0)

    # v6.0/v7.6 總經＆期權未平倉＆十大特定法人＆美股隔夜戰情室 (data/macro.json，失敗不影響主行情)
    macro_payload: dict[str, Any] = {}
    try:
        macro_payload = fetch_and_update_macro(trade_date, data_dir, twse_margin_summary=LAST_TWSE_MARGIN_SUMMARY, us_only=False)
    except Exception as exc:
        print(f"[WARN] macro.json fetch skipped: {exc}")
        macro_payload = _load_json_safe(data_dir / "macro.json") or {}

    # v7.6 20/60 日相對大盤強弱評分（RS Rating 1-99 與超額報酬 %，零新日常請求）
    taiex_by_date: dict[str, float] = {}
    for mrow in (macro_payload.get("history") or []):
        md = str(mrow.get("date") or "")[:10]
        tv = mrow.get("taiex")
        if md and tv is not None and float(tv) > 0:
            taiex_by_date[md] = float(tv)
    compute_rs_ratings(all_stocks, hist_by_code, taiex_by_date)

    now_iso = datetime.now(TZ_TW).isoformat(timespec="seconds")
    bq = brokers_payload.get("quality") or {}
    dq_warnings: list[str] = []
    if not date_aligned:
        dq_warnings.append(f"上市({trade_date})與上櫃({tpex_date})交易日尚未同步")
    if not twse_meta["inst_count"] or not tpex_meta["inst_count"]:
        dq_warnings.append("部分市場三大法人尚未公布")
    if not twse_meta["margin_count"] or not tpex_meta["margin_count"]:
        dq_warnings.append("部分市場融資融券尚未公布")
    if not twse_daytrade_map and not tpex_daytrade_map:
        dq_warnings.append("上市櫃當沖比尚未公布（顯示 N/A）")
    elif not twse_daytrade_map or not tpex_daytrade_map:
        dq_warnings.append("部分市場當沖比尚未公布（顯示 N/A）")
    if sbl_due and (not twse_sbl_map or not tpex_sbl_map):
        dq_warnings.append("部分市場借券賣出餘額尚未公布（顯示 N/A）")
    if not etf_nav_map:
        dq_warnings.append("ETF 即時淨值暫時無法取得（顯示 N/A）")
    if not brokers_payload.get("date_aligned_with_market", True):
        dq_warnings.append(f"VIP 分點基準日({brokers_payload.get('trade_date')})與大盤({trade_date})不同步")
    if bq.get("mismatched_branches", 0) > 0:
        dq_warnings.append(f"已排除 {bq['mismatched_branches']} 家日期落後分點")
    if not fund_map:
        dq_warnings.append("季財報 EPS／三率暫時無法取得（顯示 N/A）")

    data_quality = {
        "schema_version": "7.8",
        "overall_status": "ok" if not dq_warnings else "partial",
        "as_of": now_iso,
        "date_aligned": date_aligned,
        "market_dates": {"TWSE": trade_date, "TPEx": tpex_date or trade_date},
        "warnings": dq_warnings,
        "sources": {
            "twse_quotes": {"ok": True, "status": "ok", "source": twse_meta["quote_source"], "trade_date": trade_date, "count": twse_meta["quotes_count"]},
            "tpex_quotes": {"ok": True, "status": "ok" if date_aligned else "stale", "trade_date": tpex_date or trade_date, "count": tpex_meta["quotes_count"]},
            "twse_inst": {"ok": twse_meta["inst_count"] > 0, "status": "ok" if twse_meta["inst_count"] > 0 else "unavailable", "count": twse_meta["inst_count"]},
            "tpex_inst": {"ok": tpex_meta["inst_count"] > 0, "status": "ok" if tpex_meta["inst_count"] > 0 else "unavailable", "count": tpex_meta["inst_count"]},
            "twse_margin": {"ok": twse_meta["margin_count"] > 0, "status": "ok" if twse_meta["margin_count"] > 0 else "unavailable", "count": twse_meta["margin_count"]},
            "tpex_margin": {"ok": tpex_meta["margin_count"] > 0, "status": "ok" if tpex_meta["margin_count"] > 0 else "unavailable", "count": tpex_meta["margin_count"]},
            "twse_daytrade": {"ok": len(twse_daytrade_map) > 0, "status": "ok" if twse_daytrade_map else "unavailable", "count": len(twse_daytrade_map)},
            "tpex_daytrade": {"ok": len(tpex_daytrade_map) > 0, "status": "ok" if tpex_daytrade_map else "unavailable", "count": len(tpex_daytrade_map)},
            "twse_sbl": {"ok": len(twse_sbl_map) > 0, "status": "ok" if twse_sbl_map else ("deferred" if not sbl_due else "unavailable"), "count": len(twse_sbl_map)},
            "tpex_sbl": {"ok": len(tpex_sbl_map) > 0, "status": "ok" if tpex_sbl_map else ("deferred" if not sbl_due else "unavailable"), "count": len(tpex_sbl_map)},
            "vip_brokers": {"ok": bq.get("aligned_branches", 0) > 0, "status": "ok" if (bq.get("aligned_branches", 0) > 0 and brokers_payload.get("date_aligned_with_market", True)) else "partial", "trade_date": brokers_payload.get("trade_date", ""), "aligned": bq.get("aligned_branches", 0), "mismatched": bq.get("mismatched_branches", 0)},
            "etf_nav": {"ok": len(etf_nav_map) > 0, "status": "ok" if etf_nav_map else "unavailable", "count": len(etf_nav_map)},
            "monthly_rev": {"ok": len(rev_map) > 0, "status": "ok" if rev_map else "unavailable", "count": len(rev_map)},
            "tdcc": {"ok": len(tdcc_map) > 0, "status": "ok" if tdcc_map else "unavailable", "count": len(tdcc_map)},
            "fundamentals": {
                "ok": bool(fund_meta.get("ok")),
                "status": fund_meta.get("status", "unavailable"),
                "count": len(fund_map),
                "updated_at": fund_meta.get("updated_at", ""),
                "period": fund_meta.get("period", ""),
                "quarters_stored": fund_meta.get("quarters_stored", 0),
                "fetched_live": bool(fund_meta.get("fetched_live")),
                "endpoints": fund_meta.get("endpoints") or {},
            },
        },
    }

    all_stocks.sort(key=lambda x: (x["changePct"], x["turnover"]), reverse=True)
    payload = {
        "trade_date": trade_date,
        "updated_at": now_iso,
        "version": "7.8",
        "schema_version": "7.8",
        "source": "TWSE RWD/OpenAPI, TPEx RWD/OpenAPI, TAIFEX, TDCC, TWTB4U/TWT93U, MIS ETF NAV & VIP Brokers",
        "is_demo": False,
        "data_quality": data_quality,
        "history_days": history_days,
        "vip_broker_count": len(brokers_payload["branches"]),
        "vip_unit": "張",
        "notice_count": len(notice_map),
        "disposal_count": len(disposal_map),
        "rev_count": len(rev_map),
        "daytrade_count": len(daytrade_map),
        "sbl_count": len(sbl_map),
        "tdcc_count": len(tdcc_map),
        "fundamentals_count": len(fund_map),
        "count": len(all_stocks),
        "stocks": all_stocks,
    }
    _atomic_write_json(data_dir / "stocks.json", payload)
    print(f"[OK] Saved {len(all_stocks)} stocks/ETFs (v7.8 quality={data_quality['overall_status']}, history={history_days}d, rev={len(rev_map)}, dt={len(daytrade_map)}, sbl={len(sbl_map)}, tdcc={len(tdcc_map)}, fund={len(fund_map)}, news_syms={len(news_counts)}).")

    # v6.6 每日稀缺資料冷備份：僅於 21:30 結算班（>=20:00 TW）、跨日補跑或手動指定 --archive 時寫入，避免單日重複寫入二進位 .gz
    now_tw = datetime.now(TZ_TW)
    should_archive = bool(args.archive or args.force_archive or now_tw.hour >= 20 or now_tw.strftime("%Y-%m-%d") > trade_date)
    if should_archive:
        try:
            arc_reason = "cli_flag" if (args.archive or args.force_archive) else ("late_catchup" if now_tw.strftime("%Y-%m-%d") > trade_date else "auto_settled_20h")
            save_daily_archive(data_dir, only_if_missing=False, force=args.force_archive, reason=arc_reason)
        except Exception as exc:
            print(f"[WARN] Daily cold archive failed (main data unaffected): {exc}")
    else:
        print(f"[ARCHIVE] Deferred until settled run (>=20:00 TW or --archive) to prevent intra-day Git bloat.")

    send_notifications(trade_date, all_stocks)


if __name__ == "__main__":
    main()
