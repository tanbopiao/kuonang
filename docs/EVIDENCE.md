# EVIDENCE · 声称即对账

## 声称即对账表

| 产品声称 | 证据类型 | 如何复现 | 预期结果 |
| --- | --- | --- | --- |
| 上下文压缩中间件的纯标准库单文件算子：把工具输出、日志与大段文本压成 | README 审读 | 阅读 README.md 开头定位节 | 定位与仓库内容一致 |
| 可经 `python3` 运行 | 命令实测 | `python3 kuonang.py tool_output.json     # 压缩为统计摘要（JSON 或文本自动识别）` | 命令可跑通，输出与 README 一致 |

## 证据待补

本仓为存量仓，产品能力的逐项对账表待补；当前以 README 为权威说明，未在此编造数值。

## 一键复现

```bash
python3 kuonang.py tool_output.json     # 压缩为统计摘要（JSON 或文本自动识别）
python3 selftest.py
```

## 回链

维护者站点与成果总册：[huodouai.com](https://huodouai.com)
