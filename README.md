# 智慧工廠異常警報 AI Agent

模擬工廠機台感測器數據（溫度／壓力／震動），自動偵測異常並在命令列輸出即時警報與維護建議。

- **MCP 架構**：Agent 為 **MCP Client**，自動 spawn **MCP Server**（`mcp_server.py`），透過 MCP 協定呼叫 3 個 tools
- **偵測方法**：規則閾值（主）+ Z-score 統計分數（副）混合
- **建議生成**：三選一 `--suggest-backend`：`template`（規則模板，預設離線）／`gemini`（Google Gemini）／`ollama`（本地 LLM）
- **決策方式**：預設由程式固定流程呼叫工具；`--agentic` 可改由**本地 Ollama LLM（qwen2.5:7b）自己決定**工具呼叫順序（真・agentic tool-calling）
- **成效驗證**：以資料的 `label` 欄位為 ground truth 計算 Accuracy / Precision / Recall

> **版本演進**：v1 單一程式直接呼叫 → v2 以 **MCP** 拆成 Client/Server（工具能力與決策分離）→ v3 引入本地 **Ollama（qwen2.5:7b）** 當「決策腦」，讓 LLM 自主決定工具呼叫順序。完整脈絡見 [技術報告](report/technical_report_v3.html)，架構細節見 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 專案結構

```
HW/
├── data/
│   └── sensor_data.csv       # 執行 generate_data.py 後產生
├── src/
│   ├── generate_data.py      # 任務1：產生假資料
│   ├── preprocess.py         # 任務1：清理（缺失值填補 + 標準化）
│   ├── detector.py           # 任務2：異常偵測（規則 + Z-score）
│   ├── advisor.py            # 任務2：維護建議（模板 / Gemini）
│   ├── config.py             # 讀取 .env（GEMINI_API_KEY）
│   ├── mcp_server.py         # MCP Server：把上述能力包成 3 個 tools
│   ├── agent_brain.py        # --agentic：本地 Ollama LLM 決策腦（function-calling）
│   └── agent.py              # MCP Client / CLI 入口
├── .env                      # 金鑰設定（手動編輯）
├── requirements.txt
└── README.md
```

## MCP 架構

本專案以 **Model Context Protocol（MCP）** 解耦「工具能力」與「Agent 決策」：

- **MCP Server**（`mcp_server.py`，FastMCP）暴露 3 個 tool：`preprocess_data`、`detect_anomalies`、`suggest_maintenance`。
- **MCP Client**（`agent.py`）啟動時**自動 spawn** server 為子行程（stdio transport），依序呼叫這 3 個 tool，再彙整輸出。

> 你**不需要**手動啟動 server —— 只要執行 `python src/agent.py`，Client 會自動拉起 server。

---

## 環境安裝

需 Python 3.9+。擇一方式安裝依賴：

### 方式 A：uv（推薦，本專案已驗證）

```bash
uv venv .venv
uv pip install --python .venv pandas numpy colorama mcp
# 若要用 --use-llm（Gemini 建議）：再裝 uv pip install --python .venv google-genai
# 若要用 --agentic 或 --suggest-backend ollama（本地 LLM）：再裝 uv pip install --python .venv ollama
```

之後用 `.venv/Scripts/python.exe`（Windows）或 `.venv/bin/python`（macOS/Linux）執行。

### 方式 B：pip

```bash
pip install -r requirements.txt
```

---

## 使用方式

### 1. 產生假資料

```bash
python src/generate_data.py
```

產生 400 筆資料到 `data/sensor_data.csv`（約 15% 異常，並含少量缺失值以展示清理）。

### 2. 執行 AI Agent（模板建議，離線）

```bash
python src/agent.py
```

### 3. 執行 AI Agent（Gemini 建議）

先到 <https://aistudio.google.com/apikey> 用 Google 帳號按「Create API key」取得免費金鑰
（新版金鑰為 `AQ.` 開頭）。接著把金鑰貼進專案根目錄的 **`.env`** 檔（只需改這一個檔，之後換金鑰也是改這裡）：

```dotenv
# .env
GEMINI_API_KEY=你的金鑰
```

存檔後直接加旗標執行即可；未設 key 或呼叫失敗會自動退回模板模式：

```bash
python src/agent.py --use-llm
```

> - 金鑰讀取優先序：系統環境變數 `GEMINI_API_KEY` > `.env`。臨時覆寫可用 `$env:GEMINI_API_KEY="..."`。
> - 使用的模型為 `gemini-flash-latest`（永遠指向當前 flash 版本的別名，免費額度大且不會因版本淘汰失效）。
> - 新版金鑰需搭配新版 SDK `google-genai`（見上方安裝步驟）。Gemini 呼叫實際發生在 MCP server 端的 `suggest_maintenance` tool。

### 4. 執行 AI Agent（agentic：本地 LLM 當決策腦）

預設模式的工具呼叫順序是**程式寫死**的；`--agentic` 改由**本地 Ollama LLM 自己決定**
先呼叫哪個工具、何時停止（LLM 產生控制流），才滿足嚴格的「agent」定義。

之所以用**本地** Ollama 而非雲端 Gemini 當決策腦：agentic 迴圈是「LLM→執行工具→結果回丟→再決定」
的多輪往返，呼叫頻繁；雲端免費額度會 rate limit（跑到一半 fallback）。本地模型無配額、離線、無 rate limit。

前置準備（一次性）：

```bash
# 1. 安裝 Ollama（https://ollama.com/download），安裝後會常駐背景服務
# 2. 下載決策腦模型（約 4.7GB，建議 16GB 記憶體）
ollama pull qwen2.5:7b
# 3. 安裝 python 套件（見上方安裝步驟，或）
uv pip install --python .venv ollama
```

執行：

```bash
python src/agent.py --agentic
```

終端會逐步印出 `[決策腦] LLM 決定呼叫 → preprocess_data(...)` 等決策軌跡，
最後由 LLM 給一句總結。偵測結果與預設模式相同（實際運算走同一組 MCP tools，只是「決策」改由 LLM 負責）。

> - 決策腦只負責「呼叫順序」；維護建議仍走模板（或加 `--use-llm` 用 Gemini）。
> - 可用 `--ollama-model` / `--ollama-host` 或環境變數 `OLLAMA_MODEL` / `OLLAMA_HOST` 覆寫。
> - 記憶體較小可改用較輕的 `qwen2.5:3b`（`--ollama-model qwen2.5:3b`，需先 `ollama pull`）。

### 參數

| 參數 | 說明 | 預設 |
|------|------|------|
| `--data` | 感測資料 CSV 路徑 | `data/sensor_data.csv` |
| `--suggest-backend` | 建議生成引擎：`template` / `gemini` / `ollama` | `template` |
| `--use-llm` | `--suggest-backend gemini` 的簡寫 | 關閉 |
| `--agentic` | 由本地 Ollama LLM 決定工具呼叫順序 | 關閉（程式固定流程） |
| `--ollama-model` | agentic 決策腦 / ollama 建議的模型 | `qwen2.5:7b` |
| `--ollama-host` | Ollama 位址 | `http://localhost:11434` |
| `--score-threshold` | 統計異常分數門檻（0~1） | `0.6` |

> 建議與決策腦是**正交**的：可任意組合，例如 `--agentic --suggest-backend ollama`（決策與建議全走本地 LLM、完全離線），或 `--agentic --use-llm`（本地決策 + Gemini 建議）。
>
> 三種建議 backend 的取捨：**template** 最穩定正確（規則直接對映，Demo 首選）；**gemini** 文字最自然但受免費額度 rate limit；**ollama** 離線、無配額，但本地 7B 偶有品質波動、逐筆生成較慢。

> Windows 若終端出現中文亂碼，可先執行 `set PYTHONUTF8=1`（或 PowerShell `$env:PYTHONUTF8=1`）。

---

## 資料欄位與閾值

| 欄位 | 意義 | 正常範圍 | 異常條件 |
|------|------|----------|----------|
| `timestamp` | 時間戳（每分鐘） | — | — |
| `temp` | 溫度 °C | 45–50 | > 52 或 < 43 |
| `pressure` | 壓力 | 1.00–1.05 | > 1.08 或 < 0.97 |
| `vibration` | 震動 | 0.02–0.04 | > 0.07 |
| `label` | 標籤 | normal / abnormal | — |

---

## 執行結果範例

```
=== 智慧工廠異常警報 AI Agent（MCP Client）===
資料來源: data/sensor_data.csv   建議模式: 規則模板   連線: MCP over stdio

[MCP] 已連線 Server，可用工具：preprocess_data, detect_anomalies, suggest_maintenance

[1/3] tool preprocess_data：載入 400 筆，填補缺失值 24 個。
[2/3] tool detect_anomalies：發現 59 筆異常。
[3/3] tool suggest_maintenance（逐筆）異常明細與維護建議：

────────────────────────────────────────────────────────────
⚠ 異常警報  #1  [2024-06-03 19:01:00]
   數值 : temp=47.5°C  pressure=1.02  vibration=0.072
   分數 : 0.563   觸發規則 : vibration_high
   建議 : 震動過大：檢查軸承磨損、機構鎖固與轉子平衡。
────────────────────────────────────────────────────────────
...

=== 偵測摘要 ===
   總列數 : 400    偵測異常 : 59    異常比例 : 14.8%
   成效（以 label 為準）：
     Accuracy = 0.998   Precision = 1.000   Recall = 0.983
     TP=59 FP=0 TN=340 FN=1
```

> 警報顏色依異常分數分三級：**紅**（分數 ≥ 0.8，嚴重）／**黃**（0.6–0.8，中度）／**青**（< 0.6，輕微），對應終端輸出的顏色，讓人一眼分辨輕重。

> 說明：偶發的 1 個 False Negative 來自缺失值被中位數填補後，恰好掩蓋了原本異常的欄位——這是前處理與偵測之間真實存在的取捨。

---

（完整開發歷程、三種建議引擎的實測取捨與踩雷紀錄，詳見技術報告。）
