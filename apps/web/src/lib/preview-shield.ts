/**
 * Screenshot deterrents for watermarked previews (unkept images).
 *
 * Browsers cannot block screenshots; the real protection is server-side (small, watermarked, forensically marked
 * previews). This only makes casual captures worse: while the window loses focus, the page is hidden, or a screenshot
 * shortcut is pressed, every preview on the page is blurred. One set of listeners per page, installed while at least
 * one ProtectedImage is mounted. Kept images are never blurred and never trigger the toast: the user owns them.
 *
 * Not possible on the web (and not attempted): hardware-button screenshots on phones, OS-level capture tools that
 * do not move focus. Those still get the watermark. Real blocking needs the native app (FLAG_SECURE / iOS capture
 * detection).
 */

const SHIELD_CLASS = "previews-shielded";
const FLASH_MS = 2000;
const TOAST_MS = 4500;
export const SCREENSHOT_TOAST =
  "Screenshots of previews are watermarked. Keep the image to download it in full quality.";

let mounted = 0; // protected images on the page
let previews = 0; // of which unkept previews
// Set only by events after mount (blur / hidden / pagehide). It starts false: never infer "away" from
// document.hasFocus() at mount, which is false in background tabs, iframes and while DevTools has focus.
let away = false;
let flashTimer: ReturnType<typeof setTimeout> | undefined;
let toastTimer: ReturnType<typeof setTimeout> | undefined;
let uninstall: (() => void) | undefined;

function setShield(on: boolean) {
  document.documentElement.classList.toggle(SHIELD_CLASS, on && previews > 0);
}

function sync() {
  setShield(away || flashTimer !== undefined);
}

const goAway = () => {
  away = true;
  sync();
};
const comeBack = () => {
  away = false;
  sync();
};
const onVisibility = () => (document.visibilityState === "hidden" ? goAway() : comeBack());

function toast(message: string) {
  let el = document.getElementById("preview-shield-toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "preview-shield-toast";
    el.className = "preview-toast";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.dataset.open = "true";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el && (el.dataset.open = "false"), TOAST_MS);
}

/** A screenshot shortcut: blur previews for 2 s, try to empty the clipboard, explain the watermark. */
function flash() {
  if (previews === 0) return;
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => {
    flashTimer = undefined;
    sync();
  }, FLASH_MS);
  setShield(true);
  navigator.clipboard?.writeText("").catch(() => {}); // usually refused without a user gesture: best effort
  toast(SCREENSHOT_TOAST);
}

function isScreenshotChord(e: KeyboardEvent) {
  const key = e.key.toLowerCase();
  if (e.metaKey && e.shiftKey && ["3", "4", "5", "#", "$", "%"].includes(key)) return true; // macOS Cmd+Shift+3/4/5
  if (e.shiftKey && (e.ctrlKey || e.metaKey) && key === "s") return true; // Ctrl+Shift+S, Win+Shift+S (if it arrives)
  return false;
}

function install() {
  const onKeyUp = (e: KeyboardEvent) => {
    if (e.key === "PrintScreen" || e.code === "PrintScreen") flash(); // Windows only reports PrintScreen on keyup
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (isScreenshotChord(e)) flash();
  };
  away = false;
  window.addEventListener("blur", goAway);
  window.addEventListener("focus", comeBack);
  window.addEventListener("pagehide", goAway);
  window.addEventListener("pageshow", comeBack);
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("keyup", onKeyUp, true);
  window.addEventListener("keydown", onKeyDown, true);
  return () => {
    window.removeEventListener("blur", goAway);
    window.removeEventListener("focus", comeBack);
    window.removeEventListener("pagehide", goAway);
    window.removeEventListener("pageshow", comeBack);
    document.removeEventListener("visibilitychange", onVisibility);
    window.removeEventListener("keyup", onKeyUp, true);
    window.removeEventListener("keydown", onKeyDown, true);
    clearTimeout(flashTimer);
    flashTimer = undefined;
    away = false;
    document.documentElement.classList.remove(SHIELD_CLASS);
  };
}

/** Called by each ProtectedImage on mount; returns its cleanup. */
export function registerProtectedImage(isPreview: boolean): () => void {
  mounted += 1;
  if (isPreview) previews += 1;
  if (mounted === 1) uninstall = install();
  else sync();
  return () => {
    mounted -= 1;
    if (isPreview) previews -= 1;
    if (mounted === 0) {
      uninstall?.();
      uninstall = undefined;
    } else sync();
  };
}
