from prometheus_client import Counter, Gauge, Histogram

PROCESSED = Counter("logs_processed_total", "Processed log events", ["stage"])
FAILURES = Counter("pipeline_failures_total", "Processing failures", ["stage"])
LAG = Gauge("consumer_event_age_seconds", "Age of event when consumed", ["stage"])
OFFSET_LAG = Gauge("kafka_consumer_lag_records", "Unconsumed records", ["stage", "partition"])
CLUSTERS = Counter("error_clusters_created_total", "New error clusters")
SUMMARY_LATENCY = Histogram(
    "incident_summary_seconds", "Summary generation time", buckets=(0.1, 1, 3, 5, 7, 10, 20)
)
EMBED_LATENCY = Histogram("embedding_seconds", "Embedding latency")

INCIDENT_ACTIONS = Counter("incident_actions_total", "Operator feedback and resolution actions", ["action"])
SUMMARY_END_TO_END = Histogram(
    "incident_summary_end_to_end_seconds", "Detection to stored summary", buckets=(1, 3, 5, 7, 10, 20, 60)
)
