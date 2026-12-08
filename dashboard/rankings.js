import { clientColors, hostColors } from "./colors.js";
import { byId, legendLabel } from "./dom.js";
import { clientName, destinationName, evidenceName, formatBytes, formatDuration, formatNumber, text } from "./language.js";

const topClientCount = 10;
let clientSignature = "";

function optionLabel(client) {
  const name = clientName(client);
  const address = client.address.split(",", 1)[0].trim().split("/", 1)[0];
  return address && address !== name ? `${name} · ${address}` : name;
}

export function renderClientFilter(clients, selected) {
  const filter = byId("client-filter");
  const items = [
    ["", text("allClients")],
    ...clients.map((client) => [client.id, optionLabel(client)]),
  ];
  if (selected && !clients.some((client) => client.id === selected)) {
    items.push([selected, text("clientUnavailable")]);
  }
  const signature = JSON.stringify(items);
  if (signature !== clientSignature) {
    clientSignature = signature;
    filter.replaceChildren(...items.map(([id, label]) => new Option(label, id)));
  }
  if (filter.value !== selected) filter.value = selected;
  filter.title = filter.selectedOptions[0]?.textContent ?? "";
  filter.disabled = false;
}

function shareIndicator(bytes, total, color) {
  const percent = total ? 100 * bytes / total : 0;
  const indicator = document.createElement("span");
  indicator.className = "share";
  const track = document.createElement("span");
  track.className = "share-track";
  track.style.setProperty("--series", color);
  track.setAttribute("aria-hidden", "true");
  const fill = document.createElement("i");
  fill.style.width = `${percent}%`;
  track.append(fill);
  indicator.append(track, document.createTextNode(`${formatNumber(percent)}%`));
  return indicator;
}

function reportCell(row, content, className = "", labelKey = "") {
  const cell = row.insertCell();
  cell.setAttribute("role", "cell");
  cell.className = className;
  if (labelKey) {
    const label = document.createElement("span");
    label.className = "mobile-cell-label";
    label.setAttribute("aria-hidden", "true");
    label.textContent = text(labelKey);
    cell.append(label);
  }
  cell.append(content);
  return cell;
}


function nameButton(label, color, title) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "name-button";
  button.title = text(title);
  button.append(legendLabel(label, color));
  return button;
}

function trafficCells(row, traffic, total, color, showDirections = true) {
  for (const direction of ["download", "upload"]) {
    const value = showDirections ? formatBytes(traffic[direction]) : "—";
    reportCell(row, value, direction + "-cell", direction);
  }
  reportCell(row, formatBytes(traffic.bytes), "ranking-total", "totalShort");
  reportCell(row, shareIndicator(traffic.bytes, total, color), "", "share");
}

function replaceRows(prefix, rows, linkAttribute) {
  const body = byId(prefix + "-rows");
  const focused = document.activeElement?.dataset[linkAttribute];
  body.replaceChildren(...rows);
  if (focused !== undefined) {
    [...body.querySelectorAll("button")].find((button) => button.dataset[linkAttribute] === focused)
      ?.focus({ preventScroll: true });
  }
  byId(prefix + "-table").hidden = !rows.length;
  byId(prefix + "-empty").hidden = Boolean(rows.length);
}

function clientTrafficRow(client, position, color, total, selected) {
  const row = document.createElement("tr");
  row.setAttribute("role", "row");
  row.classList.toggle("selected-client", client.id === selected);
  reportCell(row, formatNumber(position), "ranking-position");

  const button = nameButton(clientName(client), color, "showClientReport");
  button.dataset.clientTraffic = client.id;
  if (client.id === selected) button.setAttribute("aria-current", "true");
  reportCell(row, button, "ranking-name");
  trafficCells(row, client, total, color);
  return row;
}

export function renderClientRanking(report, sort, selected) {
  const ranking = report.client_ranking;
  const total = ranking.reduce((sum, client) => sum + client.bytes, 0);
  const colors = clientColors(report.clients, ranking.map((client) => client.id));
  const ranked = [...ranking].sort((left, right) => right[sort] - left[sort] || right.bytes - left.bytes);
  const rows = ranked.slice(0, topClientCount).map((client, index) =>
    clientTrafficRow(client, index + 1, colors.get(client.id), total, selected));
  replaceRows("client-ranking", rows, "clientTraffic");
  const controls = byId("client-sort");
  controls.disabled = !rows.length;
  controls.value = sort;
}

function destinationRow(service, chartHosts, hostBytes, isSelected) {
  const color = hostColors[chartHosts.indexOf(service.name)] || "#65758e";
  const row = document.createElement("tr");
  row.setAttribute("role", "row");
  const chartLink = nameButton(destinationName(service.name), color, "showOnChart");
  chartLink.dataset.chartDestination = service.name;
  chartLink.setAttribute("aria-pressed", isSelected);
  const destination = reportCell(row, chartLink, "ranking-name");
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
  const showDirections = !service.legacy || Boolean(service.download || service.upload);
  trafficCells(row, service, hostBytes, color, showDirections);
  reportCell(row, formatDuration(service.active), "ranking-activity", "activity");
  return row;
}

export function renderDestinations(report, { search, sort, direction, mode, chartFocus }) {
  const { services, ranking, chart_groups, host_bytes, hosts_enabled } = report;
  const hasHosts = report.stats.host.destinations > 0;
  const hasResults = services.length > 0;
  const sortControl = byId("sort");
  sortControl.disabled = !hasHosts;
  sortControl.value = sort;
  byId("destination-search").disabled = !hasHosts && !search;
  const empty = ranking.search ? "noDestinationsFound" : hosts_enabled ? "noHosts" : "enableHosts";
  byId("ranking-empty").textContent = text(empty);
  byId("ranking-legacy").hidden = !report.stats.host.legacy;

  const groups = chart_groups[direction];
  const rows = services.map((service) => {
    const selected = mode === "hosts" && chartFocus === service.name;
    return destinationRow(service, groups, host_bytes, selected);
  });
  replaceRows("ranking", rows, "chartDestination");
  byId("ranking-pages").hidden = !hasResults;
  byId("ranking-prev").disabled = ranking.page <= 1;
  byId("ranking-next").disabled = ranking.page >= ranking.pages;
  const offset = (ranking.page - 1) * ranking.size;
  const range = formatNumber(offset + 1) + "–" + formatNumber(offset + services.length);
  const count = range + " " + text("ofResults") + " " + formatNumber(ranking.entries);
  const summary = byId("ranking-count");
  if (summary.textContent !== count) summary.textContent = count;
}
