defmodule Comparison.Profile do
  use GenServer

  @limit 1_000_000

  def start_link(_opts), do: GenServer.start_link(__MODULE__, [], name: __MODULE__)

  @impl true
  def init(_) do
    :ets.new(__MODULE__, [:named_table, :public, :set, write_concurrency: true])
    :ets.insert(__MODULE__, {:count, 0})
    {:ok, System.fetch_env!("PROFILE_PATH")}
  end

  # DBConnection calls this synchronously in the querying process. Retain
  # only timings and require all three fields for each successful query.
  def log(entry) do
    Process.put(__MODULE__, {entry.pool_time, entry.connection_time, entry.decode_time})
  end

  def record(op, started) do
    elapsed = System.monotonic_time() - started
    {wait, connection, decode} = Process.delete(__MODULE__)
    index = :ets.update_counter(__MODULE__, :count, 1)
    if index > @limit, do: raise("Profile buffer full")
    :ets.insert(__MODULE__, {index, op, elapsed, wait, connection + decode, decode})
  end

  # The driver calls this only after every outstanding request has returned.
  def flush, do: GenServer.call(__MODULE__, :flush, 30_000)

  @impl true
  def handle_call(:flush, _from, path) do
    count = :ets.lookup_element(__MODULE__, :count, 2)
    if count > @limit, do: raise("Profile buffer full")

    File.open!(path, [:write, :raw, :binary], fn file ->
      1..count//1
      |> Stream.chunk_every(1024)
      |> Enum.each(fn ids -> :ok = :file.write(file, Enum.map(ids, &line/1)) end)
    end)

    ^count = :ets.lookup_element(__MODULE__, :count, 2)
    :ets.delete_all_objects(__MODULE__)
    :ets.insert(__MODULE__, {:count, 0})
    {:reply, :ok, path}
  end

  defp line(index) do
    [{^index, op, total, wait, service, decode}] = :ets.lookup(__MODULE__, index)
    "#{op},#{us(total)},#{us(wait)},#{us(service)},#{us(decode)}\n"
  end

  defp us(value), do: System.convert_time_unit(value, :native, :microsecond)
end
