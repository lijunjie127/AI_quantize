"""
数据基础设施层 (Data Infrastructure)
职责：不管上层策略怎么变，这层只负责把市场上最原始的数据（量价、财报、分红等）抓下来，洗干净，存入本地数据库。
监控设计：建立一个 data_log 表。每天下载完后，自动比对数据库中最新日期是否等于当天日期。如果缺少数据，自动触发报警并启动重试机制。
"""

import sqlite3
import pandas as pd
import yfinance as yf
from datetime import datetime, timedelta
import logging
from typing import List, Dict, Optional
import time

class DataInfrastructureLayer:
    def __init__(self, db_path: str = "trading_data.db"):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.setup_database()
        self.logger = logging.getLogger(__name__)

    def setup_database(self):
        """初始化数据库表"""
        cursor = self.conn.cursor()

        # 创建数据日志表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS data_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                date DATE NOT NULL,
                download_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                status TEXT NOT NULL,
                error_message TEXT,
                data_points_count INTEGER
            )
        ''')

        # 创建股价数据表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_price_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                date DATE NOT NULL,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume BIGINT,
                adjusted_close REAL,
                UNIQUE(symbol, date)
            )
        ''')

        # 创建财务数据表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS financial_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                report_date DATE NOT NULL,
                revenue REAL,
                net_income REAL,
                eps REAL,
                pe_ratio REAL,
                dividend_yield REAL,
                UNIQUE(symbol, report_date)
            )
        ''')

        self.conn.commit()

    def fetch_raw_data(self, symbols: List[str], start_date: str, end_date: str = None) -> Dict[str, pd.DataFrame]:
        """获取原始市场数据"""
        if end_date is None:
            end_date = datetime.now().strftime('%Y-%m-%d')

        raw_data = {}
        for symbol in symbols:
            try:
                ticker = yf.Ticker(symbol)

                # 获取历史价格数据
                hist_data = ticker.history(start=start_date, end=end_date)

                # 获取财务数据
                try:
                    financials = ticker.financials
                    balance_sheet = ticker.balance_sheet
                    cash_flow = ticker.cashflow
                except Exception as e:
                    self.logger.warning(f"Could not fetch financials for {symbol}: {e}")
                    financials = None

                raw_data[symbol] = {
                    'price_data': hist_data,
                    'financial_data': financials
                }

                # 记录下载日志
                self._log_download_status(symbol, len(hist_data) if not hist_data.empty else 0, "SUCCESS")

            except Exception as e:
                self.logger.error(f"Error fetching data for {symbol}: {e}")
                self._log_download_status(symbol, 0, "ERROR", str(e))

        return raw_data

    def _log_download_status(self, symbol: str, count: int, status: str, error_msg: str = None):
        """记录数据下载状态"""
        cursor = self.conn.cursor()
        cursor.execute('''
            INSERT INTO data_log (symbol, date, status, error_message, data_points_count)
            VALUES (?, ?, ?, ?, ?)
        ''', (symbol, datetime.now().date(), status, error_msg, count))
        self.conn.commit()

    def clean_and_store_data(self, raw_data: Dict[str, dict]):
        """清洗并存储数据"""
        for symbol, data in raw_data.items():
            if 'price_data' in data and not data['price_data'].empty:
                price_df = data['price_data']

                # 清洗价格数据
                price_df_cleaned = self._clean_price_data(price_df)

                # 存储到数据库
                self._store_price_data(symbol, price_df_cleaned)

            if 'financial_data' in data and data['financial_data'] is not None:
                financial_df = data['financial_data']

                # 清洗财务数据
                financial_df_cleaned = self._clean_financial_data(financial_df)

                # 存储到数据库
                self._store_financial_data(symbol, financial_df_cleaned)

    def _clean_price_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """清洗价格数据"""
        # 处理缺失值
        df_cleaned = df.copy()

        # 使用最现代的pandas语法进行前向填充和后向填充
        df_cleaned = df_cleaned.ffill().bfill()

        # 检查异常值（比如价格为负数）
        numeric_columns = ['Open', 'High', 'Low', 'Close', 'Adj Close']
        for col in numeric_columns:
            if col in df_cleaned.columns:
                df_cleaned = df_cleaned[df_cleaned[col] >= 0]  # 移除负值

        return df_cleaned

    def _clean_financial_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """清洗财务数据"""
        # 这里可以根据实际财务数据结构进行清洗
        df_cleaned = df.copy()

        # 假设财务数据是按季度或年度的DataFrame
        # 将列索引转换为日期
        if df_cleaned.index.name != 'Date':
            df_cleaned.index.name = 'Date'

        return df_cleaned

    def _store_price_data(self, symbol: str, df: pd.DataFrame):
        """存储价格数据到数据库"""
        records = []
        for date, row in df.iterrows():
            record = (
                symbol,
                date.strftime('%Y-%m-%d') if hasattr(date, 'strftime') else str(date),
                float(row.get('Open', 0)),
                float(row.get('High', 0)),
                float(row.get('Low', 0)),
                float(row.get('Close', 0)),
                int(row.get('Volume', 0)) if pd.notna(row.get('Volume', 0)) else 0,
                float(row.get('Adj Close', 0))
            )
            records.append(record)

        cursor = self.conn.cursor()
        cursor.executemany('''
            INSERT OR REPLACE INTO stock_price_data
            (symbol, date, open, high, low, close, volume, adjusted_close)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', records)
        self.conn.commit()

    def _store_financial_data(self, symbol: str, df: pd.DataFrame):
        """存储财务数据到数据库"""
        # 实现财务数据存储逻辑
        pass

    def check_data_completeness(self) -> bool:
        """检查数据完整性"""
        cursor = self.conn.cursor()

        # 获取最新的数据日期
        cursor.execute("SELECT MAX(date) FROM stock_price_data")
        latest_date_str = cursor.fetchone()[0]

        if latest_date_str is None:
            self.logger.warning("No data found in database")
            return False

        latest_date = datetime.strptime(latest_date_str, '%Y-%m-%d').date()
        today = datetime.now().date()

        # 如果不是今天的数据，则可能缺少数据
        if latest_date < today:
            # 检查昨天是否有数据（避免周末和节假日问题）
            yesterday = today - timedelta(days=1)
            if latest_date < yesterday:
                self.logger.warning(f"Missing recent data. Latest data date: {latest_date}, Today: {today}")
                return False

        return True

    def retry_missing_data(self, symbols: List[str], days_back: int = 7):
        """重试下载缺失的数据"""
        for symbol in symbols:
            start_date = (datetime.now() - timedelta(days=days_back)).strftime('%Y-%m-%d')
            end_date = datetime.now().strftime('%Y-%m-%d')

            self.logger.info(f"Retrying download for {symbol} from {start_date} to {end_date}")

            try:
                # 简化重试逻辑
                raw_data = self.fetch_raw_data([symbol], start_date, end_date)
                self.clean_and_store_data(raw_data)

                # 验证重试结果
                if self.check_data_completeness():
                    self.logger.info(f"Retry successful for {symbol}")
                else:
                    self.logger.error(f"Retry failed for {symbol}")

            except Exception as e:
                self.logger.error(f"Retry failed for {symbol}: {e}")

    def close(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()