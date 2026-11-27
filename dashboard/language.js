const messages = {
  brand: ["VPN Monitor, обзор", "VPN Monitor, overview"],
  clients: ["Клиенты", "Clients"],
  chooseClient: ["Выбрать клиента", "Choose client"],
  loading: ["Загрузка…", "Loading…"],
  language: ["Язык", "Language"],
  connecting: ["Подключение", "Connecting"],
  waiting: ["Ожидание данных", "Waiting for data"],
  overview: ["Обзор трафика", "Traffic overview"],
  allClients: ["Все клиенты", "All clients"],
  period: ["Период", "Time range"],
  "15m": ["15 мин", "15 min"],
  "1h": ["1 час", "1 hour"],
  "6h": ["6 ч", "6 hours"],
  "12h": ["12 ч", "12 hours"],
  "24h": ["24 часа", "24 hours"],
  "7d": ["7 дней", "7 days"],
  customRange: ["Свой период", "Custom range"],
  periodTotals: ["Итоги за период", "Totals for this range"],
  totalTraffic: ["Всего трафика", "Total traffic"],
  download: ["Скачано", "Downloaded"],
  upload: ["Отправлено", "Uploaded"],
  clientActive: ["Активность клиента", "Client activity"],
  clientsActive: ["Активность клиентов", "Client activity"],
  activeHint: ["Сумма интервалов с изменениями счётчиков клиентов", "Sum of intervals in which client counters changed"],
  trafficOverTime: ["Трафик по времени", "Traffic over time"],
  trafficPerBucket: ["Объём трафика по интервалам", "Traffic volume per interval"],
  chartMode: ["Данные на графике", "Chart data"],
  byHost: ["По хостам", "By destination"],
  allTraffic: ["Весь трафик", "All traffic"],
  legend: ["Обозначения на графике", "Chart legend"],
  chartKeyboard: ["График трафика. Стрелки влево и вправо показывают соседние интервалы.", "Traffic chart. Use the left and right arrow keys to explore intervals."],
  noData: ["Данных за этот период пока нет", "No data for this time range"],
  topHosts: ["Топ сервисов и хостов", "Top services and hosts"],
  rankingNote: ["Доля от трафика в снимках conntrack", "Share of traffic seen in conntrack snapshots"],
  rankBy: ["Сортировка хостов", "Rank destinations"],
  byTraffic: ["По трафику", "By traffic"],
  byTime: ["По времени", "By active time"],
  destination: ["Сервис или хост", "Service or host"],
  traffic: ["Трафик", "Traffic"],
  share: ["Доля", "Share"],
  activity: ["Активность", "Activity"],
  rangeMode: ["Тип периода", "Time range type"],
  relative: ["Последние", "Last"],
  absolute: ["С даты по дату", "Start and end"],
  duration: ["Длительность", "Duration"],
  unit: ["Единица", "Unit"],
  minutes: ["Минуты", "Minutes"],
  hours: ["Часы", "Hours"],
  days: ["Дни", "Days"],
  weeks: ["Недели", "Weeks"],
  start: ["Начало", "Start"],
  end: ["Конец", "End"],
  timezone: ["Часовой пояс браузера", "Browser time zone"],
  cancel: ["Отмена", "Cancel"],
  apply: ["Применить", "Apply"],
  handshake: ["Последний handshake", "Last handshake"],
  noHandshake: ["Handshake ещё не наблюдался", "No handshake observed"],
  collectorRunning: ["Сборщик AWG работает", "AWG collector running"],
  waitingForAwg: ["Ожидание данных AWG", "Waiting for AWG data"],
  lastSample: ["Последний замер", "Last sample"],
  noSamples: ["Замеров ещё нет", "No samples yet"],
  awgError: ["Не удалось прочитать данные AWG или записать замер.", "Could not read AWG counters or store the sample."],
  hostError: ["Не удалось прочитать потоки conntrack. Проверьте утилиту и права доступа.", "Could not read conntrack flows. Check that conntrack is installed and accessible."],
  missingCounters: ["В потоках conntrack нет счётчиков байтов. Проверьте nf_conntrack_acct.", "Conntrack flows have no byte counters. Check nf_conntrack_acct."],
  noHosts: ["За этот период трафик по хостам не найден.", "No destination traffic was recorded in this range."],
  enableHosts: ["Для сбора IP назначения запусти монитор с параметром --hosts.", "Enable destination tracking with the hosts setting or --hosts."],
  step: ["шаг", "interval"],
  topFour: ["до 4 ресурсов по трафику", "up to 4 destinations by traffic"],
  noSample: ["Нет замера", "No sample"],
  retry: ["Дашборд не смог обновить данные. Повторим автоматически.", "Could not refresh data. Retrying automatically."],
  invalidDuration: ["Укажи целую положительную длительность в пределах поддерживаемых дат.", "Enter a positive whole-number duration within the supported dates."],
  invalidDates: ["Укажи начало и конец. Конец должен быть позже начала.", "Enter a start and end time. The end must follow the start."],
};

const localeKey = "amnezia-vpn-stats.language";
const byteUnits = [
  ["Б", "КиБ", "МиБ", "ГиБ", "ТиБ"],
  ["B", "KiB", "MiB", "GiB", "TiB"],
];
const durationUnits = [["с", "мин", "ч"], ["s", "min", "h"]];

let language = "ru";
let numberFormat;
let timeFormat;
let dateFormat;
let dateTimeFormat;

export const byId = (id) => document.getElementById(id);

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
  const units = byteUnits[language === "en" ? 1 : 0];
  const power = Math.max(0, Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024))));
  return `${formatNumber(bytes / (1024 ** power))} ${units[power]}`;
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

export function setButtons(container, attribute, value) {
  for (const button of container.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", button.dataset[attribute] === value);
  }
}
