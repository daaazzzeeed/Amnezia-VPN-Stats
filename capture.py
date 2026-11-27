import ipaddress
import logging
import os
import select
import struct
import subprocess
import threading
import time
from collections import OrderedDict

import dpkt

from collector import container_namespace
from destinations import domain_matches, service_name
from wire_names import MAX_HELLO, client_hello_name, normalize_hostname, quic_crypto, quic_initial, tls_server_name

CAPTURE_FILTER = (
    "(udp or tcp) and port 53"
    " or (ip and tcp dst port 443 and (tcp[13] & 2 != 0 or "
    "ip[2:2] - ((ip[0] & 15) << 2) - ((tcp[12] & 240) >> 2) > 0))"
    " or (ip6 and tcp dst port 443)"
    " or (ip and udp dst port 443 and udp[8] & 192 = 192)"
    " or (ip6 and udp dst port 443 and ip6[48] & 192 = 192)"
)
FLOW_NAME_TTL = 900
HANDSHAKE_BUFFER = MAX_HELLO + 2048
PCAP_LINKTYPE_RAW = 101
ENCRYPTED_NAME_HOSTS = ("cloudflare-ech.com", "ech.cloudflare.com", "ech-akamai.com")


def remember(cache, key, value, limit):
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > limit:
        cache.popitem(last=False)


class ObservedNames:
    def __init__(self):
        self.lock = threading.Lock()
        self.flows = OrderedDict()
        self.dns_flows = OrderedDict()
        self.addresses = OrderedDict()
        self.totals = {"dns": 0, "tls": 0, "quic": 0, "hidden": 0}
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
            self.dns_flows.clear()
            self.addresses.clear()

    def save_flow(self, key, hostname, source, now):
        if not hostname:
            return
        with self.lock:
            if any(domain_matches(hostname, domain) for domain in ENCRYPTED_NAME_HOSTS):
                self.totals["hidden"] += 1
                return
            self.totals[source] += 1
            remember(self.flows, key, (hostname, source, now + FLOW_NAME_TTL), 8192)

    def save_dns(self, client, responses, now):
        if not responses:
            return
        with self.lock:
            self.totals["dns"] += 1
            for address, hostname, ttl in responses:
                key = (client, address)
                names = self.addresses.get(key, OrderedDict())
                expiry = now + min(ttl, 7200)
                remember(names, hostname, expiry, 8)
                remember(self.addresses, key, names, 8192)

    def for_flow(self, key, now, connection_id, new_flow):
        with self.lock:
            entry = self.flows.get(key)
            if entry is not None:
                name, source, expires = entry
                if expires > now:
                    remember(self.flows, key, (name, source, now + FLOW_NAME_TTL), 8192)
                    return name, source
                self.flows.pop(key, None)

            dns_key = (key, connection_id)
            dns_entry = self.dns_flows.get(dns_key)
            if not new_flow:
                if dns_entry is not None and dns_entry[1] > now:
                    name, _ = dns_entry
                    remember(self.dns_flows, dns_key, (name, now + FLOW_NAME_TTL), 8192)
                    return name, "dns"
                return "", ""

            self.dns_flows.pop(dns_key, None)
            _, client, _, destination, _ = key
            names = self.addresses.get((client, destination), {})
            live_names = [name for name, expires in names.items() if expires > now]
            groups = {service_name(name) or name for name in live_names}
            if len(groups) == 1:
                name = live_names[-1]
                remember(self.dns_flows, dns_key, (name, now + FLOW_NAME_TTL), 8192)
                return name, "dns"
        return "", ""


class Fragments:
    def __init__(self, created):
        self.created = created
        self.ready = bytearray()
        self.pending = {}

    def add(self, offset, data):
        if offset >= HANDSHAKE_BUFFER:
            return
        data = data[:HANDSHAKE_BUFFER - offset]
        if offset + len(data) <= len(self.ready):
            return

        if offset > len(self.ready):
            if (offset in self.pending or len(self.pending) < 32) and len(data) > len(self.pending.get(offset, b"")):
                self.pending[offset] = bytes(data)
            return

        self.ready.extend(data[len(self.ready) - offset:])
        for start in sorted(self.pending):
            if start > len(self.ready):
                break
            fragment = self.pending.pop(start)
            self.ready.extend(fragment[len(self.ready) - start:])


def dns_addresses(message, query):
    reachable = {query: 7200}
    aliases = [
        (normalize_hostname(record.name), normalize_hostname(record.cname), record.ttl)
        for record in message.an if record.type == dpkt.dns.DNS_CNAME
    ]
    for _ in range(min(8, len(aliases))):
        for owner, target, ttl in aliases:
            if owner in reachable and target:
                reachable[target] = min(reachable[owner], reachable.get(target, 7200), ttl)

    results = []
    for record in message.an:
        owner = normalize_hostname(record.name)
        address_size = {dpkt.dns.DNS_A: 4, dpkt.dns.DNS_AAAA: 16}.get(record.type)
        if address_size is None or len(record.rdata) != address_size or owner not in reachable:
            continue
        ttl = min(reachable[owner], record.ttl)
        if ttl > 0:
            results.append((str(ipaddress.ip_address(record.rdata)), query, ttl))
    return results


class PacketObserver:
    def __init__(self, names):
        self.names = names
        self.queries = OrderedDict()
        self.tcp = OrderedDict()
        self.quic = OrderedDict()
        self.quic_done = OrderedDict()

    def dns(self, protocol, source, destination, segment, now):
        payload = segment.data
        if protocol == "tcp":
            if len(payload) < 2:
                return
            length = int.from_bytes(payload[:2], "big")
            if length > len(payload) - 2:
                return
            payload = payload[2:2 + length]
        message = dpkt.dns.DNS(payload)
        if len(message.qd) != 1:
            return
        query = normalize_hostname(message.qd[0].name)
        if not query:
            return
        if not message.qr and segment.dport == 53:
            key = (protocol, source, segment.sport, destination, message.id, query)
            remember(self.queries, key, now + 15, 2048)
        elif message.qr and segment.sport == 53 and not message.rcode:
            key = (protocol, destination, segment.dport, source, message.id, query)
            if self.queries.pop(key, 0) >= now:
                self.names.save_dns(destination, dns_addresses(message, query), now)

    def tls(self, key, segment, now):
        sequence = segment.seq
        if segment.flags & dpkt.tcp.TH_SYN:
            self.names.clear_flow(key)
            sequence = (sequence + 1) & 0xFFFFFFFF
            remember(self.tcp, key, (sequence, Fragments(now)), 192)
        if not segment.data:
            return

        entry = self.tcp.get(key)
        if entry is None or now - entry[1].created > 15:
            if not segment.data.startswith(b"\x16\x03"):
                return
            entry = (sequence, Fragments(now))
            remember(self.tcp, key, entry, 192)
        base, fragments = entry
        fragments.add((sequence - base) & 0xFFFFFFFF, segment.data)
        hostname = tls_server_name(fragments.ready)
        if hostname is not None or len(fragments.ready) >= HANDSHAKE_BUFFER:
            self.tcp.pop(key, None)
            self.names.save_flow(key, hostname, "tls", now)

    def quic_handshake(self, key, payload, now):
        initial = quic_initial(payload)
        if initial is None:
            return
        handshake_key = (key, initial.destination_cid)
        if self.quic_done.get(handshake_key, 0) >= now:
            return
        pieces = quic_crypto(payload, initial)
        if pieces is None:
            return

        fragments = self.quic.get(handshake_key)
        if fragments is None or now - fragments.created > 15:
            self.names.clear_flow(key)
            fragments = Fragments(now)
            remember(self.quic, handshake_key, fragments, 192)
        for offset, data in pieces:
            fragments.add(offset, data)

        hostname = client_hello_name(fragments.ready)
        if hostname is not None or len(fragments.ready) >= HANDSHAKE_BUFFER:
            self.quic.pop(handshake_key, None)
            remember(self.quic_done, handshake_key, now + 30, 1024)
            self.names.save_flow(key, hostname, "quic", now)

    def observe(self, packet, now):
        if not packet:
            return
        version = packet[0] >> 4
        if version == 4:
            ip = dpkt.ip.IP(packet)
        elif version == 6:
            ip = dpkt.ip6.IP6(packet)
        else:
            return
        segment = ip.data
        if isinstance(segment, dpkt.tcp.TCP):
            protocol = "tcp"
        elif isinstance(segment, dpkt.udp.UDP):
            protocol = "udp"
        else:
            return
        source = str(ipaddress.ip_address(ip.src))
        destination = str(ipaddress.ip_address(ip.dst))
        if segment.sport == 53 or segment.dport == 53:
            self.dns(protocol, source, destination, segment, now)
        elif segment.dport == 443:
            key = (protocol, source, segment.sport, destination, segment.dport)
            if protocol == "tcp":
                self.tls(key, segment, now)
            else:
                self.quic_handshake(key, segment.data, now)


class PacketStream:
    def __init__(self):
        self.buffer = bytearray()
        self.header = None

    def packets(self, chunk):
        self.buffer.extend(chunk)
        if self.header is None:
            if len(self.buffer) < 24:
                return
            magic = bytes(self.buffer[:4])
            if magic == b"\xd4\xc3\xb2\xa1":
                endian = "<"
            elif magic == b"\xa1\xb2\xc3\xd4":
                endian = ">"
            else:
                raise ValueError("Unsupported capture format.")
            link_type = struct.unpack_from(endian + "I", self.buffer, 20)[0] & 0xFFFF
            if link_type != PCAP_LINKTYPE_RAW:
                raise ValueError("The AWG capture does not contain raw IP packets.")
            self.header = struct.Struct(endian + "IIII")
            del self.buffer[:24]

        position = 0
        while len(self.buffer) - position >= self.header.size:
            timestamp, _, length, _ = self.header.unpack_from(self.buffer, position)
            if not 0 < length <= 4096:
                raise ValueError("Invalid capture record length.")
            start = position + self.header.size
            end = start + length
            if end > len(self.buffer):
                break
            yield timestamp, bytes(self.buffer[start:end])
            position = end
        del self.buffer[:position]


def capture_stream(args, names, stop, namespace):
    command = [
        args.tcpdump_bin, "-p", "-n", "-U", "-B", "256", "-y", "RAW", "-s", "4096",
        "-i", args.interface, "-w", "-", CAPTURE_FILTER,
    ]
    if namespace:
        command = ["nsenter", f"--net={namespace}", "--", *command]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        try:
            observer = PacketObserver(names)
            stream = PacketStream()
            last_check = last_update = time.monotonic()
            packets = names.snapshot()["packets"]
            last_packet = names.snapshot()["last_packet"]
            names.capture_status(state="listening")
            while not stop.is_set():
                monotonic = time.monotonic()
                if namespace and monotonic - last_check >= 15:
                    if container_namespace(args.container) != namespace:
                        return
                    last_check = monotonic
                if select.select([process.stdout], [], [], 1)[0]:
                    data = os.read(process.stdout.fileno(), 65536)
                    if not data:
                        if stop.is_set():
                            return
                        raise OSError("tcpdump stopped producing capture data.")
                    for timestamp, packet in stream.packets(data):
                        packets += 1
                        last_packet = timestamp
                        try:
                            observer.observe(packet, timestamp)
                        except (dpkt.UnpackError, ValueError, IndexError):
                            continue
                if monotonic - last_update >= 1:
                    names.capture_status(packets=packets, last_packet=last_packet)
                    last_update = monotonic
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()


def capture_metadata(args, names, stop):
    failed = False
    previous_namespace = None
    while not stop.is_set():
        try:
            namespace = container_namespace(args.container) if args.container else None
            if namespace != previous_namespace:
                names.clear_namespace()
                previous_namespace = namespace
            capture_stream(args, names, stop, namespace)
            failed = False
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            names.capture_status(state="error")
            if not failed and not stop.is_set():
                logging.warning("Traffic metadata capture unavailable: %s", error)
            failed = True
            stop.wait(5)
