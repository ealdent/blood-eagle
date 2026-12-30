package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"net"
	"strconv"
	"strings"
	"time"
)

type exchange struct {
	request []byte
	status  string
	media   string
	body    []byte // nil only for the changing version on a database write
}

// Prepare the complete HTTP/1.1 messages before warm-up. The mix advances per
// connection, so each client exercises the same paths even if speeds differ.
func fixtures(addr, scenario string) ([]exchange, error) {
	const (
		jsonType   = "application/json"
		binaryType = "application/octet-stream"
		book       = `{"id":42,"title":"Wind & Water <Vol 2>"}`
		invalid    = `{"error":"invalid"}`
	)
	get := func(path string, status int, media, body string) exchange {
		req := "GET " + path + " HTTP/1.1\r\nHost: " + addr + "\r\n\r\n"
		return exchange{[]byte(req), fmt.Sprintf("HTTP/1.1 %d ", status), media, []byte(body)}
	}
	post := func(path, media string, input []byte, status int, body []byte) exchange {
		header := "POST " + path + " HTTP/1.1\r\nHost: " + addr + "\r\n"
		if media != "" {
			header += "Content-Type: " + media + "\r\n"
		} else {
			media = jsonType
		}
		header += fmt.Sprintf("Content-Length: %d\r\n\r\n", len(input))
		return exchange{append([]byte(header), input...), fmt.Sprintf("HTTP/1.1 %d ", status), media, body}
	}
	switch scenario {
	case "health":
		return []exchange{get("/health", 200, "text/plain", "ok")}, nil
	case "lookup":
		return []exchange{get("/api/books/42", 200, jsonType, book)}, nil
	case "read":
		return []exchange{get("/db/books/42", 200, jsonType, book)}, nil
	case "wait":
		return []exchange{get("/wait/42", 200, jsonType, book)}, nil
	case "missing":
		return []exchange{
			get("/api/books/bad", 400, jsonType, invalid),
			get("/api/books/99", 404, jsonType, `{"error":"missing"}`),
		}, nil
	case "html":
		page := "<!doctype html><html><body><h1>Book 42</h1><ul>" +
			strings.Repeat("<li>Wind &amp; Water &lt;Vol 2&gt;</li>", 20) + "</ul></body></html>"
		return []exchange{get("/books/42", 200, "text/html", page)}, nil
	case "quote":
		ok := post("/api/quote", jsonType, []byte(`{"item":"Book \"A\"","qty":3,"price":499}`), 200, []byte(`{"item":"Book \"A\"","total":1497}`))
		bad := post("/api/quote", jsonType, []byte(`{"item":"Book \"A\"","qty":0,"price":499}`), 422, []byte(invalid))
		return []exchange{ok, ok, ok, bad}, nil
	case "echo":
		data := make([]byte, 65536)
		for i := range data {
			data[i] = byte(i)
		}
		return []exchange{post("/echo", binaryType, data, 200, data)}, nil
	case "bump":
		return []exchange{post("/db/books/42/bump", "", nil, 200, nil)}, nil
	default:
		return nil, fmt.Errorf("unknown HTTP scenario %q", scenario)
	}
}

type httpOperation struct {
	conn     *countedConn
	reader   *bufio.Reader
	cases    []exchange
	next     int
	buf      []byte
	versions []int
}

func openHTTP(addr, scenario string, index int) (*httpOperation, error) {
	cases, err := fixtures(addr, scenario)
	if err != nil {
		return nil, err
	}
	conn, err := net.DialTimeout("tcp", addr, 5*time.Second)
	if err != nil {
		return nil, err
	}
	c := &countedConn{Conn: conn}
	size := 64
	for _, x := range cases {
		size = max(size, len(x.body))
	}
	return &httpOperation{conn: c, reader: bufio.NewReader(c), cases: cases, next: index, buf: make([]byte, size)}, nil
}

func (o *httpOperation) Close()                { o.conn.Close() }
func (o *httpOperation) Bytes() (int64, int64) { return o.conn.sent, o.conn.received }

func (o *httpOperation) Do() error {
	x := &o.cases[o.next%len(o.cases)]
	o.next++
	if _, err := o.conn.Write(x.request); err != nil {
		return err
	}
	n, err := o.headers(x)
	if err != nil {
		return err
	}
	if n > len(o.buf) {
		return fmt.Errorf("unexpected body length %d", n)
	}
	body := o.buf[:n]
	if _, err = io.ReadFull(o.reader, body); err != nil {
		return err
	}
	if x.body != nil {
		if !bytes.Equal(body, x.body) {
			return fmt.Errorf("unexpected body (%d bytes): %.96q", n, body)
		}
		return nil
	}

	const prefix = `{"version":`
	if n < len(prefix)+2 || !bytes.HasPrefix(body, []byte(prefix)) || body[n-1] != '}' || body[len(prefix)] < '1' || body[len(prefix)] > '9' {
		return fmt.Errorf("unexpected update response %q", body)
	}
	version, err := strconv.Atoi(string(body[len(prefix) : n-1]))
	if err != nil {
		return err
	}
	o.versions = append(o.versions, version)
	return nil
}

// A deliberately narrow reader for the fixtures. Fail on a closed connection
// or any framing other than a single Content-Length. Never reconnect or retry.
func (o *httpOperation) headers(x *exchange) (int, error) {
	line, err := o.reader.ReadSlice('\n')
	if err != nil {
		return 0, err
	}
	if !bytes.HasPrefix(line, []byte(x.status)) {
		return 0, fmt.Errorf("expected %s, got %q", x.status, line)
	}
	length := -1
	typed := false
	for {
		line, err = o.reader.ReadSlice('\n')
		if err != nil {
			return 0, err
		}
		if string(line) == "\r\n" {
			break
		}
		key, value, ok := bytes.Cut(line, []byte(":"))
		if !ok {
			return 0, fmt.Errorf("malformed HTTP header %q", line)
		}
		value = bytes.TrimSpace(value)
		switch {
		case bytes.EqualFold(key, []byte("Content-Length")):
			if length != -1 {
				return 0, fmt.Errorf("repeated Content-Length")
			}
			length, err = strconv.Atoi(string(value))
			if err != nil || length < 0 {
				return 0, fmt.Errorf("invalid Content-Length %q", value)
			}
		case bytes.EqualFold(key, []byte("Content-Type")):
			media, _, _ := bytes.Cut(value, []byte(";"))
			if typed || !bytes.EqualFold(media, []byte(x.media)) {
				return 0, fmt.Errorf("unexpected Content-Type %q, expected %s", value, x.media)
			}
			typed = true
		case bytes.EqualFold(key, []byte("Transfer-Encoding")), bytes.EqualFold(key, []byte("Connection")) && bytes.EqualFold(value, []byte("close")):
			return 0, fmt.Errorf("unexpected header %q", line)
		}
	}
	if !typed || length == -1 {
		return 0, fmt.Errorf("missing Content-Length or Content-Type")
	}
	return length, nil
}
