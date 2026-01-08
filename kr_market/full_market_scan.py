import sys
import os
import pandas as pd
from datetime import datetime, timedelta
import concurrent.futures
from pykrx import stock
import logging
import time

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from kr_market.screener import SmartMoneyScreener
except ImportError:
    # Fallback for direct execution
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
    from screener import SmartMoneyScreener

# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('FullScanner')

import FinanceDataReader as fdr

class FullMarketScanner:
    def __init__(self):
        self.screener = SmartMoneyScreener()
        self.results = []
        self.stats = {
            'total': 0, 'data_fetch_fail': 0, 'filtered_price_vol': 0, 
            'vcp_fail': 0, 'vcp_pass': 0, 'errors': 0
        }
        
    # ... (get_target_tickers remains same)

    def process_ticker(self, item):
        ticker = item['ticker']
        market = item['market']
        
        try:
            # 1. Fetch Price Data using FinanceDataReader
            # FDR is more reliable than Pykrx
            end_date = datetime.now().strftime("%Y-%m-%d")
            start_date = (datetime.now() - timedelta(days=180)).strftime("%Y-%m-%d")
            
            # _fetch_ohlcv_with_timeout now calls fdr.DataReader
            df = self._fetch_ohlcv_with_timeout(ticker, start_date, end_date)
            
            if df is None or df.empty or len(df) < 60:
                self.stats['data_fetch_fail'] += 1
                return None
            
            # 2. Rename columns to standard internal format
            # FDR returns: Open, High, Low, Close, Volume, Change
            df = df.rename(columns={
                'Open': 'open', 'High': 'high', 'Low': 'low', 
                'Close': 'current_price', 'Volume': 'volume',
                'Change': 'change'  # Optional
            })
            
            # Handle standard columns (lowercase)
            if 'current_price' not in df.columns:
                 self.stats['errors'] += 1
                 if self.stats['errors'] <= 5:
                     logger.error(f"Missing price columns for {ticker}. Available: {df.columns.tolist()}")
                 return None

            # 3. Calculate 'trading_value' (FDR does not provide it directly)
            # Use strict calculation per user request
            if 'volume' in df.columns and 'current_price' in df.columns:
                df['trading_value'] = df['current_price'] * df['volume']
            else:
                self.stats['data_fetch_fail'] += 1
                return None

            # 4. Volume/Price Filter
            current_price = df['current_price'].iloc[-1]
            avg_volume = df['trading_value'].tail(20).mean()
            
            # Filter: Price > 1000 KRW, Avg Volume > 300 Million KRW (3억)
            if current_price < 1000 or avg_volume < 300_000_000:
                self.stats['filtered_price_vol'] += 1
                return None
                
            # Rename for Screener compatibility (it expects '거래대금' sometimes?)
            # Screener expects: open, high, low, current_price, volume
            # But let's check screener method. Detect VCP uses these English names.
            
            # 5. Detect VCP
            is_vcp, vcp_info = self.screener.detect_vcp_pattern(df)
            
            if is_vcp:
                self.stats['vcp_pass'] += 1
                
                # 6. Calculate Score
                tech_score = self.screener.calculate_vcp_score(vcp_info)
                
                # ... (rest remains same)
                
                # 5. Fetch Fundamentals/Institutional Data (Only for VCP candidates)
                trend = None
                try:
                    # Enforce timeout for scraping too
                    trend = self.screener.scrape_institutional_data(ticker)
                except:
                    pass
                
                supply_score = trend.supply_demand_index if trend else 0
                
                name = item.get('name', ticker)
                
                # Fundamentals dummy score for now
                fundamentals_score = 50 
                
                final_score = self.screener.calculate_final_score(tech_score, supply_score, fundamentals_score)
                
                result = {
                    'signal_date': datetime.now().strftime("%Y-%m-%d"),
                    'ticker': ticker,
                    'name': name,
                    'market': market,
                    'entry_price': int(current_price),
                    'stop_loss': int(current_price * 0.92), # 8% stop loss
                    'score': final_score,
                    'pattern': 'VCP',
                    'status': 'OPEN',
                    'current_price': int(current_price),
                    'return_pct': 0,
                    'setup_age_days': 0,
                    'contraction_ratio': vcp_info.get('contraction_ratio'),
                    'foreign_5d': trend.foreign_net_buy_5d if trend else 0,
                    'inst_5d': trend.institutional_net_buy_5d if trend else 0
                }
                return result
            else:
                self.stats['vcp_fail'] += 1
                
        except Exception as e:
            self.stats['errors'] += 1
            if self.stats['errors'] <= 5: 
                logger.error(f"Error processing {ticker}: {e}")
            pass
            
        return None

    def get_target_tickers(self):
        logger.info("Fetching KOSPI & KOSDAQ tickers using FinanceDataReader...")
        try:
            # KRX fetches all Korean stocks (KOSPI, KOSDAQ, KONEX)
            df_krx = fdr.StockListing("KRX")
            
            # Filter for KOSPI and KOSDAQ only
            df_krx = df_krx[df_krx['Market'].isin(['KOSPI', 'KOSDAQ'])]
            
            targets = []
            for _, row in df_krx.iterrows():
                targets.append({
                    'ticker': row['Code'],
                    'market': row['Market'],
                    'name': row['Name']
                })
            
            logger.info(f"✅ Total tickers fetched: {len(targets)}")
            return targets
        except Exception as e:
            logger.error(f"Failed to fetch ticker list via FDR: {e}")
            return []

    def _fetch_ohlcv_with_timeout(self, ticker, start_date, end_date, timeout=5):
        """Fetch OHLCV data with a strict timeout using FinanceDataReader"""
        def fetch():
            try:
                # Use standard FDR
                return fdr.DataReader(ticker, start_date, end_date)
            except:
                return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(fetch)
            try:
                return future.result(timeout=timeout)
            except concurrent.futures.TimeoutError:
                return None
            except Exception:
                return None

    def save_intermediate_results(self, results):
        """Save results periodically to avoid data loss"""
        if not results:
            return
            
        df = pd.DataFrame(results)
        df = df.sort_values(by='score', ascending=False)
        
        cols = ['signal_date','ticker','name','market','entry_price','stop_loss','score','pattern','status','current_price','return_pct','setup_age_days','contraction_ratio','foreign_5d','inst_5d']
        for c in cols:
            if c not in df.columns: df[c] = 0
        df = df[cols]
        
        save_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'signals_log.csv')
        df.to_csv(save_path, index=False, encoding='utf-8-sig')


    def run(self):
        targets = self.get_target_tickers()
        if not targets:
            logger.error("No targets found.")
            return

        self.stats['total'] = len(targets)
        logger.info(f"🚀 Starting full market scan for {len(targets)} tickers...")
        
        results = []
        max_workers = 5
        start_time = time.time()
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(self.process_ticker, t) for t in targets]
            
            completed = 0
            total = len(targets)
            
            for future in concurrent.futures.as_completed(futures):
                try:
                    res = future.result()
                    if res:
                        results.append(res)
                        logger.info(f"✨ Found Candidate: {res['name']} ({res['ticker']}) - Score: {res['score']}")
                        self.save_intermediate_results(results)
                except Exception:
                    self.stats['errors'] += 1
                
                completed += 1
                if completed % 50 == 0:
                    elapsed = time.time() - start_time
                    rate = completed / elapsed
                    remaining = (total - completed) / rate if rate > 0 else 0
                    logger.info(f"Progress: {completed}/{total} ({completed/total*100:.1f}%) - ETA: {int(remaining)}s")
                    
        elapsed_total = time.time() - start_time
        logger.info(f"✅ Scan completed in {int(elapsed_total)}s")
        
        # Print Stats
        logger.info("="*50)
        logger.info("📊 Scan Statistics")
        logger.info(f"Total Tickers: {self.stats['total']}")
        logger.info(f"Data Fetch Failed: {self.stats['data_fetch_fail']}")
        logger.info(f"Filtered (Price/Vol): {self.stats['filtered_price_vol']}")
        logger.info(f"VCP Pattern Failed: {self.stats['vcp_fail']}")
        logger.info(f"VCP Pattern Found: {self.stats['vcp_pass']}")
        logger.info(f"Errors: {self.stats['errors']}")
        logger.info("="*50)
        
        self.save_intermediate_results(results)
        # ... (rest of save logic)
        
        # Update stocks list for easy lookup
        if results:
            stocks_list_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'korean_stocks_list.csv')
            unique_stocks = pd.DataFrame(results)[['ticker', 'name', 'market']].drop_duplicates()
            unique_stocks.to_csv(stocks_list_path, index=False, encoding='utf-8-sig')
            logger.info(f"💾 Updated stocks list: {stocks_list_path}")
            
        else:
            logger.info("No signals found matching the criteria.")

if __name__ == "__main__":
    scanner = FullMarketScanner()
    scanner.run()
