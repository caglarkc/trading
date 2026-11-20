package store

import (
	"context"
	"encoding/json"
	"os"
	"testing"
	"time"

	"github.com/caglarkc/trading/internal/calendar"
	"github.com/caglarkc/trading/internal/domain"
	"github.com/caglarkc/trading/internal/jobs"
	"github.com/google/uuid"
)

func TestInitialCloseBuyIsAtomicAndIdempotent(t *testing.T) {
	if os.Getenv("TEST_OWNER_URL") == "" {
		t.Skip("isolated PostgreSQL required")
	}
	ctx := context.Background()
	s, err := Open(ctx, os.Getenv("TEST_OWNER_URL"))
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	worker := s
	if dsn := os.Getenv("TEST_WORKER_URL"); dsn != "" {
		worker, err = Open(ctx, dsn)
		if err != nil {
			t.Fatal(err)
		}
		defer worker.Close()
	}
	wid := domain.WalletID("US-ALGO-FAST")
	aid := uuid.NewSHA1(uuid.NameSpaceURL, []byte("trading:asset:AAPL"))
	jid := uuid.New()
	did := uuid.New()
	_, err = s.Pool.Exec(ctx, `INSERT INTO jobs(id,kind,job_key,wallet_id,payload,state,available_at,deadline,lease_owner,lease_until,fencing_token) VALUES($1,'wallet_decision',$2,$3,'{"initial_purchase":true,"initial_close":true}','running',now(),now()+interval '5 minutes','test',now()+interval '5 minutes',7)`, jid, jid.String(), wid)
	if err != nil {
		t.Fatal(err)
	}
	input := map[string]any{"allowed_assets": []map[string]string{{"id": aid.String(), "symbol": "AAPL"}}, "daily_indicators": map[string]any{"AAPL": map[string]any{"source": "Yahoo Finance chart", "result": map[string]any{"as_of": "2026-11-06", "raw_close": 100.0}}}}
	b, _ := json.Marshal(input)
	_, err = s.Pool.Exec(ctx, `INSERT INTO decision_runs(id,wallet_id,job_id,state,input,model,reasoning) VALUES($1,$2,$3,'ready',$4,'test','low')`, did, wid, jid, b)
	if err != nil {
		t.Fatal(err)
	}
	cal, err := calendar.Load("../../config/calendar.json")
	if err != nil {
		t.Fatal(err)
	}
	fee, err := domain.LoadFees("../../config/fees.json")
	if err != nil {
		t.Fatal(err)
	}
	asset := aid.String()
	side := "BUY"
	kind := "MARKET"
	tif := "DAY"
	budget := "1100"
	quantity := int64(10)
	a := domain.Action{Action: "SUBMIT", ClientID: "initial", AssetID: &asset, Side: &side, Quantity: &quantity, Type: &kind, TIF: &tif, Budget: &budget}
	j := jobs.Job{ID: jid, Wallet: &wid, Owner: "test", Fence: 7, Payload: json.RawMessage(`{"initial_purchase":true,"initial_close":true}`)}
	now := time.Date(2026, 11, 9, 12, 0, 0, 0, time.UTC)
	r, err := worker.InitialCloseBuy(ctx, j, wid.String(), did.String(), a, cal, fee, now)
	if err != nil {
		t.Fatal(err)
	}
	if r.Status != "filled" || r.Fill.Price != "100.05" || r.Fill.ExecutionVersion != "historical-close-simulation-v1" || r.Account.Available != "98998.49" {
		t.Fatalf("bad receipt %+v", r)
	}
	again, err := worker.InitialCloseBuy(ctx, j, wid.String(), did.String(), a, cal, fee, now)
	if err != nil || again.Fill.ID != r.Fill.ID {
		t.Fatalf("replay %+v %v", again, err)
	}
	if err = s.Reconcile(ctx, wid.String()); err != nil {
		t.Fatal(err)
	}
	quantity = 11
	if _, err = worker.InitialCloseBuy(ctx, j, wid.String(), did.String(), a, cal, fee, now); err == nil {
		t.Fatal("changed replay accepted")
	}
}
