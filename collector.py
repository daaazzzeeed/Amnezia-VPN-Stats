import json
import logging
import os
import re
import sqlite3
import subprocess
import time
from dataclasses import dataclass
from functools import partial

from hosts import MissingFlowCounters, read_flows, traffic_by_host
from storage import database, delete_old_history, save_host_traffic, save_peers, save_traffic

POLL_ERRORS = (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError)


@dataclass
class Peer:
    name: str
    address: str
    handshake: int
    received: int
    sent: int


@dataclass
class Snapshot:
    timestamp: int
    values: dict
    first_seen: dict | None = None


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
        first_ip = re.split(r"[,/\s]", address, maxsplit=1)[0]
        name = labels.get(key) or labels.get(first_ip) or names.get(key) or first_ip or f"Клиент {key[:8]}"
        peers[key] = Peer(name, address, int(handshakes.get(key, 0)), received, sent)
    return Snapshot(int(time.time()), peers)


def valid_interval(previous, current, interval):
    return previous is not None and 0 < current.timestamp - previous.timestamp <= interval * 2


def newer_snapshot(previous, current):
    if previous is not None and current.timestamp == previous.timestamp:
        return previous
    return current


def error_details(error):
    if isinstance(error, subprocess.CalledProcessError) and error.stderr:
        return f"{error}: {error.stderr.strip()}"
    return str(error)


def save_awg_snapshot(db, previous, current, interval):
    save_peers(db, current.values, current.timestamp)
    if not valid_interval(previous, current, interval):
        return
    for key, peer in current.values.items():
        old = previous.values.get(key)
        if old is None:
            continue
        download = peer.sent - old.sent
        upload = peer.received - old.received
        if download >= 0 and upload >= 0:
            save_traffic(db, key, previous.timestamp, current.timestamp, download, upload)


def collect_hosts(run, container_network, args, peers, previous, state, observed_names):
    addresses = {key: peer.address for key, peer in peers.items()}
    try:
        if container_network is not None:
            run = container_network.runner()
        flows = read_flows(run, args.conntrack_bin, addresses)
        current = Snapshot(int(time.time()), flows)
        if valid_interval(previous, current, args.interval):
            current.first_seen = {key: previous.first_seen.get(key, current.timestamp) for key in flows}
            totals = traffic_by_host(previous.values, flows, observed_names, current.timestamp,
                                     current.first_seen, args.interval)
            if totals:
                with database(args.db) as db:
                    save_host_traffic(db, totals, previous.timestamp, current.timestamp)
        else:
            current.first_seen = dict.fromkeys(flows, current.timestamp)
    except POLL_ERRORS as error:
        code = "missingCounters" if isinstance(error, MissingFlowCounters) else "hostError"
        if state["host_error"] != code:
            logging.warning("Host collection failed: %s", error_details(error))
        state["host_error"] = code
        return None

    state["host_error"] = ""
    state["flow_status"] = {"updated": current.timestamp, "active": len(flows)}
    return newer_snapshot(previous, current)


def collect(args, labels, state, stop, observed_names):
    run = partial(vpn_output, args.container)
    container_network = ContainerNetwork(args.container) if args.conntrack_on_host else None
    previous_peers = None
    previous_hosts = None
    last_cleanup = 0
    names = {}
    last_names_refresh = 0
    names_failed = False
    while not stop.is_set():
        started = time.monotonic()
        now = int(time.time())
        if args.clients_table and now - last_names_refresh >= 60:
            last_names_refresh = now
            try:
                names = client_names(run, args.clients_table)
                names_failed = False
            except POLL_ERRORS as error:
                if not names_failed:
                    logging.warning("Amnezia client names unavailable: %s", error)
                names_failed = True
        try:
            current = awg_snapshot(run, args, labels, names)
            cleanup_due = current.timestamp - last_cleanup >= 3600
            with database(args.db) as db:
                save_awg_snapshot(db, previous_peers, current, args.interval)
                if cleanup_due:
                    delete_old_history(db, current.timestamp - args.retention_days * 86400)
        except POLL_ERRORS as error:
            if not state["status"]["message"]:
                logging.warning("AWG collection failed: %s", error_details(error))
            state["status"] = {
                "ok": False,
                "updated": state["status"]["updated"],
                "message": "awgError",
            }
            previous_peers = None
            previous_hosts = None
        else:
            if cleanup_due:
                last_cleanup = current.timestamp
            previous_peers = newer_snapshot(previous_peers, current)
            state["status"] = {"ok": True, "updated": current.timestamp, "message": ""}
            if args.hosts and not stop.is_set():
                previous_hosts = collect_hosts(
                    run, container_network, args, current.values, previous_hosts, state, observed_names
                )

        stop.wait(max(0, args.interval - (time.monotonic() - started)))
