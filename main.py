"""
量化交易系统入口程序
展示5层架构的实际应用
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from trading_system.controller import TradingSystemController
import logging
from datetime import datetime, timedelta


def setup_logging():
    """设置日志配置"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler('trading_system.log'),
            logging.StreamHandler(sys.stdout)
        ]
    )


def main():
    # 设置日志
    setup_logging()
    logger = logging.getLogger(__name__)

    logger.info("Starting Quantitative Trading System with 5-Layer Architecture...")

    try:
        # 创建交易系统控制器
        # 注意：在实际环境中，execution_mode 可以是 "backtest", "paper", 或 "live"
        controller = TradingSystemController(
            db_path="quant_trading_system.db",
            execution_mode="backtest"  # 开始使用回测模式
        )

        # 定义测试股票池
        symbols = ["AAPL", "GOOGL", "MSFT", "TSLA", "AMZN", "META", "NVDA", "SPY", "QQQ"]

        logger.info(f"Using symbols: {symbols}")

        # 初始化系统（下载并检查数据）
        logger.info("Initializing system...")
        controller.initialize_system(symbols)

        # 准备时间范围
        end_date = datetime.now().strftime('%Y-%m-%d')
        start_date = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')

        logger.info(f"Running trading cycle from {start_date} to {end_date}")

        # 执行一个完整的交易周期
        success = controller.run_one_cycle(symbols, start_date, end_date)

        if success:
            logger.info("✅ Trading cycle completed successfully!")

            # 获取系统状态
            status = controller.get_system_status()
            logger.info(f"📊 System Status: {status}")

            # 展示各层的关键指标
            logger.info("\n🔍 Layer-by-Layer Summary:")
            logger.info("- Data Layer: Raw data fetched and stored")
            logger.info("- Factor Layer: Technical indicators calculated")
            logger.info("- Strategy Layer: Target positions computed")
            logger.info("- Execution Layer: Orders processed")
            logger.info("- Risk Layer: Monitoring active")
        else:
            logger.error("❌ Trading cycle failed!")

        # 关闭系统
        controller.close()
        logger.info("🔒 Trading system closed.")

    except Exception as e:
        logger.error(f"💥 System Error: {e}")
        logger.exception("Full traceback:")  # 输出完整堆栈跟踪
        return 1

    return 0


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)