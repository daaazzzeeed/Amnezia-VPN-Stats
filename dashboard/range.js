import { byId, setButtons } from "./dom.js";
import { text } from "./language.js";

const lastSupportedMinute = 253402300740;

function localInputValue(timestamp) {
  const date = new Date(timestamp * 1000);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}

export function rangePicker(onApply) {
  const dialog = byId("range-dialog");
  const modes = byId("range-modes");
  const amount = byId("range-amount");
  const unit = byId("range-unit");
  const startInput = byId("range-start");
  const endInput = byId("range-end");
  const error = byId("range-error");
  let mode = "relative";

  function selectMode(value) {
    mode = value;
    const relative = mode === "relative";
    setButtons(modes, "range", mode);
    byId("relative-range").hidden = !relative;
    byId("absolute-range").hidden = relative;
    byId("range-timezone").hidden = relative;
    error.hidden = true;
  }

  function readRange() {
    if (mode === "relative") {
      const count = amount.valueAsNumber;
      const duration = count * Number(unit.value);
      const currentMinute = Math.ceil(Date.now() / 60000) * 60;
      if (!Number.isSafeInteger(count) || count <= 0 || duration > currentMinute) {
        throw new Error("invalidDuration");
      }
      return { duration };
    }
    const start = Date.parse(startInput.value) / 1000;
    const end = Date.parse(endInput.value) / 1000;
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || start >= end || end > lastSupportedMinute) {
      throw new Error("invalidDates");
    }
    return { start, end };
  }

  modes.addEventListener("click", (event) => {
    const button = event.target.closest("[data-range]");
    if (button) selectMode(button.dataset.range);
  });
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
    const end = report?.end ?? Math.floor(Date.now() / 60000) * 60;
    const start = report?.start ?? end - 86400;
    startInput.value = localInputValue(start);
    endInput.value = localInputValue(end);
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    byId("range-timezone").textContent = `${text("timezone")} · ${timezone}`;
    selectMode(customRange?.start === undefined ? "relative" : "absolute");
    dialog.showModal();
  };
}
