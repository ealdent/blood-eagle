// Fixed-count HTTP client for the PostgreSQL comparison. Build with build.sh.
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"os"
	"slices"
	"strings"
	"sync"
	"time"
)

// The shared WebSocket source supplies countedConn and uses this interface.
type operation interface {
	Do() error
	Bytes() (sent, received int64)
	Close()
}

type client struct {
	*httpOperation
	key   int
	times []int64
}

// Each connection owns one key and advances through the same repeating
// sequence, offset by its index. Both phases contain whole cycles.
func open(addr, scenario, cycle string, index, capacity int) client {
	op, err := openHTTP(addr, "read", index)
	if err != nil {
		log.Fatal(err)
	}
	read := op.cases[0]
	writes, err := fixtures(addr, "bump")
	if err != nil {
		log.Fatal(err)
	}
	bump := writes[0]
	key := 42
	if scenario == "spread" {
		key = 1001 + index
		for _, x := range []*exchange{&read, &bump} {
			x.request = bytes.Replace(x.request, []byte("/db/books/42"), []byte(fmt.Sprintf("/db/books/%d", key)), 1)
		}
		read.body = []byte(fmt.Sprintf(`{"id":%d,"title":"Wind & Water <Vol 2>"}`, key))
	}
	op.cases = make([]exchange, len(cycle))
	for i, kind := range cycle {
		op.cases[i] = read
		if kind == 'W' {
			op.cases[i] = bump
		}
	}
	op.versions = make([]int, 0, capacity/len(cycle)*strings.Count(cycle, "W"))
	return client{op, key, make([]int64, capacity)}
}

// No pipelining. Wall time includes the last client's final response check.
func drive(clients []client, requests int) time.Duration {
	gate := make(chan struct{})
	var ready, done sync.WaitGroup
	ready.Add(len(clients))
	done.Add(len(clients))
	for i := range clients {
		c := &clients[i]
		go func() {
			defer done.Done()
			ready.Done()
			<-gate
			for j := range requests {
				start := time.Now()
				if err := c.Do(); err != nil {
					log.Fatalf("client %d, request %d: %v", i, j, err)
				}
				c.times[j] = time.Since(start).Nanoseconds()
			}
		}()
	}
	ready.Wait()
	start := time.Now()
	close(gate)
	done.Wait()
	return time.Since(start)
}

// Replies on separate connections can arrive out of order. Each connection
// must see increasing versions and each key must return exactly 1 through N.
func checkVersions(clients []client, perClient int) {
	byKey := make(map[int][]int)
	for i, c := range clients {
		if len(c.versions) != perClient || !slices.IsSorted(c.versions) {
			log.Fatalf("client %d: missing or out-of-order versions", i)
		}
		byKey[c.key] = append(byKey[c.key], c.versions...)
	}
	for key, values := range byKey {
		slices.Sort(values)
		for i, v := range values {
			if v != i+1 {
				log.Fatalf("book %d: got version %d, expected %d", key, v, i+1)
			}
		}
	}
}

func distribution(ns []int64) map[string]int64 {
	slices.Sort(ns)
	out := map[string]int64{"count": int64(len(ns)), "max_ns": ns[len(ns)-1]}
	for _, p := range []int{50, 95, 99} {
		out[fmt.Sprintf("p%d_ns", p)] = ns[(len(ns)*p+99)/100-1]
	}
	return out
}

func traffic(clients []client) (sent, received int64) {
	for _, c := range clients {
		up, down := c.Bytes()
		sent += up
		received += down
	}
	return
}

func main() {
	addr := flag.String("addr", "", "host:port")
	scenario := flag.String("case", "", "read, bump, mixed80, mixed50 or spread")
	count := flag.Int("clients", 1, "number of persistent connections")
	warmup := flag.Int("warmup", 100, "warm-up requests per connection")
	requests := flag.Int("requests", 1000, "measured requests per connection")
	flag.Parse()
	cycle := map[string]string{"read": "R", "bump": "W", "mixed80": "RRRRW", "mixed50": "RW", "spread": "RW"}[*scenario]
	if cycle == "" || *count < 1 || *warmup < 0 || *requests <= 0 || *warmup%10 != 0 || *requests%10 != 0 {
		log.Fatal("expected a known workload, positive clients and requests, and counts divisible by ten")
	}
	clients := make([]client, *count)
	for i := range clients {
		clients[i] = open(*addr, *scenario, cycle, i, *warmup+*requests)
		defer clients[i].Close()
	}
	input := bufio.NewScanner(os.Stdin)
	barrier := func(name string) {
		fmt.Println(name)
		if !input.Scan() || input.Text() != "go" {
			log.Fatal("supervisor disconnected")
		}
	}
	writes := func(n int) int { return n / len(cycle) * strings.Count(cycle, "W") }
	drive(clients, *warmup)
	checkVersions(clients, writes(*warmup))
	warmSent, warmReceived := traffic(clients)
	barrier("ready")
	elapsed := drive(clients, *requests)
	barrier("done")
	sent, received := traffic(clients)
	checkVersions(clients, writes(*warmup+*requests))

	// Reconstruct the groups outside the timed window. Whole cycles mean
	// request zero of the measured phase has the original offset.
	var all, reads, bumps []int64
	for i, c := range clients {
		for j, ns := range c.times[:*requests] {
			all = append(all, ns)
			if cycle[(i+j)%len(cycle)] == 'W' {
				bumps = append(bumps, ns)
			} else {
				reads = append(reads, ns)
			}
		}
	}
	result := map[string]any{
		"warm_count": *warmup * *count, "elapsed_ns": elapsed.Nanoseconds(),
		"sent": sent - warmSent, "received": received - warmReceived,
		"setup_sent": 0, "setup_received": 0, "all": distribution(all),
	}
	if len(reads) > 0 {
		result["read"] = distribution(reads)
	}
	if len(bumps) > 0 {
		result["bump"] = distribution(bumps)
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		log.Fatal(err)
	}
}
