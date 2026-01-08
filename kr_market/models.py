"""
KR Market - Data Models
데이터 모델 정의
"""
from dataclasses import dataclass
from typing import Optional, List, Dict
from datetime import datetime


@dataclass
class Fundamentals:
    """주요 재무지표"""
    per: str = 'N/A'
    pbr: str = 'N/A'
    roe: str = 'N/A'
    eps: str = 'N/A'
    bps: str = 'N/A'
    div_yield: str = 'N/A'
    marcap: str = 'N/A'


@dataclass
class Signal:
    """VCP 시그널"""
    ticker: str
    name: str
    signal_date: str
    entry_price: float
    status: str  # OPEN / CLOSED
    score: float
    contraction_ratio: float
    foreign_5d: int
    inst_5d: int
    market: str = ''
    current_price: float = 0
    return_pct: float = 0
    final_score: float = 0
    exit_price: Optional[float] = None
    exit_date: Optional[str] = None
    hold_days: int = 0


@dataclass
class AIRecommendation:
    """AI 추천 결과"""
    action: str  # BUY / HOLD / SELL
    confidence: int
    reason: str


@dataclass
class News:
    """뉴스 항목"""
    title: str
    summary: str
    url: str


@dataclass
class MarketIndex:
    """시장 지수"""
    value: float
    change_pct: float


@dataclass
class MarketGateStatus:
    """시장 상태"""
    status: str  # GREEN / YELLOW / RED
    kospi: MarketIndex
    kosdaq: MarketIndex
    usd_krw: float
    foreign_net: int
    gate_score: float
    recommendation: str


@dataclass
class TrendAnalysis:
    """수급 트렌드 분석"""
    ticker: str
    name: str
    foreign_net_buy_5d: int
    foreign_net_buy_20d: int
    foreign_net_buy_60d: int
    institutional_net_buy_5d: int
    institutional_net_buy_20d: int
    institutional_net_buy_60d: int
    consecutive_buy_days: int
    supply_demand_index: float


@dataclass
class PerformanceReport:
    """전략 성과 리포트"""
    period: str
    total_signals: int
    closed_signals: int
    open_signals: int
    wins: int
    losses: int
    win_rate: float
    avg_return: float
    total_return: float
    best_trade: float
    worst_trade: float
    avg_hold_days: float
