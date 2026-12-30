package main

import (
	"bytes"
	"context"
	"fmt"
	"net"
	"strconv"
	"time"

	"github.com/gorilla/websocket"
)

// Count at the TCP stream boundary so lengths include framing and mask keys.
// Each operation uses its connections from one goroutine.
type countedConn struct {
	net.Conn
	sent, received int64
}

func (c *countedConn) Read(p []byte) (int, error) {
	n, err := c.Conn.Read(p)
	c.received += int64(n)
	return n, err
}

func (c *countedConn) Write(p []byte) (int, error) {
	n, err := c.Conn.Write(p)
	c.sent += int64(n)
	return n, err
}

type wsOperation struct {
	peers  []*websocket.Conn
	fanout bool
	seq    uint64
}

func (o *wsOperation) Bytes() (sent, received int64) {
	for _, peer := range o.peers {
		c := peer.UnderlyingConn().(*countedConn)
		sent += c.sent
		received += c.received
	}
	return
}

func (o *wsOperation) Close() {
	for _, peer := range o.peers {
		peer.Close()
	}
}

func openWS(addr, scenario string, clients int) ([]operation, error) {
	dialer := websocket.Dialer{
		HandshakeTimeout: 5 * time.Second,
		NetDialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
			c, err := (&net.Dialer{}).DialContext(ctx, network, addr)
			if err != nil {
				return nil, err
			}
			return &countedConn{Conn: c}, nil
		},
	}
	var ops []operation
	var op *wsOperation
	for i := 0; i < clients; i++ {
		if i == 0 || scenario == "heartbeat" {
			op = &wsOperation{fanout: scenario == "fanout"}
			ops = append(ops, op)
		}
		peer, _, err := dialer.Dial("ws://"+addr+"/socket/websocket?vsn=2.0.0", nil)
		if err == nil {
			op.peers = append(op.peers, peer)
			peer.SetReadLimit(4096)
			if op.fanout {
				err = wsRequest(peer, `["1","1","room:books","phx_join",{}]`, `["1","1","room:books"`, "")
			}
		}
		if err != nil {
			for _, opened := range ops {
				opened.Close()
			}
			return nil, fmt.Errorf("opening WebSocket %d: %w", i, err)
		}
	}
	return ops, nil
}

func (o *wsOperation) Do() error {
	// Keep message sizes fixed and detect stale acknowledgements and deliveries.
	o.seq++
	ref := strconv.FormatUint(1_000_000_000+o.seq, 10)
	if !o.fanout {
		prefix := `[null,"` + ref + `","phoenix"`
		return wsRequest(o.peers[0], prefix+`,"heartbeat",{}]`, prefix, "")
	}

	prefix := `["1","` + ref + `","room:books"`
	payload := `,"message",{"body":"book-` + ref + `"}]`
	event := `[null,null,"room:books"` + payload
	if err := wsRequest(o.peers[0], prefix+payload, prefix, event); err != nil {
		return err
	}
	// One publication in flight. Completion includes draining every socket.
	for i, peer := range o.peers[1:] {
		if err := wsExpect(peer, event); err != nil {
			return fmt.Errorf("subscriber %d: %w", i+1, err)
		}
	}
	return nil
}

func wsRead(peer *websocket.Conn) ([]byte, error) {
	kind, data, err := peer.ReadMessage()
	if err != nil {
		return nil, err
	}
	if kind != websocket.TextMessage {
		return nil, fmt.Errorf("expected WebSocket text, got type %d", kind)
	}
	return data, nil
}

func wsExpect(peer *websocket.Conn, event string) error {
	data, err := wsRead(peer)
	if err != nil {
		return err
	}
	if string(data) != event {
		return fmt.Errorf("expected %s, got %q", event, data)
	}
	return nil
}

func wsRequest(peer *websocket.Conn, request, prefix, event string) error {
	if err := peer.WriteMessage(websocket.TextMessage, []byte(request)); err != nil {
		return err
	}
	data, err := wsRead(peer)
	if err != nil {
		return err
	}
	// A sender may receive its broadcast either before or after its private ack.
	if event != "" && string(data) == event {
		event = ""
		data, err = wsRead(peer)
		if err != nil {
			return err
		}
	}
	// The two serializers may order JSON object keys differently.
	if !bytes.HasPrefix(data, []byte(prefix)) ||
		(string(data[len(prefix):]) != `,"phx_reply",{"status":"ok","response":{}}]` &&
			string(data[len(prefix):]) != `,"phx_reply",{"response":{},"status":"ok"}]`) {
		return fmt.Errorf("unexpected reply to %s: %q", request, data)
	}
	if event != "" {
		return wsExpect(peer, event)
	}
	return nil
}
