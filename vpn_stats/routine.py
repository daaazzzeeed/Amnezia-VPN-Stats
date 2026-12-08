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

    def add(self, traffic):
        self.samples += 1
        self.signal += min(traffic, 1_000_000)
        self.substantial_minutes += traffic >= 32_000


def block_start(timestamp):
    return timestamp // BLOCK_SECONDS * BLOCK_SECONDS


def sustained_blocks(blocks):
    levels = sorted(block.signal for block in blocks.values() if block.samples >= MIN_BLOCK_SAMPLES)
    threshold = max(512_000, 4 * levels[len(levels) // 4]) if levels else 512_000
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


def night_candidates(blocks, sustained, zone):
    nights = defaultdict(list)
    for left, right in zip(sustained, sustained[1:]):
        start = left + BLOCK_SECONDS
        duration = right - start
        if not 3 * 3600 <= duration <= 14 * 3600:
            continue
        evening = datetime.fromtimestamp(start, zone)
        morning = datetime.fromtimestamp(right, zone)
        if evening.hour < 6:
            date = evening.date() - timedelta(days=1)
        elif evening.hour >= 18:
            date = evening.date()
        else:
            continue
        if morning.date() != date + timedelta(days=1) or not 4 <= morning.hour < 16:
            continue
        if not well_observed(blocks, start, right):
            continue
        quiet = median(blocks[t].signal for t in range(start, right, BLOCK_SECONDS) if t in blocks)
        active = min(blocks[left].signal, blocks[right].signal)
        if quiet > active / 3:
            continue
        nights[date].append((start, right, quiet / active))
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
    for date, choices in nights.items():
        start, end, _ = choices[0]
        evening = datetime.fromtimestamp(start, zone)
        morning = datetime.fromtimestamp(end, zone)
        starts.append(evening.hour * 60 + evening.minute + (1440 if evening.date() != date else 0))
        ends.append(morning.hour * 60 + morning.minute)
    return {
        "typical_start": round(median(starts)) % 1440 if starts else None,
        "typical_end": round(median(ends)) if ends else None,
        "nights": [night_row(date, choices[0]) for date, choices in nights.items()],
    }


def review_windows(blocks, zone):
    nights = list(night_candidates(blocks, sustained_blocks(blocks), zone).items())[-7:]
    payload = []
    for date, choices in nights:
        start = block_start(local_timestamp(date, 18, zone))
        end = block_start(local_timestamp(date + timedelta(days=1), 16, zone))
        levels = [blocks[t].signal if t in blocks and blocks[t].samples >= MIN_BLOCK_SAMPLES else None
                  for t in range(start, end, BLOCK_SECONDS)]
        high = max((value for value in levels if value is not None), default=1) or 1
        traffic = [None if value is None else round(9 * (value / high) ** 0.5) for value in levels]
        payload.append({
            "traffic": traffic,
            "pauses": [[(left - start) // BLOCK_SECONDS, (right - start) // BLOCK_SECONDS]
                       for left, right, _ in choices],
        })
    return nights, payload
