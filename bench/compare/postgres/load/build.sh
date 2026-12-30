#!/bin/sh
# Build with the primary client's HTTP reader, fixtures and TCP counters.
set -eu
cd "$(dirname "$0")/../../../.."
mkdir -p build/pg-client
cp bench/compare/load/http.go bench/compare/load/websocket.go \
    bench/compare/load/go.mod bench/compare/load/go.sum \
    bench/compare/postgres/load/main.go build/pg-client/
cd build/pg-client
go build -trimpath -o ../pg-load main.go http.go websocket.go
