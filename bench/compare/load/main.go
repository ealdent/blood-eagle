// One load process per server. The parent samples both processes at the two
// barriers so setup, warm-up and percentile calculation don't enter CPU cost.
package main

import (
	"bufio"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"math"
	"os"
	"slices"
	"sync"
	"time"
)

type operation interface {
	Do() error
	Bytes() (sent, received int64)
	Close()
}

type worker struct {
	op               operation
	group            string
	times, scheduled []int64
}

func open(addr, scenario string, clients int) []worker {
	var workers []worker
	switch scenario {
	case "heartbeat", "fanout", "idle":
		mode := scenario
		if mode == "idle" {
			mode = "fanout"
		}
		ops, err := openWS(addr, mode, clients)
		if err != nil {
			log.Fatal(err)
		}
		for _, op := range ops {
			workers = append(workers, worker{op: op, group: scenario})
		}
	default:
		for i := 0; i < clients; i++ {
			group := scenario
			if scenario == "paced" {
				group = "lookup"
			}
			if scenario == "isolation" {
				group = "wait"
				if i == clients-1 {
					group = "health"
				}
			}
			op, err := openHTTP(addr, group, i)
			if err != nil {
				log.Fatal(err)
			}
			workers = append(workers, worker{op: op, group: group})
		}
	}
	return workers
}

// For paced requests each client has its own fixed schedule. A late reply
// does not cancel, drop, or reschedule future requests.
const interval = 2 * time.Millisecond

func drive(workers []worker, duration time.Duration, paced bool) time.Duration {
	gate := make(chan struct{})
	var ready, finished sync.WaitGroup
	var start time.Time
	ready.Add(len(workers))
	finished.Add(len(workers))
	for i := range workers {
		w := &workers[i]
		go func() {
			defer finished.Done()
			ready.Done()
			<-gate
			end := start.Add(duration)
			for due := start; ; {
				if paced {
					if !due.Before(end) {
						break
					}
					time.Sleep(time.Until(due))
				}
				before := time.Now()
				if !paced && !before.Before(end) {
					break
				}
				if err := w.op.Do(); err != nil {
					log.Fatal(w.group, ": ", err)
				}
				after := time.Now()
				w.times = append(w.times, after.Sub(before).Nanoseconds())
				if paced {
					w.scheduled = append(w.scheduled, after.Sub(due).Nanoseconds())
					due = due.Add(interval)
				}
			}
		}()
	}
	ready.Wait()
	start = time.Now()
	close(gate)
	finished.Wait()
	return time.Since(start)
}

func traffic(workers []worker) (sent, received int64) {
	for _, w := range workers {
		up, down := w.op.Bytes()
		sent += up
		received += down
	}
	return
}

// Verify the exact set of committed versions, including warm-up, even if
// different connections receive their responses out of global order.
func checkVersions(workers []worker, count int) {
	var seen []int
	for _, w := range workers {
		values := w.op.(*httpOperation).versions
		if !slices.IsSorted(values) {
			log.Fatal("nonmonotonic response")
		}
		seen = append(seen, values...)
	}
	if len(seen) != count {
		log.Fatal("missing version")
	}
	slices.Sort(seen)
	for i, value := range seen {
		if value != i+1 {
			log.Fatalf("version %d, expected %d", value, i+1)
		}
	}
}

func distribution(ns []int64) map[string]int64 {
	if len(ns) == 0 {
		log.Fatal("empty latency sample")
	}
	slices.Sort(ns)
	out := map[string]int64{"count": int64(len(ns)), "max_ns": ns[len(ns)-1]}
	for _, p := range []int{50, 95, 99} {
		out[fmt.Sprintf("p%d_ns", p)] = ns[int(math.Ceil(float64(len(ns)*p)/100))-1]
	}
	return out
}

func main() {
	addr := flag.String("addr", "", "host:port")
	scenario := flag.String("case", "", "workload")
	clients := flag.Int("clients", 1, "connection count")
	warmup := flag.Duration("warmup", 400*time.Millisecond, "unmeasured warm-up")
	duration := flag.Duration("duration", 2*time.Second, "timed duration")
	flag.Parse()
	if *clients < 1 || *warmup <= 0 || *duration <= 0 {
		log.Fatal("invalid load parameters")
	}
	workers := open(*addr, *scenario, *clients)
	defer func() {
		for _, w := range workers {
			w.op.Close()
		}
	}()
	input := bufio.NewScanner(os.Stdin)
	barrier := func(name string) {
		fmt.Println(name)
		if !input.Scan() || input.Text() != "go" {
			log.Fatal("supervisor disconnected")
		}
	}
	setupUp, setupDown := traffic(workers)
	if *scenario == "idle" {
		// All connections have joined. Verify the entire room is still live
		// with a single checked broadcast after the idle snapshot.
		barrier("ready")
		if err := workers[0].op.Do(); err != nil {
			log.Fatal(err)
		}
		barrier("done")
		fmt.Printf("{\"setup_sent\":%d,\"setup_received\":%d}\n", setupUp, setupDown)
		return
	}
	paced := *scenario == "paced"
	drive(workers, *warmup, paced)
	warmCount := 0
	for i := range workers {
		w := &workers[i]
		warmCount += len(w.times)
		w.times = make([]int64, 0, 2*len(w.times)*int(*duration / *warmup + 1))
		w.scheduled = nil
	}
	up, down := traffic(workers)
	barrier("ready")
	elapsed := drive(workers, *duration, paced)
	barrier("done")
	sent, received := traffic(workers)
	var all, scheduled []int64
	groups := make(map[string][]int64)
	for _, w := range workers {
		if len(w.times) == 0 {
			log.Fatal("starved worker")
		}
		all = append(all, w.times...)
		scheduled = append(scheduled, w.scheduled...)
		if *scenario == "isolation" {
			groups[w.group] = append(groups[w.group], w.times...)
		}
	}
	if *scenario == "bump" {
		checkVersions(workers, warmCount+len(all))
	}
	result := map[string]any{
		"warm_count": warmCount, "elapsed_ns": elapsed.Nanoseconds(),
		"sent": sent - up, "received": received - down,
		"setup_sent": setupUp, "setup_received": setupDown, "all": distribution(all),
	}
	if paced {
		result["scheduled"] = distribution(scheduled)
	}
	for group, ns := range groups {
		result[group] = distribution(ns)
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		log.Fatal(err)
	}
}
