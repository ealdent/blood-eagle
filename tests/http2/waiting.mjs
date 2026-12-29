import assert from "node:assert/strict"
import {setTimeout as delay} from "node:timers/promises"
import {call} from "./client.mjs"

// Linked handlers already report the active count and canceled waits.
export const observeWaits = {
  BLOOD_WAIT_PROBE: (process.env.BLOOD_LINKED ?? "off") === "off" ? "on" : "off",
}

export async function probe(s, waiting, stopped) {
  const end = performance.now() + 1800
  const expected = stopped === undefined ? [waiting] : [waiting, stopped]
  let state
  while (performance.now() < end) {
    const {status, headers} = await call(s, "/health")
    assert.equal(status, 200)
    state = [Number(headers["x-waiting"])]
    if (stopped !== undefined) state.push(Number(headers["x-stopped"]))
    if (expected.every((value, i) => value === state[i])) return
    await delay(5)
  }
  assert.deepEqual(state, expected)
}

export function hold(s, ms = 5000) {
  const req = s.request({":path": "/delay/" + ms})
  req.end()
  return req
}

export async function available(s) {
  const end = performance.now() + 1000
  do {
    const {status, body} = await call(s, "/api/books/7")
    if (status === 200) {
      assert.deepEqual(JSON.parse(body), {id: 7, query: ""})
      return
    }
    assert.equal(status, 503)
    await delay(5)
  } while (performance.now() < end)
  assert.fail("worker finished but its admission slot was never recovered")
}
