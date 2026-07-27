"""
任務 1：資料前處理模組

負責：
  1. 載入 CSV。
  2. 缺失值處理：數值欄位以「中位數」填補（比平均更抗離群值）。
  3. 標準化：對 temp/pressure/vibration 做 Z-score，輸出 *_z 欄位供統計偵測；
     原始值保留供規則判斷與顯示。
"""

import pandas as pd

NUMERIC_COLS = ["temp", "pressure", "vibration"]


def load_and_clean(csv_path):
    """載入 CSV 並回傳清理後的 DataFrame（含原始值欄與 *_z 標準化欄）。"""
    df = pd.read_csv(csv_path)

    # 確保數值欄位為 float，非數值/空值轉為 NaN
    for col in NUMERIC_COLS:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # 缺失值：以各欄位中位數填補
    n_missing_before = int(df[NUMERIC_COLS].isna().sum().sum())
    for col in NUMERIC_COLS:
        df[col] = df[col].fillna(df[col].median())

    # Z-score 標準化（供統計異常分數使用）
    for col in NUMERIC_COLS:
        mean, std = df[col].mean(), df[col].std()
        std = std if std > 1e-9 else 1.0  # 防呆：避免除以 0
        df[f"{col}_z"] = (df[col] - mean) / std

    df.attrs["n_missing_filled"] = n_missing_before
    return df


if __name__ == "__main__":
    import os

    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "sensor_data.csv",
    )
    cleaned = load_and_clean(path)
    print(cleaned.head())
    print(f"\n已填補缺失值: {cleaned.attrs['n_missing_filled']} 個")
