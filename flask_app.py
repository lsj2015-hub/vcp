#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KR Market AI Stock Analysis System - Flask Server
Main entry point for the web application

Endpoints:
- Page Routes: /, /app
- KR Market APIs: /api/kr/*
"""
import os
import json
import threading
import pandas as pd
import numpy as np
import traceback
from flask import Flask, render_template, jsonify, request
from datetime import datetime
import time

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

app = Flask(__name__)

# ============================================================================
# File Path Constants
# ============================================================================
KR_AI_ANALYSIS_FILE = 'kr_market/data/kr_ai_analysis.json'
KR_SIGNALS_FILE = 'kr_market/signals_log.csv'
KR_STOCKS_FILE = 'kr_market/korean_stocks_list.csv'
KR_TICKER_MAP_FILE = 'kr_market/ticker_to_yahoo_map.csv'
KR_HISTORY_DIR = 'kr_market/data/history'
KR_DAILY_PRICES_FILE = 'kr_market/daily_prices.csv'

# ============================================================================
# Background Price Scheduler
# ============================================================================
def start_kr_price_scheduler():
    """Background thread for live price updates"""
    def _run_scheduler():
        print("⏰ KR Price Scheduler started (5min interval, 10s stagger)")
        while True:
            try:
                # 1. Load existing analysis data
                if not os.path.exists(KR_AI_ANALYSIS_FILE):
                    time.sleep(60)
                    continue

                with open(KR_AI_ANALYSIS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)

                signals = data.get('signals', [])
                if not signals:
                    time.sleep(300)
                    continue

                # 2. Iterate and update each ticker
                updated_count = 0
                for signal in signals:
                    ticker = signal.get('ticker')
                    if not ticker:
                        continue

                    try:
                        from kr_market.kr_ai_analyzer import fetch_current_price
                        current_price = fetch_current_price(ticker)
                        
                        if current_price > 0:
                            entry = signal.get('entry_price', 0)
                            signal['current_price'] = current_price
                            if entry > 0:
                                signal['return_pct'] = round(
                                    ((current_price - entry) / entry) * 100, 2
                                )
                            
                            # Save immediately after each update
                            with open(KR_AI_ANALYSIS_FILE, 'w', encoding='utf-8') as f:
                                json.dump(data, f, ensure_ascii=False, indent=2)
                            
                            print(f"🔄 Updated price for {signal.get('name')} ({ticker}): {current_price}")
                            updated_count += 1
                        
                    except Exception as e:
                        print(f"Error updating price for {ticker}: {e}")

                    # 3. Stagger delay (10 seconds between tickers)
                    time.sleep(10)

                print(f"✅ Completed 5-min price update cycle ({updated_count} updated)")
                time.sleep(300)  # Wait 5 minutes before next cycle

            except Exception as e:
                print(f"Scheduler error: {e}")
                time.sleep(60)

    # Start daemon thread
    thread = threading.Thread(target=_run_scheduler, daemon=True)
    thread.start()

# ============================================================================
# Page Routes
# ============================================================================
@app.route('/')
def home():
    """Landing page"""
    return render_template('index.html')

@app.route('/app')
def dashboard():
    """Main dashboard with all market views"""
    return render_template('dashboard.html')

# ============================================================================
# KR Market API Routes
# ============================================================================
@app.route('/api/kr/signals')
def get_kr_signals():
    """오늘의 VCP + 외인매집 시그널 (Top 20 순위)"""
    try:
        if not os.path.exists(KR_SIGNALS_FILE):
            return jsonify({
                'signals': [],
                'count': 0,
                'message': '시그널 로그가 없습니다. 먼저 스캔을 실행하세요.'
            })
        
        df = pd.read_csv(KR_SIGNALS_FILE, encoding='utf-8-sig')
        df['ticker'] = df['ticker'].astype(str).str.zfill(6)
        
        # 종목명 및 시장 정보 로드
        stock_names = {}
        stock_markets = {}
        if os.path.exists(KR_STOCKS_FILE):
            stocks_df = pd.read_csv(KR_STOCKS_FILE, encoding='utf-8-sig', dtype={'ticker': str})
            stocks_df['ticker'] = stocks_df['ticker'].astype(str).str.zfill(6)
            stock_names = dict(zip(stocks_df['ticker'], stocks_df['name']))
            stock_markets = dict(zip(stocks_df['ticker'], stocks_df['market']))
        
        # 최신 시그널 (OPEN 상태)
        open_signals = df[df['status'] == 'OPEN'].copy()
        today = datetime.now().strftime('%Y-%m-%d')
        
        signals = []
        for _, row in open_signals.iterrows():
            score = float(row['score']) if pd.notna(row['score']) else 0
            contraction = float(row['contraction_ratio']) if pd.notna(row['contraction_ratio']) else 1
            foreign_5d = int(row['foreign_5d']) if pd.notna(row['foreign_5d']) else 0
            inst_5d = int(row['inst_5d']) if pd.notna(row['inst_5d']) else 0
            signal_date = row['signal_date']
            
            # 제외 조건
            if contraction > 0.8:  # 수축 미완료
                continue
            if foreign_5d < 0 and inst_5d < 0:  # 수급 모두 이탈
                continue
            if score < 20:  # 기본 점수 미달 (완화: 50 -> 20)
                continue
            
            # Final Score 계산
            contraction_score = (1 - contraction) * 100
            supply_score = min((foreign_5d + inst_5d) / 100000, 30)
            today_bonus = 10 if signal_date == today else 0
            
            final_score = (score * 0.4) + (contraction_score * 0.3) + (supply_score * 0.2 * 10) + today_bonus
            
            signals.append({
                'ticker': row['ticker'],
                'name': stock_names.get(row['ticker'], row.get('name', '')),
                'market': stock_markets.get(row['ticker'], ''),
                'signal_date': signal_date,
                'foreign_5d': foreign_5d,
                'inst_5d': inst_5d,
                'score': round(score, 1),
                'contraction_ratio': round(contraction, 2),
                'entry_price': round(row['entry_price'], 0) if pd.notna(row['entry_price']) else 0,
                'status': row['status'],
                'final_score': round(final_score, 1)
            })
        
        # final_score 기준 정렬 후 Top 20
        signals_sorted = sorted(signals, key=lambda x: x['final_score'], reverse=True)[:20]
        
        # Top 20에 대해 현재가 조회 및 수익률 계산
        if signals_sorted:
            try:
                import yfinance as yf
                
                # 티커 맵 로드 (Yahoo Finance용)
                ticker_map = {}
                if os.path.exists(KR_TICKER_MAP_FILE):
                    try:
                        tm_df = pd.read_csv(KR_TICKER_MAP_FILE, dtype=str)
                        ticker_map = dict(zip(tm_df['ticker'].str.zfill(6), tm_df['yahoo_ticker']))
                    except:
                        pass
                
                # Yahoo 티커 변환
                tickers = [s['ticker'] for s in signals_sorted]
                yahoo_tickers = []
                for s in signals_sorted:
                    t = s['ticker']
                    if t in ticker_map:
                        yahoo_tickers.append(ticker_map[t])
                    else:
                        suffix = '.KQ' if s.get('market') == 'KOSDAQ' else '.KS'
                        yahoo_tickers.append(f"{t}{suffix}")
                
                # 현재가 조회
                current_prices = {}
                try:
                    data = yf.download(yahoo_tickers, period='1d', progress=False)
                    if not data.empty and 'Close' in data.columns:
                        closes = data['Close']
                        if isinstance(closes, pd.Series):
                            closes = closes.to_frame()
                            closes.columns = yahoo_tickers
                        for orig, yf_t in zip(tickers, yahoo_tickers):
                            if yf_t in closes.columns:
                                val = closes[yf_t].iloc[-1]
                                if not pd.isna(val):
                                    current_prices[orig] = float(val)
                except Exception as e:
                    print(f"Price fetch error: {e}")
                
                # 현재가 및 수익률 추가
                for sig in signals_sorted:
                    entry = sig['entry_price']
                    curr = current_prices.get(sig['ticker'], entry)
                    sig['current_price'] = round(curr, 0)
                    if entry > 0 and curr > 0:
                        sig['return_pct'] = round(((curr - entry) / entry) * 100, 2)
                    else:
                        sig['return_pct'] = 0
            except Exception as e:
                print(f"Price calculation error: {e}")
                for sig in signals_sorted:
                    sig['current_price'] = sig['entry_price']
                    sig['return_pct'] = 0
        
        return jsonify({
            'signals': signals_sorted,
            'count': len(signals_sorted),
            'total_filtered': len(signals),
            'generated_at': datetime.now().isoformat()
        })
        
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/ai-analysis')
def kr_ai_analysis():
    """🧠 KR VCP Top 10 AI 매수/매도 분석"""
    try:
        from kr_market.kr_ai_analyzer import generate_ai_recommendations
        
        if not os.path.exists(KR_SIGNALS_FILE):
            return jsonify({'error': 'signals_log.csv not found'}), 404
        
        # 현재 시그널의 최신 날짜 확인
        df = pd.read_csv(KR_SIGNALS_FILE, encoding='utf-8-sig')
        df['ticker'] = df['ticker'].astype(str).str.zfill(6)
        
        # 가장 최근 시그널 날짜
        open_signals = df[df['status'] == 'OPEN']
        if open_signals.empty:
            return jsonify({'error': 'No open signals'}), 404
        
        latest_signal_date = open_signals['signal_date'].max()
        
        # 강제 새로고침 여부 확인
        force_refresh = request.args.get('refresh', 'false').lower() == 'true'
        
        # 저장된 분석 결과 확인 (refresh=true 시 캐시 무시)
        if not force_refresh and os.path.exists(KR_AI_ANALYSIS_FILE):
            try:
                with open(KR_AI_ANALYSIS_FILE, 'r', encoding='utf-8') as f:
                    cached_data = json.load(f)
                
                # 같은 날짜의 분석 결과가 있으면 반환
                if cached_data.get('signal_date') == latest_signal_date:
                    print(f"✅ Using cached AI analysis for {latest_signal_date}")
                    return jsonify(cached_data)
            except Exception as load_error:
                print(f"Cache load error: {load_error}")
        
        print(f"🔄 Generating new AI analysis for {latest_signal_date} (refresh={force_refresh})...")
        
        # 종목명/시장 로드
        stock_names = {}
        stock_markets = {}
        if os.path.exists(KR_STOCKS_FILE):
            stocks_df = pd.read_csv(KR_STOCKS_FILE, encoding='utf-8-sig', dtype={'ticker': str})
            stocks_df['ticker'] = stocks_df['ticker'].astype(str).str.strip().str.zfill(6)
            stock_names = dict(zip(stocks_df['ticker'], stocks_df['name']))
            stock_markets = dict(zip(stocks_df['ticker'], stocks_df['market']))
        
        # VCP 필터링 및 Top 10 선정
        today = datetime.now().strftime('%Y-%m-%d')
        signals = []
        
        for _, row in open_signals.iterrows():
            score = float(row['score']) if pd.notna(row['score']) else 0
            contraction = float(row['contraction_ratio']) if pd.notna(row['contraction_ratio']) else 1
            foreign_5d = int(row['foreign_5d']) if pd.notna(row['foreign_5d']) else 0
            inst_5d = int(row['inst_5d']) if pd.notna(row['inst_5d']) else 0
            signal_date = row['signal_date']
            
            if contraction > 0.8 or (foreign_5d < 0 and inst_5d < 0) or score < 20:
                continue
            
            contraction_score = (1 - contraction) * 100
            supply_score = min((foreign_5d + inst_5d) / 100000, 30)
            today_bonus = 10 if signal_date == today else 0
            final_score = (score * 0.4) + (contraction_score * 0.3) + (supply_score * 0.2 * 10) + today_bonus
            
            signals.append({
                'ticker': row['ticker'],
                'name': stock_names.get(row['ticker'], ''),
                'market': stock_markets.get(row['ticker'], ''),
                'score': round(score, 1),
                'contraction_ratio': round(contraction, 2),
                'foreign_5d': foreign_5d,
                'inst_5d': inst_5d,
                'entry_price': round(row['entry_price'], 0) if pd.notna(row['entry_price']) else 0,
                'final_score': round(final_score, 1)
            })
        
        # Top 10
        top10 = sorted(signals, key=lambda x: x['final_score'], reverse=True)[:10]
        
        # AI 분석 수행
        result = generate_ai_recommendations(top10)
        
        # 결과에 시그널 날짜 추가
        result['signal_date'] = latest_signal_date
        
        # 파일에 저장
        os.makedirs(os.path.dirname(KR_AI_ANALYSIS_FILE), exist_ok=True)
        
        # 1. 최신 분석 파일
        with open(KR_AI_ANALYSIS_FILE, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        
        # 2. 히스토리 파일
        os.makedirs(KR_HISTORY_DIR, exist_ok=True)
        history_file = f"{KR_HISTORY_DIR}/kr_ai_analysis_{latest_signal_date}.json"
        with open(history_file, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        
        print(f"✅ AI analysis saved to {KR_AI_ANALYSIS_FILE}")
        
        return jsonify(result)
        
    except Exception as e:
        print(f"KR AI Analysis error: {e}")
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/stock-chart/<ticker>')
def get_kr_stock_chart(ticker):
    """종목 차트 데이터 조회"""
    try:
        ticker = str(ticker).zfill(6)
        period = request.args.get('period', '6mo')
        
        # 로컬 데이터 먼저 확인
        if os.path.exists(KR_DAILY_PRICES_FILE):
            df = pd.read_csv(KR_DAILY_PRICES_FILE, low_memory=False)
            df['ticker'] = df['ticker'].astype(str).str.zfill(6)
            ticker_data = df[df['ticker'] == ticker].copy()
            
            if not ticker_data.empty:
                ticker_data['date'] = pd.to_datetime(ticker_data['date'])
                ticker_data = ticker_data.sort_values('date')
                
                # 기간 필터링
                if period == '1mo':
                    days = 30
                elif period == '3mo':
                    days = 90
                elif period == '6mo':
                    days = 180
                elif period == '1y':
                    days = 365
                else:
                    days = 180
                
                from datetime import timedelta
                cutoff = datetime.now() - timedelta(days=days)
                ticker_data = ticker_data[ticker_data['date'] >= cutoff]
                
                price_col = 'close' if 'close' in ticker_data.columns else 'current_price'
                
                chart_data = []
                for _, row in ticker_data.iterrows():
                    chart_data.append({
                        'date': row['date'].strftime('%Y-%m-%d'),
                        'open': row.get('open', row[price_col]),
                        'high': row.get('high', row[price_col]),
                        'low': row.get('low', row[price_col]),
                        'close': row[price_col],
                        'volume': row.get('volume', 0)
                    })
                
                return jsonify({
                    'ticker': ticker,
                    'data': chart_data,
                    'count': len(chart_data)
                })
        
        # 로컬 데이터 없으면 yfinance 사용
        import yfinance as yf
        yahoo_ticker = f"{ticker}.KS"
        
        stock = yf.Ticker(yahoo_ticker)
        hist = stock.history(period=period)
        
        if hist.empty:
            # KOSDAQ 시도
            yahoo_ticker = f"{ticker}.KQ"
            stock = yf.Ticker(yahoo_ticker)
            hist = stock.history(period=period)
        
        if hist.empty:
            return jsonify({'error': 'No data found', 'ticker': ticker}), 404
        
        chart_data = []
        for date, row in hist.iterrows():
            chart_data.append({
                'date': date.strftime('%Y-%m-%d'),
                'open': round(row['Open'], 0),
                'high': round(row['High'], 0),
                'low': round(row['Low'], 0),
                'close': round(row['Close'], 0),
                'volume': int(row['Volume'])
            })
        
        return jsonify({
            'ticker': ticker,
            'data': chart_data,
            'count': len(chart_data)
        })
        
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/ai-summary/<ticker>')
def get_kr_ai_summary(ticker):
    """개별 종목 AI 분석 요약"""
    try:
        ticker = str(ticker).zfill(6)
        
        # 캐시된 분석 결과에서 해당 종목 찾기
        if os.path.exists(KR_AI_ANALYSIS_FILE):
            with open(KR_AI_ANALYSIS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            for signal in data.get('signals', []):
                if signal.get('ticker') == ticker:
                    return jsonify({
                        'ticker': ticker,
                        'name': signal.get('name', ''),
                        'gpt_recommendation': signal.get('gpt_recommendation', {}),
                        'gemini_recommendation': signal.get('gemini_recommendation', {}),
                        'news': signal.get('news', []),
                        'fundamentals': signal.get('fundamentals', {}),
                        'score': signal.get('score', 0),
                        'current_price': signal.get('current_price', 0),
                        'return_pct': signal.get('return_pct', 0)
                    })
        
        return jsonify({'error': f'No analysis found for {ticker}'}), 404
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/ai-history-dates')
def get_kr_ai_history_dates():
    """Get list of available KR AI analysis history dates"""
    try:
        if not os.path.exists(KR_HISTORY_DIR):
            return jsonify({'dates': []})
        
        dates = []
        for filename in os.listdir(KR_HISTORY_DIR):
            if filename.startswith('kr_ai_analysis_') and filename.endswith('.json'):
                date = filename.replace('kr_ai_analysis_', '').replace('.json', '')
                dates.append(date)
        
        dates.sort(reverse=True)
        
        return jsonify({
            'dates': dates,
            'count': len(dates)
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/ai-history/<date>')
def get_kr_ai_history(date):
    """Get KR AI analysis for a specific date"""
    try:
        history_file = f'{KR_HISTORY_DIR}/kr_ai_analysis_{date}.json'
        
        if not os.path.exists(history_file):
            return jsonify({'error': f'No analysis found for {date}'}), 404
        
        with open(history_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        return jsonify(data)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/cumulative-return')
def get_kr_cumulative_return():
    """Calculate cumulative return for KR signals portfolio"""
    try:
        if not os.path.exists(KR_SIGNALS_FILE):
            return jsonify({'error': 'No signals file'}), 404
        
        df = pd.read_csv(KR_SIGNALS_FILE, encoding='utf-8-sig')
        df['ticker'] = df['ticker'].astype(str).str.zfill(6)
        
        open_signals = df[df['status'] == 'OPEN']
        
        returns = []
        for _, row in open_signals.iterrows():
            entry = row['entry_price']
            ticker = row['ticker']
            
            try:
                from kr_market.kr_ai_analyzer import fetch_current_price
                current = fetch_current_price(ticker)
                if current > 0 and entry > 0:
                    ret = ((current - entry) / entry) * 100
                    returns.append({
                        'ticker': ticker,
                        'return_pct': round(ret, 2)
                    })
            except:
                pass
        
        if returns:
            avg_return = sum(r['return_pct'] for r in returns) / len(returns)
            winners = len([r for r in returns if r['return_pct'] > 0])
            losers = len([r for r in returns if r['return_pct'] <= 0])
            win_rate = (winners / len(returns)) * 100 if returns else 0
        else:
            avg_return = 0
            win_rate = 0
            winners = 0
            losers = 0
        
        return jsonify({
            'cumulative_return': round(avg_return, 2),
            'win_rate': round(win_rate, 1),
            'winners': winners,
            'losers': losers,
            'total_positions': len(returns),
            'positions': returns
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/performance')
def get_kr_performance():
    """Get signal performance metrics"""
    try:
        from kr_market.signal_tracker import SignalTracker
        
        tracker = SignalTracker(data_dir='kr_market')
        report = tracker.get_performance_report()
        
        return jsonify(report)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/market-gate')
def get_kr_market_gate():
    """Get KR market condition gate status"""
    try:
        from kr_market.market_gate import get_market_status
        
        status = get_market_status()
        
        return jsonify({
            'status': status.get('status', 'UNKNOWN'),
            'kospi': status.get('kospi', {}),
            'kosdaq': status.get('kosdaq', {}),
            'usd_krw': status.get('usd_krw', 0),
            'foreign_net': status.get('foreign_net', 0),
            'gate_score': status.get('gate_score', 0),
            'recommendation': status.get('recommendation', ''),
            'generated_at': datetime.now().isoformat()
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/search')
def search_kr_stocks():
    """종목 검색 API"""
    try:
        query = request.args.get('q', '').strip()
        if not query:
            return jsonify({'results': []})
        
        if not os.path.exists(KR_STOCKS_FILE):
            return jsonify({'error': 'Stock list not found'}), 404
        
        df = pd.read_csv(KR_STOCKS_FILE, encoding='utf-8-sig', dtype={'ticker': str})
        df['ticker'] = df['ticker'].astype(str).str.zfill(6)
        
        # 티커 또는 이름으로 검색
        query_lower = query.lower()
        matches = df[
            (df['ticker'].str.contains(query, na=False)) |
            (df['name'].str.lower().str.contains(query_lower, na=False))
        ].head(20)
        
        results = []
        for _, row in matches.iterrows():
            results.append({
                'ticker': row['ticker'],
                'name': row['name'],
                'market': row.get('market', '')
            })
        
        return jsonify({
            'results': results,
            'count': len(results)
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/kr/vcp-scan')
def run_kr_vcp_scan():
    """VCP 스캔 실행"""
    try:
        from kr_market.signal_tracker import SignalTracker
        
        tracker = SignalTracker(data_dir='kr_market')
        signals = tracker.scan_today_signals()
        
        return jsonify({
            'message': f'스캔 완료: {len(signals)}개 시그널 발견',
            'count': len(signals),
            'signals': signals.to_dict('records') if not signals.empty else []
        })
        
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============================================================================
# Error Handlers
# ============================================================================
@app.errorhandler(500)
def internal_error(error):
    return jsonify({
        'status': 'error',
        'message': 'Internal server error',
        'details': str(error)
    }), 500

@app.errorhandler(404)
def not_found(error):
    return jsonify({
        'status': 'error',
        'message': 'Endpoint not found'
    }), 404


# ============================================================================
# Main Entry Point
# ============================================================================
if __name__ == '__main__':
    # Create necessary directories
    os.makedirs('kr_market/data', exist_ok=True)
    os.makedirs('kr_market/data/history', exist_ok=True)
    os.makedirs('templates', exist_ok=True)
    
    # Start background scheduler
    start_kr_price_scheduler()
    
    # Start Flask server
    port = int(os.getenv('FLASK_PORT', 5001))
    debug = os.getenv('FLASK_DEBUG', 'true').lower() == 'true'
    
    print(f"🚀 Flask Server Starting on port {port}...")
    app.run(debug=debug, host='127.0.0.1', port=port)
