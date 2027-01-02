import assert from "node:assert/strict";
import { test } from "node:test";
import { canClose, deviceFor, fill, finishWatcher, pictureFor, present, type Content, type Numbers, type Plan } from "../src/lib/subscription-popup.ts";

const numbers: Numbers = { credits: 12, credits_total: 20, trial_credits: 20, trial_days: 7, days_left: 1 };
const noPlan: Plan = { name: "", price: "", billing_cycle: "", features: [] };
const all = { photoshoots: true, uploads: true, downloads: true, tools: true, models: true, styles: true, gallery: true };
const content: Content = {
  label: "TRIAL", heading: "Hi", description: "{trial_days}-day trial", credits_title: "{credits} Credits Left", credits_text: "",
  days_title: "{days_left} Days Left", days_text: "", features_title: "Included:",
  features: [{ text: "{trial_credits} credits", feature: null }, { text: "Uploads", feature: "uploads" }],
  primary: { label: "Pro", href: "/credits" }, secondary: { label: "Trial", href: "" }, compare: { label: "Compare", href: "" }, footnote: "",
  sections: { label: true, credits: true, days: true, progress: true, features: true, plan: true, secondary: true, compare: true, footnote: true },
};

test("texts carry the viewer's numbers, with a correct singular", () => {
  assert.equal(fill("{credits} Free Credits, {days_left} Days Left", numbers, noPlan), "12 Free Credits, 1 Day Left");
  assert.equal(fill("1 Free Credits", numbers, noPlan), "1 Free Credit");
  assert.equal(fill("{trial_days}-day trial, 21 Days, {unknown}", numbers, noPlan), "7-day trial, 21 Days, {unknown}");
  assert.equal(fill("Go {plan}", numbers, noPlan), null);
  assert.equal(fill("  ", numbers, noPlan), null);
});

test("nothing untrue is shown: no plan, no destination, no trial, not included", () => {
  const view = present({ content, numbers, plan: noPlan, included: { ...all, uploads: false } });
  assert.deepEqual([view.plan, view.compare, view.features, view.progress], [null, null, ["20 credits"], { used: 8, total: 20 }]);
  const older = present({ content, numbers: { ...numbers, trial_credits: null, trial_days: null, days_left: null }, plan: noPlan, included: all });
  assert.deepEqual([older.days, older.description, older.features], [null, null, ["Uploads"]]);
  assert.equal(present({ content: { ...content, primary: { label: "Pro", href: "" } }, numbers, plan: noPlan, included: all }).primary, null);
});

test("pictures, screen sizes and a way out", () => {
  const picture = (image: string) => ({ image, focus_x: 50, focus_y: 50, zoom: 1 });
  const images = { desktop: picture("a"), tablet: null, mobile: picture("b") };
  assert.deepEqual((["desktop", "tablet", "mobile"] as const).map((d) => pictureFor(images, d).image), ["a", "a", "b"]);
  assert.deepEqual([1024, 1023, 768, 767].map(deviceFor), ["desktop", "tablet", "tablet", "mobile"]);
  const look = { dismissible: false, overlay: 40, blur: true, animation: "none" as const };
  assert.deepEqual([canClose(look, true), canClose(look, false)], [false, true]);
});

test("a generation that finishes is noticed once; old, failed and unrelated data never are", () => {
  const check = finishWatcher();
  const s = (id: string, status: string) => ({ id, status });
  assert.deepEqual(check([s("old", "done"), s("a", "queued"), s("b", "processing")]), []);
  assert.deepEqual(check(s("a", "processing")), []);
  assert.deepEqual([check(s("a", "done")), check(s("a", "done")), check([s("a", "done"), s("b", "failed")])], [["a"], [], []]);
  assert.deepEqual([check(undefined), check(null), check([null, { id: 3 }])], [[], [], []]);
});
