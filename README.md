# Amnezia-VPN-Stats

Lightweight Python monitoring service and web dashboard for AmneziaWG, with per-client traffic tracking, top destination IPs, and custom time ranges.

## Screenshots

These screenshots show the Russian-language dashboard with synthetic data from demo mode.

### Traffic overview

![Dashboard overview with traffic totals for all clients, a stacked timeline, and a resource ranking](docs/screenshots/overview.png)

### Client report

![Six-hour traffic report for one client, with resources ranked by active time](docs/screenshots/client.png)

### Custom time range

![Custom range picker with start and end date fields and an option for a rolling window](docs/screenshots/custom-range.png)

## Features

- See downloaded and uploaded bytes, estimated traffic activity, and the latest handshake for each AmneziaWG peer.
- Choose a preset from 15 minutes to 7 days, set a rolling duration, or select exact start and end times to the minute.
- Optionally track IPv4 and IPv6 destinations on Linux. Rank addresses by bytes or estimated active time.
- Keep minute-level history in local SQLite with a default retention period of 30 days. The service uses the Python standard library.

## Run the demo

```sh
git clone https://github.com/daaazzzeeed/Amnezia-VPN-Stats.git
cd Amnezia-VPN-Stats
python3 main.py --demo
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). Demo mode uses synthetic data and needs only Python 3.

## Monitor a VPN server

Run the service on the Linux host where AmneziaWG is installed. The process needs permission to read the AWG interface or run `docker exec` for a containerized installation.

```sh
# AmneziaWG installed directly on the host
python3 main.py --interface awg0

# AmneziaWG running in Docker
python3 main.py --interface awg0 --container YOUR_AWG_CONTAINER
```

Add `--hosts` to collect destination IPs. This requires `conntrack`, permission to read the connection table, and `net.netfilter.nf_conntrack_acct=1` in the network namespace where the inner VPN traffic is tracked. With `--container`, the service runs `conntrack` inside that container. Short flows can fall between snapshots, so the destination totals may differ from the overall AWG counters. Service names such as YouTube appear in the demo; live destination reports currently display IP addresses.

The web server listens on loopback. To open the dashboard from another machine, forward the port over SSH.

```sh
ssh -N -L 8765:127.0.0.1:8765 user@your-vps
```

Then open [http://127.0.0.1:8765/](http://127.0.0.1:8765/) on your machine.

## Configuration

| Option | Default | Purpose |
| --- | --- | --- |
| `--interface` | `awg0` | AmneziaWG interface to monitor |
| `--container` | — | Docker container running AmneziaWG |
| `--hosts` | Off | Collect destination IPs from conntrack snapshots |
| `--interval` | `15` | Polling interval in seconds, from 1 to 60 |
| `--retention-days` | `30` | Days of SQLite history to keep, with a minimum of 7 |
| `--db` | `traffic.sqlite3` | Path to the SQLite database |
| `--port` | `8765` | Local dashboard port |
| `--labels` | — | Path to a JSON object that maps VPN addresses or peer public keys to display names |

For a full list of flags, run `python3 main.py --help`.

## License

[MIT](LICENSE)
