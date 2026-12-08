from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from statistics import median

BLOCK_MINUTES = 15
BLOCK_SECONDS = BLOCK_MINUTES * 60
MIN_BLOCK_SAMPLES = 12


@dataclass
class TrafficBlock:
    samples: int = 0
    signal: int = 0
    substantial_minutes: int = 0
    bytes: int = 0
    video: int = 0
    video_services: dict | None = None

    def add(self, traffic):
        self.samples += 1
        self.bytes += traffic
        self.signal += min(traffic, 1_000_000)
        self.substantial_minutes += traffic >= 32_000

    def add_video(self, service, traffic):
        self.video += traffic
        if self.video_services is None:
            self.video_services = {}
        self.video_services[service] = self.video_services.get(service, 0) + traffic


def block_start(timestamp):
    return timestamp // BLOCK_SECONDS * BLOCK_SECONDS


def sustained_blocks(blocks):
    levels = sorted(block.signal for block in blocks.values() if block.samples >= MIN_BLOCK_SAMPLES)
    threshold = max(512_000, 4 * levels[len(levels) // 6]) if levels else 512_000
    strong = {
        timestamp for timestamp, block in blocks.items()
        if block.samples >= MIN_BLOCK_SAMPLES and block.signal >= threshold and block.substantial_minutes >= 3
    }
    return sorted(timestamp for timestamp in strong if any(
        timestamp + offset * BLOCK_SECONDS in strong for offset in (-2, -1, 1, 2)
    ))


def local_timestamp(day, hour, zone):
    return int(datetime.combine(day, time(hour), zone).timestamp())


def well_observed(blocks, start, end):
    samples = [blocks[timestamp].samples if timestamp in blocks else 0
               for timestamp in range(start, end, BLOCK_SECONDS)]
    return sum(samples) >= 0.9 * len(samples) * BLOCK_MINUTES and not any(
        left < MIN_BLOCK_SAMPLES and right < MIN_BLOCK_SAMPLES for left, right in zip(samples, samples[1:])
    )


def overlaps_outage(start, end, outages):
    return any(start < right and end > left for left, right in outages)


def wake_matches(timestamp, reference):
    if reference is None:
        return True
    start, end, zone = reference
    clock = datetime.fromtimestamp(timestamp, zone)
    return start <= clock.hour * 60 + clock.minute < end


def night_candidates(blocks, sustained, zone, outages=(), video_only=frozenset(), wake_reference=None):
    nights = defaultdict(list)
    for left, first in zip(sustained, sustained[1:]):
        start = left + BLOCK_SECONDS
        duration = first - start
        if not 3 * 3600 <= duration <= 14 * 3600:
            continue
        evening = datetime.fromtimestamp(start, zone)
        if evening.hour < 6:
            date = evening.date() - timedelta(days=1)
        elif evening.hour >= 18:
            date = evening.date()
        else:
            continue
        rights = [first]
        if wake_reference is not None:
            wake_limit = min(start + 14 * 3600, first + 3 * 3600)
            rights = sustained[bisect_left(sustained, first):bisect_left(sustained, wake_limit + 1)]
        for right in rights:
            morning = datetime.fromtimestamp(right, zone)
            if morning.date() != date + timedelta(days=1) or not 4 <= morning.hour < 16:
                continue
            if not wake_matches(right, wake_reference):
                continue
            if overlaps_outage(left, right + BLOCK_SECONDS, outages) or not well_observed(blocks, start, right):
                continue
            quiet = median(0 if t in video_only else blocks[t].signal
                           for t in range(start, right, BLOCK_SECONDS) if t in blocks)
            active = min(blocks[left].signal, blocks[right].signal)
            if quiet > active / 3:
                continue
            nights[date].append((start, right, quiet / active))
            if wake_reference is not None:
                break
    return {
        date: sorted(choices, key=lambda gap: (gap[2], gap[0] - gap[1]))[:3]
        for date, choices in sorted(nights.items())
    }


def night_row(date, choice):
    start, end, _ = choice
    return {"date": date.isoformat(), "start": start, "end": end}


def rest_summary(nights, zone):
    starts = []
    ends = []
    weekdays, weekends = [], []
    for date, choices in nights.items():
        start, end, _ = choices[0]
        evening = datetime.fromtimestamp(start, zone)
        morning = datetime.fromtimestamp(end, zone)
        starts.append(evening.hour * 60 + evening.minute + (1440 if evening.date() != date else 0))
        wake = morning.hour * 60 + morning.minute
        ends.append(wake)
        (weekends if morning.weekday() >= 5 else weekdays).append(wake)
    shift = round(median(weekends) - median(weekdays)) if len(weekends) >= 2 and len(weekdays) >= 2 else 0
    return {
        "typical_start": round(median(starts)) % 1440 if starts else None,
        "typical_end": round(median(ends)) if ends else None,
        "typical_duration": round(median(choices[0][1] - choices[0][0] for choices in nights.values())) if nights else None,
        "weekend_shift": shift if abs(shift) >= 60 else 0,
        "nights": [night_row(date, choices[0]) for date, choices in nights.items()],
    }


def video_runs(blocks, zone, outages):
    runs = defaultdict(list)
    for timestamp, block in sorted(blocks.items()):
        if (block.samples < MIN_BLOCK_SAMPLES or block.bytes < 2_000_000
                or overlaps_outage(timestamp, timestamp + BLOCK_SECONDS, outages)):
            continue
        clock = datetime.fromtimestamp(timestamp, zone)
        if 6 <= clock.hour < 22:
            continue
        date = clock.date() - timedelta(days=clock.hour < 6)
        segments = runs[date]
        previous_end = segments[-1][1] if segments else None
        gap = blocks.get(previous_end)
        previous = blocks.get(previous_end - BLOCK_SECONDS) if previous_end is not None else None
        similar_rate = previous and 0.55 * previous.bytes <= block.bytes <= 1.8 * previous.bytes
        buffer_gap = (gap is not None and previous_end + BLOCK_SECONDS == timestamp
                      and gap.samples >= MIN_BLOCK_SAMPLES and gap.signal < 512_000)
        both_video = previous and previous.video * 10 >= previous.bytes * 4 and block.video * 10 >= block.bytes * 4
        if (previous_end == timestamp or buffer_gap) and (similar_rate or both_video):
            segments[-1] = segments[-1][0], timestamp + BLOCK_SECONDS
        else:
            segments.append((timestamp, timestamp + BLOCK_SECONDS))
    result = {}
    for date, segments in runs.items():
        long_runs = []
        for start, end in segments:
            samples = [blocks[t] for t in range(start, end, BLOCK_SECONDS)]
            video = sum(block.video for block in samples)
            anchors = sum(block.video >= 2_000_000 and block.video * 10 >= block.bytes * 4 for block in samples)
            if end - start >= 45 * 60 and anchors >= 2 and video >= 10_000_000 and video * 5 >= sum(
                block.bytes for block in samples
            ):
                tail = blocks.get(end)
                if (tail and tail.samples >= MIN_BLOCK_SAMPLES and tail.bytes <= samples[-1].bytes * 0.6
                        and not overlaps_outage(end, end + BLOCK_SECONDS, outages)):
                    end += BLOCK_SECONDS
                long_runs.append((start, end))
        if long_runs:
            result[date] = sorted(long_runs, key=lambda run: run[0] - run[1])[:2]
    return result


def review_windows(blocks, sustained, zone, outages, end, wake_reference=None):
    playback = video_runs(blocks, zone, outages)
    video_only = {timestamp for runs in playback.values() for start, stop in runs
                  for timestamp in range(start, stop, BLOCK_SECONDS)}
    nights = night_candidates(blocks, sustained, zone, outages, wake_reference=wake_reference)
    if video_only:
        other = [timestamp for timestamp in sustained if timestamp not in video_only]
        for date, adjusted in night_candidates(blocks, other, zone, outages, video_only, wake_reference).items():
            options = nights.setdefault(date, [])
            seen = {(start, stop) for start, stop, _ in options}
            nights[date] = [choice for choice in adjusted if choice[:2] not in seen] + options
            nights[date] = nights[date][:4]

    for date in sorted(nights.keys() | playback.keys(), reverse=True):
        pauses, runs = nights.get(date, []), playback.get(date, [])
        start = block_start(local_timestamp(date, 18, zone))
        stop = max(right for _, right, *_ in [*pauses, *runs]) + 2 * BLOCK_SECONDS
        if stop > end or overlaps_outage(start, stop, outages):
            continue
        payload = {"wake_reference": wake_reference is not None,
                   "pauses": [{"from": (left - start) // BLOCK_SECONDS, "to": (right - start) // BLOCK_SECONDS,
                               "minutes": (right - left) // 60, "quiet_percent": round(contrast * 100),
                               "video_minutes": sum(t in video_only for t in range(left, right, BLOCK_SECONDS)) * 15}
                              for left, right, contrast in pauses],
                   "streams": [{"from": (left - start) // BLOCK_SECONDS, "to": (right - start) // BLOCK_SECONDS,
                                "minutes": (right - left) // 60,
                                "known_video_bins": sum(blocks[t].video >= 2_000_000 for t in range(left, right, BLOCK_SECONDS))}
                               for left, right in runs]}
        yield date, pauses, runs, payload
