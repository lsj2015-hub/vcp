"""
KR Market - Background Scheduler
백그라운드 가격 업데이트 스케줄러

기능:
1. 5분 간격 가격 업데이트
2. 시그널 성과 자동 추적
3. 일일 스캔 작업
"""
import os
import json
import time
import threading
from datetime import datetime
from typing import Optional
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class PriceScheduler:
    """가격 업데이트 스케줄러"""
    
    def __init__(self, data_dir: str = None):
        self.data_dir = data_dir or os.path.dirname(os.path.abspath(__file__))
        self.json_path = os.path.join(self.data_dir, 'data', 'kr_ai_analysis.json')
        self.running = False
        self.thread: Optional[threading.Thread] = None
        
        logger.info("✅ Price Scheduler 초기화 완료")
    
    def start(self):
        """스케줄러 시작"""
        if self.running:
            logger.warning("⚠️ 스케줄러가 이미 실행 중입니다")
            return
        
        self.running = True
        self.thread = threading.Thread(target=self._run_scheduler, daemon=True)
        self.thread.start()
        logger.info("⏰ KR Price Scheduler started (5min interval, 10s stagger)")
    
    def stop(self):
        """스케줄러 중지"""
        self.running = False
        logger.info("🛑 Price Scheduler 중지됨")
    
    def _run_scheduler(self):
        """스케줄러 메인 루프"""
        while self.running:
            try:
                self._update_prices()
                time.sleep(300)  # 5분 대기
            except Exception as e:
                logger.error(f"Scheduler error: {e}")
                time.sleep(60)
    
    def _update_prices(self):
        """가격 업데이트 실행"""
        if not os.path.exists(self.json_path):
            logger.info("📁 분석 파일이 없습니다. 스킵...")
            return
        
        try:
            with open(self.json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            signals = data.get('signals', [])
            if not signals:
                return
            
            from .kr_ai_analyzer import fetch_current_price
            
            updated_count = 0
            for signal in signals:
                ticker = signal.get('ticker')
                if not ticker:
                    continue
                
                try:
                    current_price = fetch_current_price(ticker)
                    
                    if current_price > 0:
                        entry = signal.get('entry_price', 0)
                        signal['current_price'] = current_price
                        if entry > 0:
                            signal['return_pct'] = round(
                                ((current_price - entry) / entry) * 100, 2
                            )
                        
                        logger.info(f"🔄 Updated price for {signal.get('name')} ({ticker}): {current_price}")
                        updated_count += 1
                    
                except Exception as e:
                    logger.warning(f"Error updating price for {ticker}: {e}")
                
                # 10초 대기 (API 과부하 방지)
                time.sleep(10)
            
            # 업데이트된 데이터 저장
            with open(self.json_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            
            logger.info(f"✅ Completed 5-min price update cycle ({updated_count} updated)")
            
        except Exception as e:
        except Exception as e:
            logger.error(f"Price update error: {e}")

    def _run_scheduler(self):
        """스케줄러 메인 루프 (가격 업데이트 + 일일 스캔)"""
        logger.info("⏰ Scheduler Loop Started")
        
        # 시작 시 스캔 누락 체크
        self._check_startup_scan()
        
        while self.running:
            try:
                now = datetime.now()
                
                # 1. 5분 간격 가격 업데이트
                if now.minute % 5 == 0:
                    self._update_prices()
                
                # 2. 일일 스캔 (매일 16:05 KST)
                if now.hour == 16 and now.minute == 5:
                    self._run_daily_scan()
                    time.sleep(60) # 1분 대기하여 중복 실행 방지
                
                time.sleep(60) # 1분마다 체크
                
            except Exception as e:
                logger.error(f"Scheduler error: {e}")
                time.sleep(60)

    def _check_startup_scan(self):
        """서버 시작 시 스캔 데이터 누락 확인"""
        try:
            now = datetime.now()
            # 오후 4시 10분 이후인데
            if now.hour * 60 + now.minute >= 16 * 60 + 10:
                signals_path = os.path.join(self.data_dir, 'signals_log.csv')
                
                should_scan = False
                if not os.path.exists(signals_path):
                    should_scan = True
                else:
                    # 파일은 있는데 오늘 날짜인지 확인
                    import pandas as pd
                    try:
                        df = pd.read_csv(signals_path)
                        if not df.empty and 'signal_date' in df.columns:
                            last_date = df['signal_date'].max()
                            today_str = now.strftime('%Y-%m-%d')
                            if last_date != today_str:
                                should_scan = True
                        else:
                            should_scan = True
                    except:
                        should_scan = True
                
                if should_scan:
                    logger.warning(f"⚠️ 오늘({now.strftime('%Y-%m-%d')}) 스캔 데이터가 없습니다. 즉시 스캔을 시작합니다.")
                    # 별도 스레드에서 실행하여 서버 부팅 차단 방지
                    threading.Thread(target=self._run_daily_scan).start()
                    
        except Exception as e:
            logger.error(f"Startup check error: {e}")

    def _run_daily_scan(self):
        """일일 전체 시장 스캔 실행"""
        import subprocess
        
        script_path = os.path.join(self.data_dir, 'full_market_scan.py')
        logger.info(f"🚀 Starting Daily Market Scan: {script_path}")
        
        try:
            # subprocess로 실행하여 메인 프로세스와 격리
            result = subprocess.run(
                ['python', script_path],
                capture_output=True,
                text=True,
                timeout=1200 # 20분 타임아웃
            )
            
            if result.returncode == 0:
                logger.info("✅ Daily Scan Completed Successfully")
            else:
                logger.error(f"❌ Daily Scan Failed: {result.stderr}")
                
        except subprocess.TimeoutExpired:
            logger.error("❌ Daily Scan Timed Out (20min limit)")
        except Exception as e:
            logger.error(f"❌ Daily Scan Execution Error: {e}")


def start_kr_price_scheduler(data_dir: str = None):
    """백그라운드 가격 스케줄러 시작 (레거시 호환)"""
    scheduler = PriceScheduler(data_dir)
    scheduler.start()
    return scheduler


# 전역 스케줄러 인스턴스
_scheduler_instance: Optional[PriceScheduler] = None


def get_scheduler() -> PriceScheduler:
    """전역 스케줄러 인스턴스 반환"""
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = PriceScheduler()
    return _scheduler_instance


if __name__ == '__main__':
    scheduler = PriceScheduler()
    scheduler.start()
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        scheduler.stop()
