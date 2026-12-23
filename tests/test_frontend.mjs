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
    ['function', 'isSblCover'],
    ['function', 'isSblShort'],
    ['function', 'isRsLeader'],
    ['function', 'buildPostMarketBriefing'],
    ['function', 'toFiniteNumOrNull'],
    ['function', 'normalizeLabScorecard'],
    ['function', 'normalizeLabBrokerDna'],
    ['function', 'lookupLabBrokerDna'],
    ['function', 'getLabBrokerDnaBadgeInfo'],
    ['function', 'buildBrokerDnaInlineBadge'],
    ['function', 'getLabStatGradeMeta'],
    ['function', 'getLabRegimeFitMeta'],
    ['function', 'buildLabRegimeRadar'],
    ['function', 'resolveLabStrategyForFilter'],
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
test('index.html adheres to AGENTS.md red lines (12 keys + tw_v75_alerts, no alert/confirm/prompt, privacy meta, 6 tabs, 12 screener cols, v7.7)', () => {
  const immutable12 = [
    'tw_v25_watchlist', 'tw_v25_notes', 'tw_v25_theme',
    'tw_v30_vip_threshold', 'tw_v36_etf_combo', 'tw_v37_holdings',
    'tw_v45_custom_presets', 'tw_v45_journal', 'tw_v45_risk_cap',
    'tw_v45_risk_pct', 'tw_v55_custom_groups', 'tw_v65_paper',
  ];
  for (const key of [...immutable12, 'tw_v75_alerts']) {
    assert.ok(SCRIPT_SRC.includes(`'${key}'`), `Protected localStorage key missing from index.html: ${key}`);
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

  // Screener main table locked strictly at 12 columns (v7.6 RS badge embedded without adding 13th column)
  const scrTableMatch = HTML.match(/<section id="view-screener"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
  assert.ok(scrTableMatch, 'Could not locate screener table thead');
  const thCount = (scrTableMatch[1].match(/<th\b/g) || []).length;
  assert.equal(thCount, 12, `Expected exactly 12 screener table columns, found ${thCount}`);

  // Old TPEx day-trade restriction wording removed
  assert.equal(HTML.includes('僅上市提供'), false, 'Legacy 僅上市提供 day-trade text should be removed');

  // Zero duplicate top-level function declarations (prevents accidental shadowing)
  const fnNames = [...SCRIPT_SRC.matchAll(/^[ \t]{4}(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(/gm)].map((m) => m[1]);
  const counts = new Map();
  fnNames.forEach((n) => counts.set(n, (counts.get(n) || 0) + 1));
  const dupFns = [...counts.entries()].filter(([, c]) => c > 1).map(([n]) => n);
  assert.deepEqual(dupFns, [], `Duplicate top-level functions detected in index.html: ${dupFns.join(', ')}`);

  // Version v7.7 synced in title, h1, footer
  assert.ok(/<title>[^<]*v7\.7[^<]*<\/title>/.test(HTML), 'Missing v7.7 in <title>');
  assert.ok(/<h1[\s\S]*?v7\.7[\s\S]*?<\/h1>/.test(HTML), 'Missing v7.7 in <h1>');
  assert.ok(/<footer[\s\S]*v7\.7[\s\S]*<\/footer>/.test(HTML), 'Missing v7.7 in <footer>');

  // v7.7 loosely-coupled Lab API resilience primitives
  assert.ok(SCRIPT_SRC.includes('Promise.allSettled'), 'Expected Promise.allSettled for independent Lab API fetches');
  assert.ok(SCRIPT_SRC.includes('AbortController'), 'Expected AbortController timeout guard for Lab API fetches');
});

// ==================== 11. v7.6 SBL & RS RATING FILTERS ====================
test('isSblCover and isSblShort enforce sblAvailable === true and distinguish missing from zero', () => {
  assert.equal(fn.isSblCover({ sblAvailable: true, sblChg: -300 }), true);
  assert.equal(fn.isSblCover({ sblAvailable: true, sblChg: -299 }), false);
  assert.equal(fn.isSblCover({ sblAvailable: false, sblChg: -900 }), false);
  assert.equal(fn.isSblCover({ sblAvailable: true, sblChg: null }), false);

  assert.equal(fn.isSblShort({ sblAvailable: true, sblChg: 300 }), true);
  assert.equal(fn.isSblShort({ sblAvailable: true, sblChg: 299 }), false);
  assert.equal(fn.isSblShort({ sblAvailable: false, sblChg: 900 }), false);
  assert.equal(fn.isSblShort({ sblAvailable: true, sblChg: 0 }), false);
});

test('isRsLeader enforces RS >= 85 threshold and handles null/ETF cleanly', () => {
  assert.equal(fn.isRsLeader({ rsRating: 85 }), true);
  assert.equal(fn.isRsLeader({ rsRating: 99 }), true);
  assert.equal(fn.isRsLeader({ rsRating: 84 }), false);
  assert.equal(fn.isRsLeader({ rsRating: null }), false);
  assert.equal(fn.isRsLeader({}), false);
});

// ==================== 12. v7.6 POST-MARKET 3-MINUTE BRIEFING AGGREGATOR ====================
test('buildPostMarketBriefing aggregates all 4 prop-desk steps accurately', () => {
  const stocks = [
    {
      code: '4979', name: '華星光', market: 'TPEx', sector: '通信網路業',
      close: 199.5, change: 18.0, changePct: 9.92, turnover: 55.2, ma5: 180, aboveMa5: true,
      instAvailable: true, instTotal: 5170, instStreak: 4, marginAvailable: true, marginChg: -420,
      dayTradeAvailable: true, dayTradeRatio: 61.4,
      sblAvailable: true, sblBalance: 4120, sblChg: -480, sblSell: 120, sblReturn: 600,
      rsRating: 96, isDisposal: true, disposalInfo: '處置期間 115/12/15~115/12/23', newsCount: 2,
      vipNetLots: 1200, vipBuyBrokers: [{ name: '凱基-台北', role: '隔日沖', net: 1200 }],
    },
    {
      code: '2368', name: '金像電', market: 'TWSE', sector: '電子零組件業',
      close: 254.5, change: 17.5, changePct: 7.38, turnover: 55.4, ma5: 236, aboveMa5: true,
      instAvailable: true, instTotal: 5690, instStreak: 3, marginAvailable: true, marginChg: -320,
      dayTradeAvailable: true, dayTradeRatio: 39.5,
      sblAvailable: true, sblBalance: 5210, sblChg: -190, sblSell: 110, sblReturn: 300,
      rsRating: 88, newsCount: 0,
      vipNetLots: 860, vipBuyBrokers: [{ name: '美林', role: '外資券商', net: 615 }, { name: '凱基-信義', role: '波段型分點', net: 245 }],
    },
    {
      code: '3026', name: '禾伸堂', market: 'TWSE', sector: '電子零組件業',
      close: 112.5, change: -5.5, changePct: -4.66, turnover: 21.1, ma5: 116.8, aboveMa5: false,
      instAvailable: true, instTotal: -2940, instStreak: -3, marginAvailable: true, marginChg: 920,
      dayTradeAvailable: true, dayTradeRatio: 22.1,
      sblAvailable: true, sblBalance: 4950, sblChg: 540, sblSell: 610, sblReturn: 70,
      rsRating: 31, newsCount: 1,
      vipNetLots: -4420, vipBuyBrokers: [],
    },
    {
      code: '0050', name: '元大台灣50', market: 'TWSE', sector: 'ETF',
      close: 96.4, change: 0.85, changePct: 0.89, turnover: 41.0, ma5: 95.7, aboveMa5: true,
      instAvailable: true, instTotal: 5370, marginAvailable: true, marginChg: -180,
      sblAvailable: false, rsRating: null, vipBuyBrokers: [],
    },
  ];
  const macro = {
    latest: {
      taiex: 23500, taiexPct: 1.25, otc: 268.5, otcPct: 1.82,
      twseInstTotalYi: 240.5, twseForeignYi: 195.2, twseTrustYi: 45.3,
      txForeignOiNet: -28500, txForeignOiChg: 3200,
      top10SpecNearNet: 9250, top10SpecAllNet: 8872, top5SpecNearNet: 4100,
      mtxRetailRatio: -12.4, tmfRetailRatio: -8.1, pcOiRatio: 118.5,
    },
  };
  const watchlist = ['4979', '3026'];
  const holdings = [{ id: 'h1', code: '3026', cost: 120, shares: 1000 }];
  const priceAlerts = { '4979': { buy: null, stop: null, target: 195 } };

  const b = fn.buildPostMarketBriefing(stocks, macro, watchlist, holdings, priceAlerts, 500, '2026-12-22');

  // Step 1: includes Top-10 Specific Traders & retail contrarian signal in verdict
  assert.equal(b.step1.top10SpecNearNet, 9250);
  assert.equal(b.step1.top10SpecAllNet, 8872);
  assert.ok(b.step1.verdict.includes('十大特定法人近月偏多淨留倉 +9,250 口'));
  assert.ok(b.step1.verdict.includes('小台散戶偏空'));

  // Step 2: excludes ETF 0050; counts RS >= 85 (4979 + 2368 = 2)
  assert.equal(b.step2.rs85Total, 2);
  assert.ok(b.step2.topRsSectors.length >= 1);

  // Step 3: pure VIP picks 2368 (not 4979 which is 100% day-trade); SBL cover/short ranked properly; risk radar counts accurate
  assert.deepEqual(Array.from(b.step3.pureVipTop5, (x) => x.code), ['2368']);
  assert.deepEqual(Array.from(b.step3.rsInstTop5, (x) => x.code), ['4979', '2368']);
  assert.equal(b.step3.sblReady, true);
  assert.deepEqual(Array.from(b.step3.sblCoverTop5, (x) => x.code), ['4979', '2368']);
  assert.deepEqual(Array.from(b.step3.sblShortTop5, (x) => x.code), ['3026']);
  assert.equal(b.step3.riskRadar.dayTradeHotCount, 1);
  assert.equal(b.step3.riskRadar.vipDayTradeHeavyCount, 1);
  assert.equal(b.step3.riskRadar.disposalSoonList.length, 1);
  assert.equal(b.step3.riskRadar.disposalSoonList[0].daysLeft, 1);

  // Step 4: watchlist alerts (4979 target+news, 3026 below_ma5+news) & holding anomaly (3026 below_ma5+drop+news)
  assert.equal(b.step4.watchlistAlerts.length, 2);
  assert.equal(b.step4.holdingAlerts.length, 1);
  assert.equal(b.step4.holdingAlerts[0].code, '3026');
  assert.ok(b.step4.holdingAlerts[0].triggers.some((t) => t.kind === 'drop'));
});

test('buildPostMarketBriefing degrades gracefully when SBL is deferred or macro is empty', () => {
  const stocks = [
    {
      code: '2330', name: '台積電', market: 'TWSE', sector: '半導體業',
      close: 1085, change: 10, changePct: 0.93, turnover: 320, ma5: 1070, aboveMa5: true,
      instAvailable: false, marginAvailable: false, dayTradeAvailable: false,
      sblAvailable: false, sblBalance: null, sblChg: null, rsRating: null, vipBuyBrokers: [],
    },
  ];
  const b = fn.buildPostMarketBriefing(stocks, {}, [], [], {}, 500, '2026-12-22');
  assert.equal(b.step3.sblReady, false);
  assert.equal(b.step3.sblCoverTop5.length, 0);
  assert.equal(b.step3.sblShortTop5.length, 0);
  assert.equal(b.step1.top10SpecNearNet, null);
  assert.ok(typeof b.step1.verdict === 'string' && b.step1.verdict.length > 0);
  assert.equal(b.step2.rs85Total, 0);
});

// ==================== 13. v7.7 BACKTEST LAB ECOSYSTEM SYNC ====================
test('normalizeLabBrokerDna & lookupLabBrokerDna preserve hyphenated keys and block prototype keys', () => {
  const raw = {
    schema_version: '5.0.1',
    days_count: 52,
    broker_count: 2,
    brokers: {
      '凱基-台北': {
        role: '隔日沖',
        style_tag: '隔日沖｜追高風險分點',
        grade: '追高風險分點',
        grade_code: 'daytrade_warn',
        samples: 250,
        t5_samples: 225,
        reverse_dump_pct: 52.4,
        t5_alpha_pct: -1.88,
        beat_market_rate: 41.8,
      },
      '凱基-市政': {
        role: '波段型分點',
        style_tag: '波段｜抗跌穩健分點',
        grade: '抗跌穩健分點',
        grade_code: 'swing_star',
        samples: 12,
        t5_samples: 8,
        reverse_dump_pct: 20.0,
        t5_alpha_pct: 1.45,
        beat_market_rate: 58.3,
      },
      __proto__: { grade: 'hacked' },
    },
  };
  const dna = fn.normalizeLabBrokerDna(raw);
  assert.ok(dna);
  assert.equal(dna.days_count, 52);
  const kgtp = fn.lookupLabBrokerDna('凱基-台北', dna);
  assert.ok(kgtp);
  assert.equal(kgtp.t5_alpha_pct, -1.88);
  assert.equal(kgtp.reverse_dump_pct, 52.4);

  // Fullwidth hyphen should NOT accidentally match halfwidth key
  assert.equal(fn.lookupLabBrokerDna('凱基－台北', dna), null);
  // Prototype keys blocked safely
  assert.equal(fn.lookupLabBrokerDna('toString', dna), null);
  assert.equal(fn.lookupLabBrokerDna('constructor', dna), null);
  assert.equal(fn.lookupLabBrokerDna('__proto__', dna), null);
  assert.equal(fn.lookupLabBrokerDna('不存在分點', dna), null);
});

test('getLabBrokerDnaBadgeInfo & buildBrokerDnaInlineBadge handle low sample, high dump, and XSS escaping', () => {
  const dna = fn.normalizeLabBrokerDna({
    brokers: {
      '凱基-台北': {
        style_tag: '隔日沖<script>alert(1)</script>',
        grade: '追高<b>風險</b>',
        grade_code: 'daytrade_warn',
        t5_samples: 225,
        reverse_dump_pct: 55.0,
        t5_alpha_pct: -1.8,
        beat_market_rate: 40.0,
      },
      '新分點-測試': {
        style_tag: '觀察中',
        grade: '觀察分點',
        grade_code: 'neutral',
        t5_samples: 6,
        reverse_dump_pct: 15.0,
        t5_alpha_pct: 2.3,
        beat_market_rate: 60.0,
      },
    },
  });

  const warnInfo = fn.getLabBrokerDnaBadgeInfo(fn.lookupLabBrokerDna('凱基-台北', dna));
  assert.equal(warnInfo.isHighDump, true);
  assert.equal(warnInfo.isLowSample, false);

  const warnHtml = fn.buildBrokerDnaInlineBadge('凱基-台北', dna);
  assert.ok(warnHtml.includes('倒貨55%'));
  assert.ok(warnHtml.includes('tw-down'));
  assert.ok(!warnHtml.includes('<script>'));
  assert.ok(warnHtml.includes('&lt;script&gt;'));
  assert.ok(warnHtml.includes('&lt;b&gt;風險&lt;/b&gt;'));

  const lowInfo = fn.getLabBrokerDnaBadgeInfo(fn.lookupLabBrokerDna('新分點-測試', dna));
  assert.equal(lowInfo.isLowSample, true);
  assert.equal(lowInfo.isHighDump, false);

  const lowHtml = fn.buildBrokerDnaInlineBadge('新分點-測試', dna);
  assert.ok(lowHtml.includes('樣本少'));
  assert.ok(lowHtml.includes('tw-up'));
  assert.ok(lowHtml.includes('+2.3%'));
  assert.equal(fn.buildBrokerDnaInlineBadge('未知', dna), '');
});

test('getLabStatGradeMeta, getLabRegimeFitMeta, and buildLabRegimeRadar rank favorable strategies properly', () => {
  assert.equal(fn.getLabStatGradeMeta('robust').label, '實戰過關');
  assert.equal(fn.getLabStatGradeMeta('pass').label, '統計顯著');
  assert.equal(fn.getLabStatGradeMeta('borderline').label, '邊緣待觀察');
  assert.equal(fn.getLabStatGradeMeta('noise').label, '雜訊警戒');
  assert.equal(fn.getLabRegimeFitMeta('favorable').label, '盤勢適配');
  assert.equal(fn.getLabRegimeFitMeta('neutral').label, '盤勢中性');
  assert.equal(fn.getLabRegimeFitMeta('avoid').label, '建議避開');

  const raw = {
    schema_version: '5.0.1',
    days_count: 1213,
    date_range: ['2021-12-21', '2026-12-22'],
    current_regime: 'bear',
    current_regime_zh: '空頭',
    benchmark_5y_pct: 53.2,
    strategies: {
      s_noise: { name: '雜訊策略', current_regime_fit: 'favorable', best_verified: { stat_grade: 'noise', sharpe: 2.0, cagr: 30, oos_cagr: 10, suggested_max_pos_wan: 500, slippage_2x_positive: true } },
      s_pass: { name: '顯著策略', current_regime_fit: 'favorable', best_verified: { stat_grade: 'pass', sharpe: 1.5, cagr: 22, oos_cagr: 12, suggested_max_pos_wan: 800, slippage_2x_positive: true } },
      s_robust_a: { name: '穩健A', current_regime_fit: 'favorable', best_verified: { stat_grade: 'robust', sharpe: 2.8, cagr: 35, oos_cagr: 20, suggested_max_pos_wan: 600, slippage_2x_positive: true } },
      s_robust_b: { name: '穩健B', current_regime_fit: 'favorable', best_verified: { stat_grade: 'robust', sharpe: 3.2, cagr: 40, oos_cagr: 25, suggested_max_pos_wan: 900, slippage_2x_positive: true } },
      s_avoid: { name: '應避開策略', current_regime_fit: 'avoid', best_verified: { stat_grade: 'noise', sharpe: -0.5, cagr: -5, oos_cagr: -3, suggested_max_pos_wan: 100, slippage_2x_positive: false } },
      s_neutral: { name: '中性策略', current_regime_fit: 'neutral', best_verified: { stat_grade: 'borderline', sharpe: 0.6, cagr: 8, oos_cagr: 4, suggested_max_pos_wan: 300, slippage_2x_positive: false } },
    },
  };
  const sc = fn.normalizeLabScorecard(raw);
  assert.ok(sc);
  const radar = fn.buildLabRegimeRadar(sc);
  assert.equal(radar.regimeZh, '空頭');
  assert.equal(radar.daysCount, 1213);
  assert.deepEqual(
    Array.from(radar.favorableTop3, (x) => x.key),
    ['s_robust_b', 's_robust_a', 's_pass']
  );
  assert.deepEqual(
    Array.from(radar.avoidList, (x) => x.key),
    ['s_avoid']
  );
});

test('resolveLabStrategyForFilter maps presets and filter states accurately', () => {
  const sc = fn.normalizeLabScorecard({
    strategies: {
      main_first_limit: { name: '底部放量首根漲停', limit_up_hindsight: true, best_verified: { stat_grade: 'robust', cagr: 49.7, sharpe: 3.62, mdd: -9.1, suggested_max_pos_wan: 564 } },
      rs_leader_breakout: { name: 'RS 90+ 領漲創高', uses_post_close_data: true, best_verified: { stat_grade: 'noise', cagr: 10.0, sharpe: 0.41, mdd: -36.2, suggested_max_pos_wan: 1549 } },
      chip_squeeze_turn: { name: '籌碼集中轉強', uses_post_close_data: true, best_verified: { stat_grade: 'noise', cagr: 7.2, sharpe: 0.39, mdd: -31.9, suggested_max_pos_wan: 1361 } },
      margin_drop_inst_buy: { name: '融資減法人接手', uses_post_close_data: true, best_verified: { stat_grade: 'noise', cagr: -3.2, sharpe: -0.09, mdd: -37.3, suggested_max_pos_wan: 4457 } },
    },
  });

  assert.equal(fn.resolveLabStrategyForFilter({}, 'first_limit', sc).key, 'main_first_limit');
  assert.equal(fn.resolveLabStrategyForFilter({ ma5: 'rs_leader' }, 'all', sc).key, 'rs_leader_breakout');
  assert.equal(fn.resolveLabStrategyForFilter({ chip: 'vip_pure' }, 'all', sc).key, 'chip_squeeze_turn');
  assert.equal(fn.resolveLabStrategyForFilter({ chip: 'clean_chips' }, 'all', sc).key, 'margin_drop_inst_buy');
  assert.equal(fn.resolveLabStrategyForFilter({ chip: 'ALL', ma5: 'ALL' }, 'all', sc), null);
  assert.equal(fn.resolveLabStrategyForFilter({}, 'first_limit', null), null);
});

test('v7.7 Lab normalizers degrade gracefully on null, empty, array, or malformed payloads', () => {
  for (const bad of [null, undefined, '', 123, [], {}, { strategies: [] }, { strategies: { a: null } }, { brokers: [] }, { brokers: {} }]) {
    assert.equal(fn.normalizeLabScorecard(bad), null);
    assert.equal(fn.normalizeLabBrokerDna(bad), null);
  }
  assert.equal(fn.buildLabRegimeRadar(null), null);
  assert.equal(fn.buildLabRegimeRadar({ strategies: {} }), null);
  assert.equal(fn.getLabBrokerDnaBadgeInfo(null), null);
});

