# 台股智選 TW-Screener — 專案記憶與交接文件 (`PROJECT_MEMORY.md`)

> **最後更新**：2026-12-09（目前上線版本：**v6.7**）  
> **定位**：100% 免費（`$0/月`）、全自動更新的台股盤後選股、籌碼分點與長線存股個人研究工具（純靜態前端 + GitHub Actions 定時排程 + 每日稀缺資料壓縮冷備份）。  
> **給未來新對話視窗／協作 AI 的用途**：換新視窗或長對話壓縮後，先讀完此檔即可完整掌握設計原則、不可更動的本機存檔鍵名、排程結構、每日冷備份 `data/archive/` 格式與歷史踩坑紀錄，避免誤刪功能或重犯舊錯。*(本檔隨每次改版同步更新，不含任何帳號密碼、API 金鑰或個人持股隱私。)*

## 1. 專案基本資訊與部署習慣

- **儲存庫**：`traderdreamk/tw-stock-screener`（Public，GitHub Pages 部署於 `https://traderdreamk.github.io/tw-stock-screener/`）
- **使用定位**：個人與親友少量自用（非商業營運；已啟用 `noindex` 與 `robots.txt` 防搜尋引擎收錄）。
- **使用者工作流與溝通偏好**：
  - 語言：繁體中文（台灣），白話直覺、少資工術語。
  - **上傳方式**：使用 **GitHub Desktop**（Windows）。
    - **重要提醒**：因 GitHub Actions 每天會自動 commit `data/` 到 `main`，每次本機貼上新版檔案前**務必先按 `Fetch origin` → `Pull origin`**。
    - 貼上檔案時先在 `tw-stock-screener` 最外層空白處點一下，避免誤貼進子資料夾。
    - **每次打包原則**：壓縮包一律維持「解壓後可直接貼進專案最外層覆蓋」的目錄結構，**不覆蓋 `data/`**（除非刻意提供初次種子檔），並**同步附上最新 `PROJECT_MEMORY.md`**。

## 2. 核心設計鐵律（改版不可破壞）

1. **零費用架構（`$0/月`）**：只使用免金鑰官方 OpenAPI（TWSE / TPEx / TAIFEX / TDCC / MOPS）、公開財經 RSS、公開報價與靜態 CDN。
2. **嚴格台灣配色與單位**：**紅漲綠跌**（`tw-up` / `rose-*` 為漲、賺、淨買超；`tw-down` / `emerald-*` 為跌、賠、淨賣超）；單位明確標示 `張`（1 張 = 1,000 股）、`股`、`億`、`口`。
3. **雙工作流視覺隔離**：
   - 頂部導覽列固定 **6 個分頁 + 右側 `重訊新聞` 按鈕**，**必須維持在桌面版單行顯示**，不可把新功能硬塞成第 7、第 8 個頂部分頁（新功能優先放子分頁、卡片或抽屜）。
   - 左側短線動能區：`動能選股`、`VIP 分點`（解除 21 家綁定，目前 27 家分三大板塊：外資券商 5／波段型分點 3／隔日沖 19，預設重押門檻 `≥ 500 張`）、`自選`（內含 3 子分頁：`自選觀察名單` / `交易日誌・績效` / `模擬倉・濾網驗證`）、`統計`。
   - 中間分隔線 `|`。
   - 右側獨立長線存股區：`ETF 存股`、`現股存股・攤平`（內含 `均價攤平・解套` / `現股存股排行` / `我的持股帳本`）。
4. **前端安全與相容規範**：
   - **禁止使用 `alert()` / `confirm()` / `prompt()`**（一律改用頁內 Modal 或 2 步按鈕確認）。
   - 所有 `localStorage` 讀寫必須包在 `try/catch` 內。
   - 剪貼簿複製須提供 `document.execCommand('copy')` 備援。
   - 所有 Chart.js 畫布容器必須有固定高度（如 `h-52` / `h-56` / `h-64` / `h-72`）並設 `maintainAspectRatio: false`。
   - **隱私規範**：保留 `<meta name="robots" content="noindex, nofollow, noarchive, nosnippet" />`、`<meta name="googlebot" content="noindex, nofollow, noarchive" />`、`<meta name="referrer" content="no-referrer" />`、`robots.txt`（`Disallow: /`），且所有 `target="_blank"` 外連皆帶 `rel="noopener noreferrer"`；**不要**在前端介面放置連往 GitHub 後台／Actions 的按鈕。
   - 內建集團／題材分類須明確標註為**編輯參考分類（非交易所官方分類）**；所有盤後訊號與模擬績效皆以客觀研究參考語氣呈現。

## 3. 檔案架構與外部 CDN

| 路徑 | 角色 | 備註 |
| :--- | :--- | :--- |
| `index.html` | 單檔完整前端（v6.7） | 8,283 行 / 597 KB，含離線示範預覽資料（無後端時仍可正常開啟預覽） |
| `scripts/fetch_twse.py` | 每日盤後＋總經＋新聞＋冷備份主抓取腳本（v6.7） | 3,070 行 / 140 KB；27 家 VIP 分點（外資 5／波段 3／隔日沖 19）；CLI 支援 `--news-only`、`--macro-only`、`--archive`、`--archive-only`、`--force-archive` |
| `scripts/backfill_history.py` | 一次性歷史日 K 線回補工具 | 可於 Actions 手動輸入 `backfill_days`（30 / 60 / 90） |
| `.github/workflows/daily-fetch.yml` | 主排程（早報＋盤後價量／法人／期權／21分點／融資／21:30 冷備份） | 平日 5 班；手動模式支援 `full` / `news_only` / `macro_only` / `archive_only` |
| `.github/workflows/news-refresh.yml` | 獨立輕量新聞自動更新排程 | 平日每 2 小時＋週末 3 次；與主排程共用 `concurrency` 防撞檔 |
| `robots.txt` | 阻擋搜尋引擎爬蟲收錄 | `User-agent: *` / `Disallow: /` |
| `PROJECT_MEMORY.md` | 本交接記憶文件 | 每次改版同步更新 |

### `data/` 自動產生資料檔
- **前端讀取（6 檔）**：`stocks.json`、`brokers.json`、`history.json`（v2 索引格式，滾動最多 90 日 OHLCV）、`macro.json`（總經／期權／美股隔夜，滾動最多 60 日）、`news.json`（近 7 日 MOPS 官方重訊＋公開財經 RSS）、`backtest.json`（21 分點 T+1 勝率回測）。
- **後端滾動快取（2 檔）**：`chips_history.json`（20 日法人／VIP 連買統計）、`tdcc_history.json`（近 8 週集保 400／1000 張大戶週變化）。
- **每日壓縮冷備份（v6.6 新增，`data/archive/`，永久累積不覆寫舊日）**：
  - `data/archive/YYYY-MM/YYYY-MM-DD.json.gz`（`schema_version: "1.0"`，gzip level 9 + 固定 `mtime=0`）：
    - `brokers`：21 大 VIP 分點完整買賣超明細（`trade_date`, `unit`, `branches`）。
    - `notice` / `disposal`：當日注意股、處置股公告文字字典（`{code: info}`）。
    - `macro`：當日台股總經／期權未平倉／散戶多空比／美股隔夜精簡快照（不重複存 60 日 `history`）。
    - `news`：僅篩選 `date == trade_date` 的 MOPS 重訊與財經 RSS 標題（避免 7 日滾動重複）。
    - `etf_nav`：`00*` ETF 淨值與折溢價（`{code: [nav, premium]}`）。
    - `stock_cols` + `stocks`：全市場上市櫃股票／ETF 35 欄精簡陣列（含 OHLCV、成交值、PE/殖利率/PB、三大法人、融資券餘額與增減、當沖張數與比例、VIP 買超家數與淨張數、集保 400/1000 張與人數、月營收年月/億元/MoM/YoY/累計YoY）。
    - `tdcc_week`：對應當週集保週別代號（如 `20261204`）。
  - `data/archive/tdcc/YYYYMMDD.json.gz`：每週集保 400／1000 張大戶與股東人數獨立快照（每週只存 1 份，不重複塞進每日檔；初次執行會自動將 `tdcc_history.json` 內既有最多 8 週一併封存）。
  - `data/archive/index.json`：輕量目錄檔，記錄 `total_days`、`first_date`、`last_date`、`daily_bytes`、`tdcc_bytes`、`total_bytes`、`tdcc_weeks` 與逐日檔案路徑／大小／SHA-256／結算狀態，供外部回測專案直接讀取。
  - **防 Git 膨脹與防漏天雙保護**：
    1. 正常平日僅於 **`21:30` 結算班**（`--archive` 或台灣時間 `>= 20:00`）寫入一次，且先比對內容 SHA-256（排除 `archived_at`），資料無異動時直接略過不重寫二進位檔。
    2. **覆寫前搶救安全網**：每次執行全市場抓取覆寫 `data/` 前，若發現既有 `data/stocks.json` 屬於更早交易日且尚未封存（例如剛升級 v6.6 或昨晚 21:30 排程失敗），會先搶救封存前一日再寫入新資料。

### 前端 CDN 鎖定版本
- Tailwind CSS `3.4.17` (`https://cdn.tailwindcss.com/3.4.17`)
- Chart.js `4.4.1` (`https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js`)
- TradingView Lightweight Charts `4.2.3` (`https://unpkg.com/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js`)
- Lucide Icons `0.460.0` (`https://unpkg.com/lucide@0.460.0/dist/lucide.min.js`)

## 4. `localStorage` 本機存檔鍵名清冊（嚴禁改名！）

所有使用者個人資料皆**僅存於使用者瀏覽器本機**，不上傳至 GitHub。未來改版必須保持以下 **12 個鍵名**完全相容：

| 鍵名 | 用途 | 類型 |
| :--- | :--- | :--- |
| `tw_v25_watchlist` | 自選觀察名單代號陣列 | `string[]` |
| `tw_v25_notes` | 各股個人盤後覆盤筆記 | `Record<code, string>` |
| `tw_v25_theme` | 深色／淺色主題偏好（`dark` / `light`） | `string` |
| `tw_v30_vip_threshold` | VIP 單一分點重押認定門檻（預設 `500` 張） | `number (string)` |
| `tw_v36_etf_combo` | ETF 自組月月配 12 個月現金流組合（最多 6 檔） | `Array<{code, wan}>` |
| `tw_v37_holdings` | 我的持股帳本紀錄 | `Array<Holding>` |
| `tw_v45_custom_presets` | 使用者儲存的自訂選股策略按鈕 | `Array<Preset>` |
| `tw_v45_journal` | 個人實盤交易日誌與績效紀錄 | `Array<Trade>` |
| `tw_v45_risk_cap` | 風控試算：總操作資金（萬元，預設 `100`） | `number (string)` |
| `tw_v45_risk_pct` | 風控試算：單筆最大風險（%，預設 `2`） | `number (string)` |
| `tw_v55_custom_groups` | 使用者自訂集團／題材族群清單 | `Array<{id, name, cat, desc, codes}>` |
| `tw_v65_paper` | 盤後模擬倉帳戶設定與模擬單（含濾網快照） | `{initialCap, withFee, orders}` |

## 5. 自動排程時間表（台灣時間 UTC+8）

> ※ GitHub 免費版 `cron` 排程不保證準點，尖峰時段（尤其 UTC `00:00` 換日）實務上常延遲 **15～70 分鐘**。

### `daily-fetch.yml`（主排程）
- **平日 `07:10`**（`cron: '10 23 * * 0-4'`）：快速 `--news-only`（刷新重訊、財經新聞＋美股隔夜行情；原為 `08:20`，於 v6.5 提前避開 UTC 00:00 尖峰）。
- **平日 `14:30`**（`30 6 * * 1-5'`）：收盤價量與 ETF 淨值（覆寫前自動檢查前一日是否漏封存）。
- **平日 `16:30`**（`30 8 * * 1-5'`）：三大法人（張數＋億元金額）與期權未平倉初版。
- **平日 `18:00`**（`0 10 * * 1-5'`）：補齊 21 大 VIP 分點、注意／處置公告、新聞與總經。
- **平日 `21:30`**（`30 13 * * 1-5'`）：融資融券（張數＋大盤融資金額億元）與當沖比例完整版 **+ `--archive` 寫入當日壓縮冷備份**。

### `news-refresh.yml`（獨立輕量新聞排程）
- **平日每 2 小時**：`09:17 / 11:17 / 13:17 / 15:17 / 17:17 / 19:17 / 21:17 / 23:17`（`17 1,3,5,7,9,11,13,15 * * 1-5`）。
- **週末每天 3 次**：`10:17 / 16:17 / 22:17`（`17 2,8,14 * * 6,0`）。
- 兩個 workflow 共用 `concurrency.group: tw-screener-data-commit`（`cancel-in-progress: false`），且 push 前皆執行 `git pull --rebase --autostash` 防止撞檔。

## 6. 歷史踩坑與已修正問題（勿重犯！）

1. **證交所 OpenAPI `STOCK_DAY_ALL` 偶爾卡前日快取（v6.5.1 已修）**
   - 現象：2026-12-07 晚上 9 點 `openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL` 仍回傳 `1151204`（12/04），把整份 `stocks.json` 拖住並混入 12/07 上櫃價。
   - 解法：改以 **`https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&date={ymd}&type=ALLBUT0999`** 為優先主源（約 `14:15` 即更新全上市 1,395 檔），自動比對 `MI_INDEX` 與 OpenAPI 日期取較新者，OpenAPI 退為備援。
   - 注意：`MI_INDEX` 第 10 欄漲跌符號為 HTML（如 `<p style= color:green>-</p>`、`+`、`X` 除息無比價），需解析符號再套用第 11 欄價差。
2. **期交所 `openapi.taifex.com.tw` 連發限流與 BOM CSV（v6.0.1 已修）**
   - 現象：同秒連打 5 支期交所 OpenAPI 時，部分端點回傳空 body 導致 `Expecting value: line 1 column 1`；另 `DailyForeignExchangeRates` 回傳 **UTF-8 BOM CSV**（非 JSON）。
   - 解法：統一使用 `_safe_get_taifex_rows()`（`utf-8-sig` 自動偵測 JSON／CSV、3 次重試退避、請求間隔 **1.2 秒**），期貨三大法人未平倉加掛官方 CSV 下載備援 **`https://www.taifex.com.tw/cht/3/futContractsDateDown`**（CP950 編碼，並於歷史不足 8 日時一次補齊近 15 日外資期貨未平倉與 `txForeignOiChg`）；匯率備援 Yahoo `TWD=X`。
3. **集保 `smart.tdcc.com.tw` 在 GitHub Actions 無法連線（v4.0.1 已修）**
   - 現象：`Errno 101 Network is unreachable`（IPv6 路由問題）。
   - 解法：改用 `https://opendata.tdcc.com.tw/getOD.ashx?id=1-5`（並附 `openapi.tdcc.com.tw/v1/opendata/1-5` 備援）＋ IPv4 socket 強制與快取保留。
4. **上櫃歷史 K 線出現假漲停箭頭（v4.0.1 已修）**
   - 解法：前後端改用連續兩日 `prev_close` 重算歷史 `pct`，且插旗條件嚴格限定 `effPct >= 9.45 && effPct <= 11.5 && b.close >= b.open * 0.999`，並設 `rightOffset: 4`。
5. **內建族群代號時效性（v5.5 核實）**
   - 內建 `10` 組台灣集團股 + `13` 組熱門題材（共 `23` 組）。
   - 已排除預定 2026-12-21 下市之 `2314` 台揚；上市金控已更新為 **13 家**（含合併後之 `2887` 台新新光金，無舊 `2888`）；中光電投控同時相容 `3718` / `5371`（動態對照 `stocks.json`）。
6. **`parseTaiwanCodes` 誤抓日期年份（v5.5 已修）**
   - 貼上含 `2026年12月5日` / `2026/12/04` 文字時先濾除年份日期格式，同時保留真實 4 碼股號（如 `2027` 大成鋼）。
7. **舊版 `exportCsv` `/10` 單位 bug（v5.0 已修）**；Python patch 腳本寫入 JS 時注意用 raw string 避免 `\r\n` 轉義錯誤。
8. **早班新聞排程延遲（v6.5 已修）**：台灣 `08:20`（UTC `00:20`）正逢 GitHub 換日尖峰曾延遲至 `09:33`，`daily-fetch.yml` 已提前至 `07:10`（UTC `23:10`）。
9. **環境測試備忘**：在部分受限沙盒測試 `fetch_twse.py` 時可透過 `TW_SCREENER_UA` 環境變數覆寫 `User-Agent`（GitHub Actions 預設使用標準瀏覽器 UA）。

## 7. 版本更新紀錄（Changelog）

- **v3.6**：四源合一 ETF 精準配息月曆（`etfDiv` / `TWT49U` / `exDailyQ` / `TWT48U` 預告 + `MIS` 折溢價）、雙月配支援、`fmtDiv` 精準小數、自組月月配 12 個月柱狀圖。
- **v3.7**：新增獨立 `現股存股・攤平` 分頁（雙向反推／順向攤平計算器、階梯表、邊際效益曲線、普通股高息排行、本機持股帳本）。
- **v4.0 – v4.0.1**：TradingView Lightweight Charts v4.2.3 互動 K 線（MA5/10/20/60、布林、VIP／漲停插旗、成交量/KD/MACD/RSI）、`history.json` v2 歷史回補（已補 60 日）、`TWTB4U` 當沖比、上市櫃月營收、集保大戶 IPv4 修正、20 日連買統計、21 分點 T+1 勝率回測榜、類股資金熱力圖、可選 Telegram/Discord 推播、PWA 支援。
- **v4.5**：自訂選股策略按鈕、部位大小與停損停利風控試算、私密交易日誌與損益曲線、0–100 大盤情緒燈號、持股 30 日除息／風險提醒條。
- **v5.0**：零股／定期定額模式（含 1 元／20 元低消手續費占比警示與 10 年複利）整合至 ETF／現股／攤平／日誌；MOPS 官方每日重訊 + 公開財經 RSS 新聞速看（`news.json`、頁首抽屜＋個股新聞）。
- **v5.5**：多格式名單匯出／複製／批次貼上匯入／`#wl=` 網址分享（純代號、代號+名稱、TradingView `.txt`、XQ `.txt`、三竹電腦版 `.csv` 模板）；23 組內建集團與熱門題材成交值熱力圖＋可排序排行表＋個股抽屜連動股＋`我的自訂` 族群編輯器。
- **v6.0 – v6.0.1**：**台股盤後總經＆期權籌碼戰情室**（`macro.json`，滾動 60 日）：加權／櫃買指數、上市櫃三大法人買賣金額（億元，自營分自行／避險）、期交所大台／小台／微台未平倉與日增減、小台／微台散戶多空比、選擇權 P/C Ratio 與外資買賣權、上市融資餘額金額（億元，零額外請求復用 `MI_MARGN`）、美元／台幣匯率、美股隔夜 9 大指標、5 種互動多日趨勢圖；v6.0.1 加入期交所防限流間隔與 `futContractsDateDown` 官方 CSV 雙備援（含近 15 日外資期貨未平倉回補）。
- **v6.0.2 – v6.0.3**：新增獨立 `news-refresh.yml`（平日每 2 小時＋週末 3 次自動更新＋防撞檔 `concurrency`）；新聞「重新整理」改為真實比對時間戳提示；v6.0.3 移除新聞視窗中連往 GitHub 後台的按鈕。
- **v6.0.4**：基礎隱私防護（`noindex / nofollow / noarchive / nosnippet`、`no-referrer`、`robots.txt`，核對全站外連皆含 `noopener noreferrer`）。
- **v6.5**：**盤後模擬買賣＆濾網參數驗證實驗室**（位於 `自選 → 模擬倉・濾網驗證`）：單檔／整批篩選前 N 檔一鍵模擬買進、雙進場價模式、自動對接 60 日真實 K 線算出 **T+1 開／高／收、T+3、T+5** 勝率與含稅費損益、策略體檢排行榜與「重現當時濾網」；`daily-fetch.yml` 早班提前至 `07:10`。
- **v6.5.1**：修正證交所 OpenAPI `STOCK_DAY_ALL` 偶爾卡前日快取，改優先抓取證交所主站 RWD `MI_INDEX`（自動比對日期取較新者）。
- **v6.6**：**每日稀缺資料壓縮冷備份**（`data/archive/YYYY-MM/YYYY-MM-DD.json.gz`、`data/archive/tdcc/YYYYMMDD.json.gz`、`data/archive/index.json`）：完整保存 21 VIP 分點、注意／處置公告、當日總經期權、當日 MOPS／RSS 新聞、ETF 折溢價、全市場 35 欄精簡行情與每週集保大戶快照；內建 `mtime=0` 確定性 gzip-9、SHA-256 無異動跳過（防 Git 膨脹）、覆寫前自動搶救前一日安全網（防漏天）；新增 `--archive`、`--archive-only`、`--force-archive` 與 `daily-fetch.yml` 21:30 自動封存及 `archive_only` 手動模式。

- **v6.7**：**VIP 分點解除 21 家綁定 × 三大板塊分類 × 擴增至 27 家**：全站文案改為動態家數與 `VIP 分點`；新增五大外資券商（`美林 1440`、`大摩-摩根士丹利 1470`、`小摩-摩根大通 8440`、`高盛 1480`、`瑞銀 1650`）與隔日沖 `凱基-站前 9200/920F`（全數實測驗證）；前端依「**外資券商（紫藍）**／**波段型分點（琥珀：`凱基-信義`、`富邦-新店`、`凱基-三多`）**／**隔日沖（紅：19 家）**」三大板塊分組與篩選，合買雷達新增 `含外資`／`含波段` 標記，個股抽屜與回測榜同步彩色化定位徽章。

## 8. 未來候選擴充方向（尚未實作）

- 獨立姊妹專案 **`tw-backtest-lab`（台股籌碼與分點回測實驗室）**：對接本專案 `data/archive/` 加上免費 2～3 年歷史價量／法人／融資券／當沖比回補，專責多策略回測、參數最佳化與 21 分點 DNA 行為分析。
- 模擬倉加入固定停損／移動停利自動結算規則。
- 依市場輪動隨時擴充內建集團／題材清單。
- （若未來需真正登入鎖門）將 repo 轉為 Private 並搭配 Cloudflare Pages + Cloudflare Zero Trust Access（免費上限 50 人）。
