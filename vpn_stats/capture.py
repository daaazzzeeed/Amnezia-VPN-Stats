import logging
import os
import select
import struct
import subprocess
import time

import dpkt

from .packets import TCP_PORTS, PacketObserver
from .system_tools import container_namespace

PCAP_LINKTYPE_RAW = 101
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
            capture = names.snapshot()
            packets = capture["packets"]
            last_packet = capture["last_packet"]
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
