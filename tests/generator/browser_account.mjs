import assert from "node:assert/strict"
import { readdir, readFile } from "node:fs/promises"
import { join } from "node:path"

// Each browser context gets a fresh account in the generated test app.
// The local mailbox is the same disposable delivery sink used in pulse_forms.py.
export async function signIn(page, mailbox, address, baseURL = 'http://127.0.0.1:' + process.env.BLOOD_PORT) {
  await page.goto("/users/log-in")
  await page.locator('input[autocomplete="email"]').fill(address)
  const sent = page.waitForResponse(res => res.url().endsWith("/users/log-in") &&
    res.request().method() === "POST")
  await page.getByRole("button", {name: "Email me a link"}).click()
  assert.equal((await sent).status(), 200)
  const letters = []
  for (const name of await readdir(mailbox)) {
    if (!name.endsWith(".json")) continue
    const letter = JSON.parse(await readFile(join(mailbox, name), "utf8"))
    if (letter.address === address) letters.push(letter)
  }
  assert.equal(letters.length, 1)
  const target = new URL(letters[0].body)
  assert.equal(target.origin, baseURL)
  await page.goto(target.href)
  await page.getByRole("button", {name: "Confirm sign in"}).click()
  await page.waitForURL("**/users/settings")
}
