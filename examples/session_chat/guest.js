(() => {
  const byId = id => document.getElementById(id)
  const start = byId("start"), end = byId("end"), transport = byId("transport")
  const message = byId("message"), send = byId("send"), result = byId("result")
  const status = byId("status")
  let profile, connection, room

  function state(text, ready = false) {
    status.textContent = text
    status.dataset.ready = String(ready)
    message.disabled = send.disabled = !ready
  }

  function disconnect() {
    const old = connection
    connection = room = undefined
    if (old) old.disconnect()
  }

  function connect() {
    disconnect()
    if (!profile?.subject) return
    state("Connecting")
    const proof = profile.query ? {params: {_csrf_token: profile.csrf}} : {authToken: profile.csrf}
    const socket = new Phoenix.Socket("/socket", {
      ...proof,
      transport: transport.value === "poll" ? Phoenix.LongPoll : WebSocket,
      reconnectAfterMs: () => 60000,
    })
    connection = socket
    const stopped = () => {
      if (connection !== socket) return
      disconnect()
      state("Session unavailable")
    }
    socket.onError(stopped)
    socket.onClose(stopped)
    socket.connect()
    room = socket.channel("account:" + profile.subject)
    room.join()
      .receive("ok", data => {
        if (connection !== socket || data.subject !== profile.subject) return
        state("Connected", true)
        message.focus()
      })
      .receive("error", stopped)
      .receive("timeout", stopped)
  }

  async function refresh(action) {
    start.disabled = end.disabled = transport.disabled = true
    try {
      if (action === "end") disconnect()
      const response = await fetch(action ? "/session/" + action : "/session", action ? {
        method: "POST", headers: {"X-CSRF-Token": profile.csrf},
      } : {})
      if (!response.ok) throw new Error("Session unavailable")
      if (action === "end") {
        message.value = ""
        result.textContent = "Your reply will appear here."
        return await refresh()
      }
      profile = await response.json()
      byId("subject").textContent = profile.subject ?? "No active session"
      byId("warning").hidden = !profile.query
      start.hidden = Boolean(profile.subject)
      end.hidden = !profile.subject
      if (profile.subject) connect()
      else state("Signed out")
    } catch {
      disconnect()
      state("Session unavailable")
    } finally {
      start.disabled = end.disabled = transport.disabled = false
    }
  }

  start.onclick = () => refresh("start")
  end.onclick = () => refresh("end")
  transport.onchange = connect
  document.querySelector("form").onsubmit = event => {
    event.preventDefault()
    if (!room || !room.isJoined()) return
    const active = room
    const finish = text => {
      if (room !== active) return
      result.textContent = text
      send.disabled = false
    }
    send.disabled = true
    active.push("echo", {text: message.value})
      .receive("ok", data => finish(data.text))
      .receive("error", () => finish("Message rejected."))
      .receive("timeout", () => finish("No reply received."))
  }
  refresh()
})()
