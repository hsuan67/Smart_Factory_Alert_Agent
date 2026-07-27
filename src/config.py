"""
組態載入：從專案根目錄的 .env 讀取設定（如 GEMINI_API_KEY）到環境變數。

用意：讓使用者只要編輯專案根目錄的 `.env` 檔，就能持續手動更換 API 金鑰，
      不必每次在終端重設環境變數。

規則：已存在於系統環境變數的值優先（不會被 .env 覆蓋），方便臨時覆寫。
"""

import os

# 專案根目錄（src/ 的上一層）下的 .env
ENV_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".env",
)


def load_env(path=ENV_PATH):
    """讀取 .env 檔並填入 os.environ（不覆蓋既有環境變數）。找不到檔案則靜默略過。"""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)
