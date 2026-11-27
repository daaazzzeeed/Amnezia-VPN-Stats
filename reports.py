from storage import database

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


def host_report(db, where, filters, start, step, series):
    destinations = f"""
        WITH destinations AS (
            SELECT peer, minute,
                COALESCE(NULLIF(service, ''), NULLIF(hostname, ''), traffic.host) AS name,
                NULLIF(hostname, '') AS hostname, bytes, active
            FROM host_minutes AS traffic
            LEFT JOIN destination_names AS names ON names.host = traffic.host
            WHERE {where}
        )
    """
    totals = {}
    for sort_column in ("bytes", "active"):
        rows = db.execute(destinations + f"""
            SELECT name, SUM(bytes) AS bytes, SUM(active) AS active, MAX(hostname) AS hostname
            FROM (
                SELECT name, SUM(bytes) AS bytes, MIN(60, SUM(active)) AS active, MAX(hostname) AS hostname
                FROM destinations GROUP BY peer, minute, name
            )
            GROUP BY name ORDER BY {sort_column} DESC, name LIMIT 10
        """, filters)
        totals.update((row["name"], dict(row)) for row in rows)

    chart_hosts = list(totals)[:4]
    if not chart_hosts:
        return [], [], 0

    counted = db.execute(f"SELECT SUM(bytes) FROM host_minutes WHERE {where}", filters).fetchone()[0]
    placeholders = ", ".join("?" for _ in chart_hosts)
    rows = db.execute(destinations + f"""
        SELECT (minute - ?) / ? AS bucket, name, SUM(bytes)
        FROM destinations WHERE name IN ({placeholders})
        GROUP BY bucket, name
    """, (*filters, start, step, *chart_hosts))

    positions = {host: index for index, host in enumerate(chart_hosts)}
    for point in series:
        point["services"] = [0] * len(chart_hosts)
    for bucket, host, volume in rows:
        series[bucket]["services"][positions[host]] = volume

    return chart_hosts, list(totals.values()), counted


def traffic_report(path, start, end, step, client):
    where = "minute >= ? AND minute < ?"
    filters = (start, end)
    if client:
        where += " AND peer = ?"
        filters += (client,)

    series = [
        {"time": timestamp, "end": min(timestamp + step, end), "download": 0, "upload": 0,
         "services": [], "observed": False}
        for timestamp in range(start, end, step)
    ]

    with database(path) as db:
        db.execute("BEGIN")
        clients = [dict(row) for row in db.execute(
            "SELECT id, name, address, handshake, seen FROM peers ORDER BY name, id"
        )]
        rows = db.execute(f"""
            SELECT (minute - ?) / ? AS bucket, SUM(download), SUM(upload), SUM(active)
            FROM minutes WHERE {where}
            GROUP BY bucket
        """, (start, step, *filters))
        active = 0
        for bucket, download, upload, seconds in rows:
            series[bucket].update(download=download, upload=upload, observed=True)
            active += seconds

        chart_hosts, services, host_bytes = host_report(db, where, filters, start, step, series)

    return {
        "clients": clients,
        "start": start,
        "end": end,
        "step": step,
        "series": series,
        "active": active,
        "chart_hosts": chart_hosts,
        "services": services,
        "host_bytes": host_bytes,
    }
