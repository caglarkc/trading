// Package indicators calculates descriptive signals from completed daily bars.
// Its outputs are observations, not forecasts or trading instructions.
package indicators

import (
	"fmt"
	"math"
	"time"
)

type Bar struct {
	Date     string  `json:"date"`
	Close    float64 `json:"close"`
	RawClose float64 `json:"raw_close,omitempty"`
}

type Result struct {
	Version      string   `json:"version"`
	AsOf         string   `json:"as_of"`
	Bars         int      `json:"bars"`
	SMA20        *float64 `json:"sma20"`
	SMA50        *float64 `json:"sma50"`
	Return5      *float64 `json:"return_5d"`
	Return20     *float64 `json:"return_20d"`
	Return60     *float64 `json:"return_60d"`
	RSI14        *float64 `json:"rsi14"`
	Volatility20 *float64 `json:"annualized_volatility_20d"`
	RawClose     *float64 `json:"raw_close,omitempty"`
}

// Compute requires positive finite adjusted closing prices in strictly
// ascending order. A missing lookback is represented by nil, never zero.
func Compute(bars []Bar) (Result, error) {
	r := Result{Version: "daily-indicators-v1", Bars: len(bars)}
	var last time.Time
	for _, b := range bars {
		d, err := time.Parse("2006-01-02", b.Date)
		if err != nil || (!last.IsZero() && !d.After(last)) || b.Close <= 0 || math.IsNaN(b.Close) || math.IsInf(b.Close, 0) {
			return r, fmt.Errorf("invalid_daily_bar")
		}
		last = d
	}
	if len(bars) == 0 {
		return r, nil
	}
	r.AsOf = bars[len(bars)-1].Date
	if bars[len(bars)-1].RawClose > 0 {
		v := bars[len(bars)-1].RawClose
		r.RawClose = &v
	}
	sma := func(n int) *float64 {
		if len(bars) < n {
			return nil
		}
		var sum float64
		for _, b := range bars[len(bars)-n:] {
			sum += b.Close
		}
		v := sum / float64(n)
		return &v
	}
	ret := func(n int) *float64 {
		if len(bars) <= n {
			return nil
		}
		v := bars[len(bars)-1].Close/bars[len(bars)-1-n].Close - 1
		return &v
	}
	r.SMA20 = sma(20)
	r.SMA50 = sma(50)
	r.Return5 = ret(5)
	r.Return20 = ret(20)
	r.Return60 = ret(60)
	if len(bars) >= 15 {
		var gain, loss float64
		for i := 1; i <= 14; i++ {
			d := bars[i].Close - bars[i-1].Close
			if d > 0 {
				gain += d
			} else {
				loss -= d
			}
		}
		gain /= 14
		loss /= 14
		for i := 15; i < len(bars); i++ {
			d := bars[i].Close - bars[i-1].Close
			g, l := 0.0, 0.0
			if d > 0 {
				g = d
			} else {
				l = -d
			}
			gain = (gain*13 + g) / 14
			loss = (loss*13 + l) / 14
		}
		v := 50.0
		if loss == 0 && gain > 0 {
			v = 100
		} else if loss > 0 {
			v = 100 - 100/(1+gain/loss)
		}
		r.RSI14 = &v
	}
	if len(bars) >= 21 {
		var values [20]float64
		var mean float64
		start := len(bars) - 20
		for i := 0; i < 20; i++ {
			values[i] = math.Log(bars[start+i].Close / bars[start+i-1].Close)
			mean += values[i]
		}
		mean /= 20
		var sum float64
		for _, v := range values {
			sum += (v - mean) * (v - mean)
		}
		v := math.Sqrt(sum/19) * math.Sqrt(252)
		r.Volatility20 = &v
	}
	return r, nil
}
