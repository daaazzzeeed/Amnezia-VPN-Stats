PERIODS = {"15m": 900, "1h": 3600, "6h": 21600, "12h": 43200, "24h": 86400, "7d": 604800}
CHART_STEPS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400, 604800)
MAX_BUCKETS = 72
MAX_TIMESTAMP = 253402300740


def time_range(params, now):
    fields = {"start", "end", "duration", "period"} & params.keys()
    if fields == {"start", "end"}:
        start = int(params["start"])
        end = int(params["end"])
    elif fields in ({"duration"}, {"period"}, set()):
        if "duration" in fields:
            duration = int(params["duration"])
        else:
            duration = PERIODS.get(params.get("period", "24h"), 0)
        end = (now + 59) // 60 * 60
        start = end - duration
    else:
        raise ValueError("Use either a duration or a start and end time.")
    if not 0 <= start < end <= MAX_TIMESTAMP or start % 60 or end % 60:
        raise ValueError("Invalid minute-aligned time range.")

    duration = end - start
    for step in CHART_STEPS:
        if duration <= step * MAX_BUCKETS:
            return start, end, step
    days_per_bucket = (duration + 86400 * MAX_BUCKETS - 1) // (86400 * MAX_BUCKETS)
    return start, end, days_per_bucket * 86400
