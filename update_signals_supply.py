import pandas as pd
import os
import sys
from kr_market.screener import SmartMoneyScreener
import logging
import concurrent.futures

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SupplyUpdater")

def update_supply_data():
    signals_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kr_market', 'signals_log.csv')
    if not os.path.exists(signals_path):
        logger.error("No signals_log.csv found.")
        return

    df = pd.read_csv(signals_path)
    logger.info(f"Loaded {len(df)} signals.")
    
    screener = SmartMoneyScreener()
    
    def process_ticker(row):
        try:
            ticker = str(row['ticker']).zfill(6) # Ensure 6 digits
            trend = screener.scrape_institutional_data(ticker)
            if trend:
                return {
                    'index': row.name,
                    'foreign_5d': trend.foreign_net_buy_5d,
                    'inst_5d': trend.institutional_net_buy_5d
                }
        except Exception as e:
            logger.error(f"Error {ticker}: {e}")
        return None

    updates = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(process_ticker, row) for i, row in df.iterrows()]
        for future in concurrent.futures.as_completed(futures):
            res = future.result()
            if res:
                updates.append(res)
                
    # Apply updates
    for up in updates:
        idx = up['index']
        df.at[idx, 'foreign_5d'] = up['foreign_5d']
        df.at[idx, 'inst_5d'] = up['inst_5d']
        logger.info(f"Updated {df.at[idx, 'name']} ({df.at[idx, 'ticker']}): Foreign={up['foreign_5d']}, Inst={up['inst_5d']}")

    df.to_csv(signals_path, index=False, encoding='utf-8-sig')
    logger.info("✅ Saved updated signals_log.csv")

if __name__ == "__main__":
    update_supply_data()
