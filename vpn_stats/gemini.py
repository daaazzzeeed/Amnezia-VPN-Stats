import json
import os
import re
from urllib.request import Request, urlopen

from .routine import TrafficBlock, block_start, rest_summary, review_windows
from .storage import database


def configured_model():
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
    if os.environ.get("GEMINI_API_KEY") and re.fullmatch(r"gemini-[a-zA-Z0-9._-]{1,60}", model):
        return model
    return ""


def choose_pauses(model, payload):
    instruction = (
        "Review candidate intervals of low VPN traffic. Each night has 15-minute bins from local evening "
        "to the following afternoon, with relative intensity 0-9 and null for missing samples. "
        "Each pause is a pair of bin indexes [start, end), between locally detected sustained traffic. "
        "Choose a candidate only if the series shows a long drop relative to both sides, allowing small "
        "isolated background spikes. Prefer consistent patterns across nights when supported. "
        "Return one 0-based candidate index per night, or -1 if ambiguous or if there is not enough evidence. "
        "These are network pauses. Never infer actual sleep or invent a candidate."
    )
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": instruction}]},
        "contents": [{"parts": [{"text": json.dumps(payload, separators=(",", ":"))}]}],
        "generationConfig": {
            "maxOutputTokens": 1536,
            "responseMimeType": "application/json",
            "responseSchema": {"type": "OBJECT", "properties": {
                "choices": {"type": "ARRAY", "items": {"type": "INTEGER", "minimum": -1, "maximum": 2}},
            }, "required": ["choices"]},
        },
    }).encode()
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body, headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]},
    )
    with urlopen(request, timeout=16) as response:
        parts = json.load(response)["candidates"][0]["content"]["parts"]
    choices = json.loads("".join(part.get("text", "") for part in parts if not part.get("thought")))["choices"]
    if not isinstance(choices, list) or len(choices) != len(payload) or any(
        type(index) is not int or not -1 <= index < len(night["pauses"]) for index, night in zip(choices, payload)
    ):
        raise ValueError("Invalid Gemini choices")
    return choices


def review_rest(path, start, end, client, zone, model):
    blocks = {}
    with database(path) as db:
        for minute, traffic in db.execute("""
            SELECT minute, download + upload FROM minutes WHERE peer = ? AND minute >= ? AND minute < ?
        """, (client, start, end)):
            timestamp = block_start(minute)
            if timestamp not in blocks:
                blocks[timestamp] = TrafficBlock()
            blocks[timestamp].add(traffic)
    nights, payload = review_windows(blocks, zone)
    choices = choose_pauses(model, payload) if payload else []
    accepted = {date: [options[index]] for (date, options), index in zip(nights, choices) if index >= 0}
    return dict(rest_summary(accepted, zone), reviewed=len(payload))
