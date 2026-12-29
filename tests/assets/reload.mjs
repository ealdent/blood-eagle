import assert from "node:assert/strict"
import {readFile, writeFile, rename} from "node:fs/promises"
import {createRequire} from "node:module"
import {join} from "node:path"

const {chromium} = createRequire(new URL("../chat/package.json", import.meta.url))("playwright-core")
const [root, port] = process.argv.slice(2)
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})

try {
  const page = await browser.newPage()
  page.setDefaultTimeout(20_000)
  const errors = []
  page.on("pageerror", error => errors.push(error.message))
  const url = "http://127.0.0.1:" + port + "/reload.html"
  await page.goto(url)
  await page.getByText("Watching files", {exact: true}).waitFor()
  const before = await page.evaluate(() => performance.timeOrigin)
  const file = join(root, "reload.html")
  const markup = await readFile(file, "utf8")
  const temporary = join(root, ".before-rename")
  await writeFile(temporary, markup.replace("Watch this page", "Fresh from disk"))
  await rename(temporary, file)
  await page.getByRole("heading", {name: "Fresh from disk"}).waitFor()
  await page.getByText("Watching files", {exact: true}).waitFor()
  assert.ok(await page.evaluate(() => performance.timeOrigin) > before)
  assert.deepEqual(errors, [])
  console.log("Chromium received the event, reloaded the edited page and reconnected")
} finally {
  await browser.close()
}
