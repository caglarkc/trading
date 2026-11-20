package modelrunner

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

func TestNVIDIAFallbackKeepsToolsAndPrivateSession(t *testing.T) {
	type request struct {
		Model    string           `json:"model"`
		Messages []nvidiaMessage  `json:"messages"`
		Tools    []map[string]any `json:"tools"`
	}
	var secondaryRequests int
	api := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer test-key" {
			t.Error("NVIDIA authentication header missing")
		}
		var req request
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			t.Error(err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		if req.Model == nvidiaModels[0] {
			w.WriteHeader(529)
			return
		}
		if req.Model != nvidiaModels[1] {
			t.Errorf("unexpected model %s", req.Model)
		}
		secondaryRequests++
		var message string
		switch secondaryRequests {
		case 1:
			if len(req.Tools) != 6 {
				t.Errorf("expected six scoped account tools, got %d", len(req.Tools))
			}
			message = `{"role":"assistant","content":null,"reasoning_content":"tool reasoning","tool_calls":[{"id":"account-1","type":"function","function":{"name":"account","arguments":"{}"}}]}`
		case 2:
			last := req.Messages[len(req.Messages)-1]
			if last.Role != "tool" || last.CallID != "account-1" || last.Content != `{"cash":42}` {
				t.Errorf("unexpected tool response: %+v", last)
			}
			if req.Messages[len(req.Messages)-2].Reasoning != "tool reasoning" {
				t.Error("tool call reasoning was not returned to the same model")
			}
			message = `{"role":"assistant","content":"{}"}`
		case 3:
			message = `{"role":"assistant","content":"{\"cash\":42}"}`
		case 4:
			history := req.Messages[1 : len(req.Messages)-1]
			if len(history) != 2 || history[0].Content != "private prompt" || history[1].Content != `{"cash":42}` {
				t.Errorf("unexpected session history: %+v", history)
			}
			if len(req.Tools) != 0 {
				t.Error("session inherited tools from a previous call")
			}
			message = `{"role":"assistant","content":"{\"cash\":42}"}`
		default:
			t.Error("unexpected API request")
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"choices":[{"message":` + message + `}],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}`))
	}))
	defer api.Close()

	root, err := os.MkdirTemp("/tmp", "trading-tool-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(root)
	workspace := filepath.Join(root, "A", "workspace")
	if err = os.MkdirAll(workspace, 0700); err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("unix", filepath.Join(workspace, "bridge.sock"))
	if err != nil {
		t.Fatal(err)
	}
	server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var call struct{ Name string }
		if err := json.NewDecoder(r.Body).Decode(&call); err != nil || call.Name != "account" {
			t.Error("unexpected scoped call")
		}
		w.Write([]byte(`{"cash":42}`))
	})}
	go server.Serve(listener)
	defer server.Close()

	provider, err := NewNVIDIA("test-key", "")
	if err != nil {
		t.Fatal(err)
	}
	provider.endpoint = api.URL
	runner := New(root, nil, nil)
	runner.NVIDIA = provider
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	var session string
	q := Request{
		Wallet: "A", Prompt: "private prompt", MCP: true, RunID: uuid.NewString(),
		Schema: json.RawMessage(`{"type":"object","required":["cash"],"properties":{"cash":{"type":"number"}}}`),
		OnSessionStarted: func(id string) error {
			session = id
			return nil
		},
	}
	result, err := runner.Run(ctx, q)
	if err != nil {
		t.Fatal(err)
	}
	if session == "" || result.SessionID != session || result.Model != nvidiaModels[1] ||
		string(result.Output) != `{"cash":42}` || !reflect.DeepEqual(result.Tools, []string{"account"}) ||
		!strings.Contains(string(result.Usage), `"total_tokens":45`) {
		t.Fatalf("unexpected result: %+v", result)
	}
	q.SessionID, q.MCP, q.Prompt, q.RunID = session, false, "resume", ""
	if _, err = runner.Run(ctx, q); err != nil {
		t.Fatal(err)
	}
	q.Wallet = "B"
	if _, err = runner.Run(ctx, q); err == nil || !strings.Contains(err.Error(), "unknown_session") {
		t.Fatalf("cross-wallet session returned %v", err)
	}
}
