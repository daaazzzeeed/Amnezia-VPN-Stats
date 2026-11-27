import ipaddress
import re
import subprocess
from collections import defaultdict


def vpn_sources(addresses):
    exact = {}
    subnets = []
    for peer, allowed in addresses.items():
        for value in re.split(r"[,\s]+", allowed):
            if not value or value == "(none)":
                continue
            network = ipaddress.ip_network(value, strict=False)
            if network.prefixlen == network.max_prefixlen:
                exact[str(network.network_address)] = peer
            else:
                subnets.append((network, peer))
    subnets.sort(key=lambda item: item[0].prefixlen, reverse=True)
    return exact, subnets


def parse_flows(output, exact, subnets):
    flows = {}
    uncounted = False
    for line in output.splitlines():
        original_start = line.find(" src=")
        if original_start < 0:
            continue
        reply_start = line.find(" src=", original_start + 1)
        if reply_start < 0:
            continue
        original = dict(field.split("=", 1) for field in line[original_start:reply_start].split()
                        if "=" in field)
        src = str(ipaddress.ip_address(original["src"]))
        peer = exact.get(src)
        if peer is None and subnets:
            ip = ipaddress.ip_address(src)
            peer = next((owner for network, owner in subnets if ip in network), None)
        if peer is None:
            continue
        reply = dict(field.split("=", 1) for field in line[reply_start:].split() if "=" in field)
        if "bytes" not in original or "bytes" not in reply:
            uncounted = True
            continue
        host = str(ipaddress.ip_address(original["dst"]))
        protocol = line[:original_start].split()[2]  # extended output: family, family ID, protocol
        # conntrack ID separates flows that reused the same tuple between snapshots.
        identity = (protocol, src, original.get("sport"), original.get("dport"), reply.get("id"))
        flows[peer, host, identity] = int(original["bytes"]) + int(reply["bytes"])
    return flows, uncounted


def read_flows(args, addresses):
    exact, subnets = vpn_sources(addresses)
    families = defaultdict(list)
    networks = [ipaddress.ip_network(address) for address in exact]
    networks.extend(network for network, _ in subnets)
    for network in networks:
        families[network.version].append(network)
    flows = {}
    uncounted = False
    for version, family in sorted(families.items()):
        first = min(network.network_address for network in family)
        last = max(network.broadcast_address for network in family)
        prefix = first.max_prefixlen - (int(first) ^ int(last)).bit_length()
        source = ipaddress.ip_network(f"{first}/{prefix}", strict=False)
        command = [args.conntrack_bin, "-L", "-f", f"ipv{version}", "-s", str(source), "-o", "extended,id"]
        if args.container:
            command = ["docker", "exec", args.container, *command]
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=5)
        snapshot, missing_counters = parse_flows(result.stdout, exact, subnets)
        flows.update(snapshot)
        uncounted |= missing_counters
    if uncounted and not flows:
        raise ValueError("В потоках conntrack нет счётчиков байтов. Проверьте nf_conntrack_acct.")
    return flows


def traffic_by_host(previous, current):
    totals = defaultdict(int)
    for (peer, host, identity), total in current.items():
        delta = total - previous.get((peer, host, identity), 0)
        if delta > 0:
            totals[peer, host] += delta
    return totals
