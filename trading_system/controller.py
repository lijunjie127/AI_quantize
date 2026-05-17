"""
交易系统主控制器
整合5层架构：数据基础设施层 -> 因子工程层 -> 策略引擎层 -> 执行分发层 -> 风险控制层
"""

import sqlite3
from typing import Dict, List
from datetime import datetime
import logging
import time
import threading

from trading_system.data_infra.data_layer import DataInfrastructureLayer
from trading_system.factor_engine.factor_layer import FactorEngineeringLayer
from trading_system.strategy_engine.strategy_layer import StrategyEngine
from trading_system.execution_layer.execution_layer import ExecutionLayer
from trading_system.risk_control.risk_layer import RiskControlLayer


class TradingSystemController:
    def __init__(self, db_path: str = "trading_data.db", execution_mode: str = "backtest"):
        """
        初始化交易系统控制器
        :param db_path: 数据库路径
        :param execution_mode: 执行模式 ("backtest", "paper", "live")
        """
        self.db_path = db_path
        self.execution_mode = execution_mode

        # 设置日志
        self.logger = logging.getLogger(__name__)

        # 初始化各层
        self.data_layer = DataInfrastructureLayer(db_path)
        self.factor_layer = FactorEngineeringLayer(db_path)
        self.strategy_layer = StrategyEngine()
        self.execution_layer = ExecutionLayer(db_path, mode=execution_mode)
        self.risk_control_layer = RiskControlLayer(db_path)

        # 当前持仓信息
        self.current_positions = {}

        # 系统运行标志
        self.running = False
        self.system_thread = None

    def initialize_system(self, symbols: List[str]):
        """初始化系统"""
        self.logger.info("Initializing trading system...")

        # 检查数据完整性
        if not self.data_layer.check_data_completeness():
            self.logger.info("Data incomplete, downloading missing data...")
            self.data_layer.retry_missing_data(symbols)

        self.logger.info("System initialization completed.")

    def run_one_cycle(self, symbols: List[str], start_date: str, end_date: str = None):
        """
        运行一个完整的交易周期
        """
        if end_date is None:
            end_date = datetime.now().strftime('%Y-%m-%d')

        self.logger.info(f"Starting trading cycle for {symbols}")

        # 第一层：数据基础设施层
        self.logger.info("Executing Data Infrastructure Layer...")
        raw_data = self.data_layer.fetch_raw_data(symbols, start_date, end_date)
        self.data_layer.clean_and_store_data(raw_data)

        # 检查数据完整性
        if not self.data_layer.check_data_completeness():
            self.logger.error("Data completeness check failed!")
            return False

        # 第二层：因子工程层
        self.logger.info("Executing Factor Engineering Layer...")
        factors_dict = self.factor_layer.get_clean_factors_for_strategy(symbols, start_date, end_date)

        # 检查因子质量
        quality_alerts = self.factor_layer.run_factor_monitoring(factors_dict)
        if quality_alerts:
            self.logger.warning(f"Factor quality alerts: {len(quality_alerts)} issues detected")

        # 第三层：策略引擎层
        self.logger.info("Executing Strategy Engine Layer...")
        target_positions = self.strategy_layer.execute_strategy(factors_dict)

        # 应用风险管理
        target_positions = self.strategy_layer.apply_risk_management(target_positions, self.current_positions)

        # 第五层：风险控制层
        self.logger.info("Executing Risk Control Layer...")

        # 检查持仓风险
        position_violations = self.risk_control_layer.check_position_risks(target_positions, self.current_positions)
        if position_violations:
            self.logger.warning(f"Position violations detected: {position_violations}")
            # 可以选择调整目标仓位
            target_positions = self._adjust_positions_due_to_risk(target_positions, position_violations)

        # 检查盈亏风险（熔断机制）
        pnl_risk_triggered = self.risk_control_layer.check_pnl_risks()
        if pnl_risk_triggered:
            self.logger.critical("P&L risk check triggered circuit breaker!")
            # 系统会自动执行熔断和平仓操作，无需进一步处理

        # 第四层：执行分发层
        self.logger.info("Executing Execution Layer...")
        if not self.risk_control_layer.trading_halt:  # 只有未暂停交易时才执行订单
            execution_results = self.execution_layer.execute_orders(target_positions, self.current_positions)

            # 更新当前持仓
            self.current_positions = self.execution_layer.get_current_positions()

            # 记录执行结果
            for result in execution_results:
                self.logger.info(f"Execution result: {result}")

            # 更新风险控制系统的资产快照
            self.risk_control_layer.update_asset_snapshot()
        else:
            self.logger.warning("Trading halted by risk control system. Skipping execution.")

        self.logger.info("Trading cycle completed.")
        return True

    def _adjust_positions_due_to_risk(self, positions: Dict[str, float], violations: Dict[str, bool]) -> Dict[str, float]:
        """根据风险违规调整仓位"""
        adjusted_positions = positions.copy()

        for violation_key, violated in violations.items():
            if violated:
                if violation_key.endswith('_CONCENTRATION'):
                    # 单股集中度过高的情况，降低该股仓位
                    symbol = violation_key.replace('_CONCENTRATION', '')
                    if symbol in adjusted_positions:
                        current_weight = adjusted_positions[symbol]
                        adjusted_positions[symbol] = current_weight * 0.5  # 降至一半

                elif violation_key == 'LEVERAGE_LIMIT':
                    # 整体杠杆过高，等比例降低所有仓位
                    total_exposure = sum(abs(w) for w in adjusted_positions.values())
                    if total_exposure > 0:
                        adjustment_factor = self.risk_control_layer.max_leverage / total_exposure
                        for symbol in adjusted_positions:
                            adjusted_positions[symbol] *= adjustment_factor

        return adjusted_positions

    def start_continuous_trading(self, symbols: List[str], interval_minutes: int = 60):
        """开始连续交易"""
        if self.running:
            self.logger.warning("System already running.")
            return

        self.running = True
        self.system_thread = threading.Thread(target=self._continuous_trading_worker,
                                             args=(symbols, interval_minutes), daemon=True)
        self.system_thread.start()
        self.logger.info(f"Started continuous trading with {interval_minutes}-minute intervals.")

    def _continuous_trading_worker(self, symbols: List[str], interval_minutes: int):
        """连续交易工作线程"""
        while self.running:
            try:
                # 计算时间窗口（例如，过去30天的数据）
                end_date = datetime.now().strftime('%Y-%m-%d')
                start_date = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')

                self.run_one_cycle(symbols, start_date, end_date)

                # 等待指定时间间隔
                time.sleep(interval_minutes * 60)

            except Exception as e:
                self.logger.error(f"Error in continuous trading: {e}")
                time.sleep(60)  # 错误后等待1分钟再重试

    def stop_continuous_trading(self):
        """停止连续交易"""
        self.running = False
        if self.system_thread:
            self.system_thread.join(timeout=5)
        self.logger.info("Stopped continuous trading.")

    def get_system_status(self) -> Dict:
        """获取系统状态"""
        return {
            'running': self.running,
            'trading_halted': self.risk_control_layer.trading_halt,
            'panic_selling': self.risk_control_layer.panic_sell_flag,
            'current_positions': self.current_positions,
            'execution_mode': self.execution_mode,
            'last_update': datetime.now().isoformat()
        }

    def close(self):
        """关闭系统"""
        self.stop_continuous_trading()
        self.data_layer.close()
        self.risk_control_layer.shutdown()
        self.logger.info("Trading system closed.")


# 示例使用
if __name__ == "__main__":
    import sys
    from datetime import timedelta

    # 设置日志
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

    # 初始化交易系统
    controller = TradingSystemController(db_path="demo_trading.db", execution_mode="backtest")

    # 示例股票列表
    symbols = ["AAPL", "GOOGL", "MSFT", "TSLA", "AMZN"]

    # 初始化系统
    controller.initialize_system(symbols)

    # 运行一个交易周期
    start_date = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
    end_date = datetime.now().strftime('%Y-%m-%d')

    success = controller.run_one_cycle(symbols, start_date, end_date)

    if success:
        print("Trading cycle completed successfully!")
        print(f"System status: {controller.get_system_status()}")
    else:
        print("Trading cycle failed!")

    # 关闭系统
    controller.close()