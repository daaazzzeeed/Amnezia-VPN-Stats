import { clientColors } from "./colors.js";
import { byId, legendLabel, reportCell, shareIndicator } from "./dom.js";
import { clientName, formatBytes, formatNumber, text } from "./language.js";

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

function clientTrafficRow(client, position, color, total, selected) {
  const row = document.createElement("tr");
  row.setAttribute("role", "row");
  row.classList.toggle("selected-client", client.id === selected);
  reportCell(row, formatNumber(position), "ranking-position");

  const button = document.createElement("button");
  button.type = "button";
  button.className = "name-button";
  button.dataset.clientTraffic = client.id;
  button.title = text("showClientReport");
  if (client.id === selected) button.setAttribute("aria-current", "true");
  button.append(legendLabel(clientName(client), color));
  reportCell(row, button, "ranking-name");

  for (const direction of ["download", "upload"]) {
    reportCell(row, formatBytes(client[direction]), direction + "-cell", direction);
  }
  reportCell(row, formatBytes(client.bytes), "ranking-total", "totalShort");
  reportCell(row, shareIndicator(client.bytes, total, color), "", "share");
  return row;
}

export function renderClientRanking(report, sort, selected) {
  const ranking = report.client_ranking;
  const total = ranking.reduce((sum, client) => sum + client.bytes, 0);
  const colors = clientColors(report.clients, ranking.map((client) => client.id));
  const ranked = [...ranking].sort((left, right) => right[sort] - left[sort] || right.bytes - left.bytes);
  const rows = ranked.slice(0, topClientCount).map((client, index) =>
    clientTrafficRow(client, index + 1, colors.get(client.id), total, selected));
  const focused = document.activeElement?.dataset.clientTraffic;
  const body = byId("client-ranking-rows");
  body.replaceChildren(...rows);
  if (focused !== undefined) {
    [...body.querySelectorAll("button")].find((button) => button.dataset.clientTraffic === focused)
      ?.focus({ preventScroll: true });
  }
  byId("client-ranking-table").hidden = !rows.length;
  byId("client-ranking-empty").hidden = Boolean(rows.length);
  const controls = byId("client-sort");
  controls.disabled = !rows.length;
  controls.value = sort;
}
