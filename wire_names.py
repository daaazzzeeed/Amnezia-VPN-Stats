import hmac
import re
from functools import lru_cache
from typing import NamedTuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_HELLO = 16384
QUIC_VERSIONS = {
    1: (0x00, bytes.fromhex("38762cf7f55934b34d179ae6a4c80cadccbb7f0a"), b"quic "),
    0x6B3343CF: (0x10, bytes.fromhex("0dede3def700a6db819381be6e269dcbf9bd2ed9"), b"quicv2 "),
}
HOSTNAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class Reader:
    def __init__(self, data):
        self.data = data
        self.position = 0

    @property
    def remaining(self):
        return len(self.data) - self.position

    def take(self, length):
        end = self.position + length
        if end > len(self.data):
            raise ValueError("Truncated protocol field")
        field = self.data[self.position:end]
        self.position = end
        return field

    def integer(self, length):
        return int.from_bytes(self.take(length), "big")

    def vector(self, length):
        return self.take(self.integer(length))

    def varint(self):
        first = self.integer(1)
        extra = (1 << (first >> 6)) - 1
        return ((first & 0x3F) << (extra * 8)) | self.integer(extra)


def normalize_hostname(hostname):
    normalized = hostname.rstrip(".").lower()
    return normalized if len(normalized) <= 253 and HOSTNAME.fullmatch(normalized) else ""


def client_hello_name(data):
    if len(data) < 4:
        return None
    length = int.from_bytes(data[1:4], "big")
    if data[0] != 1 or length > MAX_HELLO:
        return ""
    if len(data) < 4 + length:
        return None

    try:
        hello = Reader(data[4:4 + length])
        hello.take(34)
        hello.vector(1)
        hello.vector(2)
        hello.vector(1)
        if not hello.remaining:
            return ""
        extensions = Reader(hello.vector(2))
        while extensions.remaining:
            extension_type = extensions.integer(2)
            extension = extensions.vector(2)
            if extension_type != 0:
                continue
            server_names = Reader(Reader(extension).vector(2))
            while server_names.remaining:
                name_type = server_names.integer(1)
                server_name = server_names.vector(2)
                if name_type == 0:
                    return normalize_hostname(server_name.decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return ""
    return ""


def tls_server_name(data):
    records = Reader(data)
    handshake = bytearray()
    while records.remaining >= 5:
        if records.take(2) != b"\x16\x03":
            return ""
        records.take(1)
        length = records.integer(2)
        if length > MAX_HELLO:
            return ""
        if length > records.remaining:
            return None
        handshake.extend(records.take(length))
        name = client_hello_name(handshake)
        if name is not None:
            return name
    return None


class QuicInitial(NamedTuple):
    version: int
    destination_cid: bytes
    number_offset: int
    end: int


def quic_initial(data):
    if len(data) < 21 or data[0] & 0xC0 != 0xC0:
        return None
    packet = Reader(data)
    first = packet.integer(1)
    version = packet.integer(4)
    if version not in QUIC_VERSIONS or first & 0x30 != QUIC_VERSIONS[version][0]:
        return None
    try:
        destination_cid = packet.vector(1)
        source_cid = packet.vector(1)
        if not destination_cid or max(len(destination_cid), len(source_cid)) > 20:
            return None
        packet.take(packet.varint())
        length = packet.varint()
    except ValueError:
        return None
    if length < 20 or length > packet.remaining:
        return None
    return QuicInitial(version, destination_cid, packet.position, packet.position + length)


def expand_label(secret, label, length):
    label = b"tls13 " + label
    info = length.to_bytes(2, "big") + bytes([len(label)]) + label + b"\x00\x01"
    return hmac.digest(secret, info, "sha256")[:length]


@lru_cache(maxsize=256)
def initial_keys(version, cid):
    _, salt, prefix = QUIC_VERSIONS[version]
    initial_secret = hmac.digest(salt, cid, "sha256")
    client_secret = expand_label(initial_secret, b"client in", 32)
    return (
        expand_label(client_secret, prefix + b"key", 16),
        expand_label(client_secret, prefix + b"iv", 12),
        expand_label(client_secret, prefix + b"hp", 16),
    )


def skip_ack(frame, frame_type):
    frame.varint()
    frame.varint()
    range_count = frame.varint()
    frame.varint()
    if range_count > frame.remaining // 2:
        raise ValueError("Invalid QUIC ACK")
    for _ in range(range_count):
        frame.varint()
        frame.varint()
    if frame_type == 3:
        for _ in range(3):
            frame.varint()


def quic_crypto(data, initial):
    key, iv, protection_key = initial_keys(initial.version, initial.destination_cid)
    offset = initial.number_offset
    sample = data[offset + 4:offset + 20]
    mask = Cipher(algorithms.AES(protection_key), modes.ECB()).encryptor().update(sample)
    first = data[0] ^ (mask[0] & 0x0F)
    number_length = (first & 3) + 1
    number_bytes = bytes(data[offset + index] ^ mask[index + 1] for index in range(number_length))
    number = int.from_bytes(number_bytes, "big")
    nonce = (int.from_bytes(iv, "big") ^ number).to_bytes(len(iv), "big")
    header = bytes([first]) + data[1:offset] + number_bytes
    try:
        plaintext = AESGCM(key).decrypt(nonce, data[offset + number_length:initial.end], header)
        frames = Reader(plaintext)
        fragments = []
        while frames.remaining:
            frame_type = frames.varint()
            if frame_type == 6:
                start = frames.varint()
                fragments.append((start, frames.take(frames.varint())))
            elif frame_type in (2, 3):
                skip_ack(frames, frame_type)
            elif frame_type not in (0, 1):
                break
        return fragments
    except (InvalidTag, ValueError):
        return None
