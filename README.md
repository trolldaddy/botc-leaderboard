# 血染鐘樓戰績魔典

一個為《血染鐘樓》社群設計的對局紀錄、覆盤與戰績統計工具。

這個專案的核心目標不是取代說書人的魔典，而是成為一個「血染過程的紀錄器」：在遊戲進行中協助記錄白天、夜晚、提名、投票與角色行動；遊戲結束後把紀錄整理成正式戰績；長期則累積成玩家、劇本、地點與陣營勝率的資料看板。

## 主要功能

- **覆盤紀錄器**：依照遊戲階段記錄設置、白天、夜晚、角色行動、提名與投票。
- **角色與夜序輔助**：內建角色資料、夜序與角色提醒，協助說書人逐步記錄行動。
- **LINE 說書人登入**：只有完成 LINE Login 的說書人可以上傳戰績。
- **對局錄入**：記錄劇本、日期、地點、說書人、勝利陣營與每位玩家的角色表現。
- **覆盤文字解析**：可從覆盤紀錄器輸出的文字中快速帶入對局資料，減少賽後手動整理。
- **歷史紀錄查詢**：可回顧過去對局，展開查看玩家座位、初始角色、最終角色、陣營與存活狀態。
- **統計看板**：統計總場數、善良／邪惡勝率，以及不同地點的對局表現。
- **PWA 支援**：包含 `manifest.json` 與 service worker，可作為類 app 體驗使用。

## 使用流程

1. 進入「覆盤紀錄器」，建立玩家與角色配置。
2. 遊戲進行時，依照白天／夜晚流程記錄角色行動、提名、投票與自由備註。
3. 遊戲結束後匯出或複製覆盤紀錄。
4. 進入「錄入對局」，使用 LINE 登入確認說書人身分。
5. 貼上覆盤文字並自動解析。
6. 補齊勝利陣營、說書人、玩家最終狀態等資訊後提交。
7. 在「資料看板」與「歷史紀錄」中查看長期統計與戰績。

## 完整覆盤匯入

「錄入對局」可匯入直播台下載的 HTML／完整 JSON、覆盤紀錄器的 JSON 存檔，或貼上直播台／魔典的公開覆盤網址。HTML 只提取 `clocktower-record` 的 JSON，不執行檔案內程式；網址僅允許這兩個站的公開覆盤路徑。

匯入先預覽，再套用到草稿。缺少的初始角色、陣營、生死與對局日期不會以最後角色、存活或匯出日期代替；必須核對並確認後才能提交。成功錄入會產生 `/matches/{id}/replay`，可離線下載及從歷史紀錄開啟。

覆盤紀錄器的新 JSON 存檔會保存固定 `matchId`、說書人，以及進入首夜時明確記下的初始角色；重開遊戲會換新編號。

固定 `matchId` 在 `replay_imports.source_key` 有資料庫唯一限制，同一局的檔案及網址不能重複入帳。原上傳者可勾選更新原對局，並以版本指紋避免覆蓋已更新資料。舊版紀錄器存檔沒有固定場次編號時，只能以完整存檔指紋阻擋相同檔案重複錄入。

部署沿用 Cloud Run 工作流程，先執行冪等的 `replay_imports` 新表遷移，再更新程式；不重寫既有戰績。

## 專案架構

```text
.
├── main.py                 # FastAPI 入口、API 路由與 LINE Login 流程
├── database.py             # SQLAlchemy 資料庫連線設定
├── models.py               # Player / Match / MatchPlayer / StorytellerAccount 資料模型
├── schemas.py              # Pydantic 資料結構
├── requirements.txt        # Python 依賴
├── vercel.json             # Vercel 部署設定
├── static/
│   ├── index.html          # 單頁式前端入口
│   ├── pages/              # Dashboard / Recorder / Record / History 頁面
│   ├── js/                 # 前端互動邏輯
│   ├── css/                # 樣式
│   ├── icons/              # 角色與 PWA 圖示
│   └── manifest.json       # PWA 設定
└── botc.db                 # 本機 SQLite 資料庫範例
```

## 技術棧

- **Backend**：FastAPI、SQLAlchemy、Pydantic
- **Auth**：LINE Login、後端 session cookie
- **Database**：SQLite（本機開發）／PostgreSQL（雲端部署）
- **Frontend**：HTML、CSS、JavaScript、React UMD、Tailwind CSS
- **Deployment**：Vercel Python Runtime

## 本機啟動

請先安裝 Python 3.10 以上版本。

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

啟動後開啟：

```text
http://localhost:8000
```

## LINE Login 設定

請先在 LINE Developers 建立 LINE Login Channel，並設定 callback URL。

本機開發時 callback URL 通常是：

```text
http://localhost:8000/auth/line/callback
```

正式部署時 callback URL 會是：

```text
https://你的網域/auth/line/callback
```

LINE Developers 後台的 callback URL 必須和 `LINE_CALLBACK_URL` 完全一致。

## 環境變數

| 變數 | 說明 | 預設值 |
| --- | --- | --- |
| `DATABASE_URL` | 資料庫連線字串。未設定時使用本機 SQLite。 | `sqlite:///./botc.db` |
| `GCS_BUCKET` | 劇本圖片 Cloud Storage bucket；未設定時維持本機／Base64 相容模式。 | 空字串 |
| `RUN_SCHEMA_MIGRATIONS` | 是否在程序載入時補齊 schema；Cloud Run 應設為 `0` 並改跑 `scripts/apply_schema.py`。 | SQLite 為 `1`，PostgreSQL 為 `0` |
| `SESSION_SECRET` | 簽署登入 session cookie 的密鑰。正式環境務必設定為長隨機字串。 | `ADMIN_PASSWORD` |
| `LINE_CHANNEL_ID` | LINE Login Channel ID。 | 無 |
| `LINE_CHANNEL_SECRET` | LINE Login Channel Secret。不要提交到 GitHub。 | 無 |
| `LINE_CALLBACK_URL` | LINE Login callback URL。 | 自動使用目前服務網址 |
| `ALLOWED_LINE_USER_IDS` | 逗號分隔的 LINE userId 白名單。留空時所有 LINE 登入者都可上傳。 | 空 |
| `ADMIN_PASSWORD` | 舊版管理員密碼，目前只作為 session fallback secret。 | `mmmm` |

正式部署時建議至少設定：`SESSION_SECRET`、`LINE_CHANNEL_ID`、`LINE_CHANNEL_SECRET`、`LINE_CALLBACK_URL`。

如果你希望只有指定說書人可以上傳，請設定 `ALLOWED_LINE_USER_IDS`。留空時，任何完成 LINE 登入的人都可以上傳戰績。

## API 概覽

| Method | Path | 說明 |
| --- | --- | --- |
| `GET` | `/auth/line/login` | 前往 LINE Login |
| `GET` | `/auth/line/callback` | LINE Login callback |
| `GET` / `POST` | `/auth/logout` | 登出並清除 session |
| `GET` | `/api/me` | 取得目前登入狀態 |
| `POST` | `/api/matches` | 新增一場對局與玩家表現紀錄，需要 LINE 登入 |
| `GET` | `/api/stats` | 取得總場數、善惡勝率與地點統計 |
| `GET` | `/api/players` | 取得已記錄玩家名稱清單 |
| `GET` | `/api/history` | 取得最近對局與玩家詳細資料 |

## 資料模型概念

- **Player**：玩家主檔，確保每個暱稱對應唯一玩家。
- **StorytellerAccount**：LINE 登入後建立的說書人帳號，記錄 LINE userId、顯示名稱、頭像與上傳權限。
- **Match**：單場對局資料，包含劇本、日期、地點、說書人、勝利陣營、覆盤紀錄與上傳者。
- **MatchPlayer**：玩家在某場對局中的表現，包含座位、初始角色、最終角色、陣營與存活狀態。

## 開發狀態

這是一個持續開發中的個人／社群工具。repo 中可能保留部分實驗檔、舊版檔案與測試用資料，方便快速迭代與回溯功能變化。

後續可考慮整理的方向：

- 清理舊版或失敗實驗檔案，例如 `*_old`、`*_fail`、`__pycache__`。
- 將角色資料與前端邏輯拆分成更小的模組。
- 補上管理後台、資料匯出與更完整的權限控制。
- 增加自動化測試，保護統計與解析邏輯。

## 關於

本工具由廚爹為《血染鐘樓》玩家與說書人社群製作，目標是讓每一場精彩的對局都能被好好記錄、整理與回顧。
