from collections import defaultdict
from datetime import datetime
from itertools import groupby
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .destination_report import prepare_destinations
from .routine import TrafficBlock, block_start, night_candidates, rest_summary, sustained_blocks
from .storage import database

NIGHT_END_HOUR = 6
SERVICE_CATEGORIES = {
    "video": ("YouTube", "TikTok", "Netflix", "Twitch", "Disney+", "Prime Video", "VK Video", "Rutube", "Kinopoisk"),
    "messaging": ("WhatsApp", "Telegram", "Signal", "Messenger", "Discord", "Snapchat", "Slack", "Microsoft Teams"),
}


def report_timezone(name):
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ValueError("Invalid timezone") from error


def client_profile(peer_id, name, address):
    profile = {
        "id": peer_id, "name": name, "address": address,
        "download": 0, "upload": 0, "bytes": 0, "observed_minutes": 0,
        "night_video_bytes": 0,
        "hours": [
            {"download": 0, "upload": 0, "sustained": 0, "observed_minutes": 0, "video_bytes": 0}
            for _ in range(24)
        ],
    }
    for category in SERVICE_CATEGORIES:
        profile[category] = {"bytes": 0, "services": {}}
    return profile


def profile_for(profiles, peer):
    if peer not in profiles:
        profiles[peer] = client_profile(peer, peer[:8], "")
    return profiles[peer]


def add_activity(db, profiles, where, filters, zone):
    days = defaultdict(lambda: defaultdict(int))
    blocks = defaultdict(lambda: defaultdict(TrafficBlock))
    rows = db.execute(f"""
        SELECT minute, peer, download, upload, download + upload AS bytes
        FROM minutes WHERE {where} ORDER BY minute
    """, filters)
    for minute, samples in groupby(rows, key=lambda row: row["minute"]):
        clock = datetime.fromtimestamp(minute, zone)
        local_date = clock.date()
        for sample in samples:
            peer = sample["peer"]
            profile = profile_for(profiles, peer)
            hour = profile["hours"][clock.hour]
            traffic = sample["bytes"]
            profile["bytes"] += traffic
            profile["observed_minutes"] += 1
            hour["observed_minutes"] += 1
            days[peer][local_date] += traffic
            blocks[peer][block_start(minute)].add(traffic)
            for field in ("download", "upload"):
                profile[field] += sample[field]
                hour[field] += sample[field]
    return days, blocks


def finish_profile(profile, days, blocks, zone):
    sustained = sustained_blocks(blocks)
    for timestamp in sustained:
        hour = datetime.fromtimestamp(timestamp, zone).hour
        profile["hours"][hour]["sustained"] += blocks[timestamp].samples
    profile["rest"] = rest_summary(night_candidates(blocks, sustained, zone), zone)
    busiest = None
    if profile["bytes"]:
        date, traffic = max(days.items(), key=lambda entry: entry[1])
        busiest = {"date": date.isoformat(), "bytes": traffic}
    profile.update(
        observed_days=len(days), active_days=sum(bool(traffic) for traffic in days.values()),
        busiest_day=busiest,
    )


def add_service_activity(db, profiles, where, filters, zone):
    prepare_destinations(db, where, filters)
    db.execute("CREATE TEMP TABLE service_categories (service TEXT PRIMARY KEY, category TEXT NOT NULL)")
    db.executemany("INSERT INTO service_categories VALUES (?, ?)", (
        (service, category) for category, services in SERVICE_CATEGORIES.items() for service in services
    ))
    rows = db.execute("""
        SELECT minute, peer, category, service, SUM(bytes) AS bytes
        FROM report_destinations JOIN service_categories USING (service)
        GROUP BY minute, peer, category, service ORDER BY minute, peer, category, service
    """)
    for minute, samples in groupby(rows, key=lambda row: row["minute"]):
        hour = datetime.fromtimestamp(minute, zone).hour
        for (peer, category), services in groupby(samples, key=lambda row: (row["peer"], row["category"])):
            profile = profile_for(profiles, peer)
            totals = profile[category]
            used_bytes = 0
            for row in services:
                name = row["service"]
                service = totals["services"].setdefault(name, {"name": name, "bytes": 0})
                service["bytes"] += row["bytes"]
                used_bytes += row["bytes"]
            totals["bytes"] += used_bytes
            if category == "video":
                profile["hours"][hour]["video_bytes"] += used_bytes
                if hour < NIGHT_END_HOUR:
                    profile["night_video_bytes"] += used_bytes


def insights_report(path, start, end, client, zone, hosts_enabled):
    where = "minute >= ? AND minute < ?"
    filters = (start, end)
    if client:
        where += " AND peer = ?"
        filters += (client,)

    with database(path) as db:
        db.execute("BEGIN")
        clients = [dict(row) for row in db.execute(
            "SELECT id, name, address, handshake, seen FROM peers ORDER BY name, id"
        )]
        profiles = {
            peer["id"]: client_profile(peer["id"], peer["name"], peer["address"])
            for peer in clients if not client or peer["id"] == client
        }
        days, blocks = add_activity(db, profiles, where, filters, zone)
        if hosts_enabled:
            add_service_activity(db, profiles, where, filters, zone)
    for profile in profiles.values():
        peer = profile["id"]
        finish_profile(profile, days.get(peer, {}), blocks.get(peer, {}), zone)
        for category in SERVICE_CATEGORIES:
            totals = profile[category]
            totals["services"] = sorted(totals["services"].values(), key=lambda service: (-service["bytes"], service["name"]))
    return {"start": start, "end": end, "timezone": zone.key, "clients": clients, "insights": list(profiles.values())}
