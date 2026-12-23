# 括囊 kuonang

> 保存网络锚点：[github.com/tanbopiao](https://github.com/tanbopiao)（网络枢纽）· [huodouai.com](https://huodouai.com)（维护者站点）· 对齐收编网络装修标准
<!-- mcp-name: io.github.tanbopiao/kuonang -->

> 卷而怀之。——《论语·卫灵公》

上下文压缩中间件的纯标准库单文件算子：把工具输出、日志与大段文本压成
统计摘要，原文收进本地囊中，凭 ref 随时可取回。
**压缩为默认，原文可取回，零改动接入。**

## 名字出处

「括囊」取自《周易·坤卦》初六爻辞：「括囊，无咎无誉。」
束紧囊口，把东西收进袋中——正是「压缩为默认、原文可取回」这件事的
写照：大段内容压成摘要递出去，原文完整收在本地囊中，需要时凭 ref
原样取回，一字不差。

## 用法

### 命令行

```bash
python3 kuonang.py tool_output.json     # 压缩为统计摘要（JSON 或文本自动识别）
python3 kuonang.py --retrieve <ref>     # 凭 ref 取回原文（逐字节一致）
python3 kuonang.py --stats              # 囊中盘点：条目、字节、类型分布
python3 kuonang.py --max-items 10 a.json b.log  # 调整数组摘要保留条数
```

### MCP stdio 服务

```bash
python3 kuonang.py --mcp
```

JSON-RPC 2.0 over stdio（换行分帧），提供三个工具：

| 工具 | 说明 |
| --- | --- |
| `compress` | 原文 → 统计摘要信封（含 ref、节省率）；原文入本地囊 |
| `retrieve` | 凭 ref 取回囊中原文，完整、逐字节一致 |
| `stats` | 囊中盘点：条目数、原始字节总量、类型分布 |

零依赖：`python3 kuonang.py --mcp` 即服务，无需安装任何包。

### 压缩策略

- **JSON 数组**（同构对象列表）：保留 top-K 代表条目（默认 5）＋字段级
  统计（类型分布、数值极差/均值、字段基数、文本最大长度）——一条摘要
  说清两千条日志的形状。
- **超长字符串**：替换为长度＋头部预览的引用占位。
- **纯文本**：行统计＋连续重复行折叠（`…×N`）＋头部保留。
- **不省反涨**：输入太小时如实标注 `passthrough`，不虚报节省率。

原文存储位置：`~/.kuonang/`（可用环境变量 `KUONANG_HOME` 重定向），
gzip 压缩落盘、原子写入、幂等去重（同内容同 ref）。

## 与上游的取舍

上游 [headroomlabs-ai/headroom](https://github.com/headroomlabs-ai/headroom)
（Apache-2.0）是插在 Agent 与模型之间的本地压缩中间件：ContentRouter
按内容类型路由压缩器、CCR 可逆压缩、CacheAligner 保 prompt cache，
四入口（wrap/proxy/SDK/MCP），官方基准综合省 21–57%。

括囊是**独立重写、无代码血缘**的轻量提炼，只保留核心场景
（SmartCrusher 式 JSON 统计压缩＋CCR 可逆思想）：

| 维度 | 上游 Headroom | 括囊 kuonang |
| --- | --- | --- |
| 形态 | Node.js 多模块工程 | 单文件纯标准库（Python 3.10+） |
| 依赖 | 完整工程依赖树 | 零依赖 |
| 入口 | wrap/proxy/SDK/MCP 四入口 | CLI＋MCP stdio 两入口 |
| 压缩器 | JSON/AST 代码/prose 小模型路由 | JSON 统计＋文本折叠（无模型） |
| 可逆 | CCR 本地留存＋retrieve 兜底 | 本地 gzip 囊＋retrieve，逐字节一致 |
| 实测 | 综合省 21–57%（官方基准） | 同构日志数组省 99%+（见下） |
| 资源 | 完整服务形态 | 峰值内存约 19MB，单次压缩毫秒级 |

不虚报对齐度：AST 代码压缩、prose 小模型压缩、prompt cache 对齐是上游
的能力，括囊做不到的边界如实标注——代码与自然语言散文只做行级折叠与
统计，不做语义压缩。

### 实测数据（本仓 corpus 样本）

| 输入 | 原始 | 摘要 | 节省 | 耗时 |
| --- | --- | --- | --- | --- |
| 2000 条服务日志（JSON 数组） | 262,781 B | 1,135 B | 99.6% | 12 ms |
| 峰值内存 | — | — | — | 18.9 MB |

## 安全设计

- **无网络面**：不接受 URL、不外发数据，设计上消除 SSRF。
- **ref 严格校验**：仅接受 16 位小写十六进制，路径穿越、注入一律拒绝。
- **输入上限**：单次 50MB，囊中软上限 1GB（超限拒绝并提示，不静默丢弃）。
- **高基数封顶**：字段基数统计封顶 1000，防恶意输入撑爆内存。
- **深度护栏**：递归遍历深度上限 64，深度炸弹不崩。
- **原子写入**：临时文件＋rename，进程中断不留半截数据。

## 红蓝自攻

`selftest.py` 内置 61 项检查（蓝方功能对齐＋红方攻击面：ref 注入、
路径穿越、超大输入、畸形输入、深度炸弹、高基数、囊满、原子性、CLI
退出码），当前 61/61 全过：

```bash
python3 selftest.py
```

## 复刻哲学

功能可以复刻、架构可以复刻、逻辑可以复刻——代码算子由自己生成完善，
达到同样的功能与能力，而资源占用降低一个数量级。

## 致谢

- 上游项目：[headroomlabs-ai/headroom](https://github.com/headroomlabs-ai/headroom)（Apache-2.0），
  其 SmartCrusher JSON 统计压缩与 CCR 可逆压缩思想是本算子的对标来源。
- 本仓库为独立重写实现，与上游无代码血缘；上游采用 Apache-2.0，
  本仓库采用 MIT，各自独立。

## License

MIT


## FAQ

**What is kuonang?**
括囊 kuonang (kuonang) — 上下文压缩中间件的纯标准库单文件算子：把工具输出、日志与大段文本压成 统计摘要，原文收进本地囊中，凭 ref 随时可取回。. It is an original work of the tanbopiao preservation network, aligned with the network's curation standard and actively maintained.

**Who maintains this repository?**
The [tanbopiao preservation network](https://github.com/tanbopiao) — maintainer site: [huodouai.com](https://huodouai.com).

**Is this part of a larger network?**
Yes. It belongs to the [tanbopiao preservation network](https://github.com/tanbopiao), whose curation standard this repository follows; see [huodouai.com](https://huodouai.com) for the maintainer site.

## Agent 一键接入

```bash
python3 kuonang.py tool_output.json     # 压缩为统计摘要（JSON 或文本自动识别）
```

- 自装手册：[docs/agent-setup.md](docs/agent-setup.md)
- 技能卡：[SKILL.md](SKILL.md)
