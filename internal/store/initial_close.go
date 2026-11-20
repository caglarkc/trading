package store

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"time"

	"github.com/caglarkc/trading/internal/calendar"
	"github.com/caglarkc/trading/internal/database/dbgen"
	"github.com/caglarkc/trading/internal/domain"
	"github.com/caglarkc/trading/internal/indicators"
	"github.com/caglarkc/trading/internal/jobs"
	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/shopspring/decimal"
)

// InitialCloseBuy is restricted to a new algorithm wallet and explicitly
// authorized one-time initial job. The recorded transaction time is now;
// the previous session's quoted close is retained as price provenance.
func (s *Store) InitialCloseBuy(ctx context.Context, j jobs.Job, wallet, decision string, x domain.Action, cal calendar.Calendar, fee domain.FeeProfile, now time.Time) (domain.Receipt, error) {
	out := domain.Receipt{ActionID: x.ClientID, Status: "rejected", AsOf: now}
	if cal.Open(now) {
		return out, fmt.Errorf("historical_close_requires_closed_market")
	}
	_, todayClose, todayTrading, err := cal.Session(now)
	if err != nil {
		return out, err
	}
	if todayTrading && !now.Before(todayClose) {
		return out, fmt.Errorf("same_day_close_not_supported")
	}
	if x.Action != "SUBMIT" || x.Side == nil || *x.Side != "BUY" || x.Type == nil || *x.Type != "MARKET" || x.TIF == nil || *x.TIF != "DAY" || x.AssetID == nil || x.Quantity == nil || *x.Quantity <= 0 || *x.Quantity > 9007199254740991 || x.Budget == nil || x.OCO != nil || x.Stop != nil || x.Limit != nil || !actionID.MatchString(x.ClientID) {
		return out, fmt.Errorf("initial_close_action_invalid")
	}
	var payload struct {
		InitialClose    bool `json:"initial_close"`
		InitialPurchase bool `json:"initial_purchase"`
	}
	if json.Unmarshal(j.Payload, &payload) != nil || !payload.InitialClose || !payload.InitialPurchase || j.Wallet == nil || j.Wallet.String() != wallet {
		return out, fmt.Errorf("initial_close_not_authorized")
	}
	wid, err := uuid.Parse(wallet)
	if err != nil {
		return out, err
	}
	did, err := uuid.Parse(decision)
	if err != nil {
		return out, err
	}
	lastDate := ""
	for i := 1; i <= 10; i++ {
		d := now.In(calendar.ET).AddDate(0, 0, -i)
		_, _, day, e := cal.Session(d)
		if e != nil {
			return out, e
		}
		if day {
			lastDate = d.In(calendar.ET).Format("2006-01-02")
			break
		}
	}
	if lastDate == "" || !fee.Valid(now) {
		return out, fmt.Errorf("close_or_fee_unverified")
	}
	err = s.Scoped(ctx, wallet, func(tx pgx.Tx, q *dbgen.Queries) error {
		if err := jobs.Guard(ctx, tx, j); err != nil {
			return err
		}
		var authorized bool
		if err := tx.QueryRow(ctx, `SELECT wallet_id=$2 AND coalesce((payload->>'initial_close')::boolean,false) AND coalesce((payload->>'initial_purchase')::boolean,false) FROM jobs WHERE id=$1`, j.ID, wid).Scan(&authorized); err != nil || !authorized {
			return fmt.Errorf("initial_close_not_authorized")
		}
		row, err := q.LockWallet(ctx, wid)
		if err != nil {
			return err
		}
		if !strings.HasPrefix(row.Code, "US-ALGO-") || row.Category != "US" {
			return fmt.Errorf("wallet_not_eligible")
		}
		bodyHash := hash(marshal(x))
		existing, err := q.GetAction(ctx, dbgen.GetActionParams{WalletID: wid, DecisionID: did, ClientActionID: x.ClientID})
		if err == nil {
			if existing.BodyHash != bodyHash {
				return fmt.Errorf("idempotency_conflict")
			}
			return json.Unmarshal(existing.Receipt, &out)
		}
		if err != pgx.ErrNoRows {
			return err
		}
		var a domain.Account
		if err = json.Unmarshal(row.State, &a); err != nil {
			return err
		}
		if row.AccountVersion != 0 || a.Available != "100000" || len(a.Lots) != 0 || len(a.Orders) != 0 {
			return fmt.Errorf("wallet_not_fresh")
		}
		var saved []byte
		var state string
		if err = tx.QueryRow(ctx, "SELECT input,state FROM decision_runs WHERE wallet_id=$1 AND id=$2 AND job_id=$3", wid, did, j.ID).Scan(&saved, &state); err != nil || state != "ready" {
			return fmt.Errorf("initial_decision_not_ready")
		}
		var input struct {
			Signals     map[string]indicators.Signal `json:"daily_indicators"`
			Allowed     []map[string]string          `json:"allowed_assets"`
			EvidenceIDs []string                     `json:"evidence_ids"`
		}
		if err = json.Unmarshal(saved, &input); err != nil {
			return err
		}
		seenEvidence := map[string]bool{}
		for _, id := range input.EvidenceIDs {
			seenEvidence[id] = true
		}
		for _, id := range x.EvidenceIDs {
			if _, err := uuid.Parse(id); err != nil {
				return fmt.Errorf("invalid_evidence_id")
			}
			if !seenEvidence[id] {
				var found bool
				if err = tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM decision_evidence WHERE wallet_id=$1 AND decision_id=$2 AND evidence_id=$3)", wid, did, id).Scan(&found); err != nil {
					return err
				}
				if !found {
					return fmt.Errorf("evidence_not_seen")
				}
			}
		}
		symbol := ""
		for _, v := range input.Allowed {
			if v["id"] == *x.AssetID {
				symbol = v["symbol"]
				break
			}
		}
		var eligible bool
		if err = tx.QueryRow(ctx, `SELECT category='US' AND symbol=$2 AND NOT execution_blocked AND (fixed OR id IN (SELECT asset_id FROM dynamic_members WHERE version_id=(SELECT id FROM universe_versions ORDER BY effective_at DESC LIMIT 1)) OR id IN (SELECT asset_id FROM wallet_watchlist_members WHERE wallet_id=$3 AND active)) FROM assets WHERE id=$1`, *x.AssetID, symbol, wid).Scan(&eligible); err != nil || !eligible {
			return fmt.Errorf("asset_outside_universe_or_blocked")
		}
		sig, ok := input.Signals[symbol]
		if !ok || sig.Result == nil || sig.Result.RawClose == nil || *sig.Result.RawClose <= 0 || sig.Result.AsOf != lastDate || sig.Source != "Yahoo Finance chart" {
			return fmt.Errorf("previous_close_unavailable")
		}
		budget, err := domain.Money(*x.Budget)
		if err != nil || !budget.IsPositive() {
			return fmt.Errorf("invalid_budget")
		}
		price := decimal.NewFromFloat(*sig.Result.RawClose).Mul(decimal.NewFromInt(1).Add(decimal.RequireFromString(fee.Slippage).Div(decimal.NewFromInt(10000))))
		tick := decimal.RequireFromString(fee.Tick)
		price = price.Div(tick).Ceil().Mul(tick)
		notional := price.Mul(decimal.NewFromInt(*x.Quantity))
		commission, reg := fee.Fees(*x.Quantity, notional, "BUY")
		cost := notional.Add(commission).Add(reg)
		available, err := domain.Money(a.Available)
		if err != nil || budget.GreaterThan(available) || cost.GreaterThan(available) || cost.GreaterThan(budget) {
			return fmt.Errorf("insufficient_budget")
		}
		before := clone(a)
		orderID := uuid.NewSHA1(did, []byte(wallet+":"+x.ClientID))
		fillID := uuid.NewSHA1(orderID, []byte("historical-close-fill-v1"))
		quoteID := hash(marshal(map[string]any{"symbol": symbol, "source": sig.Source, "close_date": lastDate, "raw_close": *sig.Result.RawClose}))
		order := &domain.Order{ID: orderID.String(), AssetID: *x.AssetID, Side: "BUY", Type: "MARKET", TIF: "DAY", Quantity: *x.Quantity, Filled: *x.Quantity, Remaining: 0, Budget: x.Budget, ReservedCash: "0", State: "filled", Reason: "historical-close-simulation-v1; price date " + lastDate, CreatedAt: now, ExpiresAt: now, DailyFees: map[string]domain.DailyFee{}, Thesis: x.Thesis, EvidenceIDs: x.EvidenceIDs}
		fill := &domain.Fill{ID: fillID.String(), OrderID: orderID.String(), AssetID: *x.AssetID, Quantity: *x.Quantity, Price: price.String(), Commission: commission.String(), Regulatory: reg.String(), OccurredAt: now, QuoteID: quoteID, ValidationIDs: []string{}, FeeVersion: fee.Version, ExecutionVersion: "historical-close-simulation-v1"}
		a.Available = available.Sub(cost).String()
		fees, _ := domain.Money(a.Fees)
		a.Fees = fees.Add(commission).Add(reg).String()
		a.Orders[order.ID] = order
		a.Lots = append(a.Lots, domain.Lot{ID: uuid.NewString(), AssetID: *x.AssetID, FillID: fill.ID, Quantity: *x.Quantity, Cost: cost.String(), AcquiredAt: now})
		if _, err = tx.Exec(ctx, "INSERT INTO orders(id,wallet_id,asset_id,state,body,created_at,updated_at) VALUES($1,$2,$3,$4,$5,$6,$6)", orderID, wid, *x.AssetID, order.State, marshal(order), now); err != nil {
			return err
		}
		if _, err = tx.Exec(ctx, "INSERT INTO fills(id,wallet_id,order_id,body,occurred_at) VALUES($1,$2,$3,$4,$5)", fillID, wid, orderID, marshal(fill), now); err != nil {
			return err
		}
		if _, err = tx.Exec(ctx, "INSERT INTO execution_quotes(id,asset_id,body,observed_at) VALUES($1,$2,$3,$4) ON CONFLICT(id) DO NOTHING", quoteID, *x.AssetID, marshal(map[string]any{"source": sig.Source, "symbol": symbol, "price_date": lastDate, "raw_close": *sig.Result.RawClose, "mode": "historical-close-simulation-v1", "note": "single source; not a verified exchange closing auction"}), now); err != nil {
			return err
		}
		if err = persist(ctx, tx, q, wid, before, a, "historical_close_initial_buy", did.String()+":"+x.ClientID, now); err != nil {
			return err
		}
		out.Status = "filled"
		out.Order = order
		out.Fill = fill
		out.Account = &a
		if _, err = tx.Exec(ctx, "INSERT INTO decision_actions(wallet_id,decision_id,client_action_id,body_hash,receipt) VALUES($1,$2,$3,$4,$5)", wid, did, x.ClientID, bodyHash, marshal(out)); err != nil {
			return err
		}
		_, err = tx.Exec(ctx, "INSERT INTO receipts(wallet_id,decision_id,body) VALUES($1,$2,$3)", wid, did, marshal(out))
		return err
	})
	return out, err
}
