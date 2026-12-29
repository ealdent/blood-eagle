import { createRequire } from "node:module"
import { resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { start } from "./fixture.mjs"

export const root = fileURLToPath(new URL("../../", import.meta.url))
export const app = resolve(root, "examples/pulse/phoenix")
const { chromium } = createRequire(resolve(app, "package.json"))("playwright-core")

export async function board(mode, binary = process.argv[2] ?? resolve(root, "build/phxboard"), { cwd = root, env } = {}) {
  const args = { native: [], socket: ["--javascript"], polling: ["--long-poll"], auto: ["--auto-upload"], external: ["--external-upload"] }[mode]
  if (!args) throw new Error("Unknown browser mode")
  return start(binary, { chromium, args, cwd, env })
}

export function observe(page) {
  const sent = [], received = [], binary = []
  page.on("websocket", ws => {
    ws.on("framesent", ({ payload }) => {
      if (Buffer.isBuffer(payload)) binary.push(payload.length)
      else sent.push(JSON.parse(payload))
    })
    ws.on("framereceived", ({ payload }) => received.push(JSON.parse(String(payload))))
  })
  return { sent, received, binary }
}

export async function connected(page, url) {
  await page.goto(url)
  await page.locator("[data-phx-main].phx-connected #status[data-count]").waitFor()
}
