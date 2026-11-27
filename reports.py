from destinations import service_name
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


def destination_query(where):
    return f"""
        WITH samples AS (
            SELECT peer, minute, host, '' AS hostname, '' AS source,
                0 AS download, 0 AS upload, bytes AS legacy, active, 0 AS flows
            FROM host_minutes WHERE {where}
            UNION ALL
            SELECT peer, minute, host, hostname, source, download, upload, 0, active, flows
            FROM destination_minutes WHERE {where}
        ), named AS (
            SELECT peer, minute, samples.host, download, upload, legacy, active, flows,
                COALESCE(NULLIF(samples.hostname, ''), NULLIF(cache.hostname, ''), '') AS hostname,
                CASE WHEN samples.hostname != '' THEN source
                     WHEN cache.hostname != '' THEN 'ptr'
                     ELSE 'ip' END AS source
            FROM samples LEFT JOIN destination_names AS cache ON cache.host = samples.host
        ), destinations AS (
            SELECT *, service_for(hostname) AS service,
                COALESCE(NULLIF(service_for(hostname), ''), NULLIF(hostname, ''), host) AS name,
                download + upload + legacy AS bytes
            FROM named
        )
    """


def rank_destinations(db, query, params):
    rows = db.execute(query + """
        , totals AS (
            SELECT name, SUM(download) AS download, SUM(upload) AS upload,
                SUM(legacy) AS legacy, SUM(bytes) AS bytes, SUM(active) AS active,
                MAX(hostname) AS hostname, SUM(flows) AS flows,
                GROUP_CONCAT(DISTINCT source) AS sources
            FROM (
                SELECT name, SUM(download) AS download, SUM(upload) AS upload,
                    SUM(legacy) AS legacy, SUM(bytes) AS bytes, MIN(60, SUM(active)) AS active,
                    MAX(hostname) AS hostname, SUM(flows) AS flows,
                    GROUP_CONCAT(DISTINCT source) AS source
                FROM destinations GROUP BY peer, minute, name
            )
            GROUP BY name
        ), ranked AS (
            SELECT *,
                ROW_NUMBER() OVER (ORDER BY bytes DESC, name) AS by_total,
                ROW_NUMBER() OVER (ORDER BY download DESC, name) AS by_download,
                ROW_NUMBER() OVER (ORDER BY upload DESC, name) AS by_upload,
                ROW_NUMBER() OVER (ORDER BY active DESC, name) AS by_activity
            FROM totals
        )
        SELECT * FROM ranked
        WHERE by_total <= 10 OR by_download <= 10 OR by_upload <= 10 OR by_activity <= 10
        ORDER BY by_total
    """, params)
    rankings = []
    for row in rows:
        item = dict(row)
        item["sources"] = sorted(set(item["sources"].split(",")))
        rankings.append(item)
    return rankings


def host_report(db, where, filters, start, step, series):
    db.create_function("service_for", 1, service_name, deterministic=True)
    query = destination_query(where)
    params = filters + filters
    rankings = rank_destinations(db, query, params)
    chart_groups = {
        "both": [row["name"] for row in rankings if row["by_total"] <= 4],
        "download": [row["name"] for row in sorted(rankings, key=lambda row: row["by_download"])
                     if row["by_download"] <= 4 and row["download"]],
        "upload": [row["name"] for row in sorted(rankings, key=lambda row: row["by_upload"])
                   if row["by_upload"] <= 4 and row["upload"]],
    }
    chart_names = list(dict.fromkeys(name for groups in chart_groups.values() for name in groups))
    if chart_names:
        placeholders = ", ".join("?" for _ in chart_names)
        rows = db.execute(query + f"""
            SELECT (minute - ?) / ? AS bucket, name, SUM(download), SUM(upload), SUM(legacy)
            FROM destinations WHERE name IN ({placeholders}) GROUP BY bucket, name
        """, (*params, start, step, *chart_names))
        for bucket, name, download, upload, legacy in rows:
            series[bucket]["destinations"][name] = {
                "download": download, "upload": upload, "legacy": legacy,
            }

    totals = db.execute(query + """
        SELECT COUNT(DISTINCT host) AS addresses, COUNT(DISTINCT name) AS destinations,
            COALESCE(SUM(download), 0) AS download, COALESCE(SUM(upload), 0) AS upload,
            COALESCE(SUM(legacy), 0) AS legacy, COALESCE(SUM(flows), 0) AS flows,
            COALESCE(SUM(CASE WHEN service NOT IN ('', 'Google infrastructure', 'Meta infrastructure')
                THEN bytes ELSE 0 END), 0) AS identified
        FROM destinations
    """, params).fetchone()
    sources = dict(db.execute(query + """
        SELECT source, SUM(bytes) FROM destinations GROUP BY source
    """, params))

    return chart_groups, rankings, dict(totals, sources=sources)


def traffic_report(path, start, end, step, client):
    where = "minute >= ? AND minute < ?"
    filters = (start, end)
    if client:
        where += " AND peer = ?"
        filters += (client,)

    series = [
        {"time": timestamp, "end": min(timestamp + step, end), "download": 0, "upload": 0,
         "destinations": {}, "observed": False}
        for timestamp in range(start, end, step)
    ]

    with database(path) as db:
        db.execute("BEGIN")
        clients = [dict(row) for row in db.execute(
            "SELECT id, name, address, handshake, seen FROM peers ORDER BY name, id"
        )]
        rows = db.execute(f"""
            WITH per_minute AS (
                SELECT minute, SUM(download) AS download, SUM(upload) AS upload, SUM(active) AS active
                FROM minutes WHERE {where} GROUP BY minute
            )
            SELECT (minute - ?) / ? AS bucket, SUM(download), SUM(upload), SUM(active),
                COUNT(*), MAX(download), MAX(upload)
            FROM per_minute GROUP BY bucket
        """, (*filters, start, step))
        active = observed = peak_download = peak_upload = 0
        for bucket, download, upload, seconds, minutes, minute_download, minute_upload in rows:
            series[bucket].update(download=download, upload=upload, observed=True)
            active += seconds
            observed += minutes
            peak_download = max(peak_download, minute_download)
            peak_upload = max(peak_upload, minute_upload)
        active_clients = db.execute(
            f"SELECT COUNT(DISTINCT peer) FROM minutes WHERE {where} AND active > 0", filters
        ).fetchone()[0]

        chart_groups, services, host_stats = host_report(db, where, filters, start, step, series)

    return {
        "clients": clients,
        "start": start,
        "end": end,
        "step": step,
        "series": series,
        "active": active,
        "chart_hosts": chart_groups["both"],
        "chart_groups": chart_groups,
        "services": services,
        "host_bytes": host_stats["download"] + host_stats["upload"] + host_stats["legacy"],
        "stats": {
            "host": host_stats,
            "observed_minutes": observed,
            "active_clients": active_clients,
            "peak_download": peak_download,
            "peak_upload": peak_upload,
        },
    }
