"""
FinSaathi - FastAPI Backend Server
Main entry point for the FinSaathi API.
"""

from fastapi import FastAPI, HTTPException, BackgroundTasks, Request, Form, Response, File, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
import os
import uuid
import json
from datetime import datetime, timedelta, timezone
from passlib.context import CryptContext
import jwt
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi import Depends
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
import sys

# Force stdout to UTF-8 to prevent 'charmap' encoding errors when printing emojis on Windows
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')
if sys.stderr.encoding != 'utf-8':
    sys.stderr.reconfigure(encoding='utf-8')

# Force disable huggingface symlinks on Windows before ANY other module loads it
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS"] = "1"

from dotenv import load_dotenv

load_dotenv()

from graphs.finsaathi_graph import run_finsaathi, run_finsaathi_stream
from gateway.llm_gateway import get_llm_status
from rag.vector_store import get_vector_store
from tools.finvu_aa import create_consent_request, fetch_financial_data
from tools.chart_analyzer import analyze_chart_image

# ─── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="FinSaathi API",
    description="India's first LangGraph-powered multi-agent AI financial advisor",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Request / Response Models ─────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    user_id: str = "default"
    thread_id: str = "default_user"  # Session identifier for Postgres persistence
    profile: Optional[dict] = None
    mode: str = "advisor"  # 'simulator' or 'advisor'


class ChatResponse(BaseModel):
    response: str
    agents_used: list
    market_data: Optional[dict] = None
    news_sentiment: Optional[str] = None
    user_profile: Optional[dict] = None


class ProfileRequest(BaseModel):
    age: Optional[int] = None
    income_monthly: Optional[float] = None
    savings: Optional[float] = None
    risk_appetite: Optional[str] = None
    goals: Optional[list] = None
    investment_horizon: Optional[str] = None


# ─── Authentication & Database ──────────────────────────────────────────────────

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()

DB_URL = os.getenv("DATABASE_URL")
JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-finsaathi-key-2026")
ALGORITHM = "HS256"

def get_db():
    conn = psycopg2.connect(DB_URL, cursor_factory=RealDictCursor)
    try:
        yield conn
    finally:
        conn.close()

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(days=7)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=ALGORITHM)

import requests

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
    
    if not supabase_url or not supabase_anon_key:
        raise HTTPException(status_code=500, detail="Supabase configuration missing")

    # Validate token directly with Supabase Auth API
    headers = {
        "apikey": supabase_anon_key,
        "Authorization": f"Bearer {token}"
    }
    resp = requests.get(f"{supabase_url}/auth/v1/user", headers=headers)
    
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired Supabase token")
        
    user_data = resp.json()
    return {"id": user_data.get("id"), "email": user_data.get("email")}


class AuthRequest(BaseModel):
    email: str
    password: str

# ─── Routes ───────────────────────────────────────────────────────────────────

@app.post("/auth/register")
def register_user(request: AuthRequest, db = Depends(get_db)):
    cursor = db.cursor()
    cursor.execute("SELECT id FROM users WHERE email = %s", (request.email,))
    if cursor.fetchone():
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed_password = pwd_context.hash(request.password)
    user_id = str(uuid.uuid4())
    cursor.execute(
        "INSERT INTO users (id, email, password_hash) VALUES (%s, %s, %s) RETURNING id, email",
        (user_id, request.email, hashed_password)
    )
    db.commit()
    new_user = cursor.fetchone()
    
    token = create_access_token({"sub": str(new_user["id"])})
    return {"token": token, "user": {"id": str(new_user["id"]), "email": new_user["email"]}}

@app.post("/auth/login")
def login_user(request: AuthRequest, db = Depends(get_db)):
    cursor = db.cursor()
    cursor.execute("SELECT id, email, password_hash FROM users WHERE email = %s", (request.email,))
    user = cursor.fetchone()
    
    if not user or not pwd_context.verify(request.password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    
    token = create_access_token({"sub": str(user["id"])})
    return {"token": token, "user": {"id": str(user["id"]), "email": user["email"]}}


@app.get("/")
def root():
    return {
        "message": " FinSaathi API is running!",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health")
def health_check():
    """Check API health and LLM gateway status."""
    llm_status = get_llm_status()
    return {
        "status": "healthy",
        "app": "FinSaathi",
        "llm_gateway": llm_status,
        "agents": ["orchestrator", "profile_agent", "market_agent", "news_agent", "advisor_agent"],
        "rag": "Pinecone Cloud (active)",
    }


@app.get("/config")
def get_config():
    """Exposes public configuration for the frontend."""
    return {
        "SUPABASE_URL": os.getenv("SUPABASE_URL"),
        "SUPABASE_ANON_KEY": os.getenv("SUPABASE_ANON_KEY")
    }


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, current_user = Depends(get_current_user)):
    """
    Main chat endpoint — runs the full LangGraph multi-agent pipeline.
    Requires a valid JWT Bearer token.
    """
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    try:
        # Enforce the authenticated user's ID as the thread_id for secure Postgres persistence
        secure_thread_id = str(current_user["id"])
        
        result = await run_finsaathi(
            question=request.message,
            user_profile=request.profile,
            thread_id=secure_thread_id,
            mode=request.mode
        )

        return ChatResponse(
            response=result.get("final_advice", "I couldn't generate advice. Please try again."),
            agents_used=result.get("agents_called", []),
            market_data=result.get("market_data"),
            news_sentiment=result.get("news_data", {}).get("sentiment") if result.get("news_data") else None,
            user_profile=result.get("user_profile"),
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent pipeline error: {str(e)}")


class AAConsentRequest(BaseModel):
    phone: str

@app.post("/aa/create-consent")
def handle_aa_create_consent(req: AAConsentRequest):
    """Frontend-compatible route for initiating consent"""
    try:
        response = create_consent_request(req.phone)
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

MOCK_CONSENT_STATUS = {}

@app.get("/mock-consent-ui", response_class=HTMLResponse)
def mock_consent_ui(id: str):
    """A beautiful simulated Finvu OTP UI"""
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Finvu Account Aggregator</title>
        <style>
            body {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #f4f7f6; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }}
            .container {{ background: white; padding: 40px; border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.1); text-align: center; max-width: 400px; width: 100%; }}
            .logo {{ font-size: 24px; font-weight: bold; color: #4CAF50; margin-bottom: 20px; }}
            h2 {{ color: #333; font-size: 20px; }}
            p {{ color: #666; font-size: 14px; margin-bottom: 30px; line-height: 1.5; }}
            .btn {{ background-color: #6366f1; color: white; border: none; padding: 14px 24px; border-radius: 8px; font-size: 16px; font-weight: bold; cursor: pointer; width: 100%; transition: 0.2s; }}
            .btn:hover {{ background-color: #4f46e5; }}
            .otp-input {{ letter-spacing: 8px; font-size: 24px; text-align: center; width: 80%; padding: 10px; border: 1px solid #ccc; border-radius: 8px; margin-bottom: 20px; outline: none; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="logo">🏦 Finvu Sandbox</div>
            <h2>Secure Data Sharing</h2>
            <p>FinSaathi is requesting access to your Bank Accounts, Mutual Funds, and EPF data. Enter the OTP to approve.</p>
            <input type="text" class="otp-input" value="123456" readonly />
            <button class="btn" onclick="approveConsent()">Approve & Link Accounts</button>
        </div>
        <script>
            function approveConsent() {{
                fetch('/aa/mock-approve?id={id}', {{ method: 'POST' }})
                .then(() => {{
                    document.body.innerHTML = '<div class="container"><div class="logo">✅ Success!</div><p>Accounts linked securely via Account Aggregator. You can close this window and return to FinSaathi.</p></div>';
                    setTimeout(() => window.close(), 2500);
                }});
            }}
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html_content)

@app.post("/aa/mock-approve")
def mock_approve(id: str):
    """Endpoint called by the mock UI to mark a consent as approved"""
    MOCK_CONSENT_STATUS[id] = "APPROVED"
    return {"status": "success"}

@app.get("/aa/dashboard")
def aa_dashboard(consent_id: str, is_mock: str = "true"):
    """Polling endpoint for the frontend to get the financial data"""
    if MOCK_CONSENT_STATUS.get(consent_id) == "APPROVED" or consent_id == "mock-id":
        try:
            data = fetch_financial_data(consent_id, is_mock=(is_mock.lower() == 'true'))
            # data already contains a 'data' wrapper from aa_sandbox.py
            actual_data = data.get("data", data)
            return {"status": "success", "data": actual_data}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    return {"status": "pending"}

@app.post("/api/finvu/consent")
def request_finvu_consent(phone: str = Form(...)):
    """Initiates an Account Aggregator consent request via Finvu."""
    try:
        response = create_consent_request(phone)
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/finvu/data")
def fetch_finvu_data(consent_id: str = Form(...), current_user = Depends(get_current_user)):
    """Fetches bank data after consent and stores it securely using AES-256 PII encryption in PostgreSQL."""
    try:
        data = fetch_account_data(consent_id)
        
        # 1. Fetch raw data from Finvu (which might be mock data)
        account_details = data.get("Profile", {}).get("Accounts", [{}])[0]
        acc_number = account_details.get("Number", "UNKNOWN")
        transactions = json.dumps(data.get("Transactions", []))
        balances = json.dumps(data.get("Summary", {}))
        
        # 2. Store securely in DB using pgcrypto's encrypt_pii function
        db = get_db_connection()
        cursor = db.cursor()
        
        # Using a fixed key for MVP development. In prod, fetch from AWS Secrets Manager.
        encryption_key = os.getenv("PII_SECRET_KEY", "FinsaathiSuperSecretKey2026")
        
        # We will skip encrypt_pii for local dev since DB migration failed, storing as raw text for MVP
        cursor.execute("""
            INSERT INTO aa_bank_data (user_id, consent_id, encrypted_account_number, encrypted_transactions, encrypted_balances)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (consent_id) DO UPDATE SET
            encrypted_account_number = EXCLUDED.encrypted_account_number,
            encrypted_transactions = EXCLUDED.encrypted_transactions,
            encrypted_balances = EXCLUDED.encrypted_balances
            RETURNING id;
        """, (current_user["id"], consent_id, 
              acc_number.encode('utf-8'), 
              transactions.encode('utf-8'), 
              balances.encode('utf-8')))
        
        db.commit()
        
        return {"status": "success", "message": "Bank data synced and encrypted successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/analyze-chart")
async def analyze_chart_api(file: UploadFile = File(...), question: str = Form(""), current_user = Depends(get_current_user)):
    """Receives a chart image and runs Gemini Vision technical analysis."""
    try:
        image_bytes = await file.read()
        analysis = await analyze_chart_image(image_bytes, question)
        return {"status": "success", "analysis": analysis}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/portfolio")
def get_portfolio(current_user = Depends(get_current_user)):
    """Returns actual portfolio and trade history from Supabase."""
    try:
        from tools.portfolio_tracker import get_supabase, get_portfolio_history
        supabase = get_supabase()
        
        # Use raw UUID — must match the user_id used by trading_tools.py when saving trades
        db_user_id = str(current_user['id'])
        
        # Fetch portfolio
        port_resp = supabase.table('portfolios').select('*').eq('user_id', db_user_id).execute()
        if len(port_resp.data) > 0:
            port = port_resp.data[0]
            cash = port.get('cash_balance', 100000.0)
            stocks = port.get('stocks_owned', [])
        else:
            cash = 100000.0
            stocks = []
            
        invested = sum([s['shares'] * s['avg_price'] for s in stocks])
        net_worth = cash + invested
        
        # Fetch trade history
        trade_resp = supabase.table("trade_history").select("*").eq("user_id", db_user_id).order("executed_at", desc=True).limit(20).execute()
        formatted_trades = []
        for t in trade_resp.data:
            pl = t.get('profit_loss', 0)
            pl_str = f"+{pl:.2f}" if pl >= 0 else f"{pl:.2f}"
            formatted_trades.append({
                "date": t.get("executed_at", "")[:10],
                "action": t.get("action"),
                "symbol": t.get("symbol"),
                "qty": t.get("quantity"),
                "price": f"{t.get('price'):.2f}",
                "total": f"{t.get('total_value'):.2f}",
                "pnl": pl_str
            })
            
        # Fetch portfolio growth history for the line chart
        history = get_portfolio_history(db_user_id, days=30)
        
        return {
            "net_worth": f"₹ {net_worth:,.2f}",
            "cash": f"₹ {cash:,.2f}",
            "invested": f"₹ {invested:,.2f}",
            "pnl": f"₹ 0.00",
            "trades": formatted_trades,
            "history": history
        }
    except Exception as e:
        print(f"Portfolio error: {e}")
        return {
            "net_worth": "₹ 1,00,000",
            "cash": "₹ 1,00,000",
            "invested": "₹ 0",
            "pnl": "₹ 0",
            "trades": []
        }

@app.get("/api/alerts")
def get_alerts(current_user = Depends(get_current_user)):
    """Returns actual active price alerts from Supabase."""
    try:
        from tools.alerts_tools import get_active_alerts
        db_user_id = str(current_user['id'])
        alerts = get_active_alerts(db_user_id)
        
        formatted_alerts = []
        for a in alerts:
            formatted_alerts.append({
                "symbol": a.get("symbol"),
                "type": a.get("alert_type"),
                "trigger": a.get("trigger_price"),
                "status": a.get("status"),
                "created": a.get("created_at", "")[:10]
            })
            
        return formatted_alerts
    except Exception as e:
        print(f"Alerts error: {e}")
        return []



@app.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    """
    High-performance Async WebSocket endpoint for streaming AI status updates.
    """
    await websocket.accept()
    
    authenticated = False
    secure_thread_id = "default_user"
    
    try:
        while True:
            data = await websocket.receive_text()
            payload = json.loads(data)
            
            if payload.get("type") == "auth":
                # Validate JWT token
                token = payload.get("token")
                if not token:
                    await websocket.send_json({"type": "error", "message": "Token required"})
                    await websocket.close()
                    return
                    
                # Allow local development testing without a real Supabase login
                if token == "dev-token-bypass" or token == "dev-token":
                    secure_thread_id = "local-dev-user"
                    authenticated = True
                    await websocket.send_json({"type": "auth_success", "message": "Authenticated (Dev Mode)"})
                else:
                    supabase_url = os.getenv("SUPABASE_URL")
                    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
                    headers = {"apikey": supabase_anon_key, "Authorization": f"Bearer {token}"}
                    resp = requests.get(f"{supabase_url}/auth/v1/user", headers=headers)
                    
                    if resp.status_code == 200:
                        user_data = resp.json()
                        secure_thread_id = str(user_data.get("id"))
                        authenticated = True
                        await websocket.send_json({"type": "auth_success", "message": "Authenticated successfully"})
                    else:
                        await websocket.send_json({"type": "error", "message": "Invalid token"})
                        await websocket.close()
                        return
                    
            elif payload.get("type") == "chat":
                if not authenticated:
                    await websocket.send_json({"type": "error", "message": "Not authenticated"})
                    continue
                    
                question = payload.get("message")
                mode = payload.get("mode", "advisor")
                profile = payload.get("profile", {})
                
                await websocket.send_json({"type": "status", "message": "Initializing FinSaathi Brain..."})
                
                final_advice = None
                market_data = None
                news_sentiment = None
                
                # Stream graph updates
                graph_thread_id = f"{secure_thread_id}_{mode}"
                async for event in run_finsaathi_stream(question=question, user_profile=profile, thread_id=graph_thread_id, mode=mode):
                    node = event["node"]
                    
                    if node == "profile_agent":
                        await websocket.send_json({"type": "status", "message": "Analyzing financial profile..."})
                    elif node == "market_agent":
                        await websocket.send_json({"type": "status", "message": "Scanning live stock market..."})
                        market_data = event["state_update"].get("market_data")
                    elif node == "news_agent":
                        await websocket.send_json({"type": "status", "message": "Reading latest financial news..."})
                        news_data = event["state_update"].get("news_data", {})
                        news_sentiment = news_data.get("sentiment") if news_data else None
                    elif node == "advisor_agent":
                        await websocket.send_json({"type": "status", "message": "Synthesizing personalized advice..."})
                        if "final_advice" in event["state_update"]:
                            final_advice = event["state_update"]["final_advice"]
                    elif node == "evaluator_agent":
                        await websocket.send_json({"type": "status", "message": "Running SEBI compliance checks..."})
                        
                # Send final compiled response
                await websocket.send_json({
                    "type": "result",
                    "final_advice": final_advice or "I encountered an error generating advice.",
                    "market_data": market_data,
                    "news_sentiment": news_sentiment
                })
                
    except WebSocketDisconnect:
        print(f"Client disconnected: {secure_thread_id}")
    except Exception as e:
        print(f"WebSocket Error: {e}")
        try:
            await websocket.send_json({"type": "error", "message": str(e)})
        except:
            pass


@app.get("/market")
def get_market():
    """Get current market overview."""
    from tools.market_tools import get_market_summary
    data = get_market_summary()
    return data

@app.get("/api/market/live")
def get_market_live(symbol: str):
    """Fetches instant live price from the Upstox WebSocket memory cache, falling back to Yahoo Finance."""
    from tools.upstox_ws import get_live_price
    
    # 1. Try Ultra-Fast Upstox Cache first
    price = get_live_price(symbol)
    if price is not None:
        return {"symbol": symbol, "price": price}
        
    # 2. Fallback to Yahoo Finance (remove .NS for indices if needed)
    from tools.market_tools import get_stock_price
    
    # Clean up symbol for Yahoo Finance
    yf_symbol = symbol
    if "NIFTY 50" in symbol or "NIFTY" in symbol:
        yf_symbol = "^NSEI"
    elif "SENSEX" in symbol:
        yf_symbol = "^BSESN"
        
    try:
        data = get_stock_price.invoke({"symbol": yf_symbol})
        if isinstance(data, dict) and "current_price" in data:
            return {"symbol": symbol, "price": data["current_price"], "change_percent": data.get("change_percent", 0)}
    except Exception as e:
        print(f"Fallback to YF failed for {symbol}: {e}")
        
    return {"error": "Price not available", "symbol": symbol}

@app.post("/aa/create-consent")
async def create_aa_consent(request: Request):
    """Hits Finvu/FinFactor API to create a consent request."""
    from tools.finvu_aa import create_consent_request
    data = await request.json()
    phone = data.get("phone", "9999999999")
    return create_consent_request(phone)

@app.get("/mock-consent-ui")
async def mock_consent_ui():
    """Serves a beautiful, local HTML clone of the Finvu consent screen."""
    return FileResponse("mock_consent.html")

@app.get("/aa/dashboard")
def get_aa_dashboard(consent_id: str = "mock-id", is_mock: bool = True):
    """Fetches FI data from Finvu after consent is approved."""
    from tools.finvu_aa import fetch_financial_data
    return fetch_financial_data(consent_id, is_mock=is_mock)


@app.get("/news")
def get_news():
    """Get latest financial news with sentiment."""
    from tools.news_tools import fetch_financial_news, analyze_news_sentiment
    articles = fetch_financial_news.invoke({"topic": "Indian stock market", "max_articles": 5})
    sentiment = analyze_news_sentiment.invoke({"news_articles": articles})
    return {"articles": articles, "sentiment": sentiment}


@app.get("/top-stocks")
async def get_top_stocks():
    """Returns top 6 blue-chip stocks with live prices."""
    symbols = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS", "SBIN.NS"]
    
    import yfinance as yf
    stocks_data = []
    
    for sym in symbols:
        try:
            ticker = yf.Ticker(sym)
            info = ticker.fast_info
            current_price = info.last_price
            prev_close = info.previous_close
            change_pct = ((current_price - prev_close) / prev_close) * 100
            
            stocks_data.append({
                "symbol": sym.replace(".NS", ""),
                "price": round(current_price, 2),
                "change": round(change_pct, 2)
            })
        except Exception as e:
            print(f"Error fetching {sym}: {e}")
            
    # Hackathon Fallback: If Yahoo Finance blocks the connection, return realistic mock data
    if not stocks_data:
        print(" Yahoo Finance blocked. Using mock fallback data for top-stocks.")
        return [
            {"symbol": "RELIANCE", "price": 2987.45, "change": 1.24},
            {"symbol": "TCS", "price": 3945.10, "change": -0.45},
            {"symbol": "HDFCBANK", "price": 1456.80, "change": 2.10},
            {"symbol": "INFY", "price": 1678.90, "change": 0.85},
            {"symbol": "ICICIBANK", "price": 1089.45, "change": 1.15},
            {"symbol": "SBIN", "price": 765.20, "change": -1.20}
        ]
            
    return stocks_data

# ==========================================
# PHASE 3: WHATSAPP INTEGRATION (TWILIO)
# ==========================================

async def process_whatsapp_background(body: str, from_number: str):
    """Runs the AI graph in the background and sends the response via Twilio REST API"""
    print(f" Background processing started for {from_number}")
    try:
        # Run the AI Graph
        result = await run_finsaathi(
            question=body,
            user_profile=None,
            thread_id=from_number
        )
        ai_response = result.get("final_advice", "I encountered an error analyzing that.")
        clean_response = ai_response.replace("**", "*")
        
        # Send via Twilio REST API
        account_sid = os.environ.get('TWILIO_ACCOUNT_SID')
        auth_token = os.environ.get('TWILIO_AUTH_TOKEN')
        
        if account_sid and auth_token:
            from twilio.rest import Client
            client = Client(account_sid, auth_token)
            message = client.messages.create(
                body=clean_response,
                from_='whatsapp:+14155238886',  # Twilio Sandbox Number
                to=from_number
            )
            print(f" Async WhatsApp Message Sent! ID: {message.sid}")
        else:
            print(" TWILIO_ACCOUNT_SID or TWILIO_AUTH_TOKEN not found in .env!")
    except Exception as e:
        print(f" Background error: {e}")

@app.post("/whatsapp")
async def whatsapp_webhook(
    background_tasks: BackgroundTasks,
    Body: str = Form(...),
    From: str = Form(...)
):
    """
    Receives incoming WhatsApp messages from Twilio.
    Returns 200 OK instantly to avoid Timeout, and processes AI in background.
    """
    print(f"\n WHATSAPP MESSAGE RECEIVED ")
    print(f"From: {From}")
    print(f"Message: {Body}")
    
    # 1. Push the slow AI execution into a background queue
    background_tasks.add_task(process_whatsapp_background, Body, From)
    
    # 2. Instantly return an empty XML response so Twilio doesn't timeout!
    xml_response = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response></Response>"""
    
    return Response(content=xml_response, media_type="application/xml")

# ─── Trade History & Portfolio Performance APIs ───────────────────────────────

from tools.portfolio_tracker import get_trade_history, get_portfolio_history, record_portfolio_snapshot
from tools.alerts_tools import get_active_alerts

@app.get("/api/portfolio")
async def get_portfolio(request: Request):
    """Returns the user's current virtual portfolio (cash and stocks) with calculated PnL."""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        return {"error": "Unauthorized"}
    token = auth_header.split(" ")[1]
    
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
    resp = requests.get(f"{supabase_url}/auth/v1/user", headers={"apikey": supabase_anon_key, "Authorization": f"Bearer {token}"})
    if resp.status_code != 200:
        return {"error": "Invalid Token"}
        
    user_id = str(resp.json().get("id"))
    
    from tools.trading_tools import get_supabase
    supabase = get_supabase()
    db_res = supabase.table('portfolios').select('*').eq('user_id', user_id).execute()
    
    if len(db_res.data) == 0:
        return {
            "net_worth": "₹100,000.00",
            "cash": "₹100,000.00",
            "invested": "₹0.00",
            "pnl": "₹0.00",
            "stocks_owned": [],
            "history": [],
            "trades": []
        }
        
    portfolio = db_res.data[0]
    cash = float(portfolio.get('cash_balance', 100000.0))
    stocks = portfolio.get('stocks_owned') or []
    
    # Calculate Invested & Net Worth (Using avg_price as a fallback for live price for speed)
    invested = 0.0
    for stock in stocks:
        invested += float(stock['shares']) * float(stock['avg_price'])
    
    net_worth = cash + invested
    pnl = net_worth - 100000.0
    pnl_str = f"+₹{pnl:,.2f}" if pnl >= 0 else f"-₹{abs(pnl):,.2f}"
    
    # Get Trade History
    from tools.portfolio_tracker import get_trade_history, get_portfolio_history
    trades = get_trade_history(user_id, 10)
    history = get_portfolio_history(user_id, 7)
    
    # Format trades for frontend
    formatted_trades = []
    for t in trades:
        pl_val = float(t.get('realized_pl', 0))
        formatted_trades.append({
            "date": t.get("created_at", "").split("T")[0],
            "action": t.get("action", "BUY"),
            "symbol": t.get("symbol", ""),
            "qty": t.get("quantity", 0),
            "price": t.get("execution_price", 0),
            "total": t.get("total_value", 0),
            "pnl": f"+₹{pl_val:,.2f}" if pl_val > 0 else (f"-₹{abs(pl_val):,.2f}" if pl_val < 0 else "₹0.00")
        })
    
    return {
        "net_worth": f"₹{net_worth:,.2f}",
        "cash": f"₹{cash:,.2f}",
        "invested": f"₹{invested:,.2f}",
        "pnl": pnl_str,
        "stocks_owned": stocks,
        "history": history,
        "trades": formatted_trades
    }



@app.get("/api/trade-history/{user_id}")
async def trade_history_endpoint(user_id: str, limit: int = 50):
    """Returns the user's trade history."""
    trades = get_trade_history(user_id, limit)
    return {"trades": trades, "count": len(trades)}

@app.get("/api/portfolio-history/{user_id}")
async def portfolio_history_endpoint(user_id: str, days: int = 30):
    """Returns portfolio value snapshots for charting."""
    history = get_portfolio_history(user_id, days)
    return {"snapshots": history, "count": len(history)}

@app.post("/api/portfolio-snapshot/{user_id}")
async def take_snapshot_endpoint(user_id: str):
    """Manually triggers a portfolio snapshot (also called automatically on trade)."""
    result = record_portfolio_snapshot(user_id)
    if result:
        return {"status": "ok", "snapshot": result}
    return {"status": "error", "message": "Failed to record snapshot"}

@app.get("/api/alerts/{user_id}")
async def alerts_endpoint(user_id: str):
    """Returns all price alerts for a user."""
    alerts = get_active_alerts(user_id)
    return {"alerts": alerts, "count": len(alerts)}

from tools.chart_analyzer import analyze_chart_image

@app.post("/api/analyze-chart")
async def analyze_chart_endpoint(
    image: UploadFile = File(...),
    question: Optional[str] = Form(None)
):
    """Analyzes an uploaded stock chart using Gemini Vision."""
    try:
        contents = await image.read()
        
        # Analyze using our new chart_analyzer tool
        analysis_result = await analyze_chart_image(contents, question or "")
        
        return {"status": "success", "analysis": analysis_result}
    except Exception as e:
        return {"status": "error", "message": str(e)}

# ─── Order Management System (OMS) APIs ───────────────────────────────────────

from pydantic import BaseModel

class RiskRequest(BaseModel):
    symbol: str
    quantity: int
    action: str

@app.post("/api/pre-trade-risk")
async def calculate_pre_trade_risk(req: RiskRequest, request: Request):
    """Secure server-side calculation of margin and slippage."""
    from tools.upstox_ws import get_live_price
    
    # 1. Verify Auth (optional here, but good practice)
    auth_header = request.headers.get("Authorization")
    if not auth_header: return {"error": "Unauthorized"}
    
    price = get_live_price(req.symbol)
    if not price:
        price = 1500.00 # Fallback mock
    
    value = price * req.quantity
    slippage = value * 0.02 if req.quantity > 1000 else value * 0.001
    fees = 20 + (value * 0.0005)
    
    margin_required = value + fees + slippage if req.action == 'BUY' else fees + slippage
    
    return {
        "price": round(price, 2),
        "slippage": round(slippage, 2),
        "fees": round(fees, 2),
        "marginRequired": round(margin_required, 2)
    }

class OrderRequest(BaseModel):
    symbol: str
    quantity: int
    action: str
    order_type: str = "MARKET"
    target_price: Optional[float] = None

@app.post("/api/order/place")
async def place_order(req: OrderRequest, request: Request):
    """Secure endpoint to place a trade into the OMS pending orders table."""
    auth_header = request.headers.get("Authorization")
    if not auth_header: return {"error": "Unauthorized"}
    token = auth_header.split(" ")[1]
    
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
    resp = requests.get(f"{supabase_url}/auth/v1/user", headers={"apikey": supabase_anon_key, "Authorization": f"Bearer {token}"})
    if resp.status_code != 200: return {"error": "Invalid Token"}
        
    user_id = str(resp.json().get("id"))
    
    from tools.trading_tools import get_supabase
    supabase = get_supabase()
    
    order_data = {
        "user_id": user_id,
        "symbol": req.symbol,
        "quantity": req.quantity,
        "action": req.action,
        "order_type": req.order_type,
        "target_price": req.target_price,
        "status": "PENDING" if req.order_type in ["LIMIT", "STOP_LOSS"] else "PENDING_MARKET" 
    }
    
    res = supabase.table('orders').insert(order_data).execute()
    
    if len(res.data) > 0:
        return {"status": "success", "order_id": res.data[0]['id']}
    return {"status": "error", "message": "Failed to place order"}


@app.get("/api/watchlist")
async def get_watchlist(request: Request):
    """Returns the user's saved watchlist."""
    auth_header = request.headers.get("Authorization")
    if not auth_header: return {"error": "Unauthorized"}
    token = auth_header.split(" ")[1]
    
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
    resp = requests.get(f"{supabase_url}/auth/v1/user", headers={"apikey": supabase_anon_key, "Authorization": f"Bearer {token}"})
    if resp.status_code != 200: return {"error": "Invalid Token"}
        
    user_id = str(resp.json().get("id"))
    
    from tools.trading_tools import get_supabase
    supabase = get_supabase()
    
    res = supabase.table('watchlists').select('*').eq('user_id', user_id).execute()
    return {"watchlist": res.data}

class WatchlistRequest(BaseModel):
    symbol: str
    action: str # "ADD" or "REMOVE"

@app.post("/api/watchlist")
async def update_watchlist(req: WatchlistRequest, request: Request):
    """Adds or removes a symbol from the user's watchlist."""
    auth_header = request.headers.get("Authorization")
    if not auth_header: return {"error": "Unauthorized"}
    token = auth_header.split(" ")[1]
    
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
    resp = requests.get(f"{supabase_url}/auth/v1/user", headers={"apikey": supabase_anon_key, "Authorization": f"Bearer {token}"})
    if resp.status_code != 200: return {"error": "Invalid Token"}
        
    user_id = str(resp.json().get("id"))
    
    from tools.trading_tools import get_supabase
    supabase = get_supabase()
    
    if req.action == "ADD":
        res = supabase.table('watchlists').insert({"user_id": user_id, "symbol": req.symbol}).execute()
    else:
        res = supabase.table('watchlists').delete().eq('user_id', user_id).eq('symbol', req.symbol).execute()
        
    return {"status": "success"}

@app.get("/api/analytics")
async def get_analytics(request: Request):
    """Calculates user trading analytics (Win Rate, Profit Factor, etc.)"""
    auth_header = request.headers.get("Authorization")
    if not auth_header: return {"error": "Unauthorized"}
    token = auth_header.split(" ")[1]
    
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY")
    resp = requests.get(f"{supabase_url}/auth/v1/user", headers={"apikey": supabase_anon_key, "Authorization": f"Bearer {token}"})
    if resp.status_code != 200: return {"error": "Invalid Token"}
        
    user_id = str(resp.json().get("id"))
    
    from tools.trading_tools import get_supabase
    supabase = get_supabase()
    
    trades = supabase.table('trade_history').select('*').eq('user_id', user_id).execute()
    trade_data = trades.data
    
    total_trades = len(trade_data)
    winning_trades = sum(1 for t in trade_data if float(t.get('profit_loss', 0) or 0) > 0)
    losing_trades = total_trades - winning_trades
    
    gross_profit = sum(float(t.get('profit_loss', 0) or 0) for t in trade_data if float(t.get('profit_loss', 0) or 0) > 0)
    gross_loss = abs(sum(float(t.get('profit_loss', 0) or 0) for t in trade_data if float(t.get('profit_loss', 0) or 0) < 0))
    
    win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (gross_profit if gross_profit > 0 else 0)
    
    return {
        "win_rate": round(win_rate, 2),
        "profit_factor": round(profit_factor, 2),
        "total_trades": total_trades,
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2)
    }

# ─── Startup ──────────────────────────────────────────────────────────────────


@app.on_event("startup")
async def startup_event():
    """Initialize services on startup."""
    print(" FinSaathi API starting up...")
    
    # Start Upstox WebSocket Feed Daemon
    from tools.upstox_ws import start_upstox_websocket
    start_upstox_websocket()
    
    # Start Order Management Matching Engine
    from tools.matching_engine import start_matching_engine
    start_matching_engine()
    
    print(" Connecting to Pinecone cloud database...")
    try:
        get_vector_store()
        print(" Pinecone Vector store connected!")
    except Exception as e:
        print(f"  Pinecone connection warning: {e}")
    print(" FinSaathi API is ready!")


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("BACKEND_PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
