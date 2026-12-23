---
name: kuonang
description: 上下文压缩中间件的纯标准库单文件算子：把工具输出、日志与大段文本压成
---

# 括囊 kuonang

上下文压缩中间件的纯标准库单文件算子：把工具输出、日志与大段文本压成

## 何时使用

- 定位：上下文压缩中间件的纯标准库单文件算子：把工具输出、日志与大段文本压成
- 详细能力边界与用法以本仓 README 为权威说明。

## 最小用法

```bash
python3 kuonang.py tool_output.json     # 压缩为统计摘要（JSON 或文本自动识别）
```

## 自检

```bash
python3 selftest.py
```
