import json
from functools import lru_cache
from ipaddress import ip_address, ip_network
from pathlib import Path

DATA = Path(__file__).with_name("data")
DOMAIN_RULES = json.loads((DATA / "domains.json").read_text(encoding="utf-8"))
DOMAIN_SERVICES = {
    domain: service
    for service, domains in DOMAIN_RULES["services"].items()
    for domain in domains
}
META_RULES = DOMAIN_RULES["meta"]
META_DOMAINS = set(META_RULES["shared_domains"])
META_EDGE_PREFIXES = tuple(META_RULES["shared_prefixes"])
SERVICE_NETWORKS = {
    service: tuple(map(ip_network, ranges))
    for service, ranges in json.loads((DATA / "networks.json").read_text(encoding="utf-8")).items()
}
SHARED_SERVICES = {
    provider: frozenset(applications)
    for provider, applications in DOMAIN_RULES["infrastructure"].items()
}


def domain_matches(hostname, domain):
    return hostname == domain or hostname.endswith("." + domain)


@lru_cache(maxsize=4096)
def service_name(hostname):
    hostname = hostname.rstrip(".").lower()
    labels = hostname.split(".")
    if ".".join(labels[-2:]) in META_DOMAINS:
        for service, prefixes in META_RULES["service_prefixes"].items():
            if any(
                label == prefix or label.startswith(prefix + "-")
                for label in labels[:-2] for prefix in prefixes
            ):
                return service
        if labels[0].startswith(META_EDGE_PREFIXES):
            return "Meta infrastructure"
    suffix = hostname
    while suffix:
        if suffix in DOMAIN_SERVICES:
            return DOMAIN_SERVICES[suffix]
        if suffix in META_DOMAINS:
            return "Meta infrastructure"
        suffix = suffix.partition(".")[2]
    return ""


def can_refine_ptr(hostname, service):
    return service in SHARED_SERVICES.get(service_name(hostname), ())


@lru_cache(maxsize=8192)
def network_name(host):
    try:
        address = ip_address(host)
    except ValueError:
        return ""
    for service, networks in SERVICE_NETWORKS.items():
        if any(address in network for network in networks):
            return service
    return ""
