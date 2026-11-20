package indicators

import (
	"context"
	"net/http"
	"sort"
	"strings"
	"sync"
	"time"
)

var universeCache struct {
	sync.Mutex
	key      string
	expires  time.Time
	data     map[string]Signal
	inflight chan struct{}
}

type Signal struct {
	Source     string  `json:"source"`
	PriceBasis string  `json:"price_basis"`
	Result     *Result `json:"result,omitempty"`
	Error      string  `json:"error,omitempty"`
}

// Universe calculates each symbol independently. Failed and insufficient
// histories are disclosed instead of being converted into neutral signals.
func Universe(ctx context.Context, symbols []string, now time.Time) map[string]Signal {
	keys := append([]string(nil), symbols...)
	sort.Strings(keys)
	key := now.UTC().Format("2006-01-02") + ":" + strings.Join(keys, ",")
	for {
		universeCache.Lock()
		if universeCache.key == key && now.Before(universeCache.expires) && universeCache.data != nil {
			data := universeCache.data
			universeCache.Unlock()
			return data
		}
		if universeCache.inflight != nil {
			done := universeCache.inflight
			universeCache.Unlock()
			select {
			case <-done:
				continue
			case <-ctx.Done():
				return map[string]Signal{}
			}
		}
		done := make(chan struct{})
		universeCache.inflight = done
		universeCache.Unlock()
		break
	}
	out := make(map[string]Signal, len(symbols))
	var mu sync.Mutex
	sem := make(chan struct{}, 8)
	var wg sync.WaitGroup
	client := &http.Client{Timeout: 12 * time.Second}
	for _, s := range symbols {
		s := s
		wg.Add(1)
		go func() {
			defer wg.Done()
			select {
			case sem <- struct{}{}:
			case <-ctx.Done():
				mu.Lock()
				out[s] = Signal{Source: "Yahoo Finance chart", Error: "deadline_exceeded"}
				mu.Unlock()
				return
			}
			defer func() { <-sem }()
			sig := Signal{Source: "Yahoo Finance chart", PriceBasis: "adjusted daily close; current session excluded"}
			bars, err := DailyHistory(ctx, client, s, now)
			if err == nil {
				var r Result
				r, err = Compute(bars)
				if err == nil {
					sig.Result = &r
				}
			}
			if err != nil {
				sig.Error = err.Error()
			}
			mu.Lock()
			out[s] = sig
			mu.Unlock()
		}()
	}
	wg.Wait()
	universeCache.Lock()
	if ctx.Err() == nil {
		universeCache.key = key
		universeCache.expires = now.Add(time.Hour)
		universeCache.data = out
	}
	close(universeCache.inflight)
	universeCache.inflight = nil
	universeCache.Unlock()
	return out
}
