#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KR Market - Smart Money Screener
외인/기관 매집 종목 탐지 및 VCP 패턴 스크리닝

기능:
1. VCP (Volatility Contraction Pattern) 감지
2. 수급 분석 (외국인/기관 순매수)
3. 종합 점수 계산
"""
import pandas as pd
import numpy as np
import os
import requests
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import logging
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


@dataclass
class TrendAnalysis:
    """수급 트렌드 분석 결과"""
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


class SmartMoneyScreener:
    """Smart Money Screener - 외인/기관 매집 종목 탐지"""
    
    def __init__(self, data_dir: str = None):
        self.data_dir = data_dir or os.path.dirname(os.path.abspath(__file__))
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        
        # 스코어링 가중치
        self.weight_foreign = 0.40     # Foreign flow (40%)
        self.weight_inst = 0.30        # Institutional flow (30%)
        self.weight_technical = 0.20   # Technical analysis (20%)
        self.weight_fundamental = 0.10 # Fundamentals (10%)
        
        logger.info("✅ Smart Money Screener 초기화 완료")
    
    def detect_vcp_pattern(self, prices_df: pd.DataFrame, 
                          lookback: int = 20,
                          contraction_threshold: float = 0.7) -> Tuple[bool, Dict]:
        """
        VCP (Volatility Contraction Pattern) 감지
        
        코인 VCP 백테스트에서 이식한 로직:
        - ATR(변동성)이 점점 줄어드는 패턴
        - 고가-저가 범위 축소
        - 현재가가 최근 고점 근처
        """
        if len(prices_df) < lookback:
            return False, {}
        
        recent = prices_df.tail(lookback).copy()
        
        # 컬럼명 통일
        price_col = 'current_price' if 'current_price' in recent.columns else 'close'
        high_col = 'high' if 'high' in recent.columns else price_col
        low_col = 'low' if 'low' in recent.columns else price_col
        
        # 1. 전반부/후반부 가격 범위 비교
        first_half = recent.head(lookback // 2)
        second_half = recent.tail(lookback // 2)
        
        range_first = first_half[high_col].max() - first_half[low_col].min()
        range_second = second_half[high_col].max() - second_half[low_col].min()
        
        if range_first == 0:
            return False, {}
        
        contraction_ratio = range_second / range_first
        
        # 2. 현재가 고점 근처 확인
        current_price = recent.iloc[-1][price_col]
        recent_high = recent[price_col].max()
        price_near_high = current_price >= recent_high * 0.95
        
        # 3. 트렌드 상승 확인
        price_start = recent.iloc[0][price_col]
        is_uptrend = current_price > price_start * 0.98
        
        is_vcp = (contraction_ratio <= contraction_threshold and 
                  price_near_high and 
                  is_uptrend)
        
        return is_vcp, {
            'contraction_ratio': round(contraction_ratio, 3),
            'price_from_high_pct': round((recent_high - current_price) / recent_high * 100, 2),
            'price_near_high': price_near_high,
            'is_uptrend': is_uptrend
        }
    
    def calculate_vcp_score(self, vcp_info: Dict) -> float:
        """VCP 신호 강도 점수 (0-20점)"""
        if not vcp_info:
            return 0.0
        
        score = 0.0
        
        # 축소 비율이 낮을수록 고점수
        contraction = vcp_info.get('contraction_ratio', 1.0)
        if contraction <= 0.3:
            score += 10.0
        elif contraction <= 0.5:
            score += 7.0
        elif contraction <= 0.7:
            score += 4.0
        
        # 고점 근처 보너스
        if vcp_info.get('price_near_high', False):
            score += 5.0
        
        # 상승 추세 보너스
        if vcp_info.get('is_uptrend', False):
            score += 5.0
        
        return score
    
    def scrape_institutional_data(self, ticker: str) -> Optional[TrendAnalysis]:
        """네이버 금융에서 외인/기관 순매매 데이터 스크래핑"""
        try:
            url = f"https://finance.naver.com/item/frgn.naver?code={ticker}"
            response = self.session.get(url, timeout=10)
            response.encoding = 'euc-kr'
            
            if response.status_code != 200:
                return None
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # 일별 데이터 추출
            daily_data = self._extract_daily_data(soup)
            
            if len(daily_data) < 5:
                return None
            
            # 트렌드 분석
            return self._analyze_trend(ticker, daily_data)
            
        except Exception as e:
            logger.warning(f"⚠️ {ticker} 스크래핑 실패: {e}")
            return None
    
    def _extract_daily_data(self, soup: BeautifulSoup) -> List[Dict]:
        """HTML에서 일별 데이터 추출 (Robust Check)"""
        daily_data = []
        
        try:
            # 모든 테이블을 순회하며 '날짜' 형식이 있는 테이블 찾기
            tables = soup.find_all('table')
            target_table = None
            
            for table in tables:
                rows = table.find_all('tr')
                # 데이터 행이 충분히 있는지 확인
                valid_rows_count = 0
                for row in rows:
                    cols = row.find_all('td')
                    if len(cols) >= 9:
                        # 첫 번째 컬럼이 날짜 형식(YYYY.MM.DD)인지 확인
                        first_col_text = cols[0].get_text(strip=True)
                        if len(first_col_text) == 10 and first_col_text.count('.') == 2:
                            valid_rows_count += 1
                
                if valid_rows_count >= 5: # 최소 5일치 데이터가 있는 테이블
                    target_table = table
                    break
            
            if not target_table:
                # logger.warning("적절한 데이터 테이블을 찾지 못했습니다.")
                return daily_data
            
            # 찾은 테이블에서 데이터 추출
            rows = target_table.find_all('tr')
            for row in rows:
                cols = row.find_all('td')
                if len(cols) >= 9:
                    try:
                        date_text = cols[0].get_text(strip=True)
                        if len(date_text) != 10 or '.' not in date_text:
                            continue
                        
                        # Col 5: 외국인, Col 6: 기관 (Naver Finance 기준)
                        foreign = cols[5].get_text(strip=True).replace(',', '').replace('+', '')
                        inst = cols[6].get_text(strip=True).replace(',', '').replace('+', '')
                        
                        daily_data.append({
                            'date': date_text,
                            'foreign': int(foreign) if foreign and foreign not in ['-', ''] else 0,
                            'institutional': int(inst) if inst and inst not in ['-', ''] else 0
                        })
                    except Exception as e:
                        # logger.debug(f"Row parsing error: {e}")
                        continue
                        
        except Exception as e:
            logger.warning(f"데이터 추출 실패: {e}")
        
        return daily_data
    
    def _analyze_trend(self, ticker: str, daily_data: List[Dict]) -> Optional[TrendAnalysis]:
        """수급 트렌드 분석"""
        if len(daily_data) < 5:
            return None
        
        # 5일, 20일, 60일 순매수 합계
        foreign_5d = sum(d['foreign'] for d in daily_data[:5])
        foreign_20d = sum(d['foreign'] for d in daily_data[:min(20, len(daily_data))])
        foreign_60d = sum(d['foreign'] for d in daily_data[:min(60, len(daily_data))])
        
        inst_5d = sum(d['institutional'] for d in daily_data[:5])
        inst_20d = sum(d['institutional'] for d in daily_data[:min(20, len(daily_data))])
        inst_60d = sum(d['institutional'] for d in daily_data[:min(60, len(daily_data))])
        
        # 연속 매수일 계산
        consecutive = 0
        for d in daily_data:
            if d['foreign'] > 0 or d['institutional'] > 0:
                consecutive += 1
            else:
                break
        
        # 수급 지수 계산
        supply_demand_index = self._calculate_supply_demand_index(
            foreign_5d, foreign_20d, inst_5d, inst_20d, consecutive
        )
        
        return TrendAnalysis(
            ticker=ticker,
            name='',
            foreign_net_buy_5d=foreign_5d,
            foreign_net_buy_20d=foreign_20d,
            foreign_net_buy_60d=foreign_60d,
            institutional_net_buy_5d=inst_5d,
            institutional_net_buy_20d=inst_20d,
            institutional_net_buy_60d=inst_60d,
            consecutive_buy_days=consecutive,
            supply_demand_index=supply_demand_index
        )
    
    def _calculate_supply_demand_index(self, foreign_5d: int, foreign_20d: int,
                                       inst_5d: int, inst_20d: int,
                                       consecutive: int) -> float:
        """수급 종합 지수 계산 (0-100)"""
        score = 50.0
        
        # 외국인 5일 매수
        if foreign_5d > 1000000:
            score += 20
        elif foreign_5d > 500000:
            score += 15
        elif foreign_5d > 100000:
            score += 10
        elif foreign_5d > 50000:
            score += 5
        elif foreign_5d < -500000:
            score -= 15
        elif foreign_5d < -100000:
            score -= 10
        
        # 기관 5일 매수
        if inst_5d > 500000:
            score += 15
        elif inst_5d > 100000:
            score += 10
        elif inst_5d > 50000:
            score += 5
        elif inst_5d < -500000:
            score -= 10
        elif inst_5d < -100000:
            score -= 5
        
        # 연속 매수일 보너스
        if consecutive >= 5:
            score += 10
        elif consecutive >= 3:
            score += 5
        
        return max(0, min(100, round(score, 1)))
    
    def calculate_final_score(self, vcp_score: float, supply_score: float,
                             fundamentals_score: float = 50) -> float:
        """최종 종합 점수 계산"""
        # VCP 점수 (0-20) -> 0-100 스케일
        vcp_normalized = (vcp_score / 20) * 100
        
        final = (
            vcp_normalized * self.weight_technical +
            supply_score * (self.weight_foreign + self.weight_inst) +
            fundamentals_score * self.weight_fundamental
        )
        
        return round(final, 1)


if __name__ == '__main__':
    screener = SmartMoneyScreener()
    
    # 테스트: 삼성전자 수급 분석
    result = screener.scrape_institutional_data('005930')
    if result:
        print(f"Ticker: {result.ticker}")
        print(f"Foreign 5D: {result.foreign_net_buy_5d:,}")
        print(f"Inst 5D: {result.institutional_net_buy_5d:,}")
        print(f"Supply Index: {result.supply_demand_index}")
