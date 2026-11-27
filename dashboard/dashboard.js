import { TrafficChart, hostColors, legendLabel } from "./chart.js";
import { renderDiagnostics } from "./diagnostics.js";
import { byId, clientName, destinationName, evidenceName, formatBytes, formatClock, formatDuration, formatNumber,
  preferredLanguage, setButtons, setLanguage, text } from "./language.js";
import { rangePicker } from "./range.js";

const state = {
  period: "24h", custom: null, client: "", sort: "bytes", mode: "hosts",
  direction: "both", report: null, failed: false,
};
const chart = new TrafficChart();
const language = byId("language");
const clientList = byId("client-list");
const periods = byId("periods");
let clientSignature = "";
let pendingRequest;

function clientButton({ id, name, address }) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "client";
  button.dataset.client = id;

  const icon = document.createElement("span");
  icon.className = "client-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = id ? name.trim().charAt(0).toUpperCase() : "▦";

  const label = document.createElement("span");
  const title = document.createElement("strong");
  title.textContent = title.title = name;
  label.append(title);
  if (address) {
    const detail = document.createElement("small");
    detail.textContent = address.split(/[\s,/]+/)[0];
    detail.title = address;
    label.append(detail);
  }
  button.append(icon, label);
  return button;
}

function renderClients(clients) {
  const items = [
    { id: "", name: text("allClients"), address: "" },
    ...clients.map((client) => ({ id: client.id, name: clientName(client), address: client.address })),
  ];
  const signature = JSON.stringify(items);
  if (signature !== clientSignature) {
    clientSignature = signature;
    const focused = document.activeElement?.dataset.client;
    const buttons = items.map(clientButton);
    clientList.replaceChildren(...buttons);
    if (focused !== undefined) buttons.find((button) => button.dataset.client === focused)?.focus();
  }
  byId("client-count").textContent = formatNumber(clients.length);
  setButtons(clientList, "client", state.client);
}

function rankingRow(service, chartHosts, hostBytes) {
  const color = hostColors[chartHosts.indexOf(service.name)] || "#65758e";
  const row = document.createElement("tr");
  const destination = row.insertCell();
  destination.append(legendLabel(destinationName(service.name), color));
  if (service.hostname && service.hostname !== service.name) {
    const hostname = document.createElement("small");
    hostname.className = "destination-hostname";
    hostname.textContent = service.hostname;
    hostname.title = service.hostname;
    destination.append(hostname);
  }
  const sources = document.createElement("small");
  sources.className = "destination-source";
  sources.textContent = service.sources.map(evidenceName).join(" · ");
  destination.append(sources);
  for (const direction of ["download", "upload"]) {
    const cell = row.insertCell();
    cell.className = direction + "-cell";
    cell.textContent = service.legacy && !service.download && !service.upload
      ? "—" : formatBytes(service[direction]);
  }
  row.insertCell().textContent = formatBytes(service.bytes);

  const share = hostBytes ? 100 * service.bytes / hostBytes : 0;
  const content = document.createElement("span");
  content.className = "share";
  const track = document.createElement("span");
  track.className = "share-track";
  track.style.setProperty("--series", color);
  const fill = document.createElement("i");
  fill.style.width = `${share}%`;
  track.append(fill);
  content.append(track, document.createTextNode(`${formatNumber(share)}%`));
  row.insertCell().append(content);
  row.insertCell().textContent = formatDuration(service.active);
  return row;
}

function renderRanking(report) {
  const { services, chart_groups, host_bytes, hosts_enabled } = report;
  const hasHosts = services.length > 0;
  byId("sort").hidden = !hasHosts;
  byId("ranking-table").hidden = !hasHosts;
  byId("ranking-empty").hidden = hasHosts;
  byId("ranking-empty").textContent = text(hosts_enabled ? "noHosts" : "enableHosts");
  byId("ranking-legacy").hidden = !report.stats.host.legacy;
  setButtons(byId("sort"), "sort", state.sort);

  const ranked = [...services].sort((left, right) => right[state.sort] - left[state.sort]
    || right.bytes - left.bytes || left.name.localeCompare(right.name, language.value));
  const groups = chart_groups[state.direction];
  const rows = ranked.slice(0, 10).map((service) => rankingRow(service, groups, host_bytes));
  byId("ranking-rows").replaceChildren(...rows);
}

function renderNotice() {
  const notice = byId("notice");
  const report = state.report;
  const errors = [report?.status.message, report?.host_error].filter(Boolean);
  const message = state.failed ? text("retry") : errors.map(text).join(" ");
  notice.textContent = message;
  notice.hidden = !message;
  notice.classList.toggle("error", Boolean(message));
}

function renderSummary(report, client) {
  byId("page-title").textContent = client ? clientName(client) : text("overview");
  let context = text("allClients");
  if (client) {
    context = client.handshake
      ? `${text("handshake")} · ${formatClock(client.handshake)}`
      : text("noHandshake");
  }
  byId("context").textContent = context;
  byId("active-label").textContent = text(client ? "clientActive" : "clientsActive");
  byId("active").title = text("activeHint");

  let observed = false;
  let download = 0;
  let upload = 0;
  for (const point of report.series) {
    observed ||= point.observed;
    download += point.download;
    upload += point.upload;
  }
  byId("total").textContent = observed ? formatBytes(download + upload) : "—";
  byId("download").textContent = observed ? formatBytes(download) : "—";
  byId("upload").textContent = observed ? formatBytes(upload) : "—";
  byId("active").textContent = observed ? formatDuration(report.active) : "—";
  renderDiagnostics(report, download, upload);
}

function render(report) {
  const { clients, status } = report;
  renderClients(clients);
  renderSummary(report, clients.find((client) => client.id === state.client));

  byId("source").textContent = text(status.ok ? "collectorRunning" : "waitingForAwg");
  byId("updated").textContent = status.updated
    ? `${text("lastSample")} · ${formatClock(status.updated)}` : text("noSamples");
  document.querySelector(".status-dot").classList.toggle("ready", status.ok);

  renderNotice();
  renderRanking(report);
  chart.update(report, state.mode, state.direction);
}

async function refresh() {
  pendingRequest?.abort();
  const request = new AbortController();
  pendingRequest = request;
  const timeout = setTimeout(() => request.abort(), 8000);
  const filter = state.period === "custom" ? state.custom : { period: state.period };
  const query = new URLSearchParams({ ...filter, client: state.client });
  try {
    const response = await fetch(`/api/traffic?${query}`, { signal: request.signal });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const report = await response.json();
    if (pendingRequest !== request) return;
    state.report = report;
    state.failed = false;
    render(report);
  } catch (error) {
    if (pendingRequest === request) {
      state.failed = true;
      renderNotice();
      if (error.name !== "AbortError") console.error(error);
    }
  } finally {
    clearTimeout(timeout);
    if (pendingRequest === request) pendingRequest = undefined;
  }
}

function selectPeriod(period) {
  state.period = period;
  setButtons(periods, "period", period);
  chart.clearTooltip();
  refresh();
}

const openRange = rangePicker((range) => {
  state.custom = range;
  selectPeriod("custom");
});

clientList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-client]");
  if (!button) return;
  state.client = button.dataset.client;
  setButtons(clientList, "client", state.client);
  chart.clearTooltip();
  refresh();
});
periods.addEventListener("click", (event) => {
  const button = event.target.closest("[data-period]");
  if (!button) return;
  if (button.dataset.period === "custom") openRange(state.report, state.custom);
  else selectPeriod(button.dataset.period);
});
byId("chart-mode").addEventListener("click", (event) => {
  const button = event.target.closest("[data-mode]");
  if (!button || !state.report) return;
  chart.clearTooltip();
  state.mode = button.dataset.mode;
  chart.update(state.report, state.mode, state.direction);
});
byId("direction").addEventListener("click", (event) => {
  const button = event.target.closest("[data-direction]");
  if (!button || !state.report) return;
  chart.clearTooltip();
  state.direction = button.dataset.direction;
  chart.update(state.report, state.mode, state.direction);
  renderRanking(state.report);
});
byId("sort").addEventListener("click", (event) => {
  const button = event.target.closest("[data-sort]");
  if (!button || !state.report) return;
  state.sort = button.dataset.sort;
  renderRanking(state.report);
});
language.addEventListener("change", () => {
  setLanguage(language.value);
  if (state.report) render(state.report);
  else renderNotice();
});

language.value = preferredLanguage();
setLanguage(language.value);
refresh();
setInterval(refresh, 15000);
