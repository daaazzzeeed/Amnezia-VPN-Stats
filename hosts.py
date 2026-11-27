import ipaddress
import re
from collections import defaultdict


class MissingFlowCounters(ValueError):
    pass


def vpn_sources(addresses):
    exact = {}
    subnets = []
    for peer, allowed in addresses.items():
        for value in re.split(r"[,\s]+", allowed):
            if not value or value == "(none)":
                continue
            network = ipaddress.ip_network(value, strict=False)
            if network.prefixlen == network.max_prefixlen:
                exact[network.network_address] = peer
            else:
                subnets.append((network, peer))
    subnets.sort(key=lambda item: item[0].prefixlen, reverse=True)
    return exact, subnets


def source_ranges(exact, subnets):
    families = defaultdict(list)
    for address in exact:
        families[address.version].append(ipaddress.ip_network(address))
    for network, _ in subnets:
        families[network.version].append(network)

    for version, networks in sorted(families.items()):
        first = min(network.network_address for network in networks)
        last = max(network.broadcast_address for network in networks)
        prefix = first.max_prefixlen - (int(first) ^ int(last)).bit_length()
        yield version, ipaddress.ip_network(f"{first}/{prefix}", strict=False)


def flow_fields(text):
    return dict(field.split("=", 1) for field in text.split() if "=" in field)


def parse_flows(output, exact, subnets):
    flows = {}
    uncounted = False
    for line in output.splitlines():
        header, separator, original_text = line.partition(" src=")
        if not separator:
            continue
        original_text, separator, reply_text = original_text.partition(" src=")
        if not separator:
            continue
        original = flow_fields("src=" + original_text)
        header_fields = header.split()
        if "dst" not in original or len(header_fields) < 3:
            continue
        source = ipaddress.ip_address(original["src"])
        peer = exact.get(source)
        if peer is None:
            peer = next((owner for network, owner in subnets if source in network), None)
        if peer is None:
            continue
        reply = flow_fields("src=" + reply_text)
        if "bytes" not in original or "bytes" not in reply:
            uncounted = True
            continue
        host = str(ipaddress.ip_address(original["dst"]))
        flow = (
            header_fields[2], str(source), int(original.get("sport", 0)),
            host, int(original.get("dport", 0)),
        )
        flows[peer, flow, reply.get("id")] = (int(reply["bytes"]), int(original["bytes"]))
    return flows, uncounted


def read_flows(run, executable, addresses):
    exact, subnets = vpn_sources(addresses)
    flows = {}
    uncounted = False
    for version, source in source_ranges(exact, subnets):
        output = run(executable, "-L", "-f", f"ipv{version}", "-s", str(source), "-o", "extended,id")
        snapshot, missing = parse_flows(output, exact, subnets)
        flows.update(snapshot)
        uncounted |= missing
    if uncounted and not flows:
        raise MissingFlowCounters("No conntrack byte counters. Check nf_conntrack_acct.")
    return flows


def traffic_by_host(previous, current, names, now, first_seen=None, interval=15):
    totals = defaultdict(lambda: [0, 0, 0])
    for key, (download, upload) in current.items():
        old_download, old_upload = previous.get(key, (0, 0))
        download -= old_download
        upload -= old_upload
        if download < 0 or upload < 0 or download + upload == 0:
            continue
        peer, flow, connection_id = key
        new_flow = key not in previous
        started = first_seen.get(key, now) if first_seen is not None else now
        hostname, source = names.for_flow(flow, now, connection_id, started, interval) if names is not None else ("", "")
        total = totals[peer, flow[3], hostname, source]
        total[0] += download
        total[1] += upload
        total[2] += new_flow
    return totals
