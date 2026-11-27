import { savedRange, presetPeriods } from "./range.js";

const storageKey = "amnezia-vpn-stats.filters";
const clientSorts = ["bytes", "download", "upload"];
const destinationSorts = [...clientSorts, "active"];

function savedFilters() {
  try {
    return JSON.parse(localStorage.getItem(storageKey)) ?? {};
  } catch {
    return {};
  }
}

function allowed(value, choices, fallback) {
  return choices.includes(value) ? value : fallback;
}

function savedText(value) {
  return typeof value === "string" && value.length <= 253 ? value : "";
}

export function loadFilters() {
  const saved = savedFilters();
  const custom = savedRange(saved.custom);
  const periods = custom ? [...presetPeriods, "custom"] : presetPeriods;
  return {
    client: savedText(saved.client),
    period: allowed(saved.period, periods, "24h"),
    custom,
    sort: allowed(saved.sort, destinationSorts, "bytes"),
    clientSort: allowed(saved.clientSort, clientSorts, "bytes"),
    mode: allowed(saved.mode, ["clients", "hosts", "all"], "clients"),
    direction: allowed(saved.direction, ["both", "download", "upload"], "both"),
    search: savedText(saved.search),
    page: Number.isSafeInteger(saved.page) && saved.page > 0 ? saved.page : 1,
    chartFocus: savedText(saved.chartFocus),
  };
}

export function saveFilters(filters) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(filters));
  } catch (error) {
    if (error.name !== "SecurityError" && error.name !== "QuotaExceededError") throw error;
  }
}
