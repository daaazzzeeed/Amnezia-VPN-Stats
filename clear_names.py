from wire_names import normalize_hostname

WHATSAPP_PREFIXES = (
    bytes.fromhex("4544000100000408"),
    bytes.fromhex("4544000100000208"),
    bytes.fromhex("57410105"),
)
HTTP_METHODS = (b"GET ", b"HEAD ", b"POST ", b"PUT ", b"DELETE ", b"OPTIONS ", b"PATCH ", b"CONNECT ")
WA_EDGE = b"ED\x00\x01"


def whatsapp_handshake(data):
    if any(data.startswith(prefix) for prefix in WHATSAPP_PREFIXES):
        return True
    if len(data) < 4:
        return None if any(prefix.startswith(data) or data.startswith(prefix) for prefix in (WA_EDGE, b"WA")) else False
    if data.startswith(WA_EDGE):
        if len(data) < 7:
            return None
        length = int.from_bytes(data[4:7], "big")
        if length > 1024:
            return False
        data = data[7 + length:]
        if len(data) < 4:
            return None
    if not data.startswith(b"WA") or max(data[2], data[3]) >= 16:
        return False
    if len(data) < 8:
        return None
    length = int.from_bytes(data[4:7], "big")
    if not 36 <= length <= 65536 or data[7] != 0x12:
        return False
    size, offset = 0, 8
    for shift in (0, 7, 14):
        if offset >= len(data):
            return None
        byte = data[offset]
        size |= (byte & 0x7f) << shift
        offset += 1
        if byte < 128:
            if size + offset != length + 7 or size < 34:
                return False
            if len(data) < offset + 34:
                return None
            return data[offset:offset + 2] == b"\x0a\x20"
    return False


def maybe_whatsapp(data):
    return data.startswith((b"WA", WA_EDGE))


def http_host(data):
    first_line, separator, remainder = data.partition(b"\r\n")
    if not separator and any(method.startswith(data) or data.startswith(method) for method in HTTP_METHODS):
        return None
    if not first_line.startswith(HTTP_METHODS) or not first_line.endswith((b" HTTP/1.0", b" HTTP/1.1")):
        return ""
    if b"\r\n\r\n" not in data:
        return None
    for line in remainder.split(b"\r\n"):
        if not line:
            break
        header, _, value = line.partition(b":")
        if header.lower() == b"host":
            hostname = value.strip().split(b":", 1)[0]
            return normalize_hostname(hostname.decode("ascii", errors="ignore"))
    return ""
