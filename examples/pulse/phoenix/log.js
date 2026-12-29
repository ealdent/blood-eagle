// Application hooks and options only. Phoenix handles transport, rendering,
// component identity, history and reconnection.
import { Socket, LongPoll } from "/phoenix.mjs"
import { LiveSocket } from "/phoenix_live_view.esm.js"

const Status = {
  mounted() {
    this.handleEvent("eagle:announce", ({ value }) => { this.el.textContent = value })
    // LiveSocket restores the submitter after dispatching server events.
    // Focus after that restoration, unless the reader has left this form.
    this.handleEvent("eagle:focus", ({ value }) => requestAnimationFrame(() => {
      const target = document.getElementById(value)
      const active = document.activeElement
      if (target && (active === document.body || active.form === target.form)) target.focus()
    }))
    // Remember a neighboring control while the old row still exists.
    // Prefer a non-destructive button when restoring keyboard focus.
    this.handleEvent("field:removing", key => {
      this.pendingRemoval = null
      const form = document.getElementById("activity-" + key)
      if (!form || (document.activeElement !== document.body && !form.contains(document.activeElement))) return
      const marks = [...document.querySelectorAll("[data-phx-main] article .pulse-mark")]
      const at = marks.indexOf(form.querySelector(".pulse-mark"))
      if (at < 0) return
      this.pendingRemoval = { key, form, next: marks[at + 1] ?? marks[at - 1] }
    })
    this.handleEvent("field:removed", key => {
      const move = this.pendingRemoval
      this.pendingRemoval = null
      if (move?.key !== key) return
      requestAnimationFrame(() => {
        if (this.el.isConnected && !move.form.isConnected && document.activeElement === document.body) {
          const next = move.next?.isConnected ? move.next : document.getElementById("species")
          next?.focus()
        }
      })
    })
    this.handleEvent("recorded", id => { this.el.dataset.recorded = String(id) })
    this.handleEvent("field:count", count => {
      this.el.dataset.count = String(count)
      this.el.textContent = count === 1 ? "1 sighting" : `${count} sightings`
    })
  },
  disconnected() { delete this.el.dataset.count; this.el.textContent = "Reconnecting…" },
}

// Each child delivers its own addressable join event. The channel server
// retains a fresh private target for that accepted membership.
const Station = {
  mounted() {
    this.handleEvent("field:station", root => {
      if (this.el.closest("[data-phx-session]")?.id !== root) return
      this.active = true
      this.el.dataset.linked = "true"
    })
    this.handleEvent("field:weather-conflict", root => {
      if (this.el.closest("[data-phx-session]")?.id !== root) return
      const report = this.el.querySelector('[aria-pressed="true"]')
      if (report) this.el.querySelector("[role=status]").textContent =
        "Recorded " + report.value + ". Your selection was not saved. Check the latest conditions and try again."
    })
  },
  disconnected() { this.active = false; delete this.el.dataset.linked },
  updated() { if (this.active) this.el.dataset.linked = "true" },
}

// The browser owns modality, Escape and restoring the opener. LiveView's
// built-in focus wrap handles tab order within the open section picker.
const SectionPicker = {
  mounted() {
    this.openDialog = () => { if (!this.el.open) this.el.showModal() }
    this.closeDialog = () => this.el.close()
    this.el.addEventListener("field:open", this.openDialog)
    this.el.addEventListener("field:close", this.closeDialog)
  },
  disconnected() { this.closeDialog() },
  destroyed() {
    this.el.removeEventListener("field:open", this.openDialog)
    this.el.removeEventListener("field:close", this.closeDialog)
  },
}

// The list owns the temporary marks. Wait for outstanding row changes
// to unlock before reading them, including a click on this button.
const ShowFirst = {
  mounted() {
    this.hold = ({ detail }) => {
      if (!detail.event?.startsWith("review-")) return
      const pending = detail.lockComplete
      this.pending = pending
      this.el.disabled = true
      pending.then(() => {
        if (this.pending !== pending) return
        this.pending = null
        this.el.disabled = false
      })
    }
    this.show = () => {
      if (this.el.disabled) return
      const rows = document.querySelectorAll('#queue > li [aria-pressed="true"][phx-value-key]')
      const checked = Array.from(rows, row => row.getAttribute("phx-value-key"))
      this.pushEventTo(this.el.getAttribute("phx-target"), "review-first", checked)
    }
    document.addEventListener("phx:push", this.hold)
    this.el.addEventListener("click", this.show)
  },
  disconnected() {
    this.pending = null
    this.el.disabled = true
  },
  reconnected() {
    this.pending = null
    this.el.disabled = false
  },
  destroyed() {
    this.pending = null
    document.removeEventListener("phx:push", this.hold)
    this.el.removeEventListener("click", this.show)
  },
}

const bootstrap = document.querySelector("script[data-transport]")
const polling = bootstrap.dataset.transport === "longpoll"
const uploaders = bootstrap.hasAttribute("data-direct") ? (await import("/external.js")).uploaders : {}
const root = document.querySelector("[data-phx-main]").id
const csrf = document.querySelector('meta[name="csrf-token"]').content
// Polling transports have no reliable close frame. An ordinary reload
// may arrive while the previous poll is still registered. Keep one hint
// for this tab, never a server credential, and send it on root joins only.
function tabToken() {
  try {
    const key = "field-log:tab"
    let token = sessionStorage.getItem(key)
    if (!/^[a-f0-9]{32}$/.test(token)) {
      token = crypto.randomUUID().replaceAll("-", "")
      sessionStorage.setItem(key, token)
    }
    return token
  } catch { return "" }
}
const params = { _csrf_token: csrf }
const tab = polling && tabToken()
const liveSocket = new LiveSocket("/live", Socket, {
  // Only the LiveView join supplies its element. Keep the form token out
  // of the underlying socket and long-poll URLs.
  params: element => {
    if (!element) return { root }
    return tab && element.id === root ? { ...params, _resume: tab } : { ...params }
  },
  hooks: { Status, Station, SectionPicker, ShowFirst },
  uploaders,
  ...(polling && { transport: LongPoll }),
})
// Give the reader a chance to save work before replacing the page.
const update = document.getElementById("asset-update")
if (update) {
  window.addEventListener("phx:field:assets", () => { update.hidden = false })
  update.querySelector("button").addEventListener("click", () => window.location.reload())
}
// LiveView 1.2.0 saves scroll before a slow initial join. That leaves
// onJoin without a null history entry to seed, so Back would rejoin.
window.addEventListener("phx:page-loading-stop", ({ detail }) => {
  const state = history.state
  const position = liveSocket.currentHistoryPosition
  if (detail?.kind === "initial" && Number.isSafeInteger(position) &&
      typeof state?.scroll === "number" && Object.keys(state).length === 1) {
    history.replaceState({ ...state, type: "patch", id: root, position }, "")
  }
}, { once: true })
liveSocket.connect()
