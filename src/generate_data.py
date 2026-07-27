"""
任務 1：智慧工廠感測器假資料產生器

產生 400 筆模擬機台感測數據（timestamp / temp / pressure / vibration / label），
約 15% 為異常列，並刻意塞入少量缺失值以便後續前處理展示清理能力。

閾值定義（與題目一致）：
    temp     正常 45–50°C   異常 > 52 或 < 43
    pressure 正常 1.00–1.05  異常 > 1.08 或 < 0.97
    vibration 正常 0.02–0.04 異常 > 0.07

執行：
    python src/generate_data.py
輸出：
    data/sensor_data.csv
"""

import os
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

# ---- 可調參數 ----
N_ROWS = 400              # 產生列數（落在題目建議的 300~500）
ANOMALY_RATIO = 0.15     # 異常列比例
MISSING_RATIO = 0.02     # 缺失值比例（僅數值欄位）
SEED = 42                # 固定亂數種子，確保可重現
START_TIME = datetime(2024, 6, 3, 19, 0, 0)  # 起始時間，每分鐘一筆

OUTPUT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "sensor_data.csv",
)


def _gen_normal(rng):
    """產生一列正常數據（三欄皆落在正常範圍）。"""
    return {
        "temp": round(rng.uniform(45.0, 50.0), 2),
        "pressure": round(rng.uniform(1.00, 1.05), 3),
        "vibration": round(rng.uniform(0.02, 0.04), 3),
    }


def _gen_abnormal(rng):
    """產生一列異常數據：隨機挑 1~2 個欄位塞進異常範圍，其餘維持正常。"""
    row = _gen_normal(rng)
    fields = rng.choice(["temp", "pressure", "vibration"],
                        size=rng.integers(1, 3), replace=False)
    for f in fields:
        if f == "temp":
            # 隨機偏高（>52）或偏低（<43）
            row["temp"] = round(rng.uniform(52.1, 58.0), 2) if rng.random() < 0.5 \
                else round(rng.uniform(38.0, 42.9), 2)
        elif f == "pressure":
            row["pressure"] = round(rng.uniform(1.081, 1.15), 3) if rng.random() < 0.5 \
                else round(rng.uniform(0.90, 0.969), 3)
        elif f == "vibration":
            row["vibration"] = round(rng.uniform(0.071, 0.15), 3)
    return row


# 開頭幾筆異常改用固定「示範值」：單一/少數欄位越界、嚴重度遞增，
# 讓 Z-score 分數明顯錯開，避免報告只截前幾筆時分數全是 1.000。
# 用固定 base（不耗用 rng）覆寫，但仍呼叫 _gen_abnormal 消耗等量亂數，
# 確保其餘資料與未加此功能前「完全一致」（指標、缺失值位置都不變）。
_CURATED_BASE = {"temp": 47.5, "pressure": 1.02, "vibration": 0.03}
CURATED_ANOMALIES = [
    {"vibration": 0.072},               # 震動剛過門檻 → 分數最低
    {"pressure": 0.955},                # 壓力偏低、中度
    {"temp": 53.8},                     # 溫度偏高、中高
    {"temp": 56.5, "vibration": 0.09},  # 高溫＋高震動 → 分數最高
]


def _label(row):
    """依實際數值判定 label，確保標籤與數據永遠一致。"""
    abnormal = (
        row["temp"] > 52 or row["temp"] < 43
        or row["pressure"] > 1.08 or row["pressure"] < 0.97
        or row["vibration"] > 0.07
    )
    return "abnormal" if abnormal else "normal"


def generate(n_rows=N_ROWS, seed=SEED):
    rng = np.random.default_rng(seed)
    rows = []
    n_abnormal = int(n_rows * ANOMALY_RATIO)
    # 前 n_abnormal 筆為異常，其餘正常，稍後打散順序
    flags = [True] * n_abnormal + [False] * (n_rows - n_abnormal)
    rng.shuffle(flags)

    curated_used = 0
    for i, is_abnormal in enumerate(flags):
        if is_abnormal:
            row = _gen_abnormal(rng)  # 一律呼叫以消耗等量亂數，維持後續資料不變
            if curated_used < len(CURATED_ANOMALIES):
                # 覆寫為示範值（不動 rng），讓開頭幾筆異常分數錯開
                row = {**_CURATED_BASE, **CURATED_ANOMALIES[curated_used]}
                curated_used += 1
        else:
            row = _gen_normal(rng)
        row["label"] = _label(row)
        row["timestamp"] = (START_TIME + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
        rows.append(row)

    df = pd.DataFrame(rows, columns=["timestamp", "temp", "pressure", "vibration", "label"])

    # 刻意塞入缺失值（僅數值欄位，label 不動），用於展示前處理清理
    n_missing = int(n_rows * 3 * MISSING_RATIO)  # 3 個數值欄位
    for _ in range(n_missing):
        r = rng.integers(0, n_rows)
        c = rng.choice(["temp", "pressure", "vibration"])
        df.at[r, c] = np.nan

    return df


def main():
    df = generate()
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    df.to_csv(OUTPUT_PATH, index=False)
    n_abn = (df["label"] == "abnormal").sum()
    n_miss = df[["temp", "pressure", "vibration"]].isna().sum().sum()
    print(f"[OK] 已產生 {len(df)} 筆資料 -> {OUTPUT_PATH}")
    print(f"     異常列: {n_abn} ({n_abn / len(df) * 100:.1f}%)  缺失值: {n_miss} 個")


if __name__ == "__main__":
    main()
