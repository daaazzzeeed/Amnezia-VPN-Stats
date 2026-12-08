from collections import defaultdict
from datetime import datetime

from .routine import BLOCK_SECONDS

MIN_SERVICE_BYTES = 1_000_000


def video_sample(blocks, start, end):
    services = defaultdict(int)
    bins = 0
    for timestamp in range(start, end, BLOCK_SECONDS):
        block = blocks.get(timestamp)
        if block and block.video >= MIN_SERVICE_BYTES:
            bins += 1
            for service, volume in (block.video_services or {}).items():
                services[service] += volume
    return bins, services


def facts_for(profile, blocks, zone):
    facts = []
    nights = profile["rest"]["nights"]
    playback = profile["playback"]
    if playback:
        event = max(playback, key=lambda span: span["end"] - span["start"])
        duration = event["end"] - event["start"]
        asleep = any(min(event["end"], night["end"]) - max(event["start"], night["start"])
                     >= max(3 * 3600, (night["end"] - night["start"]) * 0.7) for night in nights)
        facts.append({"kind": "all_night" if asleep else "playback", "service": event["service"],
                      "count": len(playback), "duration": duration, "start": event["start"], "end": event["end"]})
    elif profile["night_streams"]:
        longest = max(profile["night_streams"], key=lambda stream: stream["end"] - stream["start"])
        facts.append({"kind": "night_span", "service": longest["service"],
                      "duration": longest["end"] - longest["start"], "start": longest["start"], "end": longest["end"]})

    before = defaultdict(int)
    count = 0
    for night in nights:
        start = night["start"]
        bins, services = video_sample(blocks, start - 75 * 60, start)
        if bins >= 2 and sum(services.values()) >= 8 * MIN_SERVICE_BYTES:
            count += 1
            for name, traffic in services.items():
                before[name] += traffic
    if count:
        facts.append({"kind": "before_sleep", "service": max(before, key=before.get), "count": count})
    elif nights:
        near_bed = defaultdict(int)
        for night in nights:
            start = night["start"]
            bins, services = video_sample(blocks, start - 45 * 60, start + 30 * 60)
            if bins >= 2 and sum(services.values()) >= 8 * MIN_SERVICE_BYTES:
                count += 1
                for name, traffic in services.items():
                    near_bed[name] += traffic
        if count:
            facts.append({"kind": "near_sleep", "service": max(near_bed, key=near_bed.get), "count": count})

    late = defaultdict(lambda: defaultdict(int))
    for timestamp, block in blocks.items():
        clock = datetime.fromtimestamp(timestamp, zone)
        if clock.hour < 6 and block.video >= MIN_SERVICE_BYTES:
            for name, traffic in (block.video_services or {}).items():
                late[clock.date()][name] += traffic
    late_services = defaultdict(int)
    late_days = 0
    for totals in late.values():
        if sum(totals.values()) >= 10 * MIN_SERVICE_BYTES:
            late_days += 1
            for name, traffic in totals.items():
                late_services[name] += traffic
    if late_days:
        facts.append({"kind": "late_video", "service": max(late_services, key=late_services.get), "count": late_days})

    if profile["day_peaks"]:
        facts.append({"kind": "peaks", "hours": profile["day_peaks"]})
    category = max(("video", "social", "music"), key=lambda key: profile[key]["bytes"])
    if profile[category]["services"]:
        service = profile[category]["services"][0]
        facts.append({"kind": "content", "category": category, "service": service["name"]})
    if profile["messaging"]["services"]:
        facts.append({"kind": "messenger", "service": profile["messaging"]["services"][0]["name"]})
    if profile["busiest_day"]:
        facts.append({"kind": "record_day", **profile["busiest_day"]})
    if profile["observed_days"]:
        facts.append({"kind": "observed_days", "count": profile["active_days"], "total": profile["observed_days"]})
    return facts


def fact_payload(facts):
    return {"facts": [{key: value for key, value in fact.items()
                       if key in ("kind", "count", "total", "hours", "category", "duration")} for fact in facts]}
