import { formatNumber, text } from "./language.js";

export function byId(id) {
  return document.getElementById(id);
}

export function setButtons(container, attribute, value) {
  for (const button of container.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", button.dataset[attribute] === value);
  }
}

export function legendLabel(name, color) {
  const element = document.createElement("span");
  element.className = "series-label";
  element.style.setProperty("--series", color);
  const swatch = document.createElement("i");
  swatch.setAttribute("aria-hidden", "true");
  element.append(swatch, document.createTextNode(name));
  return element;
}

export function shareIndicator(bytes, total, color) {
  const percent = total ? 100 * bytes / total : 0;
  const indicator = document.createElement("span");
  indicator.className = "share";
  const track = document.createElement("span");
  track.className = "share-track";
  track.style.setProperty("--series", color);
  track.setAttribute("aria-hidden", "true");
  const fill = document.createElement("i");
  fill.style.width = `${percent}%`;
  track.append(fill);
  indicator.append(track, document.createTextNode(`${formatNumber(percent)}%`));
  return indicator;
}

export function reportCell(row, content, className = "", labelKey = "") {
  const cell = row.insertCell();
  cell.setAttribute("role", "cell");
  cell.className = className;
  if (labelKey) {
    const label = document.createElement("span");
    label.className = "mobile-cell-label";
    label.setAttribute("aria-hidden", "true");
    label.textContent = text(labelKey);
    cell.append(label);
  }
  cell.append(content);
  return cell;
}
