# 台股每日選股篩選程式

## 這是什麼
每個交易日收盤後自動：
1. 抓「上市+上櫃」當日漲幅前200檔
2. 對這200檔套用4項指標條件篩選
3. 把結果透過 LINE + Email 發送給你

不需要自己開電腦——用 GitHub Actions（免費）在雲端每天自動跑。

---

## 部署步驟（一次性設定）

### 1. 建立 GitHub 帳號與repository
1. 到 https://github.com 註冊帳號（免費）
2. 建立一個新的 **Private** repository，例如取名 `tw-stock-screener`
3. 把這個資料夾內所有檔案上傳上去（可以直接在GitHub網頁上「Add file → Upload files」拖拉上傳）

### 2. 申請 FinMind API Token（免費，用於抓歷史股價）
1. 到 https://finmindtrade.com/ 註冊帳號
2. 登入後在會員中心找到你的 API Token
3. 先用免費額度測試即可，若之後額度不夠可考慮升級付費方案

### 3. 設定 LINE 通知（LINE Messaging API，取代已停用的LINE Notify）
1. 到 https://developers.line.biz/ 用你的LINE帳號登入
2. 建立一個 Provider，再建立一個 **Messaging API Channel**
3. 在該Channel設定頁面，取得 **Channel access token**（長期有效那種）
4. 用手機LINE掃描該Channel的QR Code，把這個官方帳號加為好友（不加好友收不到訊息）
5. 取得你自己的 **User ID**：可以在Channel設定頁的「Basic settings」或串接一個簡單的webhook取得（LINE官方文件有教學：https://developers.line.biz/en/docs/messaging-api/getting-user-ids/）

### 4. 設定 Email 寄送（以Gmail為例）
1. 用一個Gmail帳號當作寄件者
2. 到 Google帳號設定 → 安全性 → 開啟兩步驟驗證
3. 產生一組「應用程式密碼」(App Password)，這組密碼用在程式裡，不是你的Gmail登入密碼

### 5. 在 GitHub repository 設定 Secrets
到你的 repository → Settings → Secrets and variables → Actions → New repository secret，依序新增：

| Secret名稱 | 值 |
|---|---|
| FINMIND_TOKEN | 你的FinMind token |
| LINE_CHANNEL_TOKEN | 你的LINE Channel access token |
| LINE_USER_ID | 你的LINE User ID |
| EMAIL_FROM | 寄件Gmail帳號 |
| EMAIL_PASSWORD | Gmail應用程式密碼 |
| EMAIL_TO | 你想收信的Email地址 |

### 6. 測試執行
到 repository 的 **Actions** 分頁 → 選擇「每日台股選股」workflow → 點 **Run workflow** 手動觸發一次，
確認能收到LINE和Email通知，並檢查執行紀錄（log）有沒有錯誤。

設定完成後，程式會在每個交易日（週一到週五）台灣時間下午3點自動執行，不需要再手動操作。

---

## 重要提醒 / 已知限制

1. **欄位名稱可能會變**：TWSE / TPEx 的公開資料格式偶爾會調整欄位名稱，如果程式開始報錯，
   第一步先檢查 `get_twse_daily_all()` / `get_tpex_daily_all()` 抓回來的資料欄位是否有變動。
2. **月線定義**：程式把「當月進行中的月K」用「今日收盤價」代表，這是因為月份還沒結束、月K還沒定案。
   如果你想要的是「已經走完的月份」才比較，可以再跟我說，邏輯要微調。
3. **本機未實際測試live資料**：這份程式是根據TWSE/TPEx/FinMind的官方文件邏輯撰寫，
   但我這邊沒有對外連網環境可以實際跑一次驗證。建議你部署後先用「Run workflow」手動跑幾次，
   看log有沒有報錯，我可以協助你除錯。
4. **FinMind 免費額度**：一次跑200檔歷史資料，若免費額度不足可能會被限流，需要的話我可以幫你
   調整成分批查詢、或改用其他資料源。
