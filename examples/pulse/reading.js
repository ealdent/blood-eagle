// Folio's optional browser integration. Every form and link works without it.
import { PulseRoot, pulseCommand } from "/pulse-client.js"

const byId = id => document.getElementById(id)
const screen = byId("screen")
const status = byId("connection")
const topic = "pulse:shelf"
const notes = byId("notes")
const memo = byId("memo")
const returnTo = byId("memo-return")
const memoField = () => byId("f-memo")
const title = () => byId("f-title")
const revision = root => Number(root.dataset.liveVersion)

let form, shelf, shelfView, draftTitle, requestedPage, retained, shelfNotice, memoNotice
let uploader, picker, replace, feedback, progress, abort, transfer, poll
let socket, join, pending, operation, retry, heartbeat, timeout
let memoPending, memoSubmitted, memoTimeout, submittedTitle
let sequence = 0
let backoff = 250
let active = true
let ready = false

// A private hook receives a fresh signal for each field element, including
// validation errors and reconnect snapshots. Users can always submit normally.
const Note = {
  mounted() {
    const input = this.el.querySelector("input")
    const length = this.el.querySelector("[data-length]")
    const update = () => {
      length.hidden = false
      length.textContent = Array.from(input.value).length + " / 160"
    }
    input.setAttribute("aria-keyshortcuts", "Control+Enter Meta+Enter")
    input.addEventListener("input", update, { signal: this.signal })
    input.addEventListener("keydown", event => {
      if (event.key !== "Enter" || (!event.ctrlKey && !event.metaKey) || event.isComposing) return
      event.preventDefault()
      if (!memoPending) notes.requestSubmit()
    }, { signal: this.signal })
    // The application restores a newer unsaved draft after applying the patch.
    queueMicrotask(update)
  },
  updated() { this.mounted() },
}

const memoView = new PulseRoot(memo, {
  connected: false, preserveInput: false, hooks: { Note },
})

function mountScreen() {
  shelfView?.destroy()
  shelf = byId("shelf")
  form = byId("library")
  shelfView = shelf && new PulseRoot(shelf, {
    connected: ready, preserveInput: false, onCommand: rememberURL,
    send({ name, value, target }) {
      if (!online()) return false
      send(name, value, target || undefined)
    },
  })
  uploader = byId("import")
  picker = byId("titles")
  replace = byId("replace")
  feedback = byId("transfer")
  progress = byId("progress")
  abort = byId("cancel-import")
  form?.addEventListener("submit", submitShelf)
  uploader?.addEventListener("submit", submitImport)
  abort?.addEventListener("click", cancelImport)
}

function rememberURL({ kind }) {
  if (kind === "push" || kind === "replace") returnTo.value = location.pathname + location.search
}

function applyShelf(reply) {
  if (!reply.reset && reply.base === reply.version && reply.base === revision(shelf)) return
  if (shelfNotice != null) document.querySelector(".note").textContent = shelfNotice
  shelfNotice = null
  const previous = title()
  const draft = previous.value
  const focused = document.activeElement === previous
  shelfView.apply(reply)
  const added = reply.commands.some(c => c.kind === "event" && c.name === "added")
  if (added && draft === submittedTitle) {
    title().value = ""
    title().focus()
  } else if (previous !== title()) {
    title().value = draft
    if (focused || title().hasAttribute("aria-invalid")) title().focus()
  }
  submittedTitle = null
  byId("revision").value = byId("import-version").value = String(reply.version)
  if (reply.reset) {
    shelfNotice = document.querySelector(".note").textContent
    document.querySelector(".note").textContent = "Latest shelf loaded. Review it before resubmitting."
  }
}

function applyMemo({ root, patch: reply }, submitted) {
  if (root !== memo.id) throw new Error("Wrong root")
  if (!reply.reset && reply.base === reply.version && reply.base === revision(memo)) return
  if (memoNotice != null) byId("memo-feedback").textContent = memoNotice
  memoNotice = null
  const previous = memoField()
  const focused = document.activeElement === previous
  const selection = [previous.selectionStart, previous.selectionEnd]
  const draft = previous.value
  const keepDraft = reply.reset ? draft !== previous.defaultValue : submitted != null && draft !== submitted
  memoView.apply({ root, patch: reply })
  const input = memoField()
  if (input !== previous) {
    if (keepDraft) input.value = draft
    if (focused || input.hasAttribute("aria-invalid")) input.focus()
    if (focused) input.setSelectionRange(...selection)
  }
  if (!reply.reset && !keepDraft && input.value !== input.defaultValue) input.value = input.defaultValue
  byId("memo-version").value = String(reply.version)
  memo.toggleAttribute("data-review", reply.reset)
  if (reply.reset) {
    memoNotice = byId("memo-feedback").textContent
    byId("memo-feedback").textContent = "Latest note loaded. Review it before saving again."
  }
}

function applyVisit({ outlet, markup, commands, restore }) {
  if (outlet !== screen.id || transfer) throw new Error("Unexpected page change")
  const editingMemo = notes.contains(document.activeElement)
  if (restore) {
    if (!retained || restore.outlet !== screen.id || restore.path !== retained.key.path ||
        restore.version !== retained.key.version || restore.path !== requestedPage?.path) {
      throw new Error("No matching shelf to restore")
    }
    screen.replaceChildren(retained.fragment)
    shelfNotice = retained.notice
  } else {
    if (shelf) {
      // Bound the cache to one detached list. Only the server can confirm
      // that its canonical path and exact revision are still current.
      draftTitle = title().value
      const fragment = document.createDocumentFragment()
      fragment.append(...screen.childNodes)
      const key = { outlet: screen.id, path: returnTo.value, version: revision(shelf) }
      retained = { key, fragment, notice: shelfNotice }
    }
    screen.innerHTML = markup
    shelfNotice = null
  }
  if (requestedPage) returnTo.value = requestedPage.path
  requestedPage = null
  mountScreen()
  if (shelf) {
    retained = null
    if (!restore && draftTitle != null && !title().hasAttribute("aria-invalid")) title().value = draftTitle
  }
  for (const effect of commands) {
    pulseCommand(effect)
    rememberURL(effect)
  }
  if (!editingMemo) screen.querySelector("h1").focus({ preventScroll: true })
  if (commands.some(effect => effect.kind === "push")) window.scrollTo(0, 0)
}

function connection(online, label) {
  ready = online
  shelfView?.setConnected(online)
  memoView.setConnected(online)
  status.toggleAttribute("data-live", online)
  status.textContent = label
}

function busy(value) {
  screen.setAttribute("aria-busy", String(value))
  if (!shelf) return
  uploader.querySelector('[type="submit"]').disabled = value
  picker.disabled = value
  replace.disabled = value
  for (const button of form.querySelectorAll("button")) button.disabled = value
}

function writing(value) {
  notes.setAttribute("aria-busy", String(value))
  notes.querySelector("button").disabled = value
}

function request(ref, event, payload) {
  pending = ref
  operation = event
  socket.send(JSON.stringify([join, ref, topic, event, payload]))
  clearTimeout(timeout)
  timeout = setTimeout(() => socket.close(), 5000)
}

function send(name, value, target) {
  if (pending || transfer) return
  submittedTitle = name === "add" ? value : null
  busy(true)
  request(String(++sequence), "event", { name, value, target, version: revision(shelf) })
}

function navigate(path, history) {
  if (pending || transfer) return
  requestedPage = { path, history }
  busy(true)
  const saved = path === retained?.key.path ? retained.key : undefined
  request(String(++sequence), "navigate", { path, history, saved })
}

function failure(current, payload) {
  // Retry the connection only. Neither root replays a write implicitly.
  active = payload.response?.retry === true
  if (active && ready && shelf) {
    document.querySelector(".note").textContent = "The shelf is busy. Check it before resubmitting."
  }
  current.close()
}

function clearTimers() {
  clearTimeout(retry)
  clearTimeout(timeout)
  clearTimeout(memoTimeout)
  clearInterval(heartbeat)
}

function connect() {
  if (!active || typeof WebSocket !== "function") return
  const url = new URL("/socket/websocket?vsn=2.0.0", location.href)
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:"
  try { socket = new WebSocket(url) }
  catch { connection(false, "Standard HTML"); return }
  const current = socket
  current.addEventListener("open", () => {
    if (socket !== current || !active) return current.close()
    join = String(++sequence)
    request(join, "phx_join", {
      csrf: notes.elements.namedItem("_csrf_token").value, path: returnTo.value,
      version: shelf ? revision(shelf) : Number(byId("progress-screen").dataset.shelfVersion),
      memo: revision(memo),
    })
    heartbeat = setInterval(() => {
      if (current.readyState === WebSocket.OPEN) {
        current.send(JSON.stringify([null, String(++sequence), "phoenix", "heartbeat", {}]))
      }
    }, 20000)
  })
  current.addEventListener("message", message => {
    if (socket !== current || !active) return
    try {
      const [channel, ref, address, event, payload] = JSON.parse(message.data)
      if (address !== topic || channel !== join) return
      if (event === "phx_close" || event === "phx_error") return current.close()
      if (event !== "phx_reply") return
      if (memoPending && ref === memoPending) {
        clearTimeout(memoTimeout)
        memoPending = null
        if (payload.status !== "ok") return failure(current, payload)
        applyMemo(payload.response, memoSubmitted)
        writing(false)
        return
      }
      if (!pending || ref !== pending) return
      clearTimeout(timeout)
      pending = null
      if (payload.status !== "ok") return failure(current, payload)
      const reply = payload.response
      if (operation === "phx_join") {
        applyMemo(reply.memo)
        // Back and Forward select the URL before the reply. If that reply
        // went missing, fetch the requested screen again after joining.
        if (requestedPage) return navigate(requestedPage.path, requestedPage.history)
        if (reply.shelf) applyShelf(reply.shelf)
        if (reply.visit) applyVisit(reply.visit)
      } else if (operation === "navigate") applyVisit(reply)
      else if (transfer) return advance(reply)
      else {
        if (requestedPage && reply.reset) return navigate(requestedPage.path, requestedPage.history)
        applyShelf(reply)
        if (requestedPage) returnTo.value = requestedPage.path
        requestedPage = null
      }
      busy(false)
      backoff = 250
      connection(true, "Live")
    } catch {
      // Recover a malformed or partial update via GET, never a form resubmit.
      const url = new URL(returnTo.value, location.href)
      location.replace(url.origin === location.origin ? url : "/")
    }
  })
  current.addEventListener("close", () => {
    if (socket !== current) return
    clearTimers()
    // An unchanged revision after reconnect means the write may never have
    // reached the owner. Keep a warning even when the sync reply is empty.
    if (active && pending && operation === "event" && !requestedPage && shelf) {
      const note = document.querySelector(".note")
      shelfNotice ??= note.textContent
      note.textContent = "Connection interrupted. Review the shelf before resubmitting."
    }
    if (active && memoPending) {
      const label = byId("memo-feedback")
      memoNotice ??= label.textContent
      label.textContent = "Connection interrupted. Check your note before saving again."
      memo.toggleAttribute("data-review", true)
    }
    pending = memoPending = null
    if (transfer) finishImport("Import interrupted. Review the shelf before trying again.")
    busy(false)
    writing(false)
    connection(false, active ? "Standard HTML" : "Reload to reconnect")
    if (active) {
      retry = setTimeout(connect, backoff)
      backoff = Math.min(8000, backoff * 2)
    }
  })
}

function online() {
  return ready && socket.readyState === WebSocket.OPEN
}

function submitShelf(event) {
  if (!online()) return
  event.preventDefault()
  const button = event.submitter
  // The native form already carries the intent and the region carries its
  // target. Each button only needs its native intent.
  const [action, value] = (button?.value ?? "add").split(":")
  const target = button?.closest("[data-live-key]")?.dataset.liveKey
  send(action, action === "add" ? title().value : value, target)
}

// This root has its own pending request. A shelf action or upload may still
// be in flight when the note arrives.
notes.addEventListener("submit", event => {
  if (!online()) return
  event.preventDefault()
  if (memoPending) return
  memoSubmitted = memoField().value
  memoPending = String(++sequence)
  writing(true)
  socket.send(JSON.stringify([join, memoPending, topic, "memo", {
    root: memo.id, version: revision(memo), value: memoSubmitted,
  }]))
  memoTimeout = setTimeout(() => socket.close(), 5000)
})

screen.addEventListener("click", event => {
  if (!online() || event.defaultPrevented || event.button || event.metaKey ||
      event.altKey || event.shiftKey || event.ctrlKey) return
  const link = event.target.closest("a[data-live-navigate]")
  if (!link || link.target || link.hasAttribute("download") || link.origin !== location.origin) return
  event.preventDefault()
  navigate(link.pathname + link.search, "push")
})

window.addEventListener("popstate", () => {
  if (!online() || pending || transfer) return location.reload()
  const path = location.pathname + location.search
  if (shelf && location.pathname === "/") {
    requestedPage = { path, history: "traverse" }
    send("params", new URL(location.href).searchParams.get("show") ?? "all")
  } else navigate(path, "traverse")
})
window.addEventListener("pagehide", () => {
  active = false
  clearTimers()
  socket?.close()
})
window.addEventListener("pageshow", event => {
  if (event.persisted) {
    active = true
    ready = false
    pending = memoPending = null
    if (transfer) finishImport("Import interrupted. Review the shelf before trying again.")
    busy(false)
    writing(false)
    connect()
  }
})

// Transfer small text files in acknowledged chunks. This example owns the
// browser code. The native multipart form remains the fallback.
function importing(message) {
  feedback.textContent = message
}

function finishImport(message) {
  clearTimeout(poll)
  transfer = null
  replace.checked = false
  abort.hidden = true
  progress.hidden = true
  importing(message)
  busy(false)
}

function upload(op, fields = {}) {
  if (socket.readyState !== WebSocket.OPEN) return
  request(String(++sequence), "upload:" + op, { version: revision(shelf), ...fields })
}

function advance({ status: stage, message, received, patch }) {
  if (stage === "done") {
    applyShelf(patch)
    picker.value = ""
    finishImport(document.querySelector(".note").textContent)
    return
  }
  if (stage === "cancelled") return finishImport("Import cancelled.")
  if (stage === "error") return finishImport(message)
  if (transfer.cancel) return upload("cancel")
  if (stage === "working") {
    progress.value = progress.max
    importing("Checking titles…")
    poll = setTimeout(() => upload(transfer.cancel ? "cancel" : "status"), 50)
    return
  }
  if (stage !== "receiving" || received !== transfer.offset) throw new Error("Unexpected upload offset")
  const chunk = transfer.bytes.subarray(received, received + 512)
  if (!chunk.length) throw new Error("No remaining data")
  transfer.offset += chunk.length
  progress.value = received
  importing("Uploading " + received + " of " + progress.max + " bytes")
  upload("chunk", { offset: received, data: btoa(String.fromCharCode(...chunk)) })
}

function cancelImport() {
  if (!transfer) return
  transfer.cancel = true
  if (!pending && transfer.bytes) {
    clearTimeout(poll)
    upload("cancel")
  }
}

async function submitImport(event) {
  const file = picker.files?.[0]
  if (!ready || socket.readyState !== WebSocket.OPEN || typeof file?.arrayBuffer !== "function") return
  event.preventDefault()
  if (transfer || pending) return
  if (!file.size || file.size > 4096) return finishImport("Choose a non-empty text file of at most 4,096 bytes.")
  const item = { offset: 0, cancel: false, replace: replace.checked }
  transfer = item
  busy(true)
  progress.max = file.size
  progress.value = 0
  abort.hidden = progress.hidden = false
  importing("Opening file…")
  try {
    item.bytes = new Uint8Array(await file.arrayBuffer())
    if (transfer !== item) return
    if (item.cancel) return finishImport("Import cancelled.")
    upload("start", { name: file.name, size: file.size, replace: item.replace })
  } catch {
    if (transfer === item) finishImport("Could not read the file.")
  }
}

mountScreen()
connect()
