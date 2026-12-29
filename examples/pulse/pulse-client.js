// Optional application template for Blood Eagle. No imports, implicit mounts
// or required transport. Accept markup only from your own trusted renderer.
const keyPattern = /^[A-Za-z0-9_-]{1,128}$/
const owner = element => element.closest("[data-live-version]")
const formOwner = el => "form" in el ? el.form : el.closest("form")
const revision = value => Number.isSafeInteger(value) && value >= 0
const triggers = ["click", "input", "change", "submit", "focus", "blur", "keydown", "keyup"]

function requireValue(condition, detail) {
  if (!condition) throw new Error("Invalid Pulse update: " + detail)
}

// A patch can retire a control while its binding on an ancestor stays live.
function currentAction(root, { element, source = element }) {
  if (!source?.isConnected || !root.scope.contains(element) || !element?.contains(source)) return false
  const host = owner(source)
  return (!host || host === root.el) && !source.matches(":disabled") && !element.matches(":disabled")
}

function localURL(value) {
  requireValue(/^\/(?![\\/])/.test(value), "expected a local URL")
  const url = new URL(value, location.href)
  requireValue(url.origin === location.origin, "unexpected navigation")
  return url
}

export function pulseCommand({ kind, value }) {
  if (kind === "title") document.title = value
  if (kind === "push") history.pushState(null, "", localURL(value))
  if (kind === "replace") history.replaceState(null, "", localURL(value))
  if (kind === "redirect") location.assign(localURL(value))
}

function commandData(command) {
  const { kind, name, value } = command
  requireValue(typeof value === "string", "command value")
  if (kind === "event" || kind === "event-before") {
    requireValue(typeof name === "string", "event name")
    return JSON.parse(value)
  }
  if (kind === "focus") requireValue(keyPattern.test(value), "focus target")
  else if (kind !== "title" && kind !== "announce") {
    requireValue(["push", "replace", "redirect"].includes(kind), "unknown command")
    localURL(value)
  }
}

// Validate the entire edit script before making any changes to the DOM.
function prepare(patch, current, regions) {
  requireValue(revision(patch.version) && revision(patch.base), "revision")
  const { reset, base, version, commands } = patch
  requireValue(typeof reset === "boolean" && Array.isArray(commands), "envelope")
  const { remove, write, place } = patch.changes
  requireValue([remove, write, place].every(Array.isArray), "operations")
  if (!reset) {
    requireValue(base === current && (version === base || version === base + 1), "stale base")
    if (version === base) requireValue(!(remove.length || write.length || place.length || commands.length), "unchanged revision")
  }
  const keys = new Set(reset ? [] : regions.keys())
  const changed = new Set(reset ? regions.keys() : [])
  const bodies = new Map()
  for (const key of remove) {
    requireValue(keys.delete(key), "missing removal")
    changed.add(key)
  }
  for (const { key, markup } of write) {
    requireValue(typeof key === "string" && keyPattern.test(key) && !bodies.has(key), "duplicate or invalid key")
    requireValue(typeof markup === "string", "missing body")
    const template = document.createElement("template")
    template.innerHTML = markup
    bodies.set(key, template.content)
    keys.add(key)
    changed.add(key)
  }
  for (const { key, before } of patch.changes.place) {
    requireValue(keys.has(key) && key !== before && (before === "" || keys.has(before)), "invalid placement")
  }
  return { changed, bodies, values: commands.map(commandData) }
}

function captureFocus(root, preserve) {
  const el = document.activeElement
  if (!el?.id || owner(el) !== root) return () => {}
  const id = el.id
  const text = preserve && (el.tagName === "TEXTAREA" ||
    (el.tagName === "INPUT" && ["text", "email", "search", "tel", "url"].includes(el.type)))
  const value = text ? el.value : null
  const start = el.selectionStart, end = el.selectionEnd
  return () => {
    const next = document.getElementById(id)
    if (!next || owner(next) !== root || next.matches(":disabled")) return
    if (next === el && document.activeElement === next) return
    if (text && el.tagName === next.tagName && el.type === next.type && next.value !== value) next.value = value
    if (document.activeElement !== next) next.focus({ preventScroll: true })
    if (start != null && end != null && next.setSelectionRange) next.setSelectionRange(start, end)
  }
}

// One instance per root element. A hook owns its object across same-id writes
// and gets an AbortSignal for listeners attached to its current DOM element.
export class PulseRoot {
  constructor(element, options = {}) {
    this.el = element
    this.options = options
    this.regions = new Map()
    this.hooks = new Map()
    this.pending = new Map()
    this.controller = new AbortController()
    this.connected = options.connected !== false
    this.updating = false
    this.initializing = true
    requireValue(element.id && element.hasAttribute("data-live-version") && revision(this.version), "root")
    for (const row of element.children) {
      const key = row.dataset.liveKey
      requireValue(typeof key === "string" && keyPattern.test(key) && !this.regions.has(key), "initial key")
      this.regions.set(key, row)
    }
    const mounts = this.inspect(this.regions, new Set())
    for (const item of mounts.values()) this.mountHook(item)
    if (options.send) {
      this.scope = options.scope ?? element
      requireValue(this.scope.contains(element), "event scope")
      for (const trigger of triggers) {
        this.scope.addEventListener(trigger, event => this.receive(trigger, event), {
          capture: trigger === "focus" || trigger === "blur", signal: this.controller.signal,
        })
      }
    }
    this.initializing = false
  }

  get version() {
    const raw = this.el.dataset.liveVersion
    return /^(0|[1-9][0-9]{0,15})$/.test(raw) ? Number(raw) : NaN
  }

  report(error) {
    if (this.options.onError) this.options.onError(error)
    else console.error(error)
  }

  inspect(rows, changed) {
    const fresh = new Map()
    for (const [key, row] of rows) {
      for (const el of row.querySelectorAll("[data-live-hook]")) {
        const root = owner(el)
        if (root && root !== this.el) continue
        const name = el.dataset.liveHook
        if (!Object.hasOwn(this.options.hooks ?? {}, name)) continue
        const prior = this.hooks.get(el.id)
        requireValue(keyPattern.test(el.id) && !fresh.has(el.id) && (!prior || changed.has(prior.key)), "hook id")
        fresh.set(el.id, { el, name, key })
      }
    }
    return fresh
  }

  call(item, method, ...args) {
    try { item.context[method]?.(...args) }
    catch (error) { this.report(error) }
  }

  mountHook(item, existing) {
    const instance = existing?.context ?? Object.create(this.options.hooks[item.name])
    const lifetime = new AbortController()
    Object.assign(instance, {
      el: item.el, key: item.key, root: this.el, signal: lifetime.signal,
      pushEvent: (name, value = "", target = item.key) => {
        const push = () => !lifetime.signal.aborted && this.send({ name, value, target, trigger: "hook", element: item.el })
        if (this.initializing || this.updating) return queueMicrotask(push)
        return push()
      },
    })
    const hook = { ...item, lifetime, context: instance }
    this.hooks.set(item.el.id, hook)
    this.call(hook, existing ? "updated" : "mounted")
  }

  setConnected(online) {
    if (this.connected === online || this.controller.signal.aborted) return
    this.connected = online
    if (!online) this.cancelPending()
    for (const hook of this.hooks.values()) this.call(hook, online ? "reconnected" : "disconnected")
  }

  clearEntry(source, trigger, run = false) {
    const timers = this.pending.get(source)
    const entry = timers?.get(trigger)
    if (!entry) return
    clearTimeout(entry.timer)
    timers.delete(trigger)
    if (!timers.size) this.pending.delete(source)
    if (!run || entry.leading) return
    const { action } = entry
    if (currentAction(this, action)) this.send(action)
  }

  cancelPending(changed, form) {
    for (const [source, timers] of this.pending) {
      if (form && formOwner(source) !== form) continue
      if (changed && !changed.has(source.closest("[data-live-key]")?.dataset.liveKey)) continue
      for (const [trigger, entry] of timers) {
        // A repeated submit must still pass its own throttle.
        if (form && trigger === "submit" && entry.leading) continue
        this.clearEntry(source, trigger)
      }
    }
  }

  schedule(action, attr) {
    const { element, source, trigger } = action
    const delay = element.getAttribute(attr + "-delay")
    const leading = delay === null
    const value = leading ? element.getAttribute(attr + "-throttle") : delay
    const blur = !leading && value === "blur" && (trigger === "input" || trigger === "change")
    const ms = Number(value)
    const timed = Number.isInteger(ms) && ms > 0 && ms <= 60000
    const active = this.pending.get(source)?.get(trigger)
    if (active) {
      if (leading && timed && active.leading && (trigger !== "keydown" || active.action.key === action.key)) return true
      this.clearEntry(source, trigger)
    }
    if (!blur && !timed) return this.send(action)
    const timers = this.pending.get(source) ?? new Map()
    this.pending.set(source, timers)
    const entry = { action, leading, blur }
    timers.set(trigger, entry)
    if (timed) entry.timer = setTimeout(() => this.clearEntry(source, trigger, true), ms)
    if (leading) {
      const sent = this.send(action)
      if (sent === false && timers.get(trigger) === entry) this.clearEntry(source, trigger)
      return sent
    }
  }

  destroy() {
    this.controller.abort()
    this.cancelPending()
    for (const hook of this.hooks.values()) {
      hook.lifetime.abort()
      this.call(hook, "destroyed")
    }
    this.hooks.clear()
    this.regions.clear()
  }

  send(action) {
    if (!this.connected || this.controller.signal.aborted || !this.options.send) return false
    if (action.target && !this.regions.has(action.target)) return false
    return this.options.send({ ...action, root: this.el.id, version: this.version })
  }

  receive(trigger, event) {
    if (!this.connected || this.updating || event.defaultPrevented || event.isComposing) return
    const root = owner(event.target)
    if (root && root !== this.el) return
    if (trigger === "submit") this.cancelPending(undefined, event.target)
    if (trigger === "blur") {
      for (const [kind, entry] of this.pending.get(event.target) ?? []) {
        if (entry.blur || entry.leading) this.clearEntry(event.target, kind, true)
      }
    }
    const attr = "data-live-" + trigger
    const element = event.target.closest("[" + attr + "]")
    if (!element || !this.scope.contains(element) || element.matches(":disabled")) return
    if (trigger === "click" && (event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey ||
        element.target || element.hasAttribute("download") || (element.origin && element.origin !== location.origin))) return
    const key = element.getAttribute(attr + "-key")
    if (key && key !== event.key) return
    const name = element.getAttribute(attr)
    const target = element.getAttribute(attr + "-target") ?? ""
    const input = event.submitter ?? event.target
    const value = element.getAttribute(attr + "-value") ??
      (input.type === "checkbox" ? String(input.checked) : input.value ?? "")
    // An ancestor can delegate input events from several controls.
    const source = trigger === "click" ? element : event.target
    const action = { name, target, value, trigger, key: event.key, element, source, submitter: event.submitter }
    const result = this.schedule(action, attr)
    if (result !== false && (trigger === "click" || trigger === "submit" || (key && trigger === "keydown"))) {
      event.preventDefault()
    }
  }

  execute(command, data) {
    if (command.kind === "event" || command.kind === "event-before") {
      const phase = command.kind === "event-before" ? "before" : "after"
      for (const hook of this.hooks.values()) this.call(hook, "handleEvent", command.name, data, phase)
    } else if (command.kind === "focus") {
      const target = document.getElementById(command.value)
      if (target && owner(target) === this.el) target.focus()
    } else if (command.kind === "announce" && this.options.status) this.options.status.textContent = command.value
    else pulseCommand(command)
    this.options.onCommand?.(command, data)
  }

  apply(reply) {
    if (reply.root !== undefined) requireValue(reply.root === this.el.id, "wrong root")
    const patch = reply.root === undefined ? reply : reply.patch
    requireValue(!this.controller.signal.aborted && !this.updating, "inactive root")
    const { changed, bodies, values } = prepare(patch, this.version, this.regions)
    const incoming = this.inspect(bodies, changed)
    const retained = new Map()
    const restore = captureFocus(this.el, this.options.preserveInput !== false)
    this.updating = true
    try {
      // Inspect the entire patch before any hook can observe it. Before
      // events still see the previous elements and connection lifetimes.
      patch.commands.forEach((command, i) => {
        if (command.kind === "event-before") this.execute(command, values[i])
      })
      for (const [id, prior] of this.hooks) {
        if (!changed.has(prior.key)) continue
        const next = incoming.get(id)
        if (!patch.reset && next?.name === prior.name && next.key === prior.key) {
          this.call(prior, "beforeUpdate")
          retained.set(id, prior)
        } else this.call(prior, "destroyed")
        prior.lifetime.abort()
        this.hooks.delete(id)
      }
      this.cancelPending(patch.reset ? undefined : changed)
      if (patch.reset) {
        this.el.replaceChildren()
        this.regions.clear()
      }
      for (const key of patch.changes.remove) {
        this.regions.get(key).remove()
        this.regions.delete(key)
      }
      for (const [key, content] of bodies) {
        let row = this.regions.get(key)
        if (!row) {
          row = document.createElement("div")
          row.dataset.liveKey = key
          this.regions.set(key, row)
          this.el.append(row)
        }
        row.replaceChildren(content)
      }
      for (const { key, before } of patch.changes.place) {
        const target = before ? this.regions.get(before) : null
        const node = this.regions.get(key)
        if (this.el.moveBefore) this.el.moveBefore(node, target)
        else this.el.insertBefore(node, target)
      }
      this.el.dataset.liveVersion = String(patch.version)
      restore()
      for (const [id, item] of incoming) this.mountHook(item, retained.get(id))
    } finally { this.updating = false }
    patch.commands.forEach((command, i) => {
      if (command.kind !== "event-before") this.execute(command, values[i])
    })
    return patch
  }
}

// Optional POST adapter. Polling and the close beacon are opt-in. Mutations
// are never retried. Pending field checks share a bounded queue per root.
export function pulseForm(element, options) {
  const { form, status, interval = 0, timeout = 10000, close, sync, pendingInputs = 8 } = options
  requireValue(Number.isInteger(pendingInputs) && pendingInputs >= 0 && pendingInputs <= 64, "pending input limit")
  const version = form.elements.namedItem("version")
  const url = new URL(form.action, location.href)
  requireValue(url.origin === location.origin && form.method === "post" && version, "expected a local POST form")
  const lifetime = new AbortController()
  const listeners = { signal: lifetime.signal }
  const waiting = []
  let inFlight, reading = false, navigation, warning = "", stopped = false, invalidated = false
  const discardInputs = () => {
    waiting.length = 0
    navigation = null
    warning = ""
  }
  const say = text => { if (status) status.textContent = text }
  const busy = value => {
    form.setAttribute("aria-busy", String(value))
    element.setAttribute("aria-busy", String(value))
  }

  function body(action) {
    // A delegated action may belong to a different row form.
    const submitter = action?.submitter?.form === form ? action.submitter : undefined
    // Keep File values intact only for a multipart submission. The
    // mounted controls still own the CSRF token and stream revision.
    const data = new FormData(form, submitter)
    const encoding = action?.submitter?.hasAttribute("formenctype")
      ? action.submitter.formEnctype : action?.element?.enctype
    const multipart = action?.trigger === "submit" && encoding === "multipart/form-data"
    const values = multipart ? new FormData() : new URLSearchParams()
    for (const [name, value] of data) {
      if (typeof value === "string" || (multipart && action.element === form)) values.append(name, value)
    }
    if (action?.name) values.set("event", action.name)
    if (action?.target) values.set("target", action.target)
    if (action?.value != null) values.set("value", action.value)
    options.prepare?.(values, action)
    values.set("version", String(root.version))
    return values
  }

  function stop() {
    if (stopped) return
    stopped = true
    invalidated = false
    clearInterval(timer)
    discardInputs()
    lifetime.abort()
    inFlight?.abort()
    busy(false)
    root.destroy()
  }

  async function submit(action) {
    const request = new AbortController()
    inFlight = request
    reading = options.reconnect && (!action || action.name === options.reconnect ||
      (action.trigger === "submit" && action.element === form))
    const deadline = setTimeout(() => request.abort(), timeout)
    busy(true)
    try {
      const response = await fetch(url, {
        method: "POST", headers: { Accept: "application/json" }, body: body(action),
        credentials: "same-origin", redirect: "error", signal: request.signal,
      })
      if (stopped || inFlight !== request) return
      if (response.status === 401 || response.status === 403 || response.status === 410) {
        say("Session expired. Reload this page.")
        stop()
        return
      }
      if (!response.ok && response.status !== 409) throw new Error("Update failed")
      const reply = await response.json()
      if (stopped || inFlight !== request) return
      const patch = root.apply(reply)
      version.value = String(root.version)
      root.setConnected(true)
      options.onPatch?.(patch, action)
      if (patch.reset) {
        // Discard checks for the old DOM. A write that committed after the
        // snapshot was taken can still require one independent fresh read.
        discardInputs()
        say("Latest data loaded. Review it before resubmitting.")
      } else if (warning) say(warning)
      else if (!patch.commands.some(command => command.kind === "announce")) say("Up to date")
    } catch (error) {
      if (stopped || inFlight !== request) return
      discardInputs()
      invalidated = false
      root.setConnected(false)
      say(interval ? "Update unavailable. Retrying soon." : "Update unavailable. Use the form to retry.")
      options.onError?.(error)
    } finally {
      clearTimeout(deadline)
      if (inFlight === request) {
        inFlight = null
        busy(false)
        // Keep the latest read-only link clicked during a background
        // refresh. Retired controls and failed or reset replies drop it.
        const link = navigation
        navigation = null
        if (link && currentAction(root, link)) root.send(link)
        // Every accepted check starts with the newly committed revision.
        // Skip removed controls and targets without blocking later fields.
        while (waiting.length && !inFlight && !stopped && root.connected) {
          const next = waiting.shift()
          if (currentAction(root, next)) root.send(next)
        }
        if (!inFlight) warning = ""
        if (!inFlight && invalidated) {
          invalidated = false
          refresh()
        }
      }
    }
  }

  function send(action) {
    if (stopped) return false
    if (inFlight) {
      if (reading && action?.trigger === "click" && options.deferLink?.(action)) {
        navigation = action
        return true
      }
      if (action?.trigger === "input" || action?.trigger === "change") {
        const source = action.source ?? action.element
        const prior = waiting.findIndex(item => (item.source ?? item.element) === source && item.trigger === action.trigger)
        if (prior >= 0) waiting.splice(prior, 1)
        if (waiting.length === pendingInputs) {
          warning = "Some edits were not checked. Edit those fields again or submit the form."
          say(warning)
          return false
        }
        waiting.push(action)
      } else if (action) {
        warning ||= "Update in progress. Try again shortly."
        say(warning)
      }
      return true
    }
    void submit(action)
    return true
  }

  const root = new PulseRoot(element, {
    ...options, send, scope: form.contains(element) ? form : element,
  })
  const refresh = () => { if (!document.hidden) send() }
  // Keep at most one read behind the current request and field checks.
  // A notification can never enqueue, retry or supersede a form action.
  function invalidate() {
    if (stopped || document.hidden) return
    if (inFlight) invalidated = true
    else refresh()
  }
  const timer = interval > 0 ? setInterval(refresh, interval) : null
  version.value = String(root.version)
  if (interval) document.addEventListener("visibilitychange", refresh, listeners)
  form.addEventListener("submit", event => {
    if (event.defaultPrevented || stopped) return
    // Only a dedicated read form may opt into explicit recovery. Send the
    // named read without a submitter or any queued editor action.
    if (!root.connected && options.reconnect) {
      event.preventDefault()
      send({ name: options.reconnect })
      return
    }
    // A native fallback may keep the same server session in its response.
    // Unregister the page-exit beacon before handing over to the browser.
    if (!root.connected) return stop()
    event.preventDefault()
    root.cancelPending(undefined, form)
    send({ trigger: "submit", element: form, submitter: event.submitter })
  }, listeners)
  window.addEventListener("pagehide", event => {
    if (event.persisted) {
      discardInputs()
      invalidated = false
      inFlight?.abort()
      inFlight = null
      root.setConnected(false)
      busy(false)
      return
    }
    try {
      if (close && navigator.sendBeacon) navigator.sendBeacon(url, body({ name: close }))
    } catch (error) { options.onError?.(error) }
    finally { stop() }
  }, listeners)
  window.addEventListener("pageshow", event => {
    if (!event.persisted) return
    if (sync) send({ name: sync })
    else if (interval) refresh()
    else root.setConnected(true)
  }, listeners)
  return { root, refresh, invalidate, signal: lifetime.signal, destroy: stop }
}
