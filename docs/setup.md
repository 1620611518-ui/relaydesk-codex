# 安装、验证与撤销

## 1. 选择使用范围

- 只想看原理，安装 Windows 版 Python 3.12 后运行 `python -X utf8 demo.py`。
- 想用本机看板，在项目目录运行 `python -X utf8 desk.py`。默认监听 `127.0.0.1:8787`。这两种方式都无需修改 Codex 设置。
- 想在其他项目自动使用，请先确认本机已安装 Codex 并使用当前 Windows 用户。下文适用于 Python 3.11 及以上，已在 Python 3.12 验证。推荐解压到普通的用户目录。

## 2. 可选的全局安装

先关闭正在运行的旧看板。已有同名工具、技能或定制过相关目录时，请先备份。不要在运行中的任务上直接更新文件。

```powershell
python -X utf8 publish_global.py
python -X utf8 publish_global.py --apply
```

第一条只检查，第二条通过 pip 在独立环境安装 [MCP 依赖](../requirements-mcp.txt)，随后复制运行文件和用户规则。未指定 `CODEX_HOME` 时，用户配置目录默认为 `%USERPROFILE%\.codex`。

| 位置 | 用途 |
|---|---|
| `%LOCALAPPDATA%\RelayDesk\app` | 独立运行副本 |
| `%LOCALAPPDATA%\RelayDesk\mcp-env` | MCP 专用 Python 环境 |
| `%LOCALAPPDATA%\RelayDesk\board.db` | 本机共享账本与任务内容 |
| `%LOCALAPPDATA%\RelayDesk\backups` | 覆盖原有文件前的本机备份，可能含个人规则 |
| 用户配置中的 `config.toml` | 注册 `[mcp_servers.relaydesk]`，不替换其他服务 |
| 用户配置中的 `AGENTS.md` | 添加由 `relaydesk:begin` 和 `relaydesk:end` 包围的协作规则 |
| 用户配置中的 `skills\relaydesk` | 如何分工、校验和回填 |

如果有 `AGENTS.override.md` 或冲突的旧注册，安装会停止。请先检查现有自定义设置。重复安装同一版本会保留账本。安装后，本仓库的本地改动需要重新执行安装才会同步到运行副本。

## 3. 确认安装成功

在仓库目录的 PowerShell 中执行以下命令。

```powershell
$python = Join-Path $env:LOCALAPPDATA 'RelayDesk\mcp-env\Scripts\python.exe'
& $python -I -B -X utf8 check_mcp.py
```

看到 `MCP OK` 说明已安装副本的五个工具可用，临时批次已完成失败、修正和复测。检查使用独立端口和临时账本，不创建 Codex 对话。若已安装 Codex CLI，可再用 `codex mcp get relaydesk` 核对注册。

新建对话并试用 [README 中的仓储题](../README.md)。如工具未出现，检查当前配置目录、项目级指令、工具开关，必要时重启客户端。远程环境、其他系统用户和独立配置目录需要分别安装。在工作区禁用 MCP 时仍可单独运行离线示例。

## 4. 可选的 DeepSeek 辅助

1. 默认保持离线即可。需要外部建议时，先检查 [模型与费率配置](../delegation.py)、[预算有效期](../dispatch.py) 和自己的服务账户。代码中的模型名及价格是开发时的配置，可能变化。价格参考过期后付费批次会停止，请先核实并更新配置和测试。
2. 使用自己的 Windows 账户运行 `python -X utf8 connect.pyw`。输入自己的密钥后，连接窗口会向 DeepSeek 查询模型列表，校验成功后存入 Windows 凭据管理器。不要把密钥写进聊天、项目文件或截图。该入口依赖 Python 的 Tk 功能。
3. Flash 和片段开发路径还需要兼容的 OpenCode CLI。程序默认查找 `%LOCALAPPDATA%\Programs\OpenCode-CLI\opencode.exe`。已装到其他位置时先核对 [relay.py](../relay.py) 的 `EXE`，更改后重新安装。Pro 审查直接走 API。
4. 只用可分享的虚构或脱敏材料申请一份草稿。打开电脑端看板，检查发送内容、模型、轮数和费用预留，再决定是否确认。不要让模型替你点击确认。

## 费用和隐私

- 规则里的离线指本机验收流程。Codex 自身仍按所选服务处理对话，可能消耗订阅额度。安装依赖会访问软件包源。
- 30 元是本工具按月维护的本地估算预算。其他应用的开销需自行登记，实际账单以服务商记录为准。请求中断后先核对账单再处理预留，避免重复发送。
- 本机任务历史可能包含测试输入、代码片段、OCR 文字和审核结果。图片本身不进入账本。各项目共享账本，同一系统用户下没有独立的项目访问权限。
- 手机分享仅在主动开启后提供临时只读视图。不要公开转发二维码或把服务端口映射到公网。详见[安全说明](../SECURITY.md)。

## 5. 停用与卸载

1. 关闭手机分享，等待执行中的任务结束，从看板停止服务。
2. 只想关闭自动协作时，从用户配置 `AGENTS.md` 中移除对应标记段，保留其他规则。若也不希望按任务自动匹配技能，将 `skills\relaydesk` 移出技能目录。
3. 要停用 MCP，可在 Codex 设置里移除 RelayDesk，或使用 `codex mcp remove relaydesk`。新建对话验证。
4. 需要释放空间时，核对位置后移除专用 `app` 和 `mcp-env`。保留账本、备份和原有项目。若曾连接 API，可在 Windows 凭据管理器中检查 `Codex-DeepSeek/local-team-v1` 是否仍被其他工具使用，再决定是否移除。
