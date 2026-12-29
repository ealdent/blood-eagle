// The CLI ships one binary. Embed application source as opaque template data,
// with no filesystem dependency in the pure Blood generator package.
import assert from "node:assert/strict"
import { readFileSync, writeFileSync } from "node:fs"
import { pathToFileURL } from "node:url"

for (const [file, names] of [
  ["pulse-client", ["PulseRoot", "pulseForm", "pulseCommand"]],
  ["pulse-push", ["watchPulse"]],
  ["pulse-validate", ["validatePulseFields"]],
  ["pulse-pages", ["pulsePages"]],
]) {
  const client = readFileSync(new URL(`../../examples/pulse/${file}.js`, import.meta.url), "utf8")
  assert.ok(!client.includes('"#'), "client text closes the generated Blood raw string")
  // Import the exact template as an ES module even on Node versions where
  // a .js file outside a package defaults to CommonJS.
  const api = await import("data:text/javascript;base64," + Buffer.from(client).toString("base64"))
  for (const name of names) assert.equal(typeof api[name], "function")
  const stem = file === "pulse-client" ? "pulse_client" : file.replace("-", "_") + "_client"
  const embedded = new URL(`../../pkg/generator/${stem}.blood`, import.meta.url)
  const expected = [
    "/// Generated template data for opt-in JavaScript in a new application.",
    `/// Edit examples/pulse/${file}.js, then run node tests/pulse/client-template.mjs --write.`,
    "namespace generator", "",
    `priv fn ${file.replace("-", "_")}_template() -> str {`,
    '    r##"' + client + '"##',
    "}", "",
  ].join("\n")
  if (import.meta.url === pathToFileURL(process.argv[1]).href && process.argv[2] === "--write") {
    writeFileSync(embedded, expected)
  }
  assert.ok(readFileSync(embedded, "utf8") === expected, "refresh the client with node tests/pulse/client-template.mjs --write")
}
