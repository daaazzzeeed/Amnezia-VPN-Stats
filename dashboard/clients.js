import { clientColors } from "./colors.js";
import { byId, legendLabel, setButtons, shareIndicator } from "./dom.js";
import { clientName, formatBytes, formatNumber, text } from "./language.js";

const clientList = byId("client-list");
const topClientCount = 10;
let clientSignature = "";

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
    detail.textContent = address.split(",", 1)[0].trim().split("/", 1)[0];
    detail.title = address;
    label.append(detail);
  }
  button.append(icon, label);
  return button;
}

export function renderClients(clients, selected) {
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
  setButtons(clientList, "client", selected);
}

function clientTrafficRow(client, position, color, total, selected) {
  const row = document.createElement("tr");
  row.classList.toggle("selected-client", client.id === selected);
  row.insertCell().textContent = formatNumber(position);

  const button = document.createElement("button");
  button.type = "button";
  button.className = "name-button";
  button.dataset.clientTraffic = client.id;
  if (client.id === selected) button.setAttribute("aria-current", "true");
  button.append(legendLabel(clientName(client), color));
  row.insertCell().append(button);

  for (const direction of ["download", "upload"]) {
    const cell = row.insertCell();
    cell.className = direction + "-cell";
    cell.textContent = formatBytes(client[direction]);
  }
  row.insertCell().textContent = formatBytes(client.bytes);
  row.insertCell().append(shareIndicator(client.bytes, total, color));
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
    [...body.querySelectorAll("button")].find((button) => button.dataset.clientTraffic === focused)?.focus();
  }
  byId("client-ranking-table").hidden = !rows.length;
  byId("client-ranking-empty").hidden = Boolean(rows.length);
  const controls = byId("client-sort");
  controls.hidden = !rows.length;
  setButtons(controls, "clientSort", sort);
}
