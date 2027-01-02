import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { test } from "node:test";
import { adminNext, can, permissionFor, viewOnly, type AdminMe } from "../src/lib/admin-access.ts";
import { all, changes, defaults, search, type Module } from "../src/lib/admin-permissions.ts";
import { deviceName } from "../src/lib/when.ts";

const admin = (...permissions: string[]): AdminMe => ({ user_id: "1", email: "a@b.co", name: null, role: "admin", permissions });
const boss: AdminMe = { ...admin(), role: "super_admin" };

test("the longest path decides the permission", () => {
  assert.equal(permissionFor("/admin/security"), "security.view");
  assert.equal(permissionFor("/admin/security/audit"), "audit_logs.view");
  assert.equal(permissionFor("/admin/users/123"), "users.view");
  assert.equal(permissionFor("/admin/blog/new"), "blogs.create");
  assert.equal(permissionFor("/admin/blog/some-id"), "blogs.view");
  assert.equal(permissionFor("/admin"), null);
});

test("every admin page is listed, and an unlisted one is closed", () => {
  const roots = ["src/app/admin/(protected)", "src/app/admin/blog"];
  const pages = roots.flatMap((root) => readdirSync(root, { recursive: true }).map(String).filter((file) => /(^|[\\/])page\.tsx$/.test(file))
    .map((file) => (root.endsWith("blog") ? "/admin/blog/" : "/admin/") + file.replace(/\\/g, "/").replace(/\/?page\.tsx$/, "")).map((path) => path.replace(/\/$/, "")));
  assert.ok(pages.length > 20);
  for (const page of pages) assert.notEqual(permissionFor(page), "unlisted", page);
  assert.equal(permissionFor("/admin/brand-new"), "unlisted");
  assert.equal(can(admin("users.view"), "unlisted"), false);
});

test("super admins may do everything, others only what they were given", () => {
  assert.ok(can(boss, "admins.manage") && can(boss, "anything"));
  assert.ok(can(admin("users.view"), "users.view") && !can(admin("users.view"), "admins.manage"));
  assert.ok(can(admin(), null) && !can(null, null));
});

test("a page says so when nothing on it can be changed", () => {
  assert.ok(viewOnly(admin("blogs.view"), "/admin/blog"));
  assert.ok(!viewOnly(admin("blogs.view", "blogs.edit"), "/admin/blog"));
  assert.ok(!viewOnly(boss, "/admin/blog") && !viewOnly(admin("users.view"), "/admin/users"));
});

test("after login only admin pages are opened", () => {
  assert.equal(adminNext("/admin/users?status=blocked"), "/admin/users?status=blocked");
  for (const bad of [null, "", "//evil.example", "/administrator", "https://evil.example", "/admin/login", "/dashboard", "/\\evil.example"]) assert.equal(adminNext(bad), "/admin");
});

const registry: Module[] = [
  { key: "blogs", label: "Blogs", protected: false, actions: [{ key: "blogs.view", label: "View", default: true, sensitive: false }, { key: "blogs.delete", label: "Delete", default: true, sensitive: true }] },
  { key: "credits", label: "Credits", protected: false, actions: [{ key: "credits.adjust", label: "Adjust balance", default: false, sensitive: true }] },
  { key: "admins", label: "Administrators", protected: true, actions: [{ key: "admins.manage", label: "Manage", default: false, sensitive: true }] },
];

test("permission editor: all, defaults and changes never include protected permissions", () => {
  assert.deepEqual([...all(registry)], ["blogs.view", "blogs.delete", "credits.adjust"]);
  assert.deepEqual([...defaults(registry)], ["blogs.view", "blogs.delete"]);
  const diff = changes(registry, ["blogs.view", "blogs.delete"], new Set(["blogs.view", "credits.adjust", "admins.manage"]));
  assert.deepEqual([diff.granted.map((a) => a.key), diff.revoked.map((a) => a.key), diff.sensitive], [["credits.adjust"], ["blogs.delete"], true]);
  assert.equal(changes(registry, ["blogs.view"], new Set(["blogs.view"])).sensitive, false);
});

test("permission search finds modules and single actions", () => {
  assert.deepEqual(search(registry, "blog").map((m) => m.actions.length), [2]);
  assert.deepEqual(search(registry, "adjust").map((m) => m.key), ["credits"]);
  assert.deepEqual(search(registry, "blogs delete")[0].actions.map((a) => a.key), ["blogs.delete"]);
  assert.equal(search(registry, "").length, 3);
  assert.equal(search(registry, "nothing").length, 0);
});

test("devices are named so that people recognise them", () => {
  assert.equal(deviceName("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"), "Chrome on Windows");
  assert.equal(deviceName("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605 Version/18.0 Safari/604.1"), "Safari on iOS");
  assert.equal(deviceName(null), "Unknown device");
});
