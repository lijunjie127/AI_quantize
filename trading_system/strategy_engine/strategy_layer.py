"""
策略内核层 (Strategy Engine)
职责：这是策略的"大脑"，它只做一道选择题：输入今天的因子，输出每只股票的目标仓位（Target Position，例如：AAPL 20%，TSLA 0%）。
它不关心现在是回测还是实盘，它只输出数学结果。
监控设计：监控信号的发散度。如果策略平时每天换仓 2-3 只股票，今天突然要求卖出所有股票或买入 100 只股票，系统要限制该信号下发，等待人工确认。
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import logging
from datetime import datetime
from abc import ABC, abstractmethod

class StrategyEngine:
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.signal_monitor = SignalMonitor()
        self.portfolio_manager = PortfolioManager()

    def execute_strategy(self, factors_dict: Dict[str, pd.DataFrame]) -> Dict[str, float]:
        """
        执行策略，输入因子数据，输出目标仓位
        返回: {symbol: target_weight}
        """
        # 获取最新的因子数据
        latest_factors = self._get_latest_factors(factors_dict)

        # 执行具体策略
        target_positions = self._apply_trading_strategies(latest_factors)

        # 监控信号发散度
        signal_stats = self.signal_monitor.analyze_signal_distribution(target_positions)

        # 如果信号过于发散，限制信号下发
        if self.signal_monitor.is_signal_abnormal(signal_stats):
            self.logger.warning(f"Abnormal signal detected: {signal_stats}")
            # 可以选择暂停执行或降低信号强度
            target_positions = self._reduce_signal_intensity(target_positions)

        return target_positions

    def _get_latest_factors(self, factors_dict: Dict[str, pd.DataFrame]) -> Dict[str, pd.Series]:
        """获取最新的因子数据"""
        latest_factors = {}

        for symbol, df in factors_dict.items():
            if not df.empty:
                latest_factors[symbol] = df.iloc[-1]  # 获取最新一行数据

        return latest_factors

    def _apply_trading_strategies(self, latest_factors: Dict[str, pd.Series]) -> Dict[str, float]:
        """应用交易策略"""
        positions = {}

        for symbol, factors in latest_factors.items():
            # 示例策略：基于多个因子计算综合得分
            score = self._calculate_strategy_score(symbol, factors)

            # 将得分转换为目标仓位
            weight = self._score_to_position_weight(score)
            positions[symbol] = weight

        return positions

    def _calculate_strategy_score(self, symbol: str, factors: pd.Series) -> float:
        """计算策略综合得分"""
        score = 0.0

        # 检查因子是否存在且有效
        try:
            # 技术面因子
            if 'rsi' in factors and not pd.isna(factors['rsi']):
                # RSI越接近50，表明价格处于中间区域，更稳定
                rsi_score = 1 - abs(factors['rsi'] - 50) / 50  # 归一化到[0,1]
                score += rsi_score * 0.2

            if 'ma_5' in factors and 'close' in factors and not (pd.isna(factors['ma_5']) or pd.isna(factors['close'])):
                # 5日均线与当前价格的关系
                if factors['ma_5'] > factors['close']:
                    # 价格在均线下方，可能偏弱
                    score += -0.1
                else:
                    # 价格在均线上方，可能偏强
                    score += 0.1

            if 'volatility' in factors and not pd.isna(factors['volatility']):
                # 波动率越低，风险越小
                vol_score = max(0, 1 - factors['volatility'] * 10)  # 简化的波动率评分
                score += vol_score * 0.15

            if 'volume_ratio' in factors and not pd.isna(factors['volume_ratio']):
                # 成交量放大通常代表关注度提高
                volume_score = min(1, factors['volume_ratio'] / 2)  # 限制最大影响
                score += volume_score * 0.1

            # 添加其他因子评分...

        except Exception as e:
            self.logger.error(f"Error calculating score for {symbol}: {e}")
            # 返回保守值
            return 0.0

        return score

    def _score_to_position_weight(self, score: float) -> float:
        """将策略得分转换为仓位权重"""
        # 将得分映射到仓位范围 [-1, 1]，其中负值表示做空
        # 这里简单线性映射，实际可以使用更复杂的非线性函数

        # 限制得分范围
        normalized_score = max(-1.0, min(1.0, score))

        # 将得分转换为仓位百分比，限制在 [-0.1, 0.1] 范围内（即最多持有10%空头或10%多头）
        weight = normalized_score * 0.1

        return weight

    def _reduce_signal_intensity(self, positions: Dict[str, float]) -> Dict[str, float]:
        """降低信号强度"""
        reduced_positions = {}

        for symbol, weight in positions.items():
            # 减半信号强度
            reduced_positions[symbol] = weight * 0.5

        return reduced_positions

    def apply_risk_management(self, target_positions: Dict[str, float], current_positions: Dict[str, float] = None) -> Dict[str, float]:
        """应用风险管理"""
        if current_positions is None:
            current_positions = {}

        # 风险管理规则：
        # 1. 单股最大仓位限制
        max_single_position = 0.1  # 最大10%单股仓位

        for symbol, weight in target_positions.items():
            if abs(weight) > max_single_position:
                target_positions[symbol] = np.sign(weight) * max_single_position
                self.logger.warning(f"Limited position for {symbol} to {max_single_position:.2%}")

        # 2. 总仓位限制（绝对值）
        total_exposure = sum(abs(w) for w in target_positions.values())
        max_total_exposure = 1.0  # 最大100%暴露

        if total_exposure > max_total_exposure:
            # 按比例缩放
            scale_factor = max_total_exposure / total_exposure
            for symbol in target_positions:
                target_positions[symbol] *= scale_factor

        return target_positions


class SignalMonitor:
    """信号监控器"""

    def __init__(self):
        self.signal_history = []
        self.normal_turnover_range = (2, 5)  # 正常换手股票数量范围
        self.max_positions_threshold = 50  # 最大持有股票数量
        self.position_change_threshold = 0.3  # 单个股票仓位变化阈值

    def analyze_signal_distribution(self, positions: Dict[str, float]) -> Dict:
        """分析信号分布"""
        active_positions = {k: v for k, v in positions.items() if abs(v) > 0.001}  # 忽略微小仓位

        stats = {
            'total_stocks': len(positions),
            'active_stocks': len(active_positions),
            'position_changes': len(active_positions),  # 简化的换手统计
            'max_single_position': max([abs(v) for v in positions.values()], default=0),
            'avg_position_size': np.mean([abs(v) for v in positions.values()]) if positions else 0,
            'total_exposure': sum(abs(v) for v in positions.values())
        }

        self.signal_history.append({
            'timestamp': datetime.now(),
            'stats': stats
        })

        # 只保留最近100条记录
        if len(self.signal_history) > 100:
            self.signal_history = self.signal_history[-100:]

        return stats

    def is_signal_abnormal(self, stats: Dict) -> bool:
        """判断信号是否异常"""
        # 触发条件1: 换手股票数量过多
        if stats['position_changes'] > self.max_positions_threshold:
            self.logger.warning(f"Too many position changes: {stats['position_changes']} > {self.max_positions_threshold}")
            return True

        # 触发条件2: 单个仓位过大
        if stats['max_single_position'] > 0.5:  # 50%以上
            self.logger.warning(f"Single position too large: {stats['max_single_position']:.2%}")
            return True

        # 触发条件3: 总暴露度过高
        if stats['total_exposure'] > 2.0:  # 200%以上（包括做空）
            self.logger.warning(f"Total exposure too high: {stats['total_exposure']:.2%}")
            return True

        # 触发条件4: 与历史模式偏离过大
        if len(self.signal_history) > 5:  # 至少有5条历史记录才比较
            historical_avg_changes = np.mean([h['stats']['position_changes'] for h in self.signal_history[:-1]])
            current_changes = stats['position_changes']

            if current_changes > historical_avg_changes * 3:  # 是历史平均的3倍
                self.logger.warning(f"Sudden spike in position changes: {current_changes} vs historical avg {historical_avg_changes:.1f}")
                return True

        return False


class PortfolioManager:
    """投资组合管理器"""

    def __init__(self):
        self.current_positions = {}
        self.target_positions = {}

    def update_current_positions(self, new_positions: Dict[str, float]):
        """更新当前仓位"""
        self.current_positions = new_positions.copy()

    def calculate_rebalancing_orders(self, target_positions: Dict[str, float]) -> List[Dict]:
        """计算再平衡订单"""
        orders = []

        # 计算需要买入/卖出的股票
        all_symbols = set(self.current_positions.keys()) | set(target_positions.keys())

        for symbol in all_symbols:
            current_weight = self.current_positions.get(symbol, 0)
            target_weight = target_positions.get(symbol, 0)

            weight_diff = target_weight - current_weight

            if abs(weight_diff) > 0.001:  # 忽略微小差异
                order = {
                    'symbol': symbol,
                    'current_weight': current_weight,
                    'target_weight': target_weight,
                    'weight_change': weight_diff,
                    'action': 'BUY' if weight_diff > 0 else 'SELL',
                    'order_size': abs(weight_diff)
                }

                orders.append(order)

        return orders

    def validate_orders(self, orders: List[Dict]) -> List[Dict]:
        """验证订单的有效性"""
        valid_orders = []

        for order in orders:
            # 简单验证：检查仓位变化不会导致总仓位超过限制
            proposed_total_exposure = sum(
                abs(self.current_positions.get(s, 0) + (o['weight_change'] if o['symbol'] == order['symbol'] else 0))
                for s in self.current_positions.keys()
            )

            if proposed_total_exposure <= 1.5:  # 允许一些余量
                valid_orders.append(order)
            else:
                logging.warning(f"Order for {order['symbol']} would exceed exposure limits")

        return valid_orders


class BaseStrategy(ABC):
    """基础策略抽象类"""

    @abstractmethod
    def calculate_signal(self, factors: pd.Series) -> float:
        """计算策略信号"""
        pass

    @abstractmethod
    def get_strategy_name(self) -> str:
        """获取策略名称"""
        pass


class MeanReversionStrategy(BaseStrategy):
    """均值回归策略"""

    def get_strategy_name(self) -> str:
        return "Mean Reversion"

    def calculate_signal(self, factors: pd.Series) -> float:
        """基于均值回归的信号计算"""
        score = 0.0

        if 'rsi' in factors and not pd.isna(factors['rsi']):
            # RSI低于30超卖，产生买入信号；高于70超买，产生卖出信号
            if factors['rsi'] < 30:
                score += 0.3
            elif factors['rsi'] > 70:
                score -= 0.3

        if 'bb_position' in factors and not pd.isna(factors['bb_position']):
            # 布林带位置，低于0.2考虑买入，高于0.8考虑卖出
            if factors['bb_position'] < 0.2:
                score += 0.2
            elif factors['bb_position'] > 0.8:
                score -= 0.2

        return score


class MomentumStrategy(BaseStrategy):
    """动量策略"""

    def get_strategy_name(self) -> str:
        return "Momentum"

    def calculate_signal(self, factors: pd.Series) -> float:
        """基于动量的信号计算"""
        score = 0.0

        if 'price_change_pct' in factors and not pd.isna(factors['price_change_pct']):
            # 最近价格上涨，继续看涨
            if factors['price_change_pct'] > 0.02:  # 2%以上涨幅
                score += 0.2
            elif factors['price_change_pct'] < -0.02:  # 2%以上跌幅
                score -= 0.2

        if 'volume_ratio' in factors and not pd.isna(factors['volume_ratio']):
            # 成交量放大配合价格走势
            if factors['volume_ratio'] > 1.5:  # 成交量明显放大
                # 如果价格也在上涨，则增强信号
                if 'price_change_pct' in factors and factors['price_change_pct'] > 0:
                    score += 0.1

        return score