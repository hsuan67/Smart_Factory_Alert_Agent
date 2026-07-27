"""
agentic 模式的「決策腦」：本地 Ollama LLM（function-calling）驅動控制流。

與預設模式的差別：
  - 預設模式：由 agent.py 用 Python 寫死呼叫順序（preprocess → detect → suggest）。
  - agentic  ：把 3 個工具的 schema 交給本地 LLM，由 **LLM 自己決定**要呼叫哪個工具、
               何時停止。控制流由模型產生，才滿足嚴格的「agent」定義。

為什麼用本地 Ollama 而非雲端 Gemini 當決策腦：
  agentic 迴圈是「LLM → 執行工具 → 結果回丟 LLM → 再決定」的多輪往返，
  呼叫頻繁；雲端免費額度會 rate limit（跑到一半 fallback）。本地模型無配額、
  離線、無 rate limit，架構上才適合當決策腦。

重要設計：**資料不流經 LLM**。
  400 筆感測資料留在 agent.py 的 state 裡；工具回給 LLM 的只是精簡「摘要」字串
  （如「載入 400 筆、填補 24 個缺失值」），避免灌爆小模型的 context。
  真正的運算仍由 MCP tools（preprocess/detect/suggest）完成——LLM 只負責「決策」。
"""

import os

# 模型與連線可用環境變數覆寫；預設 qwen2.5:7b（小模型裡 function-calling 最穩）。
MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")
HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
MAX_STEPS = 8  # agent 迴圈最大步數（防呆：避免模型無限呼叫）

SYSTEM_PROMPT = (
    "You are an autonomous monitoring agent for smart-factory equipment sensor data. "
    "You are given tools to (1) preprocess the sensor CSV, (2) detect anomalies, and "
    "(3) report the anomalies with maintenance suggestions. "
    "Decide the correct order of tool calls to analyze the data end-to-end, then stop. "
    "Each tool's description states its own preconditions (what must run before it); "
    "reason from those to work out the right order yourself. "
    "Call exactly ONE tool per step and wait for its result before the next. "
    "After report_anomalies succeeds, DO NOT call any more tools — reply with a single "
    "concise sentence in Traditional Chinese summarizing what you did."
)


def build_tools():
    """回傳給 LLM 的工具 schema（OpenAI / Ollama function-calling 格式）。

    注意：這裡的參數刻意精簡（例如 detect/report 不傳資料），因為資料由 Python 端
    的 state 保存，LLM 只需決定「呼叫哪個工具」。
    """
    return [
        {
            "type": "function",
            "function": {
                "name": "preprocess_data",
                "description": (
                    "Load the sensor CSV, fill missing values and standardize it. "
                    "MUST be called first, before anything else."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "csv_path": {
                            "type": "string",
                            "description": "Path to the sensor data CSV file.",
                        }
                    },
                    "required": ["csv_path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "detect_anomalies",
                "description": (
                    "Detect anomalies on the preprocessed data using rule thresholds "
                    "plus a Z-score statistical score. Call AFTER preprocess_data."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "score_threshold": {
                            "type": "number",
                            "description": "Statistical anomaly score threshold (0-1). Default 0.6.",
                        }
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "report_anomalies",
                "description": (
                    "Generate maintenance suggestions and print alerts for every detected "
                    "anomaly. Call AFTER detect_anomalies. This is the final step."
                ),
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
    ]


def _model_names(list_response):
    """從 ollama client.list() 回應取出模型名稱（相容不同版本的欄位命名）。"""
    names = []
    for m in getattr(list_response, "models", []) or []:
        name = getattr(m, "model", None) or getattr(m, "name", None)
        if name:
            names.append(name)
    return names


async def ensure_ready(client, model=MODEL):
    """檢查 Ollama server 可連線且指定模型已下載；否則丟出帶指引的錯誤。"""
    try:
        listed = await client.list()
    except Exception as e:  # noqa: BLE001 — 轉成好懂的錯誤訊息
        raise RuntimeError(
            f"無法連線本地 Ollama server（{HOST}）：{type(e).__name__}: {e}\n"
            f"請確認 Ollama 已安裝並在執行中（開啟 Ollama App，或執行 `ollama serve`）。"
        ) from e
    names = _model_names(listed)
    # 有指定 tag（如 qwen2.5:7b）→ 需完全相符；沒 tag（如 qwen2.5）→ 任一 tag 皆可
    has_tag = ":" in model
    ok = any(n == model or (not has_tag and n.split(":")[0] == model) for n in names)
    if not ok:
        raise RuntimeError(
            f"Ollama 尚未下載模型 '{model}'。已安裝：{names or '（無）'}\n"
            f"請先執行：ollama pull {model}"
        )
    return names


async def run(user_goal, executors, *, model=MODEL, host=HOST,
              max_steps=MAX_STEPS, on_tool_call=None):
    """執行 agentic 迴圈：LLM 決策 → 呼叫 executor → 結果回丟 → 直到 LLM 停止。

    Args:
        user_goal: 給 LLM 的任務目標（自然語言）。
        executors: {tool_name: async fn(args: dict) -> str}，實際執行工具並回傳摘要字串。
        model / host: Ollama 模型與位址。
        max_steps: 迴圈上限（防無限呼叫）。
        on_tool_call: 可選 callback(name, args)，用於在終端顯示 LLM 的每次決策。
    Returns:
        LLM 最終的文字結論。
    """
    from ollama import AsyncClient

    client = AsyncClient(host=host)
    await ensure_ready(client, model)

    tools = build_tools()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_goal},
    ]

    for _ in range(max_steps):
        # temperature=0：讓決策穩定可重現（Demo 友善）
        resp = await client.chat(model=model, messages=messages, tools=tools,
                                 options={"temperature": 0})
        msg = resp.message
        messages.append(msg)  # 把 assistant 回合（含 tool_calls）加回對話

        tool_calls = getattr(msg, "tool_calls", None)
        if not tool_calls:
            return (getattr(msg, "content", "") or "").strip()

        for tc in tool_calls:
            name = tc.function.name
            args = dict(tc.function.arguments or {})
            if on_tool_call:
                on_tool_call(name, args)
            executor = executors.get(name)
            if executor is None:
                result = f"ERROR: unknown tool '{name}'."
            else:
                try:
                    result = await executor(args)
                except Exception as e:  # noqa: BLE001 — 迴圈需保證不中斷
                    result = f"ERROR: {type(e).__name__}: {e}"
            messages.append({"role": "tool", "name": name, "content": str(result)})

    return "（已達 agent 迴圈最大步數上限而停止）"
