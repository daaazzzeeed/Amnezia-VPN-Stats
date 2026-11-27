import { byId, destinationName, formatBytes, formatClock, formatDuration, formatRange, setButtons, text } from "./language.js";

export const hostColors = ["#9b84fa", "#ee83ba", "#5eadef", "#8298b5"];
const downloadColor = "#86baff";
const uploadColor = "#79dbbf";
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
    this.byHost = mode === "hosts" && report.chart_hosts.length > 0;
    this.groups = this.byHost ? report.chart_groups[direction] : [];

    const hint = this.byHost && !report.chart_focus ? " · " + text("topFour") : "";
    const dates = formatRange(report.start, report.end);
    byId("chart-meta").textContent = [dates, text("step") + " " + formatDuration(report.step) + hint].join(" · ");
    const hasData = report.series.some((point) => this.hasData(point));
    const empty = byId("chart-empty");
    empty.hidden = hasData;
    empty.textContent = text(this.byHost && direction !== "both" ? "noDirectionalData" : "noData");

    byId("chart-mode").hidden = !report.chart_hosts.length;
    byId("clear-chart-focus").hidden = !this.byHost || !report.chart_focus;
    byId("direction").hidden = false;
    setButtons(byId("chart-mode"), "mode", mode);
    setButtons(byId("direction"), "direction", direction);

    let legend;
    if (this.byHost) {
      legend = this.groups.map((name, index) => legendLabel(destinationName(name), hostColors[index]));
    } else {
      legend = [];
      if (direction !== "upload") legend.push(legendLabel(text("download"), downloadColor));
      if (direction !== "download") legend.push(legendLabel(text("upload"), uploadColor));
    }
    byId("legend").replaceChildren(...legend);

    const notes = [];
    if (direction === "both" && hasData) notes.push(text("splitDirections"));
    if (direction === "both" && this.byHost && report.stats.host.legacy) notes.push(text("legacyChart"));
    const note = byId("chart-direction-note");
    note.textContent = notes.join(" ");
    note.hidden = !notes.length;
    this.redraw();
  }

  volumes(point) {
    if (!this.byHost) return [{ download: point.download, upload: point.upload, legacy: 0 }];
    return this.groups.map((name) => Object.hasOwn(point.destinations, name) ? point.destinations[name] : noVolume);
  }

  hasData(point) {
    if (!this.byHost) return point.observed;
    return this.volumes(point).some((value) => this.direction === "both"
      ? value.download + value.upload + value.legacy > 0 : value[this.direction] > 0);
  }

  bars(point) {
    const above = [];
    const below = [];
    for (const [index, volume] of this.volumes(point).entries()) {
      const color = hostColors[index];
      if (this.direction !== "upload") {
        above.push([volume.download, this.byHost ? color : downloadColor, 1]);
      }
      if (this.direction === "both") {
        above.push([volume.legacy, color, 0.3]);
        below.push([volume.upload, this.byHost ? color : uploadColor, 0.84]);
      } else if (this.direction === "upload") {
        above.push([volume.upload, this.byHost ? color : uploadColor, 1]);
      }
    }
    return { above, below };
  }

  redraw() {
    this.draw();
    this.updateTooltip();
  }

  drawAxes(plot, start, end, width) {
    const ctx = this.context;
    const { left, right, top, bottom, baseline, positive, negative, scale } = plot;
    ctx.font = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    ctx.fillStyle = "#a1adc4";

    function tick(value, y, negativeTick = false) {
      ctx.strokeStyle = value ? "#263044" : "#49607d";
      ctx.beginPath();
      ctx.moveTo(left, y);
      ctx.lineTo(right, y);
      ctx.stroke();
      const label = value ? (negativeTick ? "−" : "") + formatBytes(value) : "0";
      ctx.fillText(label, left - 10, y);
    }

    tick(0, baseline);
    for (const [maximum, sign] of [[positive, -1], [negative, 1]]) {
      if (!maximum) continue;
      const divisions = Math.min(4, Math.max(1, Math.floor(maximum * scale / 34)));
      for (let index = 1; index <= divisions; index++) {
        const value = maximum * index / divisions;
        const y = Math.max(top, Math.min(bottom, baseline + value * scale * sign));
        tick(value, y, sign > 0);
      }
    }

    const tickCount = width < 510 ? 3 : 5;
    for (let index = 0; index < tickCount; index++) {
      const fraction = index / (tickCount - 1);
      const time = Math.floor((start + (end - start) * fraction) / 60) * 60;
      ctx.textAlign = index === 0 ? "left" : index === tickCount - 1 ? "right" : "center";
      ctx.fillText(formatClock(time, end - start > 86400), left + (right - left) * fraction, bottom + 18);
    }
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

    const bars = series.map((point) => this.bars(point));
    function maximum(side) {
      return Math.max(0, ...bars.map((entry) => entry[side].reduce((total, [bytes]) => total + bytes, 0)));
    }

    const left = width < 510 ? 66 : 92;
    const right = width - 10;
    const top = 12;
    const bottom = height - 31;
    const column = (right - left) * step / (end - start);
    const highest = maximum("above");
    const lowest = maximum("below");
    const positive = scaleCeiling(highest || (!lowest ? 1000 : 0));
    const negative = lowest ? scaleCeiling(Math.max(lowest, highest / 7)) : 0;
    const scale = (bottom - top) / (positive + negative);
    const baseline = top + positive * scale;
    this.plot = { left, right, top, bottom, column, positive, negative, baseline, scale };
    this.drawAxes(this.plot, start, end, width);

    for (const [index, { above, below }] of bars.entries()) {
      const x = left + index * column;
      const barWidth = Math.max(0, Math.min(column, right - x) - 2);
      for (const [parts, sign] of [[above, -1], [below, 1]]) {
        let y = baseline;
        for (const [value, color, alpha] of parts) {
          if (!value) continue;
          const barHeight = value * scale;
          ctx.fillStyle = color;
          ctx.globalAlpha = alpha;
          const next = y + sign * barHeight;
          ctx.fillRect(x + 1, Math.min(y, next), barWidth, barHeight);
          y = next;
        }
      }
    }
    ctx.globalAlpha = 1;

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
    if (!this.byHost) {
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
      this.addTooltipRow(destinationName(this.groups[index]), hostColors[index], parts.join(" · "));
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
