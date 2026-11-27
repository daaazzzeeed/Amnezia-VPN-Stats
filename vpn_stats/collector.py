import logging
import sqlite3
import subprocess
import time
from dataclasses import dataclass, field
from functools import partial

from .awg import awg_snapshot, client_names
from .conntrack import MissingFlowCounters, read_flows, traffic_by_host
from .storage import database, delete_old_history, save_host_traffic, save_peers, save_traffic
from .system_tools import ContainerNetwork, vpn_output

POLL_ERRORS = (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError)


@dataclass
class Snapshot:
    timestamp: int
    values: dict
    first_seen: dict = field(default_factory=dict)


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
            totals = traffic_by_host(
                previous.values, flows, observed_names, current.timestamp, current.first_seen, args.interval
            )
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
            timestamp, peers = awg_snapshot(run, args, labels, names)
            current = Snapshot(timestamp, peers)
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
