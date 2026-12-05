# 台股智選 TW-Screener（全免費盤後自動選股網站）

這是一套 **月費 $0、免租主機、免申請 API Key** 的台灣股市盤後自動化選股網站專案。

## 系統架構

1. **資料抓取（GitHub Actions + Python）**：每週一至五台灣時間 **14:30** 與 **16:30** 自動執行 `scripts/fetch_twse.py`，向官方免費公開介面抓取上市（TWSE）與上櫃（TPEx）收盤行情、本益比、殖利率、股價淨值比與三大法人買賣超，輸出為 `data/stocks.json`。
2. **網站託管（GitHub Pages）**：免費提供 HTTPS 靜態網頁託管，`index.html` 開啟時會自動載入 `data/stocks.json` 並呈現紅漲綠跌看盤介面、一鍵選股策略、自選追蹤清單與市場統計圖表。

## 5 分鐘免費上線步驟

1. 登入 [GitHub](https://github.com/)，建立一個新的 **Public** Repository（例如 `tw-stock-screener`）。
2. 將本套件解壓縮後的全部檔案（含隱藏資料夾 `.github/workflows/daily-fetch.yml`）上傳並推送至 `main` 分支。
3. 前往專案 **Settings → Actions → General → Workflow permissions**，勾選 **Read and write permissions** 並儲存。
4. 前往專案 **Settings → Pages**，Source 選擇 **Deploy from a branch**，Branch 選擇 `main` 與 `/ (root)` 並儲存。
5. 點擊專案上方的 **Actions** 分頁 → 選取 **Daily Taiwan Stock Fetch** → 點擊 **Run workflow** 手動執行第一次抓取。約 20 秒後重新整理您的 GitHub Pages 網址，即可看到當日完整上市櫃真實盤後行情！

## 官方免費資料來源

- 臺灣證券交易所 OpenAPI：`STOCK_DAY_ALL`、`BWIBBU_ALL`
- 臺灣證券交易所報表 API：`T86`（三大法人買賣超日報）
- 證券櫃檯買賣中心 OpenAPI：`tpex_mainboard_daily_close_quotes`、`tpex_mainboard_peratio_analysis`、`tpex_3insti_daily_trading`
