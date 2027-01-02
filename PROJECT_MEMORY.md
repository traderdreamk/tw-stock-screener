# 台股智選 TW-Screener — 專案記憶與交接文件 (`PROJECT_MEMORY.md`)

> **最後更新**：2027-01-02（目前上線版本：**v8.2.1**）  
> **定位**：100% 免費（`$0/月`）、全自動更新的台股盤後選股、籌碼分點與長線存股個人研究工具（純靜態前端 + GitHub Actions 定時排程 + 每日稀缺資料壓縮冷備份）。  
> **給未來新對話視窗／協作 AI 的用途**：換新視窗或長對話壓縮後，先讀完此檔即可完整掌握設計原則、不可更動的本機存檔鍵名、排程結構、每日冷備份 `data/archive/` 格式、`data_quality` 品質中樞與歷史踩坑紀錄，避免誤刪功能或重犯舊錯。*(本檔隨每次改版同步更新，不含任何帳號密碼、API 金鑰或個人持股隱私。)*

## 1. 專案基本資訊與部署習慣

- **儲存庫**：`traderdreamk/tw-stock-screener`（Public，GitHub Pages 部署於 `https://traderdreamk.github.io/tw-stock-screener/`）
- **使用定位**：個人與親友少量自用（非商業營運；已啟用 `noindex` 與 `robots.txt` 防搜尋引擎收錄；但 Public repo／Pages 屬於公開靜態資源，不具登入存取控制）。
- **使用者工作流與溝通偏好**：
  - 語言：繁體中文（台灣），白話直覺、少資工術語；**版本號規範：除非超大型專案更新，一律採 `+0.1` 遞增（不跳 0.5）**。
  - **上傳方式**：使用 **GitHub Desktop**（Windows）。
    - **重要提醒**：因 GitHub Actions 每天會自動 commit `data/` 到 `main`，每次本機貼上新版檔案前**務必先按 `Fetch origin` → `Pull origin`**。
    - 貼上檔案時先在 `tw-stock-screener` 最外層空白處點一下，避免誤貼進子資料夾。
    - **每次打包原則**：壓縮包一律維持「解壓後可直接貼進專案最外層覆蓋」的目錄結構，**不覆蓋 `data/`**（除非刻意提供初次種子檔），並**同步附上最新 `PROJECT_MEMORY.md`**。

## 2. 核心設計鐵律（改版不可破壞）

1. **零費用架構（`$0/月`）**：只使用免金鑰官方 OpenAPI（TWSE / TPEx / TAIFEX / TDCC / MOPS）、公開財經 RSS、公開報價與靜態 CDN。
2. **嚴格台灣配色與單位**：**紅漲綠跌**（`tw-up` / `rose-*` 為漲、賺、淨買超；`tw-down` / `emerald-*` 為跌、賠、淨賣超）；單位明確標示 `張`（1 張 = 1,000 股）、`股`、`億`、`口`。
3. **雙工作流視覺隔離**：
   - 頂部導覽列固定 **6 個分頁 + 右側 `重訊新聞`／`資料備份` 等工具按鈕**，**必須維持在桌面版單行顯示**，不可把新功能硬塞成第 7、第 8 個頂部分頁（新功能優先放子分頁、卡片或抽屜）。
   - 左側短線動能區：`動能選股`、`VIP 分點`（後端維持 27 家原 `role` 契約：外資券商 5／波段型分點 3／隔日沖 19；前端依 `BROKER_HQ_NAMES` 切分四軌：外資券商 5／波段型分點 3／純隔日沖 14／總公司避險 5，預設重押門檻 `≥ 500 張`）、`自選`（內含 3 子分頁：`自選觀察名單` / `交易日誌・績效` / `模擬倉・濾網驗證`）、`統計`。
   - 中間分隔線 `|`。
   - 右側獨立長線存股區：`ETF 存股`、`現股存股・攤平`（內含 `均價攤平・解套` / `現股存股排行` / `我的持股帳本`）。
4. **前端安全與相容規範**：
   - **禁止使用 `alert()` / `confirm()` / `prompt()`**（一律改用頁內 Modal 或 2 步按鈕確認）。
   - 所有 `localStorage` 讀寫必須逐鍵包在獨立 `try/catch` 內（`safeWriteStorage` / 逐鍵讀取隔離）。
   - 外部資料（新聞標題、網址、公告、股票名稱、分點名稱）與使用者自訂字串進入 `innerHTML` 時須透過全域 `escHtml()` 與 `safeHttpUrl()`（僅放行 `http://`、`https://`）處理。
   - 剪貼簿複製須提供 `document.execCommand('copy')` 備援。
   - 所有 Chart.js 畫布容器必須有固定高度（如 `h-32` / `h-52` / `h-56` / `h-64` / `h-72`）並設 `maintainAspectRatio: false`。
   - **隱私規範**：保留 `<meta name="robots" content="noindex, nofollow, noarchive, nosnippet" />`、`<meta name="googlebot" content="noindex, nofollow, noarchive" />`、`<meta name="referrer" content="no-referrer" />`、`robots.txt`（`Disallow: /`），且所有 `target="_blank"` 外連皆帶 `rel="noopener noreferrer"`；**不要**在前端介面暴露 GitHub Actions／排程參數或後台按鈕。
   - 內建集團／題材分類須明確標註為**編輯參考分類（非交易所官方分類）**；大盤情緒燈號標註為規則式參考指標、VIP T+1 統計標註為隔日價格事件統計（非實盤可成交回測）；技術指標與 RS 評分依未還原真實股價計算並於圖表／量化體檢區明示。

## 3. 檔案架構與外部 CDN

| 路徑 | 角色 | 備註 |
| :--- | :--- | :--- |
| `index.html` | 單檔完整前端（v8.2） | Quiet Luxury 靜奢私人機構終端雙主題、維持單排 6 分頁與選股表 12 欄鎖定、零新增 `localStorage` 鍵；v8.2 新增純函式 `calcCrossSiteTension()` 跨站張力照妖鏡（`💎 錯殺初醒` × `⚡ 高檔撕裂`）、`#fourDimGateBar` 張力膠囊、詳情抽屜張力提示條與智慧單防呆微標 |
| `scripts/fetch_twse.py` | 每日盤後＋季財報週更＋總經＋新聞＋冷備份主抓取腳本（v7.8＋v7.14 技術指標補齊） | 27 家 VIP 分點（維持原 `role` 契約不動）；同步 2026–2027 官方勘誤版 `TW_MARKET_HOLIDAYS`；v7.14 零額外請求補齊 `macdDif`/`macdDem`/`macdOsc`/`macdPrevOsc`（對齊前端 `calcMacdSeries`）、`prevK9`/`prevD9` 與 `isNewHigh20`/`isNewHigh60` |
| `scripts/backfill_history.py` | 一次性歷史日 K 線回補工具（v7.8） | 可於手動維護時回補 30 / 60 / 90 日歷史 K 線 |
| `tests/test_fetch_twse.py` | 後端核心邏輯單元測試（53 項） | `python3 -m unittest discover -s tests -v`，含 v7.12a/b 契約守衛與 v7.14 `_compute_macd`、`_compute_kd9_with_prev`、`isNewHigh20/60` 單元測試 |
| `tests/test_frontend.mjs` | 零相依前端自動化單元測試（84 項） | `node --test tests/test_frontend.mjs`，含 v8.1 交易教練 Prompt 與 v8.2 `calcCrossSiteTension` 邊界／空頭門檻／CB 不誤殺／優雅降級測試 |
| `requirements.txt` | Python 套件版本釘定（v7.0 更新） | `requests==2.32.3` |
| `.github/workflows/daily-fetch.yml` | 主排程（早報＋盤後價量／法人／期權／VIP 分點／融資／21:30 借券與冷備份＋季財報週更） | 平日 5 班；含 `ref: main`、`rebase --abort` 衝突快敗、2 次 push 重試、手動 `force_fundamentals` 選項與顯式納入 `data/fundamentals_cache.json`／`data/fundamentals_history.json` |
| `.github/workflows/news-refresh.yml` | 獨立輕量新聞自動更新排程 | 平日每 2 小時＋週末 3 次；與主排程共用 `concurrency` 防撞檔 |
| `robots.txt` | 阻擋搜尋引擎爬蟲收錄 | `User-agent: *` / `Disallow: /` |
| `README.md` | 專案說明文件 | 與實際 5 班排程、27 VIP 分點及測試指令對齊 |
| `PROJECT_MEMORY.md` | 本交接記憶文件 | 每次改版同步更新 |

### `data/` 自動產生資料檔
- **前端核心讀取（6 檔）**：`stocks.json`（含 `data_quality` 品質中樞與 `schema_version: "7.8"`；v7.8 新增普通股季財報精簡欄位 `finPeriod`/`epsYtd`/`grossMargin`/`opMargin`/`netMargin`/`threeRatesUp` 與 `data_quality.sources.fundamentals`；v7.6 含全市場當沖、外資借券 5 欄與 RS Rating）、`brokers.json`（含每分點 `dataDateIso` / `status` 與 `quality` 摘要）、`history.json`（v2 索引格式，滾動最多 90 日 OHLCV，亦供 ETF 歷史填息天數與 RS Rating 計算）、`macro.json`（總經／期權／十大特定法人／美股隔夜，v7.6 起滾動上限擴至 **90 日**，含 `field_dates` 供前端過期警示）、`news.json`（近 7 日 MOPS 官方重訊＋公開財經 RSS）、`backtest.json`（VIP 分點近 20 日隔日價格事件統計，含中位數、鎖漲停次數、`lowSample` 標記）。
- **後端滾動快取＆前端按需副圖（4 檔）**：`chips_history.json`（20 日法人／VIP 趨勢副圖）、`tdcc_history.json`（近 8 週集保 400／1000 張大戶趨勢副圖）、`fundamentals_cache.json`（v7.8 季財報週更快取，記錄 `updated_at` 與各股最新 EPS／三率）、`fundamentals_history.json`（v7.8 跨季快照，依 `YYYY-Q#` 滾動保留最近 8 季供 `threeRatesUp` 判斷）。
- **每日壓縮冷備份（v6.6 新增，`data/archive/`，永久累積不覆寫舊日，v7.5 起支援前端唯讀時光機）**：
  - `data/archive/YYYY-MM/YYYY-MM-DD.json.gz`（`schema_version: "1.0"`，gzip level 9 + 固定 `mtime=0`）：完整保存當日 VIP 分點、注意／處置公告、總經期權、當日 MOPS／RSS 新聞、ETF 折溢價、全市場精簡行情與 `tdcc_week`。
  - `data/archive/tdcc/YYYYMMDD.json.gz`：每週集保 400／1000 張大戶與股東人數獨立快照。
  - `data/archive/index.json`：輕量目錄檔，記錄逐日檔案路徑／大小／SHA-256／結算狀態。

### 前端 CDN 鎖定版本
- Tailwind CSS `3.4.17` (`https://cdn.tailwindcss.com/3.4.17`)
- Chart.js `4.4.1` (`https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js`)
- TradingView Lightweight Charts `4.2.3` (`https://unpkg.com/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js`)
- Lucide Icons `0.460.0` (`https://unpkg.com/lucide@0.460.0/dist/lucide.min.js`)

## 4. `localStorage` 本機存檔鍵名清冊（嚴禁改名！）

所有使用者個人資料皆**僅存於使用者瀏覽器本機**，不上傳至 GitHub。未來改版必須保持以下 **12 個核心鍵名**與 `tw_v75_alerts` 完全相容（逐鍵 `try/catch` 隔離且一併納入全站備份）：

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
| `tw_v75_alerts` *(v7.5 選用附加鍵)* | 自選股目標買價／停損價／目標價本機警示 | `Record<code, {buy, stop, target}>` |

## 5. 自動排程時間表（台灣時間 UTC+8）

> ※ GitHub 免費版 `cron` 排程不保證準點，尖峰時段（尤其 UTC `00:00` 換日）實務上常延遲 **15～90 分鐘**。

### `daily-fetch.yml`（主排程）
- **平日 `07:10`**（`cron: '10 23 * * 0-4'`）：快速 `--news-only`（刷新重訊、財經新聞＋美股隔夜行情）。
- **平日 `14:30`**（`30 6 * * 1-5'`）：收盤價量與 ETF 淨值（覆寫前自動檢查前一日是否漏封存；借券時間閘門自動跳過）。
- **平日 `16:30`**（`30 8 * * 1-5'`）：三大法人（張數＋億元金額）與期權未平倉（含十大特定法人期貨）初版。
- **平日 `18:00`**（`0 10 * * 1-5'`）：補齊 27 家 VIP 分點、注意／處置公告、新聞與總經。
- **平日 `21:30`**（`30 13 * * 1-5'`）：融資融券（張數＋大盤融資金額億元）、全市場上市／櫃當沖比例與外資借券賣出明細完整版 **+ `--archive` 寫入當日壓縮冷備份**。

### `news-refresh.yml`（獨立輕量新聞排程）
- **平日每 2 小時**：`09:17 / 11:17 / 13:17 / 15:17 / 17:17 / 19:17 / 21:17 / 23:17`（`17 1,3,5,7,9,11,13,15 * * 1-5`）。
- **週末每天 3 次**：`10:17 / 16:17 / 22:17`（`17 2,8,14 * * 6,0`）。
- 兩個 workflow 共用 `concurrency.group: tw-screener-data-commit`（`cancel-in-progress: false`），push 前執行 `git pull --rebase --autostash`；若發生 rebase 衝突會立即 `git rebase --abort` 並回報失敗，避免靜默覆寫資料。

## 6. 歷史踩坑與已修正問題（勿重犯！）

1. **證交所 OpenAPI `STOCK_DAY_ALL` 偶爾卡前日快取（v6.5.1 已修）**：改優先抓取證交所主站 RWD `MI_INDEX`（自動比對日期取較新者）。
2. **期交所 `openapi.taifex.com.tw` 連發限流與 BOM CSV（v6.0.1 / v7.4 / v7.6 深化補強）**：統一 `_safe_get_taifex_rows()`（1.2 秒間隔、3 次退避）＋ 官方免費 CP950 CSV 四線備援（`futContractsDateDown` 法人期貨、`futDataDown` 大/小/微台總未平倉、`callsAndPutsDateDown` 選擇權外資買賣權、`largeTraderFutDown` 十大特定法人期貨），並於前端戰情室對過期超過 2 交易日欄位顯示 `資料停在 MM/DD`。
3. **集保 `smart.tdcc.com.tw` 在 GitHub Actions IPv6 無法連線（v4.0.1 已修）**：改用 `opendata.tdcc.com.tw` ＋強制 IPv4。
4. **上櫃歷史 K 線假漲停箭頭與 IPO 蜜月期誤判（v4.0.1 / v7.0 / v7.3 / v7.4 遞進修正）**：前後端統一核對台股官方 6 級距漲停價與跌停價（精準等於理論價，排除前 5 日無漲跌幅新股誤判）。
5. **缺值補零污染（v7.0 / v7.3 / v7.6 深化修正）**：當沖、借券、ETF 折溢價、三大法人、融資券在盤後未公布或抓失敗時，後端以 `null` 或 `instAvailable`/`marginAvailable`/`dayTradeAvailable`/`sblAvailable` 旗標明示；前端列表、排序（缺值置底）、KPI 與大盤情緒須嚴格區分「未公布 N/A」與「真實 0」。
6. **VIP 分點跨日混算（v7.0 / v7.3 深化修正）**：逐分點解析 `dataDateIso` 並以多數決日期為基準排除落後分點；且當整體 `brokers.json` 尚未更新至當日交易日（`date_aligned_with_market == False`，如 14:30／16:30 班次）時，不得將前日 VIP 淨買寫入當日 `stocks.json`、`history.json` 與 `chips_history.json`，亦不可覆寫縮減前日 `branchBuys` 紀錄。
7. **盤後模擬單前視偏差與分母錯置（v7.0 / v7.4 深化修正）**：預設 `next_open`（預約明日開盤價），且盤中最高／收盤報酬統一以實際進場價為分母、「隔夜跳空幅」獨立以訊號日收盤價標示，`diagnoseStrategy()` 以開盤至收盤實質回落判斷「開高走低」。
8. **排隊排程必加 `ref: main`（v7.0.1 已修）**：GitHub Actions 在 `concurrency` 排隊等待期間，`github.sha` 會鎖定在排隊前的舊 commit；`actions/checkout@v4` 必須明確指定 `ref: main`，否則連續兩班寫入 `data/` 時必觸發 rebase 衝突。
9. **環境測試備忘**：在部分受限沙盒測試 `fetch_twse.py` 時可透過 `TW_SCREENER_UA` 環境變數覆寫 `User-Agent`（GitHub Actions 預設使用標準瀏覽器 UA）。
10. **櫃買中心 TPEx OpenAPI 鍵名變動與錯字（v7.3 已修）**：`tpex_3insti_daily_trading` 實際鍵名為含空白之 `-Difference`（例如 `ForeignInvestorsInclude MainlandAreaInvestors-Difference`、`TotalDifference`）；`tpex_mainboard_margin_balance` 鍵名無 `Of`（`MarginPurchaseBalancePreviousDay` 等）且盤後可能殘留前日 `Date`；`tpex_exright_prepost` 除息日鍵名含雙 r 拼字（`ExRrightsExDividendDate`）。三者皆須解析實際官方鍵名並嚴格比對當日交易日。
11. **上櫃報價卡前日快取（v7.3 已修）**：當 `tpex_mainboard_daily_close_quotes` 日期落後上市主交易日時，須自動觸發 RWD 備援取得當日收盤，且若仍落後，不得將上櫃前日價量重複寫入 `history.json[trade_date]`。
12. **前端 `localStorage` 單鍵失敗防護（v7.3 已修）**：`saveLocalState()` 須逐鍵獨立 `try/catch`（`safeWriteStorage`），避免單一鍵觸發配額或序列化例外時中斷其餘鍵寫入。
13. **`ma5` 與台股稅費取整口徑（v7.4 定案）**：`ma5`/`aboveMa5` 嚴格要求滿 5 個交易日（不足 5 日為 `null`/`false`，與 `ma10/20/60` 一致）；`calcTwTradeCost()` 依台灣券商與證交稅法規採無條件捨去至元（`Math.floor`，保留最低手續費 1 元）。
14. **櫃買個股當沖與借券端點陷阱（v7.6 實測定案）**：TPEx OpenAPI `tpex_intraday_trading_statistics` 僅有全市場彙總無個股明細，個股當沖須採 RWD `POST www/zh-tw/intraday/stat`（參數 `type=Daily`，單位「股」除以 1000 轉張）；TPEx OpenAPI `tpex_margin_sbl` 海外易逾時，借券須改採 RWD `POST www/zh-tw/margin/sbl`（單位「股」且 `fields` 含重複 `前日餘額`/`當日餘額` 標題，必須以 `當日賣出` 欄位定位）；因上市／櫃借券 20:30 後才公布，早班須由 `should_fetch_sbl()` 時間閘門（隔日補跑 OR 台灣時間 ≥ 20:00 OR 手動 full 模式）跳過並回報 `deferred`。
15. **期交所十大特定法人契約與月份代碼陷阱（v7.6 實測定案）**：`largeTraderFutDown` CSV 較 OpenAPI 新 1 日應作主源、OpenAPI 作備援；解析時必須嚴格過濾 `契約 == "TX"` 與 `交易人類別 == "1"`（特定法人），排除 `666666`（週約），近月取最小 6 碼 `YYYYMM`，全月同時相容 `999999`（CSV）與 `999912`（OpenAPI）。
16. **櫃買中心 TPEx 季財報端點與金融業例外（v7.8 實測定案）**：TPEx 三率端點實際路徑為 `mopsfin_187ap17_O`（少了字母 `t`）且鍵名中英混雜（`SecuritiesCompanyCode`/`Year`/`季別`/`毛利率`/`營業利益率`/`稅後純益率`）；官方回傳為 **YTD 年累計**（如 `年度="115", 季別="3"` → `2026 Q1–Q3 累計`），前端必須明標累計期別不可誤導為單季；金融／金控業（如富邦金 `2881`）在 `t187ap14` 有 EPS 但未出現於 `t187ap17`（部分保險股如 `2816` 則為空字串），三率須如實輸出 `None`（前端顯示 `N/A`）不可補零。

## 7. 版本更新紀錄（Changelog）

- **v3.6 – v6.5.1**：詳見歷史 commit（ETF 精準月曆、現股攤平、TradingView K 線、60 日回補、自訂策略／日誌／風控、零股模式、MOPS／RSS 新聞、族群熱力圖、總經期權戰情室、自動新聞排程、隱私防護、盤後模擬倉、`MI_INDEX` 主源切換）。
- **v6.6**：每日稀缺資料壓縮冷備份（`data/archive/YYYY-MM/YYYY-MM-DD.json.gz`、`data/archive/tdcc/YYYYMMDD.json.gz`、`data/archive/index.json`）＋ 覆寫前自動搶救安全網。
- **v6.7**：VIP 分點解除 21 家綁定 × 三大板塊分類（外資券商 5／波段型分點 3／隔日沖 19）× 擴增至 27 家。
- **v7.0**：**全站程式碼質檢硬化升級**：
  - 建立 `data_quality` 資料品質中樞（11 來源狀態／日期一致性／警告清單）、核心行情異常防護（上市 `<400` 或上櫃 `<200` 即中止寫檔保留前一日有效資料）、全檔原子寫入 `_atomic_write_json()`。
  - 區分真實零值與缺值（`to_float_opt`、當沖與 ETF NAV 缺失輸出 `null`＋布林旗標、前端顯示 `N/A`）。
  - 27 家 VIP 分點逐筆 `dataDateIso` 對齊與落後排除；T+1 統計改名「隔日價格事件統計」，新增中位數、鎖漲停次數、`樣本少（<10）` 標記與非可成交回測聲明。
  - 漲停判定升級為台灣交易所官方 6 級距跳動檔位；量比新增 `volRatioDays`（至少 3 日有效均量）；2026–2027 台灣休市日曆整合至前後端。
  - 模擬倉預設進場改為 `next_open`（寫實明日開盤價）；大盤情緒燈號註明規則式參考性質。
  - 前端新增 `escHtml()` 與 `safeHttpUrl()` 強化外部字串／新聞網址渲染安全。
  - 同步 `README.md`、鎖定 `requirements.txt`（`requests==2.32.3`）、強化雙 workflow rebase 衝突快敗與 push 重試、新增 `tests/test_fetch_twse.py` 8 項單元測試全數通過。

- **v7.0.1**：**線上複檢精修補丁**：雙 workflow `actions/checkout@v4` 補上 `ref: main` 根除排隊排程撞檔；修正 `<title>` 版本殘留；補齊 ETF 折溢價排序 `null` 置底、模擬單 `signalMeta.dt` 保留 `null`、當沖副標「待盤後公布」及額外 22 處前端 `escHtml()` 跳脫防禦。
- **v7.0.2**：**我的持股帳本支援就地編輯**：每張持股卡片新增「編輯」按鈕，可直接修改買入均價（支援 2 位小數）、股數（支援零股 1 股步進）、已領股息與備註並支援 Enter 儲存／Esc 取消，不必再刪掉重打。
- **v7.0.3**：**我的持股帳本支援同股加碼合併與即時新均價預覽**：每張持股卡片新增「+ 加碼」按鈕（支援 +1 張／+100 股快捷、即時預覽合併後張數與新均價變化、卡片顯示最近一次加碼紀錄）；上方「+ 新增持股」預設勾選「同代號自動加碼合併並重算加權均價」（取消勾選仍可另開分批倉位）。
- **v7.0.4**：**我的持股帳本補齊「- 減碼」功能**：每張持股卡片新增「- 減碼」按鈕（支援 `-1張`／`-100股`／`全賣` 快捷鍵），即時預覽剩餘張數與本次實現價差，依台灣券商平均成本法維持剩餘均價、累計已實現損益並保留最近減碼紀錄；全賣時自動結清移除持倉。
- **v7.1**：**CFA／機構級金融工程深度打磨 × 黑白雙主題視覺精修**：修復 `data/archive/tdcc/` 週集保冷備份因 `YYYY-MM-DD` 格式未封存的暗藏 Bug；後端零額外請求新增 Wilder `ATR14`/`ATR%`、20 日布林帶寬擠壓（`bbWidthPct`）、`BIAS20` 乖離率、均線排列結構（`maAlign`）與 VIP 籌碼集中度（`vipConcPct`）；前端抽出全站共用台股稅費核心 `calcTwTradeCost()`（收掉 `SC-D3`）、個股風控試算新增 `1.5×ATR`／`2×ATR` 動態波動停損快捷鍵、個股抽屜新增機構量化體檢條、大盤情緒燈號升級為官方檔位漲停＋白箱權重得分拆解、升級黑／白雙主題終端機質感樣式；`tests/test_fetch_twse.py` 擴增至 11 項單元測試全數通過。
- **v7.2**：**重度穩定性維護與資料嚴格同日對齊**：修正 `parse_tw_date_iso()` 西元與民國年解析順序；保留除權息日官方漲跌幅同時自動修復歷史正負號反轉汙染；今日除權息個股漲停判定改採官方平盤參考價；法人未公布班次保留前日連買天數不歸零；嚴格限制 `T86` 與當沖只抓當日不回退前日；修正 `backfill_history.py` 上櫃負漲跌雙重取負問題；`tests/test_fetch_twse.py` 擴增至 17 項測試。
- **v7.3**：**全站 CFA／機構金融工程＋資安稽核深度檢修**：
  - **修復 5 項 P0 資料擷取與防汙染漏洞**：修正櫃買中心 TPEx 三大法人（`-Difference` 鍵名＋嚴格同日）、TPEx 融資融券（`MarginPurchaseBalancePreviousDay` 鍵名＋嚴格同日）、TPEx 除權息預告（`ExRrightsExDividendDate` 雙 r 鍵名）；隔離未對齊當日之 VIP 分點不汙染 `stocks.json`/`history.json`/`chips_history.json`/`branchBuys`；當上櫃報價卡前日快取時自動觸發 RWD 備援並禁止把前日上櫃 K 線重複寫入當日歷史。
  - **修復量化指標與算術邊界**：收斂 `_is_tw_limit_up()` 精準核對 6 級距漲停價（排除新上市櫃前 5 日無漲跌幅誤判）並修復歷史除息日連漲停推估；修正平盤 `RSI14` 輸出 `50`（非 `100`）；`ATR14` 略過停牌零價 K 棒；收緊 VIP T+1 `lockedUpCount` 與模擬倉 `lockedWarning` 一字鎖漲停判定；保留 ETF 淨值缺失折溢價為 `null` 不偽造 `0.0%`；修正前端持股攤平負張數、債券 ETF 免稅標籤、減碼／加碼未定義交易日、零股浮點捨入、模擬倉編輯試算參數漏傳與 UTC 跨日日期漂移。
  - **強化前端缺值顯示、安全與隱私**：全站前端統一 `isStockLimitUp()` 6 級距判斷與 `instAvailable`/`marginAvailable`/`dayTradeAvailable` 缺值顯示 `N/A`（排序置底）；`saveLocalState()` 改為逐鍵 `try/catch`；補齊自訂策略、交易日誌、觀察名單筆記、外連網址等 `escHtml()`／`safeHttpUrl()`／`encodeURIComponent()` 防護；清除前端可見文字中殘留的排程／Actions 內部字眼；同步清理重複備份檔（PR #1）；`tests/test_fetch_twse.py` 擴充至 27 項單元測試全數通過。
- **v7.4**：**量化口徑對齊 × 台股稅費與 6 級距漲跌停對稱 × 期交所雙源 CSV 備援**：
  - **模擬倉 `next_open` 口徑統一**：盤中 `T+1 最高／收盤` 統一以實際進場價為分母，「隔夜跳空幅（T+1 開盤 vs 訊號日收盤）」獨立成欄與獨立圖表點標示；修正 `diagnoseStrategy()` 以開盤至收盤實質回落（`avgC - avgO <= -1.5%`）判定「開高走低」，根除跳空續漲誤判。
  - **台股稅費無條件捨去**：`calcTwTradeCost()` 券商手續費與證交稅改採台灣實務 `Math.floor` 無條件捨去至元（保留最低手續費 1 元）。
  - **官方 6 級距跌停對稱與 MA5 滿 5 日口徑**：前後端新增 `_tw_limit_down_price()`／`twLimitDownPrice()` 升級大盤情緒跌停家數與漲停對稱（14:30 未公布班次維持中性基準分）；`ma5`/`aboveMa5` 改為須滿 5 個交易日才計算（不足 5 日為 `null`/`false`），並於 K 線與量化體檢處加註「未還原股價」提示。
  - **期交所 TAIFEX 免費 CSV 備援與過期警示**：新增 `futDataDown`（大／小／微台總未平倉，恢復並自動回補 `mtxRetailRatio`/`tmfRetailRatio`）與 `callsAndPutsDateDown`（外資選擇權買賣權 `txoForeignCallOiNet`/`txoForeignPutOiNet`）雙線免費備援；前端總經戰情室對落後超過 2 個台灣交易日的欄位自動顯示「資料停在 MM/DD」小標籤。
  - `tests/test_fetch_twse.py` 擴增至 32 項單元測試全數通過。
- **v7.5**：**零新外部 API × 實戰超級大升級（7 大升級）**：
  - **全站 12 鍵一鍵備份／還原與跨裝置同步碼**：頂部右側新增精簡「資料備份」按鈕與頁內 Modal，支援一鍵匯出全部 12 組核心鍵（＋自選價位警示）成單一 JSON 或 Gzip／Base64 壓縮跨裝置同步字串（手機↔電腦複製貼上同步）；還原前自動顯示各帳本筆數預覽，提供「合併／覆蓋」模式與格式防呆驗證。
  - **VIP 隔日沖佔比警訊與純波段／外資鎖碼濾網**：即時統計 `vipBuyBrokers[].role` 隔日沖買超佔比，達 ≥70% 於選股表、VIP 合買雷達與抽屜亮出精簡黃燈警訊；籌碼篩選新增「純波段／外資 VIP 鎖碼（排除隔日沖）」。
  - **解放既有沉睡量化指標與重訊徽章**：將多頭排列（`maAlign === 'bull'`）、布林帶寬壓縮（`≤12%`）、低檔 KD 金叉（`K<35`）、未過度追高（乖離 `≤12%`）、VIP 籌碼集中度（`≥15%`）、累計營收年增（`≥20%`）、千張大戶週增與高券資比軋空（`≥30%` 且融資 `≥500` 張）收進既有下拉選單；選股表與自選卡補上精簡重訊小徽章。
  - **個股抽屜「籌碼趨勢雙副圖」**：按需讀取既有 `data/chips_history.json` 與 `data/tdcc_history.json`，於 K 線副圖切換列新增「法人」（近 20 日外資／投信／VIP）與「大戶」（近 8 週 400／1000 張大戶比率，並標註 `tdccDate`）雙副圖。
  - **自選本機到價警示 ＋ ETF 歷史填息天數 ＋ 處置股出關倒數**：自選卡支援選填目標買價／停損價／目標價（獨立鍵 `tw_v75_alerts` 向下相容），頂部自動亮出觸價／破 5MA／重訊警示帶；ETF 頁與抽屜依 `history.json` ＋ `etfDivHistory` 計算歷史填息率與平均填息天數（不足則示 `N/A`）；處置股依台灣休市日曆解析 `disposalInfo` 顯示「距出關剩 N 交易日」（無法解析則安靜略過絕不出 `NaN`）。
  - **2～4 檔個股並排 PK 比較器 ＋ 冷備份歷史覆盤時光機**：選股表與自選卡可勾選 2～4 檔開啟橫向 PK 比較 Modal；VIP 分點頁新增唯讀冷備份時光機，透過瀏覽器原生 `DecompressionStream('gzip')` 按需檢視 `data/archive/` 歷史大盤情緒與當日 VIP 重押榜（不支援舊瀏覽器自動優雅降級）。
  - **零相依前端自動化測試 `tests/test_frontend.mjs`**：以 Node 內建 `node:test` 直接載入 `index.html` 正式函式建立 15 項前端測試並納進 `AGENTS.md` 必跑驗證清單。
- **v7.6**：**小型自營交易室盤後決策系統（5 大升級，維持 `$0/月` 與 6 分頁／12 欄版面）**：
  - **① 上櫃（TPEx）每日現股當沖補齊**：新增 `fetch_tpex_day_trade()`（POST `intraday/stat`，`type=Daily`，嚴格核對根與表內 `trade_date`、股→張），與上市 `TWTB4U` 合併填入 `dayTradeLots`/`dayTradeRatio`/`dayTradeAvailable` 並紀錄 `data_quality.sources.tpex_daytrade`；前端移除「僅上市提供」舊字樣，全市場上市＋上櫃當沖同步生效。
  - **② 上市／上櫃借券賣出餘額與增減／還券**：新增 `fetch_twse_sbl()`（`TWT93U`）與 `fetch_tpex_sbl()`（POST `margin/sbl`），嚴格核對同日、股數相減再轉張，輸出 `sblBalance`/`sblChg`/`sblSell`/`sblReturn`/`sblAvailable`；導入 `should_fetch_sbl()` 時間閘門（隔日補跑 OR 台灣時間 ≥ 20:00 OR 手動 `--force-sbl`），早班靜默輸出 `null`＋`deferred`；前端新增「外資借券大回補 ≥300張」與「外資借券大增 ≥300張」濾網，抽屜與 PK 比較器同步顯示。
  - **③ 期交所「十大特定法人期貨未平倉（近月／全月）」**：於 `fetch_and_update_macro()` 採 `largeTraderFutDown` CP950 CSV 優先、OpenAPI 備援，嚴格過濾 `TX`＋特定法人（`1`）、排除週約 `666666`、全月相容 `999999`/`999912`，寫入 `top10SpecNearNet`/`top10SpecAllNet`/`top5SpecNearNet`/`top10SpecNearBuy`/`top10SpecNearSell` 與 `field_dates.top10SpecNearNet`；前端收進既有總經戰情室期貨卡片群與期現貨判讀。
  - **④ 20/60 日相對大盤強弱評分（RS Rating 1–99 ＋ 超額報酬）**：`macro.json` 滾動保留擴至 90 日並在不足 62 日時自動以 `FMTQIK` 補齊前 3 個月加權指數；`compute_rs_ratings()` 計算全市場普通股（排除 `00*` ETF 與停牌零價股）複合強弱百分位 `rsRating`（1–99）與相對大盤超額報酬 `rs20Pct`/`rs60Pct`（明標未還原股價）；選股表維持 12 欄不加寬，於名稱欄嵌入精簡 `RS` 徽章並新增 `RS 強弱評分` 排序下拉與「強勢領漲股（RS ≥ 85）」濾網。
  - **⑤ 盤後 3 分鐘戰情摘要（純前端零請求 Modal）**：於「動能選股」情緒膠囊旁與「統計」頂部新增「📋 3分鐘戰情」按鈕，開啟 4 步驟自營室摘要 Modal（① 大盤期權一句話定調 → ② 主流與 `RS ≥ 85` 族群聚集度 → ③ 純波段 VIP／RS 法人連買／借券大回補與大賣出 Top 5 與風險雷達 → ④ 今晚自選警示與持股異動優先覆盤，點擊直開 K 線抽屜）。
  - 同步更新 `AGENTS.md`（將 `tw_v75_alerts` 補列進 `localStorage` 保護清單），前後端單元測試擴充至 Python 39 項＋Node 19 項全數通過。
- **v7.7**：**雙站聯動：實驗室實戰驗證版（純前端唯讀鬆耦合，維持 `$0/月` 與 6 分頁／12 欄版面）**：
  - **非同步鬆耦合載入層**：主站 `stocks.json`／`macro.json` 載入完成後，背景平行唯讀請求 `tw-backtest-lab` 兩支公開 JSON API（`strategy_scorecard_api.json`、`broker_dna_api.json`），採 `Promise.allSettled` + 單支 `5000ms` `AbortController` 逾時保護、嚴格結構正規化與 `escHtml()` 清洗；任一失敗／逾時／畸形皆靜默降級、零錯誤彈窗、不留破版空框。
  - **VIP 分點「歷史超額 Alpha 照妖鏡」**：Tab 2 選取分點上方新增精簡「實驗室 DNA」卡片（等級徽章、`style_tag`、T+5 超額 Alpha 紅正綠負、打敗大盤勝率、隔日反手倒貨率 `>=50%` 琥珀警訊、`t5_samples < 10`「樣本累積中」）；個股詳情抽屜各 VIP 分點明細列同步附掛精簡行內徽章（`[等級 · T+5 α ±X.X%]` 並按需標註 `倒貨XX%`／`樣本少`），100% 精準相容半形連字號分點鍵名（如 `凱基-台北`）並阻擋原型鏈污染鍵。
  - **3 分鐘戰情 Modal「實驗室 5 年策略盤勢雷達」**：於第一區「大盤＆期權結構定調」下方顯示當前盤勢與統計區間、精選 `current_regime_fit === 'favorable'` Top 3 策略（依 `robust > pass` 與 Sharpe／OOS CAGR 排序，含胃納量與 `2× 滑價存活` 標籤）、`avoid` 建議避開清單，並附經 `safeHttpUrl()` 保護之外連前往完整 16 組回測報表。
  - **動能選股篩選面板「單行實戰認證條」**：以純函式 `resolveLabStrategyForFilter()` 將既有快速策略與常用籌碼／RS／漲跌幅濾網對應至實驗室策略，動態顯示單行 FDR 分級、盤勢適配燈號、CAGR／Sharpe／MDD／胃納上限，並對 `limit_up_hindsight`／`uses_post_close_data` 策略誠實附註「數據已採嚴格排除盤後前視基準」。
  - 前端自動化單元測試擴充至 **24 項**（後端維持 **39 項**）。
- **v7.8**：**複選疊加濾網＋季財報三率收官版（維持 `$0/月`、單排 6 分頁與選股表 12 欄鎖定）**：
  - **籌碼與均線型態「多條件複選 AND 疊加」＋獨立 `RS ≥` 輸入框**：將原本單選籌碼與型態下拉升級為精簡勾選清單＋可單點 `×` 移除膠囊列（未選時不額外佔用高度，黑／白雙主題高對比、手機好點擊）；支援同時勾選「純波段／外資 VIP」＋「三大法人同步買超」＋「外資借券大回補」並疊加「站上 20MA」等技術／財報條件；新增獨立 `RS ≥ (1–99)` 數字輸入框與既有 `rs_leader` 並存不衝突；新增 `inst_sync`（外＋投＋自皆買）、`inst_buy`（三大法人合計買超）、`above_ma20` 與 4 項季財報條件（資料未就緒時優雅放行）。
  - **舊策略與實驗室認證條 100% 向下相容**：讀取舊版 `tw_v45_custom_presets` 或備份檔時自動將字串型 `chip`/`ma5` 正規化為陣列（`"ALL"` → `[]`、`"inst_buy"` → `["inst_buy"]`），新存策略與模擬倉快照完整保存複選陣列與 `minRs`；同步升級 `resolveLabStrategyForFilter()` 支援陣列與 `minRs >= 85` 對應實驗室策略。
  - **上市／上櫃季財報 EPS 與三率（週更快取＋8 季快照）**：於 `scripts/fetch_twse.py` 串接免費官方端點 `t187ap14_L`、`t187ap17_L`、`mopsfin_t187ap14_O` 與 `mopsfin_187ap17_O`（`timeout=22s`），以 `_atomic_write_json()` 維護 `data/fundamentals_cache.json`（滿 7 天／缺檔／`--force-fundamentals` 才抓取，平日 0 外部請求）與 `data/fundamentals_history.json`（滾動保留 8 季快照）；單源逾時保留舊快取不清空，金融／金控業缺三率維持 `None`（顯示 `N/A`）；僅於具備前一期可比快照且毛利率／營益率／淨利率同步成長時輸出 `threeRatesUp: true`。
  - **前端財報體檢與 PK 比較器**：個股詳情抽屜新增「財報體檢」列（明確標註 YTD 累計期別如 `2026 Q1–Q3 累計`、累計 EPS、三率與「三率三升」徽章）；2–4 檔 PK 比較器新增「季財報 EPS / 三率」比較列；CSV 匯出附帶財報欄位；選股表維持 12 欄不加寬。
  - `.github/workflows/daily-fetch.yml` 支援選用 `force_fundamentals` 手動重抓並顯式納入 `data/fundamentals_cache.json`／`data/fundamentals_history.json`；前後端單元測試擴充至 Python **45 項**＋Node **30 項**全數通過。
- **v7.9**：**首頁自營戰情室＋明日智慧單價位參考版（純前端升級，維持 `$0/月`、單排 6 分頁與選股表 12 欄鎖定，零新增 `localStorage` 鍵）**：
  - **① 首頁頂部可收合「自營盤後戰情室」**：於「動能選股（Tab 1）」篩選面板正上方整合精簡儀表板，標題列即時呈現大盤情緒、實驗室 `v5.2` 盤勢燈號與排雷警訊數；內建 4 頁籤（`① 戰情總覽`／`② 🎯 明日開盤價位`／`③ 🔥 族群資金輪動`／`④ 🛡️ 自選持股排雷`），收合狀態僅存於 `sessionStorage`（不新增 `localStorage` 鍵），並保留「📋 完整戰情」按鈕直開原 3 分鐘戰情彈窗。
  - **② 明日開盤「智慧單價位參考卡」（嚴格不含倉位或張數計算）**：依實驗室 `current_regime` 總開關運作——`bear`（空頭）預設誠實顯示 0 檔警戒（僅可透過明確標註「僅供研究預覽」開關檢視，且附空頭警示）；排除 ETF／處置／漲停／VIP 隔日沖 `≥70%`／實驗室高倒貨分點 `≥45%`，篩選 `RS ≥ 80`、法人或投信買超、站上 20MA、成交值 `≥1 億` 之乾淨波段 Top 5（不足則如實顯示 0 檔）；支援 `1.5× ATR`／`2.0× ATR` 切換並對齊台股 6 階升降單位（Tick）輸出開盤追價上限（昨收 `×1.035`）、動態停損價與幅度 %、移動停利防守線（10MA／20MA 與 `+2×ATR` 參考區間），附「📋 複製智慧單備忘」、「🧪 模擬買進」與直開 K 線抽屜。
  - **③ 族群資金輪動熱力榜（Sector Rotation）**：依官方產業別純前端聚合普通股成交比重、平均漲跌幅、平均 RS、漲停家數與三大法人合計買賣超（缺值置底）；支援 4 種排序並顯示 Top 8 強勢族群卡，點擊直接套用選股表產業篩選並平滑捲動至表格。
  - **④ 自選＆持股「盤後排雷體檢雷達」＋交易日記「一鍵帶入盤勢快照」**：自動掃描去重後的 `tw_v25_watchlist` 與 `tw_v37_holdings`，標記技術面轉弱（破 5MA／20MA）、隔日沖／倒貨主力、空方壓盤（借券單日大增 `≥300` 張）與事件風險（處置／重訊），持股 2 檔以上並計算產業集中度（單一產業佔檔數或市值 `≥50%` 溫和提醒）；交易日記新增表單與平倉視窗皆新增「📸 帶入今日盤勢快照」按鈕（100% 向下相容舊版 `tw_v45_journal`）。
  - **⑤ 對齊實驗室 `v5.2`（18 組策略／5.8 年動態基準）**：`normalizeLabScorecard()`、`buildLabRegimeRadar()` 與戰情彈窗改為動態讀取 `span_years`、`days_count`、`strategy_count`（移除寫死「5 年／16 組」）；`resolveLabStrategyForFilter()` 支援新策略 `rs_trust_combo` 與 `rs_chip_clean`（舊版 API 或抓取失敗維持 100% 靜默降級）。
  - 前端自動化單元測試擴充至 **36 項**（後端維持 **45 項**）。
- **v7.9.1**：**現股存股排行極端殖利率防呆補丁（純前端升級，零新增 `localStorage` 鍵、不動 `data/` 與 `scripts/`）**：
  - **預設排除異常高息 `>20%` 開關**：於「現股存股排行」快捷條件膠囊列新增預設開啟的 `🛡️ 排除異常高息 >20%` 切換鈕，自動過濾如彈性面額超高配股或一次性賣地配息等極端值（並提示已排除檔數），使用者手動關閉後仍可檢視全市場原始排序。
  - **彈性面額（`*`）與異常高息標註＋複利保護**：名稱含 `*` 或官方殖利率 `>20%` 之個股於列旁加註精簡琥珀色小標籤（`⚠ 彈性面額`／`⚠ 異常高息`）；當殖利率 `>25%` 時，全模式（投入本金／反推月領／零股定額）不套用失真指數複利試算，改顯示 `異常不試算`，杜絕如 `5314 世紀*` 算出 50 萬變 88.6 億的失真數字。
  - 前端自動化單元測試擴充至 **39 項**（後端維持 **45 項**）。
- **v7.10**：**三站生態系合體升級（純前端改動，不動 `data/` 與 `scripts/`、零新增 `localStorage` 鍵、維持單排 6 分頁與選股表 12 欄鎖定）**：
  - **① 頂部統一生態切換微條（`#ecoSwitcherBar`）**：於主導覽列正上方加入精簡膠囊切換條（對齊 `tw-macro-pulse` 視覺風格，支援黑／白雙主題與手機橫向滑動），包含 `📡 盤後選股`（本站高亮、`aria-current="page"`）、`🧪 回測實驗室` 與 `🌡️ 動能水溫與輪動` 外連（皆帶 `target="_blank" rel="noopener noreferrer"`），原 6 分頁與選股表 12 欄 100% 不變。
  - **② 跨站 URL 深連結（`?code=` 與 `?sector=`）**：資料載入完成後透過 `URLSearchParams` 解析參數——`?code=` 僅放行 4～6 碼英數並比對全市場開啟個股詳情／K 線抽屜；`?sector=` 僅放行安全字串並精準比對官方產業白名單後切換至動能選股、套用產業篩選（若屬純 ETF 產業自動切換範圍）並平滑捲動至選股表；查無資料或異常值一律靜默略過並清除深連結參數（保留 `#wl=` 與其他查詢參數），全程經白名單驗證與 `escHtml()` 防護。
  - **③ 唯讀鬆耦合串接第 3 站 `market_pulse_api.json`**：沿用 `Promise.allSettled` ＋ 5000ms `AbortController` 逾時與靜默降級模式，背景讀取 `tw-macro-pulse` 公開 API；於首頁「自營盤後戰情室」（標題摘要與總覽頁籤）及「3 分鐘戰情 Modal」呈現動能水溫（EMA3 / 今日分數）、階段燈號（`bear_override === true` 時明確亮出 `⚠ 空頭反彈`）、鎖板率、昨漲停均報與 Top 3 主流族群（點擊可套用篩選，附直達外連）；於「自選＆持股盤後排雷體檢雷達」比對 `vip.dump_watchlist_top5`，命中者置頂並亮出醒目 `💣 明日隔日沖倒貨高危` 標籤提醒開盤防倒貨；同步將 `<title>`／`<footer>` 中「雙站實驗室 v5.2」更新為「三站生態鏈」。
  - 前端自動化單元測試擴充至 **43 項**（後端維持 **45 項**），同步更新 `manifest.json` 與 `AGENTS.md`（納入第 3 站唯讀邊界說明）。
- **v7.11**：**四站生態系合體 ＋ `fundamental_api` v2.0 與 `market_pulse_api` v2.0 唯讀整合（純前端升級）**：
  - 頂部生態微條升級為四站（新增 `📊 白話基本面` 外連至 `tw-fundamental-lab`）；背景平行唯讀讀取 `fundamental_api.json` 5 欄精簡位元遮罩 `[vm, vp, rm, ry, fl]`，於選股表／自選卡顯示精簡基本面徽章（`🔥`／`💨`／`⚠️`）、個股抽屜顯示「📊 基本面 30 秒速覽」膠囊列與河流圖深連結；同步消費 `market_pulse_api` v2.0 之融資維持率、高標核按鈕、Top 3 次題材與 `dt_pure_net_yi`；前端測試擴充至 **49 項**。
- **v7.12（v7.12a）**：**四站單一真實來源對齊 ＋ 四維主動閘門與明日智慧單防雷（不動 `data/`、零新增 `localStorage` 鍵、維持單排 6 分頁與 12 欄鎖定）**：
  - **① VIP 分點四軌前端切分（不動後端 `role` 契約）**：`scripts/fetch_twse.py` 之 27 家 `VIP_BROKERS_CONFIG` 維持原 `role` 契約不變；前端新增 `BROKER_HQ_NAMES = new Set(['凱基', '元大', '富邦', '統一', '群益金鼎'])` 區分四軌（外資券商 5／波段型分點 3／純隔日沖 14／總公司避險 5）；`calcVipPurity()` 計算 `pureDayTradeLots`/`hqLots`/`hqCount`/`swingForeignLots`，`dayTradePct` 分子與分母皆剔除 5 家總公司（分母為 0 時歸零且 `isDayTradeHeavy = false`、`isPureSwingForeign = false`）；VIP 分點頁、個股抽屜、T+1 統計表與冷備份時光機清楚標示 `總公司避險` 角色徽章。
  - **② 2026–2027 台灣休市日曆雙處同步 ＋ 25 條次題材對齊**：前後端（`scripts/fetch_twse.py` 與 `index.html`）`TW_MARKET_HOLIDAYS` 同步至 `tw-macro-pulse` 官方勘誤版（36 日，含 `2026-09-28`、`2026-10-26`、`2027-02-02/03` 結算無交易、`2027-02-11` 開紅盤、`2027-02-26` 照常交易）；`BUILTIN_GROUPS` 完整保留 10 組台灣集團股並擴充對齊全部 25 條 `SUBTHEMES_SPEC`（共 35 組）；強化 `?sector=` 深連結同時支援官方產業名、次題材 ID（如 `?sector=th_cpo`）與次題材名稱。
  - **③ 四維主動篩選閘門 ＋ 首頁「⚡ 一鍵四維嚴選」**：選股濾網新增 4 組四維開關（`💎 純波段主導`、`🌊 動能站 Top 3 次題材`、`🔥 真業績助攻`、`🛡️ 排除基本面紅燈`，嚴格不排除 `fl & 4` 一般流通 CB 以免誤殺主流股，外部 API 未就緒時優雅放行）；首頁戰情室標題新增「⚡ 一鍵四維嚴選」捷徑（自動套用 `RS ≥ 80` ＋純波段主導＋真業績助攻＋排除紅燈，未就緒時降級本機條件並 Toast 提示）。
  - **④ 明日開盤智慧單四維自動防雷**：`buildSmartOrderCandidates()` 結合 `pulseData`（大盤融資維持率 `< 140%` 或 `high_board_nuke.alert`／`today_nuke_cnt > 0` 亮系統性降溫警示）與 `fundData`（自動排除 `rm > 0`/`fl & 8`/`seps === 3`/`db === 3` 硬地雷並於副標顯示排除家數；僅命中 `fl & 4` 流通 CB 不排除並標示 `🎫 有流通CB（請核對基本面站市價與轉換壓）`），嚴守空頭預設 0 檔保護與畫面／備忘零建議張數。
  - 前後端測試擴充至 Python **47 項**＋Node **54 項**全數通過，同步更新 `manifest.json` 與 `AGENTS.md`（註記四站唯讀契約）。
- **v7.12（v7.12b）**：**同源 5 MB `localStorage` 空間健檢、安全封存瘦身與跨站唯讀契約守衛（收尾版，零新增 `localStorage` 鍵、不動 `data/` 與任何姊妹站）**：
  - **① 資料備份 Modal「同源瀏覽器儲存空間健檢」**：掃描同源 `localStorage` 全部鍵並以 UTF-16 byte（`(key.length + value.length) * 2`）計算佔用 KB／`5,120 KB`，呈現總使用率進度條（`>= 70%` 轉琥珀警示色並顯示溫和提醒）與前 6 大佔用鍵（明確徽章區分 `主站`〔`tw_v*`〕vs `姊妹站（唯讀）`〔`tw_lab_*`、`tw_pulse_*`、`tw_fund_*` 或其他〕，絕不提供任何刪除或修改姊妹站鍵之按鈕）。
  - **② 安全封存瘦身（清理 180 天前舊紀錄）**：點擊開啟頁內確認面板（嚴禁 `confirm()`），預覽將清理筆數（僅掃描 `tw_v45_journal` 早於 180 天前舊日記與 `tw_v65_paper` **已平倉且平倉日超過 180 天**之舊紀錄；絕不動未平倉模擬倉、自選、持股成本、自訂群組與任何姊妹站鍵）；若為 `0` 筆顯示友善提示不改動資料，若 `> 0` 確認後**先自動觸發下載完整 JSON 備份檔**，再逐鍵 `try/catch` 寫回並即時刷新配額進度條與帳本統計。
  - **③ 跨站唯讀契約守衛測試與文件收尾**：`tests/test_fetch_twse.py` 補齊 `stocks.json`、`brokers.json`、`macro.json` 核心欄位鍵名契約斷言（守護動能站與基本面站唯讀契約）；`tests/test_frontend.mjs` 補齊 UTF-16 配額、主站／姊妹站分類、180 天安全瘦身與備份優先流程測試；前後端測試總數更新為 Python **49 項**＋Node **57 項**全數通過。
- **v7.12（v7.12c）**：**VIP 分點動態行為提醒徽章（純前端升級）**：
  - 於「VIP 分點」分點選擇膠囊與單一分點詳情卡，讀取既已唯讀載入之 `state.labBrokerDna`，動態掛出高反手（`>= 35%`）、波段／外資偏短打（`>= 30%`）與近期正 Alpha（`t5_alpha_pct > 0`）行為微標；前端測試擴充至 **59 項**。
- **v7.13**：**2027 實證實裝版（純前端升級，零 `data/`／Python／姊妹站異動、零新增 `localStorage` 鍵、維持單排 6 分頁與選股表 12 欄鎖定）**：
  - **① 明日開盤智慧單新增寬幅災難停損模式（嚴守零建議張數）**：`calcSmartOrderLevels()`、`buildSmartOrderCandidates()` 與 `formatSmartOrderMemo()` 透過 `normalizeSmartStopSpec()` 支援 `-20% 災難停損（推薦・無封頂）`（`pct_20`）與 `-15% 災難停損（無封頂）`（`pct_15`），按台股 6 階 Tick 對齊（無 `atr14` 時仍可計算停損價），並將停利說明標示為「時間出場 `T+20～T+60`、不設 `+15%` 封頂」；複製備忘同步支援新模式且嚴格不含任何建議張數／股數。
  - **② 選股器新增一鍵 `✅ 基礎獲利營收（PIT_Basic）` 開關**：新增純函式 `passesPitBasic(s, fundEntry)`（100% 支援離線 `stocks.json` 並結合 `state.fundData`），檢查月營收正成長、TTM 獲利為正與非金融本業營益為正（豁免金融／金控／保險／證券類股）；加入四維閘門膠囊與型態選單，不破壞既有 `🔥 真業績助攻` 與 `⚡ 一鍵四維嚴選`。
  - **③ 4 大高反手毒王（`>= 5%` 無外資）專標與禁空鎖死警語**：定義 `TOP4_DT_TOXIC_BROKERS`（`凱基-城中`、`統一-城中`、`群益金鼎-大安`、`凱基-站前`）；VIP 分點膠囊與詳情卡升級為 `☠️高反手 {pct}%`（離線仍標示 4 大毒王）、`⚠️近期偏短打 {pct}%` 與 `⭐近期正Alpha`；新增 `calcTop4ToxicDumpRisk(s)`，當漲停或大漲 `>=5%` 且 4 大毒王合計買超佔當日成交量 `>=5%` 且無 8 家波段外資同買時，於 VIP 合買雷達與個股詳情抽屜亮出 `☠️ 4大毒王倒貨高危（開高0~5%慎防倒貨｜≥+5%禁空防鎖死）`（全程 XSS 跳脫）。
  - **④ 首頁戰情室與盤後簡報串接 `tw-macro-pulse` v2.2 四階倉位紅綠燈**：`normalizePulseApi()` 向下相容補收 `position_guide`（含 `tier`、`label`、`pct_label`、`max_slots`、`reason`、`capitulation_override`、`override_note`；舊版 API 靜默不渲染）；透過 `buildPositionGuideStripHtml()` 於 `buildPulseSummaryHtml()` 與首頁戰情室標題摘要列顯示「🚦 建議倉位：`{pct_label}`（最多 `{max_slots}` 檔）」。
  - 同步更新 `manifest.json`、`AGENTS.md` 與 `tests/test_frontend.mjs`（前端測試擴充至 **65 項**，後端維持 **49 項**）。
- **v7.14**：**MACD 紅綠柱金叉 ＋ 基礎技術篩選強化（零新增網路請求、零 `data/` 異動、零新增 `localStorage` 鍵、維持單排 6 分頁與選股表 12 欄鎖定）**：
  - **① 後端純本地技術指標補齊（`scripts/fetch_twse.py`）**：新增與前端 `calcMacdSeries()` 公式完全對齊之 `_ema_vals()`／`_compute_macd(closes)`（滿 35 根才輸出，否則 `None`），寫入 `macdDif`、`macdDem`、`macdOsc`、`macdPrevOsc`（3 位小數）；擴充 `_compute_kd9_with_prev()` 補存 `prevK9`、`prevD9`（保留既有 `_compute_kd9()` 介面與 `k9`/`d9` 不變）；由 `closes` 直接計算 `isNewHigh20`、`isNewHigh60`（嚴格大於前高，平盤不誤觸）。
  - **② 前端複選篩選強化與舊資料優雅降級（`index.html`）**：`均線／動能型態` 新增 `macd_gold`（MACD 綠轉紅翻紅第 1 天）、`macd_gold_above0`（MACD 零軸上金叉）、`above_ma60`（站上季線）、`ma_bull_4`（四線多頭排列 5>10>20>60）、`new_high_20`（創 20 日收盤新高）、`vol_surge_15`（帶量攻擊量比 `>= 1.5x` 且有效天數 `>= 3`）；既有 `kd_gold_low` 升級為真正的今日低檔金叉（有 `prevK9/prevD9` 時須滿足昨日 `K<=D`、今日 `K>D` 且 `K<35`；舊資料缺 `prevK9/prevD9` 時向下相容退回原判）。
  - **③ 個股詳情抽屜 `openDetail(code)` 精簡技術徽章**：新增 `buildDetailTechBadgesHtml(s)`，依序顯示 `✨ MACD零軸上金叉`／`✨ MACD綠轉紅` 與 `🏔️ 創60日高`／`🏔️ 創20日高`（全程 `escHtml()` 跳脫）。
  - 同步更新 `manifest.json`、`AGENTS.md`、`tests/test_fetch_twse.py`（**53 項**）與 `tests/test_frontend.mjs`（**71 項**）。
- **v8.0**：**Quiet Luxury 靜奢私人機構終端（全站美編去 AI 味換皮 ＋ 首屏減法與手機順手化，零後端／`data/`／姊妹站異動、零新增 `localStorage` 鍵、維持單排 6 分頁與選股表 12 欄鎖定）**：
  - **永久舊版備份與一鍵回滾**：改版前已於 `main`（`b9ee516`）建立並推送標籤 `v7.14-classic-ui-backup` 與分支 `backup/v7.14-classic-ui`；若需隨時還原舊版經典介面，可執行：`git checkout v7.14-classic-ui-backup -- index.html manifest.json`。
  - **① 雙主題 Quiet Luxury 設計系統（Alabaster Light × Matte Obsidian Dark）**：於 `<head>` 新增 `<meta name="color-scheme" content="light dark" />`、動態 `#themeColorMeta`、`Inter`／`Noto Sans TC`／`JetBrains Mono` 字體、`tabular-nums` 與集中式 `:root`／`html.dark` 設計變數層（淺色暖象牙雪花石膏 `#F6F5F1`／絲白 `#FFFFFF`／墨黑主鈕 `#141518`；暗色啞光黑曜石 `#090A0D`／`#111318`／象牙白主鈕 `#F3F2EE`），全面移除藍紫暗底與厚重 `bg-gradient-*` 漸層，統一「主行動 1 顆墨黑／象牙白 CTA ＋ 中性 `1px` 外框工具鈕」，收斂圓角至 `12px`／`8px` 並加入 `scrollbar-color`（含 `@supports not` 回退）、`forced-colors` 與高對比 `focus-visible`。
  - **② 導覽、英雄卡、全分頁／彈窗與圖表色票對齊**：`#ecoSwitcherBar` 改為極簡分段樣式、桌面 6 主分頁改為水平細底線分頁列；VIP 雷達／ETF／現股存股英雄卡統一為啞光黑曜石 `.ql-hero-dark`；所有抽屜／彈窗補齊 `100dvh`／`90dvh` 防止手機切頂；同步對齊 Lightweight Charts K 線圖與全部 Chart.js 圖表之深淺雙主題網格與字色。
  - **③ 首屏漸進式減法與手機端（`375×620`）順手化**：`#advancedFilters` 預設收合（點擊 `#toggleAdvancedBtn` 展開並同步 `aria-expanded` 與文字）；`loadCockpitCollapsedPref()` 在未設定 `sessionStorage` 時於手機寬度（`< 640px`）預設收合 `#homeCockpitBody`（桌機預設展開）；手機端常用按鈕與導覽列高度 `>= 36px`，選股表首欄（星／PK）固定 sticky 方便橫滑。
  - 同步更新 `manifest.json`（`#090A0D`）、`AGENTS.md` 與 `tests/test_frontend.mjs`（新增 3 項 v8.0 測試，總計前端 **74 項**＋後端 **53 項**全數通過）。
- **v8.1**：**交易日誌與模擬倉「🧠 月度自營交易教練覆盤」一鍵複製 Prompt（純前端升級，零後端／`data/`／姊妹站異動、零新增 `localStorage` 鍵、維持單排 6 分頁與 12 欄鎖定）**：
  - **① UI 入口（不影響首頁，沿用 v8.0 `.ql-btn` 樣式）**：於自選 → 交易日誌（`#wsub-journal`）工具列新增 `#tjCoachPrivacyCheck`（預設勾選 `隱私模式(僅出%)`，不寫入 `localStorage`）與 `#tjCopyCoachPromptBtn`（`🧠 交易教練覆盤`）；於模擬倉（`#wsub-paper`）工具列新增 `#ppCopyCoachPromptBtn`（`🧠 模擬倉教練覆盤`，同步套用隱私模式開關）。
  - **② 純函式 `buildTradingCoachPrompt(records, stats, opts)`**：嚴格隱私保護（`hideMoney === true` 時不輸出任何本金、損益金額、張數或成本總額，僅輸出勝率、均賺／均賠 %、盈虧比、期望值 %、最大連虧、策略拆解、星期勝率與逐筆 % 明細）；無紀錄時回傳空字串並以 Toast 提醒「尚無交易紀錄可覆盤」；內建 6 大自營教練覆盤章節、3 張診斷圖表規格與跨 AI（Claude Artifacts / Gemini Canvas / ChatGPT / 純文字）自動成檔協議。
  - 同步更新 `manifest.json`、`AGENTS.md` 與 `tests/test_frontend.mjs`（新增 4 項測試，總計前端 **78 項**＋後端 **53 項**全數通過）。
- **v8.2**：**跨站張力照妖鏡（錯殺初醒 × 高檔撕裂，純前端零後端與資料檔異動、零新增 `localStorage` 鍵、維持單排 6 分頁與 12 欄鎖定）**：
  - **① 純函式引擎 `calcCrossSiteTension(s, fundRec, isBearRegime)`**：直接複用 `data/stocks.json`、`fundamental_api.json`（5 欄 `[vm, vp, rm, ry, fl]`）與 `market_pulse_api.json` 體制狀態；ETF 或缺 `fundRec` 時優雅降級不誤擋。
    - `bullWake`（💎 錯殺初醒）：真業績（`verdict === 1`、`ry >= 15`）＋便宜區（`vp <= 30`）＋零硬地雷且非隔日沖主導＋位置限制（`RS 45~84`、`distMa20Pct` `[-2, 12]` 或站上 `20MA`）＋至少 1 項剛點火訊號（MACD 綠轉紅／量增站上 20MA／低波動收斂創高／純波段外資站上月線）。
    - `bearCrack`（⚡ 高檔撕裂）：盤面強勢（創 20 日高／漲停／漲幅 `>=5%`／`RS >= 85`，空頭體制降至 `80`）**且**底層結構裂縫 `>= 2` 項（隔日沖主導／紅燈 bitmask／空氣局或高檔鈍化／現增撥券／自結轉虧／深度塞貨／高估值 `vp >= 75` 伴隨流通 CB 輔助證據；單獨 CB 絕不誤觸）。
  - **② `#fourDimGateBar` 張力膠囊與詳情抽屜／智慧單提示**：在既有四維閘門列分隔線後新增 `💎 錯殺初醒` 與 `⚡ 高檔撕裂` 一鍵切換膠囊（含即時命中檔數與 `aria-pressed`）；`renderDetailAdvStrip()` 動態顯示 `#dTensionBullStrip`／`#dTensionBearStrip`（未命中完全不佔位）；明日開盤智慧單卡片若命中 `bearCrack` 自動加註 `⚡ 高檔撕裂（點詳情檢視）`。
  - 同步更新 `manifest.json`、`AGENTS.md` 與 `tests/test_frontend.mjs`（新增 6 項測試，總計前端 **84 項**＋後端 **53 項**全數通過）。
- **v8.2.1**：**2027 跨年邊界稽核防雷 ＋ 5 座研究站統一導覽列 ＋ AI 教練報告 PDF 沙盒防呆（零 `data/` 異動、零新增 `localStorage` 鍵、維持單排 6 分頁與 12 欄鎖定）**：
  - **① 2026→2027（民國 115→116）深度稽核與測試**：逐項檢核 `parse_tw_date_iso`、`roc_to_iso`、`_roc_or_ymd_to_iso`、`_parse_fin_period`、`fetch_monthly_revenue`（`11512`→`2026-12`／`11601`→`2027-01`）、2027 全 18 日 `TW_MARKET_HOLIDAYS`、`build_etf_dividend_fields` 跨年年化與 `calcCrossSiteTension` 邊界值，**未查出跨年程式暗病**；於 `tests/test_fetch_twse.py` 補上 4 項 2027/民國 116 跨年單元測試（後端總數 **57 項**）。
  - **② 5 座研究站統一導覽列與產業圖譜直連**：於頂部 `#ecoSwitcherBar` 新增第 5 顆研究站連結 `🗺️ 產業圖譜`（`https://traderdreamk.github.io/tw-industry-atlas/`）；於個股詳情抽屜 `openDetail(code)` 跨站連結區新增 `🗺️ 產業上下游`（`?tab=stock&stock=${code}`，帶 `target="_blank" rel="noopener noreferrer"`）。
  - **③ AI 交易教練報告 PDF 沙盒防呆標準**：更新 `buildTradingCoachPrompt()` HTML 報告規範為預設 Quiet Luxury 淺色紙本（白底黑字＋深淺切換鈕）、強制原生高解析度內嵌 `<svg>` 圖表（防手機列印 PDF 空白），並要求列印按鈕偵測受限 `iframe` 沙盒、受限時於頁內引導複製 HTML 貼至 `https://traderdreamk.github.io/tw-fundamental-lab/report-pdf.html` 轉存 PDF。
  - 同步更新 `manifest.json`、`AGENTS.md` 與 `tests/test_frontend.mjs`（新增 3 項測試，前端總數 **87 項**）。

## 8. 未來候選擴充方向（尚未實作）

- 模擬倉若新增自動盤中停損／停利規則，採保守「同日雙觸價時停損先觸發」原則。
- 若未來有需要，可評估建立除權息還原係數表以支援「還原技術指標」與「ETF 含息總報酬」。
- （若未來需真正登入鎖門）將 repo 轉為 Private 並搭配 Cloudflare Pages + Cloudflare Zero Trust Access（免費上限 50 人）。
