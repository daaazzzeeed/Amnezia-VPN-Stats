from ipaddress import ip_address, ip_network
from functools import lru_cache

TELEGRAM_NETWORKS = tuple(map(ip_network, (
    "91.108.56.0/22", "91.108.4.0/22", "91.108.8.0/22", "91.108.16.0/22",
    "91.108.12.0/22", "149.154.160.0/20", "91.105.192.0/23", "91.108.20.0/22",
    "185.76.151.0/24", "2001:b28:f23d::/48", "2001:b28:f23f::/48",
    "2001:67c:4e8::/48", "2001:b28:f23c::/48", "2a0a:f280::/32",
)))


@lru_cache(maxsize=8192)
def network_name(host):
    try:
        address = ip_address(host)
    except ValueError:
        return ""
    if any(address in network for network in TELEGRAM_NETWORKS):
        return "Telegram"
    return ""
