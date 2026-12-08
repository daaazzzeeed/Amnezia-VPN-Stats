# Amnezia-VPN-Stats

Lightweight Python service and web dashboard for monitoring AmneziaWG on a Linux VPS. It collects per-client traffic counters, identifies destination services and hostnames when available, and stores minute-level history in SQLite.

## Dashboard

- Switch between Overview, Clients, Destinations, and Diagnostics. The client and time range are in the toolbar on every view. Table sorting and the destination search sit above their results.
- Your browser remembers the client, time range, search, sorting, and chart options after a reload. Each view also has its own URL fragment, so browser Back and Forward work between views.
- Rank the top 10 clients by total, incoming, or outgoing traffic. Each row shows both directions and the client's share of total AWG traffic in the selected period. Selecting a client opens its report.
- Plot all clients together or drill down into one client's traffic. Incoming and outgoing traffic have separate positive scales. The trend line is a weighted moving average over observed intervals.
- Select a preset from 15 minutes to 7 days, enter a rolling duration, or choose a start and end time.
- Search destinations by service, hostname, or IP and rank them by bytes or active time. Select a destination to plot it on the timeline.
- Check sampling, peak minute rates, new flows, and how destination names were identified. Choose English or Russian in the sidebar.
- On phones, rankings display as cards with both traffic directions, totals, and shares visible at once.

## Install on a VPS

The deployment script requires systemd, Git, Bash, Python 3.10 or newer, and `flock` from util-linux. AmneziaWG must already be running on the VPS or in a Docker container.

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

The optional Caddy proxy publishes the dashboard at `/monitor/` on TCP port 443. Caddy obtains and renews the domain's Let's Encrypt certificate using TLS-ALPN. The Python service listens on loopback and handles sign-in and sessions.

Add `"auth_db": "/var/lib/amnezia-vpn-stats/auth.sqlite3"` to your existing `settings.json`. Set the initial password and deploy the dashboard before enabling the proxy.

```sh
sudo python3 main.py --auth-db /var/lib/amnezia-vpn-stats/auth.sqlite3 --set-password
sudo ./deploy.sh settings.json
```

Point the domain's DNS record at the VPS. Install Caddy at `/opt/amnezia-vpn-stats-web/bin/caddy`, the supplied `deploy/Caddyfile` in `/etc/amnezia-vpn-stats-web/`, and `deploy/amnezia-vpn-stats-web.service` in `/etc/systemd/system/`. In `/etc/amnezia-vpn-stats-web/settings`, set `DASHBOARD_DOMAIN` to the hostname. Set `DASHBOARD_PORT` if the dashboard uses a port other than 8765.

```ini
DASHBOARD_DOMAIN=dashboard.example.com
```

Open TCP port 443 and run the following commands.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now amnezia-vpn-stats-web
```

If updating a Basic Auth installation, set up the dashboard password before replacing the Caddy configuration and unit. After replacing them, run `sudo systemctl restart amnezia-vpn-stats-web` to activate the browser sign-in form.

To migrate an IP-based proxy, replace the `DASHBOARD_IP` setting with `DASHBOARD_DOMAIN`, install the new Caddyfile, and restart `amnezia-vpn-stats-web`.

Open `https://dashboard.example.com/monitor/` on your domain and sign in. The site root redirects to `/monitor/`. Each device stays signed in for up to 14 days. Open **Access** in the dashboard to change the password or sign out. Changing the password signs out other sessions. To recover access, install `deploy/amnezia-dashboard-password` in `/usr/local/sbin/` with mode 0755 and run `sudo amnezia-dashboard-password`. The recovery command prompts for a new password and ends all sessions.

### Update

Run these commands on the VPS from the same checkout.

```sh
git pull --ff-only
sudo ./deploy.sh
```

To apply proxy configuration changes for an existing HTTPS deployment, install the new Caddyfile and restart the proxy.

```sh
sudo install -m 0644 deploy/Caddyfile /etc/amnezia-vpn-stats-web/Caddyfile
sudo systemctl restart amnezia-vpn-stats-web
```

The installed configuration lives at `/etc/amnezia-vpn-stats/settings.json`. The default database lives at `/var/lib/amnezia-vpn-stats/traffic.sqlite3`. The installer reuses both on updates. To replace settings, pass the path to a new JSON file. To keep using an existing SQLite database from a manual installation, set `db` to its absolute path before deployment.

## Screenshots

The screenshots use sample traffic.

### Traffic overview

![English overview with the client and time range toolbar, section navigation, and the shared client timeline](docs/screenshots/overview.png)

### Client ranking

![Russian Clients view with a six-hour range and a ranking sorted by outgoing traffic](docs/screenshots/client.png)

### Custom time range

![English range picker with start and end date fields and an option for a rolling window](docs/screenshots/custom-range.png)

### Phone

<img src="docs/screenshots/mobile-sign-in.png" alt="Dashboard sign-in screen on a phone" width="260"> <img src="docs/screenshots/mobile-clients.png" alt="Clients ranked in cards on a phone" width="260">

## Destination tracking

Set `"hosts": true` in the JSON settings to collect IPv4 and IPv6 destinations. This requires `conntrack` and `net.netfilter.nf_conntrack_acct=1` in the network namespace where traffic from the VPN clients is tracked.

With a Docker installation, you can use `conntrack` from the host by setting `"conntrack_on_host": true`. Install `conntrack`, `nsenter`, and `sysctl` on the host. The collector enters the AWG container's network namespace and enables byte accounting when that namespace changes. With `conntrack_on_host` disabled, the collector runs `conntrack` inside the container.

Set `"resolve_hostnames": true` to look up reverse DNS records for destination IPs. With `"capture_metadata": true`, the collector also observes DNS requests and matching responses on the AWG interface, as well as visible server names from TCP TLS and QUIC v1/v2 Initial handshakes. Install `tcpdump`, `python3-dpkt` and `python3-cryptography` on Debian or Ubuntu to use this option. Packet data is inspected in memory. The database stores hostnames, their source and aggregate byte counts.

The collector looks for TLS and QUIC server names, plain HTTP Host, and the WhatsApp Noise handshake. It also matches a client's observed DNS replies, including HTTPS/SVCB address hints, to new connections. Reverse DNS and dedicated service networks provide fallback names. A transient reverse DNS error is retried sooner than a confirmed missing PTR record.

The report checks nearby connections for traffic with a bare IP or a shared infrastructure PTR. It uses TLS, QUIC, or HTTP evidence for the same client and IP from up to 15 minutes before or 3 minutes after the sample. It requires agreement across the window and either a matching name within one minute or observations in two distinct minutes. To refine a shared PTR, the application must belong to that provider. These estimates are marked **Related connections**.

Encrypted DNS and encrypted ClientHello can limit identification. Short flows can fall between conntrack snapshots, so destination totals can differ from the AWG counters. The client ranking uses the AWG counters and always includes the whole selected period, even when viewing an individual client. All traffic directions are from the client's perspective. Historical destination records with a single byte counter appear in **Total**. Traffic uses decimal units, with 1 MB equal to 1,000,000 bytes.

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
| `auth_db` | — | Separate SQLite database for the dashboard password and sessions |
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
| `main.py`, `vpn_stats/app.py` | Entry point and worker startup |
| `vpn_stats/settings.py`, `vpn_stats/web.py` | Configuration and HTTP routes |
| `vpn_stats/auth.py` | Dashboard password and session storage |
| `vpn_stats/collector.py`, `vpn_stats/awg.py`, `vpn_stats/conntrack.py` | AWG and conntrack collection |
| `vpn_stats/capture.py`, `vpn_stats/packets.py`, `vpn_stats/protocols/` | Packet capture and metadata parsing |
| `vpn_stats/observations.py`, `vpn_stats/resolver.py` | Match names to flows and look up reverse DNS |
| `vpn_stats/services.py`, `vpn_stats/data/` | Apply and maintain domain and service network rules |
| `vpn_stats/storage.py` | SQLite schema, writes, and retention |
| `vpn_stats/reports.py`, `vpn_stats/destination_report.py`, `vpn_stats/periods.py` | Time ranges, chart data, and rankings |
| `dashboard/` | Interface, charts, rankings, and translations |
| `deploy.sh` | VPS installation and updates through systemd |

To add a service, edit `vpn_stats/data/domains.json`. A domain matches itself and its subdomains. A more specific domain takes precedence. Put address ranges owned by a single service in `vpn_stats/data/networks.json`.

## License

[MIT](LICENSE)
