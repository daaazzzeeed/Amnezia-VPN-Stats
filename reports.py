from destinations import service_name
from network_names import network_name
from storage import database

PERIODS = {"15m": 900, "1h": 3600, "6h": 21600, "12h": 43200, "24h": 86400, "7d": 604800}
CHART_STEPS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400, 604800)
MAX_BUCKETS = 72
MAX_TIMESTAMP = 253402300740
PAGE_SIZE = 20
RANK_FIELDS = {"bytes", "download", "upload", "active"}
DISPLAY_NAMES_RU = {
    "Google infrastructure": "Инфраструктура Google",
    "Meta infrastructure": "Инфраструктура Meta",
    "Blizzard network": "Инфраструктура Blizzard",
}


def destination_identity(hostname):
    identity = service_name(hostname) or hostname
    return "" if identity in DISPLAY_NAMES_RU else identity


def ranking_options(params):
    search = params.get("search", "").strip()
    sort = params.get("sort", "bytes")
    page = int(params.get("page", "1"))
    if len(search) > 253 or sort not in RANK_FIELDS or page < 1:
        raise ValueError("Invalid destination ranking")
    return search, sort, page


def search_terms(search):
    terms = [search.casefold()]
    if not search.isascii():
        try:
            ascii_domain = search.encode("idna").decode("ascii").lower()
            if ascii_domain != terms[0]:
                terms.append(ascii_domain)
        except UnicodeError:
            pass
    return terms


def matches_destination(name, hostname, host, *terms):
    values = (name, hostname, host, DISPLAY_NAMES_RU.get(name, ""))
    return any(term in value.casefold() for term in terms for value in values)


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


def related_destinations(db, where, filters):
    db.execute("""
        CREATE TEMP TABLE related_names (
            peer TEXT NOT NULL, minute INTEGER NOT NULL, host TEXT NOT NULL,
            hostname TEXT NOT NULL, PRIMARY KEY (peer, minute, host)
        ) WITHOUT ROWID
    """)
    db.execute(f"""
        INSERT INTO related_names
        WITH unknown AS (
            SELECT peer, minute, host FROM host_minutes WHERE {where}
            UNION
            SELECT peer, minute, host FROM destination_minutes WHERE {where} AND hostname = ''
        )
        SELECT unknown.peer, unknown.minute, unknown.host, MAX(proof.hostname)
        FROM unknown
        JOIN destination_minutes AS proof ON proof.peer = unknown.peer AND proof.host = unknown.host
            AND proof.minute BETWEEN unknown.minute - 300 AND unknown.minute + 180
        LEFT JOIN destination_names AS cache ON cache.host = unknown.host
        WHERE COALESCE(cache.hostname, '') = '' AND network_for(unknown.host) = ''
          AND proof.hostname != '' AND proof.source IN ('tls', 'quic', 'http')
          AND identity_for(proof.hostname) != ''
        GROUP BY unknown.peer, unknown.minute, unknown.host
        HAVING COUNT(DISTINCT proof.minute) >= 2
           AND MIN(identity_for(proof.hostname)) = MAX(identity_for(proof.hostname))
    """, filters + filters)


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
            SELECT samples.peer, samples.minute, samples.host, download, upload, legacy, active, flows,
                COALESCE(NULLIF(samples.hostname, ''), NULLIF(cache.hostname, ''), related.hostname, '') AS hostname,
                CASE WHEN samples.hostname != '' THEN source
                     WHEN cache.hostname != '' THEN 'ptr'
                     WHEN related.hostname IS NOT NULL THEN 'related'
                     ELSE 'ip' END AS source
            FROM samples LEFT JOIN destination_names AS cache ON cache.host = samples.host
            LEFT JOIN related_names AS related ON related.peer = samples.peer
                AND related.minute = samples.minute AND related.host = samples.host
        ), classified AS (
            SELECT *,
                CASE WHEN source IN ('ip', 'ptr') AND service_for(hostname) = ''
                     THEN network_for(host) ELSE '' END AS network
            FROM named
        ), destinations AS (
            SELECT peer, minute, host, download, upload, legacy, active, flows,
                CASE WHEN source = 'protocol' THEN '' ELSE hostname END AS hostname,
                CASE WHEN network != '' THEN 'network' ELSE source END AS source,
                COALESCE(NULLIF(service_for(hostname), ''), network) AS service,
                COALESCE(NULLIF(service_for(hostname), ''), NULLIF(network, ''), NULLIF(hostname, ''), host) AS name,
                download + upload + legacy AS bytes
            FROM classified
        )
    """


def destination_page(db, query, params, options, destination_count):
    search, sort, requested_page = options
    grouping = ""
    page_params = params
    entries = destination_count
    if search:
        terms = search_terms(search)
        placeholders = ", ".join("?" for _ in terms)
        db.create_function("matches_destination", 3 + len(terms), matches_destination, deterministic=True)
        query += f"""
            , matching AS (
                SELECT DISTINCT name FROM destinations
                WHERE matches_destination(name, hostname, host, {placeholders})
            )
        """
        page_params += tuple(terms)
        entries = db.execute(query + "SELECT COUNT(*) FROM matching", page_params).fetchone()[0]
        grouping = "WHERE name IN (SELECT name FROM matching)"

    pages = (entries + PAGE_SIZE - 1) // PAGE_SIZE
    page = min(requested_page, max(1, pages))
    rows = db.execute(query + f"""
        SELECT name, SUM(download) AS download, SUM(upload) AS upload,
            SUM(legacy) AS legacy, SUM(bytes) AS bytes, SUM(active) AS active,
            MAX(hostname) AS hostname, SUM(flows) AS flows,
            GROUP_CONCAT(DISTINCT source) AS sources
        FROM (
            SELECT name, SUM(download) AS download, SUM(upload) AS upload,
                SUM(legacy) AS legacy, SUM(bytes) AS bytes, MIN(60, SUM(active)) AS active,
                MAX(hostname) AS hostname, SUM(flows) AS flows,
                GROUP_CONCAT(DISTINCT source) AS source
            FROM destinations {grouping} GROUP BY peer, minute, name
        )
        GROUP BY name ORDER BY {sort} DESC, bytes DESC, name LIMIT ? OFFSET ?
    """, (*page_params, PAGE_SIZE, (page - 1) * PAGE_SIZE))
    rankings = []
    for row in rows:
        item = dict(row)
        item["sources"] = sorted(set(item["sources"].split(",")))
        rankings.append(item)
    return rankings, {
        "search": search, "sort": sort, "page": page, "pages": pages,
        "entries": entries, "size": PAGE_SIZE,
    }


def chart_destinations(db, query, params):
    rankings = list(db.execute(query + """
        , totals AS (
            SELECT name, SUM(download) AS download, SUM(upload) AS upload, SUM(bytes) AS bytes
            FROM destinations GROUP BY name
        ), ranked AS (
            SELECT *,
                ROW_NUMBER() OVER (ORDER BY bytes DESC, name) AS by_total,
                ROW_NUMBER() OVER (ORDER BY download DESC, name) AS by_download,
                ROW_NUMBER() OVER (ORDER BY upload DESC, name) AS by_upload
            FROM totals
        )
        SELECT * FROM ranked
        WHERE by_total <= 4 OR by_download <= 4 OR by_upload <= 4
        ORDER BY by_total
    """, params))
    return {
        "both": [row["name"] for row in rankings if row["by_total"] <= 4],
        "download": [row["name"] for row in sorted(rankings, key=lambda row: row["by_download"])
                     if row["by_download"] <= 4 and row["download"]],
        "upload": [row["name"] for row in sorted(rankings, key=lambda row: row["by_upload"])
                   if row["by_upload"] <= 4 and row["upload"]],
    }


def host_report(db, where, filters, start, step, series, options, chart_focus):
    db.create_function("service_for", 1, service_name, deterministic=True)
    db.create_function("identity_for", 1, destination_identity, deterministic=True)
    db.create_function("network_for", 1, network_name, deterministic=True)
    related_destinations(db, where, filters)
    query = destination_query(where)
    params = filters + filters
    if chart_focus:
        chart_groups = {direction: [chart_focus] for direction in ("both", "download", "upload")}
    else:
        chart_groups = chart_destinations(db, query, params)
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
            COALESCE(SUM(CASE WHEN service NOT IN ('', 'Google infrastructure', 'Meta infrastructure', 'Blizzard network')
                THEN bytes ELSE 0 END), 0) AS identified
        FROM destinations
    """, params).fetchone()
    sources = dict(db.execute(query + """
        SELECT source, SUM(bytes) FROM destinations GROUP BY source
    """, params))

    rankings, pagination = destination_page(db, query, params, options, totals["destinations"])
    return chart_groups, rankings, pagination, dict(totals, sources=sources)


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
