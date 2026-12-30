import Config

config :exqlite, force_build: true
config :logger, level: :warning
config :phoenix, :json_library, Jason

config :comparison, Comparison.Endpoint,
  adapter: Bandit.PhoenixAdapter,
  url: [host: "127.0.0.1"],
  pubsub_server: Comparison.PubSub,
  render_errors: [formats: [json: Comparison.Errors], layout: false]
