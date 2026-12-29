import { build } from "esbuild"
import { createServer, get } from "node:http"
import { basename } from "node:path"
import { collection, referenceBook } from "./reference.mjs"

export const bloodPort = Number(process.env.BLOOD_PORT ?? 4000)
const bundle = await build({
  absWorkingDir: import.meta.dirname,
  entryPoints: ["catalog.jsx"], outdir: "public", write: false,
  bundle: true, minify: true, loader: { ".woff2": "dataurl" }
})
const assets = new Map(bundle.outputFiles.map(file => [basename(file.path), file.contents]))
const page = `<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Folio · Library catalog</title>
<link rel="stylesheet" href="/catalog.css">
<body><div id="app"></div><script src="/catalog.js"></script></body>
</html>`

function forward(port, path, response) {
  const upstream = get({ host: "127.0.0.1", port, path }, incoming => {
    response.writeHead(incoming.statusCode, incoming.headers)
    incoming.pipe(response)
  })
  upstream.setTimeout(5000, () => upstream.destroy(new Error("Catalog timeout")))
  upstream.on("error", () => {
    if (response.headersSent) return response.destroy()
    response.writeHead(502, { "Content-Type": "text/plain" }).end("Start the Blood catalog server.")
  })
  response.on("close", () => upstream.destroy())
}

export function clientServer(settings, port = bloodPort) {
  return createServer((request, response) => {
    function send(status, type, body) {
      response.writeHead(status, { "Content-Type": type }).end(body)
    }
    if (request.method !== "GET") return response.writeHead(405, { Allow: "GET" }).end()
    const path = request.url.split("?")[0]
    if (path === "/") return send(200, "text/html", page)
    if (path === "/catalog.js") return send(200, "text/javascript", assets.get("catalog.js"))
    if (path === "/catalog.css") return send(200, "text/css", assets.get("catalog.css"))
    if (path === "/api/collection") return send(200, "application/json", JSON.stringify(collection))
    // The optional server-rendered pages are always owned by Blood.
    if (/^\/books\/\d+(\/edition)?$/.test(path)) return forward(port, request.url, response)
    const book = path.match(/^\/api\/books\/([^/]+)$/)
    if (!book) return send(404, "text/plain", "Not found")
    // The example search predates Blood Eagle's separate /featured route.
    // A reader entering that word must still see the original invalid-ID state.
    if (settings.backend === "blood" && book[1] !== "featured") return forward(port, request.url, response)
    const [status, body] = referenceBook(book[1])
    send(status, "application/json", JSON.stringify(body))
  })
}

if (import.meta.main) {
  const backend = process.env.BOOKS_BACKEND ?? "reference"
  if (!["reference", "blood"].includes(backend)) throw new Error("Expected BOOKS_BACKEND=reference or blood")
  const port = Number(process.env.PORT ?? 3000)
  clientServer({ backend }).listen(port, "127.0.0.1", () => {
    console.log(`Folio at http://127.0.0.1:${port}/ · books from ${backend}`)
  })
}
