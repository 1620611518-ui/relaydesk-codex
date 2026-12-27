# 为什么把验收放在本机

模型可以提出候选代码，程序负责判断候选在给定用例上是否通过。独立输入由本机保留，可以发现只满足公开样例的答案。Codex 能在原批次接手返工，后续审查能看见哪些输入曾经失败。

```mermaid
flowchart TD
    C[Codex 分解任务] --> M[MCP 工具]
    M --> D[本机任务队列]
    D --> L[离线候选]
    D --> P[可选付费草稿]
    P --> A{电脑端确认}
    A -->|不发送| W[保留草稿]
    A -->|确认后| S[DeepSeek]
    L --> V[公开用例和本地独立用例]
    S -->|表达式| V
    S -->|片段或审查意见| R[Codex 复核]
    V -->|通过| R
    V -->|失败| F[原批次修复并追加输入]
    F --> V
    R --> T[项目测试与最终修改]
```

## 跟踪一条任务

以 [demo.py](../demo.py) 为例，托盘候选 `n//12` 的常规测试全部通过。独立测试发现 13 件需要两个托盘。程序保存首次失败，接手者提交 `(n+11)//12` 并添加新输入。验证器重新检查原用例和新用例，确认后才记录修复。演示用固定修复，实际协作由 Codex 判断修法。

| MCP 工具 | 用途 |
|---|---|
| `get_budget` | 查询本机月预算、已用金额与预留 |
| `delegate_task` | `offline` 本机验收、`flash` 批量候选或 `patch` 片段开发草稿 |
| `get_progress` | 获取状态，可短暂等待 |
| `get_results` | 查看候选、失败项和历史摘要 |
| `delegate_review` | `local` 追加测试、`resolve` 回填修复、`receipt` 记录图文结论、`pro` 创建审查草稿 |

[参数格式和示例](../skills/relaydesk/references/formats.md)包含可以直接复用的输入。状态 `handoff` 表示需要接手，`review` 表示候选待审核。相同派发请求可复用原批次。工具不提供付费确认或自动合并操作。

## 从代码入手

1. [relay_mcp.py](../relay_mcp.py) 注册五个工具，按需启动本机服务，并校验本机服务身份。
2. [desk.py](../desk.py) 负责网页、电脑端确认和临时手机查看。[web](../web) 存放前端资源。
3. [delegation.py](../delegation.py) 负责批次、局部重试、请求范围和结果回填。[dispatch.py](../dispatch.py) 管理 SQLite 队列、表达式求值和预算预留。
4. [relay.py](../relay.py) 与 [team.py](../team.py) 是可选外部模型路径。[vault.py](../vault.py) 处理 Windows 凭据。
5. [capture.py](../capture.py) 和 [local_ocr.ps1](../local_ocr.ps1) 处理图文任务。[local_repair.py](../local_repair.py) 在内存中预览逐行修改。
6. [tests](../tests) 覆盖离线流程、拒收无效输入、预算中断、身份校验和安装配置等。提交修改前先跑测试和离线示例。

## 怎么衡量值不值得

比较同一题目、同一组独立测试下的直接开发与辅助开发。分别记录 Codex 输入、缓存输入、输出、外部调用成本、返工次数和最终测试结果。工具调用也有开销，简单任务通常直接处理更好。

[成本示例](../examples/rework-010/scenarios.json)保留了一次六文件样例的汇总与模拟返工数据。页面中的 009 和 010 是实验编号，与新安装后的任务编号无关。这里没有原始私有日志，也没有据此承诺固定的节省比例。
