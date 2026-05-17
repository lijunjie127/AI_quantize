"""
因子与特征工程层 (Factor Engineering)
职责：从数据库读取原始数据，加工成策略看得懂的输入。比如把价格加工成"5日均价"，把成交量加工成"换手率"。
监控设计：由于股票停牌或新股上市会导致因子算出来是空值（NaN），需要设计一个因子看板。一旦某个因子的缺失率超过 5%，立即发出预警，防止脏数据带入下一层。
"""

import sqlite3
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import logging
from datetime import datetime, timedelta
from scipy import stats

class FactorEngineeringLayer:
    def __init__(self, db_path: str = "trading_data.db"):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.logger = logging.getLogger(__name__)
        self.factor_monitor = FactorMonitor()

    def calculate_factors(self, symbols: List[str], start_date: str, end_date: str = None) -> Dict[str, pd.DataFrame]:
        """计算各种技术因子"""
        if end_date is None:
            end_date = datetime.now().strftime('%Y-%m-%d')

        factors_dict = {}

        for symbol in symbols:
            # 获取原始数据
            raw_data = self._fetch_price_data(symbol, start_date, end_date)

            if raw_data.empty:
                self.logger.warning(f"No data found for {symbol}")
                continue

            # 计算各种因子
            factors_df = self._compute_technical_factors(raw_data)

            # 添加质量控制标记
            factors_df = self._quality_control_check(factors_df)

            factors_dict[symbol] = factors_df

        return factors_dict

    def _fetch_price_data(self, symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
        """从数据库获取价格数据"""
        query = """
        SELECT date, open, high, low, close, volume, adjusted_close
        FROM stock_price_data
        WHERE symbol = ? AND date BETWEEN ? AND ?
        ORDER BY date
        """

        df = pd.read_sql_query(query, self.conn, params=(symbol, start_date, end_date))

        if not df.empty:
            df['date'] = pd.to_datetime(df['date'])
            df.set_index('date', inplace=True)

        return df

    def _compute_technical_factors(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算技术因子"""
        factors_df = df.copy()

        # 价格相关因子
        factors_df['ma_5'] = factors_df['close'].rolling(window=5).mean()
        factors_df['ma_10'] = factors_df['close'].rolling(window=10).mean()
        factors_df['ma_20'] = factors_df['close'].rolling(window=20).mean()
        factors_df['ma_60'] = factors_df['close'].rolling(window=60).mean()

        # 价格变化因子
        factors_df['price_change_pct'] = factors_df['close'].pct_change()
        factors_df['high_low_pct'] = (df['high'] - df['low']) / df['close']
        factors_df['volatility'] = factors_df['price_change_pct'].rolling(window=20).std()

        # 动量因子
        factors_df['rsi'] = self._calculate_rsi(factors_df['close'], 14)
        factors_df['macd'], factors_df['signal_line'] = self._calculate_macd(factors_df['close'])

        # 成交量因子
        factors_df['volume_ma_5'] = factors_df['volume'].rolling(window=5).mean()
        factors_df['volume_ratio'] = factors_df['volume'] / factors_df['volume_ma_5']
        factors_df['turnover_rate'] = self._calculate_turnover_rate(factors_df['volume'])

        # 波动率因子
        factors_df['bb_upper'], factors_df['bb_lower'] = self._calculate_bollinger_bands(factors_df['close'])
        factors_df['bb_position'] = (factors_df['close'] - factors_df['bb_lower']) / (factors_df['bb_upper'] - factors_df['bb_lower'])

        # 趋势因子
        factors_df['ema_12'] = factors_df['close'].ewm(span=12).mean()
        factors_df['ema_26'] = factors_df['close'].ewm(span=26).mean()
        factors_df['dmi'] = self._calculate_dmi(factors_df)

        return factors_df

    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> pd.Series:
        """计算相对强弱指标RSI"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        return rsi

    def _calculate_macd(self, prices: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[pd.Series, pd.Series]:
        """计算MACD"""
        ema_fast = prices.ewm(span=fast).mean()
        ema_slow = prices.ewm(span=slow).mean()
        macd = ema_fast - ema_slow
        signal_line = macd.ewm(span=signal).mean()
        return macd, signal_line

    def _calculate_turnover_rate(self, volumes: pd.Series, shares_outstanding: float = 1000000000) -> pd.Series:
        """计算换手率（假设流通股数）"""
        # 这里使用假定的流通股数，实际应用中应使用真实数据
        turnover_rate = volumes / shares_outstanding
        return turnover_rate

    def _calculate_bollinger_bands(self, prices: pd.Series, period: int = 20, num_std: int = 2) -> Tuple[pd.Series, pd.Series]:
        """计算布林带"""
        ma = prices.rolling(window=period).mean()
        std = prices.rolling(window=period).std()
        upper_band = ma + (std * num_std)
        lower_band = ma - (std * num_std)
        return upper_band, lower_band

    def _calculate_dmi(self, df: pd.DataFrame) -> pd.Series:
        """计算方向性移动指数DMI"""
        high = df['high']
        low = df['low']
        close = df['close']

        # 计算真实波幅
        tr1 = high - low
        tr2 = abs(high - close.shift())
        tr3 = abs(low - close.shift())
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

        # 计算方向性运动
        hd = high - high.shift()
        ld = low.shift() - low

        pdm = np.where((hd > 0) & (hd > ld), hd, 0)
        ndm = np.where((ld > 0) & (ld > hd), ld, 0)

        tr_14 = tr.rolling(window=14).sum()
        pdm_14 = pd.Series(pdm).rolling(window=14).sum()
        ndm_14 = pd.Series(ndm).rolling(window=14).sum()

        di_pos = (pdm_14 / tr_14) * 100
        di_neg = (ndm_14 / tr_14) * 100

        dmi = abs(di_pos - di_neg) / (di_pos + di_neg) * 100
        return pd.Series(dmi, index=df.index)

    def _quality_control_check(self, factors_df: pd.DataFrame) -> pd.DataFrame:
        """质量控制检查"""
        # 标记每个因子的缺失情况
        for col in factors_df.columns:
            if col not in ['open', 'high', 'low', 'close', 'volume', 'adjusted_close']:  # 排除原始价格数据
                missing_col_name = f"{col}_missing"
                factors_df[missing_col_name] = factors_df[col].isna().astype(int)

        return factors_df

    def calculate_factor_quality_metrics(self, factors_dict: Dict[str, pd.DataFrame]) -> Dict[str, Dict[str, float]]:
        """计算因子质量指标"""
        quality_metrics = {}

        for symbol, df in factors_dict.items():
            quality_metrics[symbol] = {}

            # 找出所有因子列（排除原始价格数据和缺失标记）
            factor_cols = [col for col in df.columns
                          if col not in ['open', 'high', 'low', 'close', 'volume', 'adjusted_close']
                          and not col.endswith('_missing')]

            for factor in factor_cols:
                missing_rate = df[factor].isna().mean()
                quality_metrics[symbol][factor] = missing_rate

        return quality_metrics

    def run_factor_monitoring(self, factors_dict: Dict[str, pd.DataFrame]) -> List[str]:
        """运行因子监控，返回需要警报的因子列表"""
        alerts = []
        quality_metrics = self.calculate_factor_quality_metrics(factors_dict)

        for symbol, factors in quality_metrics.items():
            for factor_name, missing_rate in factors.items():
                if missing_rate > 0.05:  # 缺失率超过5%
                    alert_msg = f"ALERT: Factor {factor_name} for {symbol} has missing rate {missing_rate:.2%} > 5%"
                    alerts.append(alert_msg)
                    self.logger.warning(alert_msg)

        return alerts

    def get_clean_factors_for_strategy(self, symbols: List[str], start_date: str, end_date: str = None) -> Dict[str, pd.DataFrame]:
        """获取经过清洗的因子供策略层使用"""
        factors_dict = self.calculate_factors(symbols, start_date, end_date)

        # 运行监控检查
        alerts = self.run_factor_monitoring(factors_dict)

        if alerts:
            self.logger.error(f"Factor quality issues detected: {len(alerts)} alerts")
            # 在实际应用中，这里可能会暂停策略运行直到问题解决

        # 返回过滤掉缺失过多的因子的数据
        cleaned_factors = {}
        for symbol, df in factors_dict.items():
            # 保留最近的数据点，移除所有因子都缺失的情况
            cleaned_df = df.dropna(subset=[col for col in df.columns if not col.endswith('_missing')], how='all')
            cleaned_factors[symbol] = cleaned_df

        return cleaned_factors


class FactorMonitor:
    """因子监控器"""

    def __init__(self):
        self.factor_stats = {}
        self.alert_threshold = 0.05  # 5%缺失率阈值

    def update_factor_statistics(self, factor_name: str, missing_rate: float):
        """更新因子统计信息"""
        if factor_name not in self.factor_stats:
            self.factor_stats[factor_name] = {'history': []}

        self.factor_stats[factor_name]['history'].append({
            'timestamp': datetime.now(),
            'missing_rate': missing_rate
        })

        # 只保留最近100条记录
        if len(self.factor_stats[factor_name]['history']) > 100:
            self.factor_stats[factor_name]['history'] = self.factor_stats[factor_name]['history'][-100:]

    def get_factor_trend(self, factor_name: str) -> str:
        """获取因子趋势分析"""
        if factor_name not in self.factor_stats or len(self.factor_stats[factor_name]['history']) < 2:
            return "Insufficient data"

        recent_stats = self.factor_stats[factor_name]['history'][-10:]  # 最近10次记录
        recent_rates = [stat['missing_rate'] for stat in recent_stats]

        # 使用线性回归判断趋势
        x = np.arange(len(recent_rates))
        slope, _, _, _, _ = stats.linregress(x, recent_rates)

        if slope > 0.01:
            return "Increasing trend"
        elif slope < -0.01:
            return "Decreasing trend"
        else:
            return "Stable"