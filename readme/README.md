# 量化交易系统 - 5层架构

本项目实现了完整的量化交易系统，采用清晰的5层架构设计，每层职责明确，相互解耦。

## 架构概述

### 第一层：数据基础设施层 (Data Infrastructure)
- **职责**：负责抓取、清洗、存储市场原始数据（量价、财报、分红等）
- **监控**：自动检查数据完整性，缺少数据时触发重试机制

### 第二层：因子与特征工程层 (Factor Engineering)  
- **职责**：从原始数据加工成策略可用的技术因子（均线、RSI、MACD等）
- **监控**：因子质量看板，缺失率超过5%时发出预警

### 第三层：策略内核层 (Strategy Engine)
- **职责**：核心策略逻辑，输入因子输出目标仓位
- **监控**：信号发散度监控，防止异常交易信号

### 第四层：执行与路由分发层 (Execution Layer)
- **职责**：将策略信号路由至不同环境（回测/模拟/实盘）
- **监控**：滑点与延迟监控

### 第五层：独立风险控制层 (Risk Control Layer)
- **职责**：独立的风险监控与控制，包含熔断机制
- **监控**：资产监控、网络心跳、异常处理

## 文件结构

```
trading_system/
├── __init__.py
├── controller.py          # 主控制器
├── data_infra/           # 数据基础设施层
│   └── data_layer.py
├── factor_engine/        # 因子工程层
│   └── factor_layer.py
├── strategy_engine/      # 策略引擎层
│   └── strategy_layer.py
├── execution_layer/      # 执行分发层
│   └── execution_layer.py
└── risk_control/         # 风险控制层
    └── risk_layer.py
```

## 快速开始

```bash
# 安装依赖
pip install pandas numpy yfinance scipy

# 运行系统
python main.py
```

## 配置

系统支持三种执行模式：
- `backtest`: 回测模式
- `paper`: 模拟交易模式  
- `live`: 实盘交易模式

## 设计特点

1. **职责分离**：每层功能单一，便于维护
2. **可扩展性**：易于添加新策略或新数据源
3. **安全性**：独立风控层确保系统安全
4. **监控完善**：各层均有监控和告警机制