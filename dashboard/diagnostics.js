import { byId } from "./dom.js";
import { evidenceName, formatBytes, formatClock, formatDuration, formatNumber, formatRate, text } from "./language.js";

const sources = ["tls", "quic", "http", "protocol", "dns", "related", "network", "ptr", "ip"];
const captureLabels = {
  listening: "captureListening",
  waiting: "captureWaiting",
  disabled: "captureDisabled",
  error: "captureError",
};

function rows(id, entries) {
  byId(id).replaceChildren(...entries.map(([label, value]) => {
    const row = document.createElement("div");
    const term = document.createElement("dt");
    term.textContent = label;
    const description = document.createElement("dd");
    description.textContent = value;
    row.append(term, description);
    return row;
  }));
}

function timeOf(timestamp) {
  return timestamp ? formatClock(timestamp) : "—";
}

function trafficShare(bytes, total) {
  if (!total) return "—";
  return formatBytes(bytes) + " · " + formatNumber(100 * bytes / total) + "%";
}

export function renderDiagnostics(report, download, upload) {
  const { stats, capture, flow_status, status } = report;
  const tracked = stats.host;
  const observedSeconds = stats.observed_minutes * 60;
  const pair = (incoming, outgoing, seconds) => seconds
    ? formatRate(8 * incoming / seconds) + " / " + formatRate(8 * outgoing / seconds) : "—";

  rows("period-stats", [
    [text("observedMinutes"), formatNumber(stats.observed_minutes)],
    [text("activePeers"), formatNumber(stats.active_clients)],
    [text("trackedAddresses"), formatNumber(tracked.addresses)],
    [text("newFlows"), report.hosts_enabled && (!tracked.legacy || tracked.download + tracked.upload)
      ? formatNumber(tracked.flows) : "—"],
    [text("averageRate"), pair(download, upload, observedSeconds)],
    [text("peakRate"), pair(stats.peak_download, stats.peak_upload, observedSeconds ? 60 : 0)],
  ]);

  rows("attribution-stats", [
    [text("trackedTraffic"), report.hosts_enabled ? formatBytes(report.host_bytes) : "—"],
    [text("identifiedTraffic"), trafficShare(tracked.identified, report.host_bytes)],
    ...sources.map((source) => [evidenceName(source), trafficShare(tracked.sources[source] || 0, report.host_bytes)]),
  ]);

  rows("collector-stats", [
    [text("sampleFrequency"), formatDuration(report.sample_interval)],
    [text("awgSample"), timeOf(status.updated)],
    [text("conntrackSample"), timeOf(flow_status.updated)],
    [text("visibleFlows"), flow_status.updated ? formatNumber(flow_status.active) : "—"],
    [text("metadataCapture"), text(captureLabels[capture.state])],
    [text("latestPacket"), timeOf(capture.last_packet)],
  ]);

  const counters = byId("capture-counters");
  counters.hidden = capture.state === "disabled";
  if (!counters.hidden) {
    const counts = ["dns", "tls", "quic", "http", "protocol"].map((source) =>
      evidenceName(source) + " " + formatNumber(capture[source] || 0));
    if (capture.hidden) counts.push(text("hiddenSni") + " " + formatNumber(capture.hidden));
    counters.textContent = text("captureEvents") + " · " + counts.join(" · ");
  }
  byId("diagnostics").hidden = false;
}
