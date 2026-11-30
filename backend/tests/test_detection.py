from app.detection import evaluate, cosine_distance


def test_baseline_warmup_never_claims_anomaly():
    result = evaluate([0.01] * 10, 0.9, [30] * 10, 900)
    assert not result.baseline_ready and not result.error_anomaly


def test_error_spike_after_healthy_baseline():
    result = evaluate([0.01] * 60, 0.25, [40] * 60, 45)
    assert result.error_anomaly and not result.latency_anomaly


def test_normal_traffic_and_tiny_noise():
    assert not evaluate([0.01] * 60, 0.011, [40] * 60, 41).error_anomaly


def test_latency_spike_and_similarity():
    assert evaluate([0.01] * 60, 0.01, [40] * 60, 900).latency_anomaly
    assert abs(cosine_distance([1, 0], [1, 0])) < 1e-9
    assert cosine_distance([1, 0], [0, 1]) == 1
    assert cosine_distance([0, 0], [1, 0]) == 1
