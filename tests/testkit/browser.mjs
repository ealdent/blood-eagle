// Submit the forms as returned without page JavaScript. Separate
// contexts exercise same-origin JSON edits and the dashboard reader.
import assert from "node:assert/strict"
import {createRequire} from "node:module"

const {chromium} = createRequire(new URL("../chat/package.json", import.meta.url))("playwright-core")
const base = "http://127.0.0.1:" + process.argv[2]
const editor = base + "/quote/edit"
const submit = base + "/quote"
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})

async function post(page, label, verb, status = 303, wire = submit) {
  const [result] = await Promise.all([
    page.waitForResponse(res => res.url() === wire && res.request().method() === "POST"),
    label === "Enter" ? page.getByRole("spinbutton", {name: "Units"}).press("Enter")
      : page.getByRole("button", {name: label, exact: true}).click(),
  ])
  const request = result.request()
  assert.ok(request.isNavigationRequest())
  assert.equal(request.headers()["x-quote-version"], undefined)
  const data = new URLSearchParams(request.postData())
  assert.deepEqual(data.getAll("_method"), [verb.toLowerCase()])
  assert.equal(data.has("units"), verb === "PATCH")
  assert.equal(data.getAll("_csrf_token").length, 1)
  assert.ok(data.get("_csrf_token"))
  const headers = result.headers()
  assert.equal(result.status(), status)
  assert.equal(headers["x-received-method"], "POST")
  assert.equal(headers["x-quote-desk"], wire === submit ? undefined : "North + West")
  assert.equal(headers["x-quote-guard"], "quantity")
  assert.ok(headers["x-request-id"])
  if (status === 303) {
    assert.equal(headers["x-quote-action"], verb)
    assert.equal(headers.location, "/quote/edit")
    assert.equal(request.redirectedTo()?.method(), "GET")
    await page.getByRole("heading", {name: "Parcel estimate"}).waitFor()
    assert.equal(page.url(), editor)
  } else {
    assert.equal(headers["x-quote-action"], undefined)
    assert.equal(request.redirectedTo(), null)
  }
}

async function editThroughDesk() {
  const session = await browser.newContext({javaScriptEnabled: false})
  const office = "/quote/desks/North%20%2B%20West"
  const wire = base + office + "/quote"
  try {
    const page = await session.newPage()
    page.setDefaultTimeout(15_000)
    await page.goto(editor)
    async function openDesk() {
      await page.getByRole("link", {name: "Open the regional desk"}).click()
      assert.equal(page.url(), base + office + "/edit")
      const forms = page.locator("form")
      assert.equal(await forms.count(), 2)
      for (const form of await forms.all()) {
        assert.equal(await form.getAttribute("method"), "post")
        assert.equal(await form.getAttribute("action"), office + "/quote")
      }
    }
    await openDesk()
    const field = page.getByRole("spinbutton", {name: "Units"})
    await field.fill("8")
    await post(page, "Enter", "PATCH", 303, wire)
    assert.equal(await page.locator("output").textContent(), "296 cents")
    await openDesk()
    assert.equal(await field.inputValue(), "8")
    await post(page, "Clear estimate", "DELETE", 303, wire)
    assert.equal(await field.inputValue(), "")
  } finally {
    await session.close()
  }
}

// A site's own script can take the token from a private document. Return
// only the public result, leaving credentials inside the browser context.
async function deskFetch() {
  const context = await browser.newContext()
  const office = "/quote/desks/North%20%2B%20West"
  try {
    const page = await context.newPage()
    page.setDefaultTimeout(15_000)
    const pageResponse = await page.goto(base + office + "/edit")
    assert.equal(pageResponse.headers()["cache-control"], "no-store")

    async function submitJson(method, withToken = true) {
      return page.evaluate(async ({method, withToken}) => {
        const token = document.querySelector('meta[name="csrf-token"]').content
        const target = new URL(document.querySelector("form[action]").action)
        if (target.origin !== location.origin || !token) throw new Error("Invalid local form")
        target.searchParams.set("_method", "delete")
        const headers = {"Content-Type": "application/json"}
        if (withToken) headers["X-CSRF-Token"] = token
        const response = await fetch(target, {
          method: "POST", credentials: "same-origin", mode: "same-origin", redirect: "error",
          headers, body: JSON.stringify({_method: method, units: 9}),
        })
        const value = response.status === 200 ? await response.json() : null
        return {
          status: response.status,
          cents: value?.cents ?? null,
          guard: response.headers.get("x-quote-guard"),
          original: response.headers.get("x-received-method"),
          action: response.headers.get("x-quote-action"),
        }
      }, {method, withToken})
    }

    assert.deepEqual(await submitJson("PATCH", false),
      {status: 403, cents: null, guard: null, original: "POST", action: null})
    assert.deepEqual(await submitJson("PATCH"),
      {status: 200, cents: 308, guard: "quantity", original: "POST", action: "PATCH"})
    await page.reload()
    const quantity = page.getByRole("spinbutton", {name: "Units"})
    assert.equal(await quantity.inputValue(), "9")
    assert.deepEqual(await submitJson("delete"),
      {status: 204, cents: null, guard: "quantity", original: "POST", action: "DELETE"})
    await page.reload()
    assert.equal(await quantity.inputValue(), "")
  } finally {
    await context.close()
  }
}

async function edit(units, keyboard = false) {
  const session = await browser.newContext({javaScriptEnabled: false})
  try {
    const page = await session.newPage()
    page.setDefaultTimeout(15_000)
    const response = await page.goto(editor)
    assert.equal(response.status(), 200)
    const input = page.getByRole("spinbutton", {name: "Units"})
    assert.equal(await input.inputValue(), "")
    await page.getByText("No estimate yet.", {exact: true}).waitFor()
    const cookies = async () => session.cookies(submit)
    const state = (await cookies()).find(cookie => cookie.name === "_postage")
    assert.ok(state?.httpOnly && state.path === "/quote")
    await input.fill(String(units))
    await post(page, keyboard ? "Enter" : "Update estimate", "PATCH")
    assert.equal(await input.inputValue(), String(units))
    assert.equal(await page.locator("output").textContent(), (200 + 12 * units) + " cents")
    assert.equal((await cookies()).find(cookie => cookie.name === "units")?.value, String(units))
    assert.equal((await session.cookies(base + "/quote-preview")).length, 0)
    const clear = page.getByRole("button", {name: "Clear estimate", exact: true})
    assert.equal(await clear.getAttribute("form"), "clear-estimate")
    assert.equal(await page.locator("form form").count(), 0)
    assert.equal(await page.locator('form#clear-estimate input[name="units"]').count(), 0)
    await input.fill("")
    assert.equal(await page.locator('input[name="units"]:invalid').count(), 1)
    // The button is inside the invalid editor but belongs to its own POST.
    await post(page, "Clear estimate", "DELETE")
    assert.equal(await input.inputValue(), "")
    await page.getByText("No estimate yet.", {exact: true}).waitFor()
    assert.ok(!(await cookies()).some(cookie => cookie.name === "units"))
    // A second delete is refused by the selected route's middleware.
    await post(page, "Clear estimate", "DELETE", 404)
  } finally {
    await session.close()
  }
}

async function compareServices(page) {
  await page.getByRole("link", {name: "Compare delivery"}).click()
  assert.equal(page.url(), base + "/quote/delivery")
  const menu = page.getByRole("listbox", {name: "Delivery services"})
  assert.deepEqual(await menu.locator(":scope > *").evaluateAll(nodes => nodes.map(node => node.localName)),
    ["option", "optgroup", "hr", "option"])
  assert.equal(await menu.locator('option[value="air"]').getAttribute("data-cents"), "780")
  assert.equal(await menu.locator('option[value="sample"]').isDisabled(), true)
  await menu.selectOption(["ground", "air", "pickup"])
  await page.getByRole("button", {name: "Compare services"}).click()
  const target = new URL(page.url())
  assert.equal(target.pathname, "/quote/delivery")
  assert.deepEqual(target.searchParams.getAll("service[]"), ["ground", "air", "pickup"])
  assert.deepEqual(await menu.locator("option:checked").allTextContents(), ["Ground", "Express", "Collect locally"])
  assert.deepEqual(await page.locator("output").allTextContents(), ["284 cents", "780 cents", "0 cents"])
  const cover = page.getByRole("checkbox", {name: "Insure delivery"})
  assert.equal(await page.locator('form#delivery [name="insured"]').count(), 0)
  assert.equal(await page.locator('aside [form="delivery"][name="insured"]').count(), 2)
  assert.equal(await cover.isChecked(), false)
  assert.deepEqual(target.searchParams.getAll("insured"), ["false"])
  await cover.check()
  await page.getByRole("button", {name: "Compare services"}).click()
  assert.deepEqual(new URL(page.url()).searchParams.getAll("insured"), ["false", "true"])
  assert.equal(await cover.isChecked(), true)
  assert.equal(await menu.locator('option[value="air"]').getAttribute("data-cents"), "830")
  assert.deepEqual(await page.locator("output").allTextContents(), ["334 cents", "830 cents", "0 cents"])
  const table = page.getByRole("table", {name: "Selected delivery services"})
  const keys = () => table.locator("tbody#quotes tr").evaluateAll(rows => rows.map(row => row.id))
  await page.getByRole("button", {name: "Table by service"}).click()
  assert.deepEqual(new URL(page.url()).searchParams.getAll("order"), ["service"])
  assert.deepEqual(await keys(), ["offer-ground", "offer-air", "offer-pickup"])
  await page.getByRole("button", {name: "Table by price"}).click()
  assert.deepEqual(new URL(page.url()).searchParams.getAll("order"), ["price"])
  assert.deepEqual(await keys(), ["offer-pickup", "offer-ground", "offer-air"])
  const publicComparison = page.getByRole("link", {name: "Open public comparison"})
  const shared = new URL(await publicComparison.getAttribute("href"), base)
  assert.equal(shared.origin, base)
  assert.equal(shared.pathname, "/rates/shared")
  assert.equal(shared.searchParams.size, 9)
  assert.deepEqual(["0", "1", "2"].map(i => shared.searchParams.get(`choice[${i}][service]`)),
    ["pickup", "ground", "air"])
  const recipient = await browser.newContext({javaScriptEnabled: false})
  try {
    const copy = await recipient.newPage()
    copy.setDefaultTimeout(15_000)
    const response = await copy.goto(shared.href)
    assert.equal(response.status(), 200)
    assert.equal(await response.request().headerValue("cookie"), null)
    assert.equal(await copy.getByRole("heading", {name: "Shared delivery estimate"}).count(), 1)
    assert.deepEqual(await copy.locator("ol output").allTextContents(), ["0 cents", "334 cents", "830 cents"])
    const ground = copy.getByRole("textbox", {name: "Units for Ground"})
    const air = copy.getByRole("textbox", {name: "Units for Express"})
    const pickup = copy.getByRole("textbox", {name: "Units for Collect locally"})
    const recalculate = async expected => {
      const [reply] = await Promise.all([
        copy.waitForResponse(res => res.request().isNavigationRequest() &&
          new URL(res.url()).pathname === "/rates/shared"),
        copy.getByRole("button", {name: "Recalculate"}).click(),
      ])
      assert.equal(reply.status(), expected)
      assert.equal(await reply.request().headerValue("cookie"), null)
    }
    await ground.fill("2+5")
    await air.fill("51")
    await recalculate(422)
    assert.equal(await ground.inputValue(), "2+5")
    assert.equal(await air.inputValue(), "51")
    assert.equal(await pickup.inputValue(), "7")
    assert.equal(await copy.locator("ol output").count(), 0)
    assert.equal(await copy.locator('input[aria-invalid="true"]').count(), 2)
    assert.equal(await ground.getAttribute("aria-invalid"), "true")
    assert.equal(await air.getAttribute("aria-invalid"), "true")
    assert.equal(await pickup.getAttribute("aria-invalid"), null)
    assert.equal(await copy.getByText("Enter a whole number.", {exact: true}).count(), 1)
    assert.equal(await copy.getByText("Choose between 1 and 50 units.", {exact: true}).count(), 1)
    await ground.fill("4")
    await air.fill("3")
    await recalculate(200)
    assert.equal(await copy.locator('input[aria-invalid="true"]').count(), 0)
    assert.deepEqual(await copy.locator("ol output").allTextContents(), ["0 cents", "298 cents", "670 cents"])
    assert.deepEqual(await page.locator("tbody#quotes output").allTextContents(), ["0 cents", "334 cents", "830 cents"])
    console.log("Chromium kept two invalid quantities, then repriced the corrected rows in a fresh browser context.")
    assert.deepEqual(await recipient.cookies(), [])
  } finally {
    await recipient.close()
  }
  console.log("Chromium reopened the ordered comparison from a typed URL with no session or page JavaScript.")
  const express = table.locator("#offer-air")
  assert.equal(await express.getByRole("rowheader").textContent(), "Express")
  assert.equal(await express.locator("output").textContent(), "830 cents")
  await express.getByRole("button", {name: "Only Express"}).click()
  const single = new URL(page.url()).searchParams
  assert.deepEqual(single.getAll("service[]"), ["air"])
  assert.deepEqual(single.getAll("insured"), ["false", "true"])
  assert.ok(!single.has("order"))
  assert.equal(await table.count(), 0)
  assert.deepEqual(await menu.locator("option:checked").allTextContents(), ["Express"])
  assert.deepEqual(await page.locator("output").allTextContents(), ["830 cents"])
  await menu.selectOption(["ground", "air", "pickup"])
  await cover.uncheck()
  await page.getByRole("button", {name: "Compare services"}).click()
  assert.deepEqual(new URL(page.url()).searchParams.getAll("insured"), ["false"])
  assert.equal(await cover.isChecked(), false)
  assert.deepEqual(await page.locator("output").allTextContents(), ["284 cents", "780 cents", "0 cents"])
}

async function pickup() {
  // The form is in depot time. Both browsers must submit the same text.
  for (const timezoneId of ["America/Los_Angeles", "Asia/Tokyo"]) {
    const session = await browser.newContext({javaScriptEnabled: false, timezoneId})
    try {
      const page = await session.newPage()
      page.setDefaultTimeout(15_000)
      await page.goto(editor)
      await page.getByRole("link", {name: "Check pickup hours"}).click()
      const action = base + "/quote/pickup"
      assert.equal(page.url(), action)
      const value = page.getByLabel("Pickup time at the depot")
      const check = page.getByRole("button", {name: "Check time"})
      assert.equal(await value.inputValue(), "2028-02-29T09:07")
      assert.equal(await value.getAttribute("type"), "datetime-local")
      assert.equal(await value.getAttribute("step"), "900")

      // The nearest valid slots are 10:22 and 10:37, anchored at 09:07.
      await value.fill("2028-02-29T10:30")
      assert.equal(await page.locator('input[name="arrival"]:invalid').count(), 1)
      await check.click()
      assert.equal(page.url(), action)
      // A direct GET still goes through the same server-side check.
      const result = await page.goto(action + "?arrival=2028-02-29T10%3A30")
      assert.equal(result.status(), 422)
      assert.equal(await value.inputValue(), "2028-02-29T10:30")
      assert.equal(await value.getAttribute("aria-invalid"), "true")
      await page.getByText("Choose a listed 15-minute interval.", {exact: true}).waitFor()

      await value.fill("2028-02-29T10:37")
      await check.click()
      assert.equal(page.url(), action + "?arrival=2028-02-29T10%3A37")
      assert.equal(await value.inputValue(), "2028-02-29T10:37")
      assert.equal(await value.getAttribute("aria-invalid"), null)
      assert.equal(await page.locator("output").textContent(), "Pickup window includes 2028-02-29T10:37.")
    } finally {
      await session.close()
    }
  }
}

async function split() {
  const session = await browser.newContext({javaScriptEnabled: false})
  const target = base + "/quote/parcels"
  try {
    const page = await session.newPage()
    page.setDefaultTimeout(15_000)
    await page.goto(editor)
    await page.getByRole("link", {name: "Split a shipment"}).click()
    assert.equal(page.url(), target)
    const units = key => page.getByRole("textbox", {name: "Units in parcel " + key, exact: true})
    const legends = () => page.locator("legend").allTextContents()
    const menu = key => page.getByRole("listbox", {name: "Handling for parcel " + key, exact: true})
    const selected = key => menu(key).locator("option:checked").allTextContents()
    async function apply(label, action, status = 303, landing = target) {
      const [result] = await Promise.all([
        page.waitForResponse(res => res.url() === target && res.request().method() === "POST"),
        label === "Enter" ? units(3).press("Enter") : page.getByRole("button", {name: label, exact: true}).click(),
      ])
      const request = result.request()
      assert.ok(request.isNavigationRequest())
      const data = new URLSearchParams(request.postData())
      assert.deepEqual(data.getAll("boxes[_edit]"), [action])
      for (const key of data.getAll("boxes[_order][]")) {
        const notes = data.getAll("boxes[" + key + "][care][]")
        assert.equal(notes[0], "")
        assert.ok(notes.slice(1).every(note => note === "fragile" || note === "upright"))
      }
      assert.equal(data.getAll("_revision").length, 1)
      assert.equal(data.getAll("_csrf_token").length, 1)
      assert.equal(result.status(), status)
      if (status === 303) {
        assert.equal(result.headers().location, new URL(landing).pathname)
        assert.equal(request.redirectedTo()?.method(), "GET")
      } else {
        assert.equal(request.redirectedTo(), null)
      }
      assert.equal(page.url(), landing)
    }

    // The submit bar owns the token and the default submitter. Each
    // detached input, order marker and structural submitter joins it.
    assert.equal(await page.locator('form#shipment input').count(), 1)
    assert.equal(await page.locator('section input[form="shipment"]').count(), 4)
    assert.equal(await menu(1).getAttribute("form"), "shipment")
    assert.equal(await menu(1).getAttribute("name"), "boxes[1][care][]")
    assert.equal(await page.locator('section button[form="shipment"]').count(), 2)
    assert.equal(await units(1).getAttribute("form"), "shipment")
    // Only the structural buttons can submit a blank required control.
    assert.equal(await units(1).inputValue(), "")
    assert.ok(await units(1).getAttribute("required") !== null)
    let submitted = 0
    const count = request => { if (request.method() === "POST") submitted++ }
    page.on("request", count)
    await page.getByRole("button", {name: "Use total"}).click()
    page.off("request", count)
    assert.equal(submitted, 0)
    assert.equal(await page.locator("input:invalid").count(), 1)
    await menu(1).selectOption(["fragile", "upright"])
    await apply("Add parcel", "append")
    assert.deepEqual(await selected(1), ["Fragile", "Keep upright"])
    assert.deepEqual(await selected(2), [])
    assert.deepEqual(await legends(), ["Parcel 1", "Parcel 2"])
    const stable = await units(2).getAttribute("id")
    assert.ok(stable)
    await units(1).fill("2")
    await units(2).fill("3")
    await menu(2).selectOption(["upright"])
    await apply("Move parcel 2 earlier", "earlier:2")
    assert.deepEqual(await selected(1), ["Fragile", "Keep upright"])
    assert.deepEqual(await selected(2), ["Keep upright"])
    assert.deepEqual(await legends(), ["Parcel 2", "Parcel 1"])
    assert.equal(await units(2).getAttribute("id"), stable)
    assert.equal(await units(2).inputValue(), "3")
    assert.equal(await units(1).inputValue(), "2")
    await menu(2).selectOption([])
    await apply("Remove parcel 1", "drop:1")
    assert.deepEqual(await selected(2), [])
    assert.deepEqual(await legends(), ["Parcel 2"])
    await apply("Add at start", "prepend")
    assert.deepEqual(await legends(), ["Parcel 3", "Parcel 2"])
    assert.deepEqual(await selected(3), [])
    await menu(3).selectOption(["fragile"])
    await units(3).fill("bad")
    await apply("Use total", "save", 422)
    await page.getByText("Enter 1 to 1000 units.", {exact: true}).waitFor()
    assert.equal(await units(3).inputValue(), "bad")
    assert.deepEqual(await selected(3), ["Fragile"])
    assert.equal(await units(2).inputValue(), "3")
    await units(3).fill("4")
    // Implicit submission must choose Save, never a structural edit.
    await apply("Enter", "save", 303, editor)
    assert.equal(await page.locator("output").textContent(), "284 cents")
    assert.equal(await page.getByRole("spinbutton", {name: "Units"}).inputValue(), "7")
    await compareServices(page)
    console.log("Chromium kept the service IDs after sorting and opened one quote with its coverage intact.")
    await page.goto(target)
    assert.deepEqual(await selected(3), ["Fragile"])
    assert.deepEqual(await selected(2), [])
  } finally {
    await session.close()
  }
}

async function documents() {
  const session = await browser.newContext({javaScriptEnabled: false})
  try {
    const page = await session.newPage()
    page.setDefaultTimeout(15_000)
    await page.goto(editor)
    await page.getByRole("link", {name: "Preview documents"}).click()
    const route = base + "/quote/proofs"
    assert.equal(page.url(), route)
    const label = page.getByLabel("Optional shipping label", {exact: true})
    const proofs = page.getByLabel("Parcel proofs", {exact: true})
    assert.equal(await page.locator("form#envelope").getAttribute("enctype"), "multipart/form-data")
    assert.equal(await label.getAttribute("multiple"), null)
    assert.equal(await proofs.getAttribute("name"), "parcel[proofs][]")
    assert.equal(await proofs.getAttribute("form"), "envelope")
    assert.ok(await proofs.getAttribute("multiple") !== null)
    assert.equal(await page.locator("form#envelope input[type=file]").count(), 1)
    async function measure(status) {
      const [res] = await Promise.all([
        page.waitForResponse(r => r.url() === route && r.request().method() === "POST"),
        page.getByRole("button", {name: "Measure packet", exact: true}).click(),
      ])
      assert.equal(res.status(), status)
      assert.ok(res.request().isNavigationRequest())
      assert.match(res.request().headers()["content-type"], /^multipart\/form-data; boundary=/)
      assert.equal(res.headers()["cache-control"], "no-store")
      assert.equal(await proofs.inputValue(), "")
      assert.equal(await label.inputValue(), "")
      assert.equal(await page.locator("script").count(), 0)
    }
    await measure(422)
    assert.equal(await proofs.getAttribute("aria-invalid"), "true")
    assert.match(await page.getByRole("alert").textContent(), /one to three proofs/)
    assert.equal(await page.locator("output").count(), 0)
    const file = (name, data) => ({name, mimeType: "application/octet-stream", buffer: Buffer.from(data)})
    await label.setInputFiles(file("label.txt", "cover"))
    await proofs.setInputFiles([file("same.bin", [0x80, 0, 0xff]), file("same.bin", []), file("two.bin", "xy")])
    await measure(200)
    assert.equal(await proofs.getAttribute("aria-invalid"), null)
    assert.deepEqual(await page.getByRole("listitem").allTextContents(), ["3 bytes", "0 bytes", "2 bytes"])
    assert.equal(await page.locator("output").textContent(), "Total of 10 bytes")
    assert.doesNotMatch(await page.locator("main").textContent(), /label\.txt|same\.bin|two\.bin/)
    await proofs.setInputFiles(file("empty.bin", []))
    await measure(200)
    assert.equal(await page.locator("output").textContent(), "Total of 0 bytes")
    assert.equal(await page.getByText("No label", {exact: true}).count(), 1)
  } finally {
    await session.close()
  }
}

async function preferences() {
  const session = await browser.newContext({javaScriptEnabled: false})
  try {
    const page = await session.newPage()
    page.setDefaultTimeout(15_000)
    await page.goto(editor)
    await page.getByRole("link", {name: "Delivery preferences"}).click()
    const path = "/quote/preferences"
    assert.equal(page.url(), base + path)
    const events = "prefs[events][]"
    const days = "prefs[days][]"
    const packed = page.getByRole("checkbox", {name: "Packed", exact: true})
    const sent = page.getByRole("checkbox", {name: "Sent", exact: true})
    const delivered = page.getByRole("checkbox", {name: "Delivered", exact: true})
    const menu = page.getByRole("listbox", {name: "Available days"})
    const times = () => menu.locator("option:checked").allTextContents()
    assert.ok(await packed.isChecked())
    assert.ok(await page.getByRole("checkbox", {name: "Archived"}).isDisabled())
    assert.ok(await menu.getByRole("option", {name: "Sunday"}).isDisabled())
    assert.deepEqual(await times(), ["Weekdays"])
    assert.equal(await page.locator('form#updates [name="prefs[events][]"]').count(), 0)
    async function save(field, values, expected, status = 303, preview = false) {
      const name = field === days ? "Save days" : preview ? "Preview updates" : "Save updates"
      const [res] = await Promise.all([
        page.waitForResponse(r => r.url() === base + path && r.request().method() === "POST"),
        page.getByRole("button", {name, exact: true}).click(),
      ])
      const body = new URLSearchParams(res.request().postData())
      assert.deepEqual(body.getAll(field), ["", ...values])
      assert.ok(!body.has(field === events ? days : events))
      assert.deepEqual(body.getAll("intent"), field === days ? [] : [preview ? "preview" : "save"])
      assert.equal(body.getAll("_csrf_token").length, 1)
      assert.equal(res.status(), status)
      if (status === 303) {
        assert.equal(res.headers().location, path)
        assert.equal(res.request().redirectedTo()?.method(), "GET")
      } else {
        assert.equal(res.headers().location, undefined)
        assert.equal(res.request().redirectedTo(), null)
        assert.ok(!(await res.headersArray()).some(h => h.name.toLowerCase() === "set-cookie"))
      }
      await page.getByRole("heading", {name: "Delivery preferences"}).waitFor()
      assert.equal(await page.locator("output").textContent(), expected)
    }
    // Checkbox order on the wire follows the document, independent of click order.
    await delivered.check()
    await sent.check()
    await save(events, ["packed", "sent", "arrived"], "1 of 3 updates, 1 of 2 day groups", 422)
    assert.ok(await packed.isChecked() && await sent.isChecked() && await delivered.isChecked())
    assert.match(await page.getByRole("alert").textContent(), /up to two distinct/)
    assert.equal(await page.getByText(/No changes saved/).count(), 1)
    assert.equal(await packed.getAttribute("aria-invalid"), "true")
    assert.equal(await menu.getAttribute("aria-invalid"), null)
    await packed.uncheck()
    await save(events, ["sent", "arrived"], "2 of 3 updates, 1 of 2 day groups", 200, true)
    assert.equal(await page.getByText(/Preview only/).count(), 1)
    assert.ok(await sent.isChecked() && await delivered.isChecked() && !(await packed.isChecked()))
    const second = await session.newPage()
    await second.goto(base + path)
    assert.equal(await second.locator("output").textContent(), "1 of 3 updates, 1 of 2 day groups")
    assert.ok(await second.getByRole("checkbox", {name: "Packed"}).isChecked())
    await second.close()
    await save(events, ["sent", "arrived"], "2 of 3 updates, 1 of 2 day groups")
    assert.equal(await page.getByRole("alert").count(), 0)
    assert.deepEqual(await times(), ["Weekdays"])
    await menu.selectOption(["weekday", "sat"])
    await save(days, ["weekday", "sat"], "2 of 3 updates, 2 of 2 day groups")
    assert.ok(await sent.isChecked() && await delivered.isChecked() && !(await packed.isChecked()))
    await sent.uncheck()
    await delivered.uncheck()
    await save(events, [], "0 of 3 updates, 2 of 2 day groups")
    assert.deepEqual(await times(), ["Weekdays", "Saturday"])
    await menu.selectOption([])
    await save(days, [], "0 of 3 updates, 0 of 2 day groups")
    await page.reload()
    assert.deepEqual(await times(), [])
    assert.equal(await page.locator("input:checked").count(), 0)
    assert.equal(await page.locator("script").count(), 0)
    const [reset] = await Promise.all([
      page.waitForResponse(r => r.url() === base + path + "/reset" && r.request().method() === "POST"),
      page.getByRole("button", {name: "Restore defaults", exact: true}).click(),
    ])
    assert.deepEqual([...new URLSearchParams(reset.request().postData()).keys()], ["_csrf_token"])
    assert.equal(reset.status(), 303)
    assert.equal(reset.headers().location, path)
    assert.equal(reset.request().redirectedTo()?.method(), "GET")
    assert.ok(await packed.isChecked())
    assert.deepEqual(await times(), ["Weekdays"])
  } finally {
    await session.close()
  }
}

async function labelProof() {
  const session = await browser.newContext({javaScriptEnabled: false})
  try {
    const page = await session.newPage()
    page.setDefaultTimeout(15_000)
    const path = "/labels/preview"
    const tag = page.getByRole("textbox", {name: "Label code"})
    const note = page.getByRole("textbox", {name: "Handling mark"})
    const copies = page.getByRole("spinbutton", {name: "Copies"})
    const check = page.getByRole("button", {name: "Preview label"})
    const preview = async status => {
      const [response] = await Promise.all([
        page.waitForResponse(res => res.request().isNavigationRequest() &&
          new URL(res.url()).pathname === path),
        check.click(),
      ])
      assert.equal(response.status(), status)
      return new URL(response.url()).searchParams
    }
    const navigations = []
    page.on("request", req => { if (req.isNavigationRequest()) navigations.push(req.url()) })
    await page.goto(base + path)
    assert.equal(await page.locator("input:required").count(), 2)
    assert.equal(await note.getAttribute("maxlength"), "5")
    await check.click()
    await tag.press("A")
    assert.equal(await page.locator("#label--f-tag:invalid").count(), 1)
    await check.click()
    await tag.fill("📦")
    assert.equal(await page.locator("#label--f-tag:valid").count(), 1)
    for (const wrong of ["0", "51", "1.5"]) {
      await copies.fill(wrong)
      assert.equal(await page.locator("#label--f-copies:invalid").count(), 1)
      await check.click()
    }
    assert.deepEqual(navigations, [base + path])
    await copies.fill("3")
    await note.fill("A\nB📦")
    await note.press("End")
    await note.press("x")
    assert.equal(await note.inputValue(), "A\nB📦")
    const sent = await preview(200)
    assert.equal(sent.get("note"), "A\r\nB📦")
    assert.equal(await page.locator("output").textContent(), "3 × 📦")
    assert.equal(await page.locator("pre").textContent(), "A\nB📦")
    // Whitespace passes the browser's presence check. The server
    // additionally checks for non-whitespace before printing a label.
    await tag.fill("   ")
    await preview(422)
    assert.equal(await tag.getAttribute("aria-invalid"), "true")
    assert.equal(await page.locator("output").count(), 0)
    assert.equal(await note.inputValue(), "A\nB📦")
    await tag.fill("AB")
    await preview(200)
    assert.equal(await page.locator("output").textContent(), "3 × AB")
    const malformed = await page.goto(base + path + "?tag=AB&copies=1e1")
    assert.equal(malformed.status(), 422)
    const repair = page.getByRole("textbox", {name: "Copies"})
    assert.equal(await repair.inputValue(), "1e1")
    assert.equal(await repair.getAttribute("aria-invalid"), "true")
    await repair.fill("10")
    await preview(200)
    assert.equal(await copies.inputValue(), "10")
    assert.equal(await page.locator("output").textContent(), "10 × AB")
    assert.equal(await page.locator("script").count(), 0)
    assert.equal(navigations.length, 6)
  } finally {
    await session.close()
  }
}

async function dashboard() {
  const context = await browser.newContext()
  try {
    const page = await context.newPage()
    page.setDefaultTimeout(15_000)
    await page.goto(editor)
    await page.getByRole("spinbutton", {name: "Units"}).fill("4")
    await post(page, "Update estimate", "PATCH")
    // Read the response as text. The fixture does not execute the script.
    const path = "/quote/estimate.js"
    const data = await page.evaluate(async route => {
      const response = await fetch(route)
      return {
        status: response.status,
        isolation: response.headers.get("Cross-Origin-Resource-Policy"),
        type: response.headers.get("Content-Type"),
        body: await response.text(),
      }
    }, path)
    assert.equal(data.status, 200)
    assert.equal(data.isolation, "same-origin")
    assert.equal(data.type, "text/javascript; charset=utf-8")
    assert.equal(data.body, 'const postageEstimate = {"cents":248};')
    // An empty 403 can make Chromium abort the document load. Check
    // the actual response before the browser chooses an error page.
    const [direct] = await Promise.all([
      page.waitForResponse(res => res.url() === base + path && res.request().isNavigationRequest()),
      page.goto(base + path).catch(error => {
        if (!error.message.includes("net::ERR_HTTP_RESPONSE_CODE_FAILURE")) throw error
      }),
    ])
    assert.equal(direct.status(), 403)
    assert.equal(direct.headers()["cross-origin-resource-policy"], "same-origin")
  } finally {
    await context.close()
  }
}

try {
  await Promise.all([edit(7), edit(19, true)])
  await editThroughDesk()
  console.log("Chromium updated and cleared a quote through a POST-only regional desk.")
  await deskFetch()
  console.log("Chromium read a private form token, saved a JSON estimate and cleared it through the same desk.")
  await pickup()
  console.log("Chromium checked the same depot pickup minutes from Los Angeles and Tokyo without page JavaScript.")
  await split()
  await documents()
  console.log("Chromium posted a native multipart chooser, an empty selection and named zero-byte files without page JavaScript.")
  await preferences()
  console.log("Chromium corrected a rejected edit, previewed settings without saving, then saved and cleared both choice groups without page JavaScript.")
  await labelProof()
  console.log("Chromium applied shared text and integer rules and repaired a server validation error without page JavaScript.")
  await dashboard()
  console.log("Chromium fetched a private estimate as text and received 403 on direct navigation.")
  console.log("Chromium saved and reopened per-parcel handling notes after reordering, clearing and correcting detached rows without page JavaScript.")
  console.log("Chromium submitted PATCH, POST and detached DELETE actions, including Clear inside an invalid form without page JavaScript.")
} finally {
  await browser.close()
}
