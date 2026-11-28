# US-TW Quantitative Market Data Pipeline (Tableau Ready)

自動化抓取與清洗「美股費半 (`^SOX`) / 台積電 ADR (`TSM`) / `^VIX` / 美元兌台幣 (`TWD=X`)」與「台股加權指數 (`^TWII`) / 台積電 (`2330.TW`) / 台指期與選擇權籌碼」的 5 年期日線資料管線，產出嚴格無未來函數（Zero Look-Ahead Bias）的 `data/tableau_ready_dataset.csv`，供 Tableau 進行跨市場開盤跳空、盤中慣性與期權籌碼分析。

## 目錄結構

```text
.
├── main.py                      # 主程式進入點，串接抓取、對齊並輸出 CSV 與驗證報告
├── requirements.txt             # Python 套件相依清單
├── .env.example                 # 環境變數範本（可選填 FINMIND_API_TOKEN）
├── .gitignore                   # 排除 .env、__pycache__ 與暫存檔
├── README.md                    # 專案說明與使用方式
├── STATE.md                     # 專案進度、欄位定義與期交所資料缺口說明
├── data/
│   └── tableau_ready_dataset.csv
└── src/
    ├── fetchers/
    │   ├── us_market.py         # yfinance 抓取美股與匯率 (^SOX, TSM, ^VIX, TWD=X)
    │   └── tw_market.py         # yfinance + FinMind 抓取台股與台指期權資料
    └── processors/
        └── aligner.py           # 嚴格時區對齊、連假累積報酬與衍生欄位/目標變數計算
```

## 快速開始

1. 安裝相依套件：
   ```bash
   pip install -r requirements.txt
   ```
2. （可選）設定 FinMind API Token：
   ```bash
   cp .env.example .env
   # 若有註冊 FinMind，可填入 FINMIND_API_TOKEN 以提升 API 額度；未填亦可直接使用免費額度
   ```
3. 執行資料管線：
   ```bash
   python3 main.py
   ```
   執行完成後將產生 `data/tableau_ready_dataset.csv`，並於終端機印出起訖日期、最新 5 筆對齊檢查表與各欄位缺值統計。

## 核心設計原則

- **嚴格因果對齊（禁止未來函數）**：每一列以台股交易日 `tw_date` 為主鍵，透過 `pd.merge_asof(..., allow_exact_matches=False)` 強制對齊**前一個美股交易日（`us_date < tw_date`）**之收盤數據。
- **台灣連假處理**：若台股休市期間美股持續交易，透過 `(Close[us_date] / Close[prev_us_date]) - 1` 計算該段期間之**累積漲跌幅**（並以 `us_trading_days_in_gap` 記錄經過的美股交易日數），不直接丟棄中間交易日資訊。
- **特徵與目標變數分離**：`tw_next_1d_return` 與 `tw_next_2d_return` 為純粹的**目標變數（Target Labels）**，僅供事後統計與回測分析，嚴禁作為預測模型特徵輸入。
