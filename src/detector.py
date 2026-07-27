"""
任務 2：異常偵測模組（規則閾值 + Z-score 統計分數 混合）

  規則層：每列檢查三欄是否越界，回傳觸發的規則清單。
  統計層：以最大 |Z-score| 正規化為 0~1 的異常分數。
  判定  ：規則有觸發 或 統計分數超過門檻 -> 判為異常。
"""

# 題目定義的閾值
THRESHOLDS = {
    "temp": {"high": 52.0, "low": 43.0},
    "pressure": {"high": 1.08, "low": 0.97},
    "vibration": {"high": 0.07},  # 震動只有上界
}

SCORE_THRESHOLD_DEFAULT = 0.6  # 統計分數判異常的門檻


def check_rules(row):
    """回傳該列觸發的規則清單，例如 ['temp_high', 'vibration_high']。"""
    triggered = []
    if row["temp"] > THRESHOLDS["temp"]["high"]:
        triggered.append("temp_high")
    elif row["temp"] < THRESHOLDS["temp"]["low"]:
        triggered.append("temp_low")

    if row["pressure"] > THRESHOLDS["pressure"]["high"]:
        triggered.append("pressure_high")
    elif row["pressure"] < THRESHOLDS["pressure"]["low"]:
        triggered.append("pressure_low")

    if row["vibration"] > THRESHOLDS["vibration"]["high"]:
        triggered.append("vibration_high")
    return triggered


def anomaly_score(row):
    """以最大 |Z-score| / 3 正規化到 0~1（3 個標準差視為滿分）。"""
    zs = [abs(row["temp_z"]), abs(row["pressure_z"]), abs(row["vibration_z"])]
    return min(1.0, max(zs) / 3.0)


def detect_row(row, score_threshold=SCORE_THRESHOLD_DEFAULT):
    """對單列偵測，回傳 dict：is_anomaly / score / triggered_rules。"""
    triggered = check_rules(row)
    score = anomaly_score(row)
    is_anomaly = bool(triggered) or score > score_threshold
    return {
        "is_anomaly": is_anomaly,
        "score": round(score, 3),
        "triggered_rules": triggered,
    }


def detect_dataframe(df, score_threshold=SCORE_THRESHOLD_DEFAULT):
    """對整個 DataFrame 偵測，回傳每列的偵測結果 list。"""
    return [detect_row(row, score_threshold) for _, row in df.iterrows()]
