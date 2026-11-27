import { byId, clientName, destinationName, formatBytes, formatClock, formatDuration, formatRange, setButtons, text } from "./language.js";

export const hostColors = ["#9b84fa", "#ee83ba", "#5eadef", "#8298b5"];
const downloadColor = "#86baff";
const uploadColor = "#79dbbf";
const trendColor = "#f2f5ff";
const clientColors = [
  "#9b84fa", "#ee83ba", "#62b8ff", "#62d9b0", "#ffbf75", "#eb7e74",
  "#6cd8e8", "#bdcb77", "#ab9fdc", "#f5986e", "#76a68a", "#d4a1c6",
];
const noVolume = { download: 0, upload: 0, legacy: 0 };

export function legendLabel(name, color) {
  const element = document.createElement("span");
  element.className = "series-label";
  element.style.setProperty("--series", color);
  element.append(document.createElement("i"), document.createTextNode(name));
  return element;
}

function scaleCeiling(volume) {
  if (!volume) return 0;
  const quarter = volume / 4;
  const base = 10 ** Math.floor(Math.log10(quarter));
  const tick = [1, 2, 2.5, 5, 10].find((value) => value * base >= quarter) || 10;
  return tick * base * 4;
}

function clientGroups(report) {
  const ids = new Set(report.series.flatMap((point) => Object.keys(point.peers)));
  const clients = new Map(report.clients.map((client) => [client.id, client]));
  const sortedIds = [...new Set([...clients.keys(), ...ids])].sort();
  return sortedIds.flatMap((key, index) => {
    if (!ids.has(key)) return [];
    const client = clients.get(key);
    const label = client ? clientName(client) : key.slice(0, 8);
    const color = clientColors[index] ?? `hsl(${index * 137.508 % 360} 72% 67%)`;
    return [{ key, label, color }];
  });
}

function trendPoints(points) {
  const weights = [1, 2, 3, 2, 1];
  return points.map(([x], index) => {
    let sum = 0;
    let totalWeight = 0;
    for (let offset = -2; offset <= 2; offset++) {
      const point = points[index + offset];
      if (!point) continue;
      const weight = weights[offset + 2];
      sum += point[1] * weight;
      totalWeight += weight;
    }
    return [x, sum / totalWeight];
  });
}

export class TrafficChart {
  constructor() {
    this.canvas = byId("traffic-chart");
    this.context = this.canvas.getContext("2d");
    this.tooltip = byId("tooltip");
    this.hover = -1;
    this.report = null;

    this.canvas.addEventListener("pointermove", (event) => this.movePointer(event));
    this.canvas.addEventListener("pointerleave", () => this.clearTooltip());
    this.canvas.addEventListener("blur", () => this.clearTooltip());
    this.canvas.addEventListener("keydown", (event) => this.moveWithKeys(event));
    new ResizeObserver(() => this.redraw()).observe(this.canvas);
  }

  update(report, mode, direction) {
    this.report = report;
    this.direction = direction;
    this.byClient = mode === "clients";
    this.byHost = mode === "hosts" && report.chart_hosts.length > 0;
    this.groups = [];
    if (this.byClient) this.groups = clientGroups(report);
    if (this.byHost) {
      this.groups = report.chart_groups[direction].map((key, index) => ({
        key, label: destinationName(key), color: hostColors[index],
      }));
    }
    this.lanes = direction === "both" ? ["download", "upload"] : [direction];
    if (direction === "both" && this.byHost && report.series.some(
      (point) => this.volumes(point).some((value) => value.legacy)
    )) this.lanes.push("legacy");
    byId("chart-frame").dataset.lanes = this.lanes.length;

    const hint = this.byHost && !report.chart_focus ? " · " + text("topFour") : "";
    const dates = formatRange(report.start, report.end);
    byId("chart-meta").textContent = [dates, text("step") + " " + formatDuration(report.step) + hint].join(" · ");
    const hasData = report.series.some((point) => this.hasData(point));
    const empty = byId("chart-empty");
    empty.hidden = hasData;
    empty.textContent = text(this.byHost && direction !== "both" ? "noDirectionalData" : "noData");

    byId("chart-mode").hidden = false;
    byId("chart-mode").querySelector('[data-mode="hosts"]').disabled = !report.chart_hosts.length;
    byId("clear-chart-focus").hidden = !this.byHost || !report.chart_focus;
    byId("direction").hidden = false;
    setButtons(byId("chart-mode"), "mode", mode);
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

  hasData(point) {
    if (!this.byHost) return point.observed;
    return this.volumes(point).some((value) => this.direction === "both"
      ? value.download + value.upload + value.legacy > 0 : value[this.direction] > 0);
  }

  redraw() {
    this.draw();
    this.updateTooltip();
  }

  drawTimeAxis(plot, start, end, width) {
    const ctx = this.context;
    const { left, right, bottom } = plot;
    ctx.font = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#a1adc4";

    const tickCount = width < 510 ? 3 : 5;
    for (let index = 0; index < tickCount; index++) {
      const fraction = index / (tickCount - 1);
      const time = Math.floor((start + (end - start) * fraction) / 60) * 60;
      ctx.textAlign = index === 0 ? "left" : index === tickCount - 1 ? "right" : "center";
      ctx.fillText(formatClock(time, end - start > 86400), left + (right - left) * fraction, bottom + 18);
    }
  }

  drawTrend(points) {
    if (!points.length) return;
    const ctx = this.context;
    const smoothed = trendPoints(points);
    ctx.strokeStyle = trendColor;
    ctx.lineWidth = 1.7;
    ctx.beginPath();
    ctx.moveTo(...smoothed[0]);
    for (let index = 1; index < smoothed.length - 1; index++) {
      const [x, y] = smoothed[index];
      const [nextX, nextY] = smoothed[index + 1];
      ctx.quadraticCurveTo(x, y, (x + nextX) / 2, (y + nextY) / 2);
    }
    if (smoothed.length > 1) {
      ctx.lineTo(...smoothed.at(-1));
      ctx.stroke();
    } else {
      ctx.fillStyle = trendColor;
      ctx.arc(...smoothed[0], 2, 0, 2 * Math.PI);
      ctx.fill();
    }
  }

  drawLane(direction, top, bottom, volumes) {
    const ctx = this.context;
    const { left, right, column } = this.plot;
    const color = direction === "download" ? downloadColor : direction === "upload" ? uploadColor : "#a1adc4";
    const bars = volumes.map((items) => items.map((item) => item[direction] || 0));
    const totals = bars.map((parts) => parts.reduce((sum, value) => sum + value, 0));
    const maximum = scaleCeiling(Math.max(1000, ...totals));
    const height = bottom - top;
    const scale = height / maximum;

    ctx.font = '600 12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.fillStyle = color;
    ctx.fillText(text(direction), left, top - 13);
    ctx.font = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    ctx.textAlign = "right";
    ctx.fillStyle = "#a1adc4";
    const divisions = Math.min(4, Math.max(1, Math.floor(height / 33)));
    for (let index = 0; index <= divisions; index++) {
      const value = maximum * index / divisions;
      const y = bottom - value * scale;
      ctx.strokeStyle = index ? "#263044" : "#49607d";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(left, y);
      ctx.lineTo(right, y);
      ctx.stroke();
      ctx.fillText(index ? formatBytes(value) : "0", left - 10, y);
    }

    let points = [];
    for (const [index, parts] of bars.entries()) {
      const x = left + index * column;
      const width = Math.min(column, right - x);
      let y = bottom;
      for (const [group, value] of parts.entries()) {
        const barHeight = value * scale;
        if (!barHeight) continue;
        ctx.fillStyle = this.groups[group]?.color ?? color;
        ctx.globalAlpha = direction === "legacy" ? 0.55 : 1;
        y -= barHeight;
        ctx.fillRect(x + 1, y, Math.max(0, width - 2), barHeight);
      }
      ctx.globalAlpha = 1;

      const observed = this.byHost
        ? volumes[index].some((item) => direction === "legacy" ? item.legacy > 0 : item.download + item.upload > 0)
        : this.report.series[index].observed;
      if (observed) points.push([x + width / 2, bottom - totals[index] * scale]);
      else {
        this.drawTrend(points);
        points = [];
      }
    }
    this.drawTrend(points);
  }

  draw() {
    if (!this.report) return;
    const { series, start, end, step } = this.report;
    const { width, height } = this.canvas.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
    const ctx = this.context;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    if (!width || !height) return;

    const left = width < 510 ? 66 : 92;
    const right = width - 10;
    const top = 5;
    const bottom = height - 31;
    const column = (right - left) * step / (end - start);
    this.plot = { left, right, top, bottom, column };
    const volumes = series.map((point) => this.volumes(point));
    const gap = 12;
    const laneHeight = (bottom - top - (this.lanes.length - 1) * gap) / this.lanes.length;
    for (const [index, direction] of this.lanes.entries()) {
      const laneTop = top + index * (laneHeight + gap);
      this.drawLane(direction, laneTop + 23, laneTop + laneHeight, volumes);
    }
    this.drawTimeAxis(this.plot, start, end, width);

    if (this.hover >= 0 && this.hover < series.length && byId("chart-empty").hidden) {
      ctx.fillStyle = "#dee5ff25";
      const x = left + this.hover * column;
      ctx.fillRect(x, top, Math.min(column, right - x), bottom - top);
    }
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

  tooltipVolumes(point) {
    if (!this.byHost && !this.byClient) {
      if (this.direction !== "upload") {
        this.addTooltipRow(text("download"), downloadColor, formatBytes(point.download));
      }
      if (this.direction !== "download") {
        this.addTooltipRow(text("upload"), uploadColor, formatBytes(point.upload));
      }
      return;
    }

    for (const [index, volume] of this.volumes(point).entries()) {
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
    const visible = point && this.plot && byId("chart-empty").hidden;
    this.tooltip.hidden = !visible;
    if (!visible) return;

    const title = document.createElement("strong");
    title.textContent = formatRange(point.time, point.end);
    this.tooltip.replaceChildren(title);
    if (this.hasData(point)) this.tooltipVolumes(point);
    else this.tooltip.append(text("noSample"));

    const x = this.plot.left + this.hover * this.plot.column;
    const width = this.tooltip.offsetWidth;
    const left = x + 12 + width > this.canvas.clientWidth ? Math.max(0, x - width - 8) : x + 12;
    this.tooltip.style.left = left + "px";
  }

  setHover(index) {
    if (this.hover === index) return;
    this.hover = index;
    this.redraw();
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
