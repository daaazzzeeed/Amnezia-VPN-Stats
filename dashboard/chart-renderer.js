import { downloadColor, neutralColor, trendColor, uploadColor } from "./colors.js";
import { formatBytes, formatClock, text } from "./language.js";

const axisFont = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
const axisColor = "#49607d";
const gridColor = "#263044";
const laneColors = { download: downloadColor, upload: uploadColor, legacy: neutralColor };
const trendWeights = [1, 2, 3, 2, 1];

function scaleCeiling(volume) {
  const quarter = volume / 4;
  const magnitude = 10 ** Math.floor(Math.log10(quarter));
  const multiplier = [1, 2, 2.5, 5, 10].find((value) => value * magnitude >= quarter);
  return multiplier * magnitude * 4;
}

function drawTimeAxis(context, plot, start, end, width) {
  const { left, right, bottom } = plot;
  context.font = axisFont;
  context.textBaseline = "middle";
  context.fillStyle = neutralColor;

  const ticks = width < 510 ? 3 : 5;
  const showDate = end - start > 86400;
  for (let index = 0; index < ticks; index++) {
    const fraction = index / (ticks - 1);
    const timestamp = Math.floor((start + (end - start) * fraction) / 60) * 60;
    const x = left + (right - left) * fraction;
    context.textAlign = index === 0 ? "left" : index === ticks - 1 ? "right" : "center";
    context.fillText(formatClock(timestamp, showDate), x, bottom + 18);
  }
}

function drawVolumeAxis(context, plot, lane, maximum) {
  const { left, right } = plot;
  const { top, bottom, direction } = lane;
  const height = bottom - top;
  context.font = "600 " + axisFont;
  context.textBaseline = "middle";
  context.textAlign = "left";
  context.fillStyle = laneColors[direction];
  context.fillText(text(direction), left, top - 13);
  context.font = axisFont;
  context.textAlign = "right";
  context.fillStyle = neutralColor;

  const divisions = Math.min(4, Math.max(1, Math.floor(height / 33)));
  for (let index = 0; index <= divisions; index++) {
    const fraction = index / divisions;
    const y = bottom - height * fraction;
    context.strokeStyle = index ? gridColor : axisColor;
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(left, y);
    context.lineTo(right, y);
    context.stroke();
    context.fillText(index ? formatBytes(maximum * fraction) : "0", left - 10, y);
  }
}

function smoothPoints(points) {
  return points.map(([x], index) => {
    let sum = 0;
    let totalWeight = 0;
    for (const [position, weight] of trendWeights.entries()) {
      const neighbor = points[index + position - 2];
      if (!neighbor) continue;
      sum += neighbor[1] * weight;
      totalWeight += weight;
    }
    return [x, sum / totalWeight];
  });
}

function drawTrend(context, points) {
  if (!points.length) return;
  const smoothed = smoothPoints(points);
  context.beginPath();
  if (smoothed.length === 1) {
    context.fillStyle = trendColor;
    context.arc(...smoothed[0], 2, 0, 2 * Math.PI);
    context.fill();
    return;
  }

  context.strokeStyle = trendColor;
  context.lineWidth = 1.7;
  context.moveTo(...smoothed[0]);
  for (let index = 1; index < smoothed.length - 1; index++) {
    const [x, y] = smoothed[index];
    const [nextX, nextY] = smoothed[index + 1];
    context.quadraticCurveTo(x, y, (x + nextX) / 2, (y + nextY) / 2);
  }
  context.lineTo(...smoothed.at(-1));
  context.stroke();
}

function drawLane(context, plot, lane, samples, colors) {
  const { left, right, column } = plot;
  const { top, bottom, direction } = lane;
  const bars = samples.map(({ volumes }) => volumes.map((volume) => volume[direction] || 0));
  const totals = bars.map((parts) => parts.reduce((sum, value) => sum + value, 0));
  const maximum = scaleCeiling(Math.max(1000, ...totals));
  const scale = (bottom - top) / maximum;
  const inset = column > 3 ? 1 : 0;
  drawVolumeAxis(context, plot, lane, maximum);

  let points = [];
  for (const [index, parts] of bars.entries()) {
    const x = left + index * column;
    const width = Math.min(column, right - x);
    let y = bottom;
    context.globalAlpha = direction === "legacy" ? 0.55 : 1;
    for (const [group, value] of parts.entries()) {
      if (!value) continue;
      const height = value * scale;
      y -= height;
      context.fillStyle = colors[group] ?? laneColors[direction];
      context.fillRect(x + inset, y, Math.max(0, width - inset * 2), height);
    }
    context.globalAlpha = 1;

    const sample = samples[index];
    const observed = direction === "legacy" ? sample.legacy : sample.observed;
    if (observed) {
      points.push([x + width / 2, bottom - totals[index] * scale]);
    } else {
      drawTrend(context, points);
      points = [];
    }
  }
  drawTrend(context, points);
}

export function renderChart(canvas, range, directions, samples, colors) {
  const { width, height } = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const context = canvas.getContext("2d");
  context.setTransform(ratio, 0, 0, ratio, 0, 0);

  const left = width < 510 ? 66 : 92;
  const right = width - 10;
  const top = 5;
  const bottom = height - 31;
  if (right <= left || bottom <= top) return null;

  const { start, end, step } = range;
  const column = (right - left) * step / (end - start);
  const plot = { left, right, top, bottom, column };
  const gap = 12;
  const laneHeight = (bottom - top - (directions.length - 1) * gap) / directions.length;
  for (const [index, direction] of directions.entries()) {
    const laneTop = top + index * (laneHeight + gap);
    const lane = { top: laneTop + 23, bottom: laneTop + laneHeight, direction };
    drawLane(context, plot, lane, samples, colors);
  }
  drawTimeAxis(context, plot, start, end, width);
  return plot;
}
