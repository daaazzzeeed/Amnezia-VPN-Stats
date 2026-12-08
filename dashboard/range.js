import { byId } from "./dom.js";
import { formatDuration, formatRange, text } from "./language.js";

export const presetPeriods = ["15m", "1h", "6h", "12h", "24h", "7d"];
const lastSupportedMinute = 253402300740;
const durationUnits = [604800, 86400, 3600, 60];

function currentMinute() {
  return Math.ceil(Date.now() / 60000) * 60;
}

export function savedRange(range) {
  const { duration, start, end } = range ?? {};
  if (Number.isSafeInteger(duration) && duration > 0 && duration % 60 === 0 && duration <= currentMinute()) {
    return { duration };
  }
  if (Number.isSafeInteger(start) && Number.isSafeInteger(end)
      && start >= 0 && start < end && end <= lastSupportedMinute && start % 60 === 0 && end % 60 === 0) {
    return { start, end };
  }
  return null;
}

function localInputValue(timestamp) {
  const date = new Date(timestamp * 1000);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}

function rangePicker(onApply) {
  const dialog = byId("range-dialog");
  const mode = byId("range-mode");
  const amount = byId("range-amount");
  const unit = byId("range-unit");
  const startInput = byId("range-start");
  const endInput = byId("range-end");
  const error = byId("range-error");

  function selectMode(value) {
    mode.value = value;
    const relative = value === "relative";
    byId("relative-range").hidden = !relative;
    byId("absolute-range").hidden = relative;
    byId("range-timezone").hidden = relative;
    error.hidden = true;
  }

  function readRange() {
    if (mode.value === "relative") {
      const duration = amount.valueAsNumber * Number(unit.value);
      const range = Number.isSafeInteger(amount.valueAsNumber) ? savedRange({ duration }) : null;
      if (!range) throw new Error("invalidDuration");
      return range;
    }
    const start = Date.parse(startInput.value) / 1000;
    const end = Date.parse(endInput.value) / 1000;
    const range = savedRange({ start, end });
    if (!range) throw new Error("invalidDates");
    return range;
  }

  mode.addEventListener("change", () => selectMode(mode.value));
  byId("range-form").addEventListener("submit", (event) => {
    event.preventDefault();
    let range;
    try {
      range = readRange();
    } catch (invalidRange) {
      error.textContent = text(invalidRange.message);
      error.hidden = false;
      return;
    }
    dialog.close();
    onApply(range);
  });
  byId("cancel-range").addEventListener("click", () => dialog.close());

  return function openRange(report, customRange) {
    const end = customRange?.end ?? report?.end ?? currentMinute();
    const start = customRange?.start ?? report?.start ?? end - 86400;
    startInput.value = localInputValue(start);
    endInput.value = localInputValue(end);
    if (customRange?.duration) {
      const seconds = durationUnits.find((value) => customRange.duration % value === 0);
      unit.value = String(seconds);
      amount.value = String(customRange.duration / seconds);
    }
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    byId("range-timezone").textContent = `${text("timezone")} · ${timezone}`;
    selectMode(customRange?.start === undefined ? "relative" : "absolute");
    dialog.showModal();
  };
}

export function periodPicker(onSelect, getReport, getCustomRange) {
  const picker = byId("period-picker");
  const current = byId("custom-current");
  const openRange = rangePicker((range) => onSelect("custom", range));
  let selection = "24h";

  picker.addEventListener("change", () => {
    if (picker.value === "custom") {
      picker.value = selection;
      openRange(getReport(), getCustomRange());
    } else {
      onSelect(picker.value);
    }
  });

  return function renderPeriod(period, custom) {
    const isCustom = period === "custom";
    current.hidden = !isCustom;
    if (isCustom) {
      current.textContent = custom.duration ? formatDuration(custom.duration) : formatRange(custom.start, custom.end);
    }
    selection = isCustom ? current.value : period;
    picker.value = selection;
    picker.title = picker.selectedOptions[0].textContent;
  };
}
