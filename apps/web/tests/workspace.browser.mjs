import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import sharp from "sharp";

// Run against a local Drapecam build. Every API request is intercepted before reaching the backend.
const origin = process.env.DRAPECAM_TEST_ORIGIN ?? "http://localhost:3042";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(origin).hostname));
const chrome = process.env.DRAPECAM_CHROME ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const profile = await mkdtemp(path.join(tmpdir(), "drapecam-chrome-"));
const downloads = path.join(profile, "test-downloads");
await mkdir(downloads);
const screenshotDir = process.env.DRAPECAM_SCREENSHOTS;
const referenceDir = new URL("../../../backend/app/ai/style_library/", import.meta.url);
const { entries } = JSON.parse(await readFile(new URL("library.json", referenceDir), "utf8"));
const models = entries.map(({ id, subject_gender }) => ({ id, name: id.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase()), subject_gender, preview_url: "/v1/style-library/" + id + "/preview" }));
const sessionToken = "drapecam-browser-test";
const me = { user_id: "fixture", email: "test@example.com", name: "Taylor", workspace_id: "fixture-workspace", workspace_name: "Browser test workspace", role: "owner", member_count: 1, plan: "trial" };
const now = "2026-12-30T08:00:00Z";
const garment = (id, name, category, image, status = "VERIFIED") => ({
  id, name, category, status, confirmed: false, Apparel_json: status === "VERIFIED" ? { analysis: { status: "ACCEPTED", can_proceed: true, object_detected: name, category: "upper_body", subcategory: null, rejection_reason: null, confidence: null } } : {}, input_quality: {}, image_url: "/api/test-media/" + image, clean_url: null, created_at: now,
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
let downloadCheck = { ...examples[1], qa_override: true };
const shoot = (id, status = "done", outputs = examples) => ({
  id, status, Apparel_id: "denim", source_url: garments[0].image_url, tool: "photoshoot",
  params: { reference_locked: true, style_id: reference.id }, warnings: [], preset_id: "studio", preset_name: "Studio",
  brand_model_id: null, num_images: outputs.length, prompt_mode: "realistic", custom_prompt: null, look: {},
  references: [], model_ref_mode: "same_person", credits_held: outputs.length, error: null, finalized: false, created_at: now, outputs,
});
let credits = 8;
let record;
let requestBody;
let savedFeedback;
let uploadBody;
let uploadCalls = 0;
let downloadCalls = 0;
let expire = false;
let failCredits = false;
let failShoot = false;
let signed = 0;
let mediaRequests = 0;
let postDelay = 0;
let failGarments = false;
let empty = false;
let slowGarments = false;
let missingMedia = true;
let previewBatches = 0;
const missingImages = new Set();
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
      if (url.searchParams.has("signed")) mediaRequests++;
      if (missingMedia) {
        missingImages.add(asset);
        return send(404, {});
      }
      return send(200, asset.endsWith(".webp") ? await readFile(new URL("../public/images/homepage/product/" + asset, import.meta.url)) : await previewFor(asset), "image/webp");
    }
    if (route === "/upload-test") {
      assert.equal(request.method, "PUT");
      uploadCalls++;
      return send(200, {});
    }
    if (route === "/v1/auth/login" && request.method === "POST") {
      assert.deepEqual(JSON.parse(request.postData), { email: me.email, password: "test-password" });
      return send(200, { access_token: sessionToken, token_type: "bearer" });
    }
    if (headers.authorization !== "Bearer " + sessionToken && !route.endsWith("/events")) return send(401, {});
    if (route === "/v1/auth/me") return send(200, me);
    if (route === "/v1/credits") return expire ? send(401, {}) : failCredits ? send(400, {}) : send(200, { balance: credits, entries: [] });
    if (route === "/v1/workspace/ml-consent") return send(200, { ml_consent: false });
    if (route === "/v1/workspace/training-consent") return send(200, { training_consent: false, granted_at: null, requires_ml_consent: true });
    if (route === "/v1/model-identities") return send(200, [{ id: "maya", name: "Maya", collection: "female", thumbnail_url: "/v1/style-library/" + reference.id + "/preview" }]);
    if (route.endsWith("/feedback")) {
      if (request.method === "PUT") savedFeedback = JSON.parse(request.postData);
      return send(200, { available: true, signals: savedFeedback?.signals ?? [], comment: savedFeedback?.comment ?? null, status: "none", has_feedback: !!savedFeedback });
    }
    if (route === "/v1/Apparels/unverified") return send(200, garment("unverified", "Old upload", "top", "denim-flat.webp", "ready"));
    if (route === "/v1/tools") return send(200, [
      { name: "colour_changer", label: "Colour changer", credits_per_image: 1, max_images: 1 },
      { name: "remove_background", label: "Remove background", credits_per_image: 1, max_images: 1,
        needs_garment: false, accepts_garment: false, needs_source_photo: true, params: { properties: {} } },
    ]);
    if (route === "/v1/tools/remove_background/jobs") return send(200, { items: [], next_cursor: null });
    if (route === "/v1/style-library") return send(200, models);
    if (route === "/v1/style-library/previews") {
      const ids = url.searchParams.getAll("ids");
      assert.ok(ids.length > 1 && ids.length <= 8);
      previewBatches++;
      return send(200, Object.fromEntries(await Promise.all(ids.map(async (id) => [id, (await previewFor(id)).toString("base64")]))));
    }
    if (route.startsWith("/v1/style-library/")) return send(200, await previewFor(route.split("/")[3]), "image/webp");
    if (route === "/v1/presets") return send(200, [{ id: "studio", slug: "studio-grey", kind: "studio", credits_per_image: 1 }]);
    if (route === "/v1/reference-compatibility") return send(200, models.map((entry) => ({ style_id: entry.id, compatible: entry.id === reference.id, message: entry.id === reference.id ? null : "This reference requires a different garment view." })));
    if (route === "/v1/uploads/sign") return send(200, JSON.parse(request.postData).files.map((file) => ({ key: "test-upload-" + file.content_type, url: origin + "/api/upload-test", content_type: file.content_type })));
    if (route === "/v1/Apparels" && request.method === "POST") {
      uploadBody = JSON.parse(request.postData);
      const uploaded = garment(uploadBody.source_keys.length === 1 ? "new" : "new-with-back", uploadBody.name, uploadBody.category, "denim-flat.webp", "ANALYSING");
      garments.push(garment(uploaded.id, uploaded.name, uploaded.category, "denim-flat.webp"));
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
      await delay(postDelay);
      return send(201, record);
    }
    if (route === "/v1/shoots") return send(200, empty ? [] : [shoot("example"), ...(record ? [record] : [])]);
    if (route.endsWith("/events")) return send(200, Buffer.from("event: ready\ndata: {}\n\n"), "text/event-stream");
    if (route === "/v1/shoots/started") {
      if (failShoot) return send(503, {});
      // Like the real API, every response signs a new link to the same image.
      return send(200, { ...record, outputs: record.outputs.map((o) => o.image_url ? { ...o, image_url: o.image_url + "?signed=" + ++signed } : o) });
    }
    if (route === "/v1/shoots/example") return send(200, shoot("example"));
    if (route === "/v1/shoots/download-check") return send(200, shoot("download-check", "done", [downloadCheck]));
    if (route === "/v1/shoots/download-check/outputs/unknown/keep" && request.method === "POST") {
      downloadCheck = { ...downloadCheck, kept: true, clean_status: "clean", download_url: "/api/v1/download-test" };
      return send(200, downloadCheck);
    }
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
  await cdp("Browser.setDownloadBehavior", { behavior: "allowAndName", downloadPath: downloads });
  await cdp("Fetch.enable", { patterns: [{ urlPattern: origin + "/api/*" }] });

  async function evaluate(expression) {
    if (fixtureError) throw fixtureError;
    const reply = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (reply.exceptionDetails) throw Error(reply.exceptionDetails.exception?.description ?? reply.exceptionDetails.text);
    return reply.result.value;
  }
  const check = (expression, label) => until(() => evaluate(expression), label);
  const completedDownloads = async () => (await readdir(downloads)).filter((name) => !name.endsWith(".crdownload"));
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

  async function profileMenu(id) {
    const trigger = `document.querySelector('[popovertarget="${id}"]')`;
    const card = `document.getElementById("${id}")`;
    const press = async (x, y) => {
      for (const type of ["mousePressed", "mouseReleased"]) await cdp("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
    };
    const isOpen = (open) => check(`${card}.matches(":popover-open") === ${open} && ${trigger}.getAttribute("aria-expanded") === "${open}"`, id + (open ? " opens" : " closes"));
    const saved = credits;
    credits = 1000;
    const at = await evaluate(`(() => { const r = ${trigger}.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
    await press(at.x, at.y);
    await isOpen(true);
    await check(`${card}.textContent.includes("1,000 left") && ${card}.textContent.includes("Owner · 1 member") && ${card}.textContent.includes("test@example.com")`, "account and credits shown");
    await check(`(() => {
      const c = ${card}.getBoundingClientRect(), t = ${trigger}.getBoundingClientRect();
      return Math.abs(c.left - t.left) < 1 && c.top >= t.bottom && c.right <= innerWidth && c.bottom <= innerHeight
        && ${card}.contains(document.elementFromPoint(c.right - 20, c.top + 20)) && ${card}.scrollHeight <= ${card}.clientHeight;
    })()`, "card sits unclipped below its button");
    if (screenshotDir) {
      await mkdir(screenshotDir, { recursive: true });
      await delay(250);
      const shot = await cdp("Page.captureScreenshot", { format: "jpeg", quality: 88 });
      await writeFile(path.join(screenshotDir, id + ".jpg"), Buffer.from(shot.data, "base64"));
    }
    await press(at.x, at.y);
    await isOpen(false);
    await press(at.x, at.y);
    await isOpen(true);
    await evaluate(`${card}.querySelector("a").focus()`);
    await escape();
    await isOpen(false);
    await check(`document.activeElement === ${trigger}`, "Esc returns focus to the account button");
    failCredits = true;
    await press(at.x, at.y);
    await check(`${card}.textContent.includes("Couldn't load credits") && !${card}.textContent.includes(" left")`, "credits error");
    failCredits = false;
    await evaluate(`${card}.querySelector(".dc-profile-retry").click()`);
    await check(`${card}.matches(":popover-open") && ${card}.textContent.includes("1,000 left")`, "credits retry");
    const { x, y } = await evaluate(`(() => { const r = ${card}.getBoundingClientRect(); return { x: r.left + 20, y: r.bottom + 20 }; })()`);
    await press(x, y);
    await isOpen(false);
    credits = saved;
  }

  await viewport(1440, 960);
  await cdp("Page.navigate", { url: origin + "/" });
  await check('location.pathname === "/login" && !localStorage.getItem("studio_token") && !!document.querySelector("#auth-email")', "first visit opens the Drapecam sign-in form");
  await evaluate('document.querySelector("#auth-email").focus()');
  await cdp("Input.insertText", { text: me.email });
  await evaluate('document.querySelector("#auth-password").focus()');
  await cdp("Input.insertText", { text: "test-password" });
  await click('form[aria-label="Log in"] button[type="submit"]');
  await check('location.pathname === "/dashboard"', "first sign-in opens the Drapecam dashboard");
  await title("Welcome, Taylor");
  await cdp("Page.navigate", { url: origin + "/" });
  await check('location.pathname === "/dashboard"', "returning signed-in visitors open the dashboard");
  await title("Welcome, Taylor");
  const modelLibrary = '[...document.querySelectorAll(".dc-section")].find(section => section.querySelector("h2")?.textContent === "Model library")';
  assert.deepEqual(await evaluate(`[...${modelLibrary}.querySelectorAll("a")].map(link => [link.textContent.trim(), link.pathname])`), [
    ["Female models", "/gallery/female"],
    ["Male models", "/gallery/male"],
  ]);
  for (const [collection, gender] of [["female", "woman"], ["male", "man"]]) {
    await click(`.dc-content a[href="/gallery/${collection}"]`);
    const modelCount = models.filter((model) => model.subject_gender === gender).length;
    await check(`location.pathname === "/gallery/${collection}" && document.querySelectorAll('.dc-content .dc-card a[href^="/shoot?reference="]').length === ${modelCount}`, `dashboard opens the ${collection} collection`);
    await visit("/dashboard", "Welcome, Taylor");
  }
  await profileMenu("desktop-account");
  for (const label of ["Home", "Garments", "Photoshoots", "Gallery", "Image tools"]) {
    const item = '[...document.querySelectorAll(".dc-sidebar .dc-nav > :is(a, button)")].find(node => node.textContent.trim() === ' + JSON.stringify(label) + ')';
    const point = await evaluate(`(() => { const { x, y, width, height } = (${item}).getBoundingClientRect(); return { x: x + width / 2, y: y + height / 2 }; })()`);
    await cdp("Input.dispatchMouseEvent", { type: "mouseMoved", ...point });
    await check(`getComputedStyle(${item}).backgroundColor === "rgb(255, 255, 255)"`, label + " has a white hover background");
  }
  await cdp("Input.dispatchMouseEvent", { type: "mouseMoved", x: 0, y: 0 });
  await check('(() => { const button = document.querySelector(".dc-create"); return button && parseFloat(getComputedStyle(button).borderTopLeftRadius) > button.offsetHeight && getComputedStyle(button).backgroundImage.includes("radial-gradient"); })()', "photoshoot action uses the glossy pill");
  await until(() => missingImages.size === 4, "dashboard requests unavailable garment and result images");
  assert.equal(await evaluate('[...document.querySelectorAll("h2")].some(h => ["Recent garments", "Recent results"].includes(h.textContent))'), false);
  missingMedia = false;
  await cdp("Page.reload", { ignoreCache: true });
  await check('[...document.querySelectorAll("h2")].filter(h => ["Recent garments", "Recent results"].includes(h.textContent)).length === 2 && document.querySelector(".dc-card img")?.naturalWidth > 0 && !!document.querySelector(".protected-image__pic")', "dashboard shows both sections when images become available");
  await evaluate('document.querySelector(".dc-sidebar").dataset.testPersistent = "yes"');
  await click(".dc-sidebar button[aria-controls=desktop-collections]");
  await click(".dc-sidebar a[href='/gallery/male']");
  await title("Model library");
  await check('document.querySelector(".dc-sidebar").dataset.testPersistent === "yes" && !!document.querySelector(".dc-sidebar [aria-current=page][href=\\"/gallery/male\\"]")', "persistent sidebar and active collection");
  await check('document.querySelectorAll(".dc-card").length === ' + models.filter((item) => item.subject_gender === "man").length, "male collection");
  await click(".dc-tabs a[href='/gallery/female']");
  await check('location.pathname === "/gallery/female" && document.querySelectorAll(".dc-card").length === ' + models.filter((item) => item.subject_gender === "woman").length, "female collection");
  await check('[...document.querySelectorAll(".dc-card img")].some(img => img.naturalWidth > 0 && img.src.startsWith("blob:") && getComputedStyle(img).objectFit === "contain")', "authenticated images contained");
  assert.ok(previewBatches > 0, "visible reference photos were requested in batches");
  await evaluate("history.back()");
  await check('location.pathname === "/gallery/male"', "browser back");
  await evaluate("history.forward()");
  await check('location.pathname === "/gallery/female"', "browser forward");
  await visit("/model-shoot", "Image tools");
  await check('getComputedStyle(document.querySelector(".dc-sidebar .dc-image-tools[aria-current=page]")).backgroundColor === "rgba(0, 0, 0, 0)"', "current Image tools link has no persistent highlight");
  await check("!!" + selector('.dc-content a[href="/model-shoot/remove-background"]'), "other image tools remain available");
  assert.equal(await evaluate('document.querySelector(".dc-content").textContent.includes("Colour changer")'), false);
  await visit("/model-shoot/remove-background", "Remove background");
  await check(`(() => {
    const form = document.querySelector("form.tool-form");
    const upload = document.querySelector("form .dropzone");
    const preview = [...document.querySelectorAll("#results p")].find(p => p.textContent.includes("compare the result"))?.parentElement;
    return form && upload && preview && getComputedStyle(form).backgroundColor === "rgb(255, 255, 255)"
      && getComputedStyle(preview).backgroundColor === getComputedStyle(upload).backgroundColor
      && getComputedStyle(preview.parentElement).backgroundColor === "rgb(255, 255, 255)";
  })()`, "tool form is neutral and the preview matches the photo upload surface");
  await cdp("Page.navigate", { url: origin + "/model-shoot/colour-changer" });
  await check('location.pathname === "/model-shoot"', "old Colour changer link redirects to Image tools");
  await title("Image tools");
  await visit("/gallery", "Model library");
  await check('!!document.querySelector(".dc-card a[href=\\"/shoot?reference=red_studio\\"]")', "library selection");
  assert.equal(await evaluate('(() => { const style = button => { const css = getComputedStyle(button); return [css.backgroundImage, css.borderTopLeftRadius, css.boxShadow].join("|"); }; return style(document.querySelector(".dc-card .dc-primary")) === style(document.querySelector(".dc-create")); })()'), true);
  await click('.dc-card a[href="/shoot?reference=red_studio"]');
  await title("Create photoshoot");
  await check('!!document.querySelector("[aria-pressed=true]") && location.search.includes("red_studio")', "preselected model");
  await check('!!document.querySelector(".dc-section select option[value=denim]")', "garment selector");
  await evaluate('(() => {const select = document.querySelector(".dc-section select"); select.value = "denim"; select.dispatchEvent(new Event("change", { bubbles: true }));})()');
  await check('document.querySelector(".dc-flow-footer button.dc-primary:not(:disabled)")?.textContent.includes("1 credit")', "compatible model and credit quote");
  const loaders = (n) => `document.querySelectorAll(".dc-generating:not([data-leaving])").length === ${n}`;
  const capture = async (name) => {
    if (!screenshotDir) return;
    await mkdir(screenshotDir, { recursive: true });
    await evaluate('document.querySelector(".dc-generating, #output-verified")?.scrollIntoView({ block: "center" })');
    await delay(500);
    const shot = await cdp("Page.captureScreenshot", { format: "jpeg", quality: 88 });
    await writeFile(path.join(screenshotDir, name + ".jpg"), Buffer.from(shot.data, "base64"));
  };
  postDelay = 1200;
  await click(".dc-flow-footer button.dc-primary");
  await check(`location.pathname === "/shoot" && ${loaders(1)}`, "loading screen appears before the server answers");
  await check('location.pathname === "/shoots/started" && document.body.innerText.includes("Queued")', "generation progress");
  await check(`${loaders(1)} && document.querySelector(".dc-generating").textContent === "GENERATING"`, "queued loading screen invents no stage");
  await check(`!!document.querySelector(".dc-generating [data-loaded] img") && (() => {
    const frame = document.querySelector(".dc-generating").getBoundingClientRect(), roller = document.querySelector(".dc-roller");
    const css = getComputedStyle(roller), blur = parseFloat(getComputedStyle(document.querySelector("[data-loaded] .dc-generating-photo")).filter.slice(5));
    const model = document.querySelector(".dc-generating [src]");
    return roller.children.length === 12 && css.animationDuration === "1.2s" && css.filter === "none" && blur >= 25 && blur <= 35
      && model.src.startsWith("blob:") && model.naturalWidth > 0 && Math.abs(roller.offsetLeft + roller.offsetWidth / 2 - frame.width / 2) < 1 && Math.abs(roller.offsetTop + roller.offsetHeight / 2 - frame.height / 2) < 1;
  })()`, "real model photo is blurred behind a sharp 12 segment spinner");
  record = shoot("started", "processing", [output("one", 0, "generating"), output("two", 1, "pending")]);
  await check(`${loaders(2)} && document.querySelector("#output-one").textContent.includes("Generating your photoshoot…") && !document.querySelector("#output-two").textContent.includes("Generating your photoshoot…")`, "each photo shows its own reported stage");
  await capture("generating-desktop");
  await cdp("Page.reload");
  await check(loaders(2), "loading screen survives a refresh");
  failShoot = true;
  await check(`document.body.innerText.includes("Connection interrupted") && ${loaders(2)}`, "a lost connection keeps the loading screen");
  failShoot = false;
  await check('document.body.innerText.includes("refreshing every") || document.body.innerText.includes("live")', "connection recovered");
  await viewport(390, 844);
  await capture("generating-mobile");
  assert.equal(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), true);
  await viewport(1440, 960);
  // Sample every frame of the reveal: the loading screen may only start fading once the photo is painted.
  await evaluate(`(() => {
    window.emptyFrames = 0; window.crossfade = false;
    const card = document.querySelector("#output-one .dc-output-image"), height = card.offsetHeight;
    (function frame() {
      const cover = card.querySelector(".dc-generating"), photo = card.querySelector(".protected-image__pic");
      const opacity = cover ? +getComputedStyle(cover).opacity : 0;
      if ((opacity < 1 && !photo) || card.offsetHeight !== height) window.emptyFrames++;
      if (opacity > 0 && opacity < 1 && photo) window.crossfade = true;
      requestAnimationFrame(frame);
    })();
  })()`);
  record = shoot("started", "processing", [{ ...examples[0], id: "one" }, output("two", 1, "generating")]);
  await check(`${loaders(1)} && !document.querySelector("#output-one .dc-generating") && window.crossfade`, "finished photo is revealed while the other continues");
  assert.equal(await evaluate("window.emptyFrames"), 0, "the reveal has no empty frame or layout shift");
  const shown = mediaRequests, polled = signed;
  await until(() => signed >= polled + 2, "two more polls");
  assert.equal(mediaRequests, shown, "a finished photo is not downloaded again on every poll");
  record = shoot("started", "failed", [output("one", 0, "failed", false), output("two", 1, "failed", false)]);
  record.error = "No image could be generated";
  await check(`${loaders(0)} && document.body.innerText.includes("No image could be generated") && !!document.querySelector('.dc-content a[href="/shoot?garment=denim&reference=red_studio"]')`, "failure ends loading and offers a retry");
  record = { ...shoot("started", "processing", [output("one", 0, "generating")]), tool: "remove_background", params: {} };
  await visit("/model-shoot/remove-background?shoot=started", "Remove background");
  await check(`${loaders(1)} && document.querySelector(".dc-generating [data-loaded] img")?.src.includes("denim-flat") === true`, "an image tool job in the address reopens to its loading screen");
  record = shoot("started", "done", [examples[0]]);
  await cdp("Page.navigate", { url: origin + "/shoots/started" });
  await check('document.body.innerText.includes("Generation complete")', "generation completion");
  assert.deepEqual(requestBody, { Apparel_id: "denim", preset_id: "studio", num_images: 1, prompt_mode: "realistic", style_id: reference.id, reference_locked: true });
  await visit("/garments/unverified", "Garment details");
  await check('document.body.textContent.includes("needs a new check") && [...document.querySelectorAll("button")].some(b => b.textContent === "Analyse again") && !document.body.textContent.includes("Use in Photoshoot")', "a garment from before verification asks for a new check");
  await visit("/shoots/example", "Denim jacket");
  await check('[...document.querySelectorAll("summary")].some(s => s.textContent === "Give feedback")', "feedback offered on finished photos");
  await evaluate('[...document.querySelectorAll("summary")].find(s => s.textContent === "Give feedback").click()');
  await check('!!document.querySelector("#feedback-comment-verified")', "feedback form opens");
  await evaluate('(() => { const box = document.querySelector("#feedback-comment-verified"); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, "Sleeves are too long"); box.dispatchEvent(new Event("input", { bubbles: true })); })()');
  await check('(() => { const b = [...document.querySelectorAll("button")].find(b => b.textContent === "Save feedback"); return b && !b.disabled; })()', "typed feedback can be saved");
  if (screenshotDir) await writeFile(path.join(screenshotDir, "feedback.jpg"), Buffer.from((await cdp("Page.captureScreenshot", { format: "jpeg", quality: 88, captureBeyondViewport: true })).data, "base64"));
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent === "Save feedback").click()');
  await until(() => savedFeedback?.comment === "Sleeves are too long", "feedback reaches the server");
  await visit("/shoot", "Create photoshoot");
  await check('!!document.querySelector(".dc-heading a[href=\\"/shoot/model\\"]")', "photoshoot page links to choosing a model");
  await cdp("Page.navigate", { url: origin + "/shoot/model" });
  await check('document.body.textContent.includes("Or use a garment you uploaded")', "model shoot offers verified garments");
  if (screenshotDir) await writeFile(path.join(screenshotDir, "model-shoot.jpg"), Buffer.from((await cdp("Page.captureScreenshot", { format: "jpeg", quality: 88 })).data, "base64"));
  await visit("/settings", "Account settings");
  await check('document.querySelectorAll("[role=switch]").length === 2 && document.querySelector("[aria-labelledby=training-consent-label]").disabled', "both consent switches, the second one locked until the first is on");
  await check('document.querySelector(".dc-content a[href=\\"/credits\\"]")?.textContent.trim() === "7 credits"', "balance refreshed in Account settings");
  await click('.dc-content a[href="/credits"]');
  await title("Credits");
  await check('[...document.querySelectorAll(".dc-content p")].some(p => p.textContent.trim() === "7")', "balance refreshed on the Credits page");
  await visit("/shoots/example", "Denim jacket");
  await check('document.querySelector("#output-verified").textContent.includes("Verified") && document.querySelector("#output-unknown").textContent.includes("Verification unknown") && document.querySelector("#output-failed").textContent.includes("Not verified")', "verification states");
  assert.equal(await evaluate('!!document.querySelector("#output-unknown button") && [...document.querySelectorAll("#output-unknown button")].some(b => /^(Keep|Download)$/.test(b.textContent))'), false);
  await evaluate('(() => {const button = ' + selector('[aria-label="Preview photo 1"]') + '; button.focus(); button.click(); return true;})()');
  await check('!!document.querySelector("dialog[open][aria-label=\\"Output 1\\"]")', "output preview");
  await check('document.querySelector("dialog[open]").textContent.includes("Model reference") && getComputedStyle(document.querySelector(".protected-image__print")).display === "none"', "comparison and screen-only preview");
  await escape();
  await check('!document.querySelector("dialog[open]") && document.activeElement.getAttribute("aria-label") === "Preview photo 1"', "close preview with Escape and restore focus");
  assert.equal(downloadCalls, 0, "opening generated photos and previews must not download them");
  await evaluate('[...document.querySelectorAll("#output-verified button")].find(b => b.textContent === "Download").click()');
  await until(async () => downloadCalls === 1 && (await completedDownloads()).length === 1, "download saved to the temporary browser profile");
  await visit("/shoots/download-check", "Denim jacket");
  await check('document.querySelector("#output-unknown").textContent.includes("Verification unknown") && document.querySelector("#output-unknown").textContent.includes("Available in testing mode")', "testing override preserves the verification status");
  await evaluate('[...document.querySelectorAll("#output-unknown button")].find(b => b.textContent === "Keep & download").click()');
  await until(async () => downloadCheck.kept && downloadCalls === 2 && (await completedDownloads()).length === 2, "keep and download saves to the temporary browser profile");
  await visit("/garments?upload=1", "Upload garment");
  await evaluate('(() => {const input = document.querySelector("input[type=file]"); const files = new DataTransfer(); files.items.add(new File(["fixture"], "test.jpg", {type:"image/jpeg"})); input.files = files.files; input.dispatchEvent(new Event("change",{bubbles:true}));})()');
  await check('!!document.querySelector("form button[type=submit]:not(:disabled)")', "valid upload selected");
  await click("form button[type=submit]");
  await title("Garment details");
  await check('document.body.innerText.includes("Analysis complete")', "garment analysis polling");
  assert.equal(uploadCalls, 1);
  assert.deepEqual(uploadBody, { name: "test", category: "top", source_keys: ["test-upload-image/jpeg"] });

  await visit("/shoot", "Create photoshoot");
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent === "Upload garment").click()');
  await check('document.querySelectorAll("form input[type=file]").length === 2 && document.querySelector("form").textContent.includes("Back photo (optional)")', "both garment photo slots are visible");
  assert.equal(await evaluate('getComputedStyle(document.querySelector("form")).backgroundColor'), "rgb(255, 255, 255)");
  assert.equal(await evaluate('document.querySelector("form").textContent.includes("Add a back photo")'), false);
  await evaluate(`(() => {
    const addPhoto = (label, filename, type) => {
      const input = document.querySelector('input[aria-label="' + label + '"]');
      const selection = new DataTransfer();
      selection.items.add(new File(["fixture"], filename, { type }));
      input.files = selection.files;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    };
    addPhoto("Back photo (optional)", "back.png", "image/png");
    if (!document.querySelector("form button[type=submit]").disabled) throw Error("Back photo alone can submit");
    addPhoto("Front photo", "front.jpg", "image/jpeg");
  })()`);
  await check('!!document.querySelector("form button[type=submit]:not(:disabled)")', "front and optional back selected");
  await click("form button[type=submit]");
  await check('location.search.includes("garment=new-with-back")', "new two-photo garment selected in photoshoot");
  assert.equal(uploadCalls, 3);
  assert.deepEqual(uploadBody, { name: "front", category: "top", source_keys: ["test-upload-image/jpeg", "test-upload-image/png"] });

  await viewport(390, 844);
  await click('[aria-label="Open navigation"]');
  await check('document.querySelector("#workspace-nav").open && document.activeElement.getAttribute("aria-label") === "Close navigation"', "mobile drawer focus");
  await profileMenu("mobile-account");
  assert.equal(await evaluate('document.querySelector("#workspace-nav").open'), true, "Esc closes the account card before the drawer");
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
  for (const width of [390, 1440]) {
    await viewport(width, 900);
    await visit("/admin/login", "Admin Login");
    await check(`(() => {
      const email = document.querySelector("#admin-email").getBoundingClientRect();
      const password = document.querySelector("#admin-password").getBoundingClientRect();
      const submit = document.querySelector("form button[type=submit]").getBoundingClientRect();
      return Math.abs(email.left + email.width / 2 - innerWidth / 2) < 1
        && email.left === password.left && email.left === submit.left
        && email.width === password.width && email.width === submit.width;
    })()`, "admin login fields and submit button align at " + width + "px");
  }
  console.log("Browser checks passed for routing, collections, image framing, creation, uploads, credits, verification, downloads, drawer focus and session expiry.");
} finally {
  socket?.close();
  browser.kill();
}
