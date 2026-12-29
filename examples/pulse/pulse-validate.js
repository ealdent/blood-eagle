// Check one edited field without reserving the editor, changing its revision
// or serializing any other inputs. The ordinary save validates the entire row.
export function validatePulseFields(root, form, resource, fields, delay = 300, query) {
  const selector = query ? "form[phx-submit]" : "form[data-live-submit]"
  const allowed = new Map(fields.map(field => [resource + "[" + field + "]", field]))
  const url = new URL(form.action, document.baseURI)
  if (url.origin !== location.origin) throw new Error("Pulse checks require a local form")
  const pending = new Map()
  const lifetime = new AbortController()
  let active

  function messages(control, values) {
    const id = control.id + "--errors"
    const container = control.closest(".field")
    if (!container || !control.id) return
    let errors = document.getElementById(id)
    if (errors && !container.contains(errors)) return
    const refs = (control.getAttribute("aria-describedby") || "").split(/\s+/).filter(ref => ref && ref !== id)
    if (values.length) {
      const items = values.map(text => {
        const item = document.createElement("li")
        item.textContent = text
        return item
      })
      if (!errors) {
        errors = document.createElement("ul")
        errors.id = id
        errors.setAttribute("role", "alert")
        container.append(errors)
      }
      errors.replaceChildren(...items)
      refs.push(id)
      control.setAttribute("aria-invalid", "true")
    } else {
      errors?.remove()
      control.removeAttribute("aria-invalid")
    }
    if (refs.length) control.setAttribute("aria-describedby", refs.join(" "))
    else control.removeAttribute("aria-describedby")
  }

  const revision = control => control.form?.elements.namedItem("_pulse_revision")?.value
  function current({control, field, value, draft}) {
    return root.contains(control) && !control.matches(":disabled") && control.value === value &&
      allowed.get(control.name) === field && control.type !== "password" && control.type !== "file" &&
      revision(control) === draft
  }

  async function submit(body, signal) {
    const response = await fetch(url, {
      method: "POST", headers: {Accept: "application/json"}, body,
      credentials: "same-origin", redirect: "error", signal,
    })
    if (response.ok) return response.json()
  }

  // One request at a time. Only the latest edit per public field can wait.
  async function drain() {
    if (active || lifetime.signal.aborted) return
    for (const [field, item] of pending) {
      if (!item.ready) continue
      pending.delete(field)
      if (!current(item)) continue
      const csrf = form.elements.namedItem("_csrf_token")?.value
      if (!csrf) return
      const body = new URLSearchParams({_csrf_token: csrf, event: "validate", field, value: item.value})
      if (body.toString().length > 65536) continue
      const request = new AbortController()
      active = {field, request}
      const timeout = setTimeout(() => request.abort(), 5000)
      try {
        const result = query
          ? await query({field, value: item.value}, request.signal)
          : await submit(body, request.signal)
        if (!request.signal.aborted && current(item) &&
            Array.isArray(result) && result.every(value => typeof value === "string")) {
          messages(item.control, result)
        }
      } catch {
        // An interrupted check has no effect on a save or its recovery path.
      } finally {
        clearTimeout(timeout)
        active = undefined
        void drain()
      }
      return
    }
  }

  function changed(event) {
    const control = event.target
    const field = allowed.get(control.name)
    if (!field || !control.form?.matches(selector) ||
        control.matches(":disabled") || ["file", "password", "hidden"].includes(control.type)) return
    clearTimeout(pending.get(field)?.timer)
    pending.delete(field)
    if (active?.field === field) active.request.abort()
    if (event.isComposing) return
    const item = {control, field, value: control.value, draft: revision(control), ready: false}
    item.timer = setTimeout(() => {
      item.ready = true
      void drain()
    }, delay)
    pending.set(field, item)
  }

  function cancel() {
    for (const item of pending.values()) clearTimeout(item.timer)
    pending.clear()
    active?.request.abort()
  }
  const options = {signal: lifetime.signal}
  root.addEventListener("input", changed, options)
  root.addEventListener("compositionend", changed, options)
  root.addEventListener("submit", cancel, {...options, capture: true})
  window.addEventListener("pagehide", cancel, options)
  return () => {
    lifetime.abort()
    cancel()
  }
}
