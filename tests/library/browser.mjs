// A browser without JavaScript completes the form flow, including redirects,
// stale submissions, validation feedback and deletion.
import assert from "node:assert/strict"
import { createRequire } from "node:module"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
try {
  const context = await browser.newContext({
    javaScriptEnabled: false, viewport: {width: 390, height: 844},
    baseURL: "http://127.0.0.1:" + process.env.BLOOD_PORT,
  })
  const page = await context.newPage()
  page.setDefaultTimeout(15000)
  await page.goto("/books/new")
  const title = 'An <unusual> title & notes'
  await page.getByLabel("Title").fill(title)
  await page.getByLabel("Author").fill("A. Writer")
  await page.getByLabel("Publication year").fill("0")
  await page.getByRole("button", {name: "Save book"}).click()
  await page.locator('[aria-invalid="true"]').waitFor()
  assert.equal(await page.getByLabel("Title").inputValue(), title)
  await page.getByLabel("Publication year").fill("2023")
  await page.getByRole("button", {name: "Save book"}).click()
  await page.getByRole("heading", {name: title, exact: true}).waitFor()
  await page.getByText("Book added.", {exact: true}).waitFor()
  const firstPath = new URL(page.url()).pathname
  assert.equal(await page.locator("unusual").count(), 0)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await page.reload()
  assert.equal(await page.getByText("Book added.", {exact: true}).count(), 0)
  await page.getByRole("link", {name: "All books"}).click()
  const filters = page.locator("#filters")
  await filters.waitFor()
  assert.deepEqual(await filters.locator("label").evaluateAll(labels => labels.map(label => [
    label.textContent, label.control?.id, label.control?.name,
  ])), [
    ["Author", "filters--f-author", "author"],
    ["From year", "filters--f-from", "from"],
    ["To year", "filters--f-to", "to"],
    ["Sort by", "filters--f-order", "order"],
  ])
  await filters.getByLabel("Author").fill("A. Writer")
  await filters.getByLabel("From year").fill("2024")
  await filters.getByLabel("Sort by").selectOption("recent")
  await filters.getByRole("button", {name: "Filter books"}).click()
  await page.getByText("No books match these filters.", {exact: true}).waitFor()
  assert.equal(new URL(page.url()).searchParams.get("order"), "recent")
  assert.equal(await filters.getByLabel("Author").inputValue(), "A. Writer")
  assert.equal(await filters.getByLabel("Sort by").inputValue(), "recent")
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await filters.getByLabel("From year").fill("2023")
  await filters.getByRole("button", {name: "Filter books"}).click()
  await page.getByRole("link", {name: "View authors for these filters"}).click()
  await page.getByRole("heading", {name: "Authors", exact: true}).waitFor()
  assert.equal(await page.locator('td[data-col="books"]').textContent(), "1")
  assert.equal(await page.locator('td[data-col="range"]').textContent(), "2023")
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await page.getByRole("link", {name: "Show up to 3 latest titles per author"}).click()
  const latest = page.locator('td[data-col="recent"]').getByRole("link", {name: title, exact: true})
  assert.equal(await latest.getAttribute("href"), firstPath)
  assert.equal(await page.locator("unusual").count(), 0)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await latest.click()
  await page.getByRole("heading", {name: title, exact: true}).waitFor()
  await page.goBack()
  await page.getByRole("link", {name: "Hide titles"}).click()
  assert.equal(await page.locator('[data-col="recent"]').count(), 0)
  await page.getByRole("link", {name: "A. Writer", exact: true}).click()
  assert.equal(await filters.getByLabel("From year").inputValue(), "2023")
  assert.equal(await filters.getByLabel("Author").inputValue(), "A. Writer")
  await page.getByRole("link", {name: title, exact: true}).click()
  await page.getByRole("link", {name: "Edit book"}).click()
  const stale = await context.newPage()
  await stale.goto(page.url())
  await page.getByLabel("Author").fill("Second author")
  await page.getByRole("button", {name: "Save book"}).click()
  await page.getByText("Changes saved.", {exact: true}).waitFor()
  const [conflict] = await Promise.all([
    stale.waitForResponse(response => response.request().method() === "POST"),
    stale.getByRole("button", {name: "Save book"}).click(),
  ])
  assert.equal(conflict.status(), 409)
  await page.getByRole("button", {name: "Remove book"}).click()
  await page.getByText("Book removed.", {exact: true}).waitFor()
  assert.equal(new URL(page.url()).pathname, "/books")
  for (const [book, year] of [["Oak", 2024], ["Elm", 2024], ["Pine", 2021]]) {
    const created = await context.request.post("/api/books", {
      data: {title: book, author: "A & B", year},
    })
    assert.equal(created.status(), 201)
  }
  await page.goto("/books?order=recent&limit=1&author=A%20%26%20B")
  const previous = page.getByRole("link", {name: "Previous page"})
  const next = page.getByRole("link", {name: "Next page"})
  for (const [book, nav] of [["Oak", null], ["Elm", next], ["Pine", next],
                             ["Elm", previous], ["Oak", previous]]) {
    if (nav) await nav.click()
    await page.getByRole("link", {name: book, exact: true}).waitFor()
    assert.equal(await previous.count(), Number(book !== "Oak"))
    assert.equal(await next.count(), Number(book !== "Pine"))
    assert.equal(await filters.getByLabel("Author").inputValue(), "A & B")
    assert.equal(await filters.getByLabel("Sort by").inputValue(), "recent")
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  }
  console.log("Passed Common Shelf without JavaScript, including mobile paging, validation, flash and stale edits.")
} finally {
  await browser.close()
}
