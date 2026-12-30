defmodule Comparison.MixProject do
  use Mix.Project

  def project do
    [
      app: :comparison,
      version: "0.1.0",
      elixir: "~> 1.15",
      start_permanent: Mix.env() == :prod,
      deps: [
        {:phoenix, "~> 1.8.0"},
        {:phoenix_html, "~> 4.0"},
        {:bandit, "~> 1.0"},
        {:postgrex, "~> 0.23.1"},
        {:jason, "~> 1.4"}
      ]
    ]
  end

  def application do
    [mod: {Comparison.Application, []}, extra_applications: [:logger, :runtime_tools]]
  end
end
