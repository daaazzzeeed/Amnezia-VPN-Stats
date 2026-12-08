import { TrafficChart } from "./chart.js";
import { renderDiagnostics } from "./diagnostics.js";
import { byId } from "./dom.js";
import { loadFilters, saveFilters } from "./filters.js";
import { renderInsights } from "./insights.js";
import { clientName, formatBytes, formatClock, formatDuration, preferredLanguage, setLanguage, text } from "./language.js";
import { renderClientFilter, renderClientRanking, renderDestinations } from "./rankings.js";
import { periodPicker } from "./range.js";

const sectionTitles = {
  overview: "overview",
  clients: "clients",
  insights: "insights",
  destinations: "topHosts",
  diagnostics: "diagnostics",
};

const filters = loadFilters();
const chart = new TrafficChart();
const language = byId("language");
const accountLink = byId("account-link");
const clientFilter = byId("client-filter");
const destinationSearch = byId("destination-search");
const navigation = byId("section-nav").querySelectorAll("[data-section]");
const panels = document.querySelectorAll("[data-view]");
let section;
let report = null;
let failed = false;
let pendingRequest;
let searchTimeout;
let lastRefresh = 0;
let lastInsightsQuery = "";

function changeFilters(values) {
  Object.assign(filters, values);
  saveFilters(filters);
}

function renderNotice() {
  const notice = byId("notice");
  const errors = [report?.status.message, report?.host_error].filter(Boolean);
  const message = failed && section !== "insights" ? text("retry") : errors.map(text).join(" ");
  notice.textContent = message;
  notice.hidden = !message;
}

function renderHeading(client) {
  const showClient = section === "overview" && Boolean(client);
  byId("page-title").textContent = showClient ? clientName(client) : text(sectionTitles[section]);
  const context = byId("context");
  context.hidden = !showClient;
  if (showClient) {
    context.textContent = client.handshake
      ? `${text("handshake")} · ${formatClock(client.handshake)}`
      : text("noHandshake");
  }
}

function trafficTotals(series) {
  const totals = { observed: false, download: 0, upload: 0 };
  for (const point of series) {
    totals.observed ||= point.observed;
    totals.download += point.download;
    totals.upload += point.upload;
  }
  return totals;
}

function renderOverview(client) {
  const { observed, download, upload } = trafficTotals(report.series);
  byId("active-label").textContent = text(client ? "clientActive" : "clientsActive");
  byId("active").title = text("activeHint");
  byId("total").textContent = observed ? formatBytes(download + upload) : "—";
  byId("download").textContent = observed ? formatBytes(download) : "—";
  byId("upload").textContent = observed ? formatBytes(upload) : "—";
  byId("active").textContent = observed ? formatDuration(report.active) : "—";
  chart.update(report, filters);
}

function renderPage() {
  const insights = section === "insights";
  const client = report?.clients.find((entry) => entry.id === filters.client);
  renderHeading(client);
  renderNotice();
  byId("report-loading").hidden = insights || Boolean(report) || failed;
  for (const panel of panels) panel.hidden = panel.dataset.view !== section || (!report && !insights);
  if (insights) renderInsights({ report, loading: !report && !failed, failed, onSelectClient: selectClient, scope: lastInsightsQuery });
  if (!report) {
    clientFilter.options[0].textContent = text(filters.client ? "loading" : "allClients");
    return;
  }

  renderClientFilter(report.clients, filters.client);
  accountLink.hidden = !report.auth_enabled;
  const { status } = report;
  byId("source").textContent = text(status.ok ? "collectorRunning" : "waitingForAwg");
  byId("updated").textContent = status.updated
    ? `${text("lastSample")} · ${formatClock(status.updated)}` : text("noSamples");
  document.querySelector(".status-dot").classList.toggle("ready", status.ok);

  if (section === "overview") renderOverview(client);
  else if (section === "clients") renderClientRanking(report, filters.clientSort, filters.client);
  else if (section === "destinations") renderDestinations(report, filters);
  else if (section === "diagnostics") {
    const { download, upload } = trafficTotals(report.series);
    renderDiagnostics(report, download, upload);
  }
}

function showSection(moveFocus = false) {
  const previous = section;
  const requestedSection = location.hash.slice(1);
  section = Object.hasOwn(sectionTitles, requestedSection) ? requestedSection : "overview";
  const reportChanged = previous && (previous === "insights") !== (section === "insights");
  if (reportChanged) {
    report = null;
    failed = false;
  }
  accountLink.href = "account" + location.hash;
  for (const link of navigation) {
    if (link.dataset.section === section) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  chart.clearTooltip();
  renderPage();
  if (reportChanged) refresh();
  if (moveFocus) {
    window.scrollTo(0, 0);
    byId("page-title").focus({ preventScroll: true });
  }
}

async function refresh() {
  clearTimeout(searchTimeout);
  pendingRequest?.abort();
  lastRefresh = Date.now();
  const request = new AbortController();
  pendingRequest = request;
  const timeout = setTimeout(() => request.abort(), 20000);
  const range = filters.period === "custom" ? filters.custom : { period: filters.period };
  const insights = section === "insights";
  const search = filters.search;
  const options = insights ? { tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" } : {
    search, sort: filters.sort, page: filters.page, destination: filters.chartFocus,
  };
  const query = new URLSearchParams({ ...range, client: filters.client, ...options }).toString();
  if (insights && query !== lastInsightsQuery) {
    lastInsightsQuery = query;
    report = null;
    failed = false;
    renderPage();
  }
  try {
    const response = await fetch(`api/${insights ? "insights" : "traffic"}?${query}`, { signal: request.signal });
    if (response.status === 401) {
      location.replace("login" + location.hash);
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const latest = await response.json();
    if (pendingRequest !== request || (!insights && filters.search !== search)) return;
    if (filters.client && latest.status.ok && !latest.clients.some((client) => client.id === filters.client)) {
      changeFilters({ client: "", chartFocus: "", page: 1 });
      refresh();
      return;
    }
    report = latest;
    if (!insights && filters.page !== report.ranking.page) changeFilters({ page: report.ranking.page });
    failed = false;
    renderPage();
  } catch (error) {
    if (pendingRequest === request) {
      failed = true;
      renderPage();
      if (error.name !== "AbortError") console.error(error);
    }
  } finally {
    clearTimeout(timeout);
    if (pendingRequest === request) pendingRequest = undefined;
  }
}

const renderPeriod = periodPicker((period, custom = filters.custom) => {
  changeFilters({ period, custom, page: 1 });
  renderPeriod(filters.period, filters.custom);
  chart.clearTooltip();
  refresh();
}, () => report, () => filters.custom);

function selectClient(id) {
  if (filters.client === id) return;
  changeFilters({ client: id, chartFocus: "", page: 1 });
  clientFilter.value = id;
  chart.clearTooltip();
  refresh();
}

window.addEventListener("hashchange", () => showSection(true));
clientFilter.addEventListener("change", () => selectClient(clientFilter.value));
byId("client-ranking-rows").addEventListener("click", (event) => {
  const button = event.target.closest("[data-client-traffic]");
  if (!button) return;
  selectClient(button.dataset.clientTraffic);
  location.hash = "overview";
});
byId("client-sort").addEventListener("change", (event) => {
  changeFilters({ clientSort: event.target.value });
  if (report) renderClientRanking(report, filters.clientSort, filters.client);
});
for (const [id, filter] of [["chart-mode", "mode"], ["direction", "direction"]]) {
  byId(id).addEventListener("change", (event) => {
    changeFilters({ [filter]: event.target.value });
    chart.clearTooltip();
    if (report) chart.update(report, filters);
  });
}
byId("sort").addEventListener("change", (event) => {
  changeFilters({ sort: event.target.value, page: 1 });
  refresh();
});
destinationSearch.addEventListener("input", () => {
  changeFilters({ search: destinationSearch.value.trim(), page: 1 });
  clearTimeout(searchTimeout);
  searchTimeout = setTimeout(refresh, 250);
});
byId("ranking-prev").addEventListener("click", () => {
  if (filters.page <= 1) return;
  changeFilters({ page: filters.page - 1 });
  refresh();
});
byId("ranking-next").addEventListener("click", () => {
  if (filters.page >= report.ranking.pages) return;
  changeFilters({ page: filters.page + 1 });
  refresh();
});
byId("ranking-rows").addEventListener("click", (event) => {
  const button = event.target.closest("[data-chart-destination]");
  if (!button) return;
  changeFilters({ chartFocus: button.dataset.chartDestination, mode: "hosts" });
  location.hash = "overview";
  refresh();
});
byId("clear-chart-focus").addEventListener("click", () => {
  changeFilters({ chartFocus: "" });
  chart.clearTooltip();
  refresh();
});
language.addEventListener("change", () => {
  setLanguage(language.value);
  renderPeriod(filters.period, filters.custom);
  renderPage();
});

language.value = preferredLanguage();
setLanguage(language.value);
renderPeriod(filters.period, filters.custom);
destinationSearch.value = filters.search;
showSection();
refresh();
setInterval(() => {
  if (pendingRequest || document.hidden) return;
  const slowRefresh = section === "insights" || (report && report.end - report.start >= 7 * 86400);
  if (slowRefresh && !failed && Date.now() - lastRefresh < 60000) return;
  refresh();
}, 15000);
