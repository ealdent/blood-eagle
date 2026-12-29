import assert from "node:assert/strict"
import { after, before, test } from "node:test"
import { start } from "./fixture.mjs"
import "./client-template.mjs"

let browser, origin, stop
before(async () => {
  const fixture = await start(process.argv[2])
  browser = fixture.browser
  origin = fixture.origin
  stop = fixture.stop
})
after(async () => { await stop?.() })

async function open(t, options = {}) {
  const context = await browser.newContext(options)
  t.after(() => context.close())
  const page = await context.newPage()
  const errors = []
  page.on("pageerror", error => errors.push(error))
  t.after(() => assert.deepEqual(errors, []))
  page.setDefaultTimeout(15000)
  return page
}

async function pulseReady(page) {
  await page.goto(origin)
  await page.waitForSelector("#connection[data-live]")
}

async function version(page, revision) {
  await page.waitForSelector('#shelf[data-live-version="' + revision + '"]')
}

function wire(page) {
  const replies = []
  page.on("websocket", socket => {
    socket.on("framereceived", ({ payload }) => {
      const [, , topic, event, data] = JSON.parse(String(payload))
      if (topic === "pulse:shelf" && event === "phx_reply") replies.push(data)
    })
  })
  return replies
}

test("forms and direct filter links work without scripting", async t => {
  const page = await open(t, { javaScriptEnabled: false, viewport: { width: 390, height: 844 } })
  await page.goto(origin)
  const overlong = "雪".repeat(121)
  await page.getByLabel("Book title", { exact: true }).fill(overlong)
  await page.getByRole("button", { name: "Add book" }).click()
  await page.getByRole("alert").waitFor()
  assert.equal(await page.getByLabel("Book title", { exact: true }).inputValue(), overlong)
  await page.getByLabel("Book title", { exact: true }).fill("Cold & <Clear>")
  await page.getByRole("button", { name: "Add book" }).click()
  await page.getByRole("heading", { name: "Cold & <Clear>" }).waitFor()
  await page.getByRole("button", { name: "Finished reading Cold & <Clear>" }).click()
  await page.getByRole("link", { name: /^Finished/ }).click()
  assert.equal(page.url(), origin + "/?show=finished")
  assert.equal(await page.locator("article").count(), 2)
  assert.equal(await page.locator("article clear").count(), 0)
  await page.getByRole("button", { name: "Remove Cold & <Clear>" }).click()
  assert.equal(await page.locator("article").count(), 1)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
})

test("the WebSocket sends changed regions, preserves nodes and follows browser history", async t => {
  const page = await open(t)
  const replies = wire(page)
  const documents = []
  page.on("request", request => { if (request.isNavigationRequest()) documents.push(request.url()) })
  await pulseReady(page)
  assert.equal(replies[0].status, "ok")
  assert.equal(replies[0].response.shelf.changes.write.length, 0)
  assert.equal(replies[0].response.memo.patch.changes.write.length, 0)
  await page.getByLabel("Book title", { exact: true }).fill("My unfinished draft")
  await page.locator('[data-live-key="book-3"] h2').evaluate(node => { node.dataset.keep = "yes" })
  await page.getByRole("button", { name: "Move The Blue Castle to top" }).click()
  await version(page, 1)
  assert.equal(await page.locator("article h2").first().textContent(), "The Blue Castle")
  assert.equal(await page.locator("article h2").first().getAttribute("data-keep"), "yes")
  const delta = replies.at(-1).response.changes
  assert.deepEqual(delta.place, [{ key: "book-3", before: "book-1" }])
  assert.ok(delta.write.every(({ key }) => !key.startsWith("book-")))
  await page.getByRole("button", { name: "Finished reading The Wind in the Willows" }).click()
  await version(page, 2)
  assert.deepEqual(replies.at(-1).response.changes.write.map(row => row.key), ["filters", "note", "book-1"])
  await page.getByRole("link", { name: /^Finished/ }).click()
  await version(page, 3)
  assert.equal(page.url(), origin + "/?show=finished")
  assert.equal(await page.locator("article").count(), 2)
  await page.goBack()
  await version(page, 4)
  assert.equal(page.url(), origin + "/")
  assert.equal(await page.locator("article").count(), 3)
  assert.equal(await page.getByLabel("Book title", { exact: true }).inputValue(), "My unfinished draft")
  assert.deepEqual(documents, [origin + "/"])
})

test("validation errors, escaping and a private shelf survive mobile browsing", async t => {
  const page = await open(t, { viewport: { width: 360, height: 800 } })
  await pulseReady(page)
  const add = page.getByRole("button", { name: "Add book" })
  await add.click()
  await version(page, 1)
  assert.match(await page.getByRole("alert").textContent(), /Enter a title/)
  assert.equal(await page.getByLabel("Book title", { exact: true }).getAttribute("aria-invalid"), "true")
  const title = "Ice & <strong>Fire</strong>"
  await page.getByLabel("Book title", { exact: true }).fill(title)
  await add.click()
  await version(page, 2)
  assert.equal(await page.getByRole("alert").count(), 0)
  assert.equal(await page.getByRole("heading", { name: title }).count(), 1)
  assert.equal(await page.locator("article strong").count(), 0)
  assert.equal(await page.getByLabel("Book title", { exact: true }).inputValue(), "")
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  const separate = await open(t)
  await pulseReady(separate)
  assert.equal(await separate.getByRole("heading", { name: title }).count(), 0)
  await page.reload()
  await page.waitForSelector("#connection[data-live]")
  assert.equal(await page.getByRole("heading", { name: title }).count(), 1)
  await page.getByRole("button", { name: "Remove " + title }).click()
  await version(page, 3)
  assert.equal(await page.getByRole("heading", { name: title }).count(), 0)
})

test("a stale tab receives the current snapshot without applying its event", async t => {
  const first = await open(t)
  await pulseReady(first)
  const second = await first.context().newPage()
  second.setDefaultTimeout(15000)
  const replies = wire(second)
  await pulseReady(second)
  await first.getByLabel("Book title", { exact: true }).fill("Newer shelf")
  await first.getByRole("button", { name: "Add book" }).click()
  await version(first, 1)
  const remove = second.getByRole("button", { name: "Remove The Secret Garden" })
  await remove.click()
  await version(second, 1)
  assert.equal(replies.at(-1).response.reset, true)
  assert.equal(await second.getByRole("heading", { name: "Newer shelf" }).count(), 1)
  assert.equal(await second.getByRole("heading", { name: "The Secret Garden" }).count(), 1)
  await remove.click()
  await version(second, 2)
  assert.equal(await second.getByRole("heading", { name: "The Secret Garden" }).count(), 0)
})

test("a lost acknowledgement reconnects by revision and never replays a submission", async t => {
  const page = await open(t)
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          if (window.dropReply) {
            window.dropReply = false
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  const replies = wire(page)
  await pulseReady(page)
  await page.getByLabel("Book title", { exact: true }).fill("A single copy")
  await page.evaluate(() => { window.dropReply = true })
  await page.getByRole("button", { name: "Add book" }).click()
  await version(page, 1)
  await page.waitForSelector("#connection[data-live]")
  assert.equal(replies.at(-1).response.shelf.reset, true)
  assert.equal(await page.getByRole("heading", { name: "A single copy" }).count(), 1)
  await page.getByRole("button", { name: "Remove A single copy" }).click()
  await version(page, 2)
  assert.equal(await page.getByRole("heading", { name: "A single copy" }).count(), 0)
})

test("a browser without the socket API falls back to ordinary forms", async t => {
  const page = await open(t)
  await page.addInitScript(() => { window.WebSocket = undefined })
  await page.goto(origin)
  assert.equal(await page.locator("#connection").textContent(), "Standard HTML")
  const posted = page.waitForResponse(origin + "/event")
  await page.getByLabel("Book title", { exact: true }).fill("Offline draft")
  await page.getByRole("button", { name: "Add book" }).click()
  assert.equal((await posted).status(), 303)
  await page.getByRole("heading", { name: "Offline draft" }).waitFor()
})

test("concurrent form submissions on one revision can commit at most once", async t => {
  const page = await open(t)
  await pulseReady(page)
  const statuses = await page.evaluate(async () => {
    const csrf = document.querySelector('[name="_csrf_token"]').value
    const version = document.getElementById("revision").value
    return Promise.all(Array.from({ length: 8 }, async () => {
      const reply = await fetch("/event", {
        method: "POST", redirect: "manual",
        body: new URLSearchParams({ _csrf_token: csrf, version, intent: "add", title: "Submit once" }),
      })
      return reply.type === "opaqueredirect" ? "redirect" : reply.status
    }))
  })
  assert.equal(statuses.filter(status => status === "redirect").length, 1)
  assert.ok(statuses.every(status => ["redirect", 409, 503].includes(status)))
  await pulseReady(page)
  assert.equal(await page.getByText("Submit once", { exact: true }).count(), 1)
  assert.equal(await page.locator("#revision").inputValue(), "1")
})

async function chooseFile(page, text) {
  const section = page.locator("details")
  if (!await section.evaluate(element => element.open)) await section.locator("summary").click()
  await page.locator("#titles").setInputFiles({ name: "titles.txt", mimeType: "text/plain", buffer: Buffer.from(text) })
  await page.getByRole("button", { name: "Import titles" }).click()
}

test("a native multipart upload imports the complete text file without scripting", async t => {
  const page = await open(t, { javaScriptEnabled: false })
  await page.goto(origin)
  const posted = page.waitForResponse(origin + "/import")
  await chooseFile(page, "A & B\r\n\nAnother <Title>\n")
  assert.equal((await posted).status(), 303)
  await page.getByRole("heading", { name: "Another <Title>" }).waitFor()
  assert.equal(await page.locator("article").count(), 5)
  assert.equal(await page.locator("#revision").inputValue(), "1")
  await chooseFile(page, "Not committed\n" + "x".repeat(121))
  await page.getByText("Each title can have at most 120 characters.").waitFor()
  assert.equal(await page.locator("article").count(), 5)
  assert.equal(await page.getByRole("heading", { name: "Not committed" }).count(), 0)
})

test("a multi-chunk upload validates off the socket thread and commits one revision", async t => {
  const page = await open(t, { viewport: { width: 390, height: 844 } })
  const replies = wire(page)
  await pulseReady(page)
  const books = Array.from({ length: 8 }, (_, i) => "Part " + (i + 1) + " " + "本".repeat(53))
  await chooseFile(page, books.join("\n"))
  await version(page, 1)
  assert.equal(await page.locator("article").count(), 11)
  assert.equal(await page.locator(".note").textContent(), "Imported 8 books.")
  const chunks = replies.filter(reply => reply.response.status === "receiving")
  assert.deepEqual(chunks.map(reply => reply.response.received), [0, 512, 1024])
  assert.ok(replies.some(reply => reply.response.status === "working"))
  assert.equal(replies.at(-1).response.status, "done")
  assert.equal(await page.locator("#import-version").inputValue(), "1")
  assert.equal(await page.evaluate(() => document.body.scrollWidth <= innerWidth), true)
  await chooseFile(page, Buffer.from([255, 254, 0]))
  await version(page, 2)
  assert.equal(await page.locator(".note").textContent(), "Choose a UTF-8 text file.")
  assert.equal(await page.locator("article").count(), 11)
  await chooseFile(page, "A single valid book")
  await version(page, 3)
  assert.equal(await page.locator("article").count(), 12)
})

test("cancelling an acknowledged upload frees the transfer and leaves the shelf unchanged", async t => {
  const page = await open(t)
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const reply = JSON.parse(event.data)[4].response
          if (reply?.status === "receiving" && reply.received === 512 && !window.cancelled) {
            window.cancelled = true
            document.getElementById("cancel-import").click()
          }
        })
      }
    }
  })
  await pulseReady(page)
  await chooseFile(page, ("A long list of titles\n").repeat(30))
  await page.getByText("Import cancelled.").waitFor()
  assert.equal(await page.locator("#revision").inputValue(), "0")
  assert.equal(await page.locator("article").count(), 3)
  await chooseFile(page, "One new title")
  await version(page, 1)
  assert.equal(await page.locator("article").count(), 4)
})

test("a Pulse browser without file reading support uses the multipart form", async t => {
  const page = await open(t)
  await page.addInitScript(() => { File.prototype.arrayBuffer = undefined })
  await pulseReady(page)
  const posted = page.waitForResponse(origin + "/import")
  await chooseFile(page, "Clouds over the river")
  assert.equal((await posted).status(), 303)
  await page.getByRole("heading", { name: "Clouds over the river" }).waitFor()
  assert.equal(await page.locator("#revision").inputValue(), "1")
})

test("a native nested editor keeps drafts attached to their books through moves and validation", async t => {
  const page = await open(t, { javaScriptEnabled: false, viewport: { width: 375, height: 820 } })
  await page.goto(origin)
  await page.getByRole("link", { name: "Edit books" }).click()
  await page.waitForURL(origin + "/edit")
  assert.equal(await page.locator("script").count(), 0)
  const title = page.locator("#f-books-1-title")
  const author = page.locator("#f-books-1-author")
  await title.fill("Ice & <Fire>")
  await author.fill("An Author")
  await page.locator("#f-books-1-finished").check()
  const down = page.getByRole("button", { name: "Move book 1 down" })
  const target = await down.boundingBox()
  assert.ok(target.width >= 44 && target.height >= 44)
  await down.click()
  assert.equal(new URL(page.url()).hash, "#position-1")
  const ids = () => page.locator('input[name="books[_order][]"]').evaluateAll(nodes => nodes.map(node => node.value))
  assert.deepEqual(await ids(), ["2", "1", "3"])
  assert.equal(await title.inputValue(), "Ice & <Fire>")
  assert.equal(await page.locator("#f-books-1-finished").isChecked(), true)
  await page.locator("#f-books-3-title").fill(" ")
  const save = () => page.getByRole("button", { name: "Save changes" }).click()
  const invalid = page.waitForResponse(origin + "/edit")
  await save()
  assert.equal((await invalid).status(), 422)
  assert.equal(await page.locator("#f-books-3-title").getAttribute("aria-invalid"), "true")
  assert.equal(await page.locator("[autofocus]").getAttribute("id"), "f-books-3-title")
  assert.deepEqual(await ids(), ["2", "1", "3"])
  assert.equal(await author.inputValue(), "An Author")
  assert.equal(await page.evaluate(() => document.body.scrollWidth <= innerWidth), true)
  await page.locator("#f-books-3-title").fill("The Blue Castle")
  await save()
  await page.waitForURL(origin + "/")
  assert.deepEqual(await page.locator("article h2").allTextContents(), ["The Secret Garden", "Ice & <Fire>", "The Blue Castle"])
  assert.equal(await page.locator('[data-live-key="book-1"] .summary p').textContent(), "An Author")
  assert.equal(await page.locator('[data-live-key="book-1"] .status').getAttribute("aria-pressed"), "true")
  assert.equal(await page.locator("#revision").inputValue(), "1")
})

test("saving a stale batch cannot overwrite an event from another tab", async t => {
  const page = await open(t)
  await pulseReady(page)
  const editor = await page.context().newPage()
  await editor.goto(origin + "/edit")
  await editor.locator("#f-books-1-title").fill("Older title")
  await page.locator('[data-live-key="book-1"] .status').click()
  await version(page, 1)
  const conflict = editor.waitForResponse(origin + "/edit")
  await editor.getByRole("button", { name: "Save changes" }).click()
  assert.equal((await conflict).status(), 409)
  await editor.getByText(/The shelf changed/).waitFor()
  assert.equal(await editor.locator("#f-books-1-finished").isChecked(), true)
  assert.equal(await editor.locator("#f-books-1-title").inputValue(), "The Wind in the Willows")
  assert.equal(await editor.locator('[name="version"]').inputValue(), "1")
  assert.equal(await editor.evaluate(() => document.body.scrollWidth <= innerWidth), true)
})

test("replacing the Pulse stream validates first and changes only the book regions and counts", async t => {
  const page = await open(t)
  const replies = wire(page)
  await pulseReady(page)
  await page.locator("details summary").click()
  const replace = page.getByRole("checkbox", { name: "Replace all existing books" })
  await replace.check()
  await chooseFile(page, "Partial\n" + "x".repeat(121))
  await version(page, 1)
  assert.equal(await page.locator("article").count(), 3)
  assert.equal(await replace.isChecked(), false)
  await replace.check()
  await chooseFile(page, "A new start\nSecond chapter")
  await version(page, 2)
  const patch = replies.at(-1).response.patch
  assert.equal(patch.reset, false)
  assert.deepEqual(patch.changes.remove, ["book-1", "book-2", "book-3"])
  assert.deepEqual(patch.changes.write.filter(item => item.key.startsWith("book-")).map(item => item.key),
    ["book-4", "book-5"])
  assert.equal(patch.changes.write.some(item => item.key === "entry"), false)
  assert.deepEqual(await page.locator("article h2").allTextContents(), ["A new start", "Second chapter"])
  assert.equal(await replace.isChecked(), false)
})

test("replacing from an ordinary multipart form uses the same stream reset", async t => {
  const page = await open(t, { javaScriptEnabled: false })
  await page.goto(origin)
  await page.locator("details summary").click()
  await page.getByRole("checkbox", { name: "Replace all existing books" }).check()
  await chooseFile(page, "Another shelf")
  await page.getByText("Replaced all books on your shelf.").waitFor()
  assert.deepEqual(await page.locator("article h2").allTextContents(), ["Another shelf"])
  assert.equal(await page.locator("#revision").inputValue(), "1")
})

test("a maximum-size shelf accepts all edited Unicode fields in one bounded form post", async t => {
  const page = await open(t)
  await pulseReady(page)
  await page.locator("details summary").click()
  await page.getByRole("checkbox", { name: "Replace all existing books" }).check()
  await chooseFile(page, Array.from({ length: 40 }, (_, n) => "Book " + n).join("\n"))
  await version(page, 1)
  const result = await page.evaluate(async () => {
    const load = new DOMParser()
    const current = load.parseFromString(await (await fetch("/edit")).text(), "text/html")
    const form = new URLSearchParams(new FormData(current.querySelector("#editor")))
    form.set("intent", "save")
    const symbol = String.fromCodePoint(0x1f4d6)
    for (const id of form.getAll("books[_order][]")) {
      form.set("books[" + id + "][title]", symbol.repeat(120))
      form.set("books[" + id + "][author]", symbol.repeat(80))
    }
    const saved = await fetch("/edit", { method: "POST", body: form })
    const content = load.parseFromString(await saved.text(), "text/html")
    return {
      size: form.toString().length, status: saved.status, redirected: saved.redirected,
      titles: [...content.querySelectorAll("article h2")].filter(el => el.textContent === symbol.repeat(120)).length,
      authors: [...content.querySelectorAll("article .summary p")].filter(el => el.textContent === symbol.repeat(80)).length,
      revision: content.getElementById("revision")?.value,
    }
  })
  assert.ok(result.size > 96000 && result.size < 131072)
  assert.equal(result.status, 200)
  assert.equal(result.redirected, true)
  assert.equal(result.titles, 40)
  assert.equal(result.authors, 40)
  assert.equal(result.revision, "2")
})

test("the larger editor budget leaves the event and import limits intact", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const statuses = await page.evaluate(async () => {
    async function post(url, type, body) {
      const result = await fetch(url, { method: "POST", headers: { "Content-Type": type }, body })
      await result.text()
      return result.status
    }
    const form = "application/x-www-form-urlencoded"
    return [
      await post("/event", form, "x".repeat(4097)),
      await post("/import", "multipart/form-data; boundary=example", "x".repeat(6145)),
      await post("/edit", form, Array(204).fill("x=1").join("&")),
      await post("/edit", "text/plain", "not a form"),
    ]
  })
  assert.deepEqual(statuses, [413, 413, 413, 415])
})

const memoInput = page => page.getByLabel("Reading note", { exact: true })
const saveNote = page => page.getByRole("button", { name: "Save note" }).click()
const noteVersion = (page, n) => page.waitForSelector('#memo[data-live-version="' + n + '"]')
const progressLink = page => page.getByRole("link", { name: "Progress", exact: true })
const reportTitle = page => page.getByRole("heading", { name: "Reading progress" })

test("Pulse visits and filter patches traverse real browser history while preserving a sticky draft", async t => {
  const page = await open(t)
  const documents = []
  const replies = wire(page)
  page.on("request", request => { if (request.isNavigationRequest()) documents.push(request.url()) })
  await pulseReady(page)
  const history = await page.evaluate(() => window.history.length)
  await memoInput(page).fill("An unsaved thought")
  await memoInput(page).evaluate(input => { input.dataset.identity = "preserved" })
  await page.getByLabel("Book title", { exact: true }).fill("A draft for later")
  await page.getByRole("link", { name: /^Finished/ }).click()
  await version(page, 1)
  assert.equal(await page.title(), "Finished books · Folio")
  await progressLink(page).click()
  await reportTitle(page).waitFor()
  assert.equal(page.url(), origin + "/progress")
  assert.equal(await page.title(), "Reading progress · Folio")
  assert.equal(await page.locator("#shelf").count(), 0)
  assert.equal(await page.locator("h1").evaluate(h => h === document.activeElement), true)
  const visit = replies.at(-1).response
  assert.equal(visit.outlet, "screen")
  assert.equal(visit.markup.includes("id=\"memo\""), false)
  await page.getByRole("link", { name: "View books to read" }).click()
  await version(page, 2)
  assert.equal(page.url(), origin + "/?show=pending")
  assert.equal(await page.locator("article").count(), 2)
  await page.goBack()
  await reportTitle(page).waitFor()
  await page.goBack()
  await version(page, 3)
  assert.equal(page.url(), origin + "/?show=finished")
  assert.equal(await page.locator("article").count(), 1)
  await page.goBack()
  await version(page, 4)
  assert.equal(page.url(), origin + "/")
  await page.goForward()
  await version(page, 5)
  await page.goForward()
  await reportTitle(page).waitFor()
  await page.goForward()
  await version(page, 6)
  assert.equal(page.url(), origin + "/?show=pending")
  assert.equal(await page.title(), "Books to read · Folio")
  assert.equal(await page.evaluate(() => window.history.length), history + 3)
  assert.equal(await page.getByLabel("Book title", { exact: true }).inputValue(), "A draft for later")
  assert.equal(await memoInput(page).inputValue(), "An unsaved thought")
  assert.equal(await memoInput(page).getAttribute("data-identity"), "preserved")
  assert.deepEqual(documents, [origin + "/"])
})

test("native note submissions return to each screen and keep an independent revision", async t => {
  const page = await open(t, { javaScriptEnabled: false, viewport: { width: 360, height: 800 } })
  await page.goto(origin + "/progress")
  await reportTitle(page).waitFor()
  await memoInput(page).fill("Some <thoughts> & a chapter")
  const post = page.waitForResponse(origin + "/note")
  await saveNote(page)
  assert.equal((await post).status(), 303)
  await noteVersion(page, 1)
  assert.equal(page.url(), origin + "/progress")
  assert.equal(await page.locator("#memo thoughts").count(), 0)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await page.getByRole("link", { name: "View finished books" }).click()
  await page.waitForURL(origin + "/?show=finished")
  assert.equal(await memoInput(page).inputValue(), "Some <thoughts> & a chapter")
  const current = await page.locator("#revision").inputValue()
  await memoInput(page).fill("Chapter 8")
  await saveNote(page)
  await noteVersion(page, 2)
  assert.equal(page.url(), origin + "/?show=finished")
  assert.equal(await page.locator("#revision").inputValue(), current)
  await page.reload()
  assert.equal(await memoInput(page).inputValue(), "Chapter 8")
  await memoInput(page).fill("x".repeat(161))
  const invalid = page.waitForResponse(origin + "/note")
  await saveNote(page)
  assert.equal((await invalid).status(), 422)
  await page.getByRole("alert").waitFor()
  assert.equal(await page.locator("#memo-saved").textContent(), "Chapter 8")
})

test("a held shelf acknowledgement cannot block a note or advance its revision", async t => {
  const page = await open(t)
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const answer = JSON.parse(event.data)[4].response
          if ((window.hold === "shelf" && answer?.changes) || (window.hold === "memo" && answer?.root === "memo")) {
            window.hold = null
            event.stopImmediatePropagation()
            window.release = () => {
              window.release = null
              this.dispatchEvent(new MessageEvent("message", { data: event.data }))
            }
          }
        })
      }
    }
  })
  await pulseReady(page)
  await page.evaluate(() => { window.hold = "shelf" })
  await page.locator('[data-live-key="book-1"] .status').click()
  await page.waitForFunction(() => window.release != null)
  await memoInput(page).fill("Page 9")
  await saveNote(page)
  await noteVersion(page, 1)
  assert.equal(await page.locator("#revision").inputValue(), "0")
  await page.evaluate(() => window.release())
  await version(page, 1)
  await page.evaluate(() => { window.hold = "memo" })
  await memoInput(page).fill("Page 10")
  await saveNote(page)
  await page.waitForFunction(() => window.release != null)
  await memoInput(page).fill("Edited after save")
  await page.locator('[data-live-key="book-2"] .status').click()
  await version(page, 2)
  assert.equal(await page.locator("#memo-version").inputValue(), "1")
  await progressLink(page).click()
  await reportTitle(page).waitFor()
  await page.evaluate(() => window.release())
  await noteVersion(page, 2)
  assert.equal(await memoInput(page).inputValue(), "Edited after save")
  assert.equal(await page.locator("#memo-saved").textContent(), "Page 10")
  await page.reload()
  await page.waitForSelector("#connection[data-live]")
  assert.equal(await memoInput(page).inputValue(), "Page 10")
  assert.equal(await page.locator("#progress-screen").getAttribute("data-shelf-version"), "2")
})

test("a lost note reply resets only that root, keeps an unrelated draft and never retries", async t => {
  const page = await open(t)
  const replies = wire(page)
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const answer = JSON.parse(event.data)[4].response
          if (window.dropMemo && answer?.root === "memo") {
            window.dropMemo = false
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  await pulseReady(page)
  await page.getByLabel("Book title", { exact: true }).fill("Shelf draft")
  await page.locator('[data-live-key="book-2"]').evaluate(el => { el.dataset.unchanged = "yes" })
  await memoInput(page).fill("Saved once")
  await page.evaluate(() => { window.dropMemo = true })
  await saveNote(page)
  await noteVersion(page, 1)
  await page.waitForSelector("#connection[data-live]")
  assert.equal(replies.at(-1).response.memo.patch.reset, true)
  assert.equal(replies.at(-1).response.shelf.reset, false)
  assert.equal(await page.locator('[data-live-key="book-2"]').getAttribute("data-unchanged"), "yes")
  assert.equal(await page.locator("#revision").inputValue(), "0")
  assert.equal(await page.getByLabel("Book title", { exact: true }).inputValue(), "Shelf draft")
  assert.equal(await page.locator("#memo-saved").textContent(), "Saved once")
  await page.reload()
  await page.waitForSelector("#connection[data-live]")
  assert.equal(await memoInput(page).inputValue(), "Saved once")
  assert.equal(await page.locator("#memo-version").inputValue(), "1")
})

test("an old note cannot overwrite a different tab, even when both shelves match", async t => {
  const first = await open(t)
  await pulseReady(first)
  const second = await first.context().newPage()
  const replies = wire(second)
  await pulseReady(second)
  await memoInput(first).fill("Current note")
  await saveNote(first)
  await noteVersion(first, 1)
  await memoInput(second).fill("Unsaved revision")
  await saveNote(second)
  await noteVersion(second, 1)
  assert.equal(replies.at(-1).response.patch.reset, true)
  assert.equal(await memoInput(second).inputValue(), "Unsaved revision")
  await second.getByText("Current note", { exact: true }).waitFor()
  assert.equal(await second.locator("#revision").inputValue(), "0")
  await saveNote(second)
  await noteVersion(second, 2)
  await first.reload()
  await first.waitForSelector("#connection[data-live]")
  assert.equal(await memoInput(first).inputValue(), "Unsaved revision")
})

test("a reconnect on the progress screen refreshes changed data in place and keeps the URL", async t => {
  const first = await open(t)
  await first.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        window.disconnect = () => this.close()
      }
    }
  })
  const replies = wire(first)
  await first.goto(origin + "/progress")
  await first.waitForSelector("#connection[data-live]")
  const second = await first.context().newPage()
  await pulseReady(second)
  await second.locator('[data-live-key="book-1"] .status').click()
  await version(second, 1)
  await memoInput(second).fill("A note from another tab")
  await saveNote(second)
  await noteVersion(second, 1)
  await first.evaluate(() => window.disconnect())
  await first.waitForSelector('#progress-screen[data-shelf-version="1"]')
  await noteVersion(first, 1)
  await first.waitForSelector("#connection[data-live]")
  assert.equal(first.url(), origin + "/progress")
  assert.equal(await first.locator(".overview strong").textContent(), "66%")
  assert.equal(await memoInput(first).inputValue(), "A note from another tab")
  assert.equal(replies.at(-1).response.visit.outlet, "screen")
  assert.equal(replies.at(-1).response.visit.commands.some(c => c.kind === "push"), false)
  assert.equal(await first.locator("#shelf").count(), 0)
  await first.getByRole("link", { name: "All books" }).click()
  await version(first, 1)
  assert.equal(await first.locator('[data-live-key="book-1"] .status').getAttribute("aria-pressed"), "true")
})

test("disconnect during history traversal retries only the requested screen", async t => {
  const page = await open(t)
  const documents = []
  page.on("request", request => { if (request.isNavigationRequest()) documents.push(request.url()) })
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const answer = JSON.parse(event.data)[4].response
          if (window.dropVisit && answer?.outlet === "screen") {
            window.dropVisit = false
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  await pulseReady(page)
  await memoInput(page).fill("Preserve this unsaved note")
  await progressLink(page).click()
  await reportTitle(page).waitFor()
  await page.getByRole("link", { name: "View finished books" }).click()
  await version(page, 1)
  const depth = await page.evaluate(() => window.history.length)
  await page.evaluate(() => { window.dropVisit = true })
  await page.goBack()
  await reportTitle(page).waitFor()
  await page.waitForSelector("#connection[data-live]")
  assert.equal(page.url(), origin + "/progress")
  assert.equal(await page.locator("#memo-return").inputValue(), "/progress")
  assert.equal(await page.evaluate(() => window.history.length), depth)
  await page.goForward()
  await version(page, 1)
  assert.equal(page.url(), origin + "/?show=finished")
  assert.equal(await memoInput(page).inputValue(), "Preserve this unsaved note")
  assert.deepEqual(documents, [origin + "/"])
})

test("a note can commit between upload chunks without invalidating the transfer", async t => {
  const page = await open(t)
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        let chunk
        this.addEventListener("message", event => {
          const answer = JSON.parse(event.data)[4].response
          if (!window.interleaved && answer?.status === "receiving" && answer.received === 512) {
            event.stopImmediatePropagation()
            chunk = event.data
            window.interleaved = true
            document.getElementById("notes").requestSubmit()
          } else if (chunk && answer?.root === "memo") {
            const data = chunk
            chunk = null
            queueMicrotask(() => this.dispatchEvent(new MessageEvent("message", { data })))
          }
        })
      }
    }
  })
  await pulseReady(page)
  await memoInput(page).fill("Read chapter 3")
  await page.getByLabel("Book title", { exact: true }).fill("A separate draft")
  const titles = Array.from({ length: 8 }, (_, i) => "Part " + i + " " + "z".repeat(80))
  await chooseFile(page, titles.join("\n"))
  await noteVersion(page, 1)
  await version(page, 1)
  assert.equal(await page.evaluate(() => window.interleaved), true)
  assert.equal(await page.locator("#memo-saved").textContent(), "Read chapter 3")
  assert.equal(await page.getByLabel("Book title", { exact: true }).inputValue(), "A separate draft")
  assert.equal(await page.locator("article").count(), 11)
})

test("only an unchanged shelf restores its detached DOM after a page change", async t => {
  const page = await open(t)
  const replies = wire(page)
  await pulseReady(page)
  const first = page.locator('[data-live-key="book-1"]')
  await first.evaluate(element => { element.dataset.original = "yes" })
  await page.locator("details summary").click()
  await progressLink(page).click()
  await reportTitle(page).waitFor()
  await page.goBack()
  await version(page, 0)
  assert.equal(await first.getAttribute("data-original"), "yes")
  assert.equal(await page.locator("details").evaluate(element => element.open), true)
  assert.equal(replies.at(-1).response.markup, "")
  assert.deepEqual(replies.at(-1).response.restore, { outlet: "screen", path: "/", version: 0 })
  await page.goForward()
  await reportTitle(page).waitFor()
  const another = await page.context().newPage()
  await pulseReady(another)
  await another.locator('[data-live-key="book-1"] .status').click()
  await version(another, 1)
  await page.goBack()
  await version(page, 1)
  assert.equal(await first.getAttribute("data-original"), null)
  assert.equal(await first.locator(".status").getAttribute("aria-pressed"), "true")
  assert.ok(replies.at(-1).response.markup.includes('id="shelf"'))
  assert.ok(!replies.at(-1).response.restore)
  await first.locator(".status").click()
  await version(page, 2)
  assert.equal(await first.locator(".status").getAttribute("aria-pressed"), "false")
})

test("a successful response never erases newer edits or an intentional empty draft", async t => {
  const page = await open(t)
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const reply = JSON.parse(event.data)[4].response
          // Change the controls after the requests but before Folio handles
          // their actual replies, including a reset to the original value.
          if (reply?.commands?.some(item => item.name === "added")) {
            document.getElementById("f-title").value = "My next title"
          }
          if (reply?.root === "memo") document.getElementById("f-memo").value = ""
        })
      }
    }
  })
  await pulseReady(page)
  const title = page.getByLabel("Book title", { exact: true })
  await title.fill("A first book")
  await page.getByRole("button", { name: "Add book" }).click()
  await version(page, 1)
  assert.equal(await title.inputValue(), "My next title")
  await memoInput(page).fill("An earlier note")
  await saveNote(page)
  await noteVersion(page, 1)
  assert.equal(await memoInput(page).inputValue(), "")
  assert.equal(await page.locator("#memo-saved").textContent(), "An earlier note")
})

test("shared book art and accessible button names survive patching and outlet changes", async t => {
  const page = await open(t)
  await pulseReady(page)
  const icons = page.locator("article use")
  const drawn = () => icons.evaluateAll(nodes =>
    nodes.length > 0 && nodes.every(node => {
      const { width, height } = node.getBBox()
      return width > 0 && height > 0
    }))
  assert.equal(await drawn(), true)
  const title = "Ice & <Snow> " + "山".repeat(80)
  await page.getByLabel("Book title", { exact: true }).fill(title)
  await page.getByRole("button", { name: "Add book" }).click()
  await version(page, 1)
  await page.getByRole("button", { name: "Move " + title + " to top", exact: true }).click()
  await version(page, 2)
  await page.getByRole("button", { name: "Finished reading " + title, exact: true }).click()
  await version(page, 3)
  assert.equal(await drawn(), true)
  await progressLink(page).click()
  await reportTitle(page).waitFor()
  await page.getByRole("link", { name: "View finished books" }).click()
  await version(page, 4)
  assert.equal(await drawn(), true)
  assert.equal(await page.locator("#art-cover").count(), 1)
  await page.getByRole("button", { name: "Remove " + title, exact: true }).click()
  await version(page, 5)
  assert.equal(await page.getByRole("heading", { name: title, exact: true }).count(), 0)
})

test("disconnect before delivery preserves each draft and warns even when revisions match", async t => {
  const page = await open(t)
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      send(data) {
        if (window.interrupt === JSON.parse(data)[3]) {
          window.interrupt = null
          this.close()
          return
        }
        super.send(data)
      }
    }
  })
  await pulseReady(page)
  const field = page.getByLabel("Book title", { exact: true })
  const add = page.getByRole("button", { name: "Add book" })
  await field.fill("A draft title")
  await page.evaluate(() => { window.interrupt = "event" })
  await add.click()
  await page.getByText("Connection interrupted. Review the shelf before resubmitting.").waitFor()
  await page.waitForSelector("#connection[data-live]")
  assert.equal(await page.locator("#revision").inputValue(), "0")
  assert.equal(await field.inputValue(), "A draft title")
  await memoInput(page).fill("A draft note")
  await page.evaluate(() => { window.interrupt = "memo" })
  await saveNote(page)
  await page.getByText("Connection interrupted. Check your note before saving again.").waitFor()
  await page.waitForSelector("#connection[data-live]")
  assert.equal(await page.locator("#memo-version").inputValue(), "0")
  assert.equal(await memoInput(page).inputValue(), "A draft note")
  await saveNote(page)
  await noteVersion(page, 1)
  await add.click()
  await version(page, 1)
  assert.equal(await page.getByText(/Connection interrupted/).count(), 0)
  assert.equal(await page.locator("#memo-saved").textContent(), "A draft note")
  assert.equal(await page.getByRole("heading", { name: "A draft title" }).count(), 1)
})

test("a server correction replaces the URL and modified clicks keep native navigation", async t => {
  const page = await open(t)
  await pulseReady(page)
  await page.getByRole("link", { name: /^Finished/ }).click()
  await version(page, 1)
  const depth = await page.evaluate(() => window.history.length)
  await page.getByLabel("Book title", { exact: true }).fill("My latest book")
  await page.getByRole("button", { name: "Add book" }).click()
  await version(page, 2)
  assert.equal(page.url(), origin + "/")
  assert.equal(await page.title(), "Reading list · Folio")
  assert.equal(await page.locator("#memo-return").inputValue(), "/")
  assert.equal(await page.evaluate(() => window.history.length), depth)
  const popup = page.context().waitForEvent("page", { timeout: 15000 })
  await progressLink(page).click({ modifiers: ["Control"] })
  const report = await popup
  await reportTitle(report).waitFor()
  assert.equal(report.url(), origin + "/progress")
  assert.equal(page.url(), origin + "/")
  assert.equal(await page.getByRole("heading", { name: "My latest book" }).count(), 1)
  await report.close()
})

test("the POST adapter scopes submitters and prepares only the selected editor", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const bodies = []
  await page.route("**/form-endpoint", async route => {
    const body = new URLSearchParams(route.request().postData())
    bodies.push(Object.fromEntries(body))
    const base = Number(body.get("version"))
    await route.fulfill({ json: {
      base, version: base + 1, reset: false, changes: { remove: [], write: [], place: [] }, commands: [],
    } })
  })
  await page.evaluate(async () => {
    const { pulseForm } = await import("/pulse-client.js")
    const container = document.createElement("section")
    container.innerHTML = `
      <form id="control" method="post" action="/form-endpoint">
        <input type="hidden" name="csrf" value="control-token">
        <input type="hidden" name="version" value="0">
        <button name="event" value="list">Refresh list</button>
      </form>
      <div id="books" data-live-version="4">
        <div data-live-key="book-7">
          <form id="editor-7" method="post" action="/edit/7" data-live-submit="save" data-live-submit-target="book-7">
            <input name="title" value="Birds &amp; dunes">
            <input type="hidden" name="csrf" value="editor-token">
            <button name="intent" value="commit">Save title</button>
          </form>
        </div>
      </div>`
    document.body.append(container)
    const form = container.querySelector("#control")
    const client = pulseForm(container.querySelector("#books"), {
      form,
      prepare(values, action) {
        values.set("version", "999")
        if (!action) return values.set("event", "refresh")
        values.set("source", action.element.id)
        if (action.name === "save") values.set("book[title]", action.element.elements.namedItem("title").value)
      },
    })
    window.refreshBooks = client.refresh
  })
  await page.locator("#editor-7 button").click()
  await page.locator('#books[data-live-version="5"]').waitFor()
  await page.locator("#control button").click()
  await page.locator('#books[data-live-version="6"]').waitFor()
  await page.evaluate(() => window.refreshBooks())
  await page.locator('#books[data-live-version="7"]').waitFor()
  assert.deepEqual(bodies, [
    { csrf: "control-token", version: "4", event: "save", target: "book-7", value: "commit",
      source: "editor-7", "book[title]": "Birds & dunes" },
    { csrf: "control-token", version: "5", event: "list", source: "control" },
    { csrf: "control-token", version: "6", event: "refresh" },
  ])
})

test("the optional client preserves focus and hook identity only for the same region and hook id", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const result = await page.evaluate(async () => {
    const { PulseRoot } = await import("/pulse-client.js")
    const root = document.createElement("div")
    const status = document.createElement("p")
    root.id = "spec"
    root.dataset.liveVersion = "0"
    const body = '<span id="measure" data-live-hook="Counter"><input id="draft" value="previous"></span>'
    root.innerHTML = '<div data-live-key="card">' + body + '</div><div data-live-key="rest"><button id="remaining">Next</button></div>'
    document.body.append(root, status)
    const calls = [], sent = []
    const client = new PulseRoot(root, {
      status,
      send({ root, target, version, name, value }) { sent.push([root, target, version, name, value]) },
      hooks: {
        Counter: {
          mounted() { this.count = 1; calls.push(["mounted", this.key]) },
          beforeUpdate() { this.previous = this.signal; calls.push(["before", this.el.isConnected]) },
          updated() { calls.push(["updated", ++this.count, this.previous.aborted, this.el.isConnected]) },
          handleEvent(name, value, phase) {
            calls.push([name, phase, this.el.querySelector("input").defaultValue, value.total])
            // The old hook loses its lifetime during replacement.
            this.pushEvent("confirm", String(value.total))
          },
          disconnected() { calls.push(["offline"]) },
          reconnected() { calls.push(["online"]) },
          destroyed() { calls.push(["destroyed", this.count]) },
        },
      },
    })
    const draft = document.getElementById("draft")
    draft.value = "edited since send"
    draft.focus()
    draft.setSelectionRange(2, 8)
    const first = root.firstElementChild
    const changes = {
      remove: [], write: [{ key: "card", markup: body.replace("previous", "new") }],
      place: [{ key: "card", before: "" }],
    }
    client.apply({ root: root.id, patch: {
      reset: false, base: 0, version: 1, changes,
      commands: [
        { kind: "event", name: "total", value: '{"total":3}' },
        { kind: "event-before", name: "total", value: '{"total":2}' },
        { kind: "announce", value: "<3 results>" },
      ],
    } })
    const input = document.getElementById("draft")
    const retained = [first === root.lastElementChild, input !== draft, document.activeElement === input,
      input.value, input.defaultValue, input.selectionStart, input.selectionEnd, status.innerHTML]
    client.setConnected(false)
    client.setConnected(false)
    client.setConnected(true)
    const candidate = { reset: false, base: 1, version: 2, changes: { remove: ["card"], write: [], place: [] },
      commands: [{ kind: "focus", value: "remaining" }] }
    const before = root.outerHTML
    let rejected = 0
    for (const reply of [
      { root: "another", patch: candidate },
      { ...candidate, base: 0 },
      { ...candidate, commands: [{ kind: "push", value: "//example.org/" }] },
      { ...candidate, commands: [
        { kind: "event-before", name: "skipped", value: '{"total":4}' },
        { kind: "event", name: "bad", value: "missing quotes" },
      ] },
      { ...candidate, changes: { ...candidate.changes, place: [{ key: "rest", before: "missing" }] } },
      { ...candidate, changes: { ...candidate.changes, write: [{ key: "invalid key", markup: "" }] } },
    ]) {
      try { client.apply(reply) } catch { if (root.outerHTML === before) ++rejected }
    }
    client.apply(candidate)
    const focused = document.activeElement.id
    client.apply({ reset: true, base: 0, version: 2,
      changes: { remove: [], write: [{ key: "card", markup: body }], place: [] }, commands: [] })
    client.destroy()
    client.destroy()
    return { calls, sent, retained, rejected, focused }
  })
  assert.deepEqual(result.retained, [true, true, true, "edited since send", "new", 2, 8, "&lt;3 results&gt;"])
  assert.equal(result.rejected, 6)
  assert.equal(result.focused, "remaining")
  assert.deepEqual(result.calls, [
    ["mounted", "card"], ["total", "before", "previous", 2], ["before", true],
    ["updated", 2, true, true], ["total", "after", "new", 3],
    ["offline"], ["online"], ["destroyed", 2], ["mounted", "card"], ["destroyed", 1],
  ])
  assert.deepEqual(result.sent, [["spec", "card", 1, "confirm", "3"]])
})

test("input timers stay local to a trigger and respect composition, nested roots and offline fallback", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const actions = await page.evaluate(async () => {
    const { PulseRoot } = await import("/pulse-client.js")
    const root = document.createElement("section")
    root.id = "bindings"
    root.dataset.liveVersion = "4"
    root.innerHTML = '<div data-live-key="result">' +
      '<input data-live-input="search" data-live-input-delay="15" data-live-change="validate" data-live-change-delay="15" ' +
      'data-live-input-target="result" data-live-keydown="escape" data-live-keydown-key="Escape">' +
      '<button data-live-click="details" data-live-click-target="missing">Lost</button>' +
      '<div data-live-version="1"><button data-live-click="child">Nested</button></div></div>'
    document.body.append(root)
    const sent = []
    const client = new PulseRoot(root, {
      send({ name, trigger, value, target, root, version }) { sent.push([name, trigger, value, target, root, version]) },
    })
    const input = root.querySelector("input")
    const type = (value, isComposing = false) => {
      input.value = value
      input.dispatchEvent(new InputEvent("input", { bubbles: true, isComposing }))
    }
    const key = value => input.dispatchEvent(new KeyboardEvent("keydown", { key: value, bubbles: true, cancelable: true }))
    const settle = () => new Promise(resolve => setTimeout(resolve, 50))
    type("composing", true)
    await settle()
    type("B")
    type("Blue")
    input.dispatchEvent(new Event("change", { bubbles: true }))
    type("Blue Castle")
    for (const button of root.querySelectorAll("button")) button.click()
    await settle()
    const defaults = [key("Enter"), key("Escape")]
    type("interrupted")
    client.setConnected(false)
    defaults.push(key("Escape"))
    client.setConnected(true)
    await settle()
    type("unmounted")
    client.destroy()
    await settle()
    return { sent, defaults }
  })
  assert.deepEqual(actions.defaults, [true, false, true])
  assert.deepEqual(actions.sent, [
    ["validate", "change", "Blue", "", "bindings", 4],
    ["search", "input", "Blue Castle", "result", "bindings", 4],
    ["escape", "keydown", "Blue Castle", "", "bindings", 4],
  ])
})

test("submitting one editor only cancels pending events belonging to its form", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const sent = await page.evaluate(async () => {
    const { PulseRoot } = await import("/pulse-client.js")
    const root = document.createElement("section")
    root.id = "editors"
    root.dataset.liveVersion = "4"
    root.innerHTML = '<div data-live-key="left">' +
      '<form id="first-editor" data-live-submit="first">' +
      '<input data-live-input="local" data-live-input-delay="15">' +
      '<input form="second-editor" data-live-input="other" data-live-input-delay="15"></form></div>' +
      '<div data-live-key="right">' +
      '<form id="second-editor" data-live-submit="second" data-live-input="right" data-live-input-delay="15">' +
      '<input></form>' +
      '<input form="first-editor" data-live-input="external" data-live-input-delay="15">' +
      '<input data-live-input="unrelated" data-live-input-delay="15"></div>'
    document.body.append(root)
    const actions = []
    const client = new PulseRoot(root, { send({ name }) { actions.push(name) } })
    for (const field of root.querySelectorAll("input")) {
      field.dispatchEvent(new InputEvent("input", { bubbles: true }))
    }
    root.querySelector("form").requestSubmit()
    await new Promise(resolve => setTimeout(resolve, 50))
    client.destroy()
    return actions
  })
  assert.deepEqual(sent, ["first", "other", "right", "unrelated"])
})

test("the form adapter sends bytes only on a multipart submit", async t => {
  const page = await open(t)
  const received = []
  await page.route("**/send-photo", async route => {
    const request = route.request()
    const base = received.length
    received.push({type: request.headers()["content-type"], body: request.postDataBuffer()})
    await route.fulfill({
      json: { base, version: base + 1, reset: false, changes: { write: [], remove: [], place: [] }, commands: [] },
    })
  })
  await page.goto(origin + "/edit")
  await page.evaluate(async () => {
    const { pulseForm } = await import("/pulse-client.js")
    const form = document.createElement("form")
    form.action = "/send-photo"
    form.method = "post"
    form.enctype = "multipart/form-data"
    form.id = "photo-fixture"
    form.innerHTML = '<input name="version"><input type="file" name="scan">' +
      '<input name="mark" value="A"><input name="mark" value="B">' +
      '<button name="target" value="review" formenctype="application/x-www-form-urlencoded">Review</button>' +
      '<button name="target" value="send">Send</button>' +
      '<section id="upload-fixture" data-live-version="0"><div data-live-key="name"></div></section>'
    document.body.append(form)
    window.fileFixture = pulseForm(form.querySelector("section"), { form })
  })
  const form = page.locator("#photo-fixture")
  const data = Buffer.from([0, 255, 101, 0, 1, 138])
  await form.locator("input[type=file]").setInputFiles({name: "selected.bin", mimeType: "application/octet-stream", buffer: data})
  const applied = version => page.waitForSelector('#upload-fixture[data-live-version="' + version + '"]', {state: "attached"})
  await page.evaluate(() => window.fileFixture.refresh())
  await applied(1)
  await form.getByText("Review").click()
  await applied(2)
  await form.getByText("Send").click()
  await applied(3)
  await page.evaluate(() => window.fileFixture.destroy())
  assert.equal(received.length, 3)
  for (const request of received.slice(0, 2)) {
    assert.match(request.type, /^application\/x-www-form-urlencoded/i)
    const fields = new URLSearchParams(request.body.toString())
    assert.ok(!fields.has("scan"))
    assert.deepEqual(fields.getAll("mark"), ["A", "B"])
  }
  assert.match(received[2].type, /^multipart\/form-data;\s*boundary=/i)
  const values = await new Response(received[2].body, {headers: {"Content-Type": received[2].type}}).formData()
  assert.equal(values.get("target"), "send")
  assert.equal(values.get("version"), "2")
  assert.deepEqual(values.getAll("mark"), ["A", "B"])
  assert.deepEqual(Buffer.from(await values.get("scan").arrayBuffer()), data)
})

test("the form adapter preserves another editor's pending change across a base submit", async t => {
  const page = await open(t)
  const requests = []
  await page.route("**/editor-post", async route => {
    const body = new URLSearchParams(route.request().postData())
    requests.push([body.get("version"), body.get("event"), body.get("value")])
    const base = Number(body.get("version"))
    await route.fulfill({
      json: { base, version: base + 1, reset: false, changes: { write: [], remove: [], place: [] }, commands: [] },
    })
  })
  await page.goto(origin + "/edit")
  await page.evaluate(async () => {
    const { pulseForm } = await import("/pulse-client.js")
    const controls = document.createElement("form")
    controls.action = "/editor-post"
    controls.method = "post"
    controls.innerHTML = '<input name="version"><input name="event" value="refresh">'
    const root = document.createElement("section")
    root.id = "row-editor"
    root.dataset.liveVersion = "0"
    root.innerHTML = '<div data-live-key="row"><form>' +
      '<input data-live-input="check" data-live-input-delay="15" value="Draft"></form></div>'
    document.body.append(controls, root)
    window.editorFixture = pulseForm(root, { form: controls })
    root.querySelector("input").dispatchEvent(new InputEvent("input", { bubbles: true }))
    controls.requestSubmit()
  })
  await page.locator('#row-editor[data-live-version="2"]').waitFor({ state: "attached" })
  await page.evaluate(() => window.editorFixture.destroy())
  assert.deepEqual(requests, [["0", "refresh", null], ["1", "check", "Draft"]])
})

test("timing hints send each field on blur and cancel a submitted or replaced draft", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const sent = await page.evaluate(async () => {
    const { PulseRoot } = await import("/pulse-client.js")
    const root = document.createElement("section")
    root.id = "on-blur"
    root.dataset.liveVersion = "0"
    const markup = '<form data-live-submit="save" data-live-input="check" data-live-input-delay="blur">' +
      '<input id="first-field"><input id="second-field"></form>'
    root.innerHTML = '<div data-live-key="draft">' + markup + '</div>'
    document.body.append(root)
    const actions = []
    const client = new PulseRoot(root, { send({ name, value, version }) { actions.push([name, value, version]) } })
    const type = (node, text) => {
      node.value = text
      node.dispatchEvent(new InputEvent("input", { bubbles: true }))
    }
    const [first, second] = root.querySelectorAll("input")
    first.focus()
    type(first, "A")
    type(first, "Apple")
    type(second, "Orange")
    if (actions.length) throw new Error("validation arrived before blur")
    second.focus()
    first.focus()
    type(first, "submitted")
    first.form.requestSubmit()
    first.blur()
    first.focus()
    type(first, "disconnected")
    client.setConnected(false)
    client.setConnected(true)
    first.blur()
    first.focus()
    type(first, "discarded by patch")
    client.apply({
      base: 0, version: 1, reset: false, commands: [],
      changes: { remove: [], write: [{ key: "draft", markup }], place: [] },
    })
    const current = root.querySelector("input")
    current.focus()
    type(current, "New")
    current.blur()
    client.destroy()
    return actions
  })
  assert.deepEqual(sent, [["check", "Apple", 0], ["check", "Orange", 0], ["save", "", 0], ["check", "New", 1]])
})

test("throttled controls take the first event, respect new keys and preserve native fallback", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const result = await page.evaluate(async () => {
    const { PulseRoot } = await import("/pulse-client.js")
    const root = document.createElement("section")
    root.id = "throttles"
    root.dataset.liveVersion = "0"
    root.innerHTML = '<div data-live-key="tools">' +
      '<button data-live-click="more" data-live-click-throttle="20">More</button>' +
      '<button data-live-click="decline" data-live-click-throttle="20">Retry</button>' +
      '<input data-live-keydown="move" data-live-keydown-throttle="20">' +
      '<form data-live-submit="save" data-live-submit-throttle="20"></form></div>'
    document.body.append(root)
    const actions = []
    const client = new PulseRoot(root, {
      send({ name, key }) { actions.push(key || name); return name !== "decline" },
    })
    const [more, decline] = root.querySelectorAll("button")
    const field = root.querySelector("input")
    const form = root.querySelector("form")
    const click = button => button.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }))
    const defaults = [click(more), click(more), click(decline), click(decline)]
    for (const key of ["ArrowUp", "ArrowUp", "ArrowDown", "ArrowDown"]) {
      field.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, key }))
    }
    form.requestSubmit()
    form.requestSubmit()
    await new Promise(resolve => setTimeout(resolve, 50))
    click(more)
    form.requestSubmit()
    client.setConnected(false)
    defaults.push(click(more))
    client.setConnected(true)
    click(more)
    client.destroy()
    return { actions, defaults }
  })
  assert.deepEqual(result.defaults, [false, false, true, true, true])
  assert.deepEqual(result.actions, ["more", "decline", "decline", "ArrowUp", "ArrowDown", "save", "more", "save", "more"])
})

test("one surviving link can follow a background read without queueing form writes", async t => {
  const page = await open(t)
  await page.goto(origin + "/edit")
  const results = await page.evaluate(async () => {
    const { pulseForm } = await import("/pulse-client.js")
    const result = {}
    for (const step of ["retain", "remove", "reset", "failed", "write"]) {
      const host = document.createElement("div")
      host.innerHTML = '<form method="post" action="/panel">' +
        '<input name="event" value="refresh"><input name="version"></form>' +
        '<section id="example" data-live-version="0">' +
        '<div data-live-key="item"><a href="/a" data-live-click="show">A</a>' +
        '<a href="/b" data-live-click="edit">B</a>' +
        '<form data-live-submit="save"><button>Save</button></form></div></section>'
      document.body.append(host)
      const form = host.querySelector("form")
      const element = host.querySelector("section")
      const sent = []
      const original = window.fetch
      let finish
      const wait = new Promise(resolve => { finish = resolve })
      window.fetch = async (_, { body }) => {
        const base = Number(body.get("version"))
        sent.push([base, body.get("event")])
        if (!base) await wait
        if (step === "failed") throw new Error("disconnected")
        const remove = step === "remove" ? ["item"] : []
        return Response.json({ base, version: base + 1, reset: step === "reset",
          changes: { write: [], remove, place: [] }, commands: [] })
      }
      const client = pulseForm(element, {
        form, reconnect: "refresh", deferLink: action => action.element.tagName === "A",
      })
      try {
        const save = host.querySelector("button")
        if (step === "write") save.click()
        else client.refresh()
        for (const link of element.querySelectorAll("a")) link.click()
        save.click()
        finish()
        const deadline = performance.now() + 5000
        while (element.getAttribute("aria-busy") === "true") {
          if (performance.now() > deadline) throw new Error("Queued navigation did not settle")
          await new Promise(resolve => requestAnimationFrame(resolve))
        }
        result[step] = sent
      } finally {
        client.destroy()
        host.remove()
        window.fetch = original
      }
    }
    return result
  })
  assert.deepEqual(results.retain, [[0, "refresh"], [1, "edit"]])
  for (const step of ["remove", "reset", "failed"]) assert.deepEqual(results[step], [[0, "refresh"]])
  assert.deepEqual(results.write, [[0, "save"]])
})

async function queuedEdits(t, { mode = "ok", pendingInputs } = {}) {
  const page = await open(t)
  const requests = []
  await page.route("**/edit-check", async route => {
    const body = new URLSearchParams(route.request().postData())
    const base = Number(body.get("version"))
    requests.push([base, body.get("changed"), body.get("value")])
    if (mode === "failed") return route.abort("failed")
    const reset = mode === "reset"
    const remove = base === 0 && mode === "remove" ? ["right"] : []
    await route.fulfill({
      status: reset ? 409 : 200,
      json: { base, version: base + 1, reset, changes: { write: [], remove, place: [] }, commands: [] },
    })
  })
  await page.goto(origin + "/edit")
  await page.evaluate(async ({ limit, submit }) => {
    const { pulseForm } = await import("/pulse-client.js")
    const form = document.createElement("form")
    form.action = "/edit-check"
    form.method = "post"
    form.dataset.liveInput = "validate"
    form.innerHTML = '<input name="version" type="hidden"><output role="status"></output>' +
      '<section id="pending-edits" data-live-version="0">' +
      '<div data-live-key="left"><input name="head"><input name="left"></div>' +
      '<div data-live-key="right"><input name="right"></div></section>'
    document.body.append(form)
    window.edits = pulseForm(form.querySelector("section"), {
      form, status: form.querySelector("output"), pendingInputs: limit,
      prepare(values, action) { values.set("changed", action.source?.name ?? "") },
    })
    // One synchronous burst guarantees the first request is still active.
    for (const [name, text] of [["head", "Start"], ["left", "A"], ["right", "B"], ["left", "A2"]]) {
      const node = form.elements.namedItem(name)
      node.value = text
      node.dispatchEvent(new InputEvent("input", { bubbles: true }))
    }
    if (submit) form.requestSubmit()
  }, { limit: pendingInputs, submit: mode === "submit" })
  await page.waitForFunction(() => document.querySelector("#pending-edits").getAttribute("aria-busy") === "false")
  const status = await page.evaluate(() => {
    window.edits.destroy()
    return document.querySelector("#pending-edits").closest("form").querySelector("output").textContent
  })
  return { requests, status }
}

test("pending inputs retain independent controls and coalesce each latest edit in order", async t => {
  const result = await queuedEdits(t)
  assert.deepEqual(result.requests, [[0, "head", "Start"], [1, "right", "B"], [2, "left", "A2"]])
  assert.equal(result.status, "Up to date")
})

test("pending inputs skip removed controls and still deliver the next live field", async t => {
  const result = await queuedEdits(t, { mode: "remove" })
  assert.deepEqual(result.requests, [[0, "head", "Start"], [1, "left", "A2"]])
})

test("pending inputs report overflow and still accept a newer value for an admitted field", async t => {
  const result = await queuedEdits(t, { pendingInputs: 1 })
  assert.deepEqual(result.requests, [[0, "head", "Start"], [1, "left", "A2"]])
  assert.equal(result.status, "Some edits were not checked. Edit those fields again or submit the form.")
})

test("pending inputs cannot queue a mutation or bypass a zero allowance", async t => {
  const waiting = await queuedEdits(t, { mode: "submit" })
  assert.deepEqual(waiting.requests, [[0, "head", "Start"], [1, "right", "B"], [2, "left", "A2"]])
  assert.equal(waiting.status, "Update in progress. Try again shortly.")
  const none = await queuedEdits(t, { pendingInputs: 0 })
  assert.deepEqual(none.requests, [[0, "head", "Start"]])
  assert.match(none.status, /not checked/)
})

test("pending inputs never replay after reset or failed requests", async t => {
  for (const mode of ["reset", "failed"]) {
    const result = await queuedEdits(t, { mode })
    assert.deepEqual(result.requests, [[0, "head", "Start"]])
    assert.ok(result.status.includes(mode === "reset" ? "Review" : "retry"))
  }
})

test("Folio reinstalls its note hook when validation replaces the field", async t => {
  const page = await open(t)
  await pulseReady(page)
  const meter = page.locator("#note-entry [data-length]")
  const note = memoInput(page)
  await note.fill("📚".repeat(161))
  assert.equal(await meter.textContent(), "161 / 160")
  await note.press("Control+Enter")
  await noteVersion(page, 1)
  await page.locator("#note-entry [aria-invalid=true]").waitFor()
  await note.fill("Page 9")
  assert.equal(await meter.textContent(), "6 / 160")
  assert.equal(await note.getAttribute("aria-keyshortcuts"), "Control+Enter Meta+Enter")
  await note.press("Control+Enter")
  await noteVersion(page, 2)
  assert.equal(await page.locator("#memo-saved").textContent(), "Page 9")
  assert.equal(await meter.textContent(), "6 / 160")
})

const resultVersion = (page, n) => page.waitForSelector('#results[data-live-version="' + n + '"]')

test("the search page uses native buttons and escaped values without scripts", async t => {
  const page = await open(t, { javaScriptEnabled: false, viewport: { width: 360, height: 780 } })
  await page.goto(origin)
  await page.getByRole("link", { name: "Find a book" }).click()
  assert.equal(page.url(), origin + "/search")
  const input = page.getByRole("searchbox", { name: "Title or author" })
  await input.fill("burnett")
  await page.getByRole("button", { name: "Search", exact: true }).click()
  await resultVersion(page, 1)
  assert.equal(await page.locator("#matches").textContent(), "1 book")
  const details = page.getByRole("button", { name: "Show details The Secret Garden" })
  await details.click()
  await resultVersion(page, 2)
  assert.equal(await page.locator("#details-2").innerText(), "Frances Hodgson Burnett · Finished")
  await page.getByRole("button", { name: "Hide details The Secret Garden" }).click()
  await resultVersion(page, 3)
  assert.equal(await details.getAttribute("aria-expanded"), "false")
  await input.fill('A "new" <title>')
  await input.press("Enter")
  await resultVersion(page, 4)
  assert.equal(await input.inputValue(), 'A "new" <title>')
  assert.equal(await page.locator("#results .empty").count(), 1)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
})

for (const javaScriptEnabled of [true, false]) {
  test("search expands all matching details atomically " + (javaScriptEnabled ? "with patches" : "without scripts"), async t => {
    const page = await open(t, { javaScriptEnabled, viewport: { width: 360, height: 780 } })
    await page.goto(origin + "/search")
    await page.locator("#toggle-book-2").click()
    await resultVersion(page, 1)
    const saved = await page.locator("#title-2").elementHandle()
    const reply = page.waitForResponse(response =>
      response.url() === origin + "/search" && response.request().method() === "POST"
    )
    const openAll = page.getByRole("button", { name: "Show all details" })
    await openAll.click()
    await resultVersion(page, 2)
    const response = await reply
    assert.equal(response.status(), 200)
    assert.equal(await page.locator('#results [aria-expanded="true"]').count(), 3)
    assert.equal(await page.locator("#results article p:visible").count(), 3)
    if (javaScriptEnabled) {
      const patch = await response.json()
      assert.deepEqual(patch.changes.write.map(item => item.key), ["book-1", "book-3"])
      assert.equal(await saved.evaluate(node => node.isConnected), true)
      assert.equal(await openAll.evaluate(node => node === document.activeElement), true)
    }
    await page.getByRole("button", { name: "Hide all details" }).click()
    await resultVersion(page, 3)
    assert.equal(await page.locator('#results [aria-expanded="false"]').count(), 3)
    assert.equal(await page.locator("#results article p:visible").count(), 0)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  })
}

test("Pulse search debounces input and sends a single addressed component update", async t => {
  const page = await open(t, { viewport: { width: 390, height: 844 } })
  const events = []
  page.on("request", request => {
    if (request.url() === origin + "/search" && request.method() === "POST") {
      events.push(Object.fromEntries(new URLSearchParams(request.postData())))
    }
  })
  await page.goto(origin + "/search")
  const input = page.getByRole("searchbox", { name: "Title or author" })
  const marker = await page.locator("#title-3").elementHandle()
  await input.focus()
  await input.evaluate(node => {
    for (const value of ["B", "Bl", "Blue"]) {
      node.value = value
      node.dispatchEvent(new InputEvent("input", { bubbles: true }))
    }
  })
  await resultVersion(page, 1)
  assert.equal(events.length, 1)
  assert.equal(events[0].event, "search")
  assert.equal(events[0].query, "Blue")
  assert.equal(await input.evaluate(node => node === document.activeElement), true)
  assert.ok(await marker.evaluate(node => node.isConnected))
  const details = page.getByRole("button", { name: "Show details The Blue Castle" })
  const reply = page.waitForResponse(response => response.url() === origin + "/search")
  await details.click()
  await resultVersion(page, 2)
  const patch = await (await reply).json()
  assert.deepEqual(patch.changes.write.map(row => row.key), ["book-3"])
  assert.equal(events[1].event, "details")
  assert.equal(events[1].target, "book-3")
  assert.equal(events[1].value, "book-3")
  assert.equal(await page.evaluate(() => document.activeElement.id), "toggle-book-3")
  assert.equal(await page.locator("#matches").textContent(), "1 book")
  assert.equal(await page.locator("#details-3").innerText(), "L. M. Montgomery · To read")
  await input.fill("")
  await resultVersion(page, 3)
  assert.equal(await page.locator("#results article").count(), 3)
  assert.equal(await page.locator("#toggle-book-3").getAttribute("aria-expanded"), "true")
  const other = await page.context().newPage()
  await other.goto(origin + "/search?q=montgomery")
  assert.equal(await other.locator("#results article").count(), 1)
  assert.equal(await other.locator("#toggle-book-3").getAttribute("aria-expanded"), "false")
  await other.close()
  await input.fill("Burnett")
  await resultVersion(page, 4)
  await input.fill("Blue")
  await resultVersion(page, 5)
  assert.equal(await details.getAttribute("aria-expanded"), "false")
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
})

test("a busy search coalesces input and its native retry keeps the same stream alive", async t => {
  const page = await open(t)
  const queries = []
  let release
  const gate = new Promise(resolve => { release = resolve })
  let failNext = false
  const patch = request => request.url() === origin + "/search" && request.method() === "POST" &&
    request.headers().accept === "application/json"
  await page.route("**/search", async route => {
    const request = route.request()
    if (patch(request)) {
      queries.push(new URLSearchParams(request.postData()).get("query"))
      if (queries.length === 1) await gate
      if (failNext) {
        failNext = false
        return route.abort("failed")
      }
    }
    await route.continue()
  })
  await page.goto(origin + "/search")
  const stream = page.locator('#search [name="stream"]')
  const before = await stream.inputValue()
  const input = page.getByRole("searchbox", { name: "Title or author" })
  const started = page.waitForRequest(patch)
  try {
    await input.fill("Blue")
    await started
    await page.locator("#results[aria-busy=true]").waitFor()
    await input.evaluate(node => {
      // Exercise the in-flight queue separately from the debounce timer.
      node.removeAttribute("data-live-input-delay")
      for (const text of ["The", "The Secret", "Garden"]) {
        node.value = text
        node.dispatchEvent(new InputEvent("input", { bubbles: true }))
      }
    })
  } finally { release() }
  await resultVersion(page, 2)
  assert.deepEqual(queries, ["Blue", "Garden"])
  assert.equal(await page.locator("#results h2").textContent(), "The Secret Garden")
  failNext = true
  await input.fill("Wind")
  await page.getByText("Update unavailable. Use the form to retry.").waitFor()
  await page.getByRole("button", { name: "Search", exact: true }).click()
  await resultVersion(page, 3)
  assert.equal(await stream.inputValue(), before)
  assert.equal(await page.locator("#results h2").textContent(), "The Wind in the Willows")
  await input.fill("Blue")
  await resultVersion(page, 4)
  assert.equal(await page.locator("#results h2").textContent(), "The Blue Castle")
  assert.deepEqual(queries, ["Blue", "Garden", "Wind", "Blue"])
})
