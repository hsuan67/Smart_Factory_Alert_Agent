# 智慧工廠異常警報 AI Agent 架構設計

> 本文件為「開發前的架構規劃」,確認方向後才進入實作。
> 對應題目:Smart Factory Alert Agent Development。

---

## 1. 這份作業要做什麼（白話總結）

模擬工廠機台的感測器數據（溫度、壓力、震動），做一個 **AI Agent**：
自動讀數據 → 偵測異常 → 在命令列印出「哪裡異常 / 異常分數 / 建議怎麼處理」的即時警報。

任務：
1. **資料產生與前處理** — Python 生 300~500 筆假 CSV，做清理（缺失值、標準化）。
2. **AI Agent 設計** — 讀資料、偵測異常、CLI 輸出結果與可操作建議。
3. **Demo** — 截圖證明「載入 → 偵測 → 警報」流程。

**關鍵洞察**:異常的閾值題目已寫死，用「規則式判斷」就能 100% 命中；再疊一層 Z-score 統計分數當作「AI/ML」的技術含量。難度不高，重點在**流程完整 + 報告清楚 + 展示會用 AI 工具**。

---

## 2. 核心設計決策（已確認）

| 決策點 | 選擇 | 理由 |
|--------|------|------|
| 偵測方法 | **規則閾值（主）+ Z-score 統計分數（副）** | 閾值已知 → 規則 100% 命中；Z-score 提供 0~1 異常分數與「AI」門面 |
| 建議生成 | **`--suggest-backend` 三選一：template（預設）/ gemini / ollama** | 模板穩定正確；gemini 文字自然；ollama 離線無配額，任一 LLM 失敗自動退回模板 |
| 決策方式 | **程式固定流程（預設）+ `--agentic` 本地 LLM 決策** | 預設穩定可重現；agentic 由 LLM 產生控制流，滿足嚴格 agent 定義 |
| Agent 決策腦 | **本地 Ollama qwen2.5:7b**（`--agentic`） | agentic 迴圈多輪往返、呼叫頻繁；本地模型無 rate limit / 無配額，比雲端適合 |
| LLM 供應商 | **Google Gemini（建議）+ Ollama（決策）** | Gemini 免費額度大做建議；決策腦改用本地避開 rate limit |
| 語言 | 程式碼 Python；報告繁體中文（題目中英文皆可） | 貼近開發者背景 |

---

## 3. 系統架構

### 3.1 檔案結構

```
HW/
├── data/
│   └── sensor_data.csv          # 產生的假資料（含少量缺失值）
├── src/
│   ├── generate_data.py         # 任務1：資料產生
│   ├── preprocess.py            # 任務1：清理（缺失值、標準化）
│   ├── detector.py              # 任務2：異常偵測（規則 + Z-score）
│   ├── advisor.py               # 任務2：建議（模板 + 可選 Gemini）
│   ├── config.py                # 讀取 .env（GEMINI_API_KEY）
│   ├── mcp_server.py            # MCP Server：把上述能力包成 3 個 tools
│   └── agent.py                 # MCP Client / CLI 入口（The Agent）
├── .env                         # 金鑰設定（手動編輯，不進版控）
├── requirements.txt
├── README.md
└── report/
    └── technical_report.pdf     # 2~3 頁技術報告
```

### 3.2 資料流（MCP Client ↔ Server）

Agent 為 **MCP Client**，啟動時自動 spawn `mcp_server.py`（**MCP Server**）為子行程，
透過標準 MCP 協定（stdio transport）依序呼叫 Server 暴露的 3 個 tools：

```mermaid
flowchart LR
    subgraph Client["agent.py（MCP Client, async）"]
        E[依序 call_tool<br/>彩色警報 + 成效摘要]
    end
    subgraph Server["mcp_server.py（MCP Server / FastMCP）"]
        T1[tool: preprocess_data] --> P[preprocess.py]
        T2[tool: detect_anomalies] --> D[detector.py]
        T3[tool: suggest_maintenance] --> A[advisor.py<br/>模板 / Gemini]
    end
    E -- "1. preprocess_data(csv)" --> T1
    E -- "2. detect_anomalies(rows)" --> T2
    E -- "3. suggest_maintenance(×N)" --> T3
    T1 -. rows .-> E
    T2 -. 偵測結果 .-> E
    T3 -. 建議 .-> E
    E --> F[終端: 異常明細 + 分數 + 建議 + 準確率摘要]
```

Client 主流程：
`spawn server → initialize → preprocess_data(csv) → detect_anomalies(rows) → 逐筆 suggest_maintenance → CLI 印彩色警報 → 印統計摘要（用 label 算準確率）`

---

## 4. 各模組設計

### 4.1 資料規格（欄位與閾值）

| 欄位 | 意義 | 正常範圍 | 異常條件 |
|------|------|----------|----------|
| `timestamp` | 時間戳（每分鐘） | — | — |
| `temp` | 溫度 °C | 45–50 | > 52 或 < 43 |
| `pressure` | 壓力 | 1.00–1.05 | > 1.08 或 < 0.97 |
| `vibration` | 震動 | 0.02–0.04 | > 0.07 |
| `label` | 標籤 | normal / abnormal | — |

### 4.2 `generate_data.py` — 資料產生
- 產生 400 筆（在 300~500 區間），`timestamp` 從固定起始時間每分鐘遞增。
- 約 85% 正常列（值落在正常範圍內的隨機值），約 15% 異常列（隨機挑一或多個欄位塞進異常範圍）。
- `label` 依「是否有任一欄位落在異常條件」自動標記，確保 label 與數據一致。
- 刻意在 ~2% 的儲存格塞入缺失值（空字串），用來展示前處理的清理能力。
- 為可重現性固定亂數種子。

### 4.3 `preprocess.py` — 前處理
- **載入**:`pandas.read_csv`。
- **缺失值處理**:數值欄位用該欄位「中位數」填補（比平均更抗離群值）。
- **標準化**:對 `temp/pressure/vibration` 做 Z-score 標準化（`(x - mean) / std`），輸出額外欄位供統計偵測用；原始值保留供顯示與規則判斷。
- 回傳清理後的 DataFrame（原始值欄 + 標準化欄）。

### 4.4 `detector.py` — 異常偵測（混合）
- **規則層**:每列檢查三欄是否越界，回傳觸發的規則清單（如 `["temp_high", "vibration_high"]`）。
- **統計層**:`anomaly_score = min(1.0, max(|z_temp|, |z_pressure|, |z_vibration|) / 3.0)`，把最大 Z-score 正規化到 0~1。
- **最終判定**:`is_anomaly = (規則有觸發) or (anomaly_score > 0.6)`。以規則為主，統計為輔＋提供分數。
- 每列回傳:`{is_anomaly, score, triggered_rules}`。

### 4.5 `advisor.py` — 建議生成（`--suggest-backend` 三選一）
- **template（預設）**:規則 → 建議對照表，例如
  - `temp_high` → 「溫度過高，檢查冷卻風扇與散熱系統，確認環境溫度」
  - `pressure_low` → 「壓力偏低，檢查管路是否洩漏、閥門與泵浦狀態」
  - `vibration_high` → 「震動過大，檢查軸承磨損與機構鎖固」
  - 多規則觸發時合併多條建議。離線、100% 正確（規則直接對映），Demo 首選。
- **gemini**:把該列數值 + 觸發規則組成 prompt，呼叫 Gemini（`gemini-flash-latest`，新版 `google-genai` SDK）產生一句建議。文字自然，但受免費額度 rate limit。
- **ollama**:同一個 prompt 改送本地 Ollama（`qwen2.5:7b`）生成。離線、無配額，但本地 7B 品質偶有波動、逐筆生成較慢。
- **共用 prompt 的關鍵設計**:`_build_prompt()` 把觸發規則翻成**帶方向的中文描述**
  （`temp_high` → 「溫度過高（超過上限，需加強散熱）」）再交給 LLM，避免小模型把
  high/low 判斷相反；並強制繁體中文。這是實測 7B 一開始把 `temp_high` 建議成「檢查加熱」
  後補上的修正。
- **graceful fallback**:任一 LLM backend 失敗（無 key / 未安裝 / server 未開 / 連線失敗）皆自動退回 template，Demo 不中斷。
- **金鑰來源**:模組載入時呼叫 `config.load_env()`，從專案根目錄 `.env` 讀取 `GEMINI_API_KEY`（系統環境變數優先）。使用者只需編輯 `.env` 即可換金鑰。

### 4.6 `mcp_server.py` — MCP Server（FastMCP）
- 用 `FastMCP("smart-factory-tools", log_level="WARNING")` 建立 server，暴露 3 個 tool：
  - `preprocess_data(csv_path) -> {rows, n_missing_filled}` — 呼叫 `preprocess.load_and_clean`。
  - `detect_anomalies(rows, score_threshold) -> [{is_anomaly, score, triggered_rules}]` — 逐列呼叫 `detector.detect_row`。
  - `suggest_maintenance(temp, pressure, vibration, triggered_rules, use_llm) -> str` — 呼叫 `advisor.get_suggestion`。
- **零邏輯重寫**:tools 只是薄薄地包裝現有純函式。
- **stdio 注意事項**:協定走 stdout，故 server 內任何 tool 皆不可 `print()` 到 stdout。

### 4.7 `agent.py` — MCP Client / CLI 入口
- `argparse` 參數:`--data`（CSV 路徑，預設 `data/sensor_data.csv`）、`--use-llm`（切換 Gemini）、`--score-threshold`（統計門檻，預設 0.6）。
- **async 流程**:`asyncio.run` → `stdio_client` spawn `mcp_server.py`（`env={**os.environ}` 傳入金鑰）→ `ClientSession.initialize` → 依序 `call_tool` 三個 tool。
- **結果解析**:`_result()` 統一處理 FastMCP 三種封裝（dict 直出、list 拆 block 需取 `structuredContent["result"]`、str 直出）。
- 用 `colorama` 印出彩色警報區塊（時間、數值、分數、觸發規則、建議），並印出已連線的 tool 清單作為 MCP 生效證據。
- **摘要區塊**:總列數、異常數、異常比例；並用 `label` 欄位當 ground truth 計算 **準確率 / 精確率 / 召回率**，證明偵測有效（此數字放進報告）。

### 4.8 `agent_brain.py` — agentic 決策腦（`--agentic`）

**動機（誠實面對「這算 agent 嗎」）**：預設模式的工具呼叫順序
（`preprocess → detect → suggest`）是**用 Python 寫死的**，嚴格說只是「用了 MCP 傳輸
＋順便叫 LLM 生文字的 pipeline」，控制流不是 LLM 產生的。`--agentic` 補上這一塊：

- 把 3 個工具的 schema（function-calling 格式）交給**本地 Ollama LLM（qwen2.5:7b）**，
  只給一句任務目標，由 **LLM 自己決定** 先呼叫哪個工具、何時停止（plan → act → observe 迴圈）。
- **控制流由模型產生**，才滿足嚴格的 agent 定義。

**為什麼用本地 Ollama 而非雲端 Gemini 當決策腦**：agentic 迴圈是多輪往返
（LLM → 執行工具 → 結果回丟 → 再決定），呼叫頻繁；雲端免費額度會 rate limit
（逐筆呼叫時常跑到一半 fallback）。本地模型無配額、離線、無 rate limit，架構上才適合。

**關鍵設計：資料不流經 LLM**。400 筆感測資料留在 `agent.py` 的 `state`，工具回給 LLM 的
只是精簡「摘要」字串（如「載入 400 筆、填補 24 個缺失值」），避免灌爆小模型 context；
真正運算仍由同一組 MCP tools 完成 —— LLM 只負責「決策」。分工上：**決策腦（Ollama）
只決定呼叫順序，維護建議仍走模板 / Gemini**（`--use-llm`）。

三種模式一覽：

| 模式 | 控制流 | 建議來源 | 用途 |
|------|--------|----------|------|
| 預設 | Python 固定流程 | 模板 | 穩定 baseline / Demo |
| `--use-llm` | Python 固定流程 | Gemini | 展示雲端 LLM 生成建議 |
| `--agentic` | **本地 LLM 決策** | 模板（可疊 `--use-llm`） | 展示真・agentic tool-calling |

### 4.9 為什麼用 MCP
- **解耦**:工具能力（Server）與 Agent 決策（Client）分離，各自可獨立測試 / 替換。
- **可重用**:`mcp_server.py` 是標準 MCP Server，任何 MCP Client（Claude Desktop、其他 agent）都能接上使用同一組 tools。
- **貼近題目「AI Agent」精神**:展示現代 agentic tool-calling 架構，為報告加分。
- **兩個技術要點**:① Server 不可印 stdout；② Client spawn 時需 `env={**os.environ}` 才能把 `GEMINI_API_KEY` 傳進 Server。

---

## 5. 交付物對應

| 題目要求 | 對應產出 |
|----------|----------|
| Python 程式碼 + 假資料 CSV | `src/*.py` + `data/sensor_data.csv` |
| README（使用說明） | `README.md` |
| 2~3 頁技術報告 PDF | `report/technical_report.pdf`（含架構圖、Demo 截圖、AI 工具說明） |
| Demo 截圖 | 執行 `agent.py` 的終端輸出截圖 |
| AI 工具使用說明 | 報告專章：ChatGPT/Copilot 協助寫 code、設計規則；Gemini 做建議生成 |

---

## 6. 依賴（`requirements.txt`）

```
pandas
numpy
colorama       # Windows 終端彩色輸出
mcp            # Model Context Protocol SDK（FastMCP server + stdio client）
google-genai   # 僅 --use-llm 模式需要（新版 SDK，支援 AQ. 開頭金鑰）
ollama         # 僅 --agentic 模式需要（本地 LLM 決策腦，function-calling）
```

---

## 7. 執行方式（預覽）

```bash
# 1. 產生假資料
python src/generate_data.py

# 2. 跑 Agent（模板建議，離線）— 會自動 spawn MCP server 子行程
python src/agent.py

# 3. 跑 Agent（Gemini 建議）— 先把金鑰貼進專案根目錄 .env
python src/agent.py --use-llm
```
