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
    ['function', 'fmtSigned'],
    ['function', 'twTickSize'],
    ['function', 'twLimitUpPrice'],
    ['function', 'isTwLimitUpPrice'],
    ['function', 'isStockLimitUp'],
    ['function', 'twLimitDownPrice'],
    ['function', 'isTwLimitDownPrice'],
    ['function', 'isStockLimitDown'],
    ['function', 'isEtf'],
    ['const', 'VIP_DEMO_CONFIG'],
    ['const', 'BROKER_HQ_NAMES'],
    ['const', 'TOP4_DT_TOXIC_BROKERS'],
    ['function', 'calcTop4ToxicDumpRisk'],
    ['function', 'normalizeBrokerRole'],
    ['function', 'calcVipPurity'],
    ['const', 'VIP_ROLE_BOARDS'],
    ['function', 'getBrokerBoardMeta'],
    ['const', 'BUILTIN_GROUPS'],
    ['function', 'calcShortMarginRatio'],
    ['function', 'parseDisposalEndIso'],
    ['function', 'calcDisposalDaysLeft'],
    ['function', 'calcEtfFillStats'],
    ['function', 'evaluateWatchlistAlerts'],
    ['const', 'STORAGE_QUOTA_KB'],
    ['const', 'STORAGE_WARN_PCT'],
    ['const', 'SAFE_PRUNE_DAYS'],
    ['function', 'classifyStorageKey'],
    ['function', 'measureLocalStorageQuota'],
    ['function', 'parseIsoDateUtcMs'],
    ['function', 'computeSafePrunePreview'],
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
    ['function', 'buildBrokerBehaviorBadges'],
    ['function', 'buildBrokerBehaviorBadgesHtml'],
    ['function', 'getLabStatGradeMeta'],
    ['function', 'getLabRegimeFitMeta'],
    ['function', 'buildLabRegimeRadar'],
    ['function', 'resolveLabStrategyForFilter'],
    ['function', 'colorClass'],
    ['const', 'CHIP_FILTER_OPTIONS'],
    ['const', 'PATTERN_FILTER_OPTIONS'],
    ['function', 'lookupFundamentalDecoded'],
    ['function', 'hasFundamentalHardMine'],
    ['function', 'passesPitBasic'],
    ['function', 'resolvePulseTop3SubthemeCodes'],
    ['function', 'normalizeFilterArray'],
    ['function', 'normalizeFilterState'],
    ['function', 'normalizeCustomPresetsList'],
    ['function', 'computeFundamentalsReadiness'],
    ['function', 'matchesChipCondition'],
    ['function', 'matchesPatternCondition'],
    ['function', 'matchesMultiFilters'],
    ['function', 'buildFourDimPresetConfig'],
    ['function', 'buildFundamentalsStripHtml'],
    ['function', 'buildFundamentalsPkCellHtml'],
    ['function', 'twAlignPriceToTick'],
    ['function', 'fmtTwTickPrice'],
    ['function', 'hasHighDumpLabBroker'],
    ['function', 'normalizeSmartStopSpec'],
    ['function', 'calcSmartOrderLevels'],
    ['function', 'buildSmartOrderCandidates'],
    ['function', 'formatSmartOrderMemo'],
    ['function', 'buildSectorRotation'],
    ['function', 'buildPortfolioRiskRadar'],
    ['function', 'buildJournalSnapshotText'],
    ['function', 'mergeJournalMemoWithSnapshot'],
    ['function', 'isFlexibleParStock'],
    ['function', 'isOutlierDividendStock'],
    ['function', 'isExtremeDividendNoCalc'],
    ['function', 'getStockDivWarningBadges'],
    ['function', 'filterStockDivRows'],
    ['function', 'calcStockDivProjection'],
    ['const', 'PULSE_API_URL'],
    ['const', 'PULSE_SITE_URL'],
    ['function', 'normalizePulseApi'],
    ['function', 'lookupPulseDumpRisk'],
    ['function', 'buildPositionGuideStripHtml'],
    ['function', 'buildDetailTechBadgesHtml'],
    ['function', 'buildPulseSummaryHtml'],
    ['function', 'parseDeepLinkParams'],
    ['function', 'resolveDeepLinkAction'],
    ['const', 'FUND_API_URL'],
    ['const', 'FUND_SITE_URL'],
    ['function', 'decodeFundamentalEntry'],
    ['function', 'normalizeFundamentalApi'],
    ['function', 'buildFundamentalMicroBadgeHtml'],
    ['function', 'buildFundamentalDetailStripHtml'],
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
    URLSearchParams,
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
test('index.html adheres to AGENTS.md red lines (12 keys + tw_v75_alerts, no alert/confirm/prompt, privacy meta, 6 tabs, 12 screener cols, v7.9)', () => {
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

  // Screener main table locked strictly at 12 columns (v7.6 RS badge & v7.8 fundamentals do not add 13th column)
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

  // Version v8.2.1 synced in title, h1, footer
  assert.ok(/<title>[^<]*v8\.2\.1[^<]*<\/title>/.test(HTML), 'Missing v8.2.1 in <title>');
  assert.equal(/<title>[^<]*雙站實驗室 v5\.2[^<]*<\/title>/.test(HTML), false, 'Hardcoded 雙站實驗室 v5.2 should be removed from <title>');
  assert.ok(/<title>[^<]*四站生態鏈[^<]*<\/title>/.test(HTML), 'Expected 四站生態鏈 in <title>');
  assert.ok(/<h1[\s\S]*?v8\.2\.1[\s\S]*?<\/h1>/.test(HTML), 'Missing v8.2.1 in <h1>');
  assert.ok(/<footer[\s\S]*v8\.2\.1[\s\S]*<\/footer>/.test(HTML), 'Missing v8.2.1 in <footer>');

  // v7.9.1 dividend outlier guard toggle defaults ON
  assert.ok(/<button[^>]*id="sdExcludeOutlierBtn"[^>]*aria-pressed="true"/.test(HTML), 'Expected #sdExcludeOutlierBtn to default to aria-pressed="true"');

  // v7.7 loosely-coupled Lab API resilience primitives
  assert.ok(SCRIPT_SRC.includes('Promise.allSettled'), 'Expected Promise.allSettled for independent Lab API fetches');
  assert.ok(SCRIPT_SRC.includes('AbortController'), 'Expected AbortController timeout guard for Lab API fetches');

  // v7.8 multi-select AND filter & independent RS>= DOM hooks
  for (const domId of ['minRs', 'activeMultiPillsBar', 'chipMultiBtn', 'chipMultiMenu', 'patternMultiBtn', 'patternMultiMenu']) {
    assert.ok(HTML.includes(`id="${domId}"`), `Missing v7.8 filter DOM hook: #${domId}`);
  }

  // v7.9 cockpit & journal snapshot DOM hooks, sessionStorage-only collapse, dynamic Lab text, and no sizing suggestions
  for (const domId of ['homeCockpitCard', 'cockpitCollapseBtn', 'homeCockpitBody', 'cockpitTabContent', 'tjSnapshotBtn', 'closeTradeSnapshotBtn', 'screenerTableCard']) {
    assert.ok(HTML.includes(`id="${domId}"`), `Missing v7.9 DOM hook: #${domId}`);
  }
  assert.ok(SCRIPT_SRC.includes('sessionStorage.getItem(COCKPIT_COLLAPSED_SESSION_KEY)'), 'Cockpit collapse must read from sessionStorage');
  assert.ok(SCRIPT_SRC.includes('sessionStorage.setItem(COCKPIT_COLLAPSED_SESSION_KEY'), 'Cockpit collapse must write to sessionStorage');
  assert.equal(/safeWriteStorage\([^)]*cockpit/i.test(SCRIPT_SRC), false, 'Cockpit state must NOT write to localStorage');
  assert.equal(/localStorage\.[^;\n]*cockpit/i.test(SCRIPT_SRC), false, 'Cockpit state must NOT touch localStorage');
  assert.equal(HTML.includes('16 組回測報表'), false, 'Hardcoded 16 組回測報表 should be replaced with dynamic Lab strategy_count');
  assert.equal(HTML.includes('實驗室 5 年策略盤勢雷達'), false, 'Hardcoded 5 年策略盤勢雷達 should be replaced with dynamic Lab span_years');
  const v79SectionMatch = SCRIPT_SRC.match(/v7\.9 PROP-DESK COCKPIT[\s\S]*?function showToast/);
  assert.ok(v79SectionMatch, 'Could not isolate v7.9 smart-order code section');
  for (const banned of ['建議買進張數', '建議張數', '買進張數']) {
    assert.equal(v79SectionMatch[0].includes(banned), false, `Forbidden position sizing wording found in v7.9 smart-order section: ${banned}`);
  }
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

// ==================== 14. v7.8 MULTI-SELECT AND FILTERS, RS>= & FUNDAMENTALS ====================
test('v7.8 multi-select chip & pattern filters enforce AND intersection cleanly', () => {
  const stocks = [
    {
      code: '2368', name: '金像電', close: 254.5, ma20: 229.0,
      instAvailable: true, foreign: 3920, trust: 1450, dealer: 320, instTotal: 5690,
      sblAvailable: true, sblChg: -450, vipNetLots: 860,
      vipBuyBrokers: [{ name: '美林', role: '外資券商', net: 615 }, { name: '凱基-信義', role: '波段型分點', net: 245 }],
    },
    {
      code: '4979', name: '華星光', close: 199.5, ma20: 171.2,
      instAvailable: true, foreign: 3820, trust: 940, dealer: 410, instTotal: 5170,
      sblAvailable: true, sblChg: -480, vipNetLots: 2450,
      vipBuyBrokers: [{ name: '凱基-台北', role: '隔日沖', net: 1540 }], // not pure swing/foreign
    },
    {
      code: '2330', name: '台積電', close: 1000, ma20: 1052.0, // below 20MA
      instAvailable: true, foreign: 5000, trust: 1000, dealer: 500, instTotal: 6500,
      sblAvailable: true, sblChg: -400, vipNetLots: 800,
      vipBuyBrokers: [{ name: '高盛', role: '外資券商', net: 800 }],
    },
    {
      code: '2454', name: '聯發科', close: 1300, ma20: 1200.0,
      instAvailable: true, foreign: 2000, trust: 500, dealer: -50, instTotal: 2450, // dealer negative
      sblAvailable: true, sblChg: -400, vipNetLots: 600,
      vipBuyBrokers: [{ name: '瑞銀', role: '外資券商', net: 600 }],
    },
  ];

  // Real-world combo: pure swing/foreign VIP + all 3 institutions buying + SBL short cover + above 20MA
  const combo = { chip: ['vip_pure', 'inst_sync', 'sbl_cover'], ma5: ['above_ma20'] };
  const matched = stocks.filter((s) => fn.matchesMultiFilters(s, combo));
  assert.deepEqual(matched.map((x) => x.code), ['2368']);

  // inst_buy matches positive instTotal even when dealer is slightly negative
  assert.equal(fn.matchesChipCondition(stocks[3], 'inst_buy'), true);
  assert.equal(fn.matchesChipCondition(stocks[3], 'inst_sync'), false);

  // Empty arrays match all (no restriction)
  assert.equal(stocks.filter((s) => fn.matchesMultiFilters(s, { chip: [], ma5: [] })).length, 4);
});

test('v7.8 independent minRs (1-99) stacks with multi-select filters and coexists with rs_leader', () => {
  const mk = (code, rs, gm, close, ma20) => ({ code, rsRating: rs, grossMargin: gm, close, ma20, instAvailable: true, instTotal: 100 });
  const list = [mk('A1', 92, 40, 100, 90), mk('B1', 86, 20, 100, 90), mk('C1', 75, 45, 100, 90), mk('0050', null, null, 95, 90)];
  const ready = fn.computeFundamentalsReadiness(list);

  // Independent minRs=90 + gross_margin_30 + inst_buy
  const f1 = { chip: ['inst_buy'], ma5: ['gross_margin_30'], minRs: '90' };
  assert.deepEqual(list.filter((s) => fn.matchesMultiFilters(s, f1, { fundReady: ready })).map((s) => s.code), ['A1']);

  // minRs clamped to 1..99
  assert.equal(fn.normalizeFilterState({ minRs: '150' }).minRs, '99');
  assert.equal(fn.normalizeFilterState({ minRs: '0' }).minRs, '');
  assert.equal(fn.normalizeFilterState({ minRs: '-5' }).minRs, '');

  // Coexists with legacy rs_leader (RS>=85) cleanly
  const f2 = { chip: [], ma5: ['rs_leader'], minRs: '80' };
  assert.deepEqual(list.filter((s) => fn.matchesMultiFilters(s, f2, { fundReady: ready })).map((s) => s.code), ['A1', 'B1']);
});

test('v7.8 legacy string tw_v45_custom_presets normalize cleanly across preset load and backup round-trip', () => {
  assert.deepEqual(Array.from(fn.normalizeFilterArray('inst_buy')), ['inst_buy']);
  assert.deepEqual(Array.from(fn.normalizeFilterArray('ALL')), []);
  assert.deepEqual(Array.from(fn.normalizeFilterArray(['vip_pure', 'ALL', 'vip_pure', 'sbl_cover'])), ['vip_pure', 'sbl_cover']);

  const legacyPresets = [
    { id: 'old1', name: '舊法人策略', filters: { chip: 'inst_buy', ma5: 'ALL', market: 'TWSE' } },
    { id: 'old2', name: '舊漲停策略', filters: { chip: 'ALL', ma5: 'first_limit', minChangePct: '9.5' } },
    { id: 'new1', name: '新複選策略', filters: { chip: ['vip_pure', 'sbl_cover'], ma5: ['above_ma20'], minRs: '85' } },
    { bad: true },
  ];
  const norm = fn.normalizeCustomPresetsList(legacyPresets);
  assert.equal(norm.length, 3);
  assert.deepEqual(Array.from(norm[0].filters.chip), ['inst_buy']);
  assert.deepEqual(Array.from(norm[0].filters.ma5), []);
  assert.equal(norm[0].filters.minRs, '');
  assert.deepEqual(Array.from(norm[1].filters.ma5), ['first_limit']);
  assert.deepEqual(Array.from(norm[2].filters.chip), ['vip_pure', 'sbl_cover']);
  assert.equal(norm[2].filters.minRs, '85');

  // Backup parse & merge/overwrite round-trip normalizes legacy presets without data loss
  const parsed = fn.parseFullBackupPayload({
    version: '7.6',
    data: { tw_v45_custom_presets: legacyPresets },
  });
  assert.equal(parsed.ok, true);
  assert.equal(parsed.counts.presets, 3);
  assert.deepEqual(Array.from(parsed.data.tw_v45_custom_presets[0].filters.chip), ['inst_buy']);
  const applied = fn.applyFullBackupData({ customPresets: [] }, parsed.data, 'overwrite');
  assert.equal(applied.customPresets.length, 3);
  assert.equal(applied.customPresets[2].filters.minRs, '85');

  const bPayload = fn.buildFullBackupPayload({ customPresets: norm }, true);
  assert.equal(bPayload.version, '8.2.1');
});

test('v7.8 resolveLabStrategyForFilter supports multi-select arrays, minRs>=85, inst_sync, and legacy strings', () => {
  const sc = fn.normalizeLabScorecard({
    strategies: {
      main_first_limit: { name: '首根漲停', best_verified: { stat_grade: 'robust' } },
      rs_leader_breakout: { name: 'RS 領漲', best_verified: { stat_grade: 'pass' } },
      inst_sync_breakout: { name: '法人同步買', best_verified: { stat_grade: 'borderline' } },
      chip_squeeze_turn: { name: '籌碼集中', best_verified: { stat_grade: 'noise' } },
      margin_drop_inst_buy: { name: '資減法人買', best_verified: { stat_grade: 'noise' } },
    },
  });
  // Multi-select with minRs >= 85 resolves to rs_leader_breakout
  assert.equal(fn.resolveLabStrategyForFilter({ chip: ['vip_pure'], ma5: ['above_ma20'], minRs: '85' }, 'custom', sc).key, 'rs_leader_breakout');
  // inst_sync maps to inst_sync_breakout
  assert.equal(fn.resolveLabStrategyForFilter({ chip: ['inst_sync'], ma5: [] }, 'custom', sc).key, 'inst_sync_breakout');
  // first_limit in array keeps priority
  assert.equal(fn.resolveLabStrategyForFilter({ chip: ['vip_pure'], ma5: ['above_ma20', 'first_limit'], minRs: '90' }, 'custom', sc).key, 'main_first_limit');
  // Legacy single string format still works
  assert.equal(fn.resolveLabStrategyForFilter({ chip: 'clean_chips', ma5: 'ALL' }, 'custom', sc).key, 'margin_drop_inst_buy');
  assert.equal(fn.resolveLabStrategyForFilter({ chip: ['vip_pure'], ma5: [] }, 'custom', sc).key, 'chip_squeeze_turn');
  // minRs below 85 alone does not trigger rs_leader_breakout
  assert.equal(fn.resolveLabStrategyForFilter({ chip: [], ma5: [], minRs: '70' }, 'custom', sc), null);
});

test('v7.8 fundamental filters enforce thresholds when ready and degrade gracefully when unavailable', () => {
  const withFund = [
    { code: '2330', epsYtd: 78.75, grossMargin: 66.79, opMargin: 59.05, netMargin: 52.4, threeRatesUp: true },
    { code: '2881', epsYtd: 8.80, grossMargin: null, opMargin: null, netMargin: null, threeRatesUp: null }, // financial stock
    { code: '2409', epsYtd: -1.25, grossMargin: 8.5, opMargin: -4.2, netMargin: -5.1, threeRatesUp: false },
    { code: '0050', sector: 'ETF', epsYtd: null, grossMargin: null, opMargin: null, netMargin: null, threeRatesUp: null },
  ];
  const ready = fn.computeFundamentalsReadiness(withFund);
  assert.equal(ready.any, true);
  assert.deepEqual(withFund.filter((s) => fn.matchesPatternCondition(s, 'gross_margin_30', ready)).map((s) => s.code), ['2330']);
  assert.deepEqual(withFund.filter((s) => fn.matchesPatternCondition(s, 'op_margin_pos', ready)).map((s) => s.code), ['2330']);
  assert.deepEqual(withFund.filter((s) => fn.matchesPatternCondition(s, 'eps_pos', ready)).map((s) => s.code), ['2330', '2881']);
  assert.deepEqual(withFund.filter((s) => fn.matchesPatternCondition(s, 'three_rates_up', ready)).map((s) => s.code), ['2330']);

  // Graceful degradation when dataset has no fundamentals populated yet
  const noFund = [
    { code: '2330', aboveMa5: true, epsYtd: null, grossMargin: null, opMargin: null, netMargin: null, threeRatesUp: null },
    { code: '2454', aboveMa5: false, epsYtd: null, grossMargin: null, opMargin: null, netMargin: null, threeRatesUp: null },
  ];
  const notReady = fn.computeFundamentalsReadiness(noFund);
  assert.equal(notReady.any, false);
  assert.deepEqual(
    noFund.filter((s) => fn.matchesMultiFilters(s, { ma5: ['gross_margin_30', 'op_margin_pos', 'above_ma5'] }, { fundReady: notReady })).map((s) => s.code),
    ['2330']
  );
});

test('v7.8 fundamentals drawer strip & PK cell render YTD period, 三率三升 badge, financial N/A, ETF skip, and escape XSS', () => {
  const tsmcHtml = fn.buildFundamentalsStripHtml({
    code: '2330', finPeriod: '2026 Q1–Q3 累計', epsYtd: 78.75, grossMargin: 66.79, opMargin: 59.05, netMargin: 52.4, threeRatesUp: true,
  });
  assert.ok(tsmcHtml.includes('2026 Q1–Q3 累計'));
  assert.ok(tsmcHtml.includes('78.75 元'));
  assert.ok(tsmcHtml.includes('66.79%'));
  assert.ok(tsmcHtml.includes('三率三升'));
  assert.ok(tsmcHtml.includes('tw-up'));

  const finHtml = fn.buildFundamentalsStripHtml({
    code: '2881', finPeriod: '2026 Q1–Q3 累計', epsYtd: 8.8, grossMargin: null, opMargin: null, netMargin: null, threeRatesUp: null,
  });
  assert.ok(finHtml.includes('8.80 元'));
  assert.ok(finHtml.includes('N/A'));
  assert.equal(finHtml.includes('三率三升'), false);

  const xssHtml = fn.buildFundamentalsStripHtml({
    code: '2330', finPeriod: '<img src=x onerror=alert(1)>', epsYtd: 0, grossMargin: 0, opMargin: 0, netMargin: 0, threeRatesUp: false,
  });
  assert.equal(xssHtml.includes('<img'), false);
  assert.ok(xssHtml.includes('&lt;img'));
  assert.ok(xssHtml.includes('0.00 元'));
  assert.ok(xssHtml.includes('0.00%'));

  assert.equal(fn.buildFundamentalsStripHtml({ code: '0050', sector: 'ETF' }), '');
  assert.ok(fn.buildFundamentalsPkCellHtml({ code: '0050', sector: 'ETF' }).includes('ETF 不適用'));
  assert.ok(fn.buildFundamentalsPkCellHtml({ code: '2330' }).includes('N/A（待季報更新）'));
  const pkTs = fn.buildFundamentalsPkCellHtml({
    code: '2330', finPeriod: '2026 Q1–Q3 累計', epsYtd: 78.75, grossMargin: 66.79, opMargin: 59.05, netMargin: 52.4, threeRatesUp: true,
  });
  assert.ok(pkTs.includes('EPS 78.75'));
  assert.ok(pkTs.includes('三率三升'));
  assert.ok(pkTs.includes('2026 Q1–Q3 累計'));
});

// ==================== 15. v7.9 PROP-DESK COCKPIT, SMART ORDER, ROTATION, RADAR & LAB v5.2 ====================
test('v7.9 twAlignPriceToTick & calcSmartOrderLevels align all 6 Taiwan tick tiers and forbid sizing output', () => {
  // All 6 Taiwan tick tiers + boundary crossings
  assert.equal(fn.twAlignPriceToTick(9.123, 'floor'), 9.12);
  assert.equal(fn.twAlignPriceToTick(9.123, 'ceil'), 9.13);
  assert.equal(fn.twAlignPriceToTick(23.47, 'floor'), 23.45);
  assert.equal(fn.twAlignPriceToTick(23.47, 'ceil'), 23.5);
  assert.equal(fn.twAlignPriceToTick(49.99, 'ceil'), 50.0);
  assert.equal(fn.twAlignPriceToTick(65.38, 'floor'), 65.3);
  assert.equal(fn.twAlignPriceToTick(65.38, 'nearest'), 65.4);
  assert.equal(fn.twAlignPriceToTick(99.95, 'ceil'), 100.0);
  assert.equal(fn.twAlignPriceToTick(254.7, 'floor'), 254.5);
  assert.equal(fn.twAlignPriceToTick(254.7, 'ceil'), 255.0);
  assert.equal(fn.twAlignPriceToTick(499.6, 'ceil'), 500.0);
  assert.equal(fn.twAlignPriceToTick(612.7, 'floor'), 612.0);
  assert.equal(fn.twAlignPriceToTick(999.1, 'ceil'), 1000.0);
  assert.equal(fn.twAlignPriceToTick(1085 * 1.035, 'floor'), 1120); // raw 1122.975 -> tick 5.0 -> 1120
  assert.equal(fn.twAlignPriceToTick(0, 'floor'), null);
  assert.equal(fn.twAlignPriceToTick(-10, 'nearest'), null);

  const stock = { code: '2368', name: '金像電', close: 254.5, atr14: 11.2, ma10: 233.5, ma20: 229.0 };
  const lv15 = fn.calcSmartOrderLevels(stock, 1.5);
  assert.equal(lv15.chaseLimitPrice, 263.0); // 254.5 * 1.035 = 263.4075 -> floor 0.5 tick = 263.0
  assert.equal(lv15.stopLossPrice, 237.5); // 254.5 - 16.8 = 237.7 -> floor 0.5 tick = 237.5
  assert.ok(lv15.stopLossPct < 0);
  assert.equal(lv15.ma10Price, 233.5);
  assert.equal(lv15.ma20Price, 229.0);
  assert.equal(lv15.target2AtrPrice, 277.0); // 254.5 + 22.4 = 276.9 -> nearest 0.5 tick = 277.0

  const lv20 = fn.calcSmartOrderLevels(stock, 2.0);
  assert.equal(lv20.atrMult, 2.0);
  assert.equal(lv20.stopLossPrice, 232.0); // 254.5 - 22.4 = 232.1 -> floor 0.5 tick = 232.0
  assert.ok(lv20.stopLossPrice < lv15.stopLossPrice);

  // Missing ATR14 gracefully yields null (N/A) instead of 0
  const noAtr = fn.calcSmartOrderLevels({ code: '2330', name: '台積電', close: 1000, atr14: null, ma10: 980, ma20: 950 }, 1.5);
  assert.equal(noAtr.stopLossPrice, null);
  assert.equal(noAtr.target2AtrPrice, null);
  assert.equal(noAtr.chaseLimitPrice, 1035);

  // Strict prohibition: no position sizing keys or memo text
  for (const key of Object.keys(lv15)) {
    assert.equal(/lot|share|qty|size|position/i.test(key), false, `Unexpected sizing field in calcSmartOrderLevels: ${key}`);
  }
  const memo = fn.formatSmartOrderMemo({ code: '2368', name: '金像電', levels: lv15 });
  assert.ok(memo.includes('2368 金像電'));
  assert.ok(memo.includes('開盤追價上限：263.0 元'));
  assert.ok(memo.includes('1.5×ATR 動態停損價：237.5'));
  assert.ok(memo.includes('10MA 233.5 / 20MA 229.0'));
  for (const banned of ['建議買進張數', '建議張數', '買進張數', '張數']) {
    assert.equal(memo.includes(banned), false, `Forbidden sizing wording in memo: ${banned}`);
  }
});

test('v7.9 buildSmartOrderCandidates enforces strict exclusions, bear-mode 0-stock guard, and honest zero', () => {
  const labDna = fn.normalizeLabBrokerDna({
    brokers: {
      '凱基-城中': { grade: '高倒貨風險', reverse_dump_pct: 48.0, t5_samples: 80, t5_alpha_pct: -1.2 },
      '美林': { grade: '穩健分點', reverse_dump_pct: 18.0, t5_samples: 200, t5_alpha_pct: 0.9 },
    },
  });
  const base = {
    market: 'TWSE', sector: '電子零組件業', close: 200, changePct: 3.0, ma20: 180, ma10: 190,
    atr14: 10, rsRating: 90, instAvailable: true, instTotal: 1500, trust: 500, foreign: 1000,
    turnover: 12.5, isDisposal: false, isLimitUp: false, vipBuyBrokers: [{ name: '美林', role: '外資券商', net: 400 }],
  };
  const stocks = [
    { ...base, code: '2368', name: '金像電', rsRating: 92 }, // PASS
    { ...base, code: '3596', name: '智易', rsRating: 88, vipBuyBrokers: [] }, // PASS
    { ...base, code: '0050', name: '元大台灣50', sector: 'ETF', rsRating: 99 }, // Excluded: ETF
    { ...base, code: '8996', name: '高力', isDisposal: true, rsRating: 96 }, // Excluded: disposal
    { ...base, code: '6213', name: '聯茂', isLimitUp: true, rsRating: 95 }, // Excluded: limit-up
    { ...base, code: '4979', name: '華星光', vipBuyBrokers: [{ name: '凱基-台北', role: '隔日沖', net: 800 }, { name: '美林', role: '外資券商', net: 200 }] }, // Excluded: daytrade 80%
    { ...base, code: '6108', name: '競國', vipBuyBrokers: [{ name: '凱基-城中', role: '隔日沖', net: 50 }, { name: '美林', role: '外資券商', net: 300 }] }, // Excluded: Lab dump 48% >= 45%
    { ...base, code: '2330', name: '台積電', rsRating: 79 }, // Excluded: RS < 80
    { ...base, code: '3026', name: '禾伸堂', close: 170, ma20: 180 }, // Excluded: below 20MA
    { ...base, code: '5555', name: '冷門股', turnover: 0.8 }, // Excluded: turnover < 1億
    { ...base, code: '6666', name: '法人賣', instTotal: -100, trust: 0 }, // Excluded: neither instTotal nor trust > 0
  ];

  // Bull regime: returns exact clean 2 candidates sorted by RS desc
  const bullRes = fn.buildSmartOrderCandidates(stocks, {
    labScorecard: { current_regime: 'bull', current_regime_zh: '多頭' },
    labBrokerDna: labDna,
    atrMult: 2.0,
  });
  assert.equal(bullRes.bearBlocked, false);
  assert.deepEqual(bullRes.candidates.map((c) => c.code), ['2368', '3596']);
  assert.equal(bullRes.candidates[0].levels.atrMult, 2.0);

  // Bear regime: default strictly 0 candidates (bearBlocked=true), preview unlocks cleanly with warning flag
  const bearBlocked = fn.buildSmartOrderCandidates(stocks, {
    labScorecard: { current_regime: 'bear', current_regime_zh: '空頭' },
    labBrokerDna: labDna,
  });
  assert.equal(bearBlocked.isBearRegime, true);
  assert.equal(bearBlocked.bearBlocked, true);
  assert.equal(bearBlocked.qualifiedCount, 2);
  assert.equal(bearBlocked.candidates.length, 0);

  const bearPreview = fn.buildSmartOrderCandidates(stocks, {
    labScorecard: { current_regime: 'bear', current_regime_zh: '空頭' },
    labBrokerDna: labDna,
    allowBearPreview: true,
  });
  assert.equal(bearPreview.bearBlocked, false);
  assert.equal(bearPreview.bearPreviewActive, true);
  assert.deepEqual(bearPreview.candidates.map((c) => c.code), ['2368', '3596']);

  // Honest zero when no stocks meet strict criteria even in bull market
  const noneRes = fn.buildSmartOrderCandidates([{ ...base, code: '9999', rsRating: 50 }], {
    labScorecard: { current_regime: 'bull', current_regime_zh: '多頭' },
  });
  assert.equal(noneRes.bearBlocked, false);
  assert.equal(noneRes.candidates.length, 0);
});

test('v7.9 buildSectorRotation aggregates market shares, avgRS, limit-up counts, null-last inst sorting, and Top 8 cap', () => {
  const stocks = [
    { code: '2330', name: '台積電', sector: '半導體業', close: 1000, changePct: 2.0, turnover: 400, rsRating: 80, isLimitUp: false, instAvailable: true, instTotal: 5000 },
    { code: '2454', name: '聯發科', sector: '半導體業', close: 1300, changePct: 4.0, turnover: 100, rsRating: 90, isLimitUp: false, instAvailable: true, instTotal: 1000 },
    { code: '4979', name: '華星光', sector: '通信網路業', close: 200, changePct: 10.0, turnover: 200, rsRating: 96, isLimitUp: true, instAvailable: true, instTotal: 3000 },
    { code: '3026', name: '禾伸堂', sector: '電子零組件業', close: 110, changePct: -2.0, turnover: 300, rsRating: null, isLimitUp: false, instAvailable: false, instTotal: null },
    { code: '0050', name: '元大台灣50', sector: 'ETF', close: 96, changePct: 1.0, turnover: 999, rsRating: null, isLimitUp: false, instAvailable: true, instTotal: 99999 }, // excluded ETF
  ];
  for (let i = 1; i <= 7; i++) {
    stocks.push({ code: `900${i}`, name: `測試${i}`, sector: `產業${i}`, close: 50, changePct: 0.1 * i, turnover: 1, rsRating: 40 + i, isLimitUp: false, instAvailable: true, instTotal: 10 * i });
  }

  const byShare = fn.buildSectorRotation(stocks, 'turnoverShare', 8);
  assert.equal(byShare.sectors.length, 8); // Top 8 cap enforced
  assert.equal(byShare.allSectorsCount, 10);
  assert.equal(byShare.sectors[0].sector, '半導體業');
  assert.equal(byShare.sectors[0].turnover, 500);
  assert.equal(byShare.sectors[0].avgChangePct, 3.0);
  assert.equal(byShare.sectors[0].avgRs, 85.0);
  assert.equal(byShare.sectors[0].instTotal, 6000);
  assert.equal(byShare.sectors[0].topLeader.code, '2330');

  const byPct = fn.buildSectorRotation(stocks, 'avgChangePct', 8);
  assert.equal(byPct.sectors[0].sector, '通信網路業');
  assert.equal(byPct.sectors[0].limitUpCount, 1);

  const byRs = fn.buildSectorRotation(stocks, 'avgRs', 12);
  assert.equal(byRs.sectors[0].sector, '通信網路業');
  assert.equal(byRs.sectors[byRs.sectors.length - 1].sector, '電子零組件業'); // null avgRs placed last

  const byInst = fn.buildSectorRotation(stocks, 'instTotal', 12);
  assert.equal(byInst.sectors[0].sector, '半導體業');
  assert.equal(byInst.sectors[byInst.sectors.length - 1].sector, '電子零組件業'); // null instTotal placed last
});

test('v7.9 buildPortfolioRiskRadar flags all 4 risk categories and >=50% industry concentration warnings', () => {
  const labDna = fn.normalizeLabBrokerDna({
    brokers: { '凱基-城中': { grade: '高倒貨風險', reverse_dump_pct: 52.0, t5_samples: 60 } },
  });
  const stocks = [
    {
      code: '3026', name: '禾伸堂', sector: '電子零組件業', close: 100, changePct: -4.0,
      ma5: 108, aboveMa5: false, ma20: 112,
      vipBuyBrokers: [{ name: '凱基-城中', role: '隔日沖', net: 300 }],
      sblAvailable: true, sblChg: 420,
      isDisposal: true, newsCount: 2,
    },
    {
      code: '2368', name: '金像電', sector: '電子零組件業', close: 250, changePct: 2.5,
      ma5: 235, aboveMa5: true, ma20: 225,
      vipBuyBrokers: [{ name: '美林', role: '外資券商', net: 400 }],
      sblAvailable: false, sblChg: 900, // unavailable must NOT trigger sbl_short
      isDisposal: false, newsCount: 0,
    },
    {
      code: '2330', name: '台積電', sector: '半導體業', close: 1000, changePct: 1.0,
      ma5: 990, aboveMa5: true, ma20: 960,
      vipBuyBrokers: [], sblAvailable: true, sblChg: 100,
      isDisposal: false, newsCount: 0,
    },
  ];
  const radar = fn.buildPortfolioRiskRadar(
    stocks,
    ['3026', '2330'],
    [
      { id: 'h1', code: '3026', cost: 110, shares: 1000 }, // 100k 電子零組件業
      { id: 'h2', code: '2368', cost: 200, shares: 1000 }, // 250k 電子零組件業
    ],
    labDna
  );
  assert.equal(radar.scannedCount, 3); // deduped union: 3026, 2330, 2368
  assert.equal(radar.alertItems.length, 1);
  assert.equal(radar.alertItems[0].code, '3026');
  assert.deepEqual(
    Array.from(radar.alertItems[0].categories).sort(),
    ['daytrade_dump', 'event_risk', 'sbl_short', 'tech_weak']
  );
  assert.equal(radar.categoryCounts.tech_weak, 1);
  assert.equal(radar.categoryCounts.daytrade_dump, 1);
  assert.equal(radar.categoryCounts.sbl_short, 1);
  assert.equal(radar.categoryCounts.event_risk, 1);
  assert.equal(radar.cleanCount, 2);
  assert.equal(radar.concentration.evaluated, true);
  assert.equal(radar.concentration.hasWarning, true);
  assert.equal(radar.concentration.topSector.sector, '電子零組件業');
  assert.equal(radar.concentration.topSector.countPct, 100);
  assert.equal(radar.concentration.topSector.valuePct, 100);

  // Single holding should NOT trigger concentration evaluation
  const single = fn.buildPortfolioRiskRadar(stocks, [], [{ id: 'h1', code: '2330', cost: 900, shares: 1000 }], null);
  assert.equal(single.concentration.evaluated, false);
  assert.equal(single.concentration.hasWarning, false);
});

test('v7.9 buildJournalSnapshotText & mergeJournalMemoWithSnapshot stay backward-compatible with legacy journal', () => {
  const snapFull = fn.buildJournalSnapshotText({
    code: '2368',
    stock: { code: '2368', name: '金像電', close: 254.5, changePct: 7.38, rsRating: 88, instAvailable: true, instTotal: 5690, foreign: 3920, trust: 1450 },
    mood: { score: 68, label: '🔥 多頭強勢' },
    labScorecard: { current_regime: 'bear', current_regime_zh: '空頭' },
    tradeDate: '2026-12-24',
  });
  assert.ok(snapFull.includes('[盤勢快照 2026-12-24]'));
  assert.ok(snapFull.includes('大盤情緒68分(多頭強勢)'));
  assert.ok(snapFull.includes('實驗室盤勢:空頭'));
  assert.ok(snapFull.includes('2368 金像電 收254.5(+7.4%)'));
  assert.ok(snapFull.includes('RS 88'));
  assert.ok(snapFull.includes('三大法人 +5,690張(外+3,920/投+1,450)'));

  // Graceful fallback when Lab is unavailable, inst unavailable, or stock missing
  const snapMin = fn.buildJournalSnapshotText({
    code: '9999',
    stock: null,
    mood: { score: 50, label: '震盪分化' },
    labScorecard: null,
    tradeDate: '2026-12-24',
  });
  assert.equal(snapMin.includes('實驗室盤勢'), false);
  assert.ok(snapMin.includes('9999（尚無盤後報價）'));

  // Re-clicking snapshot replaces old snapshot cleanly while preserving user memo
  const first = fn.mergeJournalMemoWithSnapshot('突破買進', snapFull);
  assert.ok(first.startsWith('突破買進｜[盤勢快照 2026-12-24]'));
  const second = fn.mergeJournalMemoWithSnapshot(first, snapMin);
  assert.equal(second, `突破買進｜${snapMin}`);

  // Legacy tw_v45_journal entries without snapshots round-trip untouched
  const legacyJournal = [{ id: 'old1', date: '2026-11-01', code: '2330', entry: 950, exit: 1000, lots: 1, memo: '舊筆記' }];
  const parsed = fn.parseFullBackupPayload({ version: '7.6', data: { tw_v45_journal: legacyJournal } });
  assert.equal(parsed.ok, true);
  assert.equal(parsed.data.tw_v45_journal[0].memo, '舊筆記');
});

test('v7.9 Lab v5.2 (18 strategies, span_years 5.8, days_count 1413) dynamic parsing and rs_trust_combo/rs_chip_clean mapping', () => {
  const mkStrat = (name, fit = 'avoid') => ({
    name, group: '多因子波段', tag: '多因子共振', current_regime_fit: fit, uses_post_close_data: true,
    best_verified: { stat_grade: 'noise', cagr: -5.0, mdd: -30.0, sharpe: -0.15, oos_cagr: -3.0, suggested_max_pos_wan: 800, slippage_2x_positive: false },
  });
  const strategies = {
    main_first_limit: mkStrat('底部放量首根漲停'),
    rs_leader_breakout: mkStrat('RS 90+ 領漲創高', 'neutral'),
    rs_trust_combo: mkStrat('RS 85+ 投信連買共振'),
    rs_chip_clean: mkStrat('RS 85+ 乾淨籌碼動能'),
    chip_squeeze_turn: mkStrat('籌碼集中轉強', 'favorable'),
  };
  for (let i = 1; i <= 13; i++) strategies[`s_${i}`] = mkStrat(`策略${i}`);

  const sc = fn.normalizeLabScorecard({
    schema_version: '5.2',
    engine_version: '5.2',
    days_count: 1413,
    span_years: 5.8,
    strategy_count: 18,
    date_range: ['2021-03-09', '2026-12-24'],
    current_regime: 'bear',
    current_regime_zh: '空頭',
    benchmark_total_pct: 87.26,
    strategies,
  });
  assert.ok(sc);
  assert.equal(sc.schema_version, '5.2');
  assert.equal(sc.span_years, 5.8);
  assert.equal(sc.days_count, 1413);
  assert.equal(sc.strategy_count, 18);
  assert.equal(sc.benchmark_total_pct, 87.26);

  const radar = fn.buildLabRegimeRadar(sc);
  assert.equal(radar.spanYears, 5.8);
  assert.equal(radar.daysCount, 1413);
  assert.equal(radar.strategyCount, 18);
  assert.equal(radar.favorableCount, 1);
  assert.equal(radar.neutralList.length, 1);

  assert.equal(fn.resolveLabStrategyForFilter({ chip: ['trust_streak'], ma5: [], minRs: '85' }, 'custom', sc).key, 'rs_trust_combo');
  assert.equal(fn.resolveLabStrategyForFilter({ chip: ['vip_pure'], ma5: ['rs_leader'] }, 'custom', sc).key, 'rs_chip_clean');
  assert.equal(fn.resolveLabStrategyForFilter({ chip: [], ma5: [], minRs: '90' }, 'custom', sc).key, 'rs_leader_breakout');
  assert.equal(fn.resolveLabStrategyForFilter({ chip: ['vip_pure'], ma5: ['rs_leader'] }, 'custom', null), null);
});

// ==================== 16. v7.9.1 DIVIDEND OUTLIER GUARD & FLEXIBLE PAR BADGE ====================
test('v7.9.1 filterStockDivRows excludes >20% outlier yields by default and restores them when toggled off', () => {
  const sample = [
    { code: '5314', name: '世紀*', sector: '數位雲端', close: 100, yield: 165.98, pe: 12, pb: 5, revYoy: 30, turnover: 500 },
    { code: '2412', name: '中華電', sector: '通信網路業', close: 120, yield: 4.1, pe: 24, pb: 2.5, revYoy: 2, turnover: 800 },
    { code: '2886', name: '兆豐金', sector: '金融保險業', close: 40, yield: 20.0, pe: 13, pb: 1.4, revYoy: 5, turnover: 900 },
    { code: '9999', name: '特例股', sector: '營建業', close: 50, yield: 20.01, pe: 8, pb: 1.0, revYoy: 10, turnover: 300 },
    { code: '0050', name: '元大台灣50', sector: 'ETF', close: 190, yield: 3.0, pe: 0, pb: 0, revYoy: 0, turnover: 5000 },
  ];
  const isEtfStub = (s) => String(s.code).startsWith('00');

  // Default: excludeOutlier omitted (defaults to true) -> filters out >20% (5314 & 9999), keeps exact 20.0%
  const defRes = fn.filterStockDivRows(sample, { isEtfFn: isEtfStub });
  assert.deepEqual(defRes.rows.map((s) => s.code), ['2412', '2886']);
  assert.equal(defRes.excludedOutlierCount, 2);

  // Toggled off: shows full ordinary-stock list including outliers
  const allRes = fn.filterStockDivRows(sample, { excludeOutlier: false, isEtfFn: isEtfStub });
  assert.deepEqual(allRes.rows.map((s) => s.code), ['5314', '2412', '2886', '9999']);
  assert.equal(allRes.excludedOutlierCount, 0);
});

test('v7.9.1 calcStockDivProjection refuses exponential compounding when yield > 25% across all modes', () => {
  const extreme = { code: '5314', name: '世紀*', close: 100, yield: 165.98 };
  const boundary = { code: '2000', name: '邊界股', close: 100, yield: 25.0 };

  // Invest mode (50萬)
  const invExt = fn.calcStockDivProjection(extreme, { mode: 'invest', capWan: 50 });
  assert.equal(invExt.extremeNoCalc, true);
  assert.equal(invExt.colA, '5.00 張');
  assert.equal(invExt.colB, '異常不試算');
  assert.equal(invExt.colC, '異常不試算');
  assert.equal(invExt.colDrip, '異常不試算');

  // Odd-lot DCA mode
  const oddExt = fn.calcStockDivProjection(extreme, { mode: 'odd', oddBudget: 5000, oddMinFee: 1 });
  assert.equal(oddExt.extremeNoCalc, true);
  assert.equal(oddExt.colC, '異常不試算');
  assert.equal(oddExt.colDrip, '異常不試算');

  // Target monthly income mode
  const tgtExt = fn.calcStockDivProjection(extreme, { mode: 'target', targetMo: 10000 });
  assert.equal(tgtExt.extremeNoCalc, true);
  assert.equal(tgtExt.colA, '異常不試算');
  assert.equal(tgtExt.colB, '異常不試算');
  assert.equal(tgtExt.colC, '異常不試算');
  assert.equal(tgtExt.colDrip, '異常不試算');

  // Exact 25.0% boundary still computes normally
  const invOk = fn.calcStockDivProjection(boundary, { mode: 'invest', capWan: 50 });
  assert.equal(invOk.extremeNoCalc, false);
  assert.equal(invOk.colB, '$125,000');
  assert.equal(invOk.colDrip.endsWith(' 萬'), true);
});

test('v7.9.1 getStockDivWarningBadges tags flexible par (*) and outlier yield (>20%) stocks', () => {
  assert.deepEqual(
    Array.from(fn.getStockDivWarningBadges({ code: '5314', name: '世紀*', yield: 165.98 }), (b) => b.text),
    ['⚠ 彈性面額', '⚠ 異常高息']
  );
  assert.deepEqual(
    Array.from(fn.getStockDivWarningBadges({ code: '6600', name: '星創*', yield: 3.5 }), (b) => b.text),
    ['⚠ 彈性面額']
  );
  assert.deepEqual(
    Array.from(fn.getStockDivWarningBadges({ code: '9999', name: '一次配息', yield: 22.4 }), (b) => b.text),
    ['⚠ 異常高息']
  );
  assert.equal(
    fn.getStockDivWarningBadges({ code: '2886', name: '兆豐金', yield: 5.2 }).length,
    0
  );
});

// ==================== 17. v7.10 THREE-SITE ECOSYSTEM, DEEP LINKS & PULSE API ====================
test('v7.10 parseDeepLinkParams & resolveDeepLinkAction validate whitelist codes/sectors and block XSS', () => {
  // Valid alphanumeric codes (4-6 chars, normalized uppercase)
  assert.deepEqual(
    { ...fn.parseDeepLinkParams('?code=2330') },
    { code: '2330', sector: null }
  );
  assert.deepEqual(
    { ...fn.parseDeepLinkParams('?code=%2000679b%20') },
    { code: '00679B', sector: null }
  );

  // Invalid lengths, symbols, prototype keys, and XSS payloads rejected
  for (const bad of ['?code=23', '?code=1234567', '?code=23-30', '?code=__proto__', '?code=%3Cscript%3Ealert(1)%3C/script%3E']) {
    assert.equal(fn.parseDeepLinkParams(bad).code, null, `Expected rejected code for ${bad}`);
  }
  for (const badSec of ['?sector=', '?sector=%3Cimg%20src=x%20onerror=alert(1)%3E', '?sector=a%22b', `?sector=${'x'.repeat(41)}`]) {
    assert.equal(fn.parseDeepLinkParams(badSec).sector, null, `Expected rejected sector for ${badSec}`);
  }

  // Resolution against actual stock list whitelist
  const stocks = [
    { code: '2330', name: '台積電', sector: '半導體業' },
    { code: '2368', name: '金像電', sector: '電子零組件業' },
    { code: '0050', name: '元大台灣50', sector: 'ETF' },
    { code: '00679B', name: '元大美債20年', sector: 'ETF' },
  ];

  const rCode = fn.resolveDeepLinkAction('?code=00679b', stocks);
  assert.equal(rCode.matchedCode, '00679B');
  assert.equal(rCode.matchedSector, null);

  const rMissing = fn.resolveDeepLinkAction('?code=9999&sector=不存在產業', stocks);
  assert.equal(rMissing.matchedCode, null);
  assert.equal(rMissing.matchedSector, null);

  const rSec = fn.resolveDeepLinkAction(`?sector=${encodeURIComponent('電子零組件業')}`, stocks);
  assert.equal(rSec.matchedSector, '電子零組件業');
  assert.equal(rSec.recommendedScope, 'stocks');

  const rEtfSec = fn.resolveDeepLinkAction('?sector=ETF', stocks);
  assert.equal(rEtfSec.matchedSector, 'ETF');
  assert.equal(rEtfSec.recommendedScope, 'etf');

  const rXss = fn.resolveDeepLinkAction('?sector=%3Cscript%3Ealert(1)%3C/script%3E', stocks);
  assert.equal(rXss.matchedSector, null);
});

test('v7.10 normalizePulseApi & buildPulseSummaryHtml handle bear_override, Top 3 fallback, XSS escaping, and silent degradation', () => {
  // Silent graceful degradation for malformed payloads
  for (const bad of [null, undefined, '', 42, [], {}, { stage: 'main_rally' }, { temperature: 'abc', temp_ema3: null }]) {
    assert.equal(fn.normalizePulseApi(bad), null);
  }
  assert.equal(fn.buildPulseSummaryHtml(null), '');
  assert.equal(fn.buildPulseSummaryHtml(undefined), '');

  const raw = {
    schema_version: '1.1',
    trade_date: '2026-12-24',
    temperature: 65.7,
    temp_ema3: 64.7,
    stage: 'main_rally',
    stage_label: '🔥 主升',
    bear_override: true,
    action_advice: '大盤空頭反彈，短打控倉。<script>alert(1)</script>',
    sentiment: { lock_rate: 69.7, prev_lu_close_ret: 2.06, lu: 46, ld: 6 },
    breadth: { pct_ma20: 48.4, div_alert: false, dt_ratio: 33.8 },
    mainline: { mode: 'dual', label: '雙軌輪動', top3_share_pct: 45.0, top3_sectors: [{ name: '電子零組件業', share_pct: 21.1 }] },
    top3_focus_sectors: [
      { name: '通信網路業', quad: 'leading', avg_pct: 0.69, lu_cnt: 5, chip_tag: 'resonance', chip_tag_label: '🟢 籌碼共振' },
      { name: '數位雲端', quad: 'leading', avg_pct: 0.57, lu_cnt: 5, chip_tag: 'neutral', chip_tag_label: '一般' },
      { name: '電子<b>零組件</b>', quad: 'improving', avg_pct: 0.86, lu_cnt: 3, chip_tag: 'resonance', chip_tag_label: '🟢 籌碼共振' },
    ],
    vip: {
      dt_dump_alert: false,
      dt_overnight_yi: 426.38,
      dump_watchlist_top5: [
        { code: '2317', name: '鴻海', dt_net_yi: 17.19, dt_pure_net_yi: 15.91, risk_tag: 'pure_dt' },
        { code: '2317', name: '重複鴻海', dt_net_yi: 1.0, risk_tag: 'dup' },
        { code: '__proto__', name: '惡意鍵', dt_net_yi: 99 },
        { code: '<xss>', name: '惡意碼', dt_net_yi: 99 },
        { code: '2330', name: '台積電', dt_net_yi: 56.35, dt_pure_net_yi: -3.73, risk_tag: 'dt_heavy' },
      ],
    },
  };

  const pulse = fn.normalizePulseApi(raw);
  assert.ok(pulse);
  assert.equal(pulse.temp_ema3, 64.7);
  assert.equal(pulse.temperature, 65.7);
  assert.equal(pulse.bear_override, true);
  assert.equal(pulse.sentiment.lock_rate, 69.7);
  assert.equal(pulse.sentiment.prev_lu_close_ret, 2.06);
  // Deduplicated and invalid codes stripped
  assert.deepEqual(Array.from(pulse.vip.dump_watchlist_top5, (x) => x.code), ['2317', '2330']);
  assert.equal(fn.lookupPulseDumpRisk('__proto__', pulse), null);
  assert.equal(fn.lookupPulseDumpRisk('2317', pulse).dt_net_yi, 17.19);

  const html = fn.buildPulseSummaryHtml(pulse, { sectorAttr: 'data-brief-sector' });
  assert.ok(html.includes('🌡️ 動能水溫'));
  assert.ok(html.includes('EMA3 64.7'));
  assert.ok(html.includes('今日 65.7'));
  assert.ok(html.includes('🔥 主升'));
  assert.ok(html.includes('⚠ 空頭反彈'));
  assert.ok(html.includes('鎖板率 <strong>69.7%</strong>'));
  assert.ok(html.includes('+2.06%'));
  assert.ok(html.includes('data-brief-sector="通信網路業"'));
  assert.ok(html.includes(`href="${fn.PULSE_SITE_URL}"`));
  assert.ok(html.includes('target="_blank" rel="noopener noreferrer"'));
  assert.equal(html.includes('<script>'), false);
  assert.ok(html.includes('&lt;script&gt;'));
  assert.equal(html.includes('<b>零組件</b>'), false);
  assert.ok(html.includes('&lt;b&gt;零組件&lt;/b&gt;'));

  // bear_override === false omits 空頭反彈 warning & empty top3_focus_sectors falls back to mainline.top3_sectors
  const bullPulse = fn.normalizePulseApi({
    temperature: 72.0,
    temp_ema3: 68.5,
    stage: 'main_rally',
    bear_override: false,
    mainline: { top3_sectors: [{ name: '半導體業', share_pct: 32.5 }] },
  });
  const bullHtml = fn.buildPulseSummaryHtml(bullPulse);
  assert.equal(bullHtml.includes('空頭反彈'), false);
  assert.ok(bullHtml.includes('data-cockpit-sector="半導體業"'));
  assert.ok(bullHtml.includes('32.5%'));
  assert.ok(bullHtml.includes('N/A'));
});

test('v7.10 buildPortfolioRiskRadar flags dump_watchlist_top5 matches with 💣 明日隔日沖倒貨高危 even without other risks', () => {
  const pulse = fn.normalizePulseApi({
    temperature: 65.7,
    temp_ema3: 64.7,
    stage: 'main_rally',
    bear_override: true,
    vip: {
      dump_watchlist_top5: [
        { code: '2317', name: '鴻海', dt_net_yi: 17.19, risk_tag: 'pure_dt' },
        { code: '6669', name: '緯穎', dt_net_yi: 56.26, risk_tag: 'dt_heavy' },
      ],
    },
  });
  const stocks = [
    // Completely clean stock technically & VIP-wise, only flagged by tw-macro-pulse dump watchlist
    { code: '2317', name: '鴻海', sector: '其他電子業', close: 210, changePct: 2.0, ma5: 205, aboveMa5: true, ma20: 198, sblAvailable: true, sblChg: 0, vipBuyBrokers: [], isDisposal: false, newsCount: 0 },
    { code: '6669', name: '緯穎', sector: '電腦及週邊設備業', close: 2300, changePct: 1.5, ma5: 2250, aboveMa5: true, ma20: 2180, sblAvailable: true, sblChg: 0, vipBuyBrokers: [], isDisposal: false, newsCount: 0 },
    { code: '2330', name: '台積電', sector: '半導體業', close: 1085, changePct: 1.0, ma5: 1060, aboveMa5: true, ma20: 1050, sblAvailable: true, sblChg: 0, vipBuyBrokers: [], isDisposal: false, newsCount: 0 },
  ];

  // With pulseData: flags both 2317 (watchlist) and 6669 (holding) with high priority
  const radar = fn.buildPortfolioRiskRadar(
    stocks,
    ['2317', '2330'],
    [{ id: 'h1', code: '6669', cost: 2200, shares: 1000 }],
    null,
    pulse
  );
  assert.equal(radar.pulseDumpHitCount, 2);
  assert.equal(radar.alertItems.length, 2);
  assert.equal(radar.categoryCounts.daytrade_dump, 2);
  assert.equal(radar.cleanCount, 1);
  for (const item of radar.alertItems) {
    assert.equal(item.hasPulseDumpRisk, true);
    const dumpRisk = item.risks.find((r) => r.kind === 'pulse_dump_watchlist');
    assert.ok(dumpRisk, `Expected pulse_dump_watchlist risk on ${item.code}`);
    assert.equal(dumpRisk.category, 'daytrade_dump');
    assert.ok(dumpRisk.label.includes('💣 明日隔日沖倒貨高危'));
  }

  // Without pulseData (silent degradation): zero false positives
  const radarNoPulse = fn.buildPortfolioRiskRadar(
    stocks,
    ['2317', '2330'],
    [{ id: 'h1', code: '6669', cost: 2200, shares: 1000 }],
    null,
    null
  );
  assert.equal(radarNoPulse.pulseDumpHitCount, 0);
  assert.equal(radarNoPulse.alertItems.length, 0);
});

test('v7.10 ecosystem switcher micro-bar, read-only Pulse API contract, zero GitHub admin links, and zero new localStorage keys', () => {
  // #ecoSwitcherBar exists inside <header> and directly before main nav
  const ecoMatch = HTML.match(/<header[\s\S]*?(<div id="ecoSwitcherBar"[\s\S]*?<\/div>\s*<\/div>)[\s\S]*?<nav class="hidden md:flex/);
  assert.ok(ecoMatch, 'Expected #ecoSwitcherBar directly inside <header> above main nav');
  const ecoHtml = ecoMatch[1];
  assert.ok(ecoHtml.includes('aria-current="page"'), 'Expected current-page marker in ecosystem bar');
  assert.ok(ecoHtml.includes('📡 盤後選股'), 'Expected 盤後選股 label in ecosystem bar');
  assert.ok(/href="https:\/\/traderdreamk\.github\.io\/tw-backtest-lab\/"[^>]*target="_blank"[^>]*rel="noopener noreferrer"/.test(ecoHtml), 'Missing safe link to tw-backtest-lab');
  assert.ok(/href="https:\/\/traderdreamk\.github\.io\/tw-macro-pulse\/"[^>]*target="_blank"[^>]*rel="noopener noreferrer"/.test(ecoHtml), 'Missing safe link to tw-macro-pulse');
  assert.ok(ecoHtml.includes('🧪 回測實驗室'), 'Expected 回測實驗室 label in ecosystem bar');
  assert.ok(ecoHtml.includes('🌡️ 動能水溫與輪動'), 'Expected 動能水溫與輪動 label in ecosystem bar');

  // Read-only Pulse API URL wired with Promise.allSettled + AbortController timeout
  assert.equal(fn.PULSE_API_URL, 'https://raw.githubusercontent.com/traderdreamk/tw-macro-pulse/main/data/api/market_pulse_api.json');
  assert.ok(SCRIPT_SRC.includes('fetchJsonWithTimeout(PULSE_API_URL, LAB_FETCH_TIMEOUT_MS)'), 'Expected PULSE_API_URL fetched via fetchJsonWithTimeout');
  assert.ok(SCRIPT_SRC.includes('applyUrlDeepLink();'), 'Expected applyUrlDeepLink() invoked on startup');

  // ZERO visible <a href> links pointing to github.com or GitHub Actions/backend pages
  assert.equal(/<a\b[^>]*href=["']https?:\/\/(?:www\.)?github\.com/i.test(HTML), false, 'Forbidden github.com <a> link found in index.html');

  // Strictly no new localStorage keys beyond the protected 12 + tw_v75_alerts
  const allowedKeys = new Set([
    'tw_v25_watchlist', 'tw_v25_notes', 'tw_v25_theme',
    'tw_v30_vip_threshold', 'tw_v36_etf_combo', 'tw_v37_holdings',
    'tw_v45_custom_presets', 'tw_v45_journal', 'tw_v45_risk_cap',
    'tw_v45_risk_pct', 'tw_v55_custom_groups', 'tw_v65_paper',
    'tw_v75_alerts',
  ]);
  const lsMatches = [...SCRIPT_SRC.matchAll(/(?:safeWriteStorage|safeReadStorageJson|safeReadStorageRaw|localStorage\.(?:getItem|setItem))\(\s*['"]([^'"]+)['"]/g)];
  const unknownKeys = [...new Set(lsMatches.map((m) => m[1]).filter((k) => !allowedKeys.has(k)))];
  assert.deepEqual(unknownKeys, [], `Unexpected new localStorage keys detected: ${unknownKeys.join(', ')}`);
});

// ==================== v7.11 / v7.12 FOUR-SITE ECOSYSTEM & FUNDAMENTAL LAB TESTS ====================
test('v7.11/v8.2.1 ecoSwitcherBar upgrades to 5-site ecosystem bar, title/footer bumped to v8.2.1, and FUND_API_URL wired safely', () => {
  assert.ok(/<title>[^<]*v8\.2\.1[^<]*四站生態鏈[^<]*<\/title>/.test(HTML), 'Expected v8.2.1 四站生態鏈 in <title>');
  assert.ok(/<h1[^>]*>台股智選 v8\.2\.1<\/h1>/.test(HTML), 'Expected 台股智選 v8.2.1 in <h1>');
  const footerMatch = HTML.match(/<footer[\s\S]*?<\/footer>/);
  assert.ok(footerMatch && footerMatch[0].includes('v8.2.1') && footerMatch[0].includes('唯讀四站生態鏈') && footerMatch[0].includes('tw-fundamental-lab'), 'Expected v8.2.1 footer');

  const ecoMatch = HTML.match(/<header[\s\S]*?(<div id="ecoSwitcherBar"[\s\S]*?<\/div>\s*<\/div>)[\s\S]*?<nav class="hidden md:flex/);
  assert.ok(ecoMatch, 'Expected #ecoSwitcherBar directly inside <header>');
  const ecoHtml = ecoMatch[1];
  assert.ok(/href="https:\/\/traderdreamk\.github\.io\/tw-fundamental-lab\/"[^>]*target="_blank"[^>]*rel="noopener noreferrer"/.test(ecoHtml), 'Missing safe link to tw-fundamental-lab');
  assert.ok(ecoHtml.includes('📊 白話基本面'), 'Expected 📊 白話基本面 button label');
  assert.ok(ecoHtml.includes('台股五站生態鏈 · 免費公開資料'), 'Expected 5-site caption');

  assert.equal(fn.FUND_API_URL, 'https://raw.githubusercontent.com/traderdreamk/tw-fundamental-lab/main/data/api/fundamental_api.json');
  assert.equal(fn.FUND_SITE_URL, 'https://traderdreamk.github.io/tw-fundamental-lab/');
  assert.ok(SCRIPT_SRC.includes('fetchJsonWithTimeout(FUND_API_URL, LAB_FETCH_TIMEOUT_MS)'), 'Expected FUND_API_URL fetched via fetchJsonWithTimeout');
  assert.equal(/\bonclick\s*=/i.test(HTML), false, 'Forbidden inline onclick= attribute found');
});

test('v7.11 decodeFundamentalEntry decodes v2.0 5-field bitmask and stays backward-compatible with 4-field entries', () => {
  // Invalid inputs
  assert.equal(fn.decodeFundamentalEntry(null), null);
  assert.equal(fn.decodeFundamentalEntry([10, 50, 0]), null);
  assert.equal(fn.decodeFundamentalEntry(['bad', 50, 0, 10]), null);

  // 4-field legacy entry: verdict 1 (真業績), ruler 0 (PE), vp 35, rm 0 (no red flags), ry 28, default fl=0
  const v1 = fn.decodeFundamentalEntry([10, 35, 0, 28]);
  assert.ok(v1);
  assert.equal(v1.verdict, 1);
  assert.equal(v1.verdictLabel, '🔥真業績');
  assert.equal(v1.ruler, 'PE');
  assert.equal(v1.vp, 35);
  assert.equal(v1.rm, 0);
  assert.deepEqual(Array.from(v1.redFlags), []);
  assert.equal(v1.ry, 28);
  assert.equal(v1.fl, 0);
  assert.equal(v1.hasDanger, false);

  // 5-field v2.0 entry: verdict 5 (空氣局), ruler 2 (PSR), vp 110->clamped 100, rm 1|4|16=21, ry -15,
  // fl = db(3=塞貨) | cb(4) | spo(8) | seps(3<<4=48 自結雷) | seas(1<<6=64 超季節) = 127
  const v2 = fn.decodeFundamentalEntry([52, 110, 21, -15, 127]);
  assert.ok(v2);
  assert.equal(v2.verdict, 5);
  assert.equal(v2.verdictLabel, '💨空氣局');
  assert.equal(v2.ruler, 'PSR');
  assert.equal(v2.vp, 100);
  assert.deepEqual(Array.from(v2.redFlags), ['現金流', '高設質', '財務壓力']);
  assert.equal(v2.ry, -15);
  assert.equal(v2.db, 3);
  assert.equal(v2.dbLabel, '🚨塞貨');
  assert.equal(v2.hasCb, true);
  assert.equal(v2.hasSpo, true);
  assert.equal(v2.seps, 3);
  assert.equal(v2.sepsLabel, '🚨自結雷');
  assert.equal(v2.seas, 1);
  assert.equal(v2.seasLabel, '⚡超季節');
  assert.equal(v2.hasDanger, true);

  // Positive flags: db=1 (真接單), seps=1 (自結優), seas=2 (旺季不旺), PB ruler (vm=21)
  const pos = fn.decodeFundamentalEntry([21, null, 10, null, 1 | 16 | 128]);
  assert.equal(pos.verdictLabel, '🌱轉機');
  assert.equal(pos.ruler, 'PB');
  assert.equal(pos.vp, null);
  assert.equal(pos.ry, null);
  assert.deepEqual(Array.from(pos.redFlags), ['本業純度', '內部人賣股']);
  assert.equal(pos.dbLabel, '📦真接單');
  assert.equal(pos.sepsLabel, '🚀自結優');
  assert.equal(pos.seasLabel, '📉旺季不旺');
  assert.equal(pos.hasCb, false);
  assert.equal(pos.hasSpo, false);
});

test('v7.11 normalizeFundamentalApi validates schema, strips invalid/malicious keys, and returns null when empty', () => {
  assert.equal(fn.normalizeFundamentalApi(null), null);
  assert.equal(fn.normalizeFundamentalApi({ s: {} }), null);
  assert.equal(fn.normalizeFundamentalApi({ s: { '__proto__': [10, 50, 0, 10], '<xss>': [10, 50, 0, 10], '2330': [1, 2] } }), null);

  const norm = fn.normalizeFundamentalApi({
    schema_version: '2.0',
    trade_date: '2026-12-26',
    s: {
      '2330': [10, 42, 0, 34, 1 | 16],
      '8996': [52, 92, 5, -8, 3 | 4],
      '__proto__': [10, 50, 0, 10, 0],
      'constructor': [10, 50, 0, 10, 0],
      '<img src=x>': [10, 50, 0, 10, 0],
    },
  });
  assert.ok(norm);
  assert.equal(norm.schema_version, '2.0');
  assert.equal(norm.trade_date, '2026-12-26');
  assert.deepEqual(Object.keys(norm.s).sort(), ['2330', '8996']);
  assert.equal(norm.s['__proto__'], undefined);
  assert.equal(norm.s['2330'].length, 5);
});

test('v7.11 buildFundamentalMicroBadgeHtml renders compact emoji badges by priority and skips ETFs/neutral', () => {
  const fundData = fn.normalizeFundamentalApi({
    s: {
      '2330': [10, 40, 0, 30, 1],        // 真業績無雷 -> 🔥
      '2317': [10, 55, 2, 12, 0],        // 真業績有紅燈 -> 🔥⚠️
      '8996': [52, 95, 0, -5, 0],        // 空氣局無雷 -> 💨
      '6669': [52, 90, 1, -10, 8],       // 空氣局有雷/現增 -> 💨雷
      '2412': [30, 50, 0, 3, 0],         // 穩健無雷 -> ''
      '2881': [30, 60, 4, 2, 0],         // 穩健有紅燈 -> ⚠️
    },
  });
  assert.equal(fn.buildFundamentalMicroBadgeHtml('2330', fundData, true), '');
  assert.equal(fn.buildFundamentalMicroBadgeHtml('9999', fundData, false), '');

  const b2330 = fn.buildFundamentalMicroBadgeHtml('2330', fundData, false);
  assert.ok(b2330.includes('>🔥<'));
  assert.ok(b2330.includes('🔥真業績'));
  assert.ok(b2330.includes('PE P40'));
  assert.ok(b2330.includes('月營收YoY +30%'));
  assert.ok(b2330.includes('無紅燈'));

  assert.ok(fn.buildFundamentalMicroBadgeHtml('2317', fundData, false).includes('>🔥⚠️<'));
  assert.ok(fn.buildFundamentalMicroBadgeHtml('8996', fundData, false).includes('>💨<'));
  assert.ok(fn.buildFundamentalMicroBadgeHtml('6669', fundData, false).includes('>💨雷<'));
  assert.equal(fn.buildFundamentalMicroBadgeHtml('2412', fundData, false), '');
  assert.ok(fn.buildFundamentalMicroBadgeHtml('2881', fundData, false).includes('>⚠️<'));
});

test('v7.11 buildFundamentalDetailStripHtml renders concise pills and safe deep-link URL', () => {
  const fundData = fn.normalizeFundamentalApi({
    s: {
      '2330': [10, 42, 0, 34, 1 | 16 | 64],
      '8996': [52, 91, 5, -12, 3 | 4 | 8 | 48],
    },
  });
  assert.equal(fn.buildFundamentalDetailStripHtml('9999', fundData), '');

  const h2330 = fn.buildFundamentalDetailStripHtml('2330', fundData);
  assert.ok(h2330.includes('📊 基本面 30 秒速覽'));
  assert.ok(h2330.includes('🔥真業績'));
  assert.ok(h2330.includes('PE 位階 P42'));
  assert.ok(h2330.includes('✅無紅燈'));
  assert.ok(h2330.includes('📦真接單'));
  assert.ok(h2330.includes('🚀自結優'));
  assert.ok(h2330.includes('⚡超季節'));
  assert.ok(h2330.includes(`href="${fn.FUND_SITE_URL}?code=2330"`));
  assert.ok(h2330.includes('target="_blank" rel="noopener noreferrer"'));
  assert.ok(h2330.includes('看完整河流＆法說 →'));

  const h8996 = fn.buildFundamentalDetailStripHtml('8996', fundData);
  assert.ok(h8996.includes('💨空氣局'));
  assert.ok(h8996.includes('PSR 位階 P91'));
  assert.ok(h8996.includes('現金流・高設質'));
  assert.ok(h8996.includes('🚨塞貨'));
  assert.ok(h8996.includes('🎫CB'));
  assert.ok(h8996.includes('📢現增'));
  assert.ok(h8996.includes('🚨自結雷'));
  assert.equal(h8996.includes('✅無紅燈'), false);
});

test('v7.11 pulse v2.0 consumes margin_maint_ratio, high_board_nuke, top3_subthemes, and prefers dt_pure_net_yi', () => {
  const pulseV2 = fn.normalizePulseApi({
    schema_version: '2.0',
    trade_date: '2026-12-26',
    temperature: 48.2,
    temp_ema3: 46.5,
    stage: 'fade',
    margin_maint_ratio: { all: 136.4, twse: 137.1, otc: 133.2, pctile: 8, valid_days: 120 },
    high_board_nuke: { today_nuke_cnt: 4, today_base: 9, alert: true, avg20_nuke_rate: 18.5 },
    top3_subthemes: [
      { id: 'th_cpo', name: 'CPO矽光子', avg_pct: 3.4, lu_cnt: 2 },
      'BBU備援電源',
      { name: 'AI<script>x</script>', avg_pct: 1.2 },
    ],
    vip: {
      dump_watchlist_top5: [
        { code: '2317', name: '鴻海', dt_net_yi: 25.0, dt_pure_net_yi: 14.3, risk_tag: 'pure_dt' },
      ],
    },
  });
  assert.ok(pulseV2);
  assert.equal(pulseV2.margin_maint_ratio.all, 136.4);
  assert.equal(pulseV2.margin_maint_ratio.pctile, 8);
  assert.equal(pulseV2.high_board_nuke.alert, true);
  assert.equal(pulseV2.high_board_nuke.today_nuke_cnt, 4);
  assert.equal(pulseV2.top3_subthemes.length, 3);
  assert.equal(pulseV2.top3_subthemes[0].id, 'th_cpo');

  const html = fn.buildPulseSummaryHtml(pulseV2);
  assert.ok(html.includes('融資維持率 <strong>136.4%</strong> (P8)'));
  assert.ok(html.includes('🚨 '));
  assert.ok(html.includes('💣 高標核按鈕 4/9'));
  assert.ok(html.includes('Top 3 次題材：'));
  assert.ok(html.includes('CPO矽光子'));
  assert.ok(html.includes('BBU備援電源'));
  assert.equal(html.includes('<script>x</script>'), false);
  assert.ok(html.includes('&lt;script&gt;x&lt;/script&gt;'));

  // Risk radar should prefer dt_pure_net_yi (14.3億) over dt_net_yi (25.0億)
  const radar = fn.buildPortfolioRiskRadar(
    [{ code: '2317', name: '鴻海', sector: '其他電子業', close: 210, changePct: 1.0, ma5: 205, aboveMa5: true, ma20: 198, sblAvailable: true, sblChg: 0, vipBuyBrokers: [], isDisposal: false, newsCount: 0 }],
    ['2317'],
    [],
    null,
    pulseV2
  );
  const dumpRisk = radar.alertItems[0].risks.find((r) => r.kind === 'pulse_dump_watchlist');
  assert.ok(dumpRisk.label.includes('14.3億'), `Expected dt_pure_net_yi 14.3億, got: ${dumpRisk.label}`);

  // Missing v2.0 fields gracefully degrade without error
  const pulseV1 = fn.normalizePulseApi({ temperature: 62.0, temp_ema3: 60.0, stage: 'main_rally' });
  assert.equal(pulseV1.margin_maint_ratio, null);
  assert.equal(pulseV1.high_board_nuke, null);
  assert.equal(pulseV1.top3_subthemes.length, 0);
  const v1Html = fn.buildPulseSummaryHtml(pulseV1);
  assert.equal(v1Html.includes('融資維持率'), false);
  assert.equal(v1Html.includes('核按鈕'), false);
  assert.equal(v1Html.includes('次題材'), false);
});

// ==================== 18. v7.12a FOUR-SITE SINGLE SOURCE OF TRUTH & 4D ACTIVE GATES ====================
test('v7.12a 14/5 VIP 4-track split excludes 5 HQ brokers from calcVipPurity dayTradePct and labels 總公司避險', () => {
  assert.deepEqual(
    [...fn.BROKER_HQ_NAMES].sort(),
    ['元大', '凱基', '富邦', '統一', '群益金鼎'].sort()
  );
  assert.deepEqual(
    Array.from(fn.VIP_ROLE_BOARDS, (b) => b.key),
    ['外資券商', '波段型分點', '純隔日沖', '總公司避險']
  );

  // Verify 27 VIP_DEMO_CONFIG brokers partition cleanly into 5 + 3 + 14 + 5 = 27
  const trackCounts = { '外資券商': 0, '波段型分點': 0, '純隔日沖': 0, '總公司避險': 0 };
  for (const [name, role] of fn.VIP_DEMO_CONFIG) {
    const k = fn.normalizeBrokerRole(role, name);
    trackCounts[k] = (trackCounts[k] || 0) + 1;
  }
  assert.deepEqual(trackCounts, { '外資券商': 5, '波段型分點': 3, '純隔日沖': 14, '總公司避險': 5 });
  assert.equal(fn.getBrokerBoardMeta('隔日沖', '凱基').label, '總公司避險');
  assert.equal(fn.getBrokerBoardMeta('隔日沖', '凱基-台北').label, '純隔日沖');

  // HQ-only stock: denominator = 0 -> dayTradePct=0, isDayTradeHeavy=false, isPureSwingForeign=false
  const hqOnly = fn.calcVipPurity({
    vipBuyBrokers: [
      { name: '凱基', role: '隔日沖', net: 3500 },
      { name: '富邦', role: '隔日沖', net: 1500 },
    ],
  });
  assert.equal(hqOnly.hqLots, 5000);
  assert.equal(hqOnly.hqCount, 2);
  assert.equal(hqOnly.pureDayTradeLots, 0);
  assert.equal(hqOnly.swingForeignLots, 0);
  assert.equal(hqOnly.dayTradePct, 0);
  assert.equal(hqOnly.isDayTradeHeavy, false);
  assert.equal(hqOnly.isPureSwingForeign, false);

  // HQ + Foreign: HQ excluded from numerator & denominator -> pure swing/foreign lock!
  const hqPlusForeign = fn.calcVipPurity({
    vipBuyBrokers: [
      { name: '元大', role: '隔日沖', net: 4000 },
      { name: '美林', role: '外資券商', net: 600 },
    ],
  });
  assert.equal(hqPlusForeign.hqLots, 4000);
  assert.equal(hqPlusForeign.hqCount, 1);
  assert.equal(hqPlusForeign.pureDayTradeLots, 0);
  assert.equal(hqPlusForeign.swingForeignLots, 600);
  assert.equal(hqPlusForeign.dayTradePct, 0);
  assert.equal(hqPlusForeign.isDayTradeHeavy, false);
  assert.equal(hqPlusForeign.isPureSwingForeign, true);

  // HQ + Pure DT + Foreign: dayTradePct = pureDT / (pureDT + swingForeign) = 700 / (700 + 300) = 70.0%
  const mixedWithHq = fn.calcVipPurity({
    vipBuyBrokers: [
      { name: '統一', role: '隔日沖', net: 2000 },
      { name: '群益金鼎', role: '隔日沖', net: 1000 },
      { name: '凱基-台北', role: '隔日沖', net: 700 },
      { name: '凱基-信義', role: '波段型分點', net: 300 },
    ],
  });
  assert.equal(mixedWithHq.hqLots, 3000);
  assert.equal(mixedWithHq.hqCount, 2);
  assert.equal(mixedWithHq.pureDayTradeLots, 700);
  assert.equal(mixedWithHq.swingForeignLots, 300);
  assert.equal(mixedWithHq.dayTradePct, 70);
  assert.equal(mixedWithHq.isDayTradeHeavy, true);
  assert.equal(mixedWithHq.isPureSwingForeign, false);
});

test('v7.12a BUILTIN_GROUPS preserves 10 corporate groups + aligns 25 subthemes (35 total) and ?sector= resolves th_cpo & names', () => {
  const groups = Array.from(fn.BUILTIN_GROUPS);
  const corpGroups = groups.filter((g) => g.cat === 'group');
  const themes = groups.filter((g) => g.cat === 'theme');
  assert.equal(corpGroups.length, 10, `Expected 10 corporate groups, got ${corpGroups.length}`);
  assert.equal(themes.length, 25, `Expected 25 momentum subthemes, got ${themes.length}`);
  assert.equal(groups.length, 35);

  const expectedThemeIds = [
    'th_cpo', 'th_cowos', 'th_aisrv', 'th_thermal', 'th_bbu', 'th_pcb', 'th_robot',
    'th_leo', 'th_drone', 'th_power', 'th_mem', 'th_ship', 'th_fin',
    'th_netcom', 'th_security_sw', 'th_silicon_wafer', 'th_optics', 'th_ic_design',
    'th_spec_chem', 'th_biotech', 'th_machine_tool', 'th_const_asset', 'th_auto_ev',
    'th_green_energy', 'th_panel_led',
  ];
  assert.deepEqual(themes.map((t) => t.id), expectedThemeIds);

  // ?sector=th_cpo and ?sector=<theme name> resolve to built-in theme filter without breaking official sector links
  const stocks = [
    { code: '2330', name: '台積電', sector: '半導體業' },
    { code: '4979', name: '華星光', sector: '通信網路業' },
  ];
  const byId = fn.resolveDeepLinkAction('?sector=th_cpo', stocks);
  assert.equal(byId.matchedSector, null);
  assert.equal(byId.matchedGroupId, 'th_cpo');
  assert.equal(byId.matchedGroupName, 'CPO 矽光子／光通訊');

  const byNewId = fn.resolveDeepLinkAction('?sector=th_panel_led', stocks);
  assert.equal(byNewId.matchedGroupId, 'th_panel_led');

  const byName = fn.resolveDeepLinkAction(`?sector=${encodeURIComponent('網通／Wi-Fi 7')}`, stocks);
  assert.equal(byName.matchedGroupId, 'th_netcom');

  const byOfficial = fn.resolveDeepLinkAction(`?sector=${encodeURIComponent('半導體業')}`, stocks);
  assert.equal(byOfficial.matchedSector, '半導體業');
  assert.equal(byOfficial.matchedGroupId, null);

  const byXss = fn.resolveDeepLinkAction('?sector=%3Cscript%3Ealert(1)%3C/script%3E', stocks);
  assert.equal(byXss.matchedGroupId, null);
  assert.equal(byXss.matchedSector, null);
});

test('v7.12a 4D active gates filter accurately, keep CB (fl&4) safe, degrade gracefully when APIs absent, and configure 1-click 4D preset', () => {
  const fundData = fn.normalizeFundamentalApi({
    s: {
      '2345': [10, 40, 0, 32, 0],       // verdict=1 真業績, 無紅燈
      '3017': [10, 50, 0, 25, 4],       // verdict=1 真業績, 僅有流通 CB (fl & 4) -> MUST NOT BE EXCLUDED!
      '6285': [10, 45, 2, 18, 0],       // verdict=1, rm=2 (本業純度紅燈) -> EXCLUDED by fund_no_redflag
      '3596': [10, 45, 0, 15, 8],       // verdict=1, fl & 8 (現增撥券) -> EXCLUDED by fund_no_redflag
      '2332': [10, 45, 0, 10, 48],      // verdict=1, seps=3 (自結轉虧) -> EXCLUDED by fund_no_redflag
      '2419': [10, 45, 0, 10, 3],       // verdict=1, db=3 (深度塞貨) -> EXCLUDED by fund_no_redflag
      '2330': [30, 55, 0, 20, 0],       // verdict=3 穩健, 無紅燈
    },
  });
  const pulseData = fn.normalizePulseApi({
    temperature: 60,
    temp_ema3: 58,
    stage: 'main_rally',
    top3_subthemes: [
      { id: 'th_netcom', name: '網通／Wi-Fi 7', avg_pct: 2.1 },
      { id: 'th_thermal', name: 'AI 散熱／液冷', avg_pct: 1.8 },
    ],
  });

  const mk = (code, brokers, rs = 88) => ({
    code, name: `股${code}`, sector: '電子業', close: 100, rsRating: rs,
    vipBuyBrokers: brokers,
  });
  const stocks = [
    mk('2345', [{ name: '美林', role: '外資券商', net: 400 }, { name: '凱基-台北', role: '隔日沖', net: 100 }, { name: '凱基', role: '隔日沖', net: 2000 }]), // pureDT=20%, swingLead=YES, in th_netcom, verdict=1, clean
    mk('3017', [{ name: '凱基-信義', role: '波段型分點', net: 500 }]), // swingLead=YES, in th_thermal, verdict=1, CB only -> MUST PASS!
    mk('6285', [{ name: '美林', role: '外資券商', net: 500 }]),        // rm=2 -> EXCLUDED
    mk('3596', [{ name: '美林', role: '外資券商', net: 500 }]),        // fl&8 SPO -> EXCLUDED
    mk('2332', [{ name: '美林', role: '外資券商', net: 500 }]),        // seps=3 -> EXCLUDED
    mk('2419', [{ name: '美林', role: '外資券商', net: 500 }]),        // db=3 -> EXCLUDED
    mk('2330', [{ name: '美林', role: '外資券商', net: 500 }]),        // not in top3 subthemes, verdict=3
    mk('4979', [{ name: '凱基-台北', role: '隔日沖', net: 800 }, { name: '美林', role: '外資券商', net: 200 }]), // pureDT=80% >=70 -> swingLead=NO
    mk('8996', [{ name: '凱基', role: '隔日沖', net: 1000 }]),         // HQ only -> swingLead=NO
  ];

  // Full 4D combo: vip_swing_lead + pulse_top3_subtheme + fund_real_earnings + fund_no_redflag
  const matched4D = stocks.filter((s) => fn.matchesMultiFilters(
    s,
    { chip: ['vip_swing_lead'], ma5: ['pulse_top3_subtheme', 'fund_real_earnings', 'fund_no_redflag'], minRs: '80' },
    { fundData, pulseData }
  ));
  assert.deepEqual(matched4D.map((s) => s.code), ['2345', '3017']);

  // Verify fl & 4 (CB) explicitly passes fund_no_redflag while all 4 hard mines are blocked
  assert.equal(fn.matchesPatternCondition(stocks[1], 'fund_no_redflag', { fundData }), true);
  assert.equal(fn.matchesPatternCondition(stocks[2], 'fund_no_redflag', { fundData }), false);
  assert.equal(fn.matchesPatternCondition(stocks[3], 'fund_no_redflag', { fundData }), false);
  assert.equal(fn.matchesPatternCondition(stocks[4], 'fund_no_redflag', { fundData }), false);
  assert.equal(fn.matchesPatternCondition(stocks[5], 'fund_no_redflag', { fundData }), false);

  // Graceful degradation when external APIs are absent (null): external gates pass through without blocking local filters
  const degraded = stocks.filter((s) => fn.matchesMultiFilters(
    s,
    { chip: ['vip_swing_lead'], ma5: ['pulse_top3_subtheme', 'fund_real_earnings', 'fund_no_redflag'] },
    { fundData: null, pulseData: null }
  ));
  assert.deepEqual(degraded.map((s) => s.code), ['2345', '3017', '6285', '3596', '2332', '2419', '2330']);

  // One-click 4D preset config adapts gracefully with/without fundData
  const cfgReady = fn.buildFourDimPresetConfig(fundData);
  assert.equal(cfgReady.fundReady, true);
  assert.equal(cfgReady.filters.minRs, '80');
  assert.deepEqual(Array.from(cfgReady.filters.chip), ['vip_swing_lead']);
  assert.deepEqual(Array.from(cfgReady.filters.ma5), ['fund_real_earnings', 'fund_no_redflag']);

  const cfgFallback = fn.buildFourDimPresetConfig(null);
  assert.equal(cfgFallback.fundReady, false);
  assert.equal(cfgFallback.filters.minRs, '80');
  assert.deepEqual(Array.from(cfgFallback.filters.chip), ['vip_swing_lead']);
  assert.deepEqual(Array.from(cfgFallback.filters.ma5), []);
});

test('v7.12a buildSmartOrderCandidates enforces 4D systemic/fundamental minefield defense, preserves CB with note, and forbids sizing', () => {
  const base = {
    market: 'TWSE', sector: '電子零組件業', close: 200, changePct: 2.5, ma20: 185, ma10: 192,
    atr14: 10, rsRating: 90, instAvailable: true, instTotal: 1200, trust: 400, foreign: 800,
    turnover: 15.0, isDisposal: false, isLimitUp: false,
    vipBuyBrokers: [{ name: '美林', role: '外資券商', net: 400 }],
  };
  const stocks = [
    { ...base, code: '2368', name: '金像電', rsRating: 92 }, // Clean pass
    { ...base, code: '3017', name: '奇鋐', rsRating: 91 },   // CB only (fl & 4) -> PASS with hasCb=true
    { ...base, code: '6213', name: '聯茂', rsRating: 95 },   // rm > 0 -> Excluded
    { ...base, code: '2383', name: '台光電', rsRating: 94 }, // fl & 8 SPO -> Excluded
    { ...base, code: '3324', name: '雙鴻', rsRating: 93 },   // seps === 3 -> Excluded
    { ...base, code: '3653', name: '健策', rsRating: 89 },   // db === 3 -> Excluded
  ];
  const fundData = fn.normalizeFundamentalApi({
    s: {
      '2368': [10, 40, 0, 28, 0],
      '3017': [10, 50, 0, 30, 4],   // CB only
      '6213': [10, 45, 4, 20, 0],   // rm=4 pledge red flag
      '2383': [10, 45, 0, 20, 8],   // SPO
      '3324': [10, 45, 0, 20, 48],  // seps=3
      '3653': [10, 45, 0, 20, 3],   // db=3
    },
  });
  const pulseAlert = fn.normalizePulseApi({
    temperature: 45,
    temp_ema3: 48,
    stage: 'ebb',
    margin_maint_ratio: { all: 138.2, pctile: 3 },
    high_board_nuke: { today_nuke_cnt: 2, today_base: 4, alert: true },
  });

  const res = fn.buildSmartOrderCandidates(stocks, {
    labScorecard: { current_regime: 'bull', current_regime_zh: '多頭' },
    pulseData: pulseAlert,
    fundData,
  });
  assert.equal(res.hasSystemicAlert, true);
  assert.equal(res.systemicAlerts.length, 2);
  assert.equal(res.fundExcludedCount, 4);
  assert.deepEqual(res.candidates.map((c) => c.code), ['2368', '3017']);
  assert.equal(res.candidates[0].hasCb, false);
  assert.equal(res.candidates[1].hasCb, true);

  // Memo includes CB reminder without ANY sizing/lots wording
  const cbMemo = fn.formatSmartOrderMemo(res.candidates[1]);
  assert.ok(cbMemo.includes('🎫 有流通CB（請核對基本面站市價與轉換壓）'));
  for (const banned of ['建議買進張數', '建議張數', '買進張數', '張數']) {
    assert.equal(cbMemo.includes(banned), false, `Forbidden sizing wording in CB memo: ${banned}`);
  }

  // Bear market still strictly returns 0 candidates by default even with systemic alert metadata
  const bearRes = fn.buildSmartOrderCandidates(stocks, {
    labScorecard: { current_regime: 'bear', current_regime_zh: '空頭' },
    pulseData: pulseAlert,
    fundData,
  });
  assert.equal(bearRes.bearBlocked, true);
  assert.equal(bearRes.candidates.length, 0);
  assert.equal(bearRes.hasSystemicAlert, true);
  assert.equal(bearRes.fundExcludedCount, 4);
});

test('v7.12a frontend and backend TW_MARKET_HOLIDAYS match 100% and preserve 6-tab / 12-col / 12+1-key invariants', () => {
  const pySrc = fs.readFileSync(path.resolve(__dirname, '..', 'scripts', 'fetch_twse.py'), 'utf-8');
  const m = pySrc.match(/TW_MARKET_HOLIDAYS:\s*set\[str\]\s*=\s*\{([\s\S]*?)\}/);
  assert.ok(m, 'Could not locate TW_MARKET_HOLIDAYS in scripts/fetch_twse.py');
  const pyDates = [...m[1].matchAll(/"(\d{4}-\d{2}-\d{2})"/g)].map((x) => x[1]).sort();
  const jsDates = [...fn.TW_MARKET_HOLIDAYS].sort();
  assert.deepEqual(jsDates, pyDates, 'Frontend and backend TW_MARKET_HOLIDAYS diverged!');
  assert.equal(jsDates.length, 36);
  for (const h of ['2026-09-28', '2026-10-26', '2027-02-02', '2027-02-03', '2027-09-28', '2027-10-25', '2027-12-24']) {
    assert.ok(fn.TW_MARKET_HOLIDAYS.has(h), `Missing corrected holiday ${h}`);
  }
  for (const openDay of ['2027-02-11', '2027-02-26']) {
    assert.equal(fn.TW_MARKET_HOLIDAYS.has(openDay), false, `Open trading day ${openDay} wrongly marked holiday`);
  }
  assert.equal(fn.prevWeekdayStr('2027-02-11'), '2027-02-01');
  assert.equal(fn.prevWeekdayStr('2027-03-02'), '2027-02-26');

  // Red-line guard: 6 tabs, 12 screener cols, 4D hooks, zero inline onclick=, zero alert/confirm/prompt
  assert.equal((HTML.match(/class="nav-tab\s/g) || []).length, 6);
  const scrHead = HTML.match(/<section id="view-screener"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
  assert.equal((scrHead[1].match(/<th\b/g) || []).length, 12);
  assert.ok(HTML.includes('id="cockpitFourDimBtn"'));
  assert.ok(HTML.includes('id="fourDimGateBar"'));
  assert.equal(/\bonclick\s*=/i.test(HTML), false);
  assert.equal(/\b(?:alert|confirm|prompt)\s*\(/i.test(SCRIPT_SRC), false);
  assert.equal(fn.FULL_BACKUP_CORE_KEYS.length, 12);
});

test('v7.12b measureLocalStorageQuota calculates UTF-16 bytes, warns >=70%, and classifies top-6 main vs sister keys', () => {
  const makeMockStorage = (entries) => {
    const keys = Object.keys(entries);
    return {
      length: keys.length,
      key: (i) => (i >= 0 && i < keys.length ? keys[i] : null),
      getItem: (k) => (Object.prototype.hasOwnProperty.call(entries, k) ? entries[k] : null),
    };
  };

  assert.equal(fn.STORAGE_QUOTA_KB, 5120);
  assert.equal(fn.STORAGE_WARN_PCT, 70);
  assert.equal(fn.classifyStorageKey('tw_v45_journal'), 'main');
  assert.equal(fn.classifyStorageKey('tw_v75_alerts'), 'main');
  assert.equal(fn.classifyStorageKey('tw_lab_cache'), 'sister');
  assert.equal(fn.classifyStorageKey('tw_pulse_state'), 'sister');
  assert.equal(fn.classifyStorageKey('tw_fund_prefs'), 'sister');
  assert.equal(fn.classifyStorageKey('other_app_key'), 'other');

  const ls = makeMockStorage({
    tw_v45_journal: 'a'.repeat(500),
    tw_lab_cache: 'b'.repeat(400),
    tw_pulse_state: 'c'.repeat(300),
    tw_fund_notes: 'd'.repeat(200),
    tw_v65_paper: 'e'.repeat(150),
    tw_v25_watchlist: 'f'.repeat(100),
    tw_v37_holdings: 'g'.repeat(10),
    misc_other_key: 'h'.repeat(50),
  });

  const q = fn.measureLocalStorageQuota(ls, 5120);
  assert.equal(q.keyCount, 8);
  assert.equal(q.topKeys.length, 6);
  // UTF-16 bytes = (key.length + value.length) * 2
  const expectedTopKeyBytes = ('tw_v45_journal'.length + 500) * 2;
  assert.equal(q.topKeys[0].key, 'tw_v45_journal');
  assert.equal(q.topKeys[0].bytes, expectedTopKeyBytes);
  assert.equal(q.topKeys[0].scope, 'main');
  assert.equal(q.topKeys[0].scopeLabel, '主站');
  assert.equal(q.topKeys[0].readOnly, false);

  assert.equal(q.topKeys[1].key, 'tw_lab_cache');
  assert.equal(q.topKeys[1].scope, 'sister');
  assert.equal(q.topKeys[1].scopeLabel, '姊妹站（唯讀）');
  assert.equal(q.topKeys[1].readOnly, true);

  assert.equal(q.topKeys[2].key, 'tw_pulse_state');
  assert.equal(q.topKeys[2].scopeLabel, '姊妹站（唯讀）');
  assert.equal(q.topKeys[2].readOnly, true);

  assert.equal(q.topKeys[3].key, 'tw_fund_notes');
  assert.equal(q.topKeys[3].scopeLabel, '姊妹站（唯讀）');
  assert.equal(q.topKeys[3].readOnly, true);

  assert.equal(q.isWarning, false);

  // Simulate >= 70% threshold warning
  const bigStr = 'x'.repeat(1024 * 1800); // ~3,600 KB UTF-16 > 70% of 5,120 KB
  const qWarn = fn.measureLocalStorageQuota(makeMockStorage({ tw_lab_huge: bigStr }), 5120);
  assert.equal(qWarn.isWarning, true);
  assert.ok(qWarn.pct >= 70);
  assert.equal(qWarn.topKeys[0].scopeLabel, '姊妹站（唯讀）');
});

test('v7.12b computeSafePrunePreview only prunes >180d journal & closed paper orders and preserves everything else', () => {
  const refDate = '2026-12-29';
  const journal = [
    { id: 'j_old', date: '2026-06-01', code: '2330', entry: 900, exit: 950, lots: 1 }, // >180d -> prune
    { id: 'j_exact', date: '2026-07-02', code: '2317', entry: 200, exit: 210, lots: 1 }, // exactly 180d -> KEEP
    { id: 'j_new', date: '2026-12-10', code: '2454', entry: 1200, exit: null, lots: 1 }, // recent -> KEEP
    { id: 'j_bad', date: '', code: '2881', entry: 80, exit: 85, lots: 1 }, // invalid date -> KEEP
  ];
  const paper = {
    initialCap: 1000000,
    withFee: true,
    orders: [
      { id: 'p_closed_old', code: '2330', status: 'closed', signalDate: '2026-05-01', exitDate: '2026-05-10', exitPrice: 920 }, // prune
      { id: 'p_open_old', code: '3017', status: 'open', signalDate: '2026-01-15', exitDate: '', exitPrice: null }, // open -> KEEP
      { id: 'p_closed_recent', code: '6213', status: 'closed', signalDate: '2026-06-01', exitDate: '2026-09-01', exitPrice: 120 }, // exit < 180d -> KEEP
      { id: 'p_closed_nodate', code: '2383', status: 'closed', signalDate: '2026-01-01', exitDate: '', exitPrice: 400 }, // missing exitDate -> KEEP
    ],
  };

  const preview = fn.computeSafePrunePreview(journal, paper, refDate, 180);
  assert.equal(preview.cutoffIso, '2026-07-02');
  assert.equal(preview.journalCount, 1);
  assert.equal(preview.paperCount, 1);
  assert.equal(preview.totalCount, 2);
  assert.deepEqual([...preview.keptJournal.map((x) => x.id)], ['j_exact', 'j_new', 'j_bad']);
  assert.deepEqual([...preview.keptPaper.orders.map((x) => x.id)], ['p_open_old', 'p_closed_recent', 'p_closed_nodate']);
  assert.equal(preview.keptPaper.initialCap, 1000000);
  assert.equal(preview.keptPaper.withFee, true);
  // Original inputs must not be mutated
  assert.equal(journal.length, 4);
  assert.equal(paper.orders.length, 4);

  // When 0 records are prunable, returns 0 and preserves everything intact
  const none = fn.computeSafePrunePreview(preview.keptJournal, preview.keptPaper, refDate, 180);
  assert.equal(none.totalCount, 0);
  assert.equal(none.journalCount, 0);
  assert.equal(none.paperCount, 0);
  assert.equal(none.keptJournal.length, 3);
  assert.equal(none.keptPaper.orders.length, 3);
});

test('v7.12b backup modal DOM hooks and safe prune flow enforce backup-first, zero sister-key deletes, zero new localStorage keys', () => {
  for (const id of [
    'bkStorageHealthCard', 'bkQuotaSummary', 'bkQuotaBar', 'bkQuotaWarnBanner',
    'bkQuotaKeyCount', 'bkTopKeysList', 'bkOpenPruneBtn', 'bkPruneConfirmPanel',
    'bkPrunePreviewText', 'bkPruneCancelBtn', 'bkPruneConfirmBtn',
  ]) {
    assert.ok(HTML.includes(`id="${id}"`), `Missing DOM hook #${id}`);
  }
  const fnMatch = SCRIPT_SRC.match(/function\s+confirmExecuteSafePrune\s*\(\)\s*\{([\s\S]*?)\n    \}/);
  assert.ok(fnMatch, 'Could not find confirmExecuteSafePrune');
  const body = fnMatch[1];
  const exportIdx = body.indexOf('exportFullBackupJson()');
  const writeJournalIdx = body.indexOf("safeWriteStorage('tw_v45_journal'");
  const writePaperIdx = body.indexOf("safeWriteStorage('tw_v65_paper'");
  assert.ok(exportIdx >= 0 && writeJournalIdx > exportIdx && writePaperIdx > exportIdx, 'Backup download must happen before pruning writes');
  assert.equal(/removeItem|clear\s*\(|tw_lab_|tw_pulse_|tw_fund_|tw_v25_watchlist|tw_v37_holdings|tw_v55_custom_groups/.test(body), false, 'confirmExecuteSafePrune must never touch protected or sister-site keys');
  assert.equal(/removeItem/.test(SCRIPT_SRC.slice(SCRIPT_SRC.indexOf('function renderBackupStorageQuota'), SCRIPT_SRC.indexOf('function openBackupModal'))), false, 'Storage health card must never expose removeItem');
});

test('v7.12c/v7.13 buildBrokerBehaviorBadges emits ☠️高反手 / ⚠️近期偏短打 / ⭐近期正Alpha badges by threshold and role', () => {
  const dnaMap = {
    brokers: {
      '凱基-城中': { reverse_dump_pct: 42.4, t5_alpha_pct: -0.8 },
      '統一-城中': { reverse_dump_pct: 35.0, t5_alpha_pct: 0.4 },
      '凱基-信義': { reverse_dump_pct: 31.6, t5_alpha_pct: -0.2 },
      '高盛': { reverse_dump_pct: 30.0, t5_alpha_pct: 0.9 },
      '凱基-市政': { reverse_dump_pct: 18.0, t5_alpha_pct: 1.5 },
      '純隔日沖觀察': { reverse_dump_pct: 32.0, t5_alpha_pct: 0.0 },
    },
  };

  // >= 35% or TOP4 toxic -> ☠️高反手 {pct}% (rose)
  const kgiCz = [...fn.buildBrokerBehaviorBadges('凱基-城中', '隔日沖', dnaMap)];
  assert.equal(kgiCz.length, 1);
  assert.equal(kgiCz[0].label, '☠️高反手 42%');
  assert.ok(kgiCz[0].html.includes('text-rose-600'));

  // >= 35% + positive alpha -> both badges
  const uniCz = [...fn.buildBrokerBehaviorBadges('統一-城中', '隔日沖', dnaMap)];
  assert.deepEqual([...uniCz.map((b) => b.label)], ['☠️高反手 35%', '⭐近期正Alpha']);
  assert.ok(uniCz[1].html.includes('text-sky-700'));

  // Swing / Foreign broker with 30% <= reverse_dump_pct < 35% -> ⚠️近期偏短打 {pct}% (amber)
  const kgiXy = [...fn.buildBrokerBehaviorBadges('凱基-信義', '波段型分點', dnaMap)];
  assert.equal(kgiXy.length, 1);
  assert.equal(kgiXy[0].label, '⚠️近期偏短打 32%');
  assert.ok(kgiXy[0].html.includes('text-amber-700'));

  const gs = [...fn.buildBrokerBehaviorBadges('高盛', '外資券商', dnaMap)];
  assert.deepEqual([...gs.map((b) => b.label)], ['⚠️近期偏短打 30%', '⭐近期正Alpha']);

  // Positive alpha only -> ⭐近期正Alpha (sky)
  const kgiSz = [...fn.buildBrokerBehaviorBadges('凱基-市政', '波段型分點', dnaMap)];
  assert.equal(kgiSz.length, 1);
  assert.equal(kgiSz[0].label, '⭐近期正Alpha');

  // Non-swing/foreign broker at 32% with 0 alpha gets no badge
  const dtObs = [...fn.buildBrokerBehaviorBadges('純隔日沖觀察', '隔日沖', dnaMap)];
  assert.equal(dtObs.length, 0);
});

test('v7.12c/v7.13 broker DNA badges degrade silently for non-toxic brokers when API absent and flag TOP4 offline', () => {
  assert.equal(fn.buildBrokerBehaviorBadgesHtml('凱基-台北', '隔日沖', null), '');
  assert.equal(fn.buildBrokerBehaviorBadgesHtml('凱基-市政', '隔日沖', { brokers: {} }), '');
  assert.equal(fn.buildBrokerBehaviorBadgesHtml('toString', '外資券商', { brokers: {} }), '');
  // TOP4 toxic broker still displays offline badge without API
  assert.ok(fn.buildBrokerBehaviorBadgesHtml('凱基-城中', '隔日沖', null).includes('☠️高反手 毒王'));

  const pillFnStart = SCRIPT_SRC.indexOf('const renderPill =');
  const pillFnSlice = SCRIPT_SRC.slice(pillFnStart, pillFnStart + 900);
  assert.ok(pillFnSlice.includes('buildBrokerBehaviorBadgesHtml'), 'renderPill must render behavior badges');

  const cardFnStart = SCRIPT_SRC.indexOf('function renderActiveBrokerLabDna');
  const cardFnSlice = SCRIPT_SRC.slice(cardFnStart, cardFnStart + 1600);
  assert.ok(cardFnSlice.includes('buildBrokerBehaviorBadgesHtml'), 'renderActiveBrokerLabDna must render behavior badges');
});

// ==================== 19. v7.13 (2027 PLAYBOOK SYNC) TESTS ====================
test('v7.13 smart-order -15% / -20% catastrophe stop aligns 6-tier ticks, works without ATR14, and forbids sizing', () => {
  assert.equal(fn.normalizeSmartStopSpec('pct_20'), 'pct_20');
  assert.equal(fn.normalizeSmartStopSpec('-20%'), 'pct_20');
  assert.equal(fn.normalizeSmartStopSpec('pct_15'), 'pct_15');
  assert.equal(fn.normalizeSmartStopSpec(-15), 'pct_15');
  assert.equal(fn.normalizeSmartStopSpec('2'), 2.0);
  assert.equal(fn.normalizeSmartStopSpec('unknown'), 1.5);

  const stock = { code: '8996', name: '高力', close: 1245.0, atr14: null, ma10: 1180.0, ma20: 1120.0 };
  const lv20 = fn.calcSmartOrderLevels(stock, 'pct_20');
  assert.equal(lv20.isCatastropheStop, true);
  assert.equal(lv20.stopMode, 'pct_20');
  assert.equal(lv20.stopFixedPct, 20);
  assert.equal(lv20.atrMult, null);
  // 1245 * 0.8 = 996.0 -> tick 1.0 -> 996.0
  assert.equal(lv20.stopLossPrice, 996.0);
  assert.equal(lv20.stopLossPct, -20.0);
  assert.ok(lv20.stopLabel.includes('-20% 災難停損（無封頂）'));
  assert.ok(lv20.exitNote.includes('時間出場 T+20～T+60'));
  assert.ok(lv20.exitNote.includes('不設 +15% 封頂'));

  const lv15 = fn.calcSmartOrderLevels({ code: '2368', name: '金像電', close: 254.5, atr14: 11.2, ma10: 233.5, ma20: 229.0 }, 'pct_15');
  assert.equal(lv15.isCatastropheStop, true);
  assert.equal(lv15.stopFixedPct, 15);
  // 254.5 * 0.85 = 216.325 -> floor 0.5 tick = 216.0
  assert.equal(lv15.stopLossPrice, 216.0);
  assert.ok(lv15.stopLossPct <= -15.0);

  // Strict zero sizing keys & memo text
  for (const key of Object.keys(lv20)) {
    assert.equal(/lot|share|qty|size|position/i.test(key), false, `Forbidden sizing field: ${key}`);
  }
  const memo20 = fn.formatSmartOrderMemo({ code: '8996', name: '高力', levels: lv20 });
  assert.ok(memo20.includes('-20% 災難停損價（無封頂）'));
  assert.ok(memo20.includes('時間出場 T+20～T+60、不設 +15% 封頂'));
  for (const banned of ['建議買進張數', '建議張數', '買進張數', '張數', '建議股數', '股數']) {
    assert.equal(memo20.includes(banned), false, `Forbidden sizing wording in memo: ${banned}`);
  }

  // buildSmartOrderCandidates propagates stopMode
  const candRes = fn.buildSmartOrderCandidates([
    {
      code: '2368', name: '金像電', market: 'TWSE', sector: '電子零組件業',
      close: 254.5, changePct: 2.5, rsRating: 92, instAvailable: true, instTotal: 900, trust: 300,
      ma20: 230, ma10: 240, turnover: 10, atr14: null, isDisposal: false, isLimitUp: false, vipBuyBrokers: [],
    },
  ], { labScorecard: { current_regime: 'bull' }, stopMode: 'pct_20' });
  assert.equal(candRes.stopMode, 'pct_20');
  assert.equal(candRes.candidates.length, 1);
  assert.equal(candRes.candidates[0].levels.stopLossPrice, 203.5); // 254.5 * 0.8 = 203.6 -> floor 0.5 tick = 203.5
});

test('v7.13 passesPitBasic enforces revenue/TTM/opMargin offline & with fundData, and exempts financials', () => {
  // Clean manufacturing pass (offline stocks.json only)
  assert.equal(fn.passesPitBasic({ code: '2330', sector: '半導體業', revYoy: 25.4, pe: 22.1, opMargin: 45.2 }), true);
  // Pass via epsYtd + netMargin fallback when pe missing
  assert.equal(fn.passesPitBasic({ code: '3017', sector: '電腦及週邊設備業', revYoy: 18.0, pe: null, epsYtd: 12.5, netMargin: 10.2, opMargin: 14.1 }), true);
  // Pass via fundEntry verdict===1 + missing opMargin without rm&2 red flag
  assert.equal(fn.passesPitBasic({ code: '6669', sector: '電腦及週邊設備業', revYoy: -5.0, pe: null, opMargin: null }, { ry: 32, verdict: 1, rm: 0 }), true);
  // Fail when missing opMargin and rm&2 (本業純度) red flag set
  assert.equal(fn.passesPitBasic({ code: '6669', sector: '電腦及週邊設備業', revYoy: 10.0, pe: 15, opMargin: null }, { ry: 12, verdict: 3, rm: 2 }), false);
  // Financial/insurance/securities sector exempts opMargin
  assert.equal(fn.passesPitBasic({ code: '2881', sector: '金融保險業', revYoy: 12.3, pe: 11.2, opMargin: null }), true);
  assert.equal(fn.passesPitBasic({ code: '6005', sector: '證券期貨業', revYoy: 8.0, pe: 10.0, opMargin: null }), true);
  // Blocks negative revenue, negative opMargin, loss-making stock, and ETF
  assert.equal(fn.passesPitBasic({ code: '2317', sector: '其他電子業', revYoy: -2.0, pe: 14.0, opMargin: 3.1 }), false);
  assert.equal(fn.passesPitBasic({ code: '2409', sector: '光電業', revYoy: 5.0, pe: 18.0, opMargin: -1.5 }), false);
  assert.equal(fn.passesPitBasic({ code: '3481', sector: '光電業', revYoy: 5.0, pe: -5.0, epsYtd: -1.2, netMargin: -3.0, opMargin: 1.0 }), false);
  assert.equal(fn.passesPitBasic({ code: '0050', sector: 'ETF', revYoy: 20, pe: 15, opMargin: 10 }), false);

  // Wired into matchesMultiFilters without breaking existing four-dim preset
  const fundData = fn.normalizeFundamentalApi({ s: { '2330': [10, 40, 0, 28, 0], '2409': [50, 20, 2, -3, 0] } });
  assert.equal(fn.matchesMultiFilters({ code: '2330', sector: '半導體業', revYoy: 25, pe: 22, opMargin: 45 }, { ma5: ['pit_basic'] }, { fundData }), true);
  assert.equal(fn.matchesMultiFilters({ code: '2409', sector: '光電業', revYoy: 5, pe: 18, opMargin: -1.5 }, { ma5: ['pit_basic'] }, { fundData }), false);
  const preset = fn.buildFourDimPresetConfig(fundData);
  assert.deepEqual([...preset.filters.ma5], ['fund_real_earnings', 'fund_no_redflag']);
});

test('v7.13 TOP4_DT_TOXIC_BROKERS & calcTop4ToxicDumpRisk flag >=5% toxic buying without swing/foreign co-buy', () => {
  assert.deepEqual([...fn.TOP4_DT_TOXIC_BROKERS].sort(), ['凱基-城中', '凱基-站前', '統一-城中', '群益金鼎-大安'].sort());

  // Surge >=5% + toxic >=5% volume + only HQ hedge (not swing/foreign) -> HIT
  const hitStock = {
    code: '8996', name: '高力', close: 1245, changePct: 9.69, isLimitUp: false, volume: 2000,
    vipBuyBrokers: [
      { name: '凱基-城中', role: '隔日沖', net: 80 },
      { name: '統一-城中', role: '隔日沖', net: 30 }, // 110 / 2000 = 5.5%
      { name: '凱基', role: '隔日沖', net: 200 },      // HQ hedge excluded from swing/foreign
    ],
  };
  const rHit = fn.calcTop4ToxicDumpRisk(hitStock);
  assert.equal(rHit.hit, true);
  assert.equal(rHit.toxicLots, 110);
  assert.equal(rHit.toxicVolPct, 5.5);
  assert.equal(rHit.hasSwingForeign, false);
  assert.equal(rHit.label, '☠️ 4大毒王倒貨高危（開高0~5%慎防倒貨｜≥+5%禁空防鎖死）');

  // Co-buy by foreign broker cancels alarm
  const withForeign = { ...hitStock, vipBuyBrokers: [...hitStock.vipBuyBrokers, { name: '美林', role: '外資券商', net: 50 }] };
  assert.equal(fn.calcTop4ToxicDumpRisk(withForeign).hit, false);
  assert.equal(fn.calcTop4ToxicDumpRisk(withForeign).hasSwingForeign, true);

  // <5% volume ratio does not trigger
  assert.equal(fn.calcTop4ToxicDumpRisk({ ...hitStock, volume: 3000 }).hit, false); // 110 / 3000 = 3.67%

  // <5% daily change (and not limit up) does not trigger
  assert.equal(fn.calcTop4ToxicDumpRisk({ ...hitStock, changePct: 4.9, isLimitUp: false }).hit, false);

  // Even if broker is listed in TOP4 with low revDump in DNA, still emits ☠️高反手 badge
  const lowRevDna = { brokers: { '凱基-站前': { reverse_dump_pct: 28, t5_alpha_pct: -0.5 } } };
  const bList = [...fn.buildBrokerBehaviorBadges('凱基-站前', '隔日沖', lowRevDna)];
  assert.equal(bList.length, 1);
  assert.equal(bList[0].label, '☠️高反手 28%');
});

test('v7.13 normalizePulseApi parses position_guide v2.2 with silent fallback when absent', () => {
  const full = fn.normalizePulseApi({
    temperature: 62.5,
    temp_ema3: 58.2,
    stage: 'main_rally',
    position_guide: {
      tier: 'green',
      label: '積極進攻',
      pct_label: '70-90%',
      max_slots: 6.4,
      reason: '水溫站穩主升區且廣度擴張',
      capitulation_override: true,
      override_note: '投降抄底啟動',
    },
  });
  assert.ok(full.position_guide);
  assert.equal(full.position_guide.tier, 'green');
  assert.equal(full.position_guide.label, '積極進攻');
  assert.equal(full.position_guide.pct_label, '70-90%');
  assert.equal(full.position_guide.max_slots, 6);
  assert.equal(full.position_guide.reason, '水溫站穩主升區且廣度擴張');
  assert.equal(full.position_guide.capitulation_override, true);
  assert.equal(full.position_guide.override_note, '投降抄底啟動');

  // Legacy API without position_guide returns null & renders empty string silently
  const legacy = fn.normalizePulseApi({ temperature: 50, temp_ema3: 48, stage: 'fade' });
  assert.equal(legacy.position_guide, null);
  assert.equal(fn.buildPositionGuideStripHtml(legacy.position_guide), '');

  // Malformed position_guide ignored gracefully
  const bad = fn.normalizePulseApi({ temperature: 50, position_guide: ['bad'] });
  assert.equal(bad.position_guide, null);
  assert.equal(fn.buildPositionGuideStripHtml({}), '');
});

test('v7.13 buildPulseSummaryHtml renders position_guide traffic-light strip and escapes XSS payloads', () => {
  const pulse = fn.normalizePulseApi({
    temperature: 34.0,
    temp_ema3: 36.2,
    stage: 'fade',
    position_guide: {
      tier: 'red',
      label: '警戒空手',
      pct_label: '0-20% <script>alert(1)</script>',
      max_slots: 0,
      reason: '廣度急凍 <img src=x onerror=alert(2)>',
      capitulation_override: true,
      override_note: '觀察反彈 <b>ok</b>',
    },
  });
  const html = fn.buildPulseSummaryHtml(pulse, { sectorAttr: 'data-cockpit-sector' });
  assert.ok(html.includes('🚦 建議倉位：'));
  assert.ok(html.includes('最多 <strong class="tabular-nums">0</strong> 檔'));
  assert.ok(html.includes('bg-rose-500/15'));
  assert.ok(html.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));
  assert.ok(html.includes('&lt;img src=x onerror=alert(2)&gt;'));
  assert.ok(html.includes('&lt;b&gt;ok&lt;/b&gt;'));
  assert.equal(html.includes('<script>'), false);
  assert.equal(html.includes('<img src=x'), false);
});

test('v7.13 manifest sync and red-line invariants (6 tabs, 12 cols, 12+1 keys, zero onclick/dialogs)', () => {
  const manifest = JSON.parse(fs.readFileSync(path.resolve(__dirname, '..', 'manifest.json'), 'utf-8'));
  assert.ok(manifest.name.includes('v8.2.1'), `Expected v8.2.1 in manifest.json name, got ${manifest.name}`);
  assert.equal((HTML.match(/class="nav-tab\s/g) || []).length, 6);
  const scrHead = HTML.match(/<section id="view-screener"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
  assert.equal((scrHead[1].match(/<th\b/g) || []).length, 12);
  assert.equal(fn.FULL_BACKUP_CORE_KEYS.length, 12);
  assert.equal(/\bonclick\s*=/i.test(HTML), false);
  assert.equal(/\b(?:alert|confirm|prompt)\s*\(/i.test(SCRIPT_SRC), false);
  assert.ok(SCRIPT_SRC.includes('data-atr-mult="pct_20"'));
  assert.ok(SCRIPT_SRC.includes('data-atr-mult="pct_15"'));
  assert.ok(SCRIPT_SRC.includes("val: 'pit_basic'"));
  assert.ok(SCRIPT_SRC.includes('calcTop4ToxicDumpRisk'));
});

// ==================== 20. v7.14 MACD GOLD CROSS & TECHNICAL FILTERS ====================
test('v7.14 macd_gold and macd_gold_above0 match day-1 green-to-red flips and degrade safely on missing fields', () => {
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: -0.15, macdOsc: 0.08, macdDif: -0.4 }, 'macd_gold'), true);
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: 0.0, macdOsc: 0.01, macdDif: 0.2 }, 'macd_gold'), true);
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: 0.05, macdOsc: 0.2, macdDif: 0.5 }, 'macd_gold'), false); // Day 2 red bar
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: -0.2, macdOsc: -0.05, macdDif: -0.3 }, 'macd_gold'), false); // Still green
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: null, macdOsc: 0.1 }, 'macd_gold'), false); // Legacy stocks.json

  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: -0.1, macdOsc: 0.12, macdDif: 0.35 }, 'macd_gold_above0'), true);
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: -0.1, macdOsc: 0.12, macdDif: 0.0 }, 'macd_gold_above0'), false);
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: -0.1, macdOsc: 0.12, macdDif: -0.05 }, 'macd_gold_above0'), false);
  assert.equal(fn.matchesPatternCondition({ macdPrevOsc: -0.1, macdOsc: 0.12, macdDif: null }, 'macd_gold_above0'), false);
});

test('v7.14 kd_gold_low checks true day-1 low cross with prevK9/prevD9 and falls back gracefully on legacy data', () => {
  // True cross: yesterday K<=D, today K>D and K<35
  assert.equal(fn.matchesPatternCondition({ prevK9: 20, prevD9: 25, k9: 28, d9: 26 }, 'kd_gold_low'), true);
  assert.equal(fn.matchesPatternCondition({ prevK9: 25, prevD9: 25, k9: 30, d9: 27 }, 'kd_gold_low'), true);
  // Yesterday already K>D, today still K>D -> must NOT trigger false positive
  assert.equal(fn.matchesPatternCondition({ prevK9: 26, prevD9: 24, k9: 32, d9: 27 }, 'kd_gold_low'), false);
  // Overheated K>=35 -> false
  assert.equal(fn.matchesPatternCondition({ prevK9: 30, prevD9: 32, k9: 36, d9: 34 }, 'kd_gold_low'), false);
  // Legacy fallback (missing prevK9/prevD9)
  assert.equal(fn.matchesPatternCondition({ k9: 28, d9: 24 }, 'kd_gold_low'), true);
  assert.equal(fn.matchesPatternCondition({ k9: 40, d9: 30 }, 'kd_gold_low'), false);
  assert.equal(fn.matchesPatternCondition({ k9: null, d9: 20 }, 'kd_gold_low'), false);
});

test('v7.14 above_ma60 and ma_bull_4 enforce strict season-line and 4-MA alignment rules', () => {
  assert.equal(fn.matchesPatternCondition({ close: 105, ma60: 100 }, 'above_ma60'), true);
  assert.equal(fn.matchesPatternCondition({ close: 100, ma60: 100 }, 'above_ma60'), false);
  assert.equal(fn.matchesPatternCondition({ close: 105, ma60: 0 }, 'above_ma60'), false);
  assert.equal(fn.matchesPatternCondition({ close: 105, ma60: null }, 'above_ma60'), false);

  assert.equal(fn.matchesPatternCondition({ ma5: 110, ma10: 105, ma20: 100, ma60: 95 }, 'ma_bull_4'), true);
  assert.equal(fn.matchesPatternCondition({ ma5: 110, ma10: 105, ma20: 100, ma60: 100 }, 'ma_bull_4'), false);
  assert.equal(fn.matchesPatternCondition({ ma5: 110, ma10: 105, ma20: 100, ma60: 0 }, 'ma_bull_4'), false);
  assert.equal(fn.matchesPatternCondition({ ma5: null, ma10: 105, ma20: 100, ma60: 95 }, 'ma_bull_4'), false);
});

test('v7.14 new_high_20 and vol_surge_15 filter strictly and tolerate missing fields', () => {
  assert.equal(fn.matchesPatternCondition({ isNewHigh20: true }, 'new_high_20'), true);
  assert.equal(fn.matchesPatternCondition({ isNewHigh20: false }, 'new_high_20'), false);
  assert.equal(fn.matchesPatternCondition({}, 'new_high_20'), false);

  assert.equal(fn.matchesPatternCondition({ volRatioDays: 5, volRatio: 1.5 }, 'vol_surge_15'), true);
  assert.equal(fn.matchesPatternCondition({ volRatioDays: 3, volRatio: 2.3 }, 'vol_surge_15'), true);
  assert.equal(fn.matchesPatternCondition({ volRatioDays: 2, volRatio: 3.0 }, 'vol_surge_15'), false); // Insufficient history
  assert.equal(fn.matchesPatternCondition({ volRatioDays: 5, volRatio: 1.49 }, 'vol_surge_15'), false);
  assert.equal(fn.matchesPatternCondition({}, 'vol_surge_15'), false);
});

test('v7.14 buildDetailTechBadgesHtml prioritizes zero-axis MACD and 60-day new high cleanly', () => {
  const bBothHigh = fn.buildDetailTechBadgesHtml({
    macdPrevOsc: -0.2, macdOsc: 0.1, macdDif: 0.5, isNewHigh20: true, isNewHigh60: true,
  });
  assert.ok(bBothHigh.includes('✨ MACD零軸上金叉'));
  assert.equal(bBothHigh.includes('✨ MACD綠轉紅'), false);
  assert.ok(bBothHigh.includes('🏔️ 創60日高'));
  assert.equal(bBothHigh.includes('🏔️ 創20日高'), false);

  const bBelow0And20 = fn.buildDetailTechBadgesHtml({
    macdPrevOsc: -0.2, macdOsc: 0.1, macdDif: -0.1, isNewHigh20: true, isNewHigh60: false,
  });
  assert.ok(bBelow0And20.includes('✨ MACD綠轉紅'));
  assert.ok(bBelow0And20.includes('🏔️ 創20日高'));

  assert.equal(fn.buildDetailTechBadgesHtml({}), '');
  assert.equal(fn.buildDetailTechBadgesHtml(null), '');
});

test('v7.14 pattern filter options and red-line invariants (6 tabs, 12 cols, 12+1 keys)', () => {
  const vals = new Set([...fn.PATTERN_FILTER_OPTIONS.map((o) => o.value)]);
  for (const v of ['macd_gold', 'macd_gold_above0', 'kd_gold_low', 'above_ma60', 'ma_bull_4', 'new_high_20', 'vol_surge_15']) {
    assert.ok(vals.has(v), `Missing pattern option ${v}`);
  }
  const kdOpt = fn.PATTERN_FILTER_OPTIONS.find((o) => o.value === 'kd_gold_low');
  assert.equal(kdOpt.label, '低檔 KD 真金叉（今日K穿D且K<35）');
  assert.equal((HTML.match(/class="nav-tab\s/g) || []).length, 6);
  const scrHead = HTML.match(/<section id="view-screener"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
  assert.equal((scrHead[1].match(/<th\b/g) || []).length, 12);
  assert.equal(fn.FULL_BACKUP_CORE_KEYS.length, 12);
  assert.equal(/\bonclick\s*=/i.test(HTML), false);
  assert.equal(/\b(?:alert|confirm|prompt)\s*\(/i.test(SCRIPT_SRC), false);
});

// ==================== 21. v8.0 QUIET LUXURY DESIGN SYSTEM & PROGRESSIVE DISCLOSURE ====================
test('v8.0 Quiet Luxury dual-theme tokens, Google Fonts, color-scheme meta, dvh modals, and zero gradients', () => {
  assert.ok(/<html[^>]*class="[^"]*\bql-theme\b/.test(HTML), 'Expected ql-theme class on <html>');
  assert.ok(/<meta name="color-scheme" content="light dark" \/>/.test(HTML), 'Expected color-scheme meta');
  assert.ok(/<meta id="themeColorMeta" name="theme-color" content="#090A0D" \/>/.test(HTML), 'Expected dynamic themeColorMeta');
  for (const token of ['--ql-bg: #F6F5F1', '--ql-surface: #FFFFFF', '--ql-cta-bg: #141518', '--ql-bg: #090A0D', '--ql-surface: #111318', '--ql-cta-bg: #F3F2EE']) {
    assert.ok(HTML.includes(token), `Missing design token ${token}`);
  }
  for (const font of ['Inter', 'Noto+Sans+TC', 'JetBrains+Mono']) {
    assert.ok(HTML.includes(font), `Missing Google Font ${font}`);
  }
  assert.ok(HTML.includes('scrollbar-color: var(--ql-scroll-thumb) transparent;'), 'Missing standard scrollbar-color');
  assert.ok(HTML.includes('@supports not (scrollbar-color: auto)'), 'Missing scrollbar fallback');
  assert.ok(HTML.includes('max-height: 90dvh;'), 'Missing 90dvh modal height');
  assert.ok(HTML.includes('height: 100dvh;'), 'Missing 100dvh drawer height');
  assert.equal(/bg-gradient-/.test(HTML), false, 'Unexpected leftover bg-gradient- utility');
  const manifest = JSON.parse(fs.readFileSync(path.resolve(__dirname, '..', 'manifest.json'), 'utf-8'));
  assert.equal(manifest.background_color, '#090A0D');
  assert.equal(manifest.theme_color, '#090A0D');
});

test('v8.0 #advancedFilters defaults hidden and loadCockpitCollapsedPref auto-collapses on mobile with sessionStorage override', () => {
  assert.ok(/<div id="advancedFilters"[^>]*class="[^"]*\bhidden\b/.test(HTML), 'Expected #advancedFilters hidden by default');
  assert.ok(/<button[^>]*id="toggleAdvancedBtn"[^>]*aria-expanded="false"[^>]*aria-controls="advancedFilters"/.test(HTML), 'Expected #toggleAdvancedBtn aria-expanded="false"');
  assert.ok(HTML.includes('id="advToggleLabel">展開進階參數</span>'), 'Expected default label 展開進階參數');

  const loadCode = extractDecl(SCRIPT_SRC, 'function', 'loadCockpitCollapsedPref');
  const runPref = (innerWidth, saved) => {
    const store = new Map();
    if (saved !== null) store.set('tw_cockpit_collapsed', saved);
    const ctx = {
      COCKPIT_COLLAPSED_SESSION_KEY: 'tw_cockpit_collapsed',
      state: { cockpitCollapsed: false },
      window: { innerWidth },
      sessionStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null) }
    };
    vm.runInNewContext(`${loadCode}; loadCockpitCollapsedPref();`, ctx);
    return ctx.state.cockpitCollapsed;
  };
  assert.equal(runPref(375, null), true, 'Mobile (<640px) should collapse cockpit by default');
  assert.equal(runPref(1280, null), false, 'Desktop (>=640px) should expand cockpit by default');
  assert.equal(runPref(375, '0'), false, 'sessionStorage="0" should override mobile default collapse');
  assert.equal(runPref(1280, '1'), true, 'sessionStorage="1" should override desktop default expand');
});

test('v8.0 red-line invariants preserved (6 tabs, 12 cols, 12+1 keys, privacy meta, zero onclick/dialogs/sizing)', () => {
  assert.equal((HTML.match(/class="nav-tab\s/g) || []).length, 6);
  assert.equal((HTML.match(/class="nav-tab-mobile\s/g) || []).length, 6);
  const scrHead = HTML.match(/<section id="view-screener"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
  assert.equal((scrHead[1].match(/<th\b/g) || []).length, 12);
  assert.equal(fn.FULL_BACKUP_CORE_KEYS.length, 12);
  assert.ok(SCRIPT_SRC.includes("'tw_v75_alerts'"));
  assert.ok(HTML.includes('noindex, nofollow'));
  assert.ok(HTML.includes('name="referrer" content="no-referrer"'));
  assert.equal(/\bonclick\s*=/i.test(HTML), false);
  assert.equal(/\b(?:alert|confirm|prompt)\s*\(/i.test(SCRIPT_SRC), false);
  const cockpitStart = SCRIPT_SRC.indexOf('v7.9 PROP-DESK COCKPIT');
  const toastIdx = SCRIPT_SRC.indexOf('function showToast', cockpitStart);
  const cockpitSlice = SCRIPT_SRC.slice(cockpitStart, toastIdx);
  for (const banned of ['建議買進張數', '建議張數', '買進張數']) {
    assert.equal(cockpitSlice.includes(banned), false, `Forbidden sizing wording: ${banned}`);
  }
});

// ==================== 22. v8.1 TRADING COACH REVIEW PROMPT ====================
test('v8.1 buildTradingCoachPrompt hides all money/capital/lot values when hideMoney=true', () => {
  const coachCode = extractDecl(SCRIPT_SRC, 'function', 'buildTradingCoachPrompt');
  const ctx = {};
  vm.runInNewContext(`${coachCode}; this.build = buildTradingCoachPrompt;`, ctx);
  const sampleRecords = [
    { date: '2026-12-01', exitDate: '2026-12-04', code: '2330', name: '台積電', strat: '首根漲停', lots: 3, roi: 8.5, pnl: 255000, isClosed: true, memo: '突破追進後分批停利' },
    { date: '2026-12-02', exitDate: '2026-12-03', code: '3026', name: '禾伸堂', strat: '放量轉強', lots: 5, roi: -4.2, pnl: -24500, isClosed: true, memo: '跌破5MA停損' },
    { date: '2026-12-08', exitDate: '', code: '4979', name: '華星光', strat: 'VIP合買', lots: 2, roi: 2.1, pnl: 8200, isClosed: false, memo: '續抱觀察' }
  ];
  const prompt = ctx.build(sampleRecords, { initialCap: 1500000, realizedPnl: 230500, openPnl: 8200 }, { source: 'journal', hideMoney: true, monthLabel: '2026-12', pulseSummary: '中性偏多／建議倉位 60%' });
  assert.ok(prompt.length > 200);
  // Zero real money / capital / lots leakage
  for (const leaked of ['1,500,000', '1500000', '255,000', '255000', '24,500', '24500', '230,500', '8,200', '3張', '5張', '2張', '損益金額', '初始本金']) {
    assert.equal(prompt.includes(leaked), false, `Privacy leak detected: ${leaked}`);
  }
  assert.ok(prompt.includes('+8.50%'));
  assert.ok(prompt.includes('-4.20%'));
  assert.ok(prompt.includes('盈虧比（Payoff Ratio）'));
  assert.ok(prompt.includes('最大連虧筆數：1 筆'));
  assert.ok(prompt.includes('盤勢背景參考：中性偏多／建議倉位 60%'));
});

test('v8.1 buildTradingCoachPrompt includes real PnL, capital, and lots when hideMoney=false', () => {
  const coachCode = extractDecl(SCRIPT_SRC, 'function', 'buildTradingCoachPrompt');
  const ctx = {};
  vm.runInNewContext(`${coachCode}; this.build = buildTradingCoachPrompt;`, ctx);
  const sampleRecords = [
    { date: '2026-12-01', exitDate: '2026-12-05', code: '6213', name: '聯茂', strat: 'VIP合買', lots: 2, roi: 9.2, pnl: 21500, isClosed: true, memo: '波段續抱出場' }
  ];
  const prompt = ctx.build(sampleRecords, { initialCap: 1000000, realizedPnl: 21500, openPnl: 0 }, { source: 'paper', hideMoney: false, monthLabel: '全部' });
  assert.ok(prompt.includes('模擬倉（Paper Trading）'));
  assert.ok(prompt.includes('初始本金：1,000,000元'));
  assert.ok(prompt.includes('已實現損益：+21,500元'));
  assert.ok(prompt.includes('2張'));
  assert.ok(prompt.includes('+21,500元'));
});

test('v8.1 buildTradingCoachPrompt returns empty string for empty records', () => {
  const coachCode = extractDecl(SCRIPT_SRC, 'function', 'buildTradingCoachPrompt');
  const ctx = {};
  vm.runInNewContext(`${coachCode}; this.build = buildTradingCoachPrompt;`, ctx);
  assert.equal(ctx.build([], {}, { source: 'journal', hideMoney: true }), '');
  assert.equal(ctx.build(null, {}, { source: 'paper', hideMoney: true }), '');
});

test('v8.1 coach prompt contains 6 chapters, 3 charts, cross-AI protocol, DOM controls, and zero new localStorage keys', () => {
  const coachCode = extractDecl(SCRIPT_SRC, 'function', 'buildTradingCoachPrompt');
  const ctx = {};
  vm.runInNewContext(`${coachCode}; this.build = buildTradingCoachPrompt;`, ctx);
  const prompt = ctx.build([{ date: '2026-12-10', code: '2330', name: '台積電', strat: '首根漲停', roi: 5.0, isClosed: true, memo: '測試' }], {}, { source: 'journal', hideMoney: true });
  for (const needle of [
    '① 本期績效總評與真實盈虧歸因',
    '② 各策略期望值分組',
    '③ 行為與心理破綻診斷',
    '④ 持有週期與時間節奏分析',
    '⑤ 毒舌風控官 3 個最燒錢壞習慣',
    '⑥ 下個月 3 條可量化執行的交易紀律紅線',
    '① 累計報酬率曲線與回撤圖',
    '② 各策略勝率 × 期望值雙軸對比圖',
    '③ 單筆報酬分佈直方圖',
    'Claude Artifacts',
    'Gemini Canvas',
    'ChatGPT',
    'Quiet Luxury'
  ]) {
    assert.ok(prompt.includes(needle), `Missing coach prompt section: ${needle}`);
  }
  assert.ok(/<input[^>]*id="tjCoachPrivacyCheck"[^>]*type="checkbox"[^>]*checked/.test(HTML), 'Missing default-checked #tjCoachPrivacyCheck');
  assert.ok(HTML.includes('id="tjCopyCoachPromptBtn"'), 'Missing #tjCopyCoachPromptBtn');
  assert.ok(HTML.includes('id="ppCopyCoachPromptBtn"'), 'Missing #ppCopyCoachPromptBtn');
  assert.equal(SCRIPT_SRC.includes('localStorage.setItem') && /localStorage\.setItem\([^)]*coach/i.test(SCRIPT_SRC), false, 'Privacy checkbox must not persist to localStorage');
  assert.equal((HTML.match(/class="nav-tab\s/g) || []).length, 6);
  const scrHead = HTML.match(/<section id="view-screener"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
  assert.equal((scrHead[1].match(/<th\b/g) || []).length, 12);
  assert.equal(fn.FULL_BACKUP_CORE_KEYS.length, 12);
  assert.equal(/\bonclick\s*=/i.test(HTML), false);
  assert.equal(/\b(?:alert|confirm|prompt)\s*\(/i.test(SCRIPT_SRC), false);
});

// ==================== 23. v8.2 CROSS-SITE TENSION DETECTOR ====================
function loadTensionFn() {
  const code = [
    extractDecl(SCRIPT_SRC, 'const', 'BROKER_HQ_NAMES'),
    extractDecl(SCRIPT_SRC, 'function', 'normalizeBrokerRole'),
    extractDecl(SCRIPT_SRC, 'function', 'isEtf'),
    extractDecl(SCRIPT_SRC, 'function', 'calcVipPurity'),
    extractDecl(SCRIPT_SRC, 'function', 'calcCrossSiteTension'),
  ].join('\n');
  const ctx = {};
  vm.runInNewContext(`${code}; this.calc = calcCrossSiteTension;`, ctx);
  return ctx.calc;
}

test('v8.2 calcCrossSiteTension detects bullWake with all 4 gates and ignition triggers', () => {
  const calc = loadTensionFn();
  const baseStock = {
    code: '2330', name: '台積電', market: 'TWSE', sector: '半導體業',
    rsRating: 68, distMa20Pct: 3.5, close: 1050, ma20: 1015,
    volRatio: 1.5, changePct: 2.1, macdPrevOsc: -0.2, macdOsc: 0.4,
    vipBuyBrokers: [{ name: '摩根士丹利', role: '外資券商', net: 800 }],
  };
  const baseFund = { verdict: 1, vp: 22, rm: 0, ry: 28.5, fl: 64, db: 0, hasCb: false, hasSpo: false, seps: 0, seas: 1 };
  const res = calc(baseStock, baseFund, false);
  assert.equal(res.bullWake, true);
  assert.equal(res.bearCrack, false);
  assert.ok(res.bullReasons.some((r) => r.includes('真業績領先')));
  assert.ok(res.bullReasons.some((r) => r.includes('淡季不淡')));
  assert.ok(res.bullReasons.some((r) => r.includes('MACD 綠轉紅金叉')));

  // Fail gate: valuation too expensive (vp > 30)
  assert.equal(calc(baseStock, { ...baseFund, vp: 31 }, false).bullWake, false);
  // Fail gate: revenue growth too low (ry < 15)
  assert.equal(calc(baseStock, { ...baseFund, ry: 14.9 }, false).bullWake, false);
  // Fail gate: hard mine (rm > 0)
  assert.equal(calc(baseStock, { ...baseFund, rm: 4 }, false).bullWake, false);
  // Fail gate: pure day-trade heavy
  const dtStock = { ...baseStock, vipBuyBrokers: [{ name: '凱基-台北', role: '純隔日沖', net: 900 }] };
  assert.equal(calc(dtStock, baseFund, false).bullWake, false);
  // Fail gate: no ignition trigger
  const noIgn = { ...baseStock, macdPrevOsc: 0.5, macdOsc: 0.6, volRatio: 0.9, bbWidthPct: 25, isNewHigh20: false, vipBuyBrokers: [] };
  assert.equal(calc(noIgn, baseFund, false).bullWake, false);
});

test('v8.2 calcCrossSiteTension rejects overextended chasing (RS 90 or distMa20Pct > 12) from bullWake', () => {
  const calc = loadTensionFn();
  const s = {
    code: '2454', name: '聯發科', market: 'TWSE', sector: '半導體業',
    rsRating: 90, distMa20Pct: 4.0, close: 1300, ma20: 1250,
    volRatio: 1.8, changePct: 3.0, macdPrevOsc: -0.1, macdOsc: 0.5,
    vipBuyBrokers: [],
  };
  const f = { verdict: 1, vp: 18, rm: 0, ry: 30, fl: 0 };
  assert.equal(calc(s, f, false).bullWake, false, 'RS 90 must not trigger bullWake');
  assert.equal(calc({ ...s, rsRating: 70, distMa20Pct: 12.5 }, f, false).bullWake, false, 'distMa20Pct > 12 must not trigger bullWake');
  assert.equal(calc({ ...s, rsRating: 44 }, f, false).bullWake, false, 'RS < 45 must not trigger bullWake');
  assert.equal(calc({ ...s, rsRating: 84, distMa20Pct: 12.0 }, f, false).bullWake, true, 'Boundary RS 84 & dist 12 should pass');
});

test('v8.2 calcCrossSiteTension bearCrack requires >=2 cracks and never triggers on standalone CB (fl & 4)', () => {
  const calc = loadTensionFn();
  const hotStock = {
    code: '6213', name: '聯茂', market: 'TWSE', sector: '電子零組件業',
    rsRating: 88, isNewHigh20: true, changePct: 6.2,
    vipBuyBrokers: [],
  };
  // Standalone CB at high vp=80 -> ONLY 1 crack -> MUST NOT trigger bearCrack
  const cbOnly = calc(hotStock, { verdict: 2, vp: 80, rm: 0, ry: 10, fl: 4 }, false);
  assert.equal(cbOnly.crackCount, 1);
  assert.equal(cbOnly.bearCrack, false, 'Standalone CB must never trigger bearCrack');

  // CB + SPO (2 cracks) -> MUST trigger bearCrack
  const cbAndSpo = calc(hotStock, { verdict: 2, vp: 80, rm: 0, ry: 10, fl: 12 }, false);
  assert.equal(cbAndSpo.crackCount, 2);
  assert.equal(cbAndSpo.bearCrack, true);
  assert.ok(cbAndSpo.bearReasons.some((r) => r.includes('現增撥券')));
  assert.ok(cbAndSpo.bearReasons.some((r) => r.includes('流通 CB')));

  // Air verdict + rm bitmask (2 cracks)
  const airAndRm = calc(hotStock, { verdict: 5, vp: 90, rm: 5, ry: -5, fl: 0 }, false);
  assert.equal(airAndRm.bearCrack, true);
  assert.ok(airAndRm.bearReasons.some((r) => r.includes('現金流')));
  assert.ok(airAndRm.bearReasons.some((r) => r.includes('高設質')));
  assert.ok(airAndRm.bearReasons.some((r) => r.includes('純籌碼空氣局')));
});

test('v8.2 calcCrossSiteTension lowers bearCrack RS threshold from 85 to 80 in bear regime', () => {
  const calc = loadTensionFn();
  const s = {
    code: '3231', name: '緯創', market: 'TWSE', sector: '電腦及週邊設備業',
    rsRating: 82, isNewHigh20: false, isLimitUp: false, changePct: 1.5,
    vipBuyBrokers: [{ name: '凱基-台北', role: 'day_trade', net: 900 }],
  };
  const f = { verdict: 5, vp: 88, rm: 0, ry: -2, fl: 0 };
  assert.equal(calc(s, f, false).bearCrack, false, 'RS 82 in bull/sideways should not pass condA');
  assert.equal(calc(s, f, true).bearCrack, true, 'RS 82 in bear regime should trigger condA + 2 cracks');
});

test('v8.2 calcCrossSiteTension degrades gracefully on ETF or missing fundRec', () => {
  const calc = loadTensionFn();
  const etf = { code: '0050', name: '元大台灣50', market: 'TWSE', sector: 'ETF', rsRating: 90, changePct: 6 };
  const f = { verdict: 5, vp: 95, rm: 3, ry: -10, fl: 8 };
  assert.deepEqual(JSON.parse(JSON.stringify(calc(etf, f, true))), { bullWake: false, bearCrack: false, bullReasons: [], bearReasons: [], crackCount: 0 });
  const normal = { code: '2330', name: '台積電', market: 'TWSE', sector: '半導體業', rsRating: 70 };
  assert.deepEqual(JSON.parse(JSON.stringify(calc(normal, null, false))), { bullWake: false, bearCrack: false, bullReasons: [], bearReasons: [], crackCount: 0 });
});

test('v8.2 tension DOM hooks, filter options, and red-line invariants', () => {
  const vals = new Set([...fn.PATTERN_FILTER_OPTIONS.map((o) => o.value)]);
  assert.ok(vals.has('tension_bull_wake'), 'Missing tension_bull_wake option');
  assert.ok(vals.has('tension_bear_crack'), 'Missing tension_bear_crack option');
  assert.ok(HTML.includes("val: 'tension_bull_wake'"), 'Missing bullWake capsule in #fourDimGateBar');
  assert.ok(HTML.includes("val: 'tension_bear_crack'"), 'Missing bearCrack capsule in #fourDimGateBar');
  assert.ok(HTML.includes('dTensionBullStrip'), 'Missing dTensionBullStrip in detail drawer');
  assert.ok(HTML.includes('dTensionBearStrip'), 'Missing dTensionBearStrip in detail drawer');
  assert.ok(HTML.includes('⚡ 高檔撕裂（點詳情檢視）'), 'Missing smart-order bearCrack badge');
  assert.equal((HTML.match(/class="nav-tab\s/g) || []).length, 6);
  const scrHead = HTML.match(/<section id="view-screener"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
  assert.equal((scrHead[1].match(/<th\b/g) || []).length, 12);
  assert.equal(fn.FULL_BACKUP_CORE_KEYS.length, 12);
  assert.equal(/\bonclick\s*=/i.test(HTML), false);
  assert.equal(/\b(?:alert|confirm|prompt)\s*\(/i.test(SCRIPT_SRC), false);
});

// ==================== 24. v8.2.1 FIVE-SITE BAR, INDUSTRY ATLAS & PDF SANDBOX ====================
test('v8.2.1 ecoSwitcherBar includes 5th research site tw-industry-atlas with safe link attrs', () => {
  const ecoMatch = HTML.match(/<header[\s\S]*?(<div id="ecoSwitcherBar"[\s\S]*?<\/div>\s*<\/div>)[\s\S]*?<nav class="hidden md:flex/);
  assert.ok(ecoMatch, 'Expected #ecoSwitcherBar inside <header>');
  const ecoHtml = ecoMatch[1];
  assert.ok(ecoHtml.includes('🗺️ 產業圖譜'), 'Expected 🗺️ 產業圖譜 label');
  assert.ok(/href="https:\/\/traderdreamk\.github\.io\/tw-industry-atlas\/"[^>]*target="_blank"[^>]*rel="noopener noreferrer"/.test(ecoHtml), 'Missing safe link to tw-industry-atlas');
  assert.ok(ecoHtml.includes('台股五站生態鏈 · 免費公開資料'), 'Expected 5-site caption');
});

test('v8.2.1 openDetail cross-site links include safe tw-industry-atlas upstream/downstream button', () => {
  assert.ok(SCRIPT_SRC.includes('https://traderdreamk.github.io/tw-industry-atlas/?tab=stock&stock=${encCode}'), 'Missing tw-industry-atlas stock deep-link');
  assert.ok(SCRIPT_SRC.includes('🗺️ 產業上下游'), 'Missing 🗺️ 產業上下游 button label');
});

test('v8.2.1 buildTradingCoachPrompt enforces SVG-only light paper PDF sandbox guardrails', () => {
  const coachCode = extractDecl(SCRIPT_SRC, 'function', 'buildTradingCoachPrompt');
  const ctx = {};
  vm.runInNewContext(`${coachCode}; this.build = buildTradingCoachPrompt;`, ctx);
  const prompt = ctx.build([{ date: '2027-01-04', code: '2355', name: '敬鵬', strat: '首根漲停', roi: 4.5, isClosed: true, memo: '跨年檢視' }], {}, { source: 'journal', hideMoney: true });
  for (const needle of [
    '預設白底黑字＋深淺主題切換鈕',
    '原生高解析度內嵌 `<svg>`',
    'iframe',
    'https://traderdreamk.github.io/tw-fundamental-lab/report-pdf.html',
  ]) {
    assert.ok(prompt.includes(needle), `Missing PDF guardrail clause: ${needle}`);
  }
  assert.equal(/\b(?:alert|confirm|prompt)\s*\(/i.test(SCRIPT_SRC), false);
});

