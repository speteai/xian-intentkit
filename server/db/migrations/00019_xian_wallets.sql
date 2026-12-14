-- +goose Up
ALTER TABLE team_wallets ADD COLUMN IF NOT EXISTS xian_wallet_address text;

-- Xian amounts are decimal strings, unlike integer EVM base units.
ALTER TABLE x402_orders ADD COLUMN IF NOT EXISTS xian_amount text;

ALTER TABLE autonomous_tasks ADD COLUMN IF NOT EXISTS xian_event jsonb;
ALTER TABLE autonomous_tasks ADD COLUMN IF NOT EXISTS xian_pending_prompt text;
ALTER TABLE autonomous_tasks ADD COLUMN IF NOT EXISTS xian_last_event_id bigint;

-- +goose Down
-- Keep the funding address alongside its encrypted key on rollback.
SELECT 1;
