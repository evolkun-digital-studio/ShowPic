// Run an unchanged frontend copy; Next's generated files stay inside this container.
import fs from "node:fs";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";

const destination = "/tmp/drapecam-admin-web";
const excluded = new Set(["node_modules", ".next", ".next-dev", ".git", ".npmrc"]);
fs.cpSync("/app", destination, {
  recursive: true,
  filter: (source) => !excluded.has(path.basename(source)) && !path.basename(source).startsWith(".env"),
});
const wanted = JSON.parse(fs.readFileSync(path.join(destination, "package.json"))).dependencies.next;
const installed = JSON.parse(fs.readFileSync("/app/node_modules/next/package.json")).version;
if (wanted === installed) {
  fs.symlinkSync("/app/node_modules", path.join(destination, "node_modules"), "dir");
} else {
  // Install the repository's lockfile in this isolated copy only; never change the user's dependency volume.
  const install = spawnSync("npm", ["ci", "--ignore-scripts", "--no-audit", "--no-fund"], {
    cwd: destination, env: process.env, stdio: "inherit",
  });
  if (install.status !== 0) process.exit(install.status ?? 1);
}
const child = spawn(process.execPath, [path.join(destination, "node_modules/next/dist/bin/next"), "dev", destination,
                                      "--hostname", "0.0.0.0", "--port", "3001"], {
  cwd: destination,
  env: process.env,
  stdio: "inherit",
});
for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, () => child.kill(signal));
child.on("exit", (code) => process.exit(code ?? 1));
