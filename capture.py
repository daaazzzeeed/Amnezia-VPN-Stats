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
from clear_names import HTTP_METHODS, http_host, maybe_whatsapp, whatsapp_handshake
from destinations import domain_matches, service_name
from dns_names import dns_addresses, parse_dns
from wire_names import MAX_HELLO, client_hello_name, quic_crypto, quic_initial, tls_server_name

TCP_PORTS = (80, 443, 5222, 5223, 5228, 5229, 5230, 8443)
TCP_DESTINATIONS = "(" + " or ".join(f"tcp dst port {port}" for port in TCP_PORTS) + ")"
CAPTURE_FILTER = (
    "(udp or tcp) and port 53"
    f" or (ip and {TCP_DESTINATIONS}"
    " and (tcp[13] & 2 != 0 or "
    "ip[2:2] - ((ip[0] & 15) << 2) - ((tcp[12] & 240) >> 2) > 0))"
    f" or (ip6 and {TCP_DESTINATIONS})"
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
            remember(self.flows, key, (hostname, source, now), 8192)

    def save_dns(self, client, responses, now):
        if not responses:
            return
        with self.lock:
            self.totals["dns"] += 1
            for address, hostname, ttl in responses:
                key = (client, address)
                names = self.addresses.get(key, OrderedDict())
                expiry = now + min(ttl, 7200)
                remember(names, hostname, (now, expiry), 8)
                remember(self.addresses, key, names, 8192)

    def for_flow(self, key, now, connection_id, first_seen, interval):
        with self.lock:
            bound_key = (key, connection_id, first_seen)
            bound = self.bound_flows.get(bound_key, ("", ""))
            handshake = self.flows.get(key)
            if handshake and first_seen - interval <= handshake[2] and now - handshake[2] <= FLOW_NAME_TTL:
                bound = handshake[:2]
            if now - first_seen <= 2 * interval:
                _, client, _, destination, _ = key
                names = self.addresses.get((client, destination), {})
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
                remember(self.bound_flows, bound_key, bound, 8192)
            return bound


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
        message = parse_dns(payload)
        if message is None:
            return
        if not message.is_response and segment.dport == 53:
            key = (protocol, source, segment.sport, destination, message.id, message.question)
            remember(self.queries, key, now + 15, 2048)
        elif message.is_response and segment.sport == 53:
            key = (protocol, destination, segment.dport, source, message.id, message.question)
            if self.queries.pop(key, 0) >= now:
                self.names.save_dns(destination, dns_addresses(message), now)

    def tcp_name(self, key, segment, now):
        sequence = segment.seq
        if segment.flags & dpkt.tcp.TH_SYN:
            self.names.clear_flow(key)
            sequence = (sequence + 1) & 0xFFFFFFFF
            remember(self.tcp, key, (sequence, Fragments(now)), 192)
        if not segment.data:
            return

        entry = self.tcp.get(key)
        if entry is None or now - entry[1].created > 15:
            if not (segment.data.startswith((b"\x16\x03", *HTTP_METHODS))
                    or maybe_whatsapp(segment.data)):
                return
            entry = (sequence, Fragments(now))
            remember(self.tcp, key, entry, 192)
        base, fragments = entry
        fragments.add((sequence - base) & 0xFFFFFFFF, segment.data)
        data = fragments.ready
        source = "tls"
        whatsapp = whatsapp_handshake(data)
        if whatsapp:
            hostname, source = "whatsapp.net", "protocol"
        elif whatsapp is None or len(data) < 2:
            return
        elif data.startswith(b"\x16\x03"):
            hostname = tls_server_name(data)
        elif segment.dport == 80:
            hostname, source = http_host(data), "http"
        else:
            hostname = ""
        if hostname is not None or len(fragments.ready) >= HANDSHAKE_BUFFER:
            self.tcp.pop(key, None)
            self.names.save_flow(key, hostname, source, now)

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
        elif (protocol == "tcp" and segment.dport in TCP_PORTS) or (
            protocol == "udp" and segment.dport == 443
        ):
            key = (protocol, source, segment.sport, destination, segment.dport)
            if protocol == "tcp":
                self.tcp_name(key, segment, now)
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
