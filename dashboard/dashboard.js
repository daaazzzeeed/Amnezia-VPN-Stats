import { TrafficChart } from "./chart.js";
import { renderClientRanking, renderClients } from "./clients.js";
import { renderDestinations } from "./destinations.js";
import { renderDiagnostics } from "./diagnostics.js";
import { byId, setButtons } from "./dom.js";
import { clientName, formatBytes, formatClock, formatDuration, preferredLanguage, setLanguage, text } from "./language.js";
import { rangePicker } from "./range.js";

const state = {
  period: "24h",
  custom: null,
  client: "",
  sort: "bytes",
  clientSort: "bytes",
  mode: "clients",
  direction: "both",
  search: "",
  page: 1,
  chartFocus: "",
  report: null,
  failed: false,
};
const chart = new TrafficChart();
const language = byId("language");
const clientList = byId("client-list");
const periods = byId("periods");
const destinationSearch = byId("destination-search");
let pendingRequest;
let searchTimeout;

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
  renderClients(clients, state.client);
  renderClientRanking(report, state.clientSort, state.client);
  renderSummary(report, clients.find((client) => client.id === state.client));

  byId("source").textContent = text(status.ok ? "collectorRunning" : "waitingForAwg");
  byId("updated").textContent = status.updated
    ? `${text("lastSample")} · ${formatClock(status.updated)}` : text("noSamples");
  document.querySelector(".status-dot").classList.toggle("ready", status.ok);

  renderNotice();
  renderDestinations(report, state);
  chart.update(report, state.mode, state.direction);
}

async function refresh() {
  clearTimeout(searchTimeout);
  pendingRequest?.abort();
  const request = new AbortController();
  pendingRequest = request;
  const timeout = setTimeout(() => request.abort(), 8000);
  const filter = state.period === "custom" ? state.custom : { period: state.period };
  const search = state.search;
  const query = new URLSearchParams({
    ...filter, client: state.client, search, sort: state.sort, page: state.page, destination: state.chartFocus,
  });
  try {
    const response = await fetch(`/api/traffic?${query}`, { signal: request.signal });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const report = await response.json();
    if (pendingRequest !== request || state.search !== search) return;
    state.report = report;
    state.page = report.ranking.page;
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
  state.page = 1;
  setButtons(periods, "period", period);
  chart.clearTooltip();
  refresh();
}

const openRange = rangePicker((range) => {
  state.custom = range;
  selectPeriod("custom");
});

function selectClient(id) {
  if (state.client !== id) state.chartFocus = "";
  state.client = id;
  if (state.client && state.mode === "clients") state.mode = "hosts";
  state.page = 1;
  setButtons(clientList, "client", state.client);
  chart.clearTooltip();
  refresh();
}

function focusHeading(id) {
  const heading = byId(id);
  heading.focus({ preventScroll: true });
  heading.scrollIntoView({ block: "start" });
}

clientList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-client]");
  if (button) selectClient(button.dataset.client);
});
byId("client-ranking-rows").addEventListener("click", (event) => {
  const button = event.target.closest("[data-client-traffic]");
  if (!button) return;
  selectClient(button.dataset.clientTraffic);
  focusHeading("page-title");
});
byId("client-sort").addEventListener("click", (event) => {
  const button = event.target.closest("[data-client-sort]");
  if (!button || !state.report) return;
  state.clientSort = button.dataset.clientSort;
  renderClientRanking(state.report, state.clientSort, state.client);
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
  if (state.mode === "clients" && state.client) {
    state.client = "";
    state.page = 1;
    setButtons(clientList, "client", "");
    refresh();
    return;
  }
  chart.update(state.report, state.mode, state.direction);
  renderDestinations(state.report, state);
});
byId("direction").addEventListener("click", (event) => {
  const button = event.target.closest("[data-direction]");
  if (!button || !state.report) return;
  chart.clearTooltip();
  state.direction = button.dataset.direction;
  chart.update(state.report, state.mode, state.direction);
  renderDestinations(state.report, state);
});
byId("sort").addEventListener("click", (event) => {
  const button = event.target.closest("[data-sort]");
  if (!button || !state.report) return;
  state.sort = button.dataset.sort;
  state.page = 1;
  setButtons(byId("sort"), "sort", state.sort);
  refresh();
});
destinationSearch.addEventListener("input", () => {
  state.search = destinationSearch.value.trim();
  state.page = 1;
  clearTimeout(searchTimeout);
  searchTimeout = setTimeout(refresh, 250);
});
byId("ranking-prev").addEventListener("click", () => {
  if (state.page <= 1) return;
  state.page -= 1;
  refresh();
});
byId("ranking-next").addEventListener("click", () => {
  if (state.page >= state.report.ranking.pages) return;
  state.page += 1;
  refresh();
});
byId("ranking-rows").addEventListener("click", (event) => {
  const button = event.target.closest("[data-chart-destination]");
  if (!button) return;
  state.chartFocus = state.chartFocus === button.dataset.chartDestination && state.mode === "hosts"
    ? "" : button.dataset.chartDestination;
  state.mode = "hosts";
  chart.clearTooltip();
  refresh();
  focusHeading("chart-title");
});
byId("clear-chart-focus").addEventListener("click", () => {
  state.chartFocus = "";
  chart.clearTooltip();
  refresh();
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
