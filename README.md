# Trading

Trading is a virtual paper-trading research platform for studying how large language models (LLMs) make decisions from market data. A Go API and PostgreSQL ledger manage orders, fees, positions, and accounting across isolated virtual wallets, while a TypeScript observer dashboard displays wallets, orders, and simulated fills in the browser.

> **Not investment advice.** This project is for research and educational purposes only. Results below come from virtual paper-trading wallets, and past simulation outcomes do not guarantee future returns. You are solely responsible for your use of this software and your own investment decisions. Real trading involves risk of capital loss.

## Peak Virtual Pilot Returns

Between October 12 and November 19, 2026, each wallet was ranked by its highest end-of-session total portfolio value across valued sessions, measured against 100,000 USD starting capital.

| Rank | Virtual Wallet | Peak Date | Total Wallet Value | Gain vs. Initial | Total Return |
| --- | --- | --- | ---: | ---: | ---: |
| 1 | `US-PATIENT` | November 4, 2026 | 109,332.37 USD | +9,332.37 USD | **+9.33%** |
| 2 | `US-EVENT` | October 26, 2026 | 103,275.24 USD | +3,275.24 USD | **+3.28%** |
| 3 | `EWC-BALANCED` | October 21, 2026 | 102,043.55 USD | +2,043.55 USD | **+2.04%** |

End-of-session values sum ledger cash balances and mark-to-market open positions as of 16:00 US Eastern Time, using the latest verified price recorded in the final 15 minutes before close. Only sessions in which all open positions could be priced were included; 12 wallets met this criterion for at least one session. Figures represent historical peaks and include unrealized profit and loss on open positions.

## Architecture

- **Go API (`cmd/api`)**: Built with `chi`, `pgx/v5`, and `shopspring/decimal`. Exposes `/health`, scoped `/agent/*` endpoints (signed bearer claims for order actions, account, positions, orders, receipts, memory, and evidence), and read-only `/operator/*` endpoints. See [contracts/openapi.yaml](contracts/openapi.yaml).
- **Worker (`cmd/worker`)**: Collects market data from permitted public sources (`config/source-hosts.json`), runs an optional headless Chromium render service (`--render-server`), and executes background research and simulated execution jobs.
- **Model Runner (`cmd/runner`)**: Coordinates LLM sessions and exposes a scoped stdio MCP bridge (`--mcp`) over a Unix socket, supporting isolated Docker `codex` runs and `nvidia` provider execution.
- **PostgreSQL & Migrations**: Uses Goose SQL migrations (`internal/database/migrations`), `sqlc`-generated queries (`internal/database/dbgen`), and separated database roles (`trading_owner`, `trading_agent`, `trading_worker`, `trading_operator`).
- **Observer Dashboard (`web/`)**: TypeScript + Vite frontend that proxies `GET /api/observation` to the local API (or a remote API over an SSH tunnel via `TRADING_OBSERVER_SSH_TARGET`). See [web/README.md](web/README.md).

## Project Structure

```text
.
├── cmd/
│   ├── api/            # HTTP API server & DB migration/seed entrypoint
│   ├── runner/         # LLM session coordinator & stdio MCP bridge
│   └── worker/         # Market data reader & background job worker
├── config/             # Asset registry, market calendar, fees, personas, source hosts
├── contracts/          # OpenAPI spec and JSON schemas (decision, dynamic, receipt, research)
├── deploy/             # Dockerfiles, Compose files, role init script, ops scripts, systemd units
├── design/             # Observer UI concept and specification
├── internal/           # Domain, accounting store, HTTP API, indicators, marketdata, runner, research
├── research/           # Pilot research notes, acceptance records, and coverage audits
├── tools/age/          # Auxiliary Go tooling module
├── web/                # TypeScript + Vite observer dashboard
├── go.mod              # Go 1.27.1 module definition
└── sqlc.yaml           # sqlc configuration for PostgreSQL queries
```

Top-level documents [KAPSAMLI-ARASTIRMA-RAPORU.md](KAPSAMLI-ARASTIRMA-RAPORU.md) and [MVP-TEKNIK-PLAN.md](MVP-TEKNIK-PLAN.md) contain the initial Turkish-language research report and technical plan.

## Local Setup (Observation Mode)

Prerequisites:
- Go 1.27.1+
- PostgreSQL server and client CLI (`createdb`, `psql`) running on `127.0.0.1:5432` with local admin access
- Node.js 22.12+
- OpenSSL

### 1. Create the database and roles

Run from the repository root:

```sh
createdb trading_local
export POSTGRES_USER="$(id -un)" POSTGRES_DB=trading_local
export OWNER_PASSWORD="$(openssl rand -hex 24)"
export AGENT_PASSWORD="$(openssl rand -hex 24)"
export WORKER_PASSWORD="$(openssl rand -hex 24)"
export OPERATOR_PASSWORD="$(openssl rand -hex 24)"
sh deploy/init-roles.sh
```

### 2. Run migrations, seed sample wallets, and start the API

```sh
export DATABASE_OWNER_URL="postgresql://trading_owner:${OWNER_PASSWORD}@127.0.0.1:5432/trading_local?sslmode=disable"
export DATABASE_AGENT_URL="postgresql://trading_agent:${AGENT_PASSWORD}@127.0.0.1:5432/trading_local?sslmode=disable"
export DATABASE_OPERATOR_URL="postgresql://trading_operator:${OPERATOR_PASSWORD}@127.0.0.1:5432/trading_local?sslmode=disable"
export AGENT_SIGNING_SECRET="$(openssl rand -hex 32)"
export OPERATOR_TOKEN="$(openssl rand -hex 32)"
(umask 077 && mkdir -p runtime && printf 'OPERATOR_TOKEN=%s\n' "$OPERATOR_TOKEN" > runtime/observer.env)

ASSETS_FILE=config/assets.json go run ./cmd/api --migrate
CALENDAR_FILE=config/calendar.json FEES_FILE=config/fees.json \
  API_LISTEN=127.0.0.1:18880 EXECUTION_ENABLED=false go run ./cmd/api
```

### 3. Verify the API and launch the observer dashboard

In a second terminal:

```sh
curl -fsS http://127.0.0.1:18880/health

cd web
npm ci --ignore-scripts
TRADING_OPERATOR_FILE=../runtime/observer.env npm run dev
```

Open `http://127.0.0.1:5173` in your browser to inspect the seeded local wallets. The local sample database starts with an empty trade history, runs in observation mode (`EXECUTION_ENABLED=false`), and does not require a model provider account.

## Tests & Build

Run Go tests:

```sh
go test ./...
```

Type-check and build the observer dashboard:

```sh
cd web
npm run build
```
