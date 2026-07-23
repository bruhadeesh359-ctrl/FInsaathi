"""
FinSaathi - Shared State Definition for LangGraph
All agents share and update this state as the workflow runs.
"""

from typing import TypedDict, List, Optional, Annotated
from langchain_core.messages import BaseMessage
import operator


class UserProfile(TypedDict):
    """User's financial profile"""
    age: Optional[int]
    income_monthly: Optional[float]
    savings: Optional[float]
    risk_appetite: Optional[str]   # low / medium / high
    goals: Optional[List[str]]     # e.g. ["retirement", "house", "emergency fund"]
    investment_horizon: Optional[str]  # short / medium / long
    existing_investments: Optional[List[str]]
    is_complete: bool


class MarketData(TypedDict):
    """Live market data fetched by Market Agent"""
    top_stocks: Optional[List[dict]]
    top_mutual_funds: Optional[List[dict]]
    nifty50_price: Optional[float]
    nifty50_change: Optional[float]
    market_trend: Optional[str]    # bullish / bearish / neutral
    fetched_at: Optional[str]


class NewsData(TypedDict):
    """News & sentiment data fetched by News Agent"""
    headlines: Optional[List[str]]
    sentiment: Optional[str]       # positive / negative / neutral
    key_insights: Optional[List[str]]
    risk_alerts: Optional[List[str]]


class FinSaathiState(TypedDict):
    """Main shared state across all LangGraph agents"""

    # Conversation history
    messages: Annotated[List[BaseMessage], operator.add]

    # User's original question
    question: str

    # Which agents have been called
    agents_called: List[str]

    # Data from each agent
    user_profile: Optional[UserProfile]
    market_data: Optional[MarketData]
    news_data: Optional[NewsData]
    real_financial_data: Optional[dict]  # Account Aggregator data

    # RAG context retrieved for advisor
    rag_context: Optional[str]

    # Final synthesized advice
    final_advice: Optional[str]

    # Controls routing in the graph
    next_agent: Optional[str]

    # Error tracking
    error: Optional[str]

    # Evaluation & Guardrails
    evaluation_feedback: Optional[str]
    evaluation_retries: int

    # New: Thread ID and Mode
    thread_id: Optional[str]
    mode: str # 'simulator' or 'advisor'
