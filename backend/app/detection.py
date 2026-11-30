from dataclasses import dataclass
import numpy as np


@dataclass
class Detection:
    error_anomaly: bool
    latency_anomaly: bool
    z_score: float
    baseline_ready: bool


def evaluate(
    rates: list[float], current_rate: float, latencies: list[float], p99: float, minimum: int = 60
) -> Detection:
    if len(rates) < minimum:
        return Detection(False, False, 0.0, False)
    mean = float(np.mean(rates))
    std = max(float(np.std(rates)), 0.005)  # Avoid zero-variance division and tiny noise spikes.
    z = (current_rate - mean) / std
    ewma = latencies[0] if latencies else 0
    for latency in latencies[1:]:
        ewma = 0.2 * latency + 0.8 * ewma
    latency_std = float(np.std(latencies)) if latencies else 0
    return Detection(
        z > 3 and current_rate > mean + 0.02,
        bool(latencies) and p99 > ewma + max(3 * latency_std, 50),
        z,
        True,
    )


def cosine_distance(a: list[float], b: list[float]) -> float:
    left, right = np.asarray(a), np.asarray(b)
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    return 1.0 if not denominator else float(1 - np.dot(left, right) / denominator)
