import threading
from collections import OrderedDict
from typing import NamedTuple

from .services import domain_matches, service_name

FLOW_NAME_TTL = 900
NAME_LIMIT = 8192
ENCRYPTED_NAME_HOSTS = ("cloudflare-ech.com", "ech.cloudflare.com", "ech-akamai.com")


class NameObservation(NamedTuple):
    hostname: str
    source: str
    timestamp: int


def remember_recent(cache, key, value, limit):
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > limit:
        cache.popitem(last=False)


class ObservedNames:
    def __init__(self):
        self.lock = threading.Lock()
        self.flows = OrderedDict()
        self.bound_flows = OrderedDict()
        self.addresses = OrderedDict()
        self.totals = {"dns": 0, "tls": 0, "quic": 0, "http": 0, "protocol": 0, "hidden": 0}
        self.status = {"state": "waiting", "packets": 0, "last_packet": 0}

    def capture_status(self, **status):
        with self.lock:
            self.status.update(status)

    def snapshot(self):
        with self.lock:
            return dict(self.status, **self.totals)

    def clear_flow(self, key):
        with self.lock:
            self.flows.pop(key, None)

    def clear_namespace(self):
        with self.lock:
            self.flows.clear()
            self.bound_flows.clear()
            self.addresses.clear()

    def save_flow(self, key, hostname, source, now):
        if not hostname:
            return
        with self.lock:
            if any(domain_matches(hostname, domain) for domain in ENCRYPTED_NAME_HOSTS):
                self.totals["hidden"] += 1
                return
            self.totals[source] += 1
            remember_recent(self.flows, key, NameObservation(hostname, source, now), NAME_LIMIT)

    def save_dns(self, client, responses, now):
        if not responses:
            return
        with self.lock:
            self.totals["dns"] += 1
            for address, hostname, ttl in responses:
                key = (client, address)
                names = self.addresses.get(key, OrderedDict())
                expiry = now + min(ttl, 7200)
                remember_recent(names, hostname, (now, expiry), 8)
                remember_recent(self.addresses, key, names, NAME_LIMIT)

    def for_flow(self, key, now, connection_id, first_seen, interval):
        with self.lock:
            bound_key = (key, connection_id, first_seen)
            bound = self.bound_flows.get(bound_key, ("", ""))
            observed = self.flows.get(key)
            if observed and max(first_seen - interval, now - FLOW_NAME_TTL) <= observed.timestamp:
                bound = observed.hostname, observed.source
            if now - first_seen <= 2 * interval:
                names = self.addresses.get((key.client, key.host), {})
                candidates = [
                    name for name, (seen, expires) in names.items()
                    if seen <= first_seen + interval and expires >= first_seen - interval
                ]
                groups = {service_name(name) or name for name in candidates}
                if bound[1] in ("", "dns"):
                    if len(groups) == 1:
                        bound = (candidates[-1], "dns")
                    elif len(groups) > 1:
                        bound = ("", "")
                        self.bound_flows.pop(bound_key, None)
            if bound[1]:
                remember_recent(self.bound_flows, bound_key, bound, NAME_LIMIT)
            return bound
