"""
MCP Server：把工廠感測資料的三個能力包裝成 MCP tools 對外暴露。

  preprocess_data     前處理（載入 + 補缺失值 + Z-score 標準化）
  detect_anomalies    異常偵測（規則閾值 + Z-score 混合）
  suggest_maintenance 維護建議（規則模板 / 可選 Gemini）

以 stdio transport 執行；由 agent.py（MCP Client）自動 spawn 成子行程。

重要：stdio transport 用 stdout 傳 MCP 協定，因此本檔任何 tool 都
      *絕不可* print() 到 stdout（會破壞協定）。所引入的模組皆為純函式、無列印。

直接執行（除錯用，一般由 agent.py 自動啟動）：
    python src/mcp_server.py
"""

import os
import sys

# 被 agent 以子行程 spawn 時，確保能 import 同目錄模組
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server.fastmcp import FastMCP

from advisor import get_suggestion
from detector import SCORE_THRESHOLD_DEFAULT, detect_row
from preprocess import load_and_clean

# log_level=WARNING：抑制每次工具呼叫的 INFO 訊息，讓 demo 輸出乾淨
mcp = FastMCP("smart-factory-tools", log_level="WARNING")


@mcp.tool()
def preprocess_data(csv_path: str) -> dict:
    """載入 CSV，補缺失值（中位數）並做 Z-score 標準化，回傳清理後的每列資料。

    Args:
        csv_path: 感測資料 CSV 路徑。
    Returns:
        {"rows": [...每列 dict（含 *_z 標準化欄與 label）...],
         "n_missing_filled": 已填補的缺失值數量}
    """
    df = load_and_clean(csv_path)
    return {
        "rows": df.to_dict("records"),
        "n_missing_filled": int(df.attrs["n_missing_filled"]),
    }


@mcp.tool()
def detect_anomalies(rows: list[dict],
                     score_threshold: float = SCORE_THRESHOLD_DEFAULT) -> list[dict]:
    """對每列做規則閾值 + Z-score 混合偵測。

    Args:
        rows: preprocess_data 回傳的清理後列（需含 temp/pressure/vibration 與 *_z 欄）。
        score_threshold: 統計異常分數門檻（0~1）。
    Returns:
        每列的 {"is_anomaly": bool, "score": float, "triggered_rules": [str]} 清單。
    """
    return [detect_row(r, score_threshold) for r in rows]


@mcp.tool()
def suggest_maintenance(temp: float, pressure: float, vibration: float,
                        triggered_rules: list[str], backend: str = "template") -> str:
    """依觸發的規則產生一句可操作的維護建議，可選建議生成引擎。

    Args:
        temp/pressure/vibration: 該列感測數值。
        triggered_rules: detect_anomalies 回傳的觸發規則，如 ["temp_high"]。
        backend: 建議來源 "template"（預設）/ "gemini"（需 GEMINI_API_KEY）/
                 "ollama"（本地 LLM）；LLM 失敗時自動退回 template。
    Returns:
        建議文字。
    """
    row = {"temp": temp, "pressure": pressure, "vibration": vibration}
    return get_suggestion(row, triggered_rules, backend=backend)


if __name__ == "__main__":
    mcp.run()  # 預設 stdio transport
