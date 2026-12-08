from .services import SHARED_SERVICES, can_refine_ptr, network_name, service_name

PAGE_SIZE = 20
RANK_FIELDS = {"bytes", "download", "upload", "active"}
LOOKBACK_SECONDS = 15 * 60
LATE_OBSERVATION_SECONDS = 3 * 60
ADJACENT_SAMPLE_SECONDS = 60
DISPLAY_NAMES_RU = {
    "Google infrastructure": "Инфраструктура Google",
    "Meta infrastructure": "Инфраструктура Meta",
    "Blizzard network": "Инфраструктура Blizzard",
}


def destination_identity(hostname):
    identity = service_name(hostname) or hostname
    return "" if identity in SHARED_SERVICES else identity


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


def prepare_destinations(db, where, filters):
    db.create_function("service_for", 1, service_name, deterministic=True)
    db.create_function("identity_for", 1, destination_identity, deterministic=True)
    db.create_function("network_for", 1, network_name, deterministic=True)
    db.create_function("is_shared", 1, lambda service: service in SHARED_SERVICES, deterministic=True)
    db.create_function("can_refine_ptr", 2, can_refine_ptr, deterministic=True)
    db.execute(f"""
        CREATE TEMP TABLE report_destinations AS
        WITH traffic AS (
            SELECT peer, minute, host, '' AS hostname, '' AS source,
                0 AS download, 0 AS upload, bytes AS legacy, active, 0 AS flows
            FROM host_minutes WHERE {where}
            UNION ALL
            SELECT peer, minute, host, hostname, source, download, upload, 0, active, flows
            FROM destination_minutes WHERE {where}
        ), samples AS (
            SELECT traffic.*, COALESCE(cache.hostname, '') AS ptr
            FROM traffic LEFT JOIN destination_names AS cache ON cache.host = traffic.host
        ), unnamed AS (
            SELECT DISTINCT peer, minute, host, ptr FROM samples
            WHERE hostname = '' AND (ptr = '' OR is_shared(service_for(ptr)))
              AND (network_for(host) = '' OR is_shared(network_for(host)))
        ), related AS (
            SELECT unnamed.peer, unnamed.minute, unnamed.host, MAX(proof.hostname) AS hostname
            FROM unnamed
            JOIN destination_minutes AS proof INDEXED BY destination_proof_by_peer
                ON proof.peer = unnamed.peer AND proof.host = unnamed.host
                AND proof.minute BETWEEN unnamed.minute - ? AND unnamed.minute + ?
            WHERE proof.hostname != '' AND proof.source IN ('tls', 'quic', 'http')
              AND identity_for(proof.hostname) != ''
            GROUP BY unnamed.peer, unnamed.minute, unnamed.host
            HAVING MIN(identity_for(proof.hostname)) = MAX(identity_for(proof.hostname))
                AND (unnamed.ptr = '' OR can_refine_ptr(unnamed.ptr, MAX(identity_for(proof.hostname))))
                AND (COUNT(DISTINCT proof.minute) >= 2 OR MIN(ABS(proof.minute - unnamed.minute)) <= ?)
        ), named AS (
            SELECT samples.peer, samples.minute, samples.host, download, upload, legacy, active, flows,
                COALESCE(NULLIF(samples.hostname, ''), related.hostname, samples.ptr) AS hostname,
                CASE WHEN samples.hostname != '' THEN source
                     WHEN related.hostname IS NOT NULL THEN 'related'
                     WHEN samples.ptr != '' THEN 'ptr'
                     ELSE 'ip' END AS source
            FROM samples LEFT JOIN related ON related.peer = samples.peer
                AND related.minute = samples.minute AND related.host = samples.host
        ), classified AS (
            SELECT *, service_for(hostname) AS domain_service,
                CASE WHEN source IN ('ip', 'ptr') AND service_for(hostname) = ''
                     THEN network_for(host) ELSE '' END AS network
            FROM named
        )
        SELECT peer, minute, host, download, upload, legacy, active, flows,
            CASE WHEN source = 'protocol' THEN '' ELSE hostname END AS hostname,
            CASE WHEN network != '' THEN 'network' ELSE source END AS source,
            COALESCE(NULLIF(domain_service, ''), network) AS service,
            COALESCE(NULLIF(domain_service, ''), NULLIF(network, ''), NULLIF(hostname, ''), host) AS name,
            download + upload + legacy AS bytes
        FROM classified
    """, (*filters, *filters, LOOKBACK_SECONDS, LATE_OBSERVATION_SECONDS, ADJACENT_SAMPLE_SECONDS))


def destination_page(db, options, destination_count):
    search, sort, requested_page = options
    condition = ""
    entries = destination_count
    if search:
        terms = search_terms(search)
        db.create_function(
            "matches_destination", 3,
            lambda name, hostname, host: matches_destination(name, hostname, host, *terms),
            deterministic=True,
        )
        db.execute("""
            CREATE TEMP TABLE matching_destinations AS
            SELECT DISTINCT name FROM report_destinations
            WHERE matches_destination(name, hostname, host)
        """)
        entries = db.execute("SELECT COUNT(*) FROM matching_destinations").fetchone()[0]
        condition = "WHERE name IN (SELECT name FROM matching_destinations)"

    pages = (entries + PAGE_SIZE - 1) // PAGE_SIZE
    page = min(requested_page, max(1, pages))
    order = f"{sort} DESC, bytes DESC, name"
    limit = "LIMIT ? OFFSET ?"
    select_page = f"ORDER BY {order} {limit}" if sort != "active" else ""
    rows = db.execute(f"""
        WITH selected AS (
            SELECT * FROM destination_totals {condition} {select_page}
        ), activity AS (
            SELECT name, SUM(active) AS active FROM (
                SELECT name, MIN(60, SUM(active)) AS active
                FROM report_destinations WHERE name IN (SELECT name FROM selected)
                GROUP BY name, peer, minute
            ) GROUP BY name
        )
        SELECT selected.*, activity.active FROM selected JOIN activity USING (name)
        ORDER BY {order} {limit if sort == "active" else ""}
    """, (PAGE_SIZE, (page - 1) * PAGE_SIZE))
    rankings = []
    for row in rows:
        item = dict(row)
        item["sources"] = sorted(set(item["sources"].split(",")))
        rankings.append(item)
    return rankings, {
        "search": search, "sort": sort, "page": page, "pages": pages,
        "entries": entries, "size": PAGE_SIZE,
    }


def chart_destinations(db):
    rankings = list(db.execute("""
        WITH ranked AS (
            SELECT name, download, upload,
                ROW_NUMBER() OVER (ORDER BY bytes DESC, name) AS by_total,
                ROW_NUMBER() OVER (ORDER BY download DESC, name) AS by_download,
                ROW_NUMBER() OVER (ORDER BY upload DESC, name) AS by_upload
            FROM destination_totals
        )
        SELECT * FROM ranked
        WHERE by_total <= 4 OR by_download <= 4 OR by_upload <= 4
        ORDER BY by_total
    """))
    return {
        "both": [row["name"] for row in rankings if row["by_total"] <= 4],
        "download": [row["name"] for row in sorted(rankings, key=lambda row: row["by_download"])
                     if row["by_download"] <= 4 and row["download"]],
        "upload": [row["name"] for row in sorted(rankings, key=lambda row: row["by_upload"])
                   if row["by_upload"] <= 4 and row["upload"]],
    }


def host_report(db, where, filters, start, step, series, options, chart_focus):
    prepare_destinations(db, where, filters)
    db.execute("""
        CREATE TEMP TABLE destination_totals AS
        SELECT name, SUM(download) AS download, SUM(upload) AS upload,
            SUM(legacy) AS legacy, SUM(bytes) AS bytes, MAX(hostname) AS hostname,
            SUM(flows) AS flows, GROUP_CONCAT(DISTINCT source) AS sources
        FROM report_destinations GROUP BY name
    """)
    if chart_focus:
        chart_groups = {direction: [chart_focus] for direction in ("both", "download", "upload")}
    else:
        chart_groups = chart_destinations(db)
    chart_names = list(dict.fromkeys(name for groups in chart_groups.values() for name in groups))
    if chart_names:
        placeholders = ", ".join("?" for _ in chart_names)
        rows = db.execute(f"""
            SELECT (minute - ?) / ? AS bucket, name, SUM(download), SUM(upload), SUM(legacy)
            FROM report_destinations WHERE name IN ({placeholders}) GROUP BY bucket, name
        """, (start, step, *chart_names))
        for bucket, name, download, upload, legacy in rows:
            series[bucket]["destinations"][name] = {
                "download": download, "upload": upload, "legacy": legacy,
            }

    totals = db.execute("""
        SELECT COUNT(DISTINCT host) AS addresses, (SELECT COUNT(*) FROM destination_totals) AS destinations,
            COALESCE(SUM(download), 0) AS download, COALESCE(SUM(upload), 0) AS upload,
            COALESCE(SUM(legacy), 0) AS legacy, COALESCE(SUM(flows), 0) AS flows,
            COALESCE(SUM(CASE WHEN service != '' AND NOT is_shared(service)
                THEN bytes ELSE 0 END), 0) AS identified
        FROM report_destinations
    """).fetchone()
    sources = dict(db.execute("SELECT source, SUM(bytes) FROM report_destinations GROUP BY source"))

    rankings, pagination = destination_page(db, options, totals["destinations"])
    return chart_groups, rankings, pagination, dict(totals, sources=sources)
