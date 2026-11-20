package indicators

import (
	"context"
	"io"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"
)

type transportFunc func(*http.Request) (*http.Response, error)

func (f transportFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestDailyHistoryExcludesCurrentSessionAndRejectsWrongIdentity(t *testing.T) {
	payload := `{"chart":{"result":[{"meta":{"symbol":"AAPL","currency":"USD"},"timestamp":[1793975400,1794234600],"indicators":{"quote":[{"close":[100,101]}],"adjclose":[{"adjclose":[100,101]}]}}]}}`
	client := &http.Client{Transport: transportFunc(func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(payload)), Header: make(http.Header)}, nil
	})}
	now := time.Date(2026, 11, 9, 18, 0, 0, 0, time.UTC)
	bars, err := DailyHistory(context.Background(), client, "AAPL", now)
	if err != nil || len(bars) != 1 || bars[0].Date != "2026-11-06" {
		t.Fatalf("bars=%+v err=%v", bars, err)
	}
	if _, err = DailyHistory(context.Background(), client, "MSFT", now); err == nil {
		t.Fatal("wrong symbol accepted")
	}
}

func TestLiveDailyHistory(t *testing.T) {
	if os.Getenv("TEST_LIVE_INDICATORS") != "1" {
		t.Skip("explicit live data test")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	bars, err := DailyHistory(ctx, &http.Client{Timeout: 15 * time.Second}, "AAPL", time.Now())
	if err != nil {
		t.Fatal(err)
	}
	r, err := Compute(bars)
	if err != nil || len(bars) < 61 || r.RawClose == nil || r.RSI14 == nil || r.SMA50 == nil {
		t.Fatalf("incomplete live history: %+v %v", r, err)
	}
	t.Logf("source Yahoo AAPL as_of=%s bars=%d", r.AsOf, r.Bars)
}
