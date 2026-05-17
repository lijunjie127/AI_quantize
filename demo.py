"""
量化交易系统 - 5层架构演示
"""

import sys
import os
import logging
from datetime import datetime, timedelta

# 添加模块路径
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from trading_system.controller import TradingSystemController


def setup_logging():
    """设置日志"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler('trading_system_demo.log'),
            logging.StreamHandler(sys.stdout)
        ]
    )


def demo_basic_functionality():
    """演示基础功能"""
    print("=" * 60)
    print("📈 量化交易系统 - 5层架构演示")
    print("=" * 60)

    print("\n📋 系统架构概览:")
    print("   📊 第一层: 数据基础设施层 - 获取并清洗市场数据")
    print("   🔢 第二层: 因子工程层 - 计算技术指标因子")
    print("   🧠 第三层: 策略引擎层 - 生成交易信号")
    print("   🚀 第四层: 执行分发层 - 执行订单并路由")
    print("   🛡️  第五层: 风险控制层 - 监控风险并熔断")

    print("\n🔧 初始化交易系统...")

    # 初始化系统（回测模式）
    controller = TradingSystemController(
        db_path="demo_trading.db",
        execution_mode="backtest"
    )

    # 示例股票池
    symbols = ["AAPL", "GOOGL", "MSFT", "TSLA", "AMZN"]
    print(f"💰 选择的股票池: {symbols}")

    # 时间范围
    end_date = datetime.now().strftime('%Y-%m-%d')
    start_date = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
    print(f"📅 时间范围: {start_date} 到 {end_date}")

    try:
        print("\n🔄 运行单个交易周期...")

        # 运行一个交易周期
        success = controller.run_one_cycle(symbols, start_date, end_date)

        if success:
            print("✅ 交易周期执行成功!")

            # 显示系统状态
            status = controller.get_system_status()
            print(f"\n📊 系统状态:")
            print(f"   运行状态: {'运行中' if status['running'] else '已停止'}")
            print(f"   交易暂停: {'是' if status['trading_halted'] else '否'}")
            print(f"   执行模式: {status['execution_mode']}")
            print(f"   当前持仓: {len(status['current_positions'])} 只股票")

            print("\n🎯 各层功能验证:")
            print("   ✅ 数据层: 已获取并存储市场数据")
            print("   ✅ 因子层: 已计算技术指标")
            print("   ✅ 策略层: 已生成交易信号")
            print("   ✅ 执行层: 已处理订单")
            print("   ✅ 风控层: 已完成风险检查")

        else:
            print("❌ 交易周期执行失败!")

    except Exception as e:
        print(f"❌ 执行过程中出现错误: {e}")
        import traceback
        traceback.print_exc()

    finally:
        # 关闭系统
        controller.close()
        print("\n🔒 系统已关闭")

    print("\n" + "=" * 60)
    print("✨ 演示完成!")
    print("=" * 60)


def main():
    setup_logging()
    logger = logging.getLogger(__name__)

    logger.info("Starting Quantitative Trading System Demo")

    try:
        demo_basic_functionality()
        return 0
    except KeyboardInterrupt:
        print("\n⚠️  用户中断操作")
        return 1
    except Exception as e:
        logger.error(f"Demonstration failed: {e}")
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)