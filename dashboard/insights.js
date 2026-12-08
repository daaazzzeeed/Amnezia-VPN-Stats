import { byId } from "./dom.js";
import { clientName, destinationName, formatBytes, formatClock, formatDuration, formatNumber, text } from "./language.js";

function node(tag, className = "", value = "") {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = value;
  return element;
}

function clientLabel(client, select) {
  if (!select) return document.createTextNode(clientName(client));
  const button = node("button", "name-button", clientName(client));
  button.type = "button";
  button.onclick = () => select(client.id);
  return button;
}

function clock(minute) {
  return [Math.floor(minute / 60), minute % 60].map((part) => String(part).padStart(2, "0")).join(":");
}

function hourRange(hour) {
  return `${clock(hour * 60)}–${clock((hour + 1) * 60)}`;
}

function metrics(pairs) {
  const list = node("dl", "rest-times");
  for (const [label, value] of pairs) {
    const item = node("div");
    item.append(node("dt", "muted", text(label)), node("dd", "", value));
    list.append(item);
  }
  return list;
}

function nightList(nights) {
  const list = node("ul", "rest-nights");
  for (const { start, end } of [...nights].reverse()) {
    const row = node("li");
    row.append(node("strong", "", `${text("insightsNightOf")} ${formatClock(end, true)}`), metrics([
      ["insightsRestStart", `≈${formatClock(start)}`],
      ["insightsRestEnd", `≈${formatClock(end)}`],
      ["insightsRestDuration", `≈${formatDuration(end - start)}`],
    ]));
    list.append(row);
  }
  return list;
}

function renderSleep(clients, select) {
  const container = byId("insights-rest-rows");
  const open = new Set([...container.querySelectorAll("details[open]")].map((item) => item.dataset.client));
  const visible = clients.length > 1 ? clients.filter((client) => client.rest.nights.length) : clients;
  const status = byId("insights-sleep-status");
  const pending = clients.some((client) => client.rest.review === "pending");
  const unavailable = clients.some((client) => client.rest.review === "unavailable");
  status.hidden = clients.length === 1 || (visible.length > 0 && !pending && !unavailable);
  status.textContent = text(pending ? "insightsAiLoading" : unavailable ? "insightsAiUnavailable" : "insightsRestNoData");
  container.replaceChildren(...visible.map((client) => {
    const card = node("article", "rest-card");
    const name = node("h3");
    name.append(clientLabel(client, select));
    card.append(name);
    const { nights, review, typical_start, typical_end, typical_duration, weekend_shift } = client.rest;
    if (nights.length) {
      card.append(metrics([
        ["insightsRestStart", `≈${clock(typical_start)}`],
        ["insightsRestEnd", `≈${clock(typical_end)}`],
        ["insightsRestDuration", `≈${formatDuration(typical_duration)}`],
      ]));
      if (client.wake_reference) card.append(node("p", "muted", text("insightsWakeReference")));
      if (weekend_shift) {
        const key = weekend_shift > 0 ? "insightsWeekendLater" : "insightsWeekendEarlier";
        card.append(node("p", "muted", `${text(key)} ${formatDuration(60 * Math.abs(weekend_shift))}`));
      }
      const details = node("details", "rest-details");
      details.dataset.client = client.id;
      details.open = open.has(client.id);
      details.append(node("summary", "", `${text("insightsByNight")} · ${formatNumber(nights.length)}`), nightList(nights));
      card.append(details);
    }
    if (clients.length === 1 && (review === "pending" || review === "unavailable" || !nights.length)) {
      const label = review === "pending" ? "insightsAiLoading"
        : review === "unavailable" ? "insightsAiUnavailable" : "insightsRestNoData";
      card.append(node("p", "muted", text(label)));
    }
    return card;
  }));
}

function highlight(label, value, note) {
  const card = node("div", "metric insights-fact");
  const heading = node("strong");
  heading.append(value);
  card.append(node("span", "", text(label)), heading, node("small", "", note));
  return card;
}

function renderHighlights(clients, select) {
  const cards = [];
  const ranked = clients.filter((client) => client.observed_minutes).sort((a, b) => b.bytes - a.bytes);
  if (ranked.length > 1) {
    for (const [label, client] of [["insightsMost", ranked[0]], ["insightsQuietest", ranked.at(-1)]]) {
      cards.push(highlight(label, clientLabel(client, select), formatBytes(client.bytes)));
    }
  }
  const video = clients.reduce((leader, client) => client.night_video_bytes > (leader?.night_video_bytes ?? 0) ? client : leader, null);
  if (video?.night_video_bytes >= 1_000_000) {
    cards.push(highlight("insightsNightVideo", clientLabel(video, select), `${formatBytes(video.night_video_bytes)} · 00:00–06:00`));
  }
  const hourlyVideo = Array.from({ length: 24 }, (_, hour) => clients.reduce((total, client) => total + client.hours[hour].video_bytes, 0));
  const peak = Math.max(...hourlyVideo);
  if (peak >= 1_000_000) cards.push(highlight("insightsPeakVideo", hourRange(hourlyVideo.indexOf(peak)), formatBytes(peak)));
  byId("insights-facts").replaceChildren(...cards);
}

const contentLabels = { video: "insightsVideoKind", social: "insightsSocialKind", music: "insightsMusicKind" };

const factLabels = {
  playback: "insightsFactPlayback", all_night: "insightsFactAllNight", night_span: "insightsFactNightSpan",
  before_sleep: "insightsFactBeforeSleep", near_sleep: "insightsFactNearSleep", late_video: "insightsFactLateVideo",
  peaks: "insightsFactPeaks", content: "insightsFactContent", messenger: "insightsFactMessenger",
  record_day: "insightsFactRecordDay", observed_days: "insightsFactObservedDays",
};

function factText(fact) {
  const day = new Intl.DateTimeFormat(document.documentElement.lang, { day: "numeric", month: "short", timeZone: "UTC" });
  const values = {
    service: fact.service ? destinationName(fact.service) : "", count: fact.count, total: fact.total,
    category: fact.category ? text(contentLabels[fact.category]) : "", hours: fact.hours?.map(hourRange).join(", "),
    date: fact.date ? day.format(new Date(fact.date)) : "", bytes: fact.bytes ? formatBytes(fact.bytes) : "",
    duration: fact.duration ? formatDuration(fact.duration) : "",
    start: fact.start ? formatClock(fact.start) : "", end: fact.end ? formatClock(fact.end) : "",
  };
  return text(factLabels[fact.kind]).replace(/\{(\w+)\}/g, (_match, key) => values[key] ?? "");
}

function renderClientFacts(clients, select) {
  byId("insights-client-facts").replaceChildren(...clients.map((client) => {
    const card = node("article", "rest-card client-facts");
    const heading = node("h3");
    heading.append(clientLabel(client, select));
    const list = node("ul");
    for (const fact of client.facts) list.append(node("li", "", factText(fact)));
    if (!client.facts.length) list.append(node("li", "muted", text("insightsNoFacts")));
    card.append(heading, list);
    return card;
  }));
}

function renderProfiles(clients, select) {
  byId("insights-profiles").replaceChildren(...clients.map((client) => {
    const row = node("article", "insights-profile");
    const heading = node("h3");
    heading.append(clientLabel(client, select));
    const strip = node("div", "insights-heat");
    strip.setAttribute("aria-hidden", "true");
    client.hours.forEach((hour, index) => {
      const segment = node("span");
      const peak = client.day_peaks.includes(index);
      segment.title = peak ? `${text("insightsDayPeak")} ${hourRange(index)}` : hourRange(index);
      segment.style.setProperty("--heat", `${hour.samples ? 100 * Math.sqrt(hour.sustained / hour.samples) : 0}%`);
      if (!hour.samples) segment.classList.add("missing");
      if (peak) segment.classList.add("day-peak");
      strip.append(segment);
    });
    row.append(heading, strip);
    if (client.day_peaks.length) row.append(node("p", "insights-peak-times", client.day_peaks.map(hourRange).join(" · ")));
    return row;
  }));
}

function renderTop(container, clients, category) {
  const totals = new Map();
  for (const client of clients) {
    for (const service of client[category].services) totals.set(service.name, (totals.get(service.name) ?? 0) + service.bytes);
  }
  const ranked = [...totals].sort((a, b) => b[1] - a[1]).slice(0, 5);
  if (!ranked.length) {
    container.replaceChildren(node("p", "muted", text("insightsNoCategory")));
    return;
  }
  const list = node("ol", "insights-service-ranking");
  for (const [name, bytes] of ranked) {
    const item = node("li");
    const main = node("div", "insights-category-row");
    main.append(node("strong", "", destinationName(name)), node("span", "muted", formatBytes(bytes)));
    item.append(main);
    list.append(item);
  }
  container.replaceChildren(list);
}

export function renderInsights({ report, loading, failed, onSelectClient }) {
  const status = byId("insights-status");
  const clients = report?.insights.filter((client) => client.observed_minutes || client.video.bytes || client.messaging.bytes) ?? [];
  status.hidden = !failed && clients.length > 0;
  status.textContent = text(failed ? "insightsFailed" : loading ? "loading" : "noData");
  byId("insights-content").hidden = !clients.length;
  if (!clients.length) return;
  const select = clients.length > 1 ? onSelectClient : null;
  renderSleep(clients, select);
  renderClientFacts(clients, select);
  renderHighlights(clients, select);
  renderProfiles(clients, select);
  byId("insights-timezone").textContent = report.timezone;
  byId("insights-categories").hidden = !report.hosts_enabled;
  if (report.hosts_enabled) {
    renderTop(byId("insights-video"), clients, "video");
    renderTop(byId("insights-messaging"), clients, "messaging");
  }
}
