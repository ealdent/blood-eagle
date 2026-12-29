// Node's independent HTTP/2 stack, over both prior knowledge and TLS 1.3.
import assert from "node:assert/strict"
import {spawn, execFileSync} from "node:child_process"
import {once} from "node:events"
import {mkdtempSync, readFileSync, rmSync} from "node:fs"
import http2 from "node:http2"
import net from "node:net"
import {tmpdir} from "node:os"
import {join, resolve} from "node:path"
import {setTimeout as delay} from "node:timers/promises"

const binary = resolve(process.argv[2] || "build/multiplex")
const host = "127.0.0.1"

async function freePort() {
  const server = net.createServer()
  server.listen(0, host)
  await once(server, "listening")
  const port = server.address().port
  server.close()
  await once(server, "close")
  return port
}

async function start(files, timeout, overrides) {
  const port = await freePort()
  const child = spawn(binary, files, {
    stdio: ["ignore", "inherit", "inherit"],
    env: {...process.env, ...overrides, BLOOD_PORT: String(port), BLOOD_RESPONSE_MS: String(timeout)}
  })
  const exited = once(child, "exit")
  for (let i = 0; i < 300 && child.exitCode === null; ++i) {
    const socket = net.connect({host, port})
    try {
      await once(socket, "connect")
      socket.destroy()
      return {child, port, exited}
    } catch (err) {
      socket.destroy()
      if (err.code !== "ECONNREFUSED") throw err
      await delay(10)
    }
  }
  child.kill("SIGKILL")
  throw new Error("multiplex listener unavailable")
}

export function call(session, path, method = "GET", body = null, headers = {}) {
  return new Promise((resolve, reject) => {
    const req = session.request({":path": path, ":method": method, ...headers})
    const chunks = []
    let meta
    req.on("response", h => { meta = h })
    req.on("data", data => chunks.push(data))
    req.on("error", reject)
    req.on("aborted", () => reject(new Error("stream aborted " + path)))
    req.on("end", () => {
      if (!meta) return reject(new Error("no response for " + path))
      resolve({status: meta[":status"], headers: meta, body: Buffer.concat(chunks), id: req.id})
    })
    req.end(body)
  })
}

export function connect(files, port, paddingStrategy = http2.constants.PADDING_STRATEGY_NONE) {
  if (!files.length) return http2.connect("http://" + host + ":" + port, {paddingStrategy})
  return http2.connect("https://localhost:" + port, {
    paddingStrategy,
    ca: readFileSync(files[0]), servername: "localhost", family: 4, minVersion: "TLSv1.3"
  })
}

export async function exercise(files, timeout, check, overrides = {}, args = files) {
  const {child, port, exited} = await start(args, timeout, overrides)
  const s = connect(files, port)
  const timer = setTimeout(() => {
    s.destroy(new Error("client timed out"))
    child.kill("SIGKILL")
  }, 40000)
  try {
    await once(s, "connect")
    if (files.length) {
      assert.equal(s.socket.authorized, true)
      assert.equal(s.alpnProtocol, "h2")
    }
    await check(s, child, port)
    // The drain test requests shutdown with a stream in flight. A second
    // signal after the signal watcher closes would terminate a clean exit.
    if (!child.killed && child.exitCode === null) assert.ok(child.kill("SIGTERM"))
    const [code, signal] = await exited
    assert.deepEqual([code, signal], [0, null])
  } finally {
    clearTimeout(timer)
    s.destroy()
    if (child.exitCode === null) child.kill("SIGKILL")
    await exited
  }
}

export async function bothTransports(suite) {
  await suite([])
  const temp = mkdtempSync(join(tmpdir(), "blood-h2-"))
  const cert = join(temp, "cert.pem")
  const key = join(temp, "key.pem")
  try {
    execFileSync("openssl", [
      "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
      "-sha256", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
      "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "keyUsage=critical,digitalSignature",
      "-addext", "extendedKeyUsage=serverAuth", "-days", "1", "-keyout", key, "-out", cert
    ], {stdio: "ignore"})
    await suite([cert, key])
  } finally {
    rmSync(temp, {recursive: true, force: true})
  }
}
