import { messages } from "./translations.js";

const localeKey = "amnezia-vpn-stats.language";
const byteUnits = [
  ["Б", "Кб", "Мб", "Гб", "Тб"],
  ["B", "KB", "MB", "GB", "TB"],
];
const rateUnits = [["бит/с", "Кбит/с", "Мбит/с", "Гбит/с"], ["bit/s", "kbit/s", "Mbit/s", "Gbit/s"]];
const durationUnits = [["с", "мин", "ч"], ["s", "min", "h"]];

let language = "ru";
let numberFormat;
let timeFormat;
let dateFormat;
let dateTimeFormat;

export function preferredLanguage() {
  try {
    return localStorage.getItem(localeKey) === "en" ? "en" : "ru";
  } catch {
    return "ru";
  }
}

export function setLanguage(value) {
  language = value === "en" ? "en" : "ru";
  try {
    localStorage.setItem(localeKey, language);
  } catch (error) {
    if (error.name !== "SecurityError" && error.name !== "QuotaExceededError") throw error;
  }
  numberFormat = new Intl.NumberFormat(language, { maximumFractionDigits: 1 });
  timeFormat = new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  dateFormat = new Intl.DateTimeFormat(language, { day: "numeric", month: "short" });
  dateTimeFormat = new Intl.DateTimeFormat(language, { dateStyle: "short", timeStyle: "short", hourCycle: "h23" });
  document.documentElement.lang = language;
  document.title = `VPN Monitor · ${text("traffic")}`;
  for (const element of document.querySelectorAll("[data-text]")) {
    element.textContent = text(element.dataset.text);
  }
  for (const element of document.querySelectorAll("[data-label]")) {
    element.setAttribute("aria-label", text(element.dataset.label));
  }
  for (const element of document.querySelectorAll("[data-placeholder]")) {
    element.placeholder = text(element.dataset.placeholder);
  }
}

export function text(key) {
  return messages[key][language === "en" ? 1 : 0];
}

export function clientName(client) {
  if (language === "en" && client.name === `Клиент ${client.id.slice(0, 8)}` && !client.address) {
    return `Client ${client.id.slice(0, 8)}`;
  }
  return client.name;
}

export function formatNumber(number) {
  return numberFormat.format(number);
}

export function formatBytes(bytes) {
  return formatQuantity(bytes, byteUnits);
}

export function formatRate(bitsPerSecond) {
  return formatQuantity(bitsPerSecond, rateUnits);
}

function formatQuantity(value, unitOptions) {
  const units = unitOptions[language === "en" ? 1 : 0];
  let index = 0;
  while (value >= 1000 && index < units.length - 1) {
    value /= 1000;
    index += 1;
  }
  return `${formatNumber(value)} ${units[index]}`;
}

export function destinationName(name) {
  if (name === "Google infrastructure") return text("googleInfrastructure");
  if (name === "Meta infrastructure") return text("metaInfrastructure");
  if (name === "Blizzard network") return text("blizzardInfrastructure");
  return name;
}

const evidenceLabels = {
  tls: "tlsEvidence",
  quic: "quicEvidence",
  dns: "dnsEvidence",
  ptr: "ptrEvidence",
  ip: "ipEvidence",
  related: "relatedEvidence",
  protocol: "protocolEvidence",
  http: "httpEvidence",
  network: "networkEvidence",
};

export function evidenceName(source) {
  return Object.hasOwn(evidenceLabels, source) ? text(evidenceLabels[source]) : source;
}

export function formatDuration(seconds) {
  const [second, minute, hour] = durationUnits[language === "en" ? 1 : 0];
  if (seconds > 0 && seconds < 60) return `${seconds} ${second}`;
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (!hours) return `${minutes} ${minute}`;
  return minutes ? `${hours} ${hour} ${minutes} ${minute}` : `${hours} ${hour}`;
}

export function formatClock(timestamp, showDate = false) {
  return (showDate ? dateFormat : timeFormat).format(timestamp * 1000);
}

export function formatRange(start, end) {
  return dateTimeFormat.formatRange(start * 1000, end * 1000);
}
