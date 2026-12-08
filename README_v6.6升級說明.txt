台股智選 v6.6｜每日稀缺資料自動壓縮冷備份（21分點／注意處置／總經／重訊／集保）
================================================================================
這次完全不動前端 index.html，也不會覆蓋你現有的 data/ 資料夾。

【新增內容】
1. 每日壓縮檔：data/archive/YYYY-MM/YYYY-MM-DD.json.gz
   完整封存：21 VIP 分點買賣超明細、注意／處置公告文字、當日總經與期權未平倉、
   當日 MOPS 重訊與財經 RSS 標題、ETF 淨值折溢價、全市場 35 欄精簡行情。
2. 每週集保檔：data/archive/tdcc/YYYYMMDD.json.gz
   每週只存 1 份不重複（初次執行會自動把 tdcc_history.json 內既有各週一併封存）。
3. 輕量總目錄：data/archive/index.json（供未來回測專案一鍵讀取）。
4. 雙重防護：
   - 防 Git 膨脹：只在 21:30 結算班寫入 1 次，且內容 SHA-256 相同就自動略過。
   - 防漏天安全網：每次 14:30 覆寫新行情前，若前一日還沒封存，會先自動搶救封存！
     （所以你上傳後，就算不手動按，2026-12-07 也會在 12/08 14:30 覆寫前自動救下來。）

【GitHub Desktop 4 步更新】
1. 在 GitHub Desktop 先按「Fetch origin」→「Pull origin」（很重要，先把最新 data/ 拉下來）。
2. 點「Show in Explorer」，在 tw-stock-screener 最外層「空白處」點一下。
3. 把解壓後的這 3 個項目全選複製貼上並取代：
   - scripts（資料夾）
   - .github（資料夾，注意 Windows 若看不到點開頭資料夾，請勾選「檢視 → 顯示 → 隱藏的項目」）
   - PROJECT_MEMORY.md（同步更新至 v6.6）
4. 填 Summary「v6.6 daily cold archive」→「Commit to main」→「Push origin」。

【選做：馬上驗證（5 秒）】
Push 完若想立刻看到 2026-12-07 第一份備份誕生：
到 GitHub 網頁版 → Actions → Daily Taiwan Stock Fetch → Run workflow
→ mode 選「archive_only」→ 按綠鈕 Run workflow！
跑完檢查 data/archive/2026-12/2026-12-07.json.gz 與 data/archive/index.json 出現即大功告成。
（不手動按也沒關係，明天下午 14:30 跑盤後時會自動先幫你把 12/07 封存下來。）
