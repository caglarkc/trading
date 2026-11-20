-- +goose Up
ALTER TABLE wallets ADD COLUMN active boolean NOT NULL DEFAULT true;
UPDATE wallets SET active=false WHERE code IN ('QQQ-FAST','QQQ-PATIENT','TQQQ-FAST','TQQQ-PATIENT','EWC-BALANCED');
UPDATE jobs SET state='cancelled', last_error='wallet_retired', finished_at=now(), fencing_token=fencing_token+1
 WHERE wallet_id IN (SELECT id FROM wallets WHERE NOT active) AND state IN ('pending','running');

-- +goose Down
-- Retirement preserves the immutable journal; never undo automatically.
SELECT 1;
