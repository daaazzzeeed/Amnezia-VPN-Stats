import { hostColors } from "./colors.js";
import { byId, legendLabel, reportCell, shareIndicator } from "./dom.js";
import { destinationName, evidenceName, formatBytes, formatDuration, formatNumber, text } from "./language.js";

function destinationRow(service, chartHosts, hostBytes, isSelected) {
  const color = hostColors[chartHosts.indexOf(service.name)] || "#65758e";
  const row = document.createElement("tr");
  row.setAttribute("role", "row");
  const chartLink = document.createElement("button");
  chartLink.type = "button";
  chartLink.className = "name-button";
  chartLink.dataset.chartDestination = service.name;
  chartLink.setAttribute("aria-pressed", isSelected);
  chartLink.title = text("showOnChart");
  chartLink.append(legendLabel(destinationName(service.name), color));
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
  for (const direction of ["download", "upload"]) {
    const volume = service.legacy && !service.download && !service.upload
      ? "—" : formatBytes(service[direction]);
    reportCell(row, volume, direction + "-cell", direction);
  }
  reportCell(row, formatBytes(service.bytes), "ranking-total", "totalShort");
  reportCell(row, shareIndicator(service.bytes, hostBytes, color), "", "share");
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
  byId("ranking-table").hidden = !hasResults;
  byId("ranking-empty").hidden = hasResults;
  const empty = ranking.search ? "noDestinationsFound" : hosts_enabled ? "noHosts" : "enableHosts";
  byId("ranking-empty").textContent = text(empty);
  byId("ranking-legacy").hidden = !report.stats.host.legacy;

  const groups = chart_groups[direction];
  const rows = services.map((service) => {
    const selected = mode === "hosts" && chartFocus === service.name;
    return destinationRow(service, groups, host_bytes, selected);
  });
  const body = byId("ranking-rows");
  const focused = document.activeElement?.dataset.chartDestination;
  body.replaceChildren(...rows);
  if (focused !== undefined) {
    [...body.querySelectorAll("button")].find((button) => button.dataset.chartDestination === focused)
      ?.focus({ preventScroll: true });
  }
  byId("ranking-pages").hidden = !hasResults;
  byId("ranking-prev").disabled = ranking.page <= 1;
  byId("ranking-next").disabled = ranking.page >= ranking.pages;
  const offset = (ranking.page - 1) * ranking.size;
  const range = formatNumber(offset + 1) + "–" + formatNumber(offset + services.length);
  const count = range + " " + text("ofResults") + " " + formatNumber(ranking.entries);
  const summary = byId("ranking-count");
  if (summary.textContent !== count) summary.textContent = count;
}
