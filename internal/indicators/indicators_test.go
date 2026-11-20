package indicators

import (
	"math"
	"testing"
	"time"
)

func TestIncreasingDailyBars(t *testing.T) {
	var bars []Bar
	d := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	for i := 0; i < 61; i++ {
		bars = append(bars, Bar{Date: d.AddDate(0, 0, i).Format("2006-01-02"), Close: float64(100 + i)})
	}
	r, err := Compute(bars)
	if err != nil {
		t.Fatal(err)
	}
	if *r.SMA20 != 150.5 || *r.SMA50 != 135.5 || math.Abs(*r.Return60-0.6) > 1e-10 || *r.RSI14 != 100 {
		t.Fatalf("unexpected indicators: %+v", r)
	}
	if r.Volatility20 == nil || *r.Volatility20 <= 0 {
		t.Fatalf("invalid volatility: %+v", r)
	}
}

func TestMissingHistoryAndBadBars(t *testing.T) {
	r, err := Compute([]Bar{{Date: "2026-01-02", Close: 10}})
	if err != nil || r.SMA20 != nil || r.RSI14 != nil || r.Return5 != nil {
		t.Fatalf("unexpected result: %+v %v", r, err)
	}
	for _, bars := range [][]Bar{{{Date: "2026-01-01", Close: 0}}, {{Date: "2026-01-02", Close: 1}, {Date: "2026-01-02", Close: 2}}, {{Date: "2026-01-02", Close: math.NaN()}}} {
		if _, err := Compute(bars); err == nil {
			t.Fatalf("accepted invalid bars: %+v", bars)
		}
	}
}

func TestRSIFlatAndFalling(t *testing.T) {
	var flat, fall []Bar
	d := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	for i := 0; i < 16; i++ {
		date := d.AddDate(0, 0, i).Format("2006-01-02")
		flat = append(flat, Bar{Date: date, Close: 10})
		fall = append(fall, Bar{Date: date, Close: float64(20 - i)})
	}
	f, _ := Compute(flat)
	l, _ := Compute(fall)
	if *f.RSI14 != 50 || *l.RSI14 != 0 {
		t.Fatalf("flat=%v falling=%v", *f.RSI14, *l.RSI14)
	}
}
