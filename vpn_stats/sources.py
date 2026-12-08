import ipaddress
import json
import os
import subprocess
import time
from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from typing import NamedTuple


def vpn_output(container, *command):
    if container:
        command = ("docker", "exec", container, *command)
    result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=5)
    return result.stdout


def container_namespace(container):
    pid = vpn_output(None, "docker", "inspect", "--format", "{{.State.Pid}}", container).strip()
    if int(pid) <= 0:
        raise ValueError("The AWG container is stopped.")
    return f"/proc/{pid}/ns/net"


class ContainerNetwork:
    def __init__(self, container):
        self.container = container
        self.accounting_namespace = None

    def runner(self):
        namespace_path = container_namespace(self.container)
        namespace = os.stat(namespace_path).st_ino
        run = partial(vpn_output, None, "nsenter", f"--net={namespace_path}", "--")
        if namespace != self.accounting_namespace:
            run("sysctl", "-q", "-w", "net.netfilter.nf_conntrack_acct=1")
            self.accounting_namespace = namespace
        return run


@dataclass(frozen=True)
class Peer:
    name: str
    address: str
    handshake: int
    received: int
    sent: int


def client_names(run, path):
    entries = json.loads(run("cat", path))
    if not isinstance(entries, list):
        raise ValueError("The Amnezia clients table must contain a JSON list.")
    names = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key = entry.get("clientId")
        info = entry.get("userData")
        name = info.get("clientName") if isinstance(info, dict) else None
        if isinstance(key, str) and isinstance(name, str) and name.strip():
            names[key] = name.strip()
    return names


def allowed_addresses(value):
    return [address for address in value.replace(",", " ").split() if address != "(none)"]


def awg_snapshot(run, args, labels, names):
    def read(field):
        output = run(args.awg_bin, "show", args.interface, field)
        return dict(line.split("\t", 1) for line in output.splitlines() if line)

    transfers = read("transfer")
    addresses = read("allowed-ips")
    handshakes = read("latest-handshakes")
    peers = {}
    for key, transfer in transfers.items():
        received, sent = map(int, transfer.split())
        address = addresses.get(key, "").replace("(none)", "")
        allowed = allowed_addresses(address)
        first_ip = allowed[0].split("/", 1)[0] if allowed else ""
        name = (
            labels.get(key) or labels.get(first_ip) or names.get(key)
            or first_ip or f"Клиент {key[:8]}"
        )
        peers[key] = Peer(name, address, int(handshakes.get(key, 0)), received, sent)
    return int(time.time()), peers


class Flow(NamedTuple):
    protocol: str
    client: str
    client_port: int
    host: str
    port: int


class MissingFlowCounters(ValueError):
    pass


def vpn_sources(addresses):
    exact = {}
    subnets = []
    for peer, allowed in addresses.items():
        for value in allowed_addresses(allowed):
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
        parts = line.split(" src=", 2)
        if len(parts) != 3:
            continue
        header, original_text, reply_text = parts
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
        flow = Flow(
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


def traffic_by_host(previous, current, names, now, first_seen, interval):
    totals = defaultdict(lambda: [0, 0, 0])
    for key, (download, upload) in current.items():
        old_download, old_upload = previous.get(key, (0, 0))
        download -= old_download
        upload -= old_upload
        if download < 0 or upload < 0 or download + upload == 0:
            continue
        peer, flow, connection_id = key
        new_flow = key not in previous
        hostname, source = "", ""
        if names is not None:
            hostname, source = names.for_flow(flow, now, connection_id, first_seen[key], interval)
        total = totals[peer, flow.host, hostname, source]
        total[0] += download
        total[1] += upload
        total[2] += new_flow
    return totals
