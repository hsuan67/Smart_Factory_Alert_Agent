"""
任務 2：智慧工廠異常警報 AI Agent —— MCP Client 主程式

本 Agent 為 MCP Client：啟動時自動 spawn `mcp_server.py` 作為 MCP Server 子行程，
透過標準 MCP 協定（stdio transport）依序呼叫其 tools：

  preprocess_data  ->  detect_anomalies  ->  suggest_maintenance(逐筆)

再由 Client 端印出彩色警報與成效摘要（以 label 為 ground truth）。

執行：
    python src/agent.py                 # 模板建議（離線）
    python src/agent.py --use-llm       # Gemini 建議（需先設 GEMINI_API_KEY）
    python src/agent.py --data path.csv --score-threshold 0.6
"""

import argparse
import asyncio
import json
import os
import sys

# 讓本檔可用 `python src/agent.py` 直接執行時仍能定位同目錄的 mcp_server.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from detector import SCORE_THRESHOLD_DEFAULT

# colorama：Windows 終端彩色輸出；未安裝則優雅退回無色
try:
    from colorama import Fore, Style, init as colorama_init

    colorama_init()
    RED, YELLOW, GREEN, CYAN, DIM, RESET = (
        Fore.RED, Fore.YELLOW, Fore.GREEN, Fore.CYAN, Style.DIM, Style.RESET_ALL,
    )
except ImportError:  # pragma: no cover
    RED = YELLOW = GREEN = CYAN = DIM = RESET = ""

DEFAULT_DATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "sensor_data.csv",
)
SERVER_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_server.py")


# ---- MCP 工具回傳結果解析 ----
def _result(res):
    """穩健解析 tool 回傳值。

    FastMCP 對不同回傳型別的封裝不同：
      - dict：structuredContent 為該 dict（或空），content[0].text 為完整 JSON。
      - list：每個元素拆成獨立 content block，完整清單在 structuredContent["result"]。
      - str ：content[0].text 為原字串，structuredContent 為 {"result": "..."}。
    優先取 structuredContent，並自動拆掉 {"result": ...} 外層。
    """
    sc = res.structuredContent
    if sc:  # 非 None 且非空 dict
        if isinstance(sc, dict) and list(sc.keys()) == ["result"]:
            return sc["result"]
        return sc
    text = res.content[0].text
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return text


# ---- 輸出與評估（Client 端）----
def _score_color(score):
    if score >= 0.8:
        return RED
    if score >= 0.6:
        return YELLOW
    return CYAN


def print_alert(idx, row, result, suggestion):
    """印出單筆異常警報區塊。"""
    color = _score_color(result["score"])
    rules = ", ".join(result["triggered_rules"]) if result["triggered_rules"] else "統計異常"
    print(f"{color}{'─' * 60}{RESET}")
    print(f"{color}⚠ 異常警報  #{idx}  [{row['timestamp']}]{RESET}")
    print(f"   數值 : temp={row['temp']}°C  pressure={row['pressure']}  vibration={row['vibration']}")
    print(f"   分數 : {color}{result['score']:.3f}{RESET}   觸發規則 : {rules}")
    print(f"   建議 : {GREEN}{suggestion}{RESET}")


def evaluate(rows, results):
    """以 label 欄位為 ground truth，計算 accuracy / precision / recall。"""
    tp = fp = tn = fn = 0
    for row, res in zip(rows, results):
        actual = row["label"] == "abnormal"
        pred = res["is_anomaly"]
        if pred and actual:
            tp += 1
        elif pred and not actual:
            fp += 1
        elif not pred and not actual:
            tn += 1
        else:
            fn += 1
    total = tp + fp + tn + fn
    accuracy = (tp + tn) / total if total else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "accuracy": accuracy, "precision": precision, "recall": recall,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
    }


# 建議 backend 的顯示名稱
BACKEND_LABELS = {"template": "規則模板", "gemini": "Gemini LLM", "ollama": "Ollama 本地 LLM"}


async def run(data_path, backend="template", score_threshold=SCORE_THRESHOLD_DEFAULT):
    print(f"{CYAN}=== 智慧工廠異常警報 AI Agent（MCP Client）==={RESET}")
    print(f"{DIM}資料來源: {data_path}   建議模式: {BACKEND_LABELS.get(backend, backend)}"
          f"   連線: MCP over stdio{RESET}\n")

    # 以子行程啟動 MCP Server；顯式傳 env 才能把 GEMINI_API_KEY/PYTHONUTF8/PATH 傳進 server
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[SERVER_SCRIPT],
        env={**os.environ},
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            tool_names = ", ".join(t.name for t in tools.tools)
            print(f"[MCP] 已連線 Server，可用工具：{tool_names}\n")

            # 1. 前處理（呼叫 tool）
            pre = _result(await session.call_tool("preprocess_data", {"csv_path": data_path}))
            rows = pre["rows"]
            print(f"[1/3] tool preprocess_data：載入 {len(rows)} 筆，"
                  f"填補缺失值 {pre['n_missing_filled']} 個。")

            # 2. 異常偵測（呼叫 tool）
            results = _result(await session.call_tool(
                "detect_anomalies", {"rows": rows, "score_threshold": score_threshold}))
            anomalies = [(i, rows[i], results[i]) for i in range(len(rows))
                         if results[i]["is_anomaly"]]
            print(f"[2/3] tool detect_anomalies：發現 {len(anomalies)} 筆異常。")

            # 3. 逐筆呼叫 suggest_maintenance 取得建議並輸出警報
            print(f"[3/3] tool suggest_maintenance（逐筆）異常明細與維護建議：\n")
            for idx, row, res in anomalies:
                suggestion = _result(await session.call_tool("suggest_maintenance", {
                    "temp": row["temp"], "pressure": row["pressure"],
                    "vibration": row["vibration"],
                    "triggered_rules": res["triggered_rules"], "backend": backend,
                }))
                print_alert(idx, row, res, suggestion)
            if anomalies:
                print(f"{_score_color(anomalies[0][2]['score'])}{'─' * 60}{RESET}")

    # 摘要 + 成效（Client 端計算）
    return print_summary(rows, results)


def print_summary(rows, results):
    """印出偵測摘要並以 label 為 ground truth 計算成效；回傳 metrics。"""
    n_anomalies = sum(1 for r in results if r["is_anomaly"])
    metrics = evaluate(rows, results)
    print(f"\n{CYAN}=== 偵測摘要 ==={RESET}")
    print(f"   總列數 : {len(rows)}    偵測異常 : {n_anomalies}    "
          f"異常比例 : {n_anomalies / len(rows) * 100:.1f}%")
    print(f"   成效（以 label 為準）：")
    print(f"     Accuracy = {GREEN}{metrics['accuracy']:.3f}{RESET}   "
          f"Precision = {GREEN}{metrics['precision']:.3f}{RESET}   "
          f"Recall = {GREEN}{metrics['recall']:.3f}{RESET}")
    print(f"     TP={metrics['tp']} FP={metrics['fp']} "
          f"TN={metrics['tn']} FN={metrics['fn']}")
    return metrics


async def run_agentic(data_path, backend="template", score_threshold=SCORE_THRESHOLD_DEFAULT,
                      model=None, host=None):
    """agentic 模式：由本地 Ollama LLM 決定 MCP 工具呼叫順序（控制流由模型產生）。

    與 run() 的差別：run() 用 Python 寫死呼叫順序；此處僅提供「工具箱」與目標，
    由 LLM 自己 plan → call → observe。工具執行仍走同一組 MCP tools。
    """
    import agent_brain

    model = model or agent_brain.MODEL
    host = host or agent_brain.HOST

    print(f"{CYAN}=== 智慧工廠異常警報 AI Agent（agentic / 本地 LLM 決策）==={RESET}")
    print(f"{DIM}資料來源: {data_path}   決策腦: Ollama {model}   建議模式: "
          f"{BACKEND_LABELS.get(backend, backend)}   連線: MCP over stdio{RESET}\n")

    server_params = StdioServerParameters(
        command=sys.executable, args=[SERVER_SCRIPT], env={**os.environ},
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print(f"[MCP] 已連線 Server，可用工具："
                  f"{', '.join(t.name for t in tools.tools)}\n")

            # 資料留在 Python 端的 state；工具只回「摘要」給 LLM（見 agent_brain 說明）
            state = {}

            async def _preprocess(args):
                path = args.get("csv_path") or data_path
                pre = _result(await session.call_tool("preprocess_data", {"csv_path": path}))
                state["rows"] = pre["rows"]
                print(f"   {DIM}↳ 載入 {len(pre['rows'])} 筆，填補缺失值 "
                      f"{pre['n_missing_filled']} 個{RESET}")
                return (f"Preprocessed {len(pre['rows'])} rows, filled "
                        f"{pre['n_missing_filled']} missing values.")

            async def _detect(args):
                if "rows" not in state:
                    return "ERROR: must call preprocess_data first."
                thr = args.get("score_threshold", score_threshold)
                results = _result(await session.call_tool(
                    "detect_anomalies", {"rows": state["rows"], "score_threshold": thr}))
                state["results"] = results
                n = sum(1 for r in results if r["is_anomaly"])
                print(f"   {DIM}↳ 發現 {n} 筆異常（門檻 {thr}）{RESET}")
                return f"Detected {n} anomalies out of {len(results)} rows."

            async def _report(args):
                if "results" not in state:
                    return "ERROR: must call detect_anomalies first."
                if state.get("reported"):
                    return "Already reported. You are done — reply with a final summary."
                rows, results = state["rows"], state["results"]
                anomalies = [(i, rows[i], results[i]) for i in range(len(rows))
                             if results[i]["is_anomaly"]]
                print(f"\n{CYAN}異常明細與維護建議：{RESET}\n")
                for idx, row, res in anomalies:
                    suggestion = _result(await session.call_tool("suggest_maintenance", {
                        "temp": row["temp"], "pressure": row["pressure"],
                        "vibration": row["vibration"],
                        "triggered_rules": res["triggered_rules"], "backend": backend,
                    }))
                    print_alert(idx, row, res, suggestion)
                if anomalies:
                    print(f"{_score_color(anomalies[0][2]['score'])}{'─' * 60}{RESET}")
                state["reported"] = True
                return f"Reported {len(anomalies)} anomalies with maintenance suggestions."

            executors = {
                "preprocess_data": _preprocess,
                "detect_anomalies": _detect,
                "report_anomalies": _report,
            }

            def on_tool_call(name, args):
                print(f"{YELLOW}[決策腦] LLM 決定呼叫 → {name}({args or ''}){RESET}")

            goal = (f"Analyze the smart-factory equipment sensor data located at "
                    f"'{data_path}', find any equipment anomalies, and report them "
                    f"with maintenance suggestions.")

            try:
                final = await agent_brain.run(goal, executors, model=model, host=host,
                                              on_tool_call=on_tool_call)
                print(f"\n{CYAN}[決策腦] 最終結論：{RESET}{final}")
            except RuntimeError as e:
                print(f"{RED}[錯誤] {e}{RESET}")
                return None

            if "results" in state:
                return print_summary(state["rows"], state["results"])
            return None


def main():
    parser = argparse.ArgumentParser(description="智慧工廠異常警報 AI Agent（MCP Client）")
    parser.add_argument("--data", default=DEFAULT_DATA, help="感測資料 CSV 路徑")
    parser.add_argument("--suggest-backend", choices=["template", "gemini", "ollama"],
                        default=None,
                        help="維護建議生成引擎：template（預設）/ gemini / ollama（本地 LLM）")
    parser.add_argument("--use-llm", action="store_true",
                        help="（等同 --suggest-backend gemini）使用 Google Gemini 生成建議")
    parser.add_argument("--score-threshold", type=float, default=SCORE_THRESHOLD_DEFAULT,
                        help="統計異常分數門檻（0~1，預設 0.6）")
    parser.add_argument("--agentic", action="store_true",
                        help="由本地 Ollama LLM 決定 MCP 工具呼叫順序（真・agentic 模式）")
    parser.add_argument("--ollama-model", default=None,
                        help="agentic 決策腦模型（預設 qwen2.5:7b，或環境變數 OLLAMA_MODEL）")
    parser.add_argument("--ollama-host", default=None,
                        help="Ollama 位址（預設 http://localhost:11434，或環境變數 OLLAMA_HOST）")
    args = parser.parse_args()

    if not os.path.exists(args.data):
        print(f"{RED}[錯誤] 找不到資料檔: {args.data}{RESET}")
        print(f"請先執行: python src/generate_data.py")
        sys.exit(1)

    # backend 解析：--suggest-backend 優先；否則 --use-llm 視為 gemini；再否則 template
    backend = args.suggest_backend or ("gemini" if args.use_llm else "template")

    if args.agentic:
        asyncio.run(run_agentic(
            args.data, backend=backend, score_threshold=args.score_threshold,
            model=args.ollama_model, host=args.ollama_host))
    else:
        asyncio.run(run(args.data, backend=backend,
                        score_threshold=args.score_threshold))


if __name__ == "__main__":
    main()
