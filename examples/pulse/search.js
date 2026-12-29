// The native search form owns its action, fields and CSRF token.
import { pulseForm } from "/pulse-client.js"

pulseForm(document.getElementById("results"), {
  form: document.getElementById("search"),
  status: document.getElementById("matches"),
  sync: "sync", close: "close",
})
