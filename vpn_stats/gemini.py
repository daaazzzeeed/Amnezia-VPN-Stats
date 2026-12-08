import json
import logging
import os
import re
import time
from hashlib import sha256
from threading import Lock
from urllib.request import Request, urlopen

from .storage import database

BATCH_SIZE = 36
NIGHT_INSTRUCTION = (
    "Choose rough overnight VPN patterns, not literal sleep or attention. The server already checked proposed "
    "pauses for recording coverage, known outages and a real decrease with traffic on both sides. Use the "
    "precomputed metrics first: quiet_percent is median residual load as a share of the weaker edge (lower is "
    "quieter), and video_minutes counts probable streaming within the gap. A 3-14 hour quiet pause is normally "
    "usable. wake_reference means the user gave their wake-up window: if a pause is supplied, use the best one "
    "as estimate. A stream was prefiltered for steady rate and repeated measured video; select it as possible "
    "background playback if the pattern fits, even with partial labeling. A pause can overlap it. "
    "Offset from/to gives the interval in 15-minute bins since early evening. Prefer the earlier plausible pause "
    "if the difference is explained by video_minutes. Reject only clearly unsupported candidates. "
    "Copy each input id to its result in choices. Return zero-based pause and stream indexes or -1. "
    "Never invent times, diagnoses or certainty."
)
FACT_INSTRUCTION = (
    "Select the most informative facts from the supplied measured candidates for each anonymous profile. "
    "Return the input id and up to three distinct zero-based indexes as first, second, third; use -1 for spare positions. "
    "Prioritize distinctive patterns and repeated evidence. playback and all_night indicate possible background "
    "video already assessed in a separate review. before_sleep uses video bins preceding accepted bedtime; "
    "late_video counts dates with meaningful video after midnight. Do not select multiple video facts unless "
    "their timing differs usefully. Prefer specific daytime peaks, content preferences or messaging over a basic "
    "total. Only choose supplied facts."
)


def configured_model():
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
    if os.environ.get("GEMINI_API_KEY") and re.fullmatch(r"gemini-[a-zA-Z0-9._-]{1,60}", model):
        return model
    return ""


def choose(model, payload, instruction, fields):
    keys = ["id", *fields]
    options = {
        "maxOutputTokens": 4096,
        "responseMimeType": "application/json",
        "responseSchema": {"type": "OBJECT", "properties": {"choices": {
            "type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                key: {"type": "INTEGER"} for key in keys
            }, "required": keys},
        }}, "required": ["choices"]},
    }
    if model.startswith("gemini-3"):
        options["thinkingConfig"] = {"thinkingLevel": "MINIMAL" if model.startswith("gemini-3.6") else "LOW"}
    inputs = [dict(window, id=index) for index, window in enumerate(payload)]
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": instruction}]},
        "contents": [{"parts": [{"text": json.dumps(inputs, separators=(",", ":"))}]}],
        "generationConfig": options,
    }).encode()
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body, headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]},
    )
    with urlopen(request, timeout=14) as response:
        candidate = json.load(response)["candidates"][0]
    if candidate.get("finishReason") == "MAX_TOKENS":
        raise ValueError("Gemini reached its output limit")
    parts = candidate["content"]["parts"]
    decisions = json.loads("".join(part.get("text", "") for part in parts if not part.get("thought")))["choices"]
    if not isinstance(decisions, list):
        raise ValueError("Invalid Gemini review format")
    result = [None] * len(payload)
    for decision in decisions:
        if not isinstance(decision, dict):
            continue
        index = decision.get("id")
        if type(index) is not int or not 0 <= index < len(payload):
            continue
        values = []
        for field, list_name in fields.items():
            value = decision.get(field)
            values.append(value if type(value) is int and 0 <= value < len(payload[index][list_name]) else -1)
        result[index] = values
    if not any(result):
        raise ValueError("No valid Gemini review ids")
    return result


class InsightReviewer:
    def __init__(self, path, model):
        self.path = path
        self.model = model
        self.lock = Lock()
        self.retry_after = 0

    def cache_key(self, payload, kind):
        data = json.dumps([3, kind, self.model, payload], separators=(",", ":"), sort_keys=True)
        return sha256(data.encode()).hexdigest()

    def cached(self, keys):
        decisions = {}
        with database(self.path) as db:
            for offset in range(0, len(keys), 200):
                chunk = keys[offset:offset + 200]
                placeholders = ",".join("?" for _ in chunk)
                for key, choices in db.execute(
                    f"SELECT key, choices FROM insight_reviews WHERE key IN ({placeholders})", chunk
                ):
                    decisions[key] = json.loads(choices)
        return decisions

    def nights(self, payloads):
        return self.review(payloads, "night", NIGHT_INSTRUCTION, {"pause": "pauses", "stream": "streams"})

    def facts(self, payloads):
        return self.review(payloads, "facts", FACT_INSTRUCTION, {"first": "facts", "second": "facts", "third": "facts"})[0]

    def review(self, payloads, kind, instruction, fields):
        keys = [self.cache_key(payload, kind) for payload in payloads]
        decisions = self.cached(keys)
        unavailable = time.monotonic() < self.retry_after
        if len(decisions) < len(set(keys)) and not unavailable and self.lock.acquire(blocking=False):
            try:
                decisions = self.cached(keys)
                missing = {key: payload for key, payload in zip(keys, payloads) if key not in decisions}
                batch = list(missing)[:BATCH_SIZE]
                if batch and time.monotonic() >= self.retry_after:
                    result = choose(self.model, [missing[key] for key in batch], instruction, fields)
                    checked = [(key, decision) for key, decision in zip(batch, result) if decision is not None]
                    with database(self.path) as db:
                        db.executemany("INSERT OR REPLACE INTO insight_reviews VALUES (?, ?, ?)",
                                       ((key, json.dumps(decision), int(time.time())) for key, decision in checked))
                    decisions.update(checked)
            except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
                logging.warning("Gemini %s review failed (%s)", kind, type(error).__name__)
                self.retry_after = time.monotonic() + 60
                unavailable = True
            finally:
                self.lock.release()
        return [decisions.get(key) for key in keys], unavailable
