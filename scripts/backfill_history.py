#!/usr/bin/env python3
"""
台股智選 TW-Screener v7.6 — 一次性免費歷史日 K 回補腳本
使用證交所全市場每日收盤表 (MI_INDEX) 與櫃買中心每日收盤表 (afterTrading/otc)，
「每天只發 2 個請求」（不是逐股爬 2,314 次！），約 2~4 分鐘即可補齊近 60~90 個交易日完整 OHLCV 日 K，
寫入 data/history.json (v2 精簡索引格式)，供前端 TradingView Lightweight Charts 秒開畫圖。
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

TZ_TW = timezone(timedelta(hours=8))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json,*/*",
    "Accept-Language": "zh-TW,zh;q=0.9",
}
TIMEOUT = 25
MAX_HISTORY_DAYS = 90


def to_float(val: Any) -> float:
    if val is None:
        return 0.0
    s = html.unescape(re.sub(r"<[^>]+>", "", str(val))).strip()
    s = s.replace(",", "").replace("+", "").replace("X", "").replace("%", "")
    if not s or s in ("-", "--", "---", "N/A", "NaN"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def is_valid_symbol(code: str) -> bool:
    c = code.strip()
    return bool(re.fullmatch(r"[1-9]\d{3}", c) or re.fullmatch(r"00\d{2,4}[A-Z]?", c))


def load_existing(hist_path: Path) -> tuple[list[str], dict[str, dict[str, list[Any]]]]:
    if not hist_path.exists():
        return [], {}
    try:
        raw = json.loads(hist_path.read_text(encoding="utf-8"))
    except Exception:
        return [], {}
    old_dates: list[str] = raw.get("dates", [])
    old_series: dict[str, list[list[Any]]] = raw.get("series", {})
    is_v2 = raw.get("v") == 2
    by_code: dict[str, dict[str, list[Any]]] = {}
    for code, rows in old_series.items():
        dmap: dict[str, list[Any]] = {}
        for r in rows:
            if not r:
                continue
            if is_v2 and isinstance(r[0], int) and 0 <= r[0] < len(old_dates):
                d = old_dates[r[0]]
                vip = r[7] if len(r) > 7 else 0
                dmap[d] = [r[1], r[2], r[3], r[4], r[5], r[6], vip]
            elif isinstance(r[0], str) and len(r) >= 5:
                d = r[0]
                c, o, v, pct = r[1], r[2], r[3], r[4]
                dmap[d] = [o, max(o, c), min(o, c), c, v, pct, 0]
        if dmap:
            by_code[code] = dmap
    return old_dates, by_code


def fetch_twse_day(dt: datetime) -> dict[str, list[Any]]:
    ymd = dt.strftime("%Y%m%d")
    try:
        resp = requests.get(
            "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
            params={"response": "json", "date": ymd, "type": "ALLBUT0999"},
            headers=HEADERS,
            timeout=TIMEOUT,
        )
        if resp.status_code != 200:
            return {}
        data = resp.json()
        if str(data.get("stat", "")).upper() != "OK":
            return {}
        tables = data.get("tables") or []
        target = next((tb for tb in tables if tb.get("data") and len(tb.get("data", [])) > 500 and len(tb.get("fields", [])) >= 11), None)
        if not target:
            return {}
        fields = target.get("fields", [])
        i_code = next((i for i, f in enumerate(fields) if "代號" in f), 0)
        i_vol = next((i for i, f in enumerate(fields) if "成交股數" in f), 2)
        i_open = next((i for i, f in enumerate(fields) if "開盤" in f), 5)
        i_high = next((i for i, f in enumerate(fields) if "最高" in f), 6)
        i_low = next((i for i, f in enumerate(fields) if "最低" in f), 7)
        i_close = next((i for i, f in enumerate(fields) if "收盤" in f), 8)
        i_sign = next((i for i, f in enumerate(fields) if "漲跌(" in f), 9)
        i_diff = next((i for i, f in enumerate(fields) if "漲跌價差" in f), 10)
        out: dict[str, list[Any]] = {}
        for r in target["data"]:
            if len(r) <= max(i_code, i_close, i_diff):
                continue
            code = str(r[i_code]).strip()
            if not is_valid_symbol(code):
                continue
            c = to_float(r[i_close])
            if c <= 0:
                continue
            o = to_float(r[i_open]) or c
            h = max(to_float(r[i_high]) or c, o, c)
            l = min(to_float(r[i_low]) or c, o, c)
            v = int(round(to_float(r[i_vol]) / 1000.0))
            sign_raw = str(r[i_sign])
            diff = abs(to_float(r[i_diff])) * (-1.0 if "-" in sign_raw and "+" not in sign_raw else 1.0)
            prev_c = c - diff
            pct = round((diff / prev_c) * 100.0, 2) if prev_c > 0 else 0.0
            out[code] = [round(o, 2), round(h, 2), round(l, 2), round(c, 2), v, pct, 0]
        return out
    except Exception as exc:
        print(f"[WARN] TWSE MI_INDEX {ymd} skipped: {exc}")
        return {}


def fetch_tpex_day(dt: datetime) -> dict[str, list[Any]]:
    ad_slash = dt.strftime("%Y/%m/%d")
    roc_slash = f"{dt.year - 1911}/{dt.strftime('%m/%d')}"
    candidates = [
        ("https://www.tpex.org.tw/www/zh-tw/afterTrading/otc", {"date": ad_slash, "type": "EW", "response": "json"}),
        ("https://www.tpex.org.tw/web/stock/aftertrading/otc_quotes_no1430/stk_wn1430_result.php", {"l": "zh-tw", "d": roc_slash, "se": "EW", "o": "json"}),
    ]
    for url, params in candidates:
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code != 200:
                continue
            data = resp.json()
            tables = data.get("tables") or []
            if tables and tables[0].get("data"):
                fields = tables[0].get("fields", [])
                rows = tables[0]["data"]
            elif data.get("aaData"):
                fields = []
                rows = data["aaData"]
            else:
                continue
            if len(rows) < 100:
                continue
            i_code = next((i for i, f in enumerate(fields) if "代號" in f), 0)
            i_close = next((i for i, f in enumerate(fields) if "收盤" in f), 2)
            i_diff = next((i for i, f in enumerate(fields) if "漲跌" in f), 3)
            i_open = next((i for i, f in enumerate(fields) if "開盤" in f), 4)
            i_high = next((i for i, f in enumerate(fields) if "最高" in f), 5)
            i_low = next((i for i, f in enumerate(fields) if "最低" in f), 6)
            i_vol = next((i for i, f in enumerate(fields) if "成交股數" in f), 7)
            out: dict[str, list[Any]] = {}
            for r in rows:
                if len(r) <= max(i_code, i_close, i_vol):
                    continue
                code = str(r[i_code]).strip()
                if not is_valid_symbol(code):
                    continue
                c = to_float(r[i_close])
                if c <= 0:
                    continue
                o = to_float(r[i_open]) or c
                h = max(to_float(r[i_high]) or c, o, c)
                l = min(to_float(r[i_low]) or c, o, c)
                v = int(round(to_float(r[i_vol]) / 1000.0))
                diff_raw = html.unescape(re.sub(r"<[^>]+>", "", str(r[i_diff]))).strip()
                is_neg = bool(re.search(r"[-－▼▽]", diff_raw))
                diff = -abs(to_float(diff_raw)) if is_neg else abs(to_float(diff_raw))
                prev_c = c - diff
                pct = round((diff / prev_c) * 100.0, 2) if prev_c > 0 else 0.0
                out[code] = [round(o, 2), round(h, 2), round(l, 2), round(c, 2), v, pct, 0]
            if out:
                return out
        except Exception:
            continue
    return {}


def main() -> None:
    ap = argparse.ArgumentParser(description="Backfill historical Taiwan stock OHLCV daily bars into data/history.json")
    ap.add_argument("--days", type=int, default=60, help="Target trading days to backfill (max 90)")
    args = ap.parse_args()
    target_days = max(0, min(MAX_HISTORY_DAYS, int(args.days)))
    if target_days == 0:
        print("[INFO] backfill_days=0, skipping backfill.")
        return

    data_dir = Path(__file__).resolve().parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    hist_path = data_dir / "history.json"
    old_dates, by_code = load_existing(hist_path)
    have_dates = set(old_dates)

    # Check which existing dates already have real high != low (avoid skipping v1 dates lacking H/L)
    complete_dates = set()
    for d in have_dates:
        sample = [dmap[d] for dmap in by_code.values() if d in dmap][:30]
        if len(sample) >= 20 and any(r[1] != r[3] or r[2] != r[3] for r in sample):
            complete_dates.add(d)

    now_tw = datetime.now(TZ_TW).replace(hour=0, minute=0, second=0, microsecond=0)
    added = 0
    checked_trading = 0
    cursor = now_tw
    max_lookback = int(target_days * 1.9) + 20

    for _ in range(max_lookback):
        if checked_trading >= target_days:
            break
        if cursor.weekday() >= 5:
            cursor -= timedelta(days=1)
            continue
        iso = cursor.strftime("%Y-%m-%d")
        if iso in complete_dates:
            checked_trading += 1
            cursor -= timedelta(days=1)
            continue

        twse_rows = fetch_twse_day(cursor)
        time.sleep(1.1)
        if not twse_rows:
            cursor -= timedelta(days=1)
            continue

        tpex_rows = fetch_tpex_day(cursor)
        time.sleep(0.9)

        merged = {**twse_rows, **tpex_rows}
        for code, bar in merged.items():
            dmap = by_code.setdefault(code, {})
            prev_vip = dmap.get(iso, [0, 0, 0, 0, 0, 0, 0])[6] if iso in dmap else 0
            bar[6] = prev_vip
            dmap[iso] = bar

        have_dates.add(iso)
        checked_trading += 1
        added += 1
        print(f"[BACKFILL] {iso}: TWSE={len(twse_rows)}, TPEx={len(tpex_rows)} ({checked_trading}/{target_days})")
        cursor -= timedelta(days=1)

    dates = sorted(have_dates)[-MAX_HISTORY_DAYS:]
    d_idx = {d: i for i, d in enumerate(dates)}
    compact_series: dict[str, list[list[Any]]] = {}
    for code, dmap in by_code.items():
        od = [d for d in dates if d in dmap]
        for i_d in range(1, len(od)):
            pc = float(dmap[od[i_d - 1]][3])
            cc = float(dmap[od[i_d]][3])
            if pc > 0 and cc > 0:
                raw_pct = round(((cc - pc) / pc) * 100.0, 2)
                stored_pct = float(dmap[od[i_d]][5])
                if stored_pct > 0.5 and raw_pct < -0.5 and abs(stored_pct + raw_pct) <= 0.35:
                    dmap[od[i_d]][5] = raw_pct
        rows = [[d_idx[d], *dmap[d]] for d in od]
        if rows:
            compact_series[code] = rows

    tmp_path = hist_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps({"v": 2, "dates": dates, "series": compact_series}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    tmp_path.replace(hist_path)
    print(f"[OK] Backfill complete: added={added} days, total={len(dates)} trading days, symbols={len(compact_series)}")


if __name__ == "__main__":
    main()
