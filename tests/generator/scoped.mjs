// Real native forms, WebSockets and the Phoenix long-poll wire over local HTTP.
import assert from "node:assert/strict"
import {readFile, readdir} from "node:fs/promises"
import {createRequire} from "node:module"
import {join} from "node:path"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const {chromium} = require("playwright-core")
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const mail = join(process.env.AUTH_TEST_DIR, "mail")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
let step = "initialization"

async function response(reply, status) {
  const actual = await reply
  if (actual.status() !== status) throw new Error("Unexpected response in " + step)
  return actual
}

async function login(email) {
  const context = await browser.newContext({baseURL, viewport: {width: 390, height: 844}})
  const page = await context.newPage()
  page.setDefaultTimeout(8000)
  const click = name => page.getByRole("button", {name, exact: true}).click()
  await page.goto("/users/log-in")
  await page.locator('form[action="/users/log-in"] input[name="email"]').fill(email)
  await click("Email me a link")
  await page.getByRole("heading", {name: "Check your email"}).waitFor()
  let link
  for (const file of await readdir(mail)) {
    const message = JSON.parse(await readFile(join(mail, file), "utf8"))
    if (message.address === email) link = new URL(message.body)
  }
  assert.equal(link.origin, baseURL)
  await page.goto(link.href)
  await click("Confirm sign in")
  await page.getByRole("heading", {name: email, exact: true}).waitFor()
  const api = context.request
  const result = await response(api.get("/users/scope"), 200)
  assert.match(result.headers()["cache-control"], /no-store/)
  assert.equal(result.headers()["cross-origin-resource-policy"], "same-origin")
  const {subject, csrf_token: csrf} = await result.json()
  assert.match(subject, /^[a-zA-Z0-9_-]{43}$/)
  const headers = {"X-CSRF-Token": csrf, "Origin": baseURL}
  return {context, api, page, subject, csrf, headers, topic: "room:" + subject}
}

async function resources(a, b) {
  step = "forgery protection on JSON and HTML"
  const collection = "/api/books"
  const data = {title: "A private title"}
  await response(a.api.post(collection, {data}), 403)
  await response(a.api.post(collection, {data, headers: b.headers}), 403)
  await response(a.api.post(collection, {data, headers: {...a.headers, Origin: "https://other.example"}}), 403)
  await response(a.api.get("/users/scope", {headers: {Origin: "https://other.example"}}), 403)
  await response(a.api.post("/books", {form: {"book[title]": data.title}}), 403)
  step = "private resource creation"
  const created = await response(a.api.post(collection, {data, headers: a.headers}), 201)
  const record = await created.json()
  assert.deepEqual(Object.keys(record).sort(), ["id", "title", "version"])
  const href = created.headers().location
  const tag = created.headers().etag
  await response(a.api.get(href), 200)
  const list = async who => (await (await response(who.api.get(collection), 200)).json()).entries
  assert.deepEqual(await list(a), [record])
  assert.deepEqual(await list(b), [])
  step = "foreign ownership on reads, PATCH, PUT, DELETE and browser actions"
  const options = {headers: {...b.headers, "If-Match": tag}}
  await response(b.api.get(href), 404)
  await response(b.api.patch(href, {...options, data: {title: "Changed"}}), 404)
  await response(b.api.put(href, {...options, data: {title: "Replaced"}}), 404)
  await response(b.api.delete(href, options), 404)
  const detail = "/books/" + record.id
  await response(b.api.get(detail), 404)
  await response(b.api.get(detail + "/edit"), 404)
  await response(b.api.post(detail, {
    form: {_csrf_token: b.csrf, _method: "DELETE", version: "1"},
  }), 404)
  assert.deepEqual(await list(a), [record])
  step = "HTML ignores a supplied owner"
  await response(b.api.post("/books", {
    form: {_csrf_token: b.csrf, "book[title]": "Another book", "book[owner_subject]": a.subject},
    maxRedirects: 0,
  }), 303)
  assert.equal((await list(b))[0].title, "Another book")
  assert.deepEqual(await list(a), [record])
  const mine = await response(a.api.get("/books"), 200)
  assert.ok((await mine.text()).includes(data.title))
  assert.ok(!(await mine.text()).includes("Another book"))
  assert.match(mine.headers()["cache-control"], /no-store/)
  step = "foreign pulse stream is unavailable with a valid local CSRF token"
  const html = await (await response(a.api.get("/pulse/books"), 200)).text()
  const stream = html.match(/name="stream" value="([^"]+)"/)[1]
  const pulse = async (who, status) => response(who.api.post("/pulse/books/events", {
    headers: {"Accept": "application/json"},
    form: {event: "sync", stream, after: "0", version: "0", _csrf_token: who.csrf},
  }), status)
  await pulse(a, 200)
  await pulse(b, 410)
  step = "owner may update the record"
  await response(a.api.patch(href, {
    headers: {...a.headers, "If-Match": tag}, data: {title: "My updated book"},
  }), 200)
  assert.equal((await list(a))[0].title, "My updated book")
  return pulse
}

async function poll(api, token, message, expected = 200) {
  const headers = {Origin: baseURL}
  if (token) headers["X-Phoenix-LongPoll-Token"] = token
  if (message) headers["Content-Type"] = "application/x-ndjson"
  const result = await response(api.fetch("/socket/longpoll?vsn=2.0.0", {
    method: message ? "POST" : "GET", headers, timeout: 6000,
    data: message ? JSON.stringify(message) : undefined,
  }), 200)
  const value = await result.json()
  assert.equal(value.status, expected)
  return {token: value.token, frames: value.messages.map(text => JSON.parse(text))}
}

async function connect(actor, allowed) {
  const ok = await actor.page.evaluate(() => new Promise(resolve => {
    const address = new URL("/socket/websocket?vsn=2.0.0&name=ignored", location.href)
    address.protocol = "ws:"
    const peer = new WebSocket(address)
    window.peer = peer
    window.frames = []
    peer.addEventListener("message", ({data}) => window.frames.push(JSON.parse(data)))
    peer.addEventListener("open", () => resolve(true), {once: true})
    peer.addEventListener("error", () => resolve(false), {once: true})
    peer.addEventListener("close", () => resolve(false), {once: true})
  }))
  assert.equal(ok, allowed)
}

async function send(actor, message) {
  await actor.page.evaluate(payload => window.peer.send(JSON.stringify(payload)), message)
}

async function reply(actor, message, expected) {
  await send(actor, message)
  const result = await actor.page.waitForFunction(ref => {
    const packet = window.frames.find(frame => frame[3] === "phx_reply" && frame[1] === ref)
    return packet && packet[4].status
  }, message[1])
  assert.equal(await result.jsonValue(), expected)
}

async function channels(a, b) {
  step = "socket authorization and private room joins"
  await connect(a, true)
  await connect(b, true)
  await reply(a, ["1", "1", a.topic, "phx_join", {}], "ok")
  await reply(b, ["2", "2", a.topic, "phx_join", {}], "error")
  await reply(b, ["3", "3", b.topic, "phx_join", {}], "ok")
  await a.page.waitForFunction(subject => window.frames.some(frame =>
    frame[3] === "presence_state" && Object.hasOwn(frame[4], subject)), a.subject)
  await reply(a, ["1", "4", a.topic, "message", {body: "private", author: b.subject}], "ok")
  await a.page.waitForFunction(subject => window.frames.some(frame =>
    frame[3] === "message" && frame[4].body === "private" && frame[4].author === subject), a.subject)
  assert.equal(await b.page.evaluate(() => window.frames.some(frame => frame[3] === "message")), false)

  step = "rejoin a valid session"
  await a.page.evaluate(() => window.peer.close())
  await a.page.waitForFunction(() => window.peer.readyState === WebSocket.CLOSED)
  await connect(a, true)
  await reply(a, ["5", "5", a.topic, "phx_join", {}], "ok")

  step = "poll sessions bind to both grant and transport token"
  const {token} = await poll(a.api, null, null, 410)
  assert.ok(token)
  await poll(b.api, token, ["6", "6", a.topic, "phx_join", {}], 403)
  await poll(a.api, token, ["6", "6", a.topic, "phx_join", {}])
  await poll(b.api, token, null, 403)
  const {frames} = await poll(a.api, token)
  assert.ok(frames.some(frame => frame[3] === "phx_reply" && frame[4].status === "ok"))
  assert.ok(frames.some(frame => frame[3] === "presence_state" && Object.hasOwn(frame[4], a.subject)))
  await poll(a.api, token, ["6", "poll-post", a.topic, "message", {body: "via poll", author: b.subject}])
  const delivered = await poll(a.api, token)
  assert.ok(delivered.frames.some(frame => frame[3] === "message" &&
    frame[4].author === a.subject && frame[4].body === "via poll"))
  return token
}

async function revoke(a, b, token, pulse) {
  step = "capture test session state before logout"
  const storageState = await a.context.storageState()
  const stale = await browser.newContext({baseURL, storageState})
  const old = {api: stale.request, page: await stale.newPage(), csrf: a.csrf}
  old.page.setDefaultTimeout(8000)
  await old.page.goto("/")
  step = "revoke the grant while connected"
  await response(a.api.post("/users/log-out", {
    form: {_csrf_token: a.csrf}, maxRedirects: 0,
  }), 303)
  await response(old.api.get("/users/scope"), 401)
  await response(old.api.get("/api/books"), 401)
  await response(old.api.get("/pulse/books"), 401)
  await pulse(old, 401)
  step = "revoke existing polls and WebSockets"
  await poll(old.api, token, null, 403)
  await poll(old.api, null, null, 403)
  await a.page.evaluate(topic => {
    if (window.peer.readyState === WebSocket.OPEN) {
      window.peer.send(JSON.stringify(["5", "7", topic, "echo", {}]))
    }
  }, a.topic)
  await a.page.waitForFunction(() => window.peer.readyState === WebSocket.CLOSED)
  assert.ok(!await a.page.evaluate(() => window.frames.some(frame => frame[1] === "7")))
  step = "reject revoked reconnect while another account remains live"
  await connect(old, false)
  await response(b.api.get("/api/books"), 200)
  await reply(b, ["3", "8", b.topic, "echo", {value: 1}], "ok")
  await stale.close()
}

try {
  step = "anonymous access"
  const anonymous = await browser.newContext({baseURL})
  const visitor = {api: anonymous.request, page: await anonymous.newPage()}
  await visitor.page.goto("/")
  await connect(visitor, false)
  await poll(visitor.api, null, null, 403)
  for (const route of ["/api/books", "/books", "/users/scope", "/pulse/books", "/pulse/books/client.js"]) {
    await response(visitor.api.get(route), 401)
  }
  for (const route of ["/api/notices", "/health", "/assets/app.css"]) {
    await response(visitor.api.get(route), 200)
  }
  await anonymous.close()
  step = "first native sign-in"
  const a = await login("first@example.test")
  step = "second native sign-in"
  const b = await login("second@example.test")
  assert.notEqual(a.subject, b.subject)
  const pulse = await resources(a, b)
  const token = await channels(a, b)
  await revoke(a, b, token, pulse)
  console.log("Scoped browser sessions, resources, pulse pages and channel revocation passed")
} catch {
  // Discard request URLs, credential headers, proof links and browser storage state.
  throw new Error("Scoped browser check failed during " + step)
} finally {
  await browser.close()
}
