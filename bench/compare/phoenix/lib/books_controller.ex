defmodule Comparison.BooksController do
  use Phoenix.Controller, formats: [:html, :json]

  def health(conn, _params), do: text(conn, "ok")

  def show(conn, %{"id" => id}), do: book(conn, id, :json)

  def wait(conn, %{"id" => id}), do: book(conn, id, :wait)

  def page(conn, %{"id" => id}), do: book(conn, id, :html)
  def read(conn, %{"id" => id}), do: book(conn, id, :read)
  def bump(conn, %{"id" => id}), do: book(conn, id, :bump)

  defp book(conn, raw, operation) do
    case Integer.parse(raw) do
      {id, ""} when id > 0 and id <= 9_223_372_036_854_775_807 ->
        respond(conn, id, operation)

      _ ->
        conn |> put_status(400) |> json(%{error: "invalid"})
    end
  end

  defp respond(conn, id, operation) when operation in [:read, :bump] do
    case Comparison.Store.query(operation, id) do
      [[id, title]] -> json(conn, %{"id" => id, "title" => title})
      [[version]] -> json(conn, %{version: version})
      [] -> missing(conn)
    end
  end

  defp respond(conn, id, :wait) do
    Process.sleep(5)
    respond(conn, id, :json)
  end

  defp respond(conn, id, format) do
    case title(id) do
      nil -> missing(conn)
      title when format == :json -> json(conn, %{"id" => id, "title" => title})
      title -> html(conn, book_page(id, title))
    end
  end

  defp missing(conn), do: conn |> put_status(404) |> json(%{error: "missing"})
  defp title(7), do: "The Secret Garden"
  defp title(42), do: "Wind & Water <Vol 2>"
  defp title(_), do: nil

  defp book_page(id, title) do
    items =
      for _ <- 1..20 do
        {:safe, escaped} = Phoenix.HTML.html_escape(title)
        ["<li>", escaped, "</li>"]
      end

    [
      "<!doctype html><html><body><h1>Book ",
      Integer.to_string(id),
      "</h1><ul>",
      items,
      "</ul></body></html>"
    ]
  end

  def quote(conn, %{"item" => item, "qty" => qty, "price" => price})
      when is_binary(item) and qty in 1..10_000 and price in 1..10_000,
      do: json(conn, %{"item" => item, "total" => qty * price})

  def quote(conn, _params), do: conn |> put_status(422) |> json(%{error: "invalid"})

  def echo(conn, _params) do
    case read_body(conn, length: 65_536) do
      {:ok, data, conn} when byte_size(data) <= 65_536 ->
        conn |> put_resp_content_type("application/octet-stream", nil) |> send_resp(200, data)

      {_, _, conn} ->
        send_resp(conn, 413, "")

      {:error, _} ->
        send_resp(conn, 400, "")
    end
  end
end
