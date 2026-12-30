defmodule Comparison.Store do
  def child_spec(_opts) do
    Postgrex.child_spec(
      name: __MODULE__,
      hostname: "127.0.0.1",
      port: String.to_integer(System.fetch_env!("PGPORT")),
      username: "bench",
      database: "bench",
      password: System.get_env("PGPASSWORD"),
      ssl: false,
      pool_size: String.to_integer(System.fetch_env!("PGPOOL")),
      prepare: :named
    )
  end

  def query(operation, id) do
    sql =
      case operation do
        :read -> "SELECT id, title FROM books WHERE id = $1"
        :bump -> "UPDATE books SET version = version + 1 WHERE id = $1 RETURNING version"
      end

    Postgrex.query!(__MODULE__, sql, [id], cache_statement: Atom.to_string(operation)).rows
  end
end
