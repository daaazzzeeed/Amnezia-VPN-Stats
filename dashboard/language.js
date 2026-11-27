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
  download: ["Входящий", "Incoming"],
  upload: ["Исходящий", "Outgoing"],
  totalShort: ["Всего", "Total"],
  direction: ["Направление трафика", "Traffic direction"],
  bothDirections: ["Оба", "Both"],
  splitDirections: ["У направлений отдельные шкалы.", "Each direction has its own scale."],
  legacyChart: ["Объём старых замеров показан отдельно.", "Historical volume is shown separately."],
  trafficTrend: ["Сглаженный тренд", "Smoothed trend"],
  legacyTable: ["Часть исторического трафика есть только в колонке «Всего».", "Some historical traffic is available in the Total column only."],
  legacy: ["Без направления", "Direction unavailable"],
  noDirectionalData: ["Нет замеров для этого направления", "No measurements for this direction"],
  clientActive: ["Активность клиента", "Client activity"],
  clientsActive: ["Активность клиентов", "Client activity"],
  activeHint: ["Сумма интервалов с изменениями счётчиков клиентов", "Sum of intervals in which client counters changed"],
  trafficOverTime: ["Трафик по времени", "Traffic over time"],
  trafficPerBucket: ["Объём трафика по интервалам", "Traffic volume per interval"],
  chartMode: ["Данные на графике", "Chart data"],
  byHost: ["По хостам", "By destination"],
  byClient: ["По клиентам", "By client"],
  allTraffic: ["Весь трафик", "All traffic"],
  legend: ["Обозначения на графике", "Chart legend"],
  chartKeyboard: ["График трафика. Стрелки влево и вправо показывают соседние интервалы.", "Traffic chart. Use the left and right arrow keys to explore intervals."],
  noData: ["Данных за этот период пока нет", "No data for this time range"],
  topHosts: ["Сервисы и сайты", "Services and sites"],
  rankingNote: ["Доля от трафика в снимках conntrack", "Share of traffic seen in conntrack snapshots"],
  destinationSearch: ["Поиск по сервису, домену или IP", "Find a service, domain, or IP"],
  rankingPages: ["Страницы результатов", "Result pages"],
  previousPage: ["Назад", "Previous"],
  nextPage: ["Далее", "Next"],
  ofResults: ["из", "of"],
  noDestinationsFound: ["По этому запросу ничего не найдено.", "No destinations match this search."],
  showOnChart: ["Показать на графике", "Show on chart"],
  rankingChartHint: ["Нажми на название, чтобы показать ресурс на графике.", "Select a name to show that destination on the chart."],
  allDestinations: ["Сбросить выбор", "Clear selection"],
  rankBy: ["Сортировка хостов", "Rank destinations"],
  byTraffic: ["По объёму", "By volume"],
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
  diagnostics: ["Статистика и диагностика", "Statistics and diagnostics"],
  periodStats: ["За выбранный период", "Selected range"],
  observedMinutes: ["Минут с замерами", "Minutes with samples"],
  activePeers: ["Клиентов с трафиком", "Clients with traffic"],
  trackedAddresses: ["IP назначения", "Destination IPs"],
  newFlows: ["Новые потоки в замерах", "New flows in samples"],
  averageRate: ["Средняя скорость ↓ / ↑", "Average rate ↓ / ↑"],
  peakRate: ["Пик за минуту ↓ / ↑", "Peak minute rate ↓ / ↑"],
  attribution: ["Распознавание ресурсов", "Destination identification"],
  trackedTraffic: ["Учтено conntrack", "Seen by conntrack"],
  identifiedTraffic: ["Отнесено к сервисам", "Assigned to services"],
  relatedEvidence: ["Связанные соединения", "Related connections"],
  tlsEvidence: ["TLS SNI", "TLS SNI"],
  quicEvidence: ["QUIC SNI", "QUIC SNI"],
  dnsEvidence: ["DNS клиента", "Client DNS"],
  ptrEvidence: ["Обратный DNS (PTR)", "Reverse DNS (PTR)"],
  ipEvidence: ["Только IP", "IP only"],
  collectorDiagnostics: ["Сбор на сервере", "Server collection"],
  sampleFrequency: ["Интервал замеров", "Sampling interval"],
  awgSample: ["Последний замер AWG", "Latest AWG sample"],
  conntrackSample: ["Последний замер conntrack", "Latest conntrack sample"],
  visibleFlows: ["Потоков в текущем замере", "Flows in latest sample"],
  metadataCapture: ["Сбор DNS и SNI", "DNS and SNI capture"],
  latestPacket: ["Последний пакет для разбора", "Latest inspected packet"],
  captureListening: ["Работает", "Running"],
  captureWaiting: ["Запускается", "Starting"],
  captureDisabled: ["Выключен", "Disabled"],
  captureError: ["Ошибка сбора", "Capture error"],
  captureEvents: ["С запуска", "Since startup"],
  hiddenSni: ["Скрытое имя", "Hidden name"],
  coverageNote: [
    "Conntrack может пропускать короткие потоки. Метка «Связанные соединения» показывает оценку по соседним замерам того же клиента. Общая инфраструктура учитывается отдельно от конкретных сервисов.",
    "Conntrack snapshots may miss short flows. Related connections estimate the destination from nearby samples for the same client. Shared infrastructure is counted separately from specific services.",
  ],
  googleInfrastructure: ["Инфраструктура Google", "Google infrastructure"],
  metaInfrastructure: ["Инфраструктура Meta", "Meta infrastructure"],
};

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
  if (name === "Blizzard network") return language === "en" ? name : "Инфраструктура Blizzard";
  return name;
}

export function evidenceName(source) {
  const labels = {
    tls: "tlsEvidence", quic: "quicEvidence", dns: "dnsEvidence", ptr: "ptrEvidence",
    ip: "ipEvidence", related: "relatedEvidence",
  };
  const extra = {
    protocol: ["Сигнатура протокола", "Protocol signature"],
    http: ["HTTP Host", "HTTP Host"],
    network: ["Диапазон сервиса", "Service network"],
  };
  if (extra[source]) return extra[source][language === "en" ? 1 : 0];
  return text(labels[source]);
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
