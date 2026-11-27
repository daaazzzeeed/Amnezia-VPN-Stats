import { byId, formatBytes, formatClock, formatDuration, formatRange, setButtons, text } from "./language.js";

export const hostColors = ["#9b84fa", "#ee83ba", "#5eadef", "#65758e"];
const totalColor = hostColors[0];

export function legendLabel(name, color) {
  const element = document.createElement("span");
  element.className = "series-label";
  element.style.setProperty("--series", color);
  element.append(document.createElement("i"), document.createTextNode(name));
  return element;
}

function scaleCeiling(volume) {
  const unit = 1024 ** Math.floor(Math.log(volume) / Math.log(1024));
  const quarter = volume / unit / 4;
  const base = 10 ** Math.floor(Math.log10(quarter));
  const tick = [1, 2, 2.5, 5, 10].find((value) => value * base >= quarter) || 10;
  return tick * base * unit * 4;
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

  update(report, mode) {
    this.report = report;
    this.byHost = mode === "hosts" && report.chart_hosts.length > 0;
    const hint = this.byHost ? ` · ${text("topFour")}` : "";
    const dates = formatRange(report.start, report.end);
    byId("chart-meta").textContent = `${dates} · ${text("step")} ${formatDuration(report.step)}${hint}`;
    byId("chart-empty").hidden = report.series.some((point) => this.hasData(point));
    byId("chart-mode").hidden = !report.chart_hosts.length;
    setButtons(byId("chart-mode"), "mode", mode);
    const legend = this.byHost
      ? report.chart_hosts.map((name, index) => legendLabel(name, hostColors[index]))
      : [legendLabel(`${text("allTraffic")} (AWG)`, totalColor)];
    byId("legend").replaceChildren(...legend);
    this.redraw();
  }

  hasData(point) {
    return point.observed || (this.byHost && point.services.some(Boolean));
  }

  redraw() {
    this.draw();
    this.updateTooltip();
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
    const left = 75;
    const right = width - 10;
    const top = 12;
    const bottom = height - 31;
    const column = (right - left) * step / (end - start);
    this.plot = { left, right, column };

    const stacks = series.map((point) => this.byHost ? point.services : [point.download + point.upload]);
    const volumes = stacks.map((stack) => stack.reduce((total, bytes) => total + bytes, 0));
    const maximum = scaleCeiling(Math.max(1024, ...volumes));
    ctx.font = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    ctx.fillStyle = "#a1adc4";
    ctx.strokeStyle = "#263044";
    for (let index = 0; index <= 4; index++) {
      const fraction = index / 4;
      const y = top + fraction * (bottom - top);
      ctx.beginPath();
      ctx.moveTo(left, y);
      ctx.lineTo(right, y);
      ctx.stroke();
      ctx.fillText(index === 4 ? "0" : formatBytes(maximum * (1 - fraction)), left - 10, y);
    }

    for (const [index, stack] of stacks.entries()) {
      const x = left + index * column;
      const barWidth = Math.max(0, Math.min(column, right - x) - 2);
      let y = bottom;
      for (const [layer, volume] of stack.entries()) {
        const barHeight = volume * (bottom - top) / maximum;
        ctx.fillStyle = this.byHost ? hostColors[layer] : totalColor;
        y -= barHeight;
        ctx.fillRect(x + 1, y, barWidth, barHeight);
      }
    }

    ctx.fillStyle = "#a1adc4";
    const tickCount = width < 510 ? 3 : 5;
    for (let index = 0; index < tickCount; index++) {
      const fraction = index / (tickCount - 1);
      const time = Math.floor((start + (end - start) * fraction) / 60) * 60;
      ctx.textAlign = index === 0 ? "left" : index === tickCount - 1 ? "right" : "center";
      ctx.fillText(formatClock(time, end - start > 86400), left + (right - left) * fraction, bottom + 18);
    }

    if (this.hover >= 0 && this.hover < series.length && byId("chart-empty").hidden) {
      ctx.fillStyle = "#dee5ff25";
      const x = left + this.hover * column;
      ctx.fillRect(x, top, Math.min(column, right - x), bottom - top);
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

    if (!this.hasData(point)) {
      this.tooltip.append(text("noSample"));
    } else {
      const values = this.byHost
        ? this.report.chart_hosts.map((name, index) => [name, point.services[index], hostColors[index]])
        : [[text("download"), point.download, "#86baff"], [text("upload"), point.upload, "#79dbbf"]];
      for (const [name, value, color] of values) {
        const row = document.createElement("div");
        row.className = "tooltip-row";
        row.append(legendLabel(name, color), document.createTextNode(formatBytes(value)));
        this.tooltip.append(row);
      }
    }

    const x = this.plot.left + this.hover * this.plot.column;
    const width = this.tooltip.offsetWidth;
    const left = x + 12 + width > this.canvas.clientWidth ? Math.max(0, x - width - 8) : x + 12;
    this.tooltip.style.left = `${left}px`;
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
