defmodule Comparison.Application do
  use Application

  @impl true
  def start(_type, _args) do
    children = [
      {Phoenix.PubSub, name: Comparison.PubSub},
      Comparison.Store,
      Comparison.Endpoint
    ]

    Supervisor.start_link(children, strategy: :one_for_one)
  end
end

defmodule Comparison.Router do
  use Phoenix.Router

  scope "/", Comparison do
    get("/health", BooksController, :health)
    get("/api/books/:id", BooksController, :show)
    get("/wait/:id", BooksController, :wait)
    get("/books/:id", BooksController, :page)
    post("/api/quote", BooksController, :quote)
    post("/echo", BooksController, :echo)
    get("/db/books/:id", BooksController, :read)
    post("/db/books/:id/bump", BooksController, :bump)
  end
end

defmodule Comparison.Errors do
  def render(template, _assigns),
    do: %{error: Phoenix.Controller.status_message_from_template(template)}
end

defmodule Comparison.Endpoint do
  use Phoenix.Endpoint, otp_app: :comparison

  socket("/socket", Comparison.Socket, websocket: true, longpoll: false)

  plug(Plug.RequestId)

  plug(Plug.Parsers,
    parsers: [:json],
    length: 65_536,
    pass: ["application/octet-stream"],
    json_decoder: Jason
  )

  plug(Comparison.Router)
end
