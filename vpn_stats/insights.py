from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from itertools import groupby
from statistics import median
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .destination_report import prepare_destinations
from .storage import database

NIGHT_END_HOUR = 6
MORNING_HOURS = range(5, 14)
QUIET_MINUTES = 90
SERVICE_CATEGORIES = {
    "video": ("YouTube", "TikTok", "Netflix", "Twitch", "Disney+", "Prime Video", "VK Video", "Rutube", "Kinopoisk"),
    "messaging": ("WhatsApp", "Telegram", "Signal", "Messenger", "Discord", "Snapchat", "Slack", "Microsoft Teams"),
}


def report_timezone(name):
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ValueError("Invalid timezone") from error


@dataclass
class ObservedDay:
    bytes: int = 0
    minutes: int = 0
    first_traffic: int | None = None
    minutes_to_first: int = 0
    resumed_minute: int | None = None
    night_traffic: bool = False


def client_profile(peer_id, name, address):
    profile = {
        "id": peer_id, "name": name, "address": address,
        "download": 0, "upload": 0, "bytes": 0, "active": 0,
        "observed_minutes": 0, "night_observed_minutes": 0, "night_bytes": 0, "night_active": 0,
        "night_video_bytes": 0,
        "hours": [
            {"download": 0, "upload": 0, "active": 0, "observed_minutes": 0, "video_bytes": 0, "video_active": 0}
            for _ in range(24)
        ],
    }
    for category in SERVICE_CATEGORIES:
        profile[category] = {"bytes": 0, "active": 0, "services": {}}
    return profile


def profile_for(profiles, peer):
    if peer not in profiles:
        profiles[peer] = client_profile(peer, peer[:8], "")
    return profiles[peer]


def add_activity(db, profiles, where, filters, zone):
    days = defaultdict(lambda: defaultdict(ObservedDay))
    previous_minutes = {}
    rows = db.execute(f"""
        SELECT minute, peer, download, upload, download + upload AS bytes, active
        FROM minutes WHERE {where} ORDER BY minute
    """, filters)
    for minute, samples in groupby(rows, key=lambda row: row["minute"]):
        clock = datetime.fromtimestamp(minute, zone)
        local_date = clock.date()
        local_minute = clock.hour * 60 + clock.minute
        for sample in samples:
            peer = sample["peer"]
            profile = profile_for(profiles, peer)
            hour = profile["hours"][clock.hour]
            day = days[peer][local_date]
            traffic = sample["bytes"]
            active = sample["active"]
            profile["bytes"] += traffic
            profile["observed_minutes"] += 1
            hour["observed_minutes"] += 1
            day.bytes += traffic
            day.minutes += 1
            for field in ("download", "upload", "active"):
                profile[field] += sample[field]
                hour[field] += sample[field]
            if clock.hour < NIGHT_END_HOUR:
                profile["night_bytes"] += traffic
                profile["night_active"] += active
                profile["night_observed_minutes"] += 1
                day.night_traffic |= bool(traffic)

            last_minute, quiet = previous_minutes.get(peer, (-60, 0))
            if minute != last_minute + 60:
                quiet = 0
            if traffic and day.first_traffic is None:
                day.first_traffic = minute
                day.minutes_to_first = day.minutes
            if traffic and quiet >= QUIET_MINUTES and clock.hour in MORNING_HOURS and day.resumed_minute is None:
                day.resumed_minute = local_minute
            previous_minutes[peer] = (minute, 0 if traffic or active else quiet + 1)
    return days


def median_or_none(values):
    return round(median(values)) if values else None


def finish_days(profile, days, start, end, zone):
    first_minutes = []
    resumed_minutes = []
    for date, day in days.items():
        midnight = int(datetime.combine(date, time.min, zone).timestamp())
        next_midnight = int(datetime.combine(date + timedelta(days=1), time.min, zone).timestamp())
        if midnight < start or next_midnight > end:
            continue
        first = day.first_traffic
        if first is not None and day.minutes_to_first == (first - midnight) // 60 + 1:
            clock = datetime.fromtimestamp(first, zone)
            first_minutes.append(clock.hour * 60 + clock.minute)
        if day.resumed_minute is not None:
            resumed_minutes.append(day.resumed_minute)

    busiest = None
    if profile["bytes"]:
        date, day = max(days.items(), key=lambda entry: entry[1].bytes)
        busiest = {"date": date.isoformat(), "bytes": day.bytes}
    profile.update(
        observed_days=len(days), active_days=sum(bool(day.bytes) for day in days.values()),
        night_active_days=sum(day.night_traffic for day in days.values()), busiest_day=busiest,
        first_activity_minute=median_or_none(first_minutes), first_activity_days=len(first_minutes),
        resumed_activity_minute=median_or_none(resumed_minutes), resumed_activity_days=len(resumed_minutes),
    )


def add_service_activity(db, profiles, where, filters, zone):
    prepare_destinations(db, where, filters)
    db.execute("CREATE TEMP TABLE service_categories (service TEXT PRIMARY KEY, category TEXT NOT NULL)")
    db.executemany("INSERT INTO service_categories VALUES (?, ?)", (
        (service, category) for category, services in SERVICE_CATEGORIES.items() for service in services
    ))
    rows = db.execute("""
        SELECT minute, peer, category, service, SUM(bytes) AS bytes, SUM(active) AS active
        FROM report_destinations JOIN service_categories USING (service)
        GROUP BY minute, peer, category, service ORDER BY minute, peer, category, service
    """)
    for minute, samples in groupby(rows, key=lambda row: row["minute"]):
        hour = datetime.fromtimestamp(minute, zone).hour
        for (peer, category), services in groupby(samples, key=lambda row: (row["peer"], row["category"])):
            profile = profile_for(profiles, peer)
            totals = profile[category]
            active = used_bytes = 0
            for row in services:
                name = row["service"]
                service = totals["services"].setdefault(name, {"name": name, "bytes": 0})
                service["bytes"] += row["bytes"]
                active += row["active"]
                used_bytes += row["bytes"]
            active = min(active, 60)
            totals["bytes"] += used_bytes
            totals["active"] += active
            if category == "video":
                profile["hours"][hour]["video_bytes"] += used_bytes
                profile["hours"][hour]["video_active"] += active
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
        days = add_activity(db, profiles, where, filters, zone)
        if hosts_enabled:
            add_service_activity(db, profiles, where, filters, zone)
    for profile in profiles.values():
        finish_days(profile, days.get(profile["id"], {}), start, end, zone)
        for category in SERVICE_CATEGORIES:
            totals = profile[category]
            totals["services"] = sorted(totals["services"].values(), key=lambda service: (-service["bytes"], service["name"]))
    return {"start": start, "end": end, "timezone": zone.key, "clients": clients, "insights": list(profiles.values())}
