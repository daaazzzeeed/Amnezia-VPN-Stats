import { byId } from "./dom.js";
import { clientName, destinationName, formatBytes, formatDuration, formatNumber, text } from "./language.js";

const hourMetric = byId("insights-hour-metric");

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

  const night = clients.filter((client) => client.night_active && client.night_observed_minutes < client.observed_minutes)
    .sort((left, right) => right.night_active / right.active - left.night_active / left.active
      || right.night_active - left.night_active)[0];
  if (night) {
    const amount = share(night.night_active, night.active);
    const note = `${formatDuration(night.night_active)} · ${text("insightsNightTime")}`;
    cards.push(clients.length > 1
      ? fact("insightsNightLeader", clientLabel(night, onSelectClient), `${amount} · ${note}`)
      : fact("insightsNight", amount, note));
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

  const early = clients.filter((client) => client.resumed_activity_minute != null)
    .sort((left, right) => left.resumed_activity_minute - right.resumed_activity_minute)[0];
  if (early) {
    const time = timeOfDay(early.resumed_activity_minute);
    const note = `${text("insightsDaysInMedian")} ${formatNumber(early.resumed_activity_days)}`;
    cards.push(clients.length > 1
      ? fact("insightsEarliest", clientLabel(early, onSelectClient), `${time} · ${note}`)
      : fact("insightsResumed", time, note));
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

function activityTime(minute, days) {
  if (minute == null) return "—";
  return `${timeOfDay(minute)} · ${text("insightsDaysInMedian")} ${formatNumber(days)}`;
}

function renderHours(clients) {
  const container = byId("insights-profiles");
  const open = new Set([...container.querySelectorAll("details[open]")].map((row) => row.dataset.client));
  const defaultOpen = clients.length === 1 && (container.children.length !== 1
    || container.firstElementChild.dataset.client !== clients[0].id);
  const focused = container.contains(document.activeElement) ? document.activeElement.closest("details")?.dataset.client : null;
  const metric = hourMetric.value;
  const format = metric.endsWith("active") ? formatDuration : formatBytes;
  const maximum = clients.reduce((high, client) => Math.max(high, ...client.hours.map((hour) => hour[metric])), 0);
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
      const sampled = hour.observed_minutes > 0 || hour[metric] > 0;
      const value = sampled ? format(hour[metric]) : text("insightsUnobserved");
      const slot = node("span", "insights-hour");
      slot.classList.toggle("unobserved", !sampled);
      if (hour[metric]) slot.style.setProperty("--intensity", Math.sqrt(hour[metric] / maximum));
      slot.title = `${range} · ${value}`;
      strip.append(slot);
      return [range, value];
    });
    summary.append(heading, strip);

    const nightValue = client.night_observed_minutes
      ? `${formatDuration(client.night_active)} · ${share(client.night_active, client.active)}` : "—";
    const nightBytes = client.night_observed_minutes
      ? `${formatBytes(client.night_bytes)} · ${share(client.night_bytes, client.bytes)}` : "—";
    const metrics = definitionList("insights-profile-stats", [
      [text("totalTraffic"), client.observed_minutes ? formatBytes(client.bytes) : "—"],
      [text("download"), client.observed_minutes ? formatBytes(client.download) : "—"],
      [text("upload"), client.observed_minutes ? formatBytes(client.upload) : "—"],
      [text("insightsNight"), nightValue],
      [text("insightsNightBytes"), nightBytes],
      [text("insightsNightDays"), formatNumber(client.night_active_days)],
      [text("insightsFirst"), activityTime(client.first_activity_minute, client.first_activity_days)],
      [text("insightsResumed"), activityTime(client.resumed_activity_minute, client.resumed_activity_days)],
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
    const { active, bytes, services } = client[category];
    const row = node("li");
    const heading = node("div", "insights-category-row");
    const name = node("strong");
    name.append(clientLabel(client, onSelectClient));
    const amount = node("span", "insights-category-amount");
    amount.append(node("strong", "", formatBytes(bytes)), node("small", "", formatDuration(active)));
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

export function renderInsights({ report, loading, failed, onSelectClient }) {
  const status = byId("insights-status");
  const clients = report?.insights.filter((client) => client.observed_minutes || client.video.bytes || client.messaging.bytes) ?? [];
  status.hidden = !failed && clients.length > 0;
  status.textContent = text(failed ? "insightsFailed" : loading ? "loading" : "noData");
  byId("insights-content").hidden = !clients.length;
  if (!clients.length) return;

  const chooseClient = clients.length > 1 ? onSelectClient : null;
  byId("insights-timezone").textContent = `${text("insightsTimezone")} · ${report.timezone}`;
  byId("insights-day-coverage").hidden = clients.some((client) => client.first_activity_days);
  for (const option of hourMetric.options) {
    if (option.value.startsWith("video_")) option.disabled = !report.hosts_enabled;
  }
  if (hourMetric.selectedOptions[0]?.disabled) hourMetric.value = "active";
  hourMetric.onchange = () => renderHours(clients);
  renderFindings(clients, chooseClient);
  renderHours(clients);

  byId("insights-categories").hidden = !report.hosts_enabled;
  byId("insights-hosts-disabled").hidden = report.hosts_enabled;
  if (report.hosts_enabled) {
    renderCategory(byId("insights-video"), clients, "video", chooseClient);
    renderCategory(byId("insights-messaging"), clients, "messaging", chooseClient);
  }
}
