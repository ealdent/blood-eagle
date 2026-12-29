import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { once } from "node:events"
import { createRequire } from "node:module"
import { createServer } from "node:net"
import { resolve } from "node:path"
import { setTimeout as delay } from "node:timers/promises"

// Each application can bring its own browser fixture. Folio uses the
// existing examples/client toolchain and no runtime packages.
export async function start(binary = "build/reading", { args = [], chromium, cwd, env = {} } = {}) {
  const engine = chromium ?? createRequire(new URL("../../examples/client/package.json", import.meta.url))("playwright-core").chromium
  const temporary = createServer()
  temporary.listen(0, "127.0.0.1")
  await once(temporary, "listening")
  const { port } = temporary.address()
  temporary.close()
  await once(temporary, "close")
  const origin = "http://127.0.0.1:" + port
  const server = spawn(resolve(binary), args, {
    cwd,
    env: { ...process.env, ...env, BLOOD_PORT: String(port) }, stdio: ["ignore", "inherit", "inherit"],
  })
  await once(server, "spawn")
  const exited = once(server, "exit")
  let browser
  async function stop() {
    try { await browser?.close() }
    finally {
      server.kill("SIGTERM")
      const timeout = setTimeout(() => server.kill("SIGKILL"), 5000)
      try { assert.deepEqual(await exited, [0, null], "server shutdown") }
      finally { clearTimeout(timeout) }
    }
  }
  try {
    browser = await engine.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
    for (let i = 0; i < 100; i++) {
      if (server.exitCode !== null) throw new Error("Server exited during startup")
      const health = await fetch(origin + "/favicon.ico").catch(() => null)
      if (health?.status === 204) return { browser, origin, stop }
      await delay(25)
    }
    throw new Error("Server did not start")
  } catch (error) {
    await stop()
    throw error
  }
}
