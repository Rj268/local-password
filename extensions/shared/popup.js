const api = typeof browser === "undefined" ? chrome : browser;
// Every message is in _locales/<language>/messages.json; the English in popup.html is only a fallback.
const t = key => api.i18n.getMessage(key) || key;
// Safari has no helper program to install: its extension comes inside the Mac app.
const SAFARI = api.runtime.getURL("").startsWith("safari-web-extension:");
document.documentElement.lang = api.i18n.getUILanguage();
for (const element of document.querySelectorAll("[data-i18n]")) {
  const text = api.i18n.getMessage(element.dataset.i18n);
  if (text) element.textContent = text;
}
const button = document.getElementById("fill");
const status = document.getElementById("status");
const cancel = document.getElementById("cancel");
let eligible = false;
let pending = false;
function showPending(value) {
  pending = value;
  button.disabled = !eligible || pending;
  cancel.hidden = !pending;
}
const errors = {
  no_matching_login: "errorNoMatchingLogin",
  unlock_failed: "errorUnlockFailed",
  cancelled: "errorCancelled",
  timed_out: "errorTimedOut",
  form_not_supported: "errorFormNotSupported",
  busy: "errorBusy",
  app_not_running: "errorAppNotRunning",
  safari_unreachable: "errorSafariUnreachable"
};
api.tabs.query({active: true, currentWindow: true}).then(([tab]) => {
  const url = new URL(tab.url);
  document.getElementById("site").textContent = url.origin;
  eligible = url.protocol === "https:";
  showPending(pending);
  if (!eligible) status.textContent = t("popupNotHttps");
}).catch(() => { button.disabled = true; });
api.runtime.sendMessage({action: "status"}).then(result => {
  showPending(result?.pending === true);
  if (pending) status.textContent = t(errors.busy);
}).catch(() => {});
cancel.addEventListener("click", async () => {
  await api.runtime.sendMessage({action: "cancel"});
  showPending(false);
  status.textContent = t(errors.cancelled);
});
button.addEventListener("click", async () => {
  showPending(true);
  status.textContent = t("popupContinue");
  try {
    const result = await api.runtime.sendMessage({action: "fill"});
    status.textContent = result?.ok ? t("popupFilled") :
      t(errors[result?.error] || (SAFARI ? "errorSafariUnreachable" : "popupNoBridge"));
  } catch { status.textContent = t("popupNoConnection"); }
  const current = await api.runtime.sendMessage({action: "status"}).catch(() => null);
  showPending(current?.pending === true);
});
