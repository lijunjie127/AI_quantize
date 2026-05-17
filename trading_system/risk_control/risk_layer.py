"""
独立风险控制层 (Risk Control Layer)
职责：它是一个独立的监控程序，拥有最高权限。它不归策略管，它只盯着你的账户资金和总持仓。
监控设计（刚需）：
熔断机制：当总资产相比昨日收盘下跌超过设定的阈值（如 3%），风控层直接接管系统，拒绝第四层发出的所有买入指令，并自动向券商发送市价单全清持仓（Panic Sell）。
心跳监控：每 5 秒向交易网关发送一次 Ping 包。如果连续 3 次没有响应，说明网络断开，立即通过微信/邮件向您报警。
"""

import sqlite3
import pandas as pd
import numpy as np
from typing import Dict, Optional
import logging
from datetime import datetime, timedelta
import time
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import threading
import requests
import json


class RiskControlLayer:
    def __init__(self, db_path: str = "trading_data.db", initial_capital: float = 1000000):
        self.db_path = db_path
        self.initial_capital = initial_capital
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.logger = logging.getLogger(__name__)

        # 风控参数
        self.max_daily_loss_threshold = 0.03  # 最大日亏损阈值 3%
        self.max_position_concentration = 0.1  # 单股最大仓位 10%
        self.max_leverage = 1.5  # 最大杠杆 1.5倍
        self.trading_halt = False  # 是否暂停交易
        self.panic_sell_flag = False  # 是否执行恐慌性抛售

        # 网络监控参数
        self.heartbeat_interval = 5  # 心跳间隔 5秒
        self.max_missed_heartbeats = 3  # 最大允许错过心跳次数
        self.missed_heartbeats = 0
        self.last_heartbeat_response = datetime.now()

        # 启动心跳监控线程
        self.heartbeat_thread = None
        self.stop_heartbeat = threading.Event()

        self.setup_risk_tables()
        self.start_heartbeat_monitor()

    def setup_risk_tables(self):
        """设置风险控制相关的数据库表"""
        cursor = self.conn.cursor()

        # 创建风险事件日志表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS risk_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                description TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                resolved BOOLEAN DEFAULT FALSE
            )
        ''')

        # 创建资产快照表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS asset_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                total_value REAL NOT NULL,
                cash REAL NOT NULL,
                market_value REAL NOT NULL,
                pnl REAL,
                pnl_percentage REAL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 创建风控规则表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS risk_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_name TEXT NOT NULL UNIQUE,
                threshold_value REAL,
                enabled BOOLEAN DEFAULT TRUE,
                description TEXT
            )
        ''')

        # 插入默认风控规则
        default_rules = [
            ('MAX_DAILY_LOSS', 0.03, True, '最大日亏损不超过3%'),
            ('MAX_SINGLE_POSITION', 0.1, True, '单股最大仓位不超过10%'),
            ('MAX_LEVERAGE', 1.5, True, '最大杠杆不超过1.5倍')
        ]

        for rule in default_rules:
            cursor.execute('''
                INSERT OR IGNORE INTO risk_rules (rule_name, threshold_value, enabled, description)
                VALUES (?, ?, ?, ?)
            ''', rule)

        self.conn.commit()

    def start_heartbeat_monitor(self):
        """启动心跳监控"""
        if self.heartbeat_thread is None or not self.heartbeat_thread.is_alive():
            self.heartbeat_thread = threading.Thread(target=self._heartbeat_worker, daemon=True)
            self.heartbeat_thread.start()

    def stop_heartbeat_monitor(self):
        """停止心跳监控"""
        self.stop_heartbeat.set()
        if self.heartbeat_thread:
            self.heartbeat_thread.join(timeout=2)

    def _heartbeat_worker(self):
        """心跳工作线程"""
        while not self.stop_heartbeat.is_set():
            try:
                # 发送心跳包
                heartbeat_success = self._send_heartbeat()

                if heartbeat_success:
                    self.missed_heartbeats = 0
                    self.last_heartbeat_response = datetime.now()
                else:
                    self.missed_heartbeats += 1
                    self.logger.warning(f"Heartbeat failed, consecutive failures: {self.missed_heartbeats}")

                    # 如果连续多次心跳失败，触发警报
                    if self.missed_heartbeats >= self.max_missed_heartbeats:
                        self._handle_network_failure()
                        break  # 停止心跳监控

                # 等待下次心跳
                if self.stop_heartbeat.wait(timeout=self.heartbeat_interval):
                    break

            except Exception as e:
                self.logger.error(f"Heartbeat worker error: {e}")
                self.missed_heartbeats += 1
                if self.missed_heartbeats >= self.max_missed_heartbeats:
                    self._handle_network_failure()
                    break

    def _send_heartbeat(self) -> bool:
        """发送心跳包"""
        try:
            # 这里可以连接到实际的交易网关或API端点
            # 模拟心跳检测
            # return self._ping_gateway()

            # 为了演示目的，我们使用一个模拟的心跳检测
            # 在实际应用中，这里应该连接到真实的交易系统
            time.sleep(0.1)  # 模拟网络延迟
            return True
        except Exception as e:
            self.logger.error(f"Heartbeat failed: {e}")
            return False

    def _ping_gateway(self) -> bool:
        """ping交易网关"""
        # 模拟连接检查
        # 在实际应用中，这里应该连接到真实的交易网关
        try:
            # 示例: requests.get('http://your-trading-gateway/ping', timeout=2)
            return True
        except:
            return False

    def _handle_network_failure(self):
        """处理网络故障"""
        self.logger.critical("Network failure detected. Initiating emergency procedures.")

        # 记录风险事件
        self._log_risk_event(
            event_type="NETWORK_FAILURE",
            severity="CRITICAL",
            description=f"Network disconnected after {self.missed_heartbeats} consecutive heartbeat failures"
        )

        # 暂停交易
        self.trading_halt = True

        # 尝试紧急平仓
        self._panic_sell()

        # 发送警报
        self._send_emergency_alert(
            subject="CRITICAL: Network Disconnection Alert",
            message=f"Trading system network disconnected at {datetime.now()}. Emergency procedures initiated."
        )

    def check_position_risks(self, target_positions: Dict[str, float], current_positions: Dict[str, float] = None) -> Dict[str, bool]:
        """检查持仓风险"""
        if current_positions is None:
            current_positions = self.get_current_positions()

        violations = {}

        # 检查单股最大仓位限制
        for symbol, weight in target_positions.items():
            if abs(weight) > self.max_position_concentration:
                violations[f"{symbol}_CONCENTRATION"] = True
                self.logger.warning(f"Position concentration violation for {symbol}: {abs(weight):.2%} > {self.max_position_concentration:.2%}")

        # 检查总杠杆
        total_exposure = sum(abs(w) for w in target_positions.values())
        if total_exposure > self.max_leverage:
            violations["LEVERAGE_LIMIT"] = True
            self.logger.warning(f"Leverage limit exceeded: {total_exposure:.2f} > {self.max_leverage:.2f}")

        # 检查是否与当前仓位差异过大
        if current_positions:
            position_changes = {}
            for symbol in set(current_positions.keys()) | set(target_positions.keys()):
                current_weight = current_positions.get(symbol, 0)
                target_weight = target_positions.get(symbol, 0)
                change = abs(target_weight - current_weight)

                if change > 0.2:  # 仓位变化超过20%
                    position_changes[symbol] = change
                    violations[f"{symbol}_MAJOR_CHANGE"] = True
                    self.logger.warning(f"Major position change for {symbol}: {change:.2%}")

        return violations

    def check_pnl_risks(self) -> bool:
        """检查盈亏风险（熔断机制）"""
        current_value = self.get_current_total_value()
        daily_return = self.calculate_daily_return()

        # 获取风控规则阈值
        daily_loss_threshold = self._get_risk_rule_value('MAX_DAILY_LOSS')

        if daily_return < -daily_loss_threshold:
            self.logger.critical(f"Daily loss threshold violated: {daily_return:.2%} < {-daily_loss_threshold:.2%}")

            # 记录风险事件
            self._log_risk_event(
                event_type="DAILY_LOSS_EXCEEDED",
                severity="CRITICAL",
                description=f"Daily loss of {daily_return:.2%} exceeds threshold of {-daily_loss_threshold:.2%}"
            )

            # 触发熔断机制
            self._trigger_circuit_breaker()
            return True

        return False

    def _trigger_circuit_breaker(self):
        """触发熔断机制"""
        self.logger.critical("CIRCUIT BREAKER ACTIVATED: Halting all trading activities.")

        # 暂停交易
        self.trading_halt = True

        # 执行恐慌性抛售
        self._panic_sell()

        # 发送警报
        self._send_emergency_alert(
            subject="CRITICAL: Circuit Breaker Activated",
            message=f"Circuit breaker activated at {datetime.now()}. Daily loss exceeded threshold. Panic sell executed."
        )

    def _panic_sell(self):
        """恐慌性抛售"""
        if self.panic_sell_flag:
            self.logger.info("Panic sell already in progress")
            return

        self.logger.critical("INITIATING PANIC SELL...")
        self.panic_sell_flag = True

        try:
            # 获取当前持仓
            current_positions = self.get_current_positions()

            if not current_positions:
                self.logger.info("No positions to sell")
                return

            # 生成清仓订单
            liquidation_orders = []
            for symbol, weight in current_positions.items():
                if abs(weight) > 0.001:  # 忽略微小仓位
                    order = {
                        'symbol': symbol,
                        'action': 'SELL' if weight > 0 else 'BUY',  # 如果是空头则买回平仓
                        'quantity': self._get_position_quantity(symbol),
                        'reason': 'PANIC_SELL'
                    }
                    liquidation_orders.append(order)

            # 执行清仓订单（在实际应用中，这会连接到真实的执行系统）
            self._execute_liquidation_orders(liquidation_orders)

            self.logger.critical(f"Panic sell completed. Liquidated {len(liquidation_orders)} positions.")

            # 记录风险事件
            self._log_risk_event(
                event_type="PANIC_SELL_EXECUTED",
                severity="CRITICAL",
                description=f"Panic sell executed for {len(liquidation_orders)} positions"
            )

        except Exception as e:
            self.logger.error(f"Error during panic sell: {e}")
            self._log_risk_event(
                event_type="PANIC_SELL_FAILED",
                severity="CRITICAL",
                description=f"Panic sell failed: {str(e)}"
            )

        finally:
            self.panic_sell_flag = False

    def _get_position_quantity(self, symbol: str) -> int:
        """获取指定股票的持仓数量"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT quantity FROM wallet WHERE symbol = ?", (symbol,))
        result = cursor.fetchone()
        return int(result[0]) if result else 0

    def _execute_liquidation_orders(self, orders: list):
        """执行清仓订单"""
        # 在实际应用中，这里会连接到真实的执行系统
        # 对于演示目的，我们只是更新数据库记录
        for order in orders:
            symbol = order['symbol']
            quantity = order['quantity']

            if quantity > 0:  # 如果持仓为正，执行卖出
                # 模拟执行订单，更新钱包
                current_price = self._get_current_price(symbol)
                self._update_wallet_after_liquidation(symbol, -abs(quantity), current_price)

    def _update_wallet_after_liquidation(self, symbol: str, quantity_change: float, price: float):
        """清仓后的钱包更新"""
        cursor = self.conn.cursor()
        cursor.execute("UPDATE wallet SET quantity = 0, avg_cost = 0 WHERE symbol = ?", (symbol,))
        self.conn.commit()

    def should_block_order(self, order: Dict) -> tuple[bool, str]:
        """判断是否应该阻止订单执行"""
        # 检查是否处于交易暂停状态
        if self.trading_halt:
            return True, "Trading halted by risk control system"

        # 检查订单类型（在熔断后禁止买入）
        if self.panic_sell_flag and order.get('action') == 'BUY':
            return True, "Buy orders blocked after circuit breaker activation"

        # 检查是否超过单股最大仓位
        if order.get('action') == 'BUY':
            current_positions = self.get_current_positions()
            current_weight = current_positions.get(order['symbol'], 0)

            # 预估新仓位
            estimated_new_weight = current_weight + order.get('estimated_weight_addition', 0)

            if abs(estimated_new_weight) > self.max_position_concentration:
                return True, f"Would exceed position concentration limit for {order['symbol']}"

        return False, ""

    def get_current_positions(self) -> Dict[str, float]:
        """获取当前仓位"""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT symbol, quantity, avg_cost
            FROM wallet
            WHERE quantity != 0
        """)

        holdings = cursor.fetchall()

        # 获取总市值以计算权重
        total_value = self.get_current_total_value()

        positions = {}
        for symbol, quantity, avg_cost in holdings:
            current_price = self._get_current_price(symbol)
            value = abs(quantity) * current_price  # 使用绝对值计算市值
            weight = value / total_value if total_value > 0 else 0
            positions[symbol] = weight if quantity >= 0 else -weight  # 保持符号

        return positions

    def get_current_total_value(self) -> float:
        """获取当前总价值"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT total_value FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        result = cursor.fetchone()
        return float(result[0]) if result else self.initial_capital

    def calculate_daily_return(self) -> float:
        """计算当日收益率"""
        # 获取今天的资产快照
        today_start = datetime.combine(datetime.now().date(), datetime.min.time())
        today_end = datetime.now()

        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT total_value
            FROM asset_snapshots
            WHERE timestamp >= ? AND timestamp <= ?
            ORDER BY timestamp ASC
        """, (today_start, today_end))

        snapshots = cursor.fetchall()

        if len(snapshots) < 2:
            # 如果今天没有足够的数据点，尝试获取昨天的收盘价
            yesterday_end = today_start - timedelta(seconds=1)
            cursor.execute("""
                SELECT total_value
                FROM asset_snapshots
                WHERE timestamp <= ?
                ORDER BY timestamp DESC
                LIMIT 1
            """, (yesterday_end,))

            prev_snapshot = cursor.fetchone()
            if prev_snapshot:
                prev_value = prev_snapshot[0]
                current_value = self.get_current_total_value()
                return (current_value - prev_value) / prev_value if prev_value != 0 else 0
            else:
                return 0

        # 使用当天第一个和最后一个快照计算日收益
        opening_value = snapshots[0][0]
        closing_value = snapshots[-1][0]

        return (closing_value - opening_value) / opening_value if opening_value != 0 else 0

    def _get_current_price(self, symbol: str) -> float:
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

    def _log_risk_event(self, event_type: str, severity: str, description: str):
        """记录风险事件"""
        cursor = self.conn.cursor()
        cursor.execute('''
            INSERT INTO risk_events (event_type, severity, description)
            VALUES (?, ?, ?)
        ''', (event_type, severity, description))
        self.conn.commit()

    def _send_emergency_alert(self, subject: str, message: str):
        """发送紧急警报"""
        try:
            # 这里可以集成多种通知方式：邮件、短信、微信、钉钉等
            # 以下是一个邮件示例

            # 从配置文件读取邮件设置
            email_config = self._get_email_config()

            if email_config:
                self._send_email_alert(email_config, subject, message)

            # 也可以同时发送到其他渠道
            self._send_webhook_alert(subject, message)

            self.logger.info(f"Emergency alert sent: {subject}")

        except Exception as e:
            self.logger.error(f"Failed to send emergency alert: {e}")

    def _get_email_config(self) -> Optional[Dict]:
        """获取邮件配置（在实际应用中，这会从安全配置文件读取）"""
        # 模拟配置
        return {
            'smtp_server': 'smtp.gmail.com',
            'smtp_port': 587,
            'sender_email': 'alert@trading-system.com',
            'sender_password': 'your_app_password',  # 在实际应用中，使用应用专用密码
            'recipient_emails': ['admin@company.com', 'risk@company.com']
        }

    def _send_email_alert(self, config: Dict, subject: str, message: str):
        """发送邮件警报"""
        try:
            msg = MIMEMultipart()
            msg['From'] = config['sender_email']
            msg['To'] = ', '.join(config['recipient_emails'])
            msg['Subject'] = subject

            msg.attach(MIMEText(message, 'plain'))

            server = smtplib.SMTP(config['smtp_server'], config['smtp_port'])
            server.starttls()
            # server.login(config['sender_email'], config['sender_password'])
            # server.send_message(msg)
            server.quit()

        except Exception as e:
            self.logger.error(f"Failed to send email alert: {e}")

    def _send_webhook_alert(self, subject: str, message: str):
        """发送webhook警报（如钉钉机器人、Slack等）"""
        # 模拟webhook发送
        # 实际应用中，这里会发送POST请求到相应的webhook URL
        webhook_payload = {
            'text': f'{subject}\n\n{message}',
            'timestamp': datetime.now().isoformat()
        }

        # 示例webhook发送
        # try:
        #     response = requests.post(webhook_url, json=webhook_payload)
        #     response.raise_for_status()
        # except Exception as e:
        #     self.logger.error(f"Failed to send webhook alert: {e}")

    def _get_risk_rule_value(self, rule_name: str) -> float:
        """获取风险规则阈值"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT threshold_value FROM risk_rules WHERE rule_name = ? AND enabled = TRUE", (rule_name,))
        result = cursor.fetchone()
        return float(result[0]) if result else 0.0

    def update_asset_snapshot(self):
        """更新资产快照"""
        total_value = self.get_current_total_value()

        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO asset_snapshots (total_value, cash, market_value, pnl, pnl_percentage)
            VALUES (?, ?, ?, ?, ?)
        """, (total_value, self._get_cash_amount(), self._get_market_value(), 0, 0))  # 简化处理

        self.conn.commit()

    def _get_cash_amount(self) -> float:
        """获取现金金额"""
        cursor = self.conn.cursor()
        cursor.execute("SELECT cash FROM account_balance ORDER BY timestamp DESC LIMIT 1")
        result = cursor.fetchone()
        return float(result[0]) if result else 1000000.0

    def _get_market_value(self) -> float:
        """获取持仓市值"""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT SUM(w.quantity * spd.close) as market_value
            FROM wallet w
            JOIN (
                SELECT symbol, close
                FROM stock_price_data
                GROUP BY symbol
                HAVING date = MAX(date)
            ) spd ON w.symbol = spd.symbol
            WHERE w.quantity != 0
        """)
        result = cursor.fetchone()
        return float(result[0]) if result and result[0] else 0.0

    def shutdown(self):
        """关闭风控系统"""
        self.stop_heartbeat_monitor()
        if self.conn:
            self.conn.close()