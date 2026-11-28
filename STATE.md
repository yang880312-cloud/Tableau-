# STATE.md — 專案進度與資料欄位定義

## 1. 目前進度（2026-11-28）

- **分支狀態**：已從 `feat/data-pipeline` 切出並推進至 `feat/backtest-engine`（未推送至 `main`）。
- **Phase 1 資料管線完成**：
  - [src/fetchers/us_market.py](src/fetchers/us_market.py)：以 `yfinance` 抓取 5 年日線（`^SOX`、`TSM`、`^VIX`、`TWD=X`），含重試與指數退避。
  - [src/fetchers/tw_market.py](src/fetchers/tw_market.py)：以 `yfinance` 抓取 `2330.TW`、`^TWII`，並串接 `FinMind` REST API 抓取「台指期近月日盤 OHLC」、「外資台指期淨未平倉」與「TXO Put/Call Ratio」。
  - [src/processors/aligner.py](src/processors/aligner.py)：實作嚴格因果時間對齊（`us_date < tw_date`）、台灣連假期間美股累積漲跌幅計算、衍生指標與目標變數計算。
  - [main.py](main.py)：串接全流程並輸出至 `data/tableau_ready_dataset.csv`。
- **Phase 1 驗證結果**：
  - 總筆數：`1,210` 筆、`50` 欄位
  - `tw_date` 起訖：`2021-11-30` ～ `2026-11-27`
  - `us_date` 起訖：`2021-11-29` ～ `2026-11-25`
- **Phase 2 回測引擎完成**：
  - [src/backtest/strategies.py](src/backtest/strategies.py)：定義 4 組盤前因果訊號策略（`Strategy_A_BuyCall_Rebound`、`Strategy_B_BuyPut_Fade`、`Strategy_C_BuyCall_Trend`、`Strategy_D_Straddle_Vol`）。
  - [src/backtest/engine.py](src/backtest/engine.py)：區分「純指數點數回測」與「選擇權買方非對稱損益模擬」（`Delta=0.5`、盤中 `-0.8%` 硬停損截斷、來回成本 `12` 點、雙買成本門檻 `1.5%`）。
  - [run_backtest.py](run_backtest.py)：輸出 `data/backtest_trades.csv`（470 筆交易明細）與 `data/strategy_summary.json`。
  - **Phase 2 初始驗收結論**：4 組初始策略皆未同時滿足「`盈虧比 > 1.5 且 期望值 > 0`」；其中僅 `Strategy_B_BuyPut_Fade` 具正期望值（選擇權買方模擬 `EV = +9.45` 點、`盈虧比 = 1.40`），其餘三組（A、C、D）呈現「小贏大輸」或負期望值。
- **Phase 2.5 Strategy_B IS/OOS 網格優化與 MFE 停利分析**：
  - [src/backtest/optimize_strategy_b.py](src/backtest/optimize_strategy_b.py)：嚴格切分 IS（`2021-11-30 ~ 2024-12-31`）與 OOS（`2025-01-01 ~ 2026-11-27`），輸出 `data/strategy_b_optimization.json`。
  - **最佳穩健實戰組合**：`StopLoss = -0.4%`、`tx_overnight_gap_pct > +0.3%`（唯一同時通過 IS 與 OOS `盈虧比 > 1.5 且 EV > 0` 之組合：IS 盈虧比 `1.57` / EV `+3.86`；OOS 盈虧比 `2.38` / EV `+6.17` / 累積 `+518.47` 點）。
  - **建議停利區間（MFE Q50 / Q75）**：全樣本標的跌幅 `284.5 ～ 582.5` 點（`1.09% ～ 1.46%`），選擇權等價點數 `142.25 ～ 291.25` 點；OOS 期間為 `387.0 ～ 669.0` 點（`1.25% ～ 1.86%`）。
- **Phase 3 每日自動化與 GAS 手機決策面板完成**：
  - [src/automation/daily_signal.py](src/automation/daily_signal.py)：彙整最新美股費半收盤、台指期前日收盤與外資淨未平倉，輸出 `data/daily_signal.json`。
  - [.github/workflows/daily_update.yml](.github/workflows/daily_update.yml)：每週一至五台灣時間 `08:15`（`cron: '15 0 * * 1-5'`）自動更新資料與訊號 JSON，並支援 `workflow_dispatch`。
  - [gas/Code.gs](gas/Code.gs) 與 [gas/Index.html](gas/Index.html)：Mobile-First（`min-h-dvh`、`viewport-fit=cover`、`text-base` 防 iOS 放大、`min-h-[44px]`）GAS Web App，具備 Fail-Closed 過期/異常防呆（超過 4 天禁止進場）與 08:45 開盤即時跳空/停損/停利試算功能。

---

## 2. 期交所籌碼欄位狀態與缺口說明

### 已穩定抓取之欄位（來源：FinMind v4 REST API）
1. **台指期近月日盤 OHLC**（`TaiwanFuturesDaily`, `data_id=TX`, `trading_session=position`）：
   - `tx_open`, `tx_high`, `tx_low`, `tx_close`, `tx_volume`, `tx_open_interest`
   - 過濾標準 6 碼月契約（`\d{6}`），排除價差單並依成交量與最近交割月篩選近月契約，5 年缺值率 **0.00%**。
2. **外資台指期淨未平倉**（`TaiwanFuturesInstitutionalInvestors`, `data_id=TX`, `institutional_investors=外資`）：
   - `tx_foreign_net_oi`（外資多單未平倉口數 − 外資空單未平倉口數），5 年缺值率 **0.00%**；另提供盤前已知平移欄位 `prev_tx_foreign_net_oi`（`shift(1)`）。
3. **TXO Put/Call Ratio**（`TaiwanOptionDaily`, `data_id=TXO`）：
   - `txo_pc_volume_ratio`（Put 成交量 / Call 成交量 × 100%，經與期交所 OpenAPI `/v1/PutCallRatio` 比對完全吻合）
   - `txo_pc_oi_ratio`（Put 未平倉 / Call 未平倉 × 100%），5 年缺值率 **0.00%**；另提供盤前已知平移欄位 `prev_txo_pc_volume_ratio`、`prev_txo_pc_oi_ratio`（`shift(1)`）。

### 尚未抓取之欄位與替代方案
- **`VIXTWN`（台指選擇權波動率指數）**：
  - **原因**：台灣期交所官網（`www.taifex.com.tw`）於海外雲端環境連線超時（Read timed out）；期交所 `openapi.taifex.com.tw/v1` 目前未提供歷史 `VixData` 端點；`FinMind` 免費層亦無 `VIXTWN` 資料集。
  - **替代方案**：
    1. 本管線已納入美股 `^VIX`（`VIX_Close`）作為全球市場恐慌情緒代理變數。
    2. 若需精確 `VIXTWN` 歷史數值，可於台灣本地 IP 環境自期交所「交易資訊 → 統計報表 → 波動率指數」手動匯出歷史 CSV 後，透過 `tw_date` 左連接併入本資料集。

---

## 3. `data/tableau_ready_dataset.csv` 欄位定義

### 主鍵與時間對齊欄位
| 欄位名稱 | 類型 | 說明 |
|---|---|---|
| `tw_date` | Key | 台股交易日（`YYYY-MM-DD`），資料表主鍵 |
| `us_date` | Key | 嚴格早於 `tw_date` 的最近一個美股交易日（`us_date < tw_date`） |
| `us_trading_days_in_gap` | Feature | 前一筆台股交易日至當日之間經過的美股交易日數（連假期間會 > 1，美股休市則為 0） |

### 美股與匯率特徵（皆來自 `us_date` 收盤，無未來函數）
| 欄位名稱 | 類型 | 說明 |
|---|---|---|
| `SOX_Open`, `SOX_High`, `SOX_Low`, `SOX_Close`, `SOX_Volume` | Feature | 費城半導體指數（`^SOX`）日線 OHLCV |
| `SOX_Return` | Feature | `^SOX` 跨期累積漲跌幅：`(SOX_Close[us_date] / SOX_Close[prev_us_date]) - 1`（連假期間自動累積多日報酬） |
| `TSM_Open`, `TSM_High`, `TSM_Low`, `TSM_Close`, `TSM_Volume` | Feature | 台積電 ADR（`TSM`）日線 OHLCV |
| `TSM_Return` | Feature | `TSM` 跨期累積漲跌幅：`(TSM_Close[us_date] / TSM_Close[prev_us_date]) - 1` |
| `VIX_Close` | Feature | 芝加哥選擇權波動率指數（`^VIX`）收盤 |
| `USD_TWD` | Feature | 美元兌新台幣匯率（`TWD=X`，以 `us_date` 向後對齊） |

### ADR 換算與台股現貨特徵
| 欄位名稱 | 類型 | 說明 |
|---|---|---|
| `adr_twd_price` | Feature | ADR 換算台股價格：`(TSM_Close * USD_TWD) / 5` |
| `premarket_adr_premium_pct` | Feature | **盤前 ADR 溢折價率（無未來函數）**：`(adr_twd_price - Prev_TW2330_Close) / Prev_TW2330_Close` |
| `adr_premium_pct` | Post-Market | 盤後 ADR 溢折價率：`(adr_twd_price - TW2330_Close) / TW2330_Close`（含當日台積電收盤，僅供事後收斂分析） |
| `TW2330_Open`, `TW2330_High`, `TW2330_Low`, `TW2330_Close`, `TW2330_Volume` | Feature | 台積電現貨（`2330.TW`）日線 OHLCV |
| `TWII_Open`, `TWII_High`, `TWII_Low`, `TWII_Close`, `TWII_Volume` | Feature | 台灣加權指數（`^TWII`）日線 OHLCV |
| `tw_overnight_gap_pct` | Feature | 加權指數隔夜跳空幅度：`(TWII_Open - Prev_TWII_Close) / Prev_TWII_Close` |
| `tw_intraday_return_pct` | Feature | 加權指數全天盤中漲幅：`(TWII_Close - TWII_Open) / TWII_Open` |
| `tw_intraday_range_pct` | Feature | 加權指數當日最大震幅：`(TWII_High - TWII_Low) / TWII_Open` |

### 台指期與選擇權籌碼特徵
| 欄位名稱 | 類型 | 說明 |
|---|---|---|
| `tx_open`, `tx_high`, `tx_low`, `tx_close`, `tx_volume`, `tx_open_interest` | Feature | 台指期近月日盤 OHLC、成交量與未平倉 |
| `tx_overnight_gap_pct` | Feature | 台指期日盤隔夜跳空幅度：`(tx_open - Prev_tx_close) / Prev_tx_close` |
| `tx_intraday_return_pct` | Feature | 台指期日盤盤中漲幅：`(tx_close - tx_open) / tx_open` |
| `tx_intraday_range_pct` | Feature | 台指期日盤當日最大震幅：`(tx_high - tx_low) / tx_open` |
| `prev_tx_foreign_net_oi` | Feature | **盤前已知**前一日外資台指期淨未平倉口數（`shift(1)`，無未來函數） |
| `prev_txo_pc_volume_ratio` | Feature | **盤前已知**前一日 TXO Put/Call 成交量比率（`shift(1)`，無未來函數） |
| `prev_txo_pc_oi_ratio` | Feature | **盤前已知**前一日 TXO Put/Call 未平倉比率（`shift(1)`，無未來函數） |
| `tx_foreign_net_oi` | Post-Market | 當日盤後公布之外資台指期淨未平倉口數（僅供隔日或事後分析） |
| `txo_pc_volume_ratio` | Post-Market | 當日盤後公布之 TXO Put/Call 成交量比率（%） |
| `txo_pc_oi_ratio` | Post-Market | 當日盤後公布之 TXO Put/Call 未平倉比率（%） |

### 目標變數（Target Labels — 嚴禁混入模型特徵）
| 欄位名稱 | 類型 | 說明 |
|---|---|---|
| `tw_next_1d_return` | **Label** | 隔日收盤報酬率：`(TWII_Close[t+1] - TWII_Close[t]) / TWII_Close[t]` |
| `tw_next_2d_return` | **Label** | 後兩日累積報酬率：`(TWII_Close[t+2] - TWII_Close[t]) / TWII_Close[t]` |
