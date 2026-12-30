defmodule Comparison.Store do
  use GenServer
  alias Exqlite.Sqlite3

  def start_link(_opts), do: GenServer.start_link(__MODULE__, [], name: __MODULE__)
  def query(operation, id), do: GenServer.call(__MODULE__, {operation, id})

  @impl true
  def init(_) do
    {:ok, db} = Sqlite3.open(":memory:")

    :ok =
      Sqlite3.execute(db, """
      CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, version INTEGER NOT NULL);
      INSERT INTO books VALUES (7, 'The Secret Garden', 0), (42, 'Wind & Water <Vol 2>', 0);
      """)

    {:ok, db}
  end

  @impl true
  def handle_call({operation, id}, _from, db) do
    sql =
      case operation do
        :read -> "SELECT id, title FROM books WHERE id = ?"
        :bump -> "UPDATE books SET version = version + 1 WHERE id = ? RETURNING version"
      end

    {:ok, statement} = Sqlite3.prepare(db, sql)

    try do
      :ok = Sqlite3.bind(statement, [id])
      {:ok, rows} = Sqlite3.fetch_all(db, statement)
      {:reply, rows, db}
    after
      :ok = Sqlite3.release(db, statement)
    end
  end
end
