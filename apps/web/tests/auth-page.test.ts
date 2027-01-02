import assert from "node:assert/strict";
import { test } from "node:test";
import { explainError, googleError, modeOf, validateAuth } from "../src/lib/auth-form.ts";
import { DEFAULT_IMAGE_SRC, DEFAULT_PICTURE, DEFAULT_TEXT, cropStyle, dragPicture, pictureSrc, sameAuthContent } from "../src/lib/auth-page.ts";

const empty = { brand_name: "", name: "", email: "", password: "" };

test("each form only validates the fields it shows", () => {
  assert.deepEqual(Object.keys(validateAuth("login", empty)), ["email", "password"]);
  assert.deepEqual(Object.keys(validateAuth("signup", empty)), ["brand_name", "email", "password"]);
  assert.deepEqual(Object.keys(validateAuth("forgot", empty)), ["email"]);
  assert.deepEqual(Object.keys(validateAuth("reset", empty)), ["password"]);
});

test("email and password rules", () => {
  for (const email of ["a", "a@b", "a b@c.com"]) assert.ok(validateAuth("forgot", { ...empty, email }).email);
  assert.deepEqual(validateAuth("forgot", { ...empty, email: " name@brand.com " }), {});
  // An existing account's password is the server's to judge; only a new one has a minimum length
  assert.equal(validateAuth("login", { ...empty, password: "short" }).password, undefined);
  assert.ok(validateAuth("signup", { ...empty, password: "1234567" }).password);
});

test("server answers become messages people can act on", () => {
  assert.equal(explainError({ status: 409, code: "email_taken" }).field, "email");
  assert.match(explainError(new TypeError("Failed to fetch")).message, /connection/);
  assert.match(explainError({ status: 500, message: "Request failed (500)" }).message, /our side/);
  assert.equal(explainError({ status: 401, code: "invalid_credentials", message: "Email or password is incorrect" }).message, "Email or password is incorrect");
  assert.equal(googleError("<script>"), undefined);
  assert.ok(googleError("google_anything"));
});

test("paths map to forms", () => {
  assert.equal(modeOf("/signup"), "signup");
  assert.equal(modeOf("/reset-password"), "reset");
  assert.equal(modeOf("/elsewhere"), "login");
});

test("picture sources", () => {
  assert.equal(pictureSrc("none"), null);
  assert.equal(pictureSrc("default"), DEFAULT_IMAGE_SRC);
  assert.equal(pictureSrc("abc"), "/api/v1/auth/page/image/abc");
  assert.equal(cropStyle(DEFAULT_PICTURE).transform, undefined);
});

test("a change of words counts as a change, spaces at the ends do not", () => {
  const page = { ...DEFAULT_PICTURE, text: DEFAULT_TEXT };
  assert.ok(sameAuthContent(page, { ...page, text: { ...DEFAULT_TEXT, heading: ` ${DEFAULT_TEXT.heading} ` } }));
  assert.ok(!sameAuthContent(page, { ...page, text: { ...DEFAULT_TEXT, highlight: "" } }));
});

test("dragging follows the pointer and stops at the edges", () => {
  const start = { ...DEFAULT_PICTURE, focus_x: 50, focus_y: 50 };
  const frame = { width: 100, height: 100 };
  const wide = { width: 400, height: 200 }; // covers the frame as 200 x 100: 100 px to spare sideways, none vertically
  assert.deepEqual(dragPicture(start, 10, 30, frame, wide), { ...start, focus_x: 40 });
  assert.equal(dragPicture(start, -500, 0, frame, wide).focus_x, 100);
  const zoomed = dragPicture({ ...start, zoom: 2 }, 30, 10, frame, wide); // 400 x 200: 300 and 100 px to spare
  assert.deepEqual([zoomed.focus_x, zoomed.focus_y], [40, 40]);
});
