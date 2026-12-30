import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import sharp from "sharp";

// Run against a local Drapecam build. Every API request is intercepted before reaching the backend.
const origin = process.env.DRAPECAM_TEST_ORIGIN ?? "http://localhost:3042";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(origin).hostname));
const chrome = process.env.DRAPECAM_CHROME ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const profile = await mkdtemp(path.join(tmpdir(), "drapecam-chrome-"));
const screenshotDir = process.env.DRAPECAM_SCREENSHOTS;
const referenceDir = new URL("../../../backend/app/ai/style_library/", import.meta.url);
const { entries } = JSON.parse(await readFile(new URL("library.json", referenceDir), "utf8"));
const models = entries.map(({ id, subject_gender }) => ({ id, name: id.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase()), subject_gender, preview_url: "/v1/style-library/" + id + "/preview" }));
const sessionToken = "drapecam-browser-test";
const me = { user_id: "fixture", email: "test@example.com", name: "Taylor", workspace_id: "fixture-workspace", workspace_name: "Browser test workspace", role: "owner", plan: "trial" };
const now = "2026-12-30T08:00:00Z";
const garment = (id, name, category, image, status = "ready") => ({
  id, name, category, status, confirmed: false, Apparel_json: {}, input_quality: {}, image_url: "/api/test-media/" + image, clean_url: null, created_at: now,
});
const garments = [
  garment("denim", "Denim jacket", "jacket", "denim-flat.webp"),
  garment("sweatshirt", "Burgundy sweatshirt", "top", "sweatshirt-flat.webp"),
  garment("workwear", "Canvas chore coat", "jacket", "workwear-flat.webp"),
];
const reference = models.find((entry) => entry.id === "red_studio");
const output = (id, position, status, accepted) => ({
  id, position, status, accepted, image_url: status === "failed" ? null : "/api/test-media/" + reference.id, preview: id !== "verified",
  qa_score: null, qa_details: { quality_report: { checks: [{ verdict: accepted === true ? "PASS" : accepted === false ? "FAIL" : "UNKNOWN", mandatory: true }] } }, kept: id === "verified", redo_count: 0, redos_left: 1,
  recommended: false, clean_status: id === "verified" ? "clean" : "none", download_url: id === "verified" ? "/api/v1/download-test" : null,
  blocked_reason: accepted === false ? "Reference identity check failed" : null,
});
const examples = [output("verified", 0, "ready", true), { ...output("unknown", 1, "needs_review"), accepted: true }, output("failed", 2, "failed", false)];
const shoot = (id, status = "done", outputs = examples) => ({
  id, status, Apparel_id: "denim", source_url: garments[0].image_url, tool: "try_on",
  params: { reference_locked: true, style_id: reference.id }, warnings: [], preset_id: "studio", preset_name: "Studio",
  brand_model_id: null, num_images: outputs.length, prompt_mode: "realistic", custom_prompt: null, look: {},
  references: [], model_ref_mode: "same_person", credits_held: outputs.length, error: null, finalized: false, created_at: now, outputs,
});
let credits = 8;
let record;
let requestBody;
let uploadBody;
let uploadCalls = 0;
let downloadCalls = 0;
let expire = false;
let failGarments = false;
let empty = false;
let slowGarments = false;
const previews = new Map();

async function previewFor(id) {
  if (!previews.has(id)) {
    const entry = entries.find((item) => item.id === id);
    assert.ok(entry, "Preview references an existing model id");
    previews.set(id, sharp(await readFile(new URL("images/" + entry.file, referenceDir)))
      .rotate().resize({ width: 720, height: 720, fit: "inside", withoutEnlargement: true }).webp().toBuffer());
  }
  return previews.get(id);
}

const browser = spawn(chrome, ["--headless=new", "--disable-gpu", "--no-first-run", "--remote-debugging-port=0", "--user-data-dir=" + profile, "about:blank"], { stdio: ["ignore", "ignore", "inherit"], windowsHide: true });
browser.on("error", (error) => { console.error(error.message); });
let socket;

async function until(fn, label, timeout = 15000) {
  const deadline = Date.now() + timeout;
  do {
    const result = await fn();
    if (result) return result;
    await delay(100);
  } while (Date.now() < deadline);
  throw Error("Timed out waiting for " + label);
}

try {
  const port = await until(async () => (await readFile(path.join(profile, "DevToolsActivePort"), "utf8").catch(() => "")).split(/\r?\n/)[0], "Chrome debugging port");
  const targets = await fetch("http://127.0.0.1:" + port + "/json/list").then((res) => res.json());
  socket = new WebSocket(targets.find((target) => target.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });

  let seq = 0;
  const waiting = new Map();
  function cdp(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++seq;
      waiting.set(id, { resolve, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }

  async function fixture(event) {
    const { request, requestId } = event;
    const url = new URL(request.url);
    const route = url.pathname.replace(/^\/api/, "");
    const headers = Object.fromEntries(Object.entries(request.headers).map(([key, value]) => [key.toLowerCase(), value]));
    async function send(status, body, contentType = "application/json", extra = []) {
      const bytes = Buffer.isBuffer(body) ? body : Buffer.from(JSON.stringify(body));
      await cdp("Fetch.fulfillRequest", { requestId, responseCode: status,
        responseHeaders: [{ name: "Content-Type", value: contentType }, ...extra],
        body: bytes.toString("base64") });
    }
    if (route.startsWith("/test-media/")) {
      const asset = route.split("/").at(-1);
      return send(200, asset.endsWith(".webp") ? await readFile(new URL("../public/images/homepage/product/" + asset, import.meta.url)) : await previewFor(asset), "image/webp");
    }
    if (route === "/upload-test") {
      assert.equal(request.method, "PUT");
      uploadCalls++;
      return send(200, {});
    }
    if (headers.authorization !== "Bearer " + sessionToken && !route.endsWith("/events")) return send(401, {});
    if (route === "/v1/auth/me") return send(200, me);
    if (route === "/v1/credits") return expire ? send(401, {}) : send(200, { balance: credits, entries: [] });
    if (route === "/v1/workspace/ml-consent") return send(200, { ml_consent: false });
    if (route === "/v1/style-library") return send(200, models);
    if (route.startsWith("/v1/style-library/")) return send(200, await previewFor(route.split("/")[3]), "image/webp");
    if (route === "/v1/presets") return send(200, [{ id: "studio", slug: "studio-grey", kind: "studio", credits_per_image: 1 }]);
    if (route === "/v1/reference-compatibility") return send(200, models.map((entry) => ({ style_id: entry.id, compatible: entry.id === reference.id, message: entry.id === reference.id ? null : "This reference requires a different garment view." })));
    if (route === "/v1/uploads/sign") return send(200, JSON.parse(request.postData).files.map((file) => ({ key: "test-upload-" + file.content_type, url: origin + "/api/upload-test", content_type: file.content_type })));
    if (route === "/v1/Apparels" && request.method === "POST") {
      uploadBody = JSON.parse(request.postData);
      const uploaded = garment("new", uploadBody.name, uploadBody.category, "denim-flat.webp", "analysing");
      garments.push({ ...uploaded, status: "ready" });
      return send(201, uploaded);
    }
    if (route === "/v1/Apparels") {
      if (slowGarments) await delay(1400);
      return failGarments ? send(503, {}) : send(200, empty ? [] : garments);
    }
    if (route.startsWith("/v1/Apparels/")) return send(200, garments.find((item) => item.id === route.split("/")[3]));
    if (route === "/v1/shoots" && request.method === "POST") {
      requestBody = JSON.parse(request.postData);
      assert.ok(headers["idempotency-key"]);
      record = shoot("started", "queued", [output("queued", 0, "pending")]);
      credits--;
      return send(201, record);
    }
    if (route === "/v1/shoots") return send(200, empty ? [] : [shoot("example"), ...(record ? [record] : [])]);
    if (route.endsWith("/events")) return send(200, Buffer.from("event: ready\ndata: {}\n\n"), "text/event-stream");
    if (route === "/v1/shoots/started") {
      const result = record;
      record = shoot("started", "done", [examples[0]]);
      return send(200, result);
    }
    if (route === "/v1/shoots/example") return send(200, shoot("example"));
    if (route === "/v1/download-test") {
      downloadCalls++;
      return send(200, await previewFor(reference.id), "image/webp", [{ name: "Content-Disposition", value: 'attachment; filename="fixture.webp"' }]);
    }
    return send(404, { error: { message: "Fixture route unavailable" } });
  }
  let fixtureError;
  socket.onclose = (event) => { for (const task of waiting.values()) task.reject(Error("Chrome disconnected: " + event.code + " " + event.reason)); };
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) {
      const task = waiting.get(message.id);
      waiting.delete(message.id);
      if (message.error) task.reject(Error(message.error.message));
      else task.resolve(message.result);
    } else if (message.method === "Fetch.requestPaused") {
      fixture(message.params).catch((error) => {
        // Navigating away can cancel a request while its fixture is being prepared.
        if (error.message === "Invalid InterceptionId.") return;
        fixtureError = error;
        void cdp("Fetch.failRequest", { requestId: message.params.requestId, errorReason: "Failed" }).catch(() => {});
      });
    }
  };
  await cdp("Page.enable");
  await cdp("Fetch.enable", { patterns: [{ urlPattern: origin + "/api/*" }] });
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: 'if (!sessionStorage.testStarted) { localStorage.setItem("studio_token", "drapecam-browser-test"); sessionStorage.testStarted = "1"; }' });

  async function evaluate(expression) {
    if (fixtureError) throw fixtureError;
    const reply = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (reply.exceptionDetails) throw Error(reply.exceptionDetails.exception?.description ?? reply.exceptionDetails.text);
    return reply.result.value;
  }
  const check = (expression, label) => until(() => evaluate(expression), label);
  const title = (text) => check('document.querySelector("h1")?.textContent === ' + JSON.stringify(text), text);
  async function visit(route, heading) {
    await cdp("Page.navigate", { url: origin + route });
    await check("location.pathname + location.search === " + JSON.stringify(route), route);
    await title(heading);
  }
  const selector = (value) => 'document.querySelector(' + JSON.stringify(value) + ')';
  const click = (value) => evaluate(selector(value) + ".click()");
  async function escape() {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  }
  async function viewport(width, height) {
    await cdp("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: width < 768 });
  }

  await viewport(1440, 960);
  await cdp("Page.navigate", { url: origin + "/" });
  await check('location.pathname === "/dashboard"', "signed-in home redirects to the redesigned dashboard");
  await title("Welcome, Taylor");
  await evaluate('document.querySelector(".dc-sidebar").dataset.testPersistent = "yes"');
  await click(".dc-sidebar button[aria-controls=desktop-collections]");
  await click(".dc-sidebar a[href='/gallery/male']");
  await title("Model library");
  await check('document.querySelector(".dc-sidebar").dataset.testPersistent === "yes" && !!document.querySelector(".dc-sidebar [aria-current=page][href=\\"/gallery/male\\"]")', "persistent sidebar and active collection");
  await check('document.querySelectorAll(".dc-card").length === ' + models.filter((item) => item.subject_gender === "man").length, "male collection");
  await click(".dc-tabs a[href='/gallery/female']");
  await check('location.pathname === "/gallery/female" && document.querySelectorAll(".dc-card").length === ' + models.filter((item) => item.subject_gender === "woman").length, "female collection");
  await check('[...document.querySelectorAll(".dc-card img")].some(img => img.naturalWidth > 0 && img.src.startsWith("blob:") && getComputedStyle(img).objectFit === "contain")', "authenticated images contained");
  await evaluate("history.back()");
  await check('location.pathname === "/gallery/male"', "browser back");
  await evaluate("history.forward()");
  await check('location.pathname === "/gallery/female"', "browser forward");
  await visit("/gallery", "Model library");
  await check('!!document.querySelector(".dc-card a[href=\\"/shoot?reference=red_studio\\"]")', "library selection");
  await click('.dc-card a[href="/shoot?reference=red_studio"]');
  await title("Create photoshoot");
  await check('!!document.querySelector("[aria-pressed=true]") && location.search.includes("red_studio")', "preselected model");
  await check('!!document.querySelector(".dc-section select option[value=denim]")', "garment selector");
  await evaluate('(() => {const select = document.querySelector(".dc-section select"); select.value = "denim"; select.dispatchEvent(new Event("change", { bubbles: true }));})()');
  await check('document.querySelector(".dc-flow-footer button.dc-primary:not(:disabled)")?.textContent.includes("1 credit")', "compatible model and credit quote");
  await click(".dc-flow-footer button.dc-primary");
  await check('location.pathname === "/shoots/started" && document.body.innerText.includes("Queued")', "generation progress");
  await check('document.body.innerText.includes("Generation complete")', "generation completion");
  assert.deepEqual(requestBody, { Apparel_id: "denim", preset_id: "studio", num_images: 1, prompt_mode: "realistic", style_id: reference.id, reference_locked: true });
  await check('document.querySelector(".dc-balance").textContent.includes("7 credits")', "balance refreshed");
  await visit("/shoots/example", "Denim jacket");
  await check('document.querySelector("#output-verified").textContent.includes("Verified") && document.querySelector("#output-unknown").textContent.includes("Verification unknown") && document.querySelector("#output-failed").textContent.includes("Not verified")', "verification states");
  assert.equal(await evaluate('!!document.querySelector("#output-unknown button") && [...document.querySelectorAll("#output-unknown button")].some(b => /^(Keep|Download)$/.test(b.textContent))'), false);
  await evaluate('(() => {const button = ' + selector('[aria-label="Preview photo 1"]') + '; button.focus(); button.click(); return true;})()');
  await check('!!document.querySelector("dialog[open][aria-label=\\"Output 1\\"]")', "output preview");
  await check('document.querySelector("dialog[open]").textContent.includes("Model reference") && getComputedStyle(document.querySelector(".protected-image__print")).display === "none"', "comparison and screen-only preview");
  await escape();
  await check('!document.querySelector("dialog[open]") && document.activeElement.getAttribute("aria-label") === "Preview photo 1"', "close preview with Escape and restore focus");
  await evaluate('[...document.querySelectorAll("#output-verified button")].find(b => b.textContent === "Download").click()');
  await until(() => downloadCalls === 1, "authorized download request");
  await visit("/garments?upload=1", "Upload garment");
  await evaluate('(() => {const input = document.querySelector("input[type=file]"); const files = new DataTransfer(); files.items.add(new File(["fixture"], "test.jpg", {type:"image/jpeg"})); input.files = files.files; input.dispatchEvent(new Event("change",{bubbles:true}));})()');
  await check('!!document.querySelector("form button[type=submit]:not(:disabled)")', "valid upload selected");
  await click("form button[type=submit]");
  await title("Garment details");
  await check('document.body.innerText.includes("Analysis complete")', "garment analysis polling");
  assert.equal(uploadCalls, 1);
  assert.deepEqual(uploadBody, { name: "test", category: "top", source_keys: ["test-upload-image/jpeg"] });

  await viewport(390, 844);
  await click('[aria-label="Open navigation"]');
  await check('document.querySelector("#workspace-nav").open && document.activeElement.getAttribute("aria-label") === "Close navigation"', "mobile drawer focus");
  await escape();
  await check('!document.querySelector("#workspace-nav").open && document.activeElement.getAttribute("aria-label") === "Open navigation"', "mobile drawer Escape and focus restoration");
  await click('[aria-label="Open navigation"]');
  await click('#workspace-nav a[href="/shoots"]');
  await title("Photoshoots");
  await check('!document.querySelector("#workspace-nav").open', "drawer closes on navigation");

  if (screenshotDir) {
    await mkdir(screenshotDir, { recursive: true });
    for (const [size, width, height] of [["desktop", 1440, 960], ["tablet", 820, 1024], ["mobile", 390, 844]]) {
      await viewport(width, height);
      for (const [name, route, heading] of [
        ["home", "/dashboard", "Welcome, Taylor"], ["garments", "/garments", "Garments"], ["gallery", "/gallery", "Model library"],
        ["gallery-male", "/gallery/male", "Model library"], ["gallery-female", "/gallery/female", "Model library"],
        ["create", "/shoot?garment=denim&reference=red_studio", "Create photoshoot"], ["photoshoots", "/shoots", "Photoshoots"],
        ["results", "/shoots/example", "Denim jacket"], ["account", "/settings", "Account settings"],
      ]) {
        await visit(route, heading);
        await check('!document.querySelector(".dc-content [aria-busy=true]") || !!document.querySelector(".dc-content img")', "content loaded");
        await delay(350);
        assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), true, size + " " + route + " has horizontal overflow");
        if (name === "create") assert.equal(await evaluate('getComputedStyle(document.querySelector(".dc-section .dc-card")).display'), "grid");
        // The fixture result uses an existing reference photo. Label the capture so it cannot be read as a provider result.
        if (name === "results") await evaluate('document.querySelector(".dc-content").insertAdjacentHTML("afterbegin","<p style=\\"font-size:12px;color:#59301d\\">Browser fixture &middot; sample result states</p>")');
        const result = await cdp("Page.captureScreenshot", { format: "jpeg", quality: 88 });
        await writeFile(path.join(screenshotDir, name + "-" + size + ".jpg"), Buffer.from(result.data, "base64"));
      }
    }
    await click('[aria-label="Open navigation"]');
    await check('document.querySelector("#workspace-nav").open', "mobile navigation capture");
    const drawer = await cdp("Page.captureScreenshot", { format: "jpeg", quality: 88 });
    await writeFile(path.join(screenshotDir, "navigation-mobile.jpg"), Buffer.from(drawer.data, "base64"));
    await escape();
  }

  credits = 0;
  await visit("/shoot?garment=denim&reference=red_studio", "Create photoshoot");
  await check('document.body.innerText.includes("Available balance is too low") && document.querySelector(".dc-flow-footer button.dc-primary").disabled', "insufficient credits block generation");
  empty = true;
  slowGarments = true;
  await visit("/garments", "Garments");
  await check('!!document.querySelector("[aria-label=\\"Loading garments\\"]")', "garment loading state");
  await check('document.body.innerText.includes("No garments yet")', "empty garment library");
  slowGarments = false;
  failGarments = true;
  await cdp("Page.reload");
  await check('document.body.innerText.includes("Could not load garments")', "garment error");
  expire = true;
  await cdp("Page.navigate", { url: origin + "/credits" });
  await check('location.pathname === "/login" && new URLSearchParams(location.search).get("expired") === "1"', "401 session expiration");
  console.log("Browser checks passed for routing, collections, image framing, creation, uploads, credits, verification, downloads, drawer focus and session expiry.");
} finally {
  socket?.close();
  browser.kill();
}
