import { byId } from "./dom.js";
import { clientName, destinationName, formatBytes, formatClock, formatDuration, formatNumber, text } from "./language.js";

const hourMetric = byId("insights-hour-metric");
let reviewState;

function node(tag, className = "", value = "") {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = value;
  return element;
}

function clientLabel(client, onSelectClient) {
  if (!onSelectClient) return document.createTextNode(clientName(client));
  const button = node("button", "name-button", clientName(client));
  button.type = "button";
  button.onclick = () => onSelectClient(client.id);
  return button;
}

function timeOfDay(minute) {
  return [Math.floor(minute / 60), minute % 60].map((part) => String(part).padStart(2, "0")).join(":");
}

function hourRange(hour) {
  return `${timeOfDay(hour * 60)}–${timeOfDay((hour + 1) * 60)}`;
}

function share(value, total) {
  return total ? `${formatNumber(100 * value / total)}%` : "—";
}

function dateLabel(date) {
  return new Intl.DateTimeFormat(document.documentElement.lang, {
    day: "numeric", month: "short", weekday: "short", timeZone: "UTC",
  }).format(new Date(date));
}

function fact(label, value, note) {
  const card = node("div", "metric insights-fact");
  const headline = node("strong");
  headline.append(value);
  card.append(node("span", "", text(label)), headline, node("small", "", note));
  return card;
}

function renderFindings(clients, onSelectClient) {
  const cards = [];
  const quietest = clients.filter((client) => client.observed_minutes)
    .sort((left, right) => left.bytes - right.bytes);
  if (quietest.length > 1 && quietest[0].bytes < quietest[1].bytes) {
    const client = quietest[0];
    cards.push(fact("insightsQuietest", clientLabel(client, onSelectClient),
      `${formatBytes(client.bytes)} · ${text("insightsSampled")} ${formatDuration(client.observed_minutes * 60)}`));
  }

  const nightVideo = clients.reduce((leader, client) =>
    client.night_video_bytes > (leader?.night_video_bytes ?? 0) ? client : leader, null);
  if (nightVideo) {
    const bytes = formatBytes(nightVideo.night_video_bytes);
    const hours = text("insightsNightTime");
    cards.push(clients.length > 1
      ? fact("insightsNightVideoLeader", clientLabel(nightVideo, onSelectClient), `${bytes} · ${hours}`)
      : fact("insightsNightVideo", bytes, hours));
  }

  const busiest = clients.filter((client) => client.busiest_day)
    .sort((left, right) => right.busiest_day.bytes - left.busiest_day.bytes)[0];
  if (busiest) {
    const { date, bytes } = busiest.busiest_day;
    const note = `${dateLabel(date)} · ${formatBytes(bytes)}`;
    cards.push(clients.length > 1
      ? fact("insightsBusiestDay", clientLabel(busiest, onSelectClient), note)
      : fact("insightsBusiestDay", dateLabel(date), formatBytes(bytes)));
  }

  const videoTotals = Array.from({ length: 24 }, (_, hour) =>
    clients.reduce((total, client) => total + client.hours[hour].video_bytes, 0));
  const peak = Math.max(...videoTotals);
  if (peak) cards.push(fact("insightsPeakVideo", hourRange(videoTotals.indexOf(peak)), formatBytes(peak)));
  byId("insights-facts").replaceChildren(...cards);
}

function definitionList(className, pairs) {
  const list = node("dl", className);
  for (const [label, value] of pairs) {
    const pair = node("div");
    pair.append(node("dt", "", label), node("dd", "", value));
    list.append(pair);
  }
  return list;
}

function nightList(nights) {
  const list = node("ul", "rest-nights");
  for (const night of [...nights].reverse()) {
    const row = node("li");
    row.append(node("span", "muted", dateLabel(night.date)),
      node("span", "", `${formatClock(night.start)} → ${formatClock(night.end)}`),
      node("span", "muted", formatDuration(night.end - night.start)));
    list.append(row);
  }
  return list;
}

function restTimes(rest) {
  return definitionList("rest-times", [
    [text("insightsRestStart"), timeOfDay(rest.typical_start)],
    [text("insightsRestEnd"), timeOfDay(rest.typical_end)],
    [text("insightsRestNights"), formatNumber(rest.nights.length)],
  ]);
}

function renderRest(clients, onSelectClient) {
  const rows = clients.map((client) => {
    const card = node("div", "rest-card");
    const heading = node("h3");
    heading.append(clientLabel(client, onSelectClient));
    card.append(heading);
    const { nights } = client.rest;
    if (!nights.length) {
      card.append(node("p", "muted", text("insightsRestNoData")));
      return card;
    }
    card.append(restTimes(client.rest));
    if (clients.length === 1) card.append(nightList(nights));
    return card;
  });
  byId("insights-rest-rows").replaceChildren(...rows);
}

function renderReview(report, clients, scope) {
  const panel = byId("insights-review");
  const button = byId("insights-review-button");
  const result = byId("insights-review-result");
  const client = clients.length === 1 ? clients[0] : null;
  const key = client ? `${scope}:${client.id}` : "";
  if (reviewState?.key !== key) reviewState = { key };
  panel.hidden = !report.gemini_enabled;
  if (panel.hidden) return;
  if (!client) {
    button.hidden = true;
    result.textContent = text("insightsAiSelect");
    return;
  }
  button.hidden = false;
  const state = reviewState;
  function showResult() {
    button.disabled = state.loading || !client.rest.nights.length;
    result.replaceChildren();
    if (state.report) {
      const { nights, reviewed } = state.report;
      result.append(node("p", "muted", `${text("insightsAiAccepted")} ${nights.length} / ${reviewed}`));
      if (nights.length) result.append(restTimes(state.report), nightList(nights));
    } else {
      const message = state.loading ? "insightsAiLoading" : state.error || "insightsAiData";
      result.append(node("p", "muted", text(message)));
    }
  }
  showResult();
  button.onclick = async () => {
    state.loading = true;
    state.report = null;
    state.error = "";
    showResult();
    const body = new URLSearchParams({ start: report.start, end: report.end, client: client.id, tz: report.timezone });
    const request = new AbortController();
    const timeout = setTimeout(() => request.abort(), 20000);
    try {
      const response = await fetch("api/rest-review", { method: "POST", body, signal: request.signal });
      if (response.status === 401) {
        location.replace("login" + location.hash);
        return;
      }
      if (response.ok) state.report = await response.json();
      else state.error = response.status === 429 ? "insightsAiBusy" : "insightsAiUnavailable";
    } catch {
      state.error = "insightsAiUnavailable";
    } finally {
      clearTimeout(timeout);
      state.loading = false;
      if (reviewState === state && location.hash === "#insights") showResult();
    }
  };
}

function renderHours(clients) {
  const container = byId("insights-profiles");
  const open = new Set([...container.querySelectorAll("details[open]")].map((row) => row.dataset.client));
  const defaultOpen = clients.length === 1 && (container.children.length !== 1
    || container.firstElementChild.dataset.client !== clients[0].id);
  const focused = container.contains(document.activeElement) ? document.activeElement.closest("details")?.dataset.client : null;
  const metric = hourMetric.value;
  const sustained = metric === "sustained";
  const amount = (hour) => sustained ? (hour.observed_minutes ? hour.sustained / hour.observed_minutes : 0) : hour[metric];
  const maximum = sustained ? 1 : clients.reduce((high, client) => Math.max(high, ...client.hours.map(amount)), 0);
  const rows = clients.map((client) => {
    const row = node("details", "insights-profile");
    row.dataset.client = client.id;
    row.open = defaultOpen || open.has(client.id);
    const summary = node("summary");
    const heading = node("span", "insights-profile-heading");
    const days = `${formatNumber(client.active_days)} / ${formatNumber(client.observed_days)}`;
    heading.append(node("strong", "", clientName(client)), node("span", "muted", `${text("insightsDays")} ${days}`));
    const strip = node("span", "insights-hour-strip");
    strip.setAttribute("aria-hidden", "true");
    const pairs = client.hours.map((hour, index) => {
      const range = hourRange(index);
      const level = amount(hour);
      const sampled = hour.observed_minutes > 0 || level > 0;
      const value = sampled ? (sustained ? share(hour.sustained, hour.observed_minutes) : formatBytes(level)) : text("insightsUnobserved");
      const slot = node("span", "insights-hour");
      slot.classList.toggle("unobserved", !sampled);
      if (level) slot.style.setProperty("--intensity", Math.sqrt(level / maximum));
      slot.title = `${range} · ${value}`;
      strip.append(slot);
      return [range, value];
    });
    summary.append(heading, strip);

    const metrics = definitionList("insights-profile-stats", [
      [text("totalTraffic"), client.observed_minutes ? formatBytes(client.bytes) : "—"],
      [text("download"), client.observed_minutes ? formatBytes(client.download) : "—"],
      [text("upload"), client.observed_minutes ? formatBytes(client.upload) : "—"],
      [text("insightsBusiestDay"), client.busiest_day
        ? `${dateLabel(client.busiest_day.date)} · ${formatBytes(client.busiest_day.bytes)}` : "—"],
    ]);
    row.append(summary, metrics, definitionList("insights-hour-values", pairs));
    return row;
  });
  container.replaceChildren(...rows);
  if (focused) rows.find((row) => row.dataset.client === focused)?.firstElementChild.focus({ preventScroll: true });
}

function renderCategory(container, clients, category, onSelectClient) {
  const ranked = clients.filter((client) => client[category].bytes)
    .sort((left, right) => right[category].bytes - left[category].bytes);
  if (!ranked.length) {
    container.replaceChildren(node("p", "muted", text("insightsNoCategory")));
    return;
  }
  const openServices = new Set([...container.querySelectorAll("details[open]")].map((row) => row.dataset.client));
  const list = node("ol", "insights-service-ranking");
  for (const client of ranked) {
    const { bytes, services } = client[category];
    const row = node("li");
    const heading = node("div", "insights-category-row");
    const name = node("strong");
    name.append(clientLabel(client, onSelectClient));
    const amount = node("strong", "insights-category-amount", formatBytes(bytes));
    heading.append(name, amount);
    const lead = services[0];
    row.append(heading);
    if (services.length === 1) row.append(node("small", "", destinationName(lead.name)));
    if (services.length > 1) {
      const detail = node("details", "insights-services");
      detail.dataset.client = client.id;
      detail.open = openServices.has(client.id);
      detail.append(node("summary", "", `${destinationName(lead.name)} · ${formatBytes(lead.bytes)}`),
        definitionList("insights-service-values", services.slice(1).map((service) =>
          [destinationName(service.name), formatBytes(service.bytes)])));
      row.append(detail);
    }
    list.append(row);
  }
  container.replaceChildren(list);
}

export function renderInsights({ report, loading, failed, onSelectClient, scope }) {
  const status = byId("insights-status");
  const clients = report?.insights.filter((client) => client.observed_minutes || client.video.bytes || client.messaging.bytes) ?? [];
  status.hidden = !failed && clients.length > 0;
  status.textContent = text(failed ? "insightsFailed" : loading ? "loading" : "noData");
  byId("insights-content").hidden = !clients.length;
  if (!clients.length) return;

  const chooseClient = clients.length > 1 ? onSelectClient : null;
  byId("insights-timezone").textContent = `${text("insightsTimezone")} · ${report.timezone}`;
  for (const option of hourMetric.options) {
    if (option.value.startsWith("video_")) option.disabled = !report.hosts_enabled;
  }
  if (hourMetric.selectedOptions[0]?.disabled) hourMetric.value = "sustained";
  hourMetric.onchange = () => renderHours(clients);
  renderFindings(clients, chooseClient);
  renderRest(clients, chooseClient);
  renderReview(report, clients, scope);
  renderHours(clients);

  byId("insights-categories").hidden = !report.hosts_enabled;
  byId("insights-hosts-disabled").hidden = report.hosts_enabled;
  if (report.hosts_enabled) {
    renderCategory(byId("insights-video"), clients, "video", chooseClient);
    renderCategory(byId("insights-messaging"), clients, "messaging", chooseClient);
  }
}
