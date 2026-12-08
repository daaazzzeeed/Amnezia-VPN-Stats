import { byId } from "./dom.js";
import { preferredLanguage, setLanguage, text } from "./language.js";

const account = location.pathname.endsWith("/account");
const returnPath = "./" + location.hash;
const form = byId(account ? "password-form" : "login-form");
const feedback = byId(account ? "account-feedback" : "login-feedback");
const toggle = form.querySelector("[data-toggle-password]");
const language = byId("access-language");
let message = "";
let visible = false;

function updateToggle() {
  const show = account ? "showPasswords" : "showPassword";
  const hide = account ? "hidePasswords" : "hidePassword";
  toggle.textContent = text(visible ? hide : show);
  toggle.setAttribute("aria-pressed", visible);
  for (const field of toggle.getAttribute("aria-controls").split(" ")) {
    byId(field).type = visible ? "text" : "password";
  }
}

function showFeedback(key, success = false) {
  message = key;
  feedback.hidden = !key;
  feedback.textContent = key ? text(key) : "";
  feedback.classList.toggle("success", success);
}

function translate() {
  setLanguage(language.value);
  document.title = text(account ? "accessSettings" : "loginTitle") + " · VPN Monitor";
  updateToggle();
  if (message) feedback.textContent = text(message);
}

async function post(path, body, button) {
  button.disabled = true;
  showFeedback("");
  try {
    const response = await fetch(path, { method: "POST", body });
    if (response.ok) return true;
    const result = await response.json();
    if (result.error === "signInRequired") {
      location.replace("login" + location.hash);
      return false;
    }
    showFeedback(result.error || "authUnavailable");
  } catch {
    showFeedback("authUnavailable");
  } finally {
    button.disabled = false;
  }
  return false;
}

toggle.addEventListener("click", () => {
  visible = !visible;
  updateToggle();
});
language.addEventListener("change", translate);
byId(account ? "account-view" : "login-view").hidden = false;
byId("return-to-dashboard").href = returnPath;

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  visible = false;
  updateToggle();
  const body = new URLSearchParams(new FormData(form));
  const button = event.submitter ?? form.querySelector('button[type="submit"]');
  if (!await post(form.getAttribute("action"), body, button)) return;
  if (!account) {
    location.replace(returnPath);
    return;
  }
  form.reset();
  showFeedback("passwordChanged", true);
});

byId("sign-out").addEventListener("click", async (event) => {
  if (await post("logout", undefined, event.currentTarget)) location.replace("login" + location.hash);
});

language.value = preferredLanguage();
translate();
