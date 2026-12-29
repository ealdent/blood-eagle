// This application's upload endpoint takes an exclusive lease on the log.
// Stage one selection in order. Wait until its last HTTP lease is released
// before sending progress over the same owner's LiveView channel.
async function send(entries, csrf, signal) {
  const accepted = []
  for (const entry of entries) {
    if (signal.aborted) return
    if (entry.isCancelled()) continue
    try {
      const { path, permit } = entry.metadata().data
      const stage = () => fetch(path, {
        method: "PUT", mode: "same-origin", credentials: "same-origin",
        redirect: "error", signal, body: entry.file,
        headers: {
          "Content-Type": entry.file.type || "application/octet-stream",
          "X-CSRF-Token": csrf, "X-Upload-Entry": entry.ref, "X-Upload-Permit": permit,
        },
      })
      let response = await stage()
      // A separate action in the same log can also hold the lease.
      // Retry only the explicit refusal, never an ambiguous network error.
      if (response.status === 503 && response.headers.get("Retry-After") === "1") {
        await new Promise(resolve => setTimeout(resolve, 1000))
        if (signal.aborted) return
        if (entry.isCancelled()) continue
        response = await stage()
      }
      if (signal.aborted) return
      if (entry.isCancelled()) continue
      if (response.status !== 204) return entry.error("rejected")
      accepted.push(entry)
    } catch {
      if (signal.aborted) return
      if (!entry.isCancelled()) return entry.error("interrupted")
    }
  }
  for (const entry of accepted) {
    if (!signal.aborted && !entry.isCancelled()) entry.progress(100)
  }
}

export const uploaders = {
  FieldLog(entries, onError) {
    const controller = new AbortController()
    onError(() => controller.abort())
    const csrf = document.querySelector('meta[name="csrf-token"]').content
    void send(entries, csrf, controller.signal)
  },
}
