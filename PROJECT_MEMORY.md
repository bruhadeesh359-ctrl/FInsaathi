# FinSaathi — Project Memory (Read This First Every Session)
> Last updated: 2026-07-16

---

## What is FinSaathi?
A full-stack AI-powered personal finance platform for Indian retail investors. Think of it as a Bloomberg Terminal + Zerodha Kite + AI Advisor in one app.

**User:** @bruhadeesh_b480

---

## Project Location
```
C:\Users\bruha\.gemini\antigravity\scratch\finsaathi\
├── backend\         → FastAPI + Python (port 8000)
│   ├── main.py      → All API routes (932 lines)
│   ├── tools\       → LangChain tools (market, trading, matching engine, etc.)
│   ├── agents\      → LangGraph AI agents
│   ├── .env         → All secrets (Supabase, Upstox, OpenAI, Upstash Redis)
│   └── schema.sql   → Supabase DB schema
└── frontend_web\    → Next.js 16 + TypeScript (port 3000)
    └── src/app/
        ├── page.tsx          → Main app (987 lines) — all UI logic
        └── globals.css       → Design system (black/dark theme)
```

## How to Start the App
```powershell
# Terminal 1 — Backend
cd C:\Users\bruha\.gemini\antigravity\scratch\finsaathi\backend
.\venv\Scripts\Activate.ps1 ; python main.py

# Terminal 2 — Frontend
cd C:\Users\bruha\.gemini\antigravity\scratch\finsaathi\frontend_web
npm run dev
```

---

## Tech Stack
| Layer | Technology |
|---|---|
| Frontend | Next.js 16, TypeScript, TradingView Lightweight Charts |
| Backend | FastAPI, Python, LangGraph, LangChain |
| Database | Supabase (PostgreSQL) |
| Auth | Supabase Auth (JWT) |
| Cache | Upstash Redis |
| Market Data | Upstox WebSocket V3 (mock mode — no real creds yet) |
| AI | OpenAI GPT-4o via LangChain |
| Deployment | Local dev only (not deployed yet) |

---

## Current Features (Built)
- Supabase Auth (login/signup)
- AI Financial Advisor (LangGraph agent, WebSocket chat)
- AI Simulator Chat (paper trading advice)
- Paper Trading Terminal (TradingView chart widget)
- Watchlist (add/remove stocks from search)
- My Holdings page (live P&L, positions table)
- Background Order Matching Engine (matching_engine.py)
- Trade Blotter (order history)
- Market Summary bar
- Real Net Worth (via Account Aggregator mock)
- Performance tab
- News + Sentiment

---

## Known Bugs & Status (as of 2026-07-16)

### Active Bugs
1. **Holdings not updating after trades** — Matching engine sometimes gets stuck because it tries to look up RELIANCE.NS.NS (double suffix bug). Fixed in tools/matching_engine.py and tools/upstox_ws.py but needs live verification.
2. **NIFTY 50 shows Rs 1500** — Because Upstox WS mock cache did not include NIFTY. Fixed: get_live_price() now returns ~24500 for NIFTY 50 and ~80000 for SENSEX directly.
3. **Yahoo Finance rate limit** — YF returns 429 when polled too fast. Fixed: indices now bypass YF entirely via in-memory mock.
4. **AI Simulator says "trouble generating advice"** — Agent does not receive user's live portfolio in its context. NOT YET FIXED.
5. **Trade Blotter shows Rs 1500 for all orders** — Because the frontend saves the confirmPrice at order time from the live feed, which was wrong.

### Ongoing Issues
- Backend gets restarted frequently by the dev environment. Always restart both servers at session start.
- Yahoo Finance get_stock_price sometimes returns 429 — needs exponential backoff retry.

---

## Database Tables (Supabase)
| Table | Purpose |
|---|---|
| profiles | User profile (name, risk appetite) |
| portfolios | cash_balance + stocks_owned (JSONB array) |
| orders | All placed orders, status: PENDING / EXECUTED |
| trade_history | Executed trades with P&L |
| watchlists | Per-user saved stock symbols |
| alerts | Price alerts |

---

## Production Roadmap (Priority Order)
1. CRITICAL: Fix AI Simulator to inject real portfolio into agent context
2. CRITICAL: Replace sleep(1) polling in matching engine with Celery + Redis event-driven execution
3. CRITICAL: Make all trade DB updates atomic (PostgreSQL stored procedure)
4. HIGH: Add /ws/live WebSocket endpoint for real-time price push to frontend
5. HIGH: Add Row Level Security (RLS) to all Supabase tables
6. HIGH: Connect real Upstox API key for live market data
7. HIGH: Add Sentry error monitoring
8. NICE: Real AA (Finvu/Setu) integration
9. NICE: Celery background workers for alerts
10. NICE: Deploy to Render.com / Railway

---

## Design System
- Background: Pure black #000000
- Surface: #0A0A0A, #141414
- Accent: Teal #00d4aa, Blue #3b82f6
- Font: Inter (Google Fonts)
- Theme: Dark mode glassmorphism

---

## Important File Locations
- Main backend routes: backend/main.py
- Live price cache: backend/tools/upstox_ws.py → get_live_price()
- Order execution: backend/tools/matching_engine.py → execute_order()
- Portfolio fetch: backend/main.py line ~650 → /api/portfolio
- All UI + trading logic: frontend_web/src/app/page.tsx
- Design system: frontend_web/src/app/globals.css
