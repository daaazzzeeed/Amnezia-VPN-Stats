# Amnezia-VPN-Stats

Lightweight Python monitoring service and web dashboard for AmneziaWG, with per-client traffic tracking, top destination IPs, and custom time ranges.

## Install on a VPS

The deployment script runs on a Linux VPS with systemd, Git, Bash, Python 3, and `flock` from util-linux. AmneziaWG must already be running on the host or in a Docker container. The service reads the AWG counters and stores minute-level history in SQLite.

On the VPS, clone the repository and run the installer.

```sh
git clone https://github.com/daaazzzeeed/Amnezia-VPN-Stats.git
cd Amnezia-VPN-Stats
sudo ./deploy.sh
```

The default setup reads the `awg0` interface on the host. If AmneziaWG runs in Docker, find the container name with `sudo docker ps`, then create a `settings.json` file. Replace the example name with your container's actual name.

```json
{
  "container": "YOUR_AWG_CONTAINER",
  "interface": "awg0"
}
```

Run `sudo ./deploy.sh settings.json` to install with that file. The installer validates the configuration, starts the service, waits for an AWG sample, and enables the service at boot. Use these commands to inspect the service and its journal.

```sh
sudo systemctl status amnezia-vpn-stats
sudo journalctl -u amnezia-vpn-stats -f
```

### Open the dashboard

The systemd service runs as root to read AWG counters and access Docker when configured. The web server listens on the VPS loopback interface. On your own machine, forward a local port over SSH.

```sh
ssh -N -L 8765:127.0.0.1:8765 user@your-vps
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). Choose **Русский** or **English** in the sidebar. The browser remembers the selection.

### Public HTTPS access

The optional Caddy configuration in `deploy/Caddyfile` publishes the dashboard on TCP port 443 with password authentication. It uses a short-lived Let's Encrypt certificate for the public IP and renews it automatically using the TLS-ALPN challenge. The Python service continues to listen on loopback.

To use the supplied systemd unit, install a recent Caddy release with IP certificate support at `/opt/amnezia-vpn-stats-web/bin/caddy`. Install the Caddyfile in `/etc/amnezia-vpn-stats-web/`, the unit in `/etc/systemd/system/`, and the executable `deploy/amnezia-dashboard-password` in `/usr/local/sbin/`. Set `DASHBOARD_IP` to the VPS's public IPv4 address in `/etc/amnezia-vpn-stats-web/settings` and, if needed, set `DASHBOARD_PORT` to the Python service's listening port. Run `sudo amnezia-dashboard-password` to set the password for `admin`. Open TCP port 443, run `sudo systemctl daemon-reload`, and enable the proxy with `sudo systemctl enable --now amnezia-vpn-stats-web`.

Run `sudo amnezia-dashboard-password` again to change the password. The VPS stores only the password hash.

### Update

Run these commands on the VPS from the same checkout.

```sh
git pull --ff-only
sudo ./deploy.sh
```

The installed configuration lives at `/etc/amnezia-vpn-stats/settings.json`. The default database lives at `/var/lib/amnezia-vpn-stats/traffic.sqlite3`. The installer reuses both on updates. To replace settings, pass the path to a new JSON file. To keep using an existing SQLite database from a manual installation, set `db` to its absolute path before deployment.

## Screenshots

Example history displayed by the dashboard. The English and Russian screenshots use the same interface.

### Traffic overview

![English dashboard with all clients selected, traffic totals, and a destination IP ranking](docs/screenshots/overview.png)

### Client report

![Russian dashboard showing one client's six-hour traffic history and destination ranking by active time](docs/screenshots/client.png)

### Custom time range

![English range picker with start and end date fields and an option for a rolling window](docs/screenshots/custom-range.png)

## Destination IP tracking

Set `"hosts": true` in the JSON settings to collect IPv4 and IPv6 destinations. This requires `conntrack` and `net.netfilter.nf_conntrack_acct=1` in the network namespace where traffic from the VPN clients is tracked.

With a Docker installation, you can use `conntrack` from the host by setting `"conntrack_on_host": true`. Install `conntrack`, `nsenter`, and `sysctl` on the host. The collector enters the AWG container's network namespace and enables byte accounting when that namespace changes. With `conntrack_on_host` disabled, the collector runs `conntrack` inside the container.

Set `"resolve_hostnames": true` to look up reverse DNS records for destination IPs. With `"capture_metadata": true`, the collector also observes DNS requests and matching responses on the AWG interface, as well as visible server names from TCP TLS and QUIC v1/v2 Initial handshakes. Install `tcpdump`, `python3-dpkt` and `python3-cryptography` on Debian or Ubuntu to use this option. Packet data is inspected in memory. The database stores hostnames, their source and aggregate byte counts.

The collector prefers flow-specific evidence such as TLS/QUIC server names, plain HTTP Host and the WhatsApp Noise handshake. It also matches a client's DNS replies, including HTTPS/SVCB address hints, to newly observed connections. PTR and dedicated service address ranges can identify some remaining destinations. Shared Google and Meta endpoints are kept separate from specific applications. Encrypted DNS, encrypted ClientHello and invisible handshakes can limit identification. Short flows can fall between conntrack snapshots, so the destination totals can differ from the AWG counters.

The destinations table can be searched by service, hostname or IP across the selected period and client. Select a destination name in the table to view its incoming and outgoing traffic on the chart.

When an address has no observed name or PTR, the report can estimate a destination from repeated, consistent TLS, QUIC or HTTP observations for the same client and IP within a short time window. These rows are marked as related connections.

The overview can plot all clients as colored stacks on one timeline. Incoming and outgoing traffic use separate positive scales. The trend line is a weighted moving average within runs of observed data.

The dashboard separates incoming and outgoing traffic from the client's perspective. Historical destination rows that only have a total remain visible in the total. Volume labels use decimal units, with 1 MB equal to 1,000,000 bytes. The diagnostics section shows observed minutes, minute-average peak rates, newly observed flows, the share of destination traffic identified by each source, and the current state of the collectors.

Set `"clients_table": "/opt/amnezia/awg/clientsTable"` to read client names assigned in Amnezia. For Docker, this path is inside the AWG container. Explicit names in `labels` take priority.

## Configuration

| Setting | Default | Purpose |
| --- | --- | --- |
| `interface` | `awg0` | AmneziaWG interface to monitor |
| `container` | — | Docker container running AmneziaWG |
| `hosts` | `false` | Track destination IPs |
| `interval` | `15` | Polling interval in seconds, from 1 to 60 |
| `retention_days` | `30` | Days of SQLite history to keep, with a minimum of 7 |
| `db` | `traffic.sqlite3` | SQLite database path, relative to the service state directory or absolute |
| `port` | `8765` | Dashboard port on the VPS |
| `labels` | — | Absolute path to a JSON object mapping VPN addresses or peer public keys to display names |
| `awg_bin` | `awg` | AmneziaWG command |
| `conntrack_bin` | `conntrack` | Conntrack command |
| `conntrack_on_host` | `false` | Use the host's conntrack in the AWG container's network namespace |
| `resolve_hostnames` | `false` | Resolve destination hostnames and group recognized services |
| `capture_metadata` | `false` | Observe client DNS and visible TLS and QUIC server names |
| `tcpdump_bin` | `tcpdump` | Host packet capture command |
| `clients_table` | — | Path to Amnezia's client names table |

For manual operation on the VPS, run `python3 main.py --config settings.json`. Use `python3 main.py --help` to see the command-line options.

## Code layout

| File | Responsibility |
| --- | --- |
| `main.py` | Settings, HTTP routes, and process startup |
| `collector.py` | AWG polling and counter deltas |
| `hosts.py` | Conntrack snapshots and destination attribution |
| `capture.py`, `wire_names.py` | AWG metadata capture and DNS, TLS and QUIC name parsing |
| `storage.py` | SQLite schema, writes, and retention |
| `reports.py` | Time-range validation, chart buckets, and rankings |
| `dashboard/` | Interface, translations, and chart rendering |
| `deploy.sh` | VPS installation and updates through systemd |

## License

[MIT](LICENSE)
