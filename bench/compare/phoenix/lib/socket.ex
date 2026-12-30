defmodule Comparison.Socket do
  use Phoenix.Socket

  channel("room:books", Comparison.RoomChannel)

  @impl true
  def connect(_params, socket, _connect_info), do: {:ok, socket}

  @impl true
  def id(_socket), do: nil
end

defmodule Comparison.RoomChannel do
  use Phoenix.Channel

  @impl true
  def join("room:books", _params, socket), do: {:ok, socket}

  @impl true
  def handle_in("message", %{"body" => body}, socket) when is_binary(body) do
    broadcast!(socket, "message", %{body: body})
    {:reply, :ok, socket}
  end

  def handle_in(_event, _payload, socket), do: {:reply, {:error, %{}}, socket}
end
