"""
KR Market - Configuration Classes
VCP 스코어링 가중치, 백테스트 파라미터, 시그널 임계값 설정
"""
from dataclasses import dataclass
from typing import Dict


@dataclass
class VCPConfig:
    """VCP Scoring Configuration"""
    weight_foreign: float = 0.40    # Foreign flow (40%)
    weight_inst: float = 0.30       # Institutional flow (30%)
    weight_technical: float = 0.20  # Technical analysis (20%)
    weight_fundamental: float = 0.10 # Fundamentals (10%)


@dataclass
class BacktestConfig:
    """Backtest Parameters"""
    stop_loss_pct: float = 5.0       # Stop loss at -5%
    take_profit_pct: float = 15.0    # Take profit at +15%
    trailing_stop_pct: float = 5.0   # Trailing stop
    max_hold_days: int = 15          # Maximum holding period
    position_size_pct: float = 10.0  # 10% of capital per position
    max_positions: int = 10          # Maximum 10 concurrent positions


@dataclass
class SignalThresholds:
    """Signal Detection Thresholds"""
    foreign_strong_buy: int = 5_000_000   # 5M shares foreign net buy
    inst_strong_buy: int = 3_000_000      # 3M shares institutional net buy
    min_score: int = 60                   # Minimum VCP score
    max_contraction_ratio: float = 0.8    # Maximum volatility contraction
    near_high_pct: float = 0.92           # Price within 8% of high


@dataclass
class StrategyParams:
    """Strategy Parameters"""
    foreign_min: int = 50000         # Minimum foreign net buy (shares)
    consecutive_min: int = 3          # Minimum consecutive buy days
    contraction_max: float = 0.8      # Maximum contraction ratio (VCP)
    near_high_pct: float = 0.92       # Price must be within 8% of high
    hold_days: int = 5                # Default holding period
    stop_loss_pct: float = 7.0        # Stop loss percentage


# File paths
class FilePaths:
    """File path constants"""
    KR_AI_ANALYSIS_FILE = 'kr_market/data/kr_ai_analysis.json'
    KR_SIGNALS_FILE = 'kr_market/signals_log.csv'
    KR_STOCKS_FILE = 'kr_market/korean_stocks_list.csv'
    KR_DAILY_PRICES_FILE = 'kr_market/daily_prices.csv'
    KR_INSTITUTIONAL_FILE = 'kr_market/all_institutional_trend_data.csv'
    KR_TICKER_MAP_FILE = 'kr_market/ticker_to_yahoo_map.csv'
    KR_HISTORY_DIR = 'kr_market/data/history'


# Default instances
vcp_config = VCPConfig()
backtest_config = BacktestConfig()
signal_thresholds = SignalThresholds()
strategy_params = StrategyParams()
file_paths = FilePaths()
