import ipaddress
from collections import OrderedDict

import dpkt

from .observations import remember_recent
from .protocols.cleartext import HTTP_METHODS, WHATSAPP_STARTS, http_host, whatsapp_handshake
from .protocols.dns import dns_addresses, parse_dns
from .protocols.handshake import (
    MAX_HELLO, client_hello_name, quic_crypto, quic_initial, tls_server_name,
)

from .sources import Flow

TCP_PORTS = (80, 443, 5222, 5223, 5228, 5229, 5230, 8443)
HANDSHAKE_BUFFER = MAX_HELLO + 2048
TCP_HANDSHAKE_STARTS = (b"\x16\x03", *WHATSAPP_STARTS, *HTTP_METHODS)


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
            remember_recent(self.queries, key, now + 15, 2048)
        elif message.is_response and segment.sport == 53:
            key = (protocol, destination, segment.dport, source, message.id, message.question)
            if self.queries.pop(key, 0) >= now:
                self.names.save_dns(destination, dns_addresses(message), now)

    def tcp_name(self, key, segment, now):
        sequence = segment.seq
        if segment.flags & dpkt.tcp.TH_SYN:
            self.names.clear_flow(key)
            sequence = (sequence + 1) & 0xFFFFFFFF
            remember_recent(self.tcp, key, (sequence, Fragments(now)), 192)
        if not segment.data:
            return

        entry = self.tcp.get(key)
        if entry is None or now - entry[1].created > 15:
            if not segment.data.startswith(TCP_HANDSHAKE_STARTS):
                return
            entry = (sequence, Fragments(now))
            remember_recent(self.tcp, key, entry, 192)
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
            remember_recent(self.quic, handshake_key, fragments, 192)
        for offset, data in pieces:
            fragments.add(offset, data)

        hostname = client_hello_name(fragments.ready)
        if hostname is not None or len(fragments.ready) >= HANDSHAKE_BUFFER:
            self.quic.pop(handshake_key, None)
            remember_recent(self.quic_done, handshake_key, now + 30, 1024)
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
            key = Flow(protocol, source, segment.sport, destination, segment.dport)
            if protocol == "tcp":
                self.tcp_name(key, segment, now)
            else:
                self.quic_handshake(key, segment.data, now)
