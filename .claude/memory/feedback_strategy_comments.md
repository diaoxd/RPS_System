---
name: strategy Chinese comment rule
description: All strategy classes must have a Chinese comment line above the class name explaining buy/sell logic
type: feedback
---

每个策略类必须在 class 定义前加一行汉字注释，格式：`# 买入：xxx ｜ 卖出：xxx`

**Why:** 用户要求快速理解策略的买卖方式，不用读 docstring 或代码。

**How to apply:** 每次新建或修改策略类时，在 class 定义上一行加上这行注释。
