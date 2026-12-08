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


def configured_model():
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
    if os.environ.get("GEMINI_API_KEY") and re.fullmatch(r"gemini-[a-zA-Z0-9._-]{1,60}", model):
        return model
    return ""


def choose_nights(model, payload):
    instruction = (
        "Review anonymous overnight VPN patterns. Each character in the aligned traffic and video strings "
        "is a 15-minute bin. Digits 0-9 give relative volume and video share respectively. A dot means missing. "
        "Pauses and streams are candidate bin index pairs [start,end). Pick one pause only if it looks like "
        "a plausible overnight break between sustained independent traffic. Reject ambiguous long gaps or "
        "a possible connectivity issue. Video-dominated stretches can coexist with a break when the rest of "
        "the traffic stays low. Pick a stream only if the pattern plausibly resembles background playback: "
        "long, mostly video and little other traffic. Copy each input id to its result in choices. "
        "Return zero-based pause and stream indexes or -1 for each unsupported claim, including when its array is empty. "
        "Never invent times, diagnoses or certainty."
    )
    options = {
        "maxOutputTokens": 4096,
        "responseMimeType": "application/json",
        "responseSchema": {"type": "OBJECT", "properties": {"choices": {
            "type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "id": {"type": "INTEGER"}, "pause": {"type": "INTEGER"}, "stream": {"type": "INTEGER"},
            }, "required": ["id", "pause", "stream"]},
        }}, "required": ["choices"]},
    }
    if model.startswith("gemini-3"):
        options["thinkingConfig"] = {"thinkingLevel": "LOW"}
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
    with urlopen(request, timeout=19) as response:
        candidate = json.load(response)["candidates"][0]
    if candidate.get("finishReason") == "MAX_TOKENS":
        raise ValueError("Gemini reached its output limit")
    parts = candidate["content"]["parts"]
    decisions = json.loads("".join(part.get("text", "") for part in parts if not part.get("thought")))["choices"]
    if not isinstance(decisions, list):
        raise ValueError("Invalid Gemini review format")
    result = [None] * len(payload)
    for decision in decisions:
        index = decision.get("id")
        if type(index) is not int or not 0 <= index < len(payload):
            continue
        pause, stream = decision.get("pause"), decision.get("stream")
        window = payload[index]
        result[index] = (
            pause if type(pause) is int and 0 <= pause < len(window["pauses"]) else -1,
            stream if type(stream) is int and 0 <= stream < len(window["streams"]) else -1,
        )
    if not any(result):
        raise ValueError("No valid Gemini review ids")
    return result


class NightReviewer:
    def __init__(self, path, model):
        self.path = path
        self.model = model
        self.lock = Lock()
        self.retry_after = 0

    def cache_key(self, payload):
        data = json.dumps([1, self.model, payload], separators=(",", ":"), sort_keys=True)
        return sha256(data.encode()).hexdigest()

    def cached(self, keys):
        decisions = {}
        with database(self.path) as db:
            for offset in range(0, len(keys), 200):
                chunk = keys[offset:offset + 200]
                placeholders = ",".join("?" for _ in chunk)
                for key, pause, stream in db.execute(
                    f"SELECT key, pause, stream FROM night_reviews WHERE key IN ({placeholders})", chunk
                ):
                    decisions[key] = (pause, stream)
        return decisions

    def review(self, payloads):
        keys = [self.cache_key(payload) for payload in payloads]
        decisions = self.cached(keys)
        unavailable = time.monotonic() < self.retry_after
        if len(decisions) < len(set(keys)) and not unavailable and self.lock.acquire(blocking=False):
            try:
                decisions = self.cached(keys)
                missing = {key: payload for key, payload in zip(keys, payloads) if key not in decisions}
                batch = list(missing)[:BATCH_SIZE]
                if batch and time.monotonic() >= self.retry_after:
                    result = choose_nights(self.model, [missing[key] for key in batch])
                    checked = [(key, decision) for key, decision in zip(batch, result) if decision is not None]
                    with database(self.path) as db:
                        db.executemany("INSERT OR REPLACE INTO night_reviews VALUES (?, ?, ?, ?)",
                                       ((key, *decision, int(time.time())) for key, decision in checked))
                    decisions.update(checked)
            except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
                logging.warning("Gemini night review failed (%s)", type(error).__name__)
                self.retry_after = time.monotonic() + 60
                unavailable = True
            finally:
                self.lock.release()
        return [decisions.get(key) for key in keys], unavailable
