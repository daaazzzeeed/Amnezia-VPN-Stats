import json
import time
from dataclasses import dataclass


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
        allowed = address.replace(",", " ").split()
        first_ip = allowed[0].split("/", 1)[0] if allowed else ""
        name = (
            labels.get(key) or labels.get(first_ip) or names.get(key)
            or first_ip or f"Клиент {key[:8]}"
        )
        peers[key] = Peer(name, address, int(handshakes.get(key, 0)), received, sent)
    return int(time.time()), peers
