import { renderChart } from "./chart-renderer.js";
import { clientColors, downloadColor, hostColors, trendColor, uploadColor } from "./colors.js";
import { byId, legendLabel, setButtons } from "./dom.js";
import { clientName, destinationName, formatBytes, formatDuration, formatRange, text } from "./language.js";

const noVolume = { download: 0, upload: 0, legacy: 0 };

function clientGroups(report) {
  const ids = new Set(report.series.flatMap((point) => Object.keys(point.peers)));
  const clients = new Map(report.clients.map((client) => [client.id, client]));
  const colors = clientColors(report.clients, ids);
  const groups = [];
  for (const [key, color] of colors) {
    if (!ids.has(key)) continue;
    const client = clients.get(key);
    groups.push({ key, color, label: client ? clientName(client) : key.slice(0, 8) });
  }
  return groups;
}

export class TrafficChart {
  constructor() {
    this.canvas = byId("traffic-chart");
    this.marker = byId("chart-marker");
    this.empty = byId("chart-empty");
    this.tooltip = byId("tooltip");
    this.hover = -1;
    this.report = null;

    this.canvas.addEventListener("pointermove", (event) => this.movePointer(event));
    this.canvas.addEventListener("pointerleave", () => this.clearTooltip());
    this.canvas.addEventListener("blur", () => this.clearTooltip());
    this.canvas.addEventListener("keydown", (event) => this.moveWithKeys(event));
    new ResizeObserver(() => this.redraw()).observe(this.canvas);
  }

  update(report, { mode, direction, client }) {
    this.report = report;
    this.direction = direction;
    if (client && mode === "clients") mode = "hosts";
    if (mode === "hosts" && !report.chart_hosts.length) mode = "all";
    this.byClient = mode === "clients";
    this.byHost = mode === "hosts";
    this.groups = [];
    if (this.byClient) this.groups = clientGroups(report);
    if (this.byHost) {
      this.groups = report.chart_groups[direction].map((key, index) => ({
        key, label: destinationName(key), color: hostColors[index],
      }));
    }
    this.samples = report.series.map((point) => {
      const volumes = this.volumes(point);
      const observed = this.byHost
        ? volumes.some((volume) => volume.download > 0 || volume.upload > 0)
        : point.observed;
      return { volumes, observed, legacy: volumes.some((volume) => volume.legacy > 0) };
    });
    this.lanes = direction === "both" ? ["download", "upload"] : [direction];
    if (direction === "both" && this.samples.some((sample) => sample.legacy)) this.lanes.push("legacy");
    byId("chart-frame").dataset.lanes = this.lanes.length;

    const dates = formatRange(report.start, report.end);
    const step = text("step") + " " + formatDuration(report.step);
    const description = [dates, step];
    if (this.byHost && !report.chart_focus) description.push(text("topFour"));
    byId("chart-meta").textContent = description.join(" · ");

    const hasData = this.samples.some((sample) => this.hasData(sample));
    this.empty.hidden = hasData;
    this.empty.textContent = text(this.byHost && direction !== "both" ? "noDirectionalData" : "noData");

    const chartMode = byId("chart-mode");
    chartMode.querySelector('[data-mode="clients"]').hidden = Boolean(client);
    chartMode.querySelector('[data-mode="hosts"]').disabled = !report.chart_hosts.length;
    byId("clear-chart-focus").hidden = !this.byHost || !report.chart_focus;
    setButtons(chartMode, "mode", mode);
    setButtons(byId("direction"), "direction", direction);

    let legend;
    if (this.byHost || this.byClient) {
      legend = this.groups.map(({ label, color }) => legendLabel(label, color));
    } else {
      legend = [];
      if (direction !== "upload") legend.push(legendLabel(text("download"), downloadColor));
      if (direction !== "download") legend.push(legendLabel(text("upload"), uploadColor));
    }
    if (hasData) {
      const trend = legendLabel(text("trafficTrend"), trendColor);
      trend.classList.add("trend-label");
      legend.push(trend);
    }
    byId("legend").replaceChildren(...legend);

    const notes = [];
    if (direction === "both" && hasData) notes.push(text("splitDirections"));
    if (this.lanes.includes("legacy")) notes.push(text("legacyChart"));
    const note = byId("chart-direction-note");
    note.textContent = notes.join(" ");
    note.hidden = !notes.length;
    this.redraw();
  }

  volumes(point) {
    if (!this.byHost && !this.byClient) return [{ download: point.download, upload: point.upload, legacy: 0 }];
    const values = this.byClient ? point.peers : point.destinations;
    return this.groups.map(({ key }) => Object.hasOwn(values, key) ? values[key] : noVolume);
  }

  hasData(sample) {
    if (!this.byHost) return sample.observed;
    if (this.direction === "both") return sample.observed || sample.legacy;
    return sample.volumes.some((volume) => volume[this.direction] > 0);
  }

  redraw() {
    if (!this.report) return;
    const colors = this.groups.map((group) => group.color);
    this.plot = renderChart(this.canvas, this.report, this.lanes, this.samples, colors);
    this.updateTooltip();
  }

  addTooltipRow(label, color, values) {
    const row = document.createElement("div");
    row.className = "tooltip-row";
    const amount = document.createElement("span");
    amount.className = "tooltip-values";
    amount.textContent = values;
    row.append(legendLabel(label, color), amount);
    this.tooltip.append(row);
  }

  tooltipVolumes(point, volumes) {
    if (!this.byHost && !this.byClient) {
      if (this.direction !== "upload") {
        this.addTooltipRow(text("download"), downloadColor, formatBytes(point.download));
      }
      if (this.direction !== "download") {
        this.addTooltipRow(text("upload"), uploadColor, formatBytes(point.upload));
      }
      return;
    }

    for (const [index, volume] of volumes.entries()) {
      const parts = [];
      const historicalOnly = volume.legacy && !volume.download && !volume.upload;
      if (this.direction !== "upload" && !historicalOnly) parts.push("↓ " + formatBytes(volume.download));
      if (this.direction !== "download" && !historicalOnly) parts.push("↑ " + formatBytes(volume.upload));
      if (this.direction === "both" && volume.legacy) parts.push(text("legacy") + " " + formatBytes(volume.legacy));
      if (volume.download || volume.upload || volume.legacy) {
        const { label, color } = this.groups[index];
        this.addTooltipRow(label, color, parts.join(" · "));
      }
    }
  }

  updateTooltip() {
    const point = this.report?.series[this.hover];
    const visible = Boolean(point && this.plot && this.empty.hidden);
    this.marker.hidden = this.tooltip.hidden = !visible;
    if (!visible) return;

    const sample = this.samples[this.hover];
    const title = document.createElement("strong");
    title.textContent = formatRange(point.time, point.end);
    this.tooltip.replaceChildren(title);
    if (this.hasData(sample)) this.tooltipVolumes(point, sample.volumes);
    else this.tooltip.append(text("noSample"));

    const { left: plotLeft, right, top, bottom, column } = this.plot;
    const x = plotLeft + this.hover * column;
    this.marker.style.left = x + "px";
    this.marker.style.top = top + "px";
    this.marker.style.height = bottom - top + "px";
    this.marker.style.width = Math.min(column, right - x) + "px";
    const width = this.tooltip.offsetWidth;
    const left = x + 12 + width > this.canvas.clientWidth ? Math.max(0, x - width - 8) : x + 12;
    this.tooltip.style.left = left + "px";
  }

  setHover(index) {
    if (this.hover === index) return;
    this.hover = index;
    this.updateTooltip();
  }

  clearTooltip() {
    this.setHover(-1);
  }

  movePointer(event) {
    if (!this.plot) return;
    const { left, right, column } = this.plot;
    const x = event.clientX - this.canvas.getBoundingClientRect().left;
    if (x < left || x >= right) {
      this.clearTooltip();
      return;
    }
    this.setHover(Math.floor((x - left) / column));
  }

  moveWithKeys(event) {
    if (event.key === "Escape") this.clearTooltip();
    if (!this.report || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const last = this.report.series.length - 1;
    const direction = event.key === "ArrowLeft" ? -1 : 1;
    const next = this.hover < 0 ? (direction < 0 ? last : 0) : this.hover + direction;
    this.setHover(Math.max(0, Math.min(last, next)));
  }
}
