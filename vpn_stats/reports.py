from .destination_report import host_report
from .storage import database


def client_totals(db, start, end):
    rows = db.execute("""
        WITH totals AS (
            SELECT peer, SUM(download) AS download, SUM(upload) AS upload
            FROM minutes WHERE minute >= ? AND minute < ?
            GROUP BY peer
            HAVING SUM(download + upload) > 0
        )
        SELECT totals.peer AS id, COALESCE(peers.name, substr(totals.peer, 1, 8)) AS name,
               COALESCE(peers.address, '') AS address, download, upload, download + upload AS bytes
        FROM totals LEFT JOIN peers ON peers.id = totals.peer
        ORDER BY bytes DESC, totals.peer
    """, (start, end))
    return [dict(row) for row in rows]


def traffic_report(path, start, end, step, client, options=("", "bytes", 1), chart_focus=""):
    where = "minute >= ? AND minute < ?"
    filters = (start, end)
    if client:
        where += " AND peer = ?"
        filters += (client,)

    series = [
        {"time": timestamp, "end": min(timestamp + step, end), "download": 0, "upload": 0,
         "destinations": {}, "peers": {}, "observed": False}
        for timestamp in range(start, end, step)
    ]

    with database(path) as db:
        db.execute("BEGIN")
        clients = [dict(row) for row in db.execute(
            "SELECT id, name, address, handshake, seen FROM peers ORDER BY name, id"
        )]
        client_ranking = client_totals(db, start, end)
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
        if not client:
            by_peer = db.execute("""
                SELECT (minute - ?) / ? AS bucket, peer, SUM(download), SUM(upload)
                FROM minutes
                WHERE minute >= ? AND minute < ?
                GROUP BY bucket, peer
                HAVING SUM(download) > 0 OR SUM(upload) > 0
            """, (start, step, start, end))
            for bucket, peer, download, upload in by_peer:
                series[bucket]["peers"][peer] = {"download": download, "upload": upload}

        chart_groups, services, pagination, host_stats = host_report(
            db, where, filters, start, step, series, options, chart_focus
        )

    return {
        "clients": clients,
        "client_ranking": client_ranking,
        "start": start,
        "end": end,
        "step": step,
        "series": series,
        "active": active,
        "chart_hosts": chart_groups["both"],
        "chart_groups": chart_groups,
        "chart_focus": chart_focus,
        "services": services,
        "ranking": pagination,
        "host_bytes": host_stats["download"] + host_stats["upload"] + host_stats["legacy"],
        "stats": {
            "host": host_stats,
            "observed_minutes": observed,
            "active_clients": active_clients,
            "peak_download": peak_download,
            "peak_upload": peak_upload,
        },
    }
