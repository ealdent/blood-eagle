import Config

config :comparison, Comparison.Endpoint,
  server: true,
  secret_key_base: Base.encode64(:crypto.strong_rand_bytes(64)),
  http: [
    ip: {127, 0, 0, 1},
    port: String.to_integer(System.fetch_env!("PORT")),
    http_options: [compress: false],
    http_1_options: [max_requests: 1_000_000],
    websocket_options: [compress: false]
  ]
