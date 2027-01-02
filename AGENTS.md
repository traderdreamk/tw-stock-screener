AGENTS.md — 台股智選 TW-Screener 最高開發守則
​本文件為 traderdreamk/tw-stock-screener 的永久開發規範。所有雲端代理（Antigravity Remote Agents）在修改任何程式碼前，必須先完整閱讀本文件與 PROJECT_MEMORY.md，並嚴格遵守以下所有紅線。
​1. 專案定位與邊界
​網站：https://traderdreamk.github.io/tw-stock-screener/（GitHub Pages 靜態託管 + GitHub Actions 自動抓取）。
​核心原則：永久維持 $0/月 免費公開資料源架構（TWSE / TPEx / TAIFEX / TDCC / MOPS / 公開 RSS / 嘉實 eBrokerDJ），禁止引入任何付費 API、後端資料庫或需付費託管的服務。
​專案邊界：僅限修改 tw-stock-screener 相關檔案，絕不混入或改動獨立專案 tw-backtest-lab、tw-macro-pulse 與 tw-fundamental-lab（前端僅允許透過四站唯讀鬆耦合契約背景讀取公開 API：`strategy_scorecard_api.json`、`broker_dna_api.json`、`market_pulse_api.json` 與 `fundamental_api.json`，並須具備 5 秒逾時與靜默優雅降級；`scripts/fetch_twse.py` 中 27 家 `VIP_BROKERS_CONFIG` 原 `role` 契約維持不變，前端分軌切分與 2026–2027 休市表／25 條次題材須與 `tw-macro-pulse` 單一真實來源對齊）。
​2. 絕對紅線（違反即退回）
​1. 嚴禁修改或覆蓋 data/ 目錄：data/ 內的所有 JSON 與 data/archive/*.json.gz 均由 GitHub Actions 排程自動維護。開發與修補 PR 絕不可修改、刪除或提交 data/ 內的任何檔案。
​2. 嚴禁更名或破壞 12 組核心 localStorage 鍵名與 tw_v75_alerts：使用者的自選、持股帳本、交易日誌、模擬倉與到價警示皆存於瀏覽器本機，以下 12 組核心 key 與 v7.5 附加鍵 tw_v75_alerts 必須 100% 向下相容、永不更名：
​tw_v25_watchlist、tw_v25_notes、tw_v25_theme
​tw_v30_vip_threshold、tw_v36_etf_combo、tw_v37_holdings
​tw_v45_custom_presets、tw_v45_journal、tw_v45_risk_cap、tw_v45_risk_pct
​tw_v55_custom_groups、tw_v65_paper
​tw_v75_alerts（v7.5 選用附加鍵：自選股目標買價／停損價／目標價本機警示，須納入全站備份）
​所有 localStorage 讀寫必須逐鍵以 try/catch 隔離，防止單鍵損毀波及其他帳本。
​3. 台股市場慣例鐵律：
​嚴格遵守 紅漲綠跌（.tw-up 紅 / .tw-down 綠）。
​單位精準標示：張、股、億、口。
​交易成本統一由 calcTwTradeCost() 計算（券商手續費預設 28 折低消 1 元；普通股證交稅 0.3%、當沖 0.15%、股票 ETF 0.1%、債券 ETF 00xxxB 免稅 0%）。
​4. 前端安全與隱私鐵律：
​外部資料與使用者輸入插入 innerHTML 前，一律使用 escHtml()；外部連結一律經過 safeHttpUrl()。
​禁止使用原生 alert()、confirm()、prompt()，一律改用站內 Toast 或 Modal。
​保留 index.html 的 noindex, nofollow、no-referrer 與 robots.txt。
​禁止在前端可見介面暴露 GitHub Actions、排程名稱、後台按鈕或內部錯誤堆疊。
​維持單排 6 分頁頂部導覽列與黑／白雙主題（Obsidian Dark + Crisp Light）對比度一致性。
​5. 資料品質與原子寫入：
​scripts/fetch_twse.py 所有 JSON 寫入必須使用 _atomic_write_json()。
​盤後同日資料（T86、MI_MARGN、TWTB4U／TPEx 當沖、TWT93U／TPEx 借券）必須嚴格對齊當日 trade_date，不得回退抓前一日資料混算；缺失值回傳 None（前端顯示 N/A），不可偽裝成 0。
​保留核心行情熔斷保護（上市 < 400 或上櫃 < 200 檔即中斷寫入，保護前一份有效資料）。
​3. 版本號與文件同步規範
​版本遞增規則：一般功能升級或重度修補以 +0.1 遞增（例如 v7.2 → v7.3）；除非使用者明確要求超大型架構改版，否則絕不一次跳 +0.5。
​每次發版需同步更新版本號於：index.html（<title>、<h1>、footer）、scripts/fetch_twse.py（payload.version / schema_version）、manifest.json、.github/workflows/*.yml，並在 PROJECT_MEMORY.md 補上繁體中文變更紀錄（不可寫入任何個資、Email、密碼或個人持股）。
​4. 每次提交前的必跑驗證指令
​在提出變更或建立 Pull Request 前，必須在沙盒中執行並確認全部通過：# 1. Python 語法檢查
python3 -m py_compile scripts/fetch_twse.py scripts/backfill_history.py tests/test_fetch_twse.py

# 2. 執行全部後端單元測試（目前 57 項；新增後端邏輯須同步補寫測試）
python3 -m unittest discover -s tests -v

# 3. 驗證 index.html 內嵌 JavaScript 語法（無語法錯誤）
python3 -c "import re, subprocess, tempfile, os; html=open('index.html',encoding='utf-8').read(); js='\n;\n'.join(re.findall(r'<script[^>]*>(.*?)</script>', html, re.S)); f=tempfile.NamedTemporaryFile('w',suffix='.js',delete=False,encoding='utf-8'); f.write(js); f.close(); r=subprocess.run(['node','--check',f.name],capture_output=True,text=True); os.unlink(f.name); assert r.returncode==0, r.stderr; print('JS OK')"

# 4. 執行零相依前端自動化單元測試（Node 內建 node:test，目前 87 項；新增前端核心邏輯須同步補寫測試）
node --test tests/test_frontend.mjs
5. Git 與協作工作流
​一律開新分支並建立 Pull Request，附上繁體中文（台灣）白話變更摘要與測試結果，等待專案擁有者於手機或網頁審閱後再合併，禁止直接強制推送（force push）至 main。
​溝通與註解預設使用繁體中文（台灣），說明技術改動時請用直白易懂的語言講清楚「改了什麼、對使用體驗有什麼好處」。
