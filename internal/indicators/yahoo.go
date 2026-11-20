package indicators

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// DailyHistory returns adjusted daily closes, excluding the current trading
// date even after the close. It explicitly preserves the source and cutoff.
// Callers must validate the symbol against the account's permitted universe.
func DailyHistory(ctx context.Context, client *http.Client, symbol string, now time.Time) ([]Bar, error) {
	if symbol == "" || len(symbol) > 20 || strings.ContainsAny(symbol, "/?:#") {
		return nil, fmt.Errorf("invalid_symbol")
	}
	providerSymbol := strings.ReplaceAll(symbol, ".", "-")
	u := "https://query1.finance.yahoo.com/v8/finance/chart/" + url.PathEscape(providerSymbol) + "?range=6mo&interval=1d&events=div%2Csplits"
	req, err := http.NewRequestWithContext(ctx, "GET", u, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", "Mozilla/5.0")
	res, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("history_unavailable: %w", err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("history_http_%d", res.StatusCode)
	}
	var data struct {
		Chart struct {
			Result []struct {
				Meta struct {
					Symbol   string `json:"symbol"`
					Currency string `json:"currency"`
				} `json:"meta"`
				Timestamp  []int64 `json:"timestamp"`
				Indicators struct {
					Quote []struct {
						Close []*float64 `json:"close"`
					} `json:"quote"`
					AdjClose []struct {
						Values []*float64 `json:"adjclose"`
					} `json:"adjclose"`
				} `json:"indicators"`
			} `json:"result"`
		} `json:"chart"`
	}
	if err = json.NewDecoder(io.LimitReader(res.Body, 2<<20)).Decode(&data); err != nil {
		return nil, fmt.Errorf("history_invalid_json")
	}
	if len(data.Chart.Result) != 1 {
		return nil, fmt.Errorf("history_missing_result")
	}
	v := data.Chart.Result[0]
	if !strings.EqualFold(v.Meta.Symbol, providerSymbol) || v.Meta.Currency != "USD" || len(v.Indicators.AdjClose) != 1 || len(v.Indicators.Quote) != 1 || len(v.Timestamp) != len(v.Indicators.Quote[0].Close) || len(v.Timestamp) != len(v.Indicators.AdjClose[0].Values) {
		return nil, fmt.Errorf("history_identity_or_currency_unverified")
	}
	et, err := time.LoadLocation("America/New_York")
	if err != nil {
		return nil, err
	}
	cutoff := now.In(et).Format("2006-01-02")
	bars := make([]Bar, 0, len(v.Timestamp))
	for i, stamp := range v.Timestamp {
		date := time.Unix(stamp, 0).In(et).Format("2006-01-02")
		price := v.Indicators.AdjClose[0].Values[i]
		raw := v.Indicators.Quote[0].Close[i]
		if date < cutoff {
			if price == nil || raw == nil || *raw <= 0 {
				return nil, fmt.Errorf("history_missing_close")
			}
			bars = append(bars, Bar{Date: date, Close: *price, RawClose: *raw})
		}
	}
	if _, err = Compute(bars); err != nil {
		return nil, err
	}
	if len(bars) == 0 {
		return nil, fmt.Errorf("history_no_completed_bars")
	}
	latest, err := time.Parse("2006-01-02", bars[len(bars)-1].Date)
	if err != nil || now.Sub(latest) > 7*24*time.Hour {
		return nil, fmt.Errorf("history_stale")
	}
	return bars, nil
}
