import ipaddress
import re
import struct
from collections import defaultdict, deque
from typing import NamedTuple

A = 1
CNAME = 5
AAAA = 28
SVCB = 64
HTTPS = 65
IN = 1

DNS_HEADER = struct.Struct("!6H")
DNS_QUESTION = struct.Struct("!HH")
DNS_RECORD = struct.Struct("!HHIH")
HOST_LABEL = re.compile(r"[a-z0-9_-]{1,63}")


class DNSQuestion(NamedTuple):
    name: str
    type: int
    record_class: int


class DNSRecord(NamedTuple):
    name: str
    type: int
    ttl: int
    start: int
    end: int


class DNSMessage(NamedTuple):
    id: int
    is_response: bool
    question: DNSQuestion
    packet: bytes
    answers: tuple
    additional: tuple


class ServiceBinding(NamedTuple):
    priority: int
    target: str
    hints: tuple


def read_name(packet, offset, limit, compressed=True):
    labels = []
    last = None
    length = 1
    for _ in range(255):
        if offset >= limit:
            raise ValueError("Missing DNS label")
        size = packet[offset]
        if size == 0:
            end = offset + 1 if last is None else last
            if any(not HOST_LABEL.fullmatch(label) for label in labels):
                return "", end
            return ".".join(labels) or ".", end
        if size & 0xC0 == 0xC0:
            if not compressed or offset + 1 >= limit:
                raise ValueError("Invalid DNS compression")
            target = ((size & 0x3F) << 8) | packet[offset + 1]
            if not DNS_HEADER.size <= target < offset:
                raise ValueError("Invalid DNS pointer")
            last = offset + 2 if last is None else last
            offset, limit = target, offset
            continue
        end = offset + 1 + size
        length += size + 1
        if size > 63 or end > limit or length > 255:
            raise ValueError("Invalid DNS name length")
        labels.append(packet[offset + 1:end].decode("ascii", "replace").lower())
        offset = end
    raise ValueError("DNS name exceeds parsing limit")


def read_records(packet, offset, count, useful):
    records = []
    limit = len(packet)
    for _ in range(count):
        name, offset = read_name(packet, offset, limit)
        kind, record_class, ttl, size = DNS_RECORD.unpack_from(packet, offset)
        start = offset + DNS_RECORD.size
        offset = start + size
        if offset > limit:
            raise ValueError("Truncated DNS record")
        if useful and name and record_class == IN and ttl and kind in (A, AAAA, CNAME, SVCB, HTTPS):
            records.append(DNSRecord(name, kind, ttl, start, offset))
    return tuple(records), offset


def parse_dns(packet):
    try:
        identifier, flags, questions, answers, authority, additional = DNS_HEADER.unpack_from(packet)
        response = bool(flags & 0x8000)
        if questions != 1 or flags & 0x7800 or answers + authority + additional > 128:
            return None
        if response and flags & 0x020F:
            return None
        name, offset = read_name(packet, DNS_HEADER.size, len(packet))
        kind, record_class = DNS_QUESTION.unpack_from(packet, offset)
        if not name or name == "." or kind not in (A, AAAA, SVCB, HTTPS) or record_class != IN:
            return None
        question = DNSQuestion(name, kind, record_class)
        offset += DNS_QUESTION.size
        records, offset = read_records(packet, offset, answers, response)
        _, offset = read_records(packet, offset, authority, False)
        extras, _ = read_records(packet, offset, additional, response)
        return DNSMessage(identifier, response, question, packet, records, extras)
    except (ValueError, struct.error):
        return None


def read_binding(packet, record):
    priority = struct.unpack_from("!H", packet, record.start)[0]
    target, offset = read_name(packet, record.start + 2, record.end, compressed=False)
    if not target:
        raise ValueError("Invalid target name")

    hints = []
    previous_key = -1
    while offset < record.end:
        key, size = DNS_QUESTION.unpack_from(packet, offset)
        start = offset + DNS_QUESTION.size
        offset = start + size
        if key <= previous_key or offset > record.end:
            raise ValueError("Invalid service parameter")
        previous_key = key
        if key == 3 and (size != 2 or not struct.unpack_from("!H", packet, start)[0]):
            raise ValueError("Invalid service port")
        width = {4: 4, 6: 16}.get(key)
        if width and priority:
            if not size or size % width:
                raise ValueError("Invalid address hint")
            hints.extend(str(ipaddress.ip_address(packet[pos:pos + width])) for pos in range(start, offset, width))
    return ServiceBinding(priority, target, tuple(hints))


def dns_addresses(message):
    if not message.is_response or not message.answers:
        return []

    question = message.question
    packet = message.packet
    aliases = defaultdict(list)
    bindings = defaultdict(list)
    invalid_bindings = set()
    addresses = defaultdict(list)
    service_query = question.type in (HTTPS, SVCB)

    records = message.answers
    if service_query:
        records += tuple(record for record in message.additional if record.name != question.name or record.type in (A, AAAA))
    for record in records:
        try:
            if record.type == CNAME:
                target, end = read_name(packet, record.start, record.end)
                if target and target != "." and end == record.end:
                    aliases[record.name].append((target, record.ttl))
            elif service_query and record.type == question.type:
                bindings[record.name].append((read_binding(packet, record), record.ttl))
        except (ValueError, struct.error):
            if record.type == question.type and service_query:
                invalid_bindings.add(record.name)

    for record in records:
        width = {A: 4, AAAA: 16}.get(record.type)
        if width == record.end - record.start and (service_query or record.type == question.type):
            address = str(ipaddress.ip_address(packet[record.start:record.end]))
            addresses[record.name].append((address, record.ttl))

    results = {}
    visited = set()
    pending = deque([(question.name, 7200, 0, service_query)])
    while pending and len(visited) < 32:
        name, ttl, hops, follow_bindings = pending.popleft()
        node = (name, follow_bindings)
        if node in visited or hops > 8:
            continue
        visited.add(node)
        for address, record_ttl in addresses.get(name, ()):
            results[address] = min(ttl, record_ttl, results.get(address, 7200))
        for target, record_ttl in aliases.get(name, ()):
            pending.append((target, min(ttl, record_ttl), hops + 1, follow_bindings))
        if not follow_bindings or name in invalid_bindings:
            continue
        choices = bindings.get(name, ())
        alias_records = [(binding, record_ttl) for binding, record_ttl in choices if binding.priority == 0]
        for binding, record_ttl in alias_records or choices:
            evidence_ttl = min(ttl, record_ttl)
            for address in binding.hints:
                results[address] = min(results.get(address, evidence_ttl), evidence_ttl)
            if binding.target != ".":
                pending.append((binding.target, evidence_ttl, hops + 1, binding.priority == 0))

    return [(address, question.name, ttl) for address, ttl in results.items()]
