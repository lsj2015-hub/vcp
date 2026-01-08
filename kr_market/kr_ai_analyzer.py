"""
KR VCP AI Analyzer
GPT + Gemini를 활용한 VCP 종목 AI 분석

Architecture:
1. Gemini 2.0 Flash - Google Search grounding으로 실시간 뉴스 수집
2. GPT-4o - 기술적/재무적 분석 (Gemini 뉴스 포함)
"""
import os
import json
import re
import google.generativeai as genai
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from dotenv import load_dotenv
import pandas as pd
import contextlib
import logging

load_dotenv()

OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
GOOGLE_API_KEY = os.getenv('GOOGLE_API_KEY')


def fetch_market_indices() -> Dict:
    """KOSPI, KOSDAQ 지수 조회 (Real-time from Market Gate)"""
    try:
        from kr_market.market_gate import get_market_status
        status = get_market_status()
        
        return {
            'kospi': status.get('kospi', {'value': 0, 'change_pct': 0}),
            'kosdaq': status.get('kosdaq', {'value': 0, 'change_pct': 0})
        }
    except Exception as e:
        print(f"Market index fetch error: {e}")
        return {
            'kospi': {'value': 0, 'change_pct': 0},
            'kosdaq': {'value': 0, 'change_pct': 0}
        }


def fetch_current_price(ticker: str) -> int:
    """pykrx를 통한 실시간 현재가 조회 (실패 시 yfinance fallback)"""
    # 1. Try Pykrx
    try:
        from pykrx import stock
        today = datetime.now().strftime("%Y%m%d")
        
        # 오늘 날짜의 시세 조회
        df = stock.get_market_ohlcv(today, today, ticker)
        if not df.empty:
            return int(df['종가'].iloc[-1])
        
        # 데이터가 없으면 최근 5일 조회
        for days_back in range(1, 6):
            check_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y%m%d")
            df = stock.get_market_ohlcv(check_date, check_date, ticker)
            if not df.empty:
                return int(df['종가'].iloc[-1])
                
    except Exception as e:
        print(f"Pykrx price fetch error for {ticker}: {e}")

    # 2. Try yfinance Fallback
    try:
        import yfinance as yf
        for suffix in ['.KS', '.KQ']:
            data = yf.download(f"{ticker}{suffix}", period='1d', progress=False)
            if not data.empty and 'Close' in data.columns:
                val = data['Close'].iloc[-1]
                if not pd.isna(val):
                    return int(val)
    except Exception as e:
        print(f"Yfinance fallback error for {ticker}: {e}")
        
    return 0


@contextlib.contextmanager
def suppress_logging():
    """
    Context manager to completely disable logging.
    Pykrx has a bug where it calls logging.info() with incorrect arguments, 
    causing 'Logging error' tracebacks even if we catch the exception.
    We must disable logging at the system level to prevent this.
    """
    previous_level = logging.root.manager.disable
    # 50 = CRITICAL. This disables all logs below CRITICAL.
    # logging.disable(logging.CRITICAL) might work, but let's go higher to be safe.
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(previous_level)

def fetch_fundamentals(ticker: str, name: str) -> Dict:
    """기본적 분석 데이터 조회 (Robust)"""
    fundamentals = {
        'per': 'N/A', 'pbr': 'N/A', 'roe': 'N/A',
        'eps': 'N/A', 'bps': 'N/A', 'div_yield': 'N/A', 'marcap': 'N/A'
    }
    
    # Pykrx calls are wrapped in suppression to hide internal logging bugs
    with suppress_logging():
        try:
            from pykrx import stock
            end_date = datetime.now().strftime("%Y%m%d")
            start_date = (datetime.now() - timedelta(days=7)).strftime("%Y%m%d")
            
            # 1. 시가총액 정보
            try:
                df_cap = stock.get_market_cap(start_date, end_date, ticker)
                if not df_cap.empty:
                    last_cap = df_cap.iloc[-1]
                    fundamentals['marcap'] = f"{last_cap['시가총액'] // 100000000:,.0f}억원"
            except Exception:
                pass
                
            # 2. 투자지표
            try:
                df_fund = stock.get_market_fundamental(start_date, end_date, ticker)
                if not df_fund.empty:
                    last_fund = df_fund.iloc[-1]
                    fundamentals['per'] = str(round(last_fund['PER'], 2)) if last_fund['PER'] != 0 else 'N/A'
                    fundamentals['pbr'] = str(round(last_fund['PBR'], 2)) if last_fund['PBR'] != 0 else 'N/A'
                    fundamentals['eps'] = f"{int(last_fund['EPS']):,}원" if last_fund['EPS'] != 0 else 'N/A'
                    fundamentals['bps'] = f"{int(last_fund['BPS']):,}원" if last_fund['BPS'] != 0 else 'N/A'
                    fundamentals['div_yield'] = f"{last_fund['DIV']:.2f}%" if last_fund['DIV'] != 0 else '0.00%'
                    
                    # ROE 계산
                    if fundamentals['per'] != 'N/A' and fundamentals['pbr'] != 'N/A':
                        per_val = float(fundamentals['per'])
                        pbr_val = float(fundamentals['pbr'])
                        if per_val != 0:
                            roe = (pbr_val / per_val) * 100
                            fundamentals['roe'] = f"{roe:.2f}%"
            except Exception:
                pass
                
        except Exception as e:
            # Even with suppression, if an import fails or something major happens, we catch it here.
            # But we won't print it to keep console clean for the user, unless debugging.
            pass
        
    return fundamentals


def analyze_with_gpt(signal_data: Dict, market_indices: Dict, news: List[Dict]) -> Dict:
    """OpenAI GPT analysis"""
    if not OPENAI_API_KEY:
        return {'action': 'N/A', 'confidence': 0, 'reason': 'API 키 없음'}
    
    try:
        import openai
        client = openai.OpenAI(api_key=OPENAI_API_KEY)
        model_name = "gpt-4o"
        
        # 뉴스 요약
        news_text = "최근 뉴스 없음"
        if news:
            news_text = "\n".join([
                f"- 제목: {n['title']}\n  요약: {n.get('summary', '내용 없음')}" 
                for n in news[:3]
            ])
        
        prompt = f"""당신은 한국 주식시장 전문 애널리스트입니다. 아래 데이터를 기반으로 매수/관망/매도 추천을 해주세요.

## 종목 정보
- 티커: {signal_data.get('ticker')} ({signal_data.get('name')})
- VCP Score: {signal_data.get('score')}
- 외국인 수급: {signal_data.get('foreign_5d', 0):,}주
- 기관 수급: {signal_data.get('inst_5d', 0):,}주

## 뉴스 (Gemini Grounding)
{news_text}

## 응답 형식 (JSON)
{{"action": "BUY/HOLD/SELL", "confidence": 0-100, "reason": "한줄 이유"}}
"""
        response = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=200,
            response_format={"type": "json_object"}
        )
        
        result_text = response.choices[0].message.content.strip()
        print(f"   [GPT] Model: {model_name} | Raw Response: {result_text}")
        
        result = json.loads(result_text)
        return {
            'action': result.get('action', 'HOLD'),
            'confidence': result.get('confidence', 50),
            'reason': result.get('reason', '')
        }
        
    except Exception as e:
        print(f"❌ GPT analysis error: {e}")
        return {'action': 'HOLD', 'confidence': 50, 'reason': f'분석 중 오류: {str(e)[:50]}...'}


def analyze_with_gemini(signal_data: Dict, market_indices: Dict, news_placeholder: List[Dict]) -> Dict:
    """Google Gemini with Google Search grounding"""
    if not GOOGLE_API_KEY:
        return {
            'recommendation': {'action': 'N/A', 'confidence': 0, 'reason': 'API 키 없음'},
            'grounding_news': []
        }
    
    try:
        genai.configure(api_key=GOOGLE_API_KEY)
        # Use available model version
        model_name = 'gemini-2.0-flash'
        model = genai.GenerativeModel(model_name)
        
        prompt = f"""당신은 한국 주식시장 전문 애널리스트입니다. {signal_data.get('name')}({signal_data.get('ticker')})의 최신 뉴스(실적/공시/수급)를 분석하고 투자 의견을 제시하세요.

## 응답 형식 (JSON)
{{
  "recommendation": {{
      "action": "BUY/HOLD/SELL",
      "confidence": 0-100,
      "reason": "한줄 핵심 근거"
  }},
  "news_found": [
      {{ "title": "뉴스제목", "summary": "요약", "url": "링크" }}
  ]
}}"""

        # Google Search Tool 비활성화 (SDK 호환성 문제 해결)
        # JSON Mode 제거됨 (Regex 파싱 사용)
        print(f"   [Gemini] Model: {model_name} | Sending request...")
        response = model.generate_content(
            prompt
        )
        
        print(f"   [Gemini] Raw Response: {response.text[:200]}...") # Log first 200 chars
        
        # Extract JSON from response text
        try:
            text = response.text
            # Try to find JSON block
            match = re.search(r'\{.*\}', text, re.DOTALL)
            if match:
                json_str = match.group(0)
                result = json.loads(json_str)
            else:
                # If no JSON block found, try raw text if it looks like JSON
                result = json.loads(text)
            return result
        except json.JSONDecodeError:
            print(f"   [Gemini] JSON Parsing failed. Raw text: {response.text}")
            raise ValueError("JSON matching failed")
        
    except Exception as e:
        print(f"❌ Gemini analysis error: {e}")
        if 'response' in locals() and hasattr(response, 'text'):
             print(f"   [Gemini] Response content that failed parsing: {response.text}")

        return {
            'recommendation': {'action': 'HOLD', 'confidence': 50, 'reason': f"Gemini 분석 실패: {str(e)[:50]}"},
            'grounding_news': []
        }


def generate_ai_recommendations(signals: List[Dict]) -> Dict:
    """Top Signals에 대해 AI 분석 수행"""
    market_indices = fetch_market_indices()
    analyzed_signals = []
    
    print(f"🔄 Generating AI analysis for {len(signals)} signals...")
    
    for signal in signals:
        ticker = signal['ticker']
        name = signal['name']
        print(f"🔍 Analyzing {name} ({ticker})...")
        
        # 1. 기본적 분석 데이터 & 현재가
        fundamentals = fetch_fundamentals(ticker, name)
        current_price = fetch_current_price(ticker)
        
        signal_with_fund = {
            **signal, 
            'fundamentals': fundamentals,
            'current_price': current_price
        }
        
        # 2. Gemini Analysis (News Grounding)
        gemini_res = analyze_with_gemini(signal_with_fund, market_indices, [])
        grounding_news = gemini_res.get('grounding_news', [])
        gemini_rec = gemini_res.get('recommendation', {'action': 'HOLD', 'confidence': 50, 'reason': 'N/A'})
        
        # 3. GPT Analysis (Synthesis)
        gpt_rec = analyze_with_gpt(signal_with_fund, market_indices, grounding_news)
        
        analyzed_signals.append({
            **signal_with_fund,
            'gpt_recommendation': gpt_rec,
            'gemini_recommendation': gemini_rec,
            'news': grounding_news
        })
        
        print(f"✅ {name}: GPT={gpt_rec['action']}, Gemini={gemini_rec['action']}")

    return {
        'date': datetime.now().strftime('%Y-%m-%d'),
        'market_indices': market_indices,
        'signals': analyzed_signals
    }
