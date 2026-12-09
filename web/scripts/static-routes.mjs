// Next static builds on Windows can nest a route's page payload (out/<route>/__next.<route>/__PAGE__.txt)
// instead of writing it flat, and client navigation then fails. Copy it to the flat name. A no-op elsewhere.
// From Vasif's branch integrate/dec08-jury (388b8a4).
import { copyFileSync, existsSync, readdirSync } from "node:fs";
for (const route of readdirSync("out", { withFileTypes: true })) {
  if (!route.isDirectory()) continue;
  const base = "out/" + route.name + "/__next." + route.name;
  if (existsSync(base + "/__PAGE__.txt")) copyFileSync(base + "/__PAGE__.txt", base + ".__PAGE__.txt");
}
