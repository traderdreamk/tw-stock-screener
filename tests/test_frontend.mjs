import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const INDEX_PATH = path.resolve(__dirname, '..', 'index.html');
const HTML = fs.readFileSync(INDEX_PATH, 'utf-8');

// Extract the main inline <script> block from index.html (not external <script src=...>)
function extractInlineScript(html) {
  const scripts = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)];
  assert.ok(scripts.length >= 1, 'Expected at least one inline <script> block in index.html');
  return scripts.map((m) => m[1]).join('\n;\n');
}

// Extract a top-level function or const declaration by exact name using balanced braces/brackets
function extractDecl(src, kind, name) {
  let pattern;
  if (kind === 'async function') {
    pattern = new RegExp(`^[ \\t]*async\\s+function\\s+${name}\\s*\\(`, 'm');
  } else if (kind === 'function') {
    pattern = new RegExp(`^[ \\t]*function\\s+${name}\\s*\\(`, 'm');
  } else if (kind === 'const') {
    pattern = new RegExp(`^[ \\t]*const\\s+${name}\\s*=`, 'm');
  } else {
    throw new Error(`Unsupported kind: ${kind}`);
  }
  const m = pattern.exec(src);
  assert.ok(m, `Could not find ${kind} ${name} in index.html`);
  const start = m.index;

  let i = start;
  let inSingle = false;
  let inDouble = false;
  let inTemplate = false;
  let inRegex = false;
  let inCharClass = false;
  let inLineComment = false;
  let inBlockComment = false;
  let prevNonWs = '';
  let braceDepth = 0;
  let parenDepth = 0;
  let bracketDepth = 0;
  let seenBlock = false;

  const REGEX_PRECEDERS = new Set(['(', ',', '=', ':', '[', '!', '&', '|', '?', '{', '}', ';', '\n', '+', '-', '*', '%', '^', '~', '<', '>']);

  for (; i < src.length; i++) {
    const ch = src[i];
    const next = src[i + 1];

    if (inLineComment) {
      if (ch === '\n') inLineComment = false;
      continue;
    }
    if (inBlockComment) {
      if (ch === '*' && next === '/') {
        inBlockComment = false;
        i++;
      }
      continue;
    }
    if (inRegex) {
      if (ch === '\\') { i++; continue; }
      if (ch === '[') { inCharClass = true; continue; }
      if (ch === ']') { inCharClass = false; continue; }
      if (ch === '/' && !inCharClass) {
        inRegex = false;
        prevNonWs = '/';
      }
      continue;
    }
    if (inSingle) {
      if (ch === '\\') { i++; continue; }
      if (ch === "'") { inSingle = false; prevNonWs = "'"; }
      continue;
    }
    if (inDouble) {
      if (ch === '\\') { i++; continue; }
      if (ch === '"') { inDouble = false; prevNonWs = '"'; }
      continue;
    }
    if (inTemplate) {
      if (ch === '\\') { i++; continue; }
      if (ch === '`') { inTemplate = false; prevNonWs = '`'; }
      continue;
    }

    if (ch === '/' && next === '/') { inLineComment = true; i++; continue; }
    if (ch === '/' && next === '*') { inBlockComment = true; i++; continue; }
    if (ch === '/' && (REGEX_PRECEDERS.has(prevNonWs) || /\breturn\s*$/.test(src.slice(Math.max(start, i - 12), i)))) {
      inRegex = true;
      inCharClass = false;
      continue;
    }
    if (ch === "'") { inSingle = true; continue; }
    if (ch === '"') { inDouble = true; continue; }
    if (ch === '`') { inTemplate = true; continue; }

    if (!/\s/.test(ch)) prevNonWs = ch;

    if (ch === '{') { braceDepth++; seenBlock = true; continue; }
    if (ch === '}') {
      braceDepth--;
      if (kind !== 'const' && seenBlock && braceDepth === 0 && parenDepth === 0) {
        return src.slice(start, i + 1);
      }
      continue;
    }
    if (ch === '(') { parenDepth++; continue; }
    if (ch === ')') { parenDepth--; continue; }
    if (ch === '[') { bracketDepth++; continue; }
    if (ch === ']') { bracketDepth--; continue; }

    if (kind === 'const' && ch === ';' && braceDepth === 0 && parenDepth === 0 && bracketDepth === 0) {
      return src.slice(start, i + 1);
    }
  }
  throw new Error(`Unterminated ${kind} ${name} in index.html`);
}

const SCRIPT_SRC = extractInlineScript(HTML);

// Load verbatim production functions from index.html into an isolated VM context
function buildSandbox(initialState = {}) {
  const decls = [
    ['function', 'escHtml'],
    ['function', 'safeHttpUrl'],
    ['function', 'sanitizePriceAlertsMap'],
    ['function', 'fmtNum'],
    ['function', 'twTickSize'],
    ['function', 'twLimitUpPrice'],
    ['function', 'isTwLimitUpPrice'],
    ['function', 'isStockLimitUp'],
    ['function', 'twLimitDownPrice'],
    ['function', 'isTwLimitDownPrice'],
    ['function', 'isStockLimitDown'],
    ['function', 'isEtf'],
    ['function', 'normalizeBrokerRole'],
    ['function', 'calcVipPurity'],
    ['function', 'calcShortMarginRatio'],
    ['function', 'parseDisposalEndIso'],
    ['function', 'calcDisposalDaysLeft'],
    ['function', 'calcEtfFillStats'],
    ['function', 'evaluateWatchlistAlerts'],
    ['const', 'FULL_BACKUP_CORE_KEYS'],
    ['function', 'buildFullBackupPayload'],
    ['function', 'parseFullBackupPayload'],
    ['function', 'applyFullBackupData'],
    ['function', 'bytesToBase64Url'],
    ['function', 'base64UrlToBytes'],
    ['async function', 'encodeSyncText'],
    ['async function', 'decodeSyncText'],
    ['const', 'TW_MARKET_HOLIDAYS'],
    ['function', 'prevWeekdayStr'],
    ['function', 'twTradingDaysBetween'],
    ['function', 'macroStaleBadge'],
    ['function', 'calcTwTradeCost'],
    ['function', 'computePaperFee'],
    ['function', 'getForwardBarsForOrder'],
    ['function', 'evaluatePaperOrder'],
    ['function', 'diagnoseStrategy'],
  ];

  const code = decls.map(([k, n]) => extractDecl(SCRIPT_SRC, k, n)).join('\n\n')
    + `\n;globalThis.__exports = { ${decls.map(([, n]) => n).join(', ')} };`;

  const sandbox = {
    state: {
      stocks: [],
      historyCache: null,
      meta: { trade_date: '2026-12-22', is_demo: false },
      vipThreshold: 500,
      ...initialState,
    },
    btoa,
    atob,
    TextEncoder,
    TextDecoder,
    CompressionStream,
    DecompressionStream,
    Response,
    Uint8Array,
    Intl,
    console,
  };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: 'index.html#extracted' });
  return { fn: sandbox.__exports, state: sandbox.state };
}

const { fn } = buildSandbox();

// ==================== 1. SECURITY HELPERS ====================
test('escHtml escapes HTML/XSS metacharacters safely', () => {
  assert.equal(fn.escHtml('<script>alert("x")</script>'), '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;');
  assert.equal(fn.escHtml("O'Brien & Co"), 'O&#39;Brien &amp; Co');
  assert.equal(fn.escHtml(null), '');
  assert.equal(fn.escHtml(undefined), '');
  assert.equal(fn.escHtml(2330), '2330');
});

test('safeHttpUrl allows http/https (HTML-escaped) and blocks javascript/data/vbscript URLs', () => {
  assert.equal(fn.safeHttpUrl('https://www.twse.com.tw/zh/'), 'https://www.twse.com.tw/zh/');
  assert.equal(fn.safeHttpUrl('http://example.com/a?x=1&y=2'), 'http://example.com/a?x=1&amp;y=2');
  assert.equal(fn.safeHttpUrl('javascript:alert(1)'), '#');
  assert.equal(fn.safeHttpUrl('  JaVaScRiPt:void(0)'), '#');
  assert.equal(fn.safeHttpUrl('data:text/html,<script>alert(1)</script>'), '#');
  assert.equal(fn.safeHttpUrl('vbscript:msgbox(1)'), '#');
  assert.equal(fn.safeHttpUrl(''), '#');
});

// ==================== 2. TAIWAN TRADE COST ENGINE ====================
test('calcTwTradeCost applies Math.floor, 28% discount, 1 NTD min fee, and Taiwan tax tiers', () => {
  // Regular stock: 100,000 buy & 100,000 sell -> fee = floor(100000*0.001425*0.28)=39, tax = floor(100000*0.003)=300
  const reg = fn.calcTwTradeCost({ buyVal: 100000, sellVal: 100000, code: '2330' });
  assert.equal(reg.buyFee, 39);
  assert.equal(reg.sellFee, 39);
  assert.equal(reg.tax, 300);
  assert.equal(reg.taxRate, 0.003);
  assert.equal(reg.total, 378);

  // Day-trade regular stock: 0.15% tax
  const dt = fn.calcTwTradeCost({ buyVal: 100000, sellVal: 100000, code: '2330', isDayTrade: true });
  assert.equal(dt.taxRate, 0.0015);
  assert.equal(dt.tax, 150);
  assert.equal(dt.total, 39 + 39 + 150);

  // Stock ETF (0050): 0.1% tax
  const etf = fn.calcTwTradeCost({ buyVal: 100000, sellVal: 100000, code: ' 0050 ' });
  assert.equal(etf.taxRate, 0.001);
  assert.equal(etf.tax, 100);
  assert.equal(etf.total, 39 + 39 + 100);

  // Bond ETF (00679B): 0% tax exempt
  const bond = fn.calcTwTradeCost({ buyVal: 100000, sellVal: 100000, code: '00679b' });
  assert.equal(bond.taxRate, 0);
  assert.equal(bond.tax, 0);
  assert.equal(bond.total, 78);

  // Odd-lot tiny buy: preserves 1 NTD minimum fee
  const odd = fn.calcTwTradeCost({ buyVal: 500, sellVal: 0, code: '2330' });
  assert.equal(odd.buyFee, 1);
  assert.equal(odd.sellFee, 0);
  assert.equal(odd.tax, 0);
  assert.equal(odd.total, 1);
});

// ==================== 3. TAIWAN 6-TIER LIMIT UP / LIMIT DOWN ====================
test('Taiwan 6-tier limit-up and limit-down calculations match exchange tick rules', () => {
  // Tier 1 (<10, tick 0.01): 9.00 -> up 9.90, down 8.10
  assert.equal(fn.twLimitUpPrice(9.0), 9.9);
  assert.equal(fn.twLimitDownPrice(9.0), 8.1);

  // Tier 2 (10..50, tick 0.05): 10.00 -> up 11.00, down 9.00; 23.45 -> raw up 25.795 -> floor 25.75, raw dn 21.105 -> ceil 21.15
  assert.equal(fn.twLimitUpPrice(23.45), 25.75);
  assert.equal(fn.twLimitDownPrice(23.45), 21.15);

  // Tier 3 (50..100, tick 0.1): 65.3 -> raw up 71.83 -> 71.8, raw dn 58.77 -> 58.8
  assert.equal(fn.twLimitUpPrice(65.3), 71.8);
  assert.equal(fn.twLimitDownPrice(65.3), 58.8);

  // Tier 4 (100..500, tick 0.5): 100 -> up 110, down 90 (raw 90 is in tier 3, tick 0.1 -> 90.0)
  assert.equal(fn.twLimitUpPrice(100), 110);
  assert.equal(fn.twLimitDownPrice(100), 90);
  assert.equal(fn.twLimitUpPrice(234.5), 257.5);
  assert.equal(fn.twLimitDownPrice(234.5), 211.5);

  // Tier 5 (500..1000, tick 1.0): 600 -> up 660, down 540
  assert.equal(fn.twLimitUpPrice(600), 660);
  assert.equal(fn.twLimitDownPrice(600), 540);

  // Tier 6 (>=1000, tick 5.0): 1050 -> raw up 1155 -> 1155, raw dn 945 (tier 5, tick 1.0 -> 945)
  assert.equal(fn.twLimitUpPrice(1050), 1155);
  assert.equal(fn.twLimitDownPrice(1050), 945);
  assert.equal(fn.twLimitUpPrice(1235), 1355); // raw 1358.5 -> floor to 5 = 1355
  assert.equal(fn.twLimitDownPrice(1235), 1115); // raw 1111.5 -> ceil to 5 = 1115

  // IPO >10% first-5-day surge must NOT falsely trigger isTwLimitUpPrice
  assert.equal(fn.isTwLimitUpPrice(150, 100, 50.0, false), false);
  assert.equal(fn.isTwLimitUpPrice(110, 100, 10.0, false), true);
  assert.equal(fn.isTwLimitDownPrice(90, 100, -10.0, false), true);
  assert.equal(fn.isTwLimitDownPrice(91, 100, -9.0, false), false);

  // Backend explicit flags take precedence in isStockLimitUp / isStockLimitDown
  assert.equal(fn.isStockLimitUp({ code: '9999', close: 150, change: 50, changePct: 50, isLimitUp: false }), false);
  assert.equal(fn.isStockLimitDown({ code: '2330', close: 90, change: -10, changePct: -10, isLimitDown: true }), true);
});

// ==================== 4. PAPER TRADING DENOMINATOR & STRATEGY DIAGNOSIS ====================
test('evaluatePaperOrder next_open uses actual entryPrice as intraday denominator and separates t1GapPct', () => {
  const sb = buildSandbox({
    stocks: [{ code: '2330', name: '台積電', close: 108 }],
    historyCache: {
      v: 2,
      dates: ['2026-12-18', '2026-12-21', '2026-12-22'],
      series: {
        // [dateIdx, open, high, low, close, vol, pct, vip]
        '2330': [
          [0, 99, 101, 98, 100, 10000, 1.0, 0],
          [1, 105, 108, 103, 102.9, 12000, 2.9, 0], // T+1: +5% gap open, -2% intraday fade from open
          [2, 103, 109, 102, 108, 11000, 4.96, 0],
        ],
      },
    },
  });

  const order = {
    code: '2330',
    signalDate: '2026-12-18',
    signalClose: 100,
    entryMode: 'next_open',
    filled: false,
    shares: 1000,
    isEtf: false,
    status: 'open',
  };
  const ev = sb.fn.evaluatePaperOrder(order, true);
  assert.equal(ev.mutated, true);
  assert.equal(order.filled, true);
  assert.equal(order.entryPrice, 105);
  assert.equal(order.lockedWarning, undefined);
  assert.ok(Math.abs(ev.t1GapPct - 5.0) < 1e-6, `Expected t1GapPct=5.0, got ${ev.t1GapPct}`);
  assert.ok(Math.abs(ev.t1OpenPct - 0.0) < 1e-6, `Expected t1OpenPct=0.0, got ${ev.t1OpenPct}`);
  assert.ok(Math.abs(ev.t1ClosePct - (-2.0)) < 1e-6, `Expected t1ClosePct=-2.0, got ${ev.t1ClosePct}`);
});

test('evaluatePaperOrder flags locked limit-up open (one-tick unfillable) on next_open', () => {
  const sb = buildSandbox({
    stocks: [{ code: '4979', name: '華星光', close: 110 }],
    historyCache: {
      v: 2,
      dates: ['2026-12-18', '2026-12-21'],
      series: {
        '4979': [
          [0, 98, 100, 97, 100, 5000, 2.0, 0],
          [1, 110, 110, 110, 110, 800, 10.0, 0], // One-line locked limit-up!
        ],
      },
    },
  });
  const order = {
    code: '4979',
    signalDate: '2026-12-18',
    signalClose: 100,
    entryMode: 'next_open',
    filled: false,
    shares: 1000,
    isEtf: false,
    status: 'open',
  };
  sb.fn.evaluatePaperOrder(order, false);
  assert.equal(order.lockedWarning, true);
});

test('diagnoseStrategy distinguishes sample guard, gap-up fade, strong continuation, and weak edge', () => {
  assert.equal(fn.diagnoseStrategy({ t1Cnt: 2 })[0], '累積樣本中');
  assert.equal(
    fn.diagnoseStrategy({ t1Cnt: 4, t1GapSum: 12, t1OpenSum: 0, t1HighSum: 4, t1CloseSum: -8, t1CloseWin: 1 })[0],
    '開高走低（偏早盤出）'
  );
  assert.equal(
    fn.diagnoseStrategy({ t1Cnt: 5, t1GapSum: 4, t1OpenSum: 0, t1HighSum: 15, t1CloseSum: 10, t1CloseWin: 4 })[0],
    '延續強（可抱波段）'
  );
  assert.equal(
    fn.diagnoseStrategy({ t1Cnt: 5, t1GapSum: 1, t1OpenSum: 0, t1HighSum: 2, t1CloseSum: -6, t1CloseWin: 1 })[0],
    '偏弱（建議調嚴濾網）'
  );
});

// ==================== 5. VIP DAY-TRADE PURITY & SHORT-MARGIN RATIO ====================
test('calcVipPurity detects >=70% day-trade dominance and pure swing/foreign lock', () => {
  const dtHeavy = fn.calcVipPurity({
    vipBuyBrokers: [
      { name: '凱基-台北', role: '隔日沖', net: 800 },
      { name: '統一-城中', role: '波段型分點', net: 200 },
    ],
  });
  assert.equal(dtHeavy.dayTradePct, 80);
  assert.equal(dtHeavy.isDayTradeHeavy, true);
  assert.equal(dtHeavy.isPureSwingForeign, false);

  const pureLock = fn.calcVipPurity({
    vipBuyBrokers: [
      { name: '摩根大通', role: '外資券商', net: 900 },
      { name: '國泰-敦南', role: '波段型分點', net: 400 },
    ],
  });
  assert.equal(pureLock.dayTradePct, 0);
  assert.equal(pureLock.isDayTradeHeavy, false);
  assert.equal(pureLock.isPureSwingForeign, true);

  const mixed = fn.calcVipPurity({
    vipBuyBrokers: [
      { name: '凱基-台北', role: '隔日沖', net: 600 },
      { name: '美林', role: '外資券商', net: 400 },
    ],
  });
  assert.equal(mixed.dayTradePct, 60);
  assert.equal(mixed.isDayTradeHeavy, false);
  assert.equal(mixed.isPureSwingForeign, false);

  const empty = fn.calcVipPurity({ vipBuyBrokers: [] });
  assert.equal(empty.totalBuyLots, 0);
  assert.equal(empty.isDayTradeHeavy, false);
  assert.equal(empty.isPureSwingForeign, false);
});

test('calcShortMarginRatio enforces marginBalance >= 500 guard and null safety', () => {
  assert.equal(fn.calcShortMarginRatio({ marginAvailable: true, marginBalance: 500, shortBalance: 150 }), 30);
  assert.equal(fn.calcShortMarginRatio({ marginAvailable: true, marginBalance: 1000, shortBalance: 425 }), 42.5);
  assert.equal(fn.calcShortMarginRatio({ marginAvailable: true, marginBalance: 499, shortBalance: 250 }), null);
  assert.equal(fn.calcShortMarginRatio({ marginAvailable: false, marginBalance: 2000, shortBalance: 800 }), null);
  assert.equal(fn.calcShortMarginRatio({ marginBalance: null, shortBalance: 100 }), null);
});

// ==================== 6. DISPOSAL COUNTDOWN & TAIWAN CALENDAR ====================
test('parseDisposalEndIso & calcDisposalDaysLeft align to Taiwan market holidays and never return NaN', () => {
  // TPEx 7-digit ROC across 2026-12-25 Constitution Day holiday + weekend: 12/23, 12/24, 12/28 => 3 trading days
  const tpexInfo = '1151221~1151228｜最近10個營業日內有6個營業日';
  assert.equal(fn.parseDisposalEndIso(tpexInfo), '2026-12-28');
  assert.equal(fn.calcDisposalDaysLeft(tpexInfo, '2026-12-22'), 3);

  // TWSE slashed ROC with fullwidth tilde
  const twseInfo = '連續三次｜115/12/18～115/12/24｜第一次處置';
  assert.equal(fn.parseDisposalEndIso(twseInfo), '2026-12-24');
  assert.equal(fn.calcDisposalDaysLeft(twseInfo, '2026-12-22'), 2);
  assert.equal(fn.calcDisposalDaysLeft(twseInfo, '2026-12-24'), 0); // Last disposal day -> exits next trading day
  assert.equal(fn.calcDisposalDaysLeft(twseInfo, '2026-12-28'), null); // Expired

  // Unparseable / yearless / invalid dates -> strictly null (never NaN)
  assert.equal(fn.calcDisposalDaysLeft('處置期間 12/06~12/10（2分盤）', '2026-12-08'), null);
  assert.equal(fn.calcDisposalDaysLeft('115/02/30~115/02/31', '2026-02-20'), null);
  assert.equal(fn.calcDisposalDaysLeft('', '2026-12-22'), null);
  assert.equal(fn.calcDisposalDaysLeft(null, '2026-12-22'), null);
});

test('macroStaleBadge flags fields lagging > 2 Taiwan trading days', () => {
  assert.equal(fn.macroStaleBadge('mtxRetailRatio', { mtxRetailRatio: '2026-12-22' }, '2026-12-22'), '');
  assert.equal(fn.macroStaleBadge('mtxRetailRatio', { mtxRetailRatio: '2026-12-18' }, '2026-12-22'), ''); // 2 trading days: 12/21, 12/22
  const badge = fn.macroStaleBadge('mtxRetailRatio', { mtxRetailRatio: '2026-12-17' }, '2026-12-22'); // 3 trading days
  assert.ok(badge.includes('資料停在 12/17'), `Expected stale badge, got: ${badge}`);
});

// ==================== 7. ETF HISTORICAL FILL DAYS ====================
test('calcEtfFillStats computes fill rate and average fill trading days accurately', () => {
  const bars = [
    { time: '2026-09-15', high: 22.1, close: 22.0 },
    { time: '2026-09-16', high: 21.8, close: 21.7 }, // ex 1: day 1 (not filled)
    { time: '2026-09-17', high: 21.95, close: 21.9 }, // day 2
    { time: '2026-09-18', high: 22.05, close: 22.0 }, // day 3 -> FILLED (3 days)
    { time: '2026-12-16', high: 23.2, close: 23.0 },
    { time: '2026-12-17', high: 23.1, close: 22.9 }, // ex 2: day 1 -> FILLED immediately (1 day)
    { time: '2026-12-18', high: 22.9, close: 22.8 },
    { time: '2026-12-21', high: 22.5, close: 22.4 }, // ex 3: day 1 (unfilled)
    { time: '2026-12-22', high: 22.6, close: 22.5 }, // day 2 (still unfilled)
  ];
  const divs = [
    { ex: '2026-09-16', d: 0.40 },
    { ex: '2026-12-17', d: 0.38 },
    { ex: '2026-12-21', d: 0.35 },
  ];
  const stats = fn.calcEtfFillStats(divs, bars);
  assert.equal(stats.evaluated, 3);
  assert.equal(stats.filledCount, 2);
  assert.equal(stats.fillRatePct, 67);
  assert.equal(stats.avgFillDays, 2.0);
  assert.equal(stats.perEvent['2026-09-16'].filled, true);
  assert.equal(stats.perEvent['2026-09-16'].days, 3);
  assert.equal(stats.perEvent['2026-12-17'].days, 1);
  assert.equal(stats.perEvent['2026-12-21'].filled, false);

  // Insufficient bars -> null (graceful N/A)
  assert.equal(fn.calcEtfFillStats([{ ex: '2025-01-02', d: 0.5 }], bars), null);
  assert.equal(fn.calcEtfFillStats([], bars), null);
});

// ==================== 8. WATCHLIST ALERTS ====================
test('evaluateWatchlistAlerts detects stop, buy, target, below 5MA, and news alerts', () => {
  const stocks = [
    { code: '2330', name: '台積電', close: 980, changePct: -1.5, ma5: 1000, aboveMa5: false, newsCount: 2 },
    { code: '2454', name: '聯發科', close: 1450, changePct: 3.2, ma5: 1400, aboveMa5: true, newsCount: 0 },
    { code: '2317', name: '鴻海', close: 200, changePct: 0.5, ma5: 195, aboveMa5: true, newsCount: 0 },
  ];
  const alerts = {
    '2330': { buy: 985, stop: 990, target: 1100 },
    '2454': { buy: null, stop: null, target: 1420 },
  };
  const res = fn.evaluateWatchlistAlerts(['2330', '2454', '2317'], stocks, alerts);
  assert.equal(res.length, 2);
  assert.deepEqual(
    Array.from(res[0].triggers, (t) => t.kind),
    ['stop', 'buy', 'below_ma5', 'news']
  );
  assert.deepEqual(
    Array.from(res[1].triggers, (t) => t.kind),
    ['target']
  );
});

// ==================== 9. FULL 12-KEY BACKUP / RESTORE & SYNC CODE ====================
test('Full-site 12-key backup/restore & sync encode/decode round-trip (merge & overwrite)', async () => {
  const sampleState = {
    watchlist: ['2330', '00878'],
    notes: { '2330': '法說亮眼' },
    priceAlerts: { '2330': { buy: 950, stop: 920, target: 1150 } },
    vipThreshold: 1000,
    etfCombo: [{ code: '00878', wan: 50 }],
    holdings: [{ id: 'h1', code: '2330', cost: 900, shares: 1000, divRcv: 4000 }],
    customPresets: [{ id: 'p1', name: '純外資', filters: { chip: 'vip_pure' } }],
    journal: [{ id: 'j1', date: '2026-12-18', code: '2330', entry: 950, exit: 1010, lots: 1 }],
    riskCapWan: 200,
    riskPct: 1.5,
    customGroups: [{ id: 'g1', name: 'AI核心', codes: ['2330', '2382'] }],
    paper: { initialCap: 1500000, withFee: true, orders: [{ id: 'o1', code: '2330', signalDate: '2026-12-18', entryPrice: 960 }] },
  };

  const payload = fn.buildFullBackupPayload(sampleState, false);
  // Every one of the 12 core keys + tw_v75_alerts must be present
  for (const k of fn.FULL_BACKUP_CORE_KEYS) {
    assert.ok(Object.prototype.hasOwnProperty.call(payload.data, k), `Missing core key ${k}`);
  }
  assert.ok(Object.prototype.hasOwnProperty.call(payload.data, 'tw_v75_alerts'));
  assert.equal(payload.data.tw_v25_theme, 'light');

  // Gzip sync code round-trip (uses native CompressionStream / DecompressionStream in Node 22)
  const syncCode = await fn.encodeSyncText(payload);
  assert.ok(syncCode.startsWith('TWS75Z:') || syncCode.startsWith('TWS75B:'));
  const decoded = await fn.decodeSyncText(syncCode);
  const parsed = fn.parseFullBackupPayload(decoded);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.counts.watchlist, 2);
  assert.equal(parsed.counts.holdings, 1);
  assert.equal(parsed.counts.alerts, 1);
  assert.equal(parsed.counts.paper, 1);

  // Base64 fallback sync format (TWS75B:) also decodes cleanly
  const b64Code = 'TWS75B:' + fn.bytesToBase64Url(new TextEncoder().encode(JSON.stringify(payload)));
  const b64Parsed = fn.parseFullBackupPayload(await fn.decodeSyncText(b64Code));
  assert.equal(b64Parsed.ok, true);
  assert.equal(b64Parsed.counts.watchlist, 2);

  // Merge mode keeps existing entries and appends incoming without duplication
  const existing = {
    watchlist: ['2454', '2330'],
    notes: { '2454': '既有筆記' },
    priceAlerts: { '2454': { buy: 1200, stop: null, target: null } },
    etfCombo: [{ code: '0056', wan: 30 }],
    holdings: [{ id: 'h0', code: '2454', cost: 1200, shares: 500, divRcv: 0 }],
    customPresets: [],
    customGroups: [],
    journal: [],
    paper: { initialCap: 1000000, withFee: true, orders: [] },
    riskCapWan: 100,
    riskPct: 2,
    vipThreshold: 500,
    theme: 'dark',
  };
  const merged = fn.applyFullBackupData(existing, parsed.data, 'merge');
  assert.deepEqual(Array.from(merged.watchlist), ['2454', '2330', '00878']);
  assert.equal(merged.holdings.length, 2);
  assert.equal(merged.etfCombo.length, 2);
  assert.ok(merged.priceAlerts['2454'] && merged.priceAlerts['2330']);

  // Overwrite mode replaces completely
  const overwritten = fn.applyFullBackupData(existing, parsed.data, 'overwrite');
  assert.deepEqual(Array.from(overwritten.watchlist), ['2330', '00878']);
  assert.equal(overwritten.holdings.length, 1);
  assert.equal(overwritten.vipThreshold, 1000);
  assert.equal(overwritten.theme, 'light');

  // Invalid payloads rejected gracefully
  assert.equal(fn.parseFullBackupPayload(null).ok, false);
  assert.equal(fn.parseFullBackupPayload([]).ok, false);
  assert.equal(fn.parseFullBackupPayload({ hello: 'world' }).ok, false);
});

// ==================== 10. STATIC RED-LINE CONTRACT AUDIT ====================
test('index.html adheres to AGENTS.md red lines (12 keys, no alert/confirm/prompt, privacy meta, 6 desktop tabs, v7.5)', () => {
  const immutable12 = [
    'tw_v25_watchlist', 'tw_v25_notes', 'tw_v25_theme',
    'tw_v30_vip_threshold', 'tw_v36_etf_combo', 'tw_v37_holdings',
    'tw_v45_custom_presets', 'tw_v45_journal', 'tw_v45_risk_cap',
    'tw_v45_risk_pct', 'tw_v55_custom_groups', 'tw_v65_paper',
  ];
  for (const key of immutable12) {
    assert.ok(SCRIPT_SRC.includes(`'${key}'`), `Immutable localStorage key missing from index.html: ${key}`);
  }

  // Zero native alert / confirm / prompt calls in script
  assert.equal(/\b(?:window\.)?(?:alert|confirm|prompt)\s*\(/.test(SCRIPT_SRC), false, 'Forbidden native dialog call found');

  // Privacy & crawler protection preserved
  assert.ok(HTML.includes('noindex, nofollow'), 'Missing noindex, nofollow meta tag');
  assert.ok(HTML.includes('no-referrer'), 'Missing no-referrer meta tag');

  // Single-row 6 desktop tabs + 6 mobile tabs preserved
  const desktopTabs = HTML.match(/class="nav-tab\s/g) || [];
  const mobileTabs = HTML.match(/class="nav-tab-mobile\s/g) || [];
  assert.equal(desktopTabs.length, 6, `Expected exactly 6 desktop nav tabs, found ${desktopTabs.length}`);
  assert.equal(mobileTabs.length, 6, `Expected exactly 6 mobile nav tabs, found ${mobileTabs.length}`);

  // Zero duplicate top-level function declarations (prevents accidental shadowing)
  const fnNames = [...SCRIPT_SRC.matchAll(/^[ \t]{4}(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(/gm)].map((m) => m[1]);
  const counts = new Map();
  fnNames.forEach((n) => counts.set(n, (counts.get(n) || 0) + 1));
  const dupFns = [...counts.entries()].filter(([, c]) => c > 1).map(([n]) => n);
  assert.deepEqual(dupFns, [], `Duplicate top-level functions detected in index.html: ${dupFns.join(', ')}`);

  // Version v7.5 synced in title, h1, footer
  assert.ok(/<title>[^<]*v7\.5[^<]*<\/title>/.test(HTML), 'Missing v7.5 in <title>');
  assert.ok(/<h1[\s\S]*?v7\.5[\s\S]*?<\/h1>/.test(HTML), 'Missing v7.5 in <h1>');
  assert.ok(/<footer[\s\S]*v7\.5[\s\S]*<\/footer>/.test(HTML), 'Missing v7.5 in <footer>');
});
