from collections import defaultdict
from datetime import datetime
from itertools import groupby
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .destination_report import prepare_destinations
from .habit_facts import MIN_SERVICE_BYTES, fact_payload, facts_for
from .routine import (
    BLOCK_SECONDS, TrafficBlock, block_start, night_candidates, overlaps_outage,
    rest_summary, review_windows, sustained_blocks,
)
from .storage import database

NIGHT_END_HOUR = 6
SERVICE_CATEGORIES = {
    "video": ("YouTube", "TikTok", "Netflix", "Twitch", "Disney+", "Prime Video", "VK Video", "Rutube", "Kinopoisk"),
    "messaging": ("WhatsApp", "Telegram", "Signal", "Messenger", "Discord", "Snapchat", "Slack", "Microsoft Teams"),
    "social": ("Instagram", "Facebook", "Threads", "X", "Reddit", "VKontakte", "OK", "Pinterest"),
    "music": ("Spotify", "Apple Music", "SoundCloud", "Yandex Music"),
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
            {"sustained": 0, "samples": 0, "video_bytes": 0}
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
            traffic = sample["bytes"]
            profile["bytes"] += traffic
            profile["observed_minutes"] += 1
            days[peer][local_date] += traffic
            blocks[peer][block_start(minute)].add(traffic)
            for field in ("download", "upload"):
                profile[field] += sample[field]
    return days, blocks


def finish_profile(profile, days, blocks, sustained, zone):
    substantial = set(sustained)
    for timestamp, block in blocks.items():
        hour = datetime.fromtimestamp(timestamp, zone).hour
        profile["hours"][hour]["samples"] += block.samples
        if timestamp in substantial:
            profile["hours"][hour]["sustained"] += block.samples
    hours = profile["hours"]
    rates = [hour["sustained"] / hour["samples"] if hour["samples"] >= 30 else 0 for hour in hours]
    daytime = sorted((hour for hour in range(7, 23) if rates[hour] > rates[hour - 1] and rates[hour] >= rates[hour + 1]),
                     key=lambda hour: (-rates[hour], -hours[hour]["sustained"]))
    profile["day_peaks"] = []
    for hour in daytime:
        if all(abs(hour - peak) >= 3 for peak in profile["day_peaks"]):
            profile["day_peaks"].append(hour)
        if len(profile["day_peaks"]) == 2:
            break
    profile["day_peaks"].sort()
    busiest = None
    if profile["bytes"]:
        date, traffic = max(days.items(), key=lambda entry: entry[1])
        busiest = {"date": date.isoformat(), "bytes": traffic}
    profile.update(
        observed_days=len(days), active_days=sum(bool(traffic) for traffic in days.values()),
        busiest_day=busiest,
    )


def add_service_activity(db, profiles, blocks, where, filters, zone):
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
            block = blocks.get(peer, {}).get(block_start(minute)) if category == "video" else None
            used_bytes = 0
            for row in services:
                name = row["service"]
                service = totals["services"].setdefault(name, {"name": name, "bytes": 0})
                service["bytes"] += row["bytes"]
                used_bytes += row["bytes"]
                if block is not None:
                    block.add_video(name, row["bytes"])
            totals["bytes"] += used_bytes
            if category == "video":
                profile["hours"][hour]["video_bytes"] += used_bytes
                if hour < NIGHT_END_HOUR:
                    profile["night_video_bytes"] += used_bytes


def stream_summary(blocks, start, end):
    services = defaultdict(int)
    for timestamp in range(start, end, BLOCK_SECONDS):
        for name, traffic in (blocks[timestamp].video_services or {}).items():
            services[name] += traffic
    return {"start": start, "end": end, "service": max(services, key=services.get, default="")}


def insights_report(path, start, end, client, zone, hosts_enabled, outages=(), reviewer=None, wake_references=None):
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
            add_service_activity(db, profiles, blocks, where, filters, zone)
    windows = []
    available_by_peer = {}
    wake_references = wake_references or {}
    for profile in profiles.values():
        peer = profile["id"]
        available = {time: block for time, block in blocks.get(peer, {}).items()
                     if not overlaps_outage(time, time + BLOCK_SECONDS, outages)}
        available_by_peer[peer] = available
        sustained = sustained_blocks(available)
        finish_profile(profile, days.get(peer, {}), available, sustained, zone)
        for category in SERVICE_CATEGORIES:
            totals = profile[category]
            totals["services"] = sorted(
                (service for service in totals["services"].values() if service["bytes"] >= MIN_SERVICE_BYTES),
                key=lambda service: (-service["bytes"], service["name"]),
            )
            totals["bytes"] = sum(service["bytes"] for service in totals["services"])
        profile["playback"] = []
        profile["night_streams"] = []
        reference = wake_references.get(peer)
        profile["wake_reference"] = reference is not None
        if reviewer:
            nights = list(review_windows(available, sustained, zone, outages, end, reference))[:7]
            windows.extend((peer, *night) for night in nights)
            profile["night_streams"] = [stream_summary(available, *stream)
                                        for _, _, streams, _ in nights for stream in streams]
        else:
            local = night_candidates(available, sustained, zone, outages, wake_reference=reference)
            profile["rest"] = dict(rest_summary(local, zone), review="local")
    if reviewer:
        windows.sort(key=lambda window: window[1], reverse=True)
        decisions, unavailable = reviewer.nights([window[-1] for window in windows])
        accepted = defaultdict(dict)
        pending = set()
        for (peer, date, pauses, streams, _), decision in zip(windows, decisions):
            if decision is None:
                pending.add(peer)
                if peer in wake_references and pauses:
                    accepted[peer][date] = [pauses[0]]
                continue
            pause, stream = decision
            if pause >= 0:
                accepted[peer][date] = [pauses[pause]]
            elif peer in wake_references and pauses:
                accepted[peer][date] = [pauses[0]]
            if stream >= 0:
                profiles[peer]["playback"].append(stream_summary(available_by_peer[peer], *streams[stream]))
        for peer, profile in profiles.items():
            status = ("unavailable" if unavailable else "pending") if peer in pending else "checked"
            profile["rest"] = dict(rest_summary(dict(sorted(accepted[peer].items())), zone), review=status)

    options = [facts_for(profile, available_by_peer[peer], zone) for peer, profile in profiles.items()]
    decisions = reviewer.facts([fact_payload(facts) for facts in options]) if reviewer else [None] * len(options)
    for profile, facts, chosen in zip(profiles.values(), options, decisions):
        featured = [index for index, fact in enumerate(facts)
                    if fact["kind"] in ("playback", "all_night", "night_span", "before_sleep", "near_sleep")]
        selected = [index for index in chosen or [] if 0 <= index < len(facts)]
        ordered = dict.fromkeys([*featured, *selected, *range(len(facts))])
        profile["facts"] = [facts[index] for index in list(ordered)[:3]]
        profile.pop("night_streams")
    return {"start": start, "end": end, "timezone": zone.key, "clients": clients, "insights": list(profiles.values())}
