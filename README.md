# 🟢 Apex FX Bot — Autonomous Forex Signal Engine

> Institutional-grade, ICT/SMC-driven, multi-timeframe forex signal bot
> built to run **24/7 on an Ubuntu VPS**. Sends elite-only setups to Telegram,
> filters around macro news, manages trades to breakeven, and journals
> everything to PostgreSQL.

---

## 1. Project Overview

- **Name**: Apex FX Bot (`apex_fx_bot`)
- **Goal**: Continuously monitor forex/metals/indices, detect high-probability
  ICT + SMC + volume-profile setups, and publish only A+ signals to Telegram.
- **Architecture**: modular, asyncio-based, Docker-deployable.
- **Target**: Ubuntu 22.04+ VPS, Python 3.12+.

### Highlight features

| Domain | Implementation |
|---|---|
| Live data | WebSocket/REST with auto-reconnect (Twelve Data / OANDA / Mock) |
| Multi-TF | 4H bias → 1H direction → 15M setup → 5M trigger |
| ICT/SMC | BOS, CHoCH, MSS, OB, mitigation, breakers, FVG, liquidity sweeps, equal H/L, premium/discount, OTE, inducement, kill zones |
| Indicators | EMA 20/50/200, RSI, MACD, ATR, ADX, Bollinger, Stoch RSI, VWAP, anchored VWAP, OBV |
| Volume profile | POC, VAH, VAL, HVN, LVN, naked POC, delta, volume imbalance |
| Economic calendar | Finnhub / Trading Economics with 60-min news pause filter |
| Risk | Fixed `MAX_RISK_USD` (default $250), RR ≥ 1:2, exposure caps |
| Trade mgmt | Limit fill, breakeven at 1R, SL/TP tracking, auto-expire stale orders |
| Telegram | Signal cards, trade updates, morning macro brief, `/status` `/pause` `/resume` commands |
| Backtesting | Historical replay of the same pipeline, returns WR / expectancy / R / drawdown |
| Persistence | PostgreSQL (signals, candles, news, snapshots, errors, daily performance) |
| Reliability | Auto-reconnect, exponential-backoff retries, watchdog, FastAPI health checks, systemd auto-restart |

---

## 2. Architecture

```
┌────────────────────────────────────────────────────────────────────────┐
│                          Orchestrator (asyncio)                        │
│                                                                        │
│   ┌──────────────┐    ┌──────────────────┐    ┌──────────────────┐    │
│   │  DataFeed    │───▶│   SignalEngine    │───▶│  TradeManager    │   │
│   │  (WS+REST)   │    │  (SMC + ICT +     │    │  (BE / TP / SL)  │   │
│   │  reconnect   │    │   Indicators +    │    │                  │   │
│   │  rolling     │    │   VolumeProfile + │    └──────────────────┘   │
│   │  OHLCV cache │    │   Confluence +    │             │              │
│   └──────────────┘    │   Risk + News)    │             ▼              │
│         │             └──────────────────┘    ┌──────────────────┐    │
│         │                       │             │   Telegram Bot    │    │
│         │                       ▼             │   (signals /      │    │
│         │             ┌──────────────────┐    │    recap /        │    │
│         │             │   PostgreSQL      │   │    commands)      │    │
│         │             │  (signals/news/   │   └──────────────────┘    │
│         │             │   candles/perf)   │                            │
│         │             └──────────────────┘                            │
│         │                                                              │
│         ▼            ┌──────────────────┐    ┌──────────────────┐    │
│   ┌──────────────┐   │    Scheduler      │   │   Watchdog        │   │
│   │ News Engine  │   │  (calendar 30m,   │   │  (health probe,   │   │
│   │ (Finnhub /   │   │   morning recap,  │   │   auto-recover,   │   │
│   │  TradingEco) │   │   daily perf)     │   │   admin alerts)   │   │
│   └──────────────┘   └──────────────────┘    └──────────────────┘    │
│                                                                        │
│                  FastAPI (port 8080: /health /signals /...)            │
└────────────────────────────────────────────────────────────────────────┘
```

### Module map

```
apex_fx_bot/
├── core/              # orchestrator, watchdog, scheduler
├── data_feed/         # provider interface + Twelve Data / OANDA / Mock + manager
├── analysis/          # (reserved for higher-order analytics)
├── indicators/        # pure pandas/numpy technicals
├── orderflow/         # (reserved)
├── smc/               # structure, OB, FVG, liquidity, engine
├── ict/               # OTE, kill zones
├── volume_profile/    # POC/VAH/VAL/HVN/LVN, delta, imbalance
├── news_engine/       # calendar fetchers, filter, morning recap
├── risk_management/   # sizing, exposure
├── signal_engine/     # confluence, engine, trade_manager
├── telegram_bot/      # formatter, bot
├── database/          # models, session, repository
├── backtesting/       # engine
├── api/               # FastAPI app
├── config/            # settings
└── utils/             # logging, time, symbols, retry
```

---

## 3. Quick Start

### 3.1 Local sandbox / single-shot backtest (no infra needed)

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Backtest on synthetic data - no API keys needed
MARKET_DATA_PROVIDER=mock NEWS_PROVIDER=mock \
DATABASE_URL=sqlite+aiosqlite:///:memory: \
python -m apex_fx_bot --backtest EURUSD --bars 3000
```

### 3.2 Run the live bot via Docker (recommended)

```bash
cp .env.example .env          # fill TELEGRAM + provider keys + POSTGRES_PASSWORD
docker compose up -d --build
docker compose logs -f apex-bot
```

Services:
- `apex-bot` (the engine + FastAPI on port 8080)
- `postgres` (port 5432, internal)
- `redis` (port 6379, internal)

Healthcheck: `curl http://localhost:8080/health`

### 3.3 Native VPS install (systemd)

```bash
sudo cp -r ./ /tmp/apex-fx-bot
sudo bash /tmp/apex-fx-bot/deploy/install_vps.sh
sudo -u apex nano /opt/apex-fx-bot/.env   # fill secrets
sudo systemctl start apex-fx-bot
sudo systemctl status apex-fx-bot
sudo journalctl -u apex-fx-bot -f
```

---

## 4. Configuration (`.env`)

All settings are in `.env.example`. Key ones:

| Var | Default | Notes |
|---|---|---|
| `MARKET_DATA_PROVIDER` | `twelvedata` | `twelvedata` / `oanda` / `mock` |
| `TWELVEDATA_API_KEY` | – | free tier ok for FX majors |
| `OANDA_API_KEY` / `OANDA_ACCOUNT_ID` | – | for OANDA REST + pricing stream |
| `NEWS_PROVIDER` | `finnhub` | `finnhub` / `tradingeconomics` / `mock` |
| `SYMBOLS` | EURUSD,GBPUSD,USDJPY,GBPJPY,EURJPY,XAUUSD,US30,NAS100 | CSV |
| `TIMEFRAMES` | 4H,1H,15M,5M | CSV |
| `MAX_RISK_USD` | `250` | per-trade hard cap |
| `MIN_RR_RATIO` | `2.0` | rejects trades below |
| `MIN_CONFIDENCE` | `75` | 0–100 confluence score gate |
| `SESSIONS_ALLOWED` | LONDON,NEW_YORK,LONDON_NY_OVERLAP | CSV |
| `NEWS_PAUSE_MINUTES_BEFORE` | `60` | hard block window |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | – | from @BotFather |
| `TELEGRAM_ADMIN_CHAT_ID` | – | ops alerts go here only |
| `API_KEY` | – | Bearer token for admin endpoints |

---

## 5. Signal logic

A signal is emitted only if **all** the following hold:

1. **HTF (4H) trend** is BULL or BEAR (no RANGE).
2. **1H trend** matches 4H.
3. **15M provides a setup**: unmitigated OB, FVG, or recent liquidity sweep
   in the direction of HTF bias.
4. **Price is in OTE (62-79% retracement)** of the most recent 1H impulsive leg
   OR price is at premium (for shorts) / discount (for longs).
5. **Active session** is in `SESSIONS_ALLOWED`.
6. **No HIGH-impact news** in the symbol's currency within ±60 min (default).
7. **Cumulative confluence score ≥ MIN_CONFIDENCE** (default 75).
8. **Position size has RR ≥ MIN_RR_RATIO** and risk ≤ `MAX_RISK_USD`.

### Confluence weights (excerpt)

| Confluence | Weight |
|---|---|
| 4H bias | +15 |
| 1H alignment | +10 |
| Liquidity sweep (15M) | +18 |
| Unmitigated order block (15M) | +15 |
| FVG (15M) | +10 |
| OTE 62–79% (1H) | +12 |
| Premium/Discount alignment | +10 |
| Kill zone / session | +0…+25 |
| EMA stack (5M) | +6 |
| MACD momentum (15M) | +4 |
| RSI in healthy band (5M) | +4 |
| ADX > 20 (15M) | +4 |
| Volume delta agrees | +4 |
| Value Area context | +5 |
| Volatility HIGH | **-5** |

Score is clipped to `[0, 100]`. The engine adds a **30-minute cooldown per
symbol** after each emission to prevent over-trading.

---

## 6. Telegram

Add the bot to a private channel/group, paste `TELEGRAM_CHAT_ID` in `.env`.
Optional `TELEGRAM_ADMIN_CHAT_ID` receives ops-only alerts.

Commands (in the chat):
- `/start` — handshake
- `/status` — engine state + counters
- `/recap` — on-demand macro brief
- `/active` — list active/pending signals
- `/pause` — admin only, stops scanning (data feed keeps running)
- `/resume` — admin only

Signal card example:

```
🟢 APEX FX SIGNAL  📈
━━━━━━━━━━━━━━━━━━━
Pair:        EURUSD
Direction:   BUY LIMIT
Entry:       1.08450
Stop Loss:   1.08200
Take Profit: 1.08950
━━━━━━━━━━━━━━━━━━━
Lot Size:    0.83
Risk:        $207.50
RR:          1:2.00
Confidence:  84/100
Session:     LONDON_NY_OVERLAP
━━━━━━━━━━━━━━━━━━━
📋 Reasoning
• 4H Bias (+15): HTF trend = BULL
• 1H Alignment (+10): 1H trend = BULL
• Liquidity Sweep (+18): SSL_SWEEP at 1.08120
• Unmitigated Order Block (15M) (+15): BULL OB [1.08300 - 1.08500]
• OTE 62-79% (1H) (+12): BULL OTE
• Kill Zone / Session (+20): Current session is high-probability
...
```

---

## 7. FastAPI endpoints (port 8080)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/` | – | service banner |
| GET | `/health` | – | feed + engine health (200/503) |
| GET | `/signals/active` | API key | active signals JSON |
| POST | `/engine/pause` | API key | pause signal emission |
| POST | `/engine/resume` | API key | resume |
| GET | `/news/today` | API key | today's calendar |
| GET | `/docs` | – | OpenAPI |

Set `API_KEY` in `.env` and send `Authorization: Bearer <key>`.

---

## 8. Data model

| Table | Purpose |
|---|---|
| `signals` | every emitted signal + lifecycle (PENDING/ACTIVE/HIT_TP/HIT_SL/BREAKEVEN/CANCELLED/EXPIRED) |
| `candles` | optional persisted OHLCV |
| `news_events` | upserted economic calendar |
| `market_snapshots` | JSON snapshot at emission for audit/replay |
| `error_logs` | persisted exceptions for forensic analysis |
| `bot_state` | runtime KV (paused flag, etc.) |
| `performance_metrics` | daily WR / R / PnL roll-up |

Alembic is provided (`alembic upgrade head`) but `create_all` runs at startup
as a safety net.

---

## 9. Backtesting

```bash
python -m apex_fx_bot --backtest XAUUSD --bars 8000
```

Output:

```
=== BACKTEST RESULT ===
Symbol:         XAUUSD
Trades:         34
Wins:           19
Losses:         13
Breakevens:     2
Win rate:       55.88%
Total R:        +12.40
Expectancy:     +0.365 R/trade
Max drawdown:  -4.20 R
```

Backtest uses the *same* `build_confluence + enrich_with_indicators + calc_position`
pipeline as production, so results are representative of live logic.

---

## 10. Operations

### Logs
- `logs/apex_fx_bot.log` (daily rotation, 14 days)
- `logs/errors.log` (10 MB rotation, WARNING+)
- Console: colored
- `journalctl -u apex-fx-bot -f` (systemd)
- `docker compose logs -f apex-bot` (Docker)

### Watchdog behaviour
- Polls every 30 s
- If any symbol's last update is older than 90 s → triggers `feed.refresh_all_history()`
- After 3 consecutive failures → Telegram admin alert
- On recovery → Telegram "recovered" alert

### Reconnection strategy
- All HTTP calls use `@async_retry` with exponential backoff + jitter
- WebSocket consumers re-open the socket on any exception with backoff up to 60 s
- DB engine uses `pool_pre_ping=True` and `pool_recycle=1800`

### Restart policy
- `docker-compose`: `restart: unless-stopped`
- `systemd`: `Restart=always`, `RestartSec=10`

---

## 11. Roadmap / Not yet implemented

- [ ] **L2 / true tick volume** ingestion (when broker supports DOM)
- [ ] **Reinforcement-learning post-filter** trained on `market_snapshots`
- [ ] **Multi-broker routing** (auto-trade execution)
- [ ] **Web dashboard** (Grafana via the FastAPI endpoints)
- [ ] **Discord** parallel channel
- [ ] **Per-session statistics dashboards** in Telegram weekly digest
- [ ] **Symbol-specific confidence calibration** from historical perf

---

## 12. Security

- All secrets via env vars (`.env` excluded from git)
- FastAPI admin endpoints behind `API_KEY` bearer token
- Telegram admin commands restricted to `TELEGRAM_ADMIN_CHAT_ID`
- Container runs as non-root user `apex` (UID 10001)
- systemd unit hardened: `NoNewPrivileges`, `ProtectSystem=full`, `ProtectHome`, `PrivateTmp`
- Postgres credentials never logged

---

## 13. Disclaimer

> This is **trading-decision support software**, not financial advice. The bot
> emits signals; you (or your broker integration) execute trades and bear
> responsibility for all outcomes. Backtests are not predictive of live
> performance.

---

## 14. Status

- **Platform**: Docker / systemd on Ubuntu VPS
- **Status**: ✅ Code complete, deploy-ready
- **Tech Stack**: Python 3.12 · asyncio · FastAPI · SQLAlchemy 2.0 · PostgreSQL · APScheduler · python-telegram-bot · pandas/numpy
- **Last Updated**: 2026-05-19
