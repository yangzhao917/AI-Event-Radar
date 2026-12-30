// Only public static files get a cache key. HTML and API responses stay fresh.
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";

const check = process.argv.includes("--check");
const versions = new Map();
for (const page of ["index", "admin"]) {
  const path = `web/${page}.html`;
  const source = await readFile(path, "utf8");
  const assets = /((?:src|href)="\/)([\w-]+\.(?:js|css|svg))(?:\?v=[a-f0-9]+)?(?=["#])/g;
  for (const [, , name] of source.matchAll(assets)) {
    if (versions.has(name)) continue;
    const bytes = await readFile(`web/${name}`);
    versions.set(name, createHash("sha256").update(bytes).digest("hex").slice(0, 16));
  }
  const updated = source.replace(assets, (_, prefix, name) =>
    `${prefix}${name}?v=${versions.get(name)}`);
  if (source === updated) continue;
  if (check) {
    console.error(`请执行 npm run build 更新 ${path} 的资源版本`);
    process.exitCode = 1;
  } else {
    await writeFile(path, updated);
  }
}
