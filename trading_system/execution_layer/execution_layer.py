"""
执行与路由分发层 (Execution Layer)
职责：这一层是一个开关切换器。第三层丢出来的"目标仓位信号"，在这里被分发到不同的环境：
回测环境：路由到回测器，读取历史数据库，模拟虚拟撮合，吐出夏普比率。
模拟盘环境：路由到实时模拟器，读取当前盘口行情，记录在本地 paper_wallet 表中。
实盘环境：路由到券商 API（如盈透证券），直接转化为真实的买卖订单（Order）。
监控设计：滑点与状态监控。监控报单从发出到交易所确认成交耗时多久（延迟），以及成交价和发出信号时的价格差了多少（滑点）。
"""

import sqlite3
import pandas as pd
import numpy as np
from typing import Dict, List, Optional
import logging
from datetime import datetime, timedelta
import time
import threading
from abc import ABC, abstractmethod

class ExecutionLayer:
    def __init__(self, db_path: str = "trading_data.db", mode: str = "backtest"):
        """
        初始化执行层
        :param db_path: 数据库路径
        :param mode: 执行模式 ("backtest", "paper", "live")
        """
        self.db_path = db_path
        self.mode = mode
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.logger = logging.getLogger(__name__)
        self.execution_monitor = ExecutionMonitor()
        self.setup_execution_environment()

        # 根据模式创建对应的执行器
        if mode == "backtest":
            self.executor = BacktestExecutor(self.conn, self.execution_monitor)
        elif mode == "paper":
            self.executor = PaperTradingExecutor(self.conn, self.execution_monitor)
        elif mode == "live":
            self.executor = LiveTradingExecutor(self.conn, self.execution_monitor)
        else:
            raise ValueError(f"Unsupported execution mode: {mode}")

    def setup_execution_environment(self):
        """设置执行环境所需的数据库表"""
        cursor = self.conn.cursor()

        # 创建订单表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                action TEXT NOT NULL,  -- BUY, SELL
                quantity INTEGER,
                target_weight REAL,
                submitted_price REAL,
                filled_price REAL,
                submitted_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                filled_time TIMESTAMP,
                status TEXT DEFAULT 'PENDING',  -- PENDING, FILLED, CANCELLED
                execution_delay REAL,  -- 执行延迟（秒）
                slippage REAL  -- 滑点
            )
        ''')

        # 创建钱包表（用于模拟盘和实盘）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS wallet (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                quantity REAL DEFAULT 0,
                avg_cost REAL DEFAULT 0,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 创建账户余额表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS account_balance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cash REAL DEFAULT 1000000,  -- 初始100万
                total_value REAL DEFAULT 1000000,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 插入初始余额记录
        cursor.execute('''
            INSERT OR IGNORE INTO account_balance (cash, total_value)
            VALUES (1000000, 1000000)
        ''')

        self.conn.commit()

    def execute_orders(self, target_positions: Dict[str, float], current_positions: Dict[str, float] = None) -> List[Dict]:
        """
        执行订单
        :param target_positions: 目标仓位 {symbol: weight}
        :param current_positions: 当前仓位 {symbol: weight}
        :return: 执行结果列表
        """
        if current_positions is None:
            current_positions = self.get_current_positions()

        # 计算需要执行的订单
        orders = self.calculate_orders(target_positions, current_positions)

        # 执行订单
        results = []
        for order in orders:
            result = self.executor.execute_order(order)
            results.append(result)

            # 更新执行监控
            self.execution_monitor.record_execution(result)

        return results

    def calculate_orders(self, target_positions: Dict[str, float], current_positions: Dict[str, float]) -> List[Dict]:
        """计算需要执行的订单"""
        orders = []

        # 计算所有需要交易的股票
        all_symbols = set(target_positions.keys()) | set(current_positions.keys())

        for symbol in all_symbols:
            current_weight = current_positions.get(symbol, 0)
            target_weight = target_positions.get(symbol, 0)

            weight_diff = target_weight - current_weight

            # 只有当权重差异大于阈值时才生成订单
            if abs(weight_diff) > 0.001:  # 0.1%的阈值
                # 获取当前市场价格
                current_price = self.get_current_price(symbol)

                order = {
                    'symbol': symbol,
                    'action': 'BUY' if weight_diff > 0 else 'SELL',
                    'target_weight': target_weight,
                    'current_weight': current_weight,
                    'weight_diff': weight_diff,
                    'current_price': current_price
                }

                orders.append(order)

        return orders

    def get_current_positions(self) -> Dict[str, float]:
        """获取当前仓位"""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT symbol, quantity, avg_cost
            FROM wallet
            WHERE quantity > 0
        """)

        holdings = cursor.fetchall()

        # 获取总市值以计算权重
        total_value = self.get_account_total_value()

        positions = {}
        for symbol, quantity, avg_cost in holdings:
            current_price = self.get_current_price(symbol)
            value = quantity * current_price
            weight = value / total_value if total_value > 0 else 0
            positions[symbol] = weight

        return positions

    def get_current_price(self, symbol: str) -> float:
        """获取当前价格"""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT close
            FROM stock_price_data
            WHERE symbol = ?
            ORDER BY date DESC
            LIMIT 1
        """, (symbol,))

        result = cursor.fetchone()
        return float(result[0]) if result else 0.0

    def get_account_total_value(self) -> float:
        """获取账户总价值"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT total_value FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        result = cursor.fetchone()
        return float(result[0]) if result else 1000000.0  # 默认100万

    def update_wallet_after_trade(self, symbol: str, quantity_change: float, price: float):
        """交易后更新钱包"""
        cursor = self.conn.cursor()

        # 获取现有持仓
        cursor.execute("SELECT quantity, avg_cost FROM wallet WHERE symbol = ?", (symbol,))
        result = cursor.fetchone()

        if result:
            current_quantity, current_avg_cost = result
            new_quantity = current_quantity + quantity_change

            if new_quantity > 0:
                # 计算新的平均成本
                total_cost = current_quantity * current_avg_cost + abs(quantity_change) * price
                new_avg_cost = total_cost / new_quantity
            else:
                # 清仓，重置平均成本
                new_avg_cost = 0.0

            # 更新钱包
            cursor.execute("""
                UPDATE wallet
                SET quantity = ?, avg_cost = ?, last_updated = CURRENT_TIMESTAMP
                WHERE symbol = ?
            """, (new_quantity, new_avg_cost, symbol))
        else:
            # 新建持仓
            cursor.execute("""
                INSERT INTO wallet (symbol, quantity, avg_cost)
                VALUES (?, ?, ?)
            """, (symbol, quantity_change, price))

        self.conn.commit()


class ExecutionMonitor:
    """执行监控器"""

    def __init__(self):
        self.execution_stats = {
            'total_executions': 0,
            'avg_delay': 0.0,
            'max_delay': 0.0,
            'avg_slippage': 0.0,
            'max_slippage': 0.0,
            'success_rate': 0.0
        }
        self.delay_samples = []
        self.slippage_samples = []

    def record_execution(self, execution_result: Dict):
        """记录执行结果"""
        self.execution_stats['total_executions'] += 1

        delay = execution_result.get('execution_delay', 0)
        slippage = execution_result.get('slippage', 0)

        self.delay_samples.append(delay)
        self.slippage_samples.append(slippage)

        # 更新统计数据
        self.execution_stats['avg_delay'] = np.mean(self.delay_samples)
        self.execution_stats['max_delay'] = max(self.delay_samples)
        self.execution_stats['avg_slippage'] = np.mean(self.slippage_samples)
        self.execution_stats['max_slippage'] = max(self.slippage_samples)

        # 计算成功率（这里简化定义为有滑点数据的订单占比）
        successful_executions = len([s for s in self.slippage_samples if s is not None])
        self.execution_stats['success_rate'] = successful_executions / len(self.slippage_samples) if self.slippage_samples else 0

    def get_performance_metrics(self) -> Dict:
        """获取性能指标"""
        return self.execution_stats.copy()

    def detect_anomalies(self) -> List[str]:
        """检测异常"""
        anomalies = []

        # 检查延迟异常
        if self.execution_stats['max_delay'] > 10:  # 超过10秒
            anomalies.append(f"High execution delay: {self.execution_stats['max_delay']:.2f}s")

        # 检查滑点异常
        if self.execution_stats['avg_slippage'] > 0.02:  # 平均滑点超过2%
            anomalies.append(f"High average slippage: {self.execution_stats['avg_slippage']:.2%}")

        if self.execution_stats['max_slippage'] > 0.05:  # 最大滑点超过5%
            anomalies.append(f"High max slippage: {self.execution_stats['max_slippage']:.2%}")

        return anomalies


class BaseExecutor(ABC):
    """基础执行器抽象类"""

    def __init__(self, conn, monitor):
        self.conn = conn
        self.monitor = monitor

    @abstractmethod
    def execute_order(self, order: Dict) -> Dict:
        """执行订单"""
        pass


class BacktestExecutor(BaseExecutor):
    """回测执行器"""

    def execute_order(self, order: Dict) -> Dict:
        """执行回测订单"""
        symbol = order['symbol']
        action = order['action']
        weight_diff = order['weight_diff']
        current_price = order['current_price']

        # 模拟交易执行
        submission_time = datetime.now()

        # 在回测中，我们使用下一个时间段的价格作为成交价
        # 简化处理：假设以当前价格成交
        fill_price = current_price
        execution_delay = 0.1  # 回测中假设0.1秒延迟

        # 计算成交数量
        account_value = self._get_account_value()
        trade_value = account_value * abs(weight_diff)
        quantity = int(trade_value / fill_price) if fill_price > 0 else 0

        if action == 'SELL':
            quantity = -quantity

        # 计算滑点（回测中通常为0）
        slippage = 0.0

        # 更新钱包
        self._update_wallet(symbol, quantity, fill_price)

        # 记录订单
        self._record_order(
            symbol=symbol,
            action=action,
            quantity=abs(quantity),
            target_weight=order['target_weight'],
            submitted_price=current_price,
            filled_price=fill_price,
            execution_delay=execution_delay,
            slippage=slippage
        )

        return {
            'symbol': symbol,
            'action': action,
            'quantity': abs(quantity),
            'submitted_price': current_price,
            'filled_price': fill_price,
            'execution_delay': execution_delay,
            'slippage': slippage,
            'status': 'FILLED'
        }

    def _get_account_value(self) -> float:
        """获取账户价值"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT total_value FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        result = cursor.fetchone()
        return float(result[0]) if result else 1000000.0

    def _update_wallet(self, symbol: str, quantity: float, price: float):
        """更新钱包"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT quantity, avg_cost FROM wallet WHERE symbol = ?", (symbol,))
        result = cursor.fetchone()

        if result:
            current_qty, avg_cost = result
            new_qty = current_qty + quantity

            if new_qty > 0:
                total_cost = current_qty * avg_cost + abs(quantity) * price
                new_avg_cost = total_cost / new_qty if new_qty != 0 else avg_cost
            else:
                new_avg_cost = 0.0

            cursor.execute("""
                UPDATE wallet
                SET quantity = ?, avg_cost = ?, last_updated = CURRENT_TIMESTAMP
                WHERE symbol = ?
            """, (new_qty, new_avg_cost, symbol))
        else:
            cursor.execute("""
                INSERT INTO wallet (symbol, quantity, avg_cost)
                VALUES (?, ?, ?)
            """, (symbol, quantity, price))

        # 更新账户总价值
        self._update_account_value()
        self.conn.commit()

    def _update_account_value(self):
        """更新账户总价值"""
        cursor = self.conn.cursor()

        # 计算持仓总价值
        cursor.execute("""
            SELECT w.symbol, w.quantity, spd.close
            FROM wallet w
            JOIN (SELECT symbol, close FROM stock_price_data GROUP BY symbol HAVING date = MAX(date)) spd
            ON w.symbol = spd.symbol
            WHERE w.quantity > 0
        """)

        holdings_value = 0
        for symbol, quantity, price in cursor.fetchall():
            holdings_value += quantity * price

        # 获取现金
        cursor.execute("SELECT cash FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        cash = cursor.fetchone()[0]

        total_value = cash + holdings_value

        cursor.execute("UPDATE account_balance SET total_value = ?, timestamp = CURRENT_TIMESTAMP WHERE id = (SELECT MAX(id) FROM account_balance)", (total_value,))
        self.conn.commit()

    def _record_order(self, **kwargs):
        """记录订单"""
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO orders
            (symbol, action, quantity, target_weight, submitted_price, filled_price,
             submitted_time, filled_time, status, execution_delay, slippage)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'FILLED', ?, ?)
        """, (
            kwargs['symbol'], kwargs['action'], kwargs['quantity'], kwargs['target_weight'],
            kwargs['submitted_price'], kwargs['filled_price'],
            kwargs['execution_delay'], kwargs['slippage']
        ))
        self.conn.commit()


class PaperTradingExecutor(BaseExecutor):
    """模拟盘执行器"""

    def execute_order(self, order: Dict) -> Dict:
        """执行模拟盘订单"""
        symbol = order['symbol']
        action = order['action']
        weight_diff = order['weight_diff']
        current_price = order['current_price']

        submission_time = datetime.now()

        # 模拟实际交易延迟
        time.sleep(0.2)  # 模拟网络延迟
        execution_delay = (datetime.now() - submission_time).total_seconds()

        # 模拟市场滑点（随机波动）
        slippage = np.random.uniform(-0.005, 0.005)  # ±0.5%的滑点
        fill_price = current_price * (1 + slippage)

        # 计算成交数量
        account_value = self._get_account_value()
        trade_value = account_value * abs(weight_diff)
        quantity = int(trade_value / fill_price) if fill_price > 0 else 0

        if action == 'SELL':
            quantity = -quantity

        # 更新钱包
        self._update_wallet(symbol, quantity, fill_price)

        # 记录订单
        self._record_order(
            symbol=symbol,
            action=action,
            quantity=abs(quantity),
            target_weight=order['target_weight'],
            submitted_price=current_price,
            filled_price=fill_price,
            execution_delay=execution_delay,
            slippage=slippage
        )

        return {
            'symbol': symbol,
            'action': action,
            'quantity': abs(quantity),
            'submitted_price': current_price,
            'filled_price': fill_price,
            'execution_delay': execution_delay,
            'slippage': slippage,
            'status': 'FILLED'
        }

    def _get_account_value(self) -> float:
        """获取账户价值（模拟盘）"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT total_value FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        result = cursor.fetchone()
        return float(result[0]) if result else 1000000.0

    def _update_wallet(self, symbol: str, quantity: float, price: float):
        """更新钱包（模拟盘）"""
        # 和回测相同的操作
        cursor = self.conn.cursor()
        cursor.execute("SELECT quantity, avg_cost FROM wallet WHERE symbol = ?", (symbol,))
        result = cursor.fetchone()

        if result:
            current_qty, avg_cost = result
            new_qty = current_qty + quantity

            if new_qty > 0:
                total_cost = current_qty * avg_cost + abs(quantity) * price
                new_avg_cost = total_cost / new_qty if new_qty != 0 else avg_cost
            else:
                new_avg_cost = 0.0

            cursor.execute("""
                UPDATE wallet
                SET quantity = ?, avg_cost = ?, last_updated = CURRENT_TIMESTAMP
                WHERE symbol = ?
            """, (new_qty, new_avg_cost, symbol))
        else:
            cursor.execute("""
                INSERT INTO wallet (symbol, quantity, avg_cost)
                VALUES (?, ?, ?)
            """, (symbol, quantity, price))

        # 更新账户总价值
        self._update_account_value()
        self.conn.commit()

    def _update_account_value(self):
        """更新账户总价值（模拟盘）"""
        cursor = self.conn.cursor()

        # 计算持仓总价值
        cursor.execute("""
            SELECT w.symbol, w.quantity, spd.close
            FROM wallet w
            JOIN (SELECT symbol, close FROM stock_price_data GROUP BY symbol HAVING date = MAX(date)) spd
            ON w.symbol = spd.symbol
            WHERE w.quantity > 0
        """)

        holdings_value = 0
        for symbol, quantity, price in cursor.fetchall():
            holdings_value += quantity * price

        # 获取现金
        cursor.execute("SELECT cash FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        cash = cursor.fetchone()[0]

        total_value = cash + holdings_value

        cursor.execute("UPDATE account_balance SET total_value = ?, timestamp = CURRENT_TIMESTAMP WHERE id = (SELECT MAX(id) FROM account_balance)", (total_value,))
        self.conn.commit()

    def _record_order(self, **kwargs):
        """记录订单（模拟盘）"""
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO orders
            (symbol, action, quantity, target_weight, submitted_price, filled_price,
             submitted_time, filled_time, status, execution_delay, slippage)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'FILLED', ?, ?)
        """, (
            kwargs['symbol'], kwargs['action'], kwargs['quantity'], kwargs['target_weight'],
            kwargs['submitted_price'], kwargs['filled_price'],
            kwargs['execution_delay'], kwargs['slippage']
        ))
        self.conn.commit()


class LiveTradingExecutor(BaseExecutor):
    """实盘执行器（模拟接口）"""

    def __init__(self, conn, monitor):
        super().__init__(conn, monitor)
        self.api_connected = True  # 模拟API连接状态

    def execute_order(self, order: Dict) -> Dict:
        """执行实盘订单"""
        if not self.api_connected:
            return {
                'symbol': order['symbol'],
                'action': order['action'],
                'error': 'API not connected',
                'status': 'FAILED'
            }

        symbol = order['symbol']
        action = order['action']
        weight_diff = order['weight_diff']
        current_price = order['current_price']

        submission_time = datetime.now()

        # 模拟API调用延迟
        time.sleep(0.5)  # 模拟API通信延迟

        # 获取实际成交价格（模拟市场实时报价）
        fill_price = self._get_market_price(symbol, action)

        execution_delay = (datetime.now() - submission_time).total_seconds()

        # 计算滑点
        slippage = (fill_price - current_price) / current_price

        # 计算成交数量
        account_value = self._get_account_value()
        trade_value = account_value * abs(weight_diff)
        quantity = int(trade_value / fill_price) if fill_price > 0 else 0

        if action == 'SELL':
            quantity = -quantity

        # 更新钱包
        self._update_wallet(symbol, quantity, fill_price)

        # 记录订单
        self._record_order(
            symbol=symbol,
            action=action,
            quantity=abs(quantity),
            target_weight=order['target_weight'],
            submitted_price=current_price,
            filled_price=fill_price,
            execution_delay=execution_delay,
            slippage=slippage
        )

        return {
            'symbol': symbol,
            'action': action,
            'quantity': abs(quantity),
            'submitted_price': current_price,
            'filled_price': fill_price,
            'execution_delay': execution_delay,
            'slippage': slippage,
            'status': 'FILLED'
        }

    def _get_market_price(self, symbol: str, action: str) -> float:
        """获取市场实时价格（模拟）"""
        base_price = self._get_last_known_price(symbol)

        # 根据买卖方向添加微小滑点
        if action == 'BUY':
            # 买单可能以略高的价格成交
            slippage_multiplier = 1 + np.random.uniform(0, 0.002)  # 0-0.2%正滑点
        else:
            # 卖单可能以略低的价格成交
            slippage_multiplier = 1 - np.random.uniform(0, 0.002)  # 0-0.2%负滑点

        return base_price * slippage_multiplier

    def _get_last_known_price(self, symbol: str) -> float:
        """获取最后已知价格"""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT close
            FROM stock_price_data
            WHERE symbol = ?
            ORDER BY date DESC
            LIMIT 1
        """, (symbol,))

        result = cursor.fetchone()
        return float(result[0]) if result else 0.0

    def _get_account_value(self) -> float:
        """获取账户价值（实盘）"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT total_value FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        result = cursor.fetchone()
        return float(result[0]) if result else 1000000.0

    def _update_wallet(self, symbol: str, quantity: float, price: float):
        """更新钱包（实盘）"""
        # 与模拟盘相同的操作
        cursor = self.conn.cursor()
        cursor.execute("SELECT quantity, avg_cost FROM wallet WHERE symbol = ?", (symbol,))
        result = cursor.fetchone()

        if result:
            current_qty, avg_cost = result
            new_qty = current_qty + quantity

            if new_qty > 0:
                total_cost = current_qty * avg_cost + abs(quantity) * price
                new_avg_cost = total_cost / new_qty if new_qty != 0 else avg_cost
            else:
                new_avg_cost = 0.0

            cursor.execute("""
                UPDATE wallet
                SET quantity = ?, avg_cost = ?, last_updated = CURRENT_TIMESTAMP
                WHERE symbol = ?
            """, (new_qty, new_avg_cost, symbol))
        else:
            cursor.execute("""
                INSERT INTO wallet (symbol, quantity, avg_cost)
                VALUES (?, ?, ?)
            """, (symbol, quantity, price))

        # 更新账户总价值
        self._update_account_value()
        self.conn.commit()

    def _update_account_value(self):
        """更新账户总价值（实盘）"""
        cursor = self.conn.cursor()

        # 计算持仓总价值
        cursor.execute("""
            SELECT w.symbol, w.quantity, spd.close
            FROM wallet w
            JOIN (SELECT symbol, close FROM stock_price_data GROUP BY symbol HAVING date = MAX(date)) spd
            ON w.symbol = spd.symbol
            WHERE w.quantity > 0
        """)

        holdings_value = 0
        for symbol, quantity, price in cursor.fetchall():
            holdings_value += quantity * price

        # 获取现金
        cursor.execute("SELECT cash FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        cash = cursor.fetchone()[0]

        total_value = cash + holdings_value

        cursor.execute("UPDATE account_balance SET total_value = ?, timestamp = CURRENT_TIMESTAMP WHERE id = (SELECT MAX(id) FROM account_balance)", (total_value,))
        self.conn.commit()

    def _record_order(self, **kwargs):
        """记录订单（实盘）"""
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO orders
            (symbol, action, quantity, target_weight, submitted_price, filled_price,
             submitted_time, filled_time, status, execution_delay, slippage)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'FILLED', ?, ?)
        """, (
            kwargs['symbol'], kwargs['action'], kwargs['quantity'], kwargs['target_weight'],
            kwargs['submitted_price'], kwargs['filled_price'],
            kwargs['execution_delay'], kwargs['slippage']
        ))
        self.conn.commit()

    def connect_api(self):
        """连接交易API"""
        # 模拟API连接过程
        self.api_connected = True
        self.logger.info("Connected to live trading API")

    def disconnect_api(self):
        """断开交易API"""
        self.api_connected = False
        self.logger.info("Disconnected from live trading API")