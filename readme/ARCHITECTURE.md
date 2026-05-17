# 量化交易系统 - 5层架构

## 项目概述

这是一个采用5层架构设计的量化交易系统，每层职责明确，高度解耦，具备完善的监控和风险控制机制。

## 架构设计

### 第一层：数据基础设施层 (Data Infrastructure)
- **职责**：获取市场原始数据（价格、财务报告等），清洗并存储到数据库
- **监控**：数据完整性检查，自动重试机制
- **文件**：`trading_system/data_infra/data_layer.py`

### 第二层：因子与特征工程层 (Factor Engineering)
- **职责**：从原始数据计算技术指标（均线、RSI、MACD等）
- **监控**：因子质量看板，缺失率超过5%预警
- **文件**：`trading_system/factor_engine/factor_layer.py`

### 第三层：策略内核层 (Strategy Engine)
- **职责**：基于因子数据生成交易信号，输出目标仓位
- **监控**：信号发散度检查，防止异常交易
- **文件**：`trading_system/strategy_engine/strategy_layer.py`

### 第四层：执行与路由分发层 (Execution Layer)
- **职责**：将交易信号路由到不同环境（回测/模拟/实盘）
- **监控**：滑点与延迟监控
- **文件**：`trading_system/execution_layer/execution_layer.py`

### 第五层：独立风险控制层 (Risk Control Layer)
- **职责**：独立风险监控，熔断机制，应急处理
- **监控**：资产监控、网络心跳、异常处理
- **文件**：`trading_system/risk_control/risk_layer.py`

## 核心特性

### 模块化设计
- 每层独立开发、测试和部署
- 支持快速迭代和功能扩展

### 完整监控体系
- 数据层：完整性检查
- 因子层：质量监控
- 策略层：信号分析
- 执行层：性能监控
- 风控层：全方位保护

### 多环境支持
- 回测环境：历史数据验证
- 模拟环境：实时数据测试
- 实盘环境：真实交易执行

## 文件结构

```
trading_system/
├── __init__.py                    # 模块初始化
├── controller.py                  # 主控制器，协调各层
├── data_infra/                   # 数据基础设施层
│   └── data_layer.py             # 数据获取、清洗、存储
├── factor_engine/                # 因子工程层
│   └── factor_layer.py           # 技术指标计算、质量监控
├── strategy_engine/              # 策略引擎层
│   └── strategy_layer.py         # 策略逻辑、信号生成
├── execution_layer/              # 执行分发层
│   └── execution_layer.py        # 订单执行、路由分发
└── risk_control/                 # 风险控制层
    └── risk_layer.py             # 风险监控、熔断机制
```

## 使用方法

### 安装依赖
```bash
pip install -r requirements.txt
```

### 运行演示
```bash
python demo.py
```

### 自定义配置
```python
# 创建交易系统实例
controller = TradingSystemController(
    db_path="your_db.db",           # 数据库路径
    execution_mode="backtest"       # 执行模式: backtest/paper/live
)

# 运行交易周期
controller.run_one_cycle(
    symbols=["AAPL", "GOOGL"],     # 交易标的
    start_date="2023-01-01",       # 开始日期
    end_date="2023-12-31"          # 结束日期
)
```

## 配置选项

### 执行模式
- `backtest`：回测模式，使用历史数据验证策略
- `paper`：模拟交易，使用实时数据但不真实下单
- `live`：实盘交易，执行真实买卖订单

### 风控参数
- 日亏损阈值：3%
- 单股仓位上限：10%
- 整体杠杆上限：1.5倍
- 心跳间隔：5秒
- 熔断机制：连续失败自动平仓

## 扩展指南

### 添加新策略
1. 继承 `BaseStrategy` 类
2. 实现 `calculate_signal` 方法
3. 在策略引擎中注册新策略

### 添加新因子
1. 在因子工程层添加计算方法
2. 更新质量监控指标
3. 测试因子有效性

### 添加新风控规则
1. 在风控层添加检查逻辑
2. 设置阈值参数
3. 实现应急处理流程

## 优势

1. **清晰分层**：职责明确，便于维护
2. **高内聚低耦合**：模块间依赖最小化
3. **完整监控**：全方位的异常检测和处理
4. **安全可靠**：多层风险控制保障资金安全
5. **易于扩展**：支持快速添加新策略和功能