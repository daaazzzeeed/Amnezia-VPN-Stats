"use strict";

const byId = (id) => document.getElementById(id);
const chart = byId("traffic-chart");
const tooltip = byId("tooltip");
const ctx = chart.getContext("2d");
const colors = ["#9b84fa", "#ee83ba", "#5eadef", "#65758e"];
const totalColor = "#9b84fa";
const timeFormat = new Intl.DateTimeFormat("ru", { hour: "2-digit", minute: "2-digit" });
const dateFormat = new Intl.DateTimeFormat("ru", { day: "numeric", month: "short" });
const dateTimeFormat = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "short" });
const numberFormat = new Intl.NumberFormat("ru", { maximumFractionDigits: 1 });
const state = { period: "24h", custom: null, client: "", sort: "bytes", mode: "hosts", data: null, hover: -1 };
const rangeDialog = byId("range-dialog");
let rangeMode = "relative";
let requestId = 0;
let clientSignature = "";
let geometry;

function formatBytes(bytes) {
  if (bytes === 0) return "0 Б";
  const units = ["Б", "КиБ", "МиБ", "ГиБ", "ТиБ"];
  const power = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${numberFormat.format(bytes / (1024 ** power))} ${units[power]}`;
}

function formatDuration(seconds) {
  if (!seconds) return "0 мин";
  if (seconds < 60) return `${seconds} с`;
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (!hours) return `${minutes} мин`;
  return minutes ? `${hours} ч ${minutes} мин` : `${hours} ч`;
}

function label(name, color) {
  const element = document.createElement("span");
  element.className = "series-label";
  element.style.setProperty("--series", color);
  const dot = document.createElement("i");
  element.append(dot, document.createTextNode(name));
  return element;
}

function setButtons(container, attribute, value) {
  for (const button of container.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", button.dataset[attribute] === value);
  }
}

function renderClients(clients) {
  const list = byId("client-list");
  const signature = JSON.stringify(clients.map(({ id, name, address }) => [id, name, address]));
  if (signature !== clientSignature) {
    clientSignature = signature;
    const selected = list.contains(document.activeElement) ? document.activeElement.dataset.client : null;
    const items = [{ id: "", name: "Все клиенты", address: "" }, ...clients];
    list.replaceChildren(...items.map(({ id, name, address }) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "client";
      button.dataset.client = id;
      const icon = document.createElement("span");
      icon.className = "client-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = id ? name.trim().charAt(0).toUpperCase() : "▦";
      const copy = document.createElement("span");
      const title = document.createElement("strong");
      title.textContent = name;
      title.title = name;
      copy.append(title);
      if (address) {
        const detail = document.createElement("small");
        detail.textContent = address.split(/[\s,]/)[0].split("/")[0];
        detail.title = address;
        copy.append(detail);
      }
      button.append(icon, copy);
      return button;
    }));
    if (selected !== null) [...list.children].find((button) => button.dataset.client === selected)?.focus();
  }
  byId("client-count").textContent = clients.length;
  setButtons(list, "client", state.client);
}

function renderRanking() {
  const { services, chart_hosts, host_bytes } = state.data;
  byId("sort").hidden = byId("ranking-table").hidden = !services.length;
  byId("ranking-empty").hidden = Boolean(services.length);
  setButtons(byId("sort"), "sort", state.sort);
  const ranked = [...services].sort((left, right) => right[state.sort] - left[state.sort]
    || left.name.localeCompare(right.name)).slice(0, 10);
  const rows = ranked.map((service) => {
    const color = colors[chart_hosts.indexOf(service.name)] || "#65758e";
    const row = document.createElement("tr");
    row.insertCell().append(label(service.name, color));
    row.insertCell().textContent = formatBytes(service.bytes);
    const share = row.insertCell();
    const shareValue = host_bytes ? 100 * service.bytes / host_bytes : 0;
    const content = document.createElement("span");
    content.className = "share";
    const track = document.createElement("span");
    track.className = "share-track";
    track.style.setProperty("--series", color);
    const fill = document.createElement("i");
    fill.style.width = `${shareValue}%`;
    track.append(fill);
    content.append(track, document.createTextNode(`${numberFormat.format(shareValue)}%`));
    share.append(content);
    row.insertCell().textContent = formatDuration(service.active);
    return row;
  });
  byId("ranking-rows").replaceChildren(...rows);
}

function notice(message, error = false) {
  const element = byId("notice");
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

function render(data) {
  const { clients, series, demo, status, host_error, hosts_enabled } = data;
  const client = clients.find((item) => item.id === state.client);
  renderClients(clients);
  byId("page-title").textContent = client?.name || "Обзор трафика";
  byId("context").textContent = client
    ? (client.handshake ? `Последний handshake в ${timeFormat.format(client.handshake * 1000)}` : "Handshake ещё не наблюдался")
    : "Все клиенты";
  byId("active-label").textContent = client ? "Активность клиента" : "Активность клиентов";
  byId("source").textContent = demo ? "Деморежим" : status.ok ? "Сборщик AWG работает" : "Ожидание данных AWG";
  byId("updated").textContent = demo ? "Пример отчёта" : status.updated
    ? `Последний замер в ${timeFormat.format(status.updated * 1000)}` : "Замеров ещё нет";
  document.querySelector(".status-dot").classList.toggle("ready", !demo && status.ok);
  notice(demo ? "Деморежим · пример трафика по сервисам и IP назначения"
    : [status.message, host_error].filter(Boolean).join(" "), !demo);
  const observed = series.some((point) => point.observed);
  const download = series.reduce((sum, point) => sum + point.download, 0);
  const upload = series.reduce((sum, point) => sum + point.upload, 0);
  byId("total").textContent = observed ? formatBytes(download + upload) : "—";
  byId("download").textContent = observed ? formatBytes(download) : "—";
  byId("upload").textContent = observed ? formatBytes(upload) : "—";
  byId("active").textContent = observed ? formatDuration(data.active) : "—";
  byId("active").title = "Сумма интервалов, в которых менялись счётчики клиентов";
  byId("ranking-title").textContent = demo ? "Топ сервисов и хостов" : "Топ IP назначения";
  byId("resource-column").textContent = demo ? "Сервис или хост" : "IP назначения";
  byId("ranking-note").textContent = demo ? "За выбранный период" : "Доля от трафика в снимках conntrack";
  byId("ranking-empty").textContent = hosts_enabled || demo ? "За этот период трафик по хостам не найден."
    : "Для сбора IP назначения запусти монитор с параметром --hosts.";
  renderRanking();
  renderChart();
}

function chartByHost() {
  return state.mode === "hosts" && state.data.chart_hosts.length > 0;
}

function renderChart() {
  const { start, end, step, series, demo, chart_hosts } = state.data;
  const byHost = chartByHost();
  const range = dateTimeFormat.formatRange(start * 1000, end * 1000);
  const hint = byHost && !demo ? " · до 4 IP по трафику" : "";
  byId("chart-meta").textContent = `${range} · шаг ${formatDuration(step)}${hint}`;
  byId("chart-empty").hidden = series.some((point) => point.observed || (byHost && point.services.some(Boolean)));
  byId("chart-mode").hidden = !chart_hosts.length;
  setButtons(byId("chart-mode"), "mode", state.mode);
  byId("legend").replaceChildren(...(byHost
    ? chart_hosts.map((name, index) => label(name, colors[index]))
    : [label(demo ? "Весь трафик" : "Весь трафик AWG", totalColor)]));
  draw();
}

function scaleCeiling(raw) {
  const unit = 1024 ** Math.floor(Math.log(raw) / Math.log(1024));
  const quarter = raw / unit / 4;
  const base = 10 ** Math.floor(Math.log10(quarter));
  const tick = [1, 2, 2.5, 5, 10].find((value) => value * base >= quarter) || 10;
  return tick * base * unit * 4;
}

function draw() {
  if (!state.data) return;
  const { series, start, end, step } = state.data;
  const byHost = chartByHost();
  const { width, height } = chart.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  chart.width = Math.round(width * ratio);
  chart.height = Math.round(height * ratio);
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  if (!width || !height) return;
  const stack = (point) => byHost ? point.services : [point.download + point.upload];
  const top = 12;
  const bottom = height - 31;
  const left = 75;
  const right = width - 10;
  const maximum = scaleCeiling(Math.max(1024, ...series.map((point) => stack(point).reduce((a, b) => a + b, 0))));
  const column = (right - left) * step / (end - start);
  geometry = { left, right, column };
  ctx.font = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
  ctx.textBaseline = "middle";
  ctx.textAlign = "right";
  for (let index = 0; index <= 4; index++) {
    const value = maximum * (1 - index / 4);
    const y = top + index * (bottom - top) / 4;
    ctx.strokeStyle = "#263044";
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(right, y);
    ctx.stroke();
    ctx.fillStyle = "#a1adc4";
    ctx.fillText(value ? formatBytes(value) : "0", left - 10, y);
  }
  for (const [index, point] of series.entries()) {
    if (!point.observed && !(byHost && point.services.some(Boolean))) continue;
    let y = bottom;
    const x = left + index * column;
    for (const [layer, value] of stack(point).entries()) {
      const barHeight = value * (bottom - top) / maximum;
      ctx.fillStyle = byHost ? colors[layer] : totalColor;
      ctx.fillRect(x + 1, y - barHeight, Math.max(0, Math.min(column, right - x) - 2), barHeight);
      y -= barHeight;
    }
  }
  ctx.fillStyle = "#a1adc4";
  const tickCount = width < 510 ? 3 : 5;
  for (let index = 0; index < tickCount; index++) {
    const fraction = index / (tickCount - 1);
    const time = Math.floor((start + (end - start) * fraction) / 60) * 60000;
    ctx.textAlign = index === 0 ? "left" : index === tickCount - 1 ? "right" : "center";
    ctx.fillText((end - start > 86400 ? dateFormat : timeFormat).format(time),
      left + (right - left) * fraction, bottom + 18);
  }
  if (state.hover >= 0) {
    ctx.fillStyle = "#dee5ff25";
    const x = left + state.hover * column;
    ctx.fillRect(x, top, Math.min(column, right - x), bottom - top);
  }
}

function showTooltip(index) {
  const { data } = state;
  if (!data || !geometry || !byId("chart-empty").hidden || !data.series[index]) return;
  state.hover = index;
  const point = data.series[index];
  const byHost = chartByHost();
  const title = document.createElement("strong");
  title.textContent = dateTimeFormat.formatRange(point.time * 1000, point.end * 1000);
  tooltip.replaceChildren(title);
  if (!point.observed && !(byHost && point.services.some(Boolean))) {
    tooltip.append(document.createTextNode("Нет замера"));
  } else {
    const values = byHost
      ? data.chart_hosts.map((name, layer) => [name, point.services[layer], colors[layer]])
      : [["Скачано", point.download, "#86baff"], ["Отправлено", point.upload, "#79dbbf"]];
    for (const [name, value, color] of values) {
      const row = document.createElement("div");
      row.className = "tooltip-row";
      row.append(label(name, color), document.createTextNode(formatBytes(value)));
      tooltip.append(row);
    }
  }
  tooltip.hidden = false;
  const x = geometry.left + index * geometry.column;
  const horizontal = x + 12 + tooltip.offsetWidth > chart.clientWidth
    ? Math.max(0, x - tooltip.offsetWidth - 8) : x + 12;
  tooltip.style.left = `${horizontal}px`;
  draw();
}

function clearTooltip() {
  if (state.hover < 0) return;
  state.hover = -1;
  tooltip.hidden = true;
  draw();
}

async function refresh(resetTooltip = false) {
  const current = ++requestId;
  if (resetTooltip) clearTooltip();
  const filter = state.period === "custom" ? state.custom : { period: state.period };
  const query = new URLSearchParams({ ...filter, client: state.client });
  try {
    const response = await fetch(`/api/traffic?${query}`, { signal: AbortSignal.timeout(8000) });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (current !== requestId) return;
    state.data = data;
    render(data);
    if (state.hover >= 0) showTooltip(state.hover);
  } catch {
    if (current === requestId) notice("Дашборд не смог обновить данные. Повторим автоматически.", true);
  }
}

function localInputValue(timestamp) {
  const date = new Date(timestamp * 1000);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}

function selectRangeMode(mode) {
  rangeMode = mode;
  setButtons(byId("range-modes"), "range", mode);
  const relative = mode === "relative";
  byId("relative-range").hidden = !relative;
  byId("absolute-range").hidden = relative;
  byId("range-timezone").hidden = relative;
  byId("range-amount").disabled = !relative;
  byId("range-error").hidden = true;
}

function openRange() {
  const end = state.data?.end ?? Math.floor(Date.now() / 60000) * 60;
  const start = state.data?.start ?? end - 86400;
  byId("range-start").value = localInputValue(start);
  byId("range-end").value = localInputValue(end);
  byId("range-timezone").textContent = `Часовой пояс браузера · ${dateTimeFormat.resolvedOptions().timeZone}`;
  selectRangeMode(state.custom?.start !== undefined ? "absolute" : "relative");
  rangeDialog.showModal();
}

function applyRange(event) {
  event.preventDefault();
  const error = byId("range-error");
  let filter;
  let message;
  if (rangeMode === "relative") {
    const amount = byId("range-amount").valueAsNumber;
    const duration = amount * Number(byId("range-unit").value);
    if (!Number.isSafeInteger(amount) || amount <= 0 || duration > Math.ceil(Date.now() / 60000) * 60) {
      message = "Укажи целую положительную длительность в пределах поддерживаемых дат.";
    }
    filter = { duration };
  } else {
    const start = Date.parse(byId("range-start").value) / 1000;
    const end = Date.parse(byId("range-end").value) / 1000;
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || start >= end || end > 253402300740) {
      message = "Укажи начало и конец. Конец должен быть позже начала.";
    }
    filter = { start, end };
  }
  if (message) {
    error.textContent = message;
    error.hidden = false;
    return;
  }
  state.custom = filter;
  state.period = "custom";
  setButtons(byId("periods"), "period", state.period);
  rangeDialog.close();
  refresh(true);
}

byId("client-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-client]");
  if (!button) return;
  state.client = button.dataset.client;
  setButtons(byId("client-list"), "client", state.client);
  refresh(true);
});
byId("periods").addEventListener("click", (event) => {
  const button = event.target.closest("[data-period]");
  if (!button) return;
  if (button.dataset.period === "custom") {
    openRange();
    return;
  }
  state.period = button.dataset.period;
  setButtons(byId("periods"), "period", state.period);
  refresh(true);
});
byId("range-modes").addEventListener("click", (event) => {
  const button = event.target.closest("[data-range]");
  if (button) selectRangeMode(button.dataset.range);
});
byId("range-form").addEventListener("submit", applyRange);
byId("cancel-range").addEventListener("click", () => rangeDialog.close());
byId("chart-mode").addEventListener("click", (event) => {
  const button = event.target.closest("[data-mode]");
  if (!button || !state.data) return;
  clearTooltip();
  state.mode = button.dataset.mode;
  renderChart();
});
byId("sort").addEventListener("click", (event) => {
  const button = event.target.closest("[data-sort]");
  if (!button || !state.data) return;
  state.sort = button.dataset.sort;
  renderRanking();
});
chart.addEventListener("pointermove", (event) => {
  if (!geometry || !state.data) return;
  const position = event.clientX - chart.getBoundingClientRect().left;
  if (position < geometry.left || position >= geometry.right) {
    clearTooltip();
    return;
  }
  const index = Math.floor((position - geometry.left) / geometry.column);
  if (index !== state.hover) showTooltip(index);
});
chart.addEventListener("pointerleave", clearTooltip);
chart.addEventListener("blur", clearTooltip);
chart.addEventListener("keydown", (event) => {
  if (event.key === "Escape") clearTooltip();
  if (!state.data || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  const length = state.data.series.length;
  const direction = event.key === "ArrowLeft" ? -1 : 1;
  const next = state.hover < 0 ? (direction < 0 ? length - 1 : 0) : state.hover + direction;
  showTooltip(Math.max(0, Math.min(length - 1, next)));
});
new ResizeObserver(() => {
  draw();
  if (state.hover >= 0) showTooltip(state.hover);
}).observe(chart);
refresh();
setInterval(refresh, 15000);
