"""
任務 2：維護建議生成模組（三種 backend 可選）

  template（預設）：依觸發的規則查對照表，離線、穩定、Demo 不出錯。
  gemini          ：呼叫 Google Gemini 依實際數值生成建議（需 GEMINI_API_KEY）。
  ollama          ：呼叫本地 Ollama LLM 生成建議（離線、無 rate limit，但逐筆較慢）。

  任一 LLM backend 失敗（無 key / 未安裝 / 連線失敗）時，皆自動退回 template。
"""

import os
import sys

# 確保能 import 同目錄的 config，並在載入時就把 .env 讀進環境變數
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import load_env

load_env()

# Ollama 建議生成的模型與位址（與 agent_brain 決策腦共用同一組環境變數預設）
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")

# 規則 -> 建議 對照表
SUGGESTION_TEMPLATES = {
    "temp_high": "溫度過高：檢查冷卻風扇與散熱系統，確認機台環境溫度是否過高。",
    "temp_low": "溫度過低：確認加熱模組運作與溫度感測器是否失準。",
    "pressure_high": "壓力過高：檢查閥門是否阻塞、洩壓裝置與泵浦輸出。",
    "pressure_low": "壓力過低：檢查管路是否洩漏、閥門開度與泵浦是否異常。",
    "vibration_high": "震動過大：檢查軸承磨損、機構鎖固與轉子平衡。",
}


def template_suggestion(triggered_rules):
    """依觸發規則合併建議；若無規則（純統計異常）給通用建議。"""
    if not triggered_rules:
        return "統計上偏離常態，建議人工複查該機台近期數據趨勢。"
    return " ".join(SUGGESTION_TEMPLATES.get(r, "") for r in triggered_rules).strip()


# Gemini 模型：gemini-flash-latest 是「永遠指向當前 flash 版本」的別名，
# 免費額度大且不會因版本淘汰而失效。
GEMINI_MODEL = "gemini-flash-latest"


# 規則 -> 中文含義（含方向），寫進 prompt 讓 LLM 不必自行猜測 high/low
RULE_DESC = {
    "temp_high": "溫度過高（超過上限，需加強散熱）",
    "temp_low": "溫度過低（低於下限，需檢查加熱）",
    "pressure_high": "壓力過高（超過上限）",
    "pressure_low": "壓力過低（低於下限）",
    "vibration_high": "震動過大（超過上限）",
}


def _build_prompt(row, triggered_rules):
    """組出給 LLM 的維護建議 prompt（Gemini / Ollama 共用）。

    刻意把觸發規則翻成帶方向的中文描述，避免小模型把 high/low 判斷相反。
    """
    desc = "、".join(RULE_DESC.get(r, r) for r in triggered_rules) if triggered_rules \
        else "統計上偏離常態"
    return (
        "你是工廠設備維護專家。根據以下異常感測數據，給出一句具體可操作的維護建議。\n"
        "要求：只回建議本身、30字內、務必使用繁體中文（不可出現簡體字）、"
        "方向需與異常描述一致（過高就處理過高、過低就處理過低）。\n"
        f"數據：溫度={row['temp']}°C, 壓力={row['pressure']}, 震動={row['vibration']}\n"
        f"異常描述：{desc}"
    )


def gemini_suggestion(row, triggered_rules):
    """呼叫 Google Gemini（新版 google-genai SDK）生成建議；任何錯誤都回退為模板建議。"""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return template_suggestion(triggered_rules) + "  [未設定 GEMINI_API_KEY，改用模板]"
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=GEMINI_MODEL, contents=_build_prompt(row, triggered_rules))
        text = (resp.text or "").strip()
        return text if text else template_suggestion(triggered_rules)
    except Exception as e:  # noqa: BLE001 — Demo 需保證不中斷
        return template_suggestion(triggered_rules) + f"  [Gemini 失敗，改用模板: {type(e).__name__}: {e}]"


def ollama_suggestion(row, triggered_rules):
    """呼叫本地 Ollama LLM 生成建議；任何錯誤（未安裝 / server 未開 / 無模型）都回退為模板建議。

    注意：逐筆呼叫本地模型，異常多時會較慢，但離線、無 rate limit。
    """
    try:
        from ollama import Client

        client = Client(host=OLLAMA_HOST)
        resp = client.chat(
            model=OLLAMA_MODEL,
            messages=[{"role": "user", "content": _build_prompt(row, triggered_rules)}],
            options={"temperature": 0.3},
        )
        text = (resp.message.content or "").strip()
        return text if text else template_suggestion(triggered_rules)
    except Exception as e:  # noqa: BLE001 — Demo 需保證不中斷
        return template_suggestion(triggered_rules) + f"  [Ollama 失敗，改用模板: {type(e).__name__}: {e}]"


def get_suggestion(row, triggered_rules, backend="template"):
    """統一入口：依 backend（template / gemini / ollama）選擇建議來源。"""
    if backend == "gemini":
        return gemini_suggestion(row, triggered_rules)
    if backend == "ollama":
        return ollama_suggestion(row, triggered_rules)
    return template_suggestion(triggered_rules)
