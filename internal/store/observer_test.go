package store

import (
	"github.com/caglarkc/trading/internal/domain"
	"github.com/caglarkc/trading/internal/marketdata"
	"testing"
	"time"
)

func TestMissingValuationNeverBecomesZero(t *testing.T) {
	a := domain.NewAccount()
	a.Lots = []domain.Lot{{AssetID: "x", Quantity: 2, Cost: "100"}}
	v := valueWallet(Wallet{Account: a}, nil, nil, time.Now())
	if v.Complete || v.Equity != nil || v.PositionValue != nil {
		t.Fatal(v)
	}
	price := "60"
	asof := time.Now().Add(-2 * time.Minute)
	q := marketdata.Snapshot{Validation: marketdata.Validation{Verified: true, Median: &price, AsOf: asof}}
	v = valueWallet(Wallet{Account: a}, map[string]string{"x": "ABC"}, map[string]marketdata.Snapshot{"x": q}, time.Now())
	if !v.Complete || *v.PositionValue != "120" || *v.Equity != "100120" || v.Positions[0].Quality != "stale" {
		t.Fatal(v)
	}
}

func TestHistoricalCloseOnlyFillsMissingPrices(t *testing.T) {
	a := domain.NewAccount()
	a.Lots = []domain.Lot{{AssetID: "x", Quantity: 2, Cost: "101"}}
	old := map[string]HistoricalClose{"x": {Price: "60", Date: "2026-11-06"}}
	v := valueWallet(Wallet{Account: a}, map[string]string{"x": "ABC"}, nil, time.Now(), old)
	if !v.Complete || *v.PositionValue != "120" || v.Positions[0].Quality != "historical_close" || *v.Positions[0].PriceDate != "2026-11-06" {
		t.Fatal(v)
	}
	p := "65"
	q := marketdata.Snapshot{Validation: marketdata.Validation{Verified: true, Median: &p, AsOf: time.Now()}}
	v = valueWallet(Wallet{Account: a}, nil, map[string]marketdata.Snapshot{"x": q}, time.Now(), old)
	if *v.PositionValue != "130" || v.Positions[0].Quality != "verified" {
		t.Fatal(v)
	}
}
