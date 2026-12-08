export function byId(id) {
  return document.getElementById(id);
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
