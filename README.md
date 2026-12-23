# Agent Sessions Manager

一个 Windows 桌面工具，用深色双栏界面管理 Claude Code、Antigravity CLI、Codex 和 ZCode 的本地会话。它直接读写各客户端的标题和索引，按会话 ID 定位正文、历史与附属文件。关闭窗口即退出，无需后台服务或第二份会话库。

**这个仓库面向二次开发。** 适配器依赖客户端内部的目录结构、数据库字段和命令行输出。建议先运行合成测试，核对目标版本的存储格式，再决定哪些写入操作可以启用。

## 能做什么

| 来源 | 重命名 | 删除与清理 |
| --- | --- | --- |
| Claude Code | 在会话 JSONL 中追加原生 `custom-title` 事件 | 删除正文和可归属的子会话、工具输出、输入历史等 |
| Antigravity CLI | 同步摘要库、标题标注与恢复列表缓存 | 先核对 CLI 列表和原生预演，再调用原生命令并复查索引 |
| Codex | 同步线程名称、桌面目录和名称索引，保留原始消息 | 保护客户端中的普通会话，清理遗留正文、历史、图片和内部任务 |
| ZCode | 同步桌面任务名与 CLI 自定义标题 | 核对桌面任务和 CLI 两端的状态，保留共享引用，清理专属缓存、工具输出和快照 |

左栏选择会话，右栏核对完整名称、工作区、ID 和删除条件。点击「重命名」或在左栏按 F2，直接编辑右栏标题。Enter 保存，Esc 取消，切换会话会放弃未保存的修改。

顶部的「全部来源」和四个 Agent 只显示和统计正常会话，包含已归档会话。普通 Codex、ZCode 会话需要在原客户端归档并永久删除后，再回到面板按 F5 扫描。仅归档的会话仍受保护。

**「残留」汇总四个来源，可能包含完整对话。** 这里既有已删除会话留下的文件，也有部分不在客户端列表中显示的子代理、生图、测试等内部任务。判断依据包括来源字段、父子关系和客户端索引。可以逐条删除，或点击「清理全部残留」核对跨客户端清理范围。

## 先用合成数据试运行

准备 Windows、Python 3.12 和 PowerShell。在仓库根目录执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
.\tests\run.ps1
.\.venv\Scripts\python.exe -B -m tests.view
```

测试使用临时目录和模拟数据库。最后一条命令用模拟会话渲染界面，截图写入 `runtime/qa/`。默认测试会跳过需要外部 Antigravity CLI 的用例。

需要验证原生客户端时，可以单独启用以下测试。只指定自己信任的可执行文件。

- **Antigravity**　将当前 PowerShell 进程的 `ASM_AGY_EXE` 设为 `agy.exe` 的绝对路径，再执行 `.\tests\run.ps1`。适配器仅允许对已校验的 CLI 版本 `1.6.1` 执行写入。升级时应先重新验证原生预演、摘要格式和删除行为。
- **Claude Code**　在虚拟环境安装 `pywinpty`，将 `ASM_CLAUDE_EXE` 设为 `claude.exe` 的绝对路径，执行 `.\.venv\Scripts\python.exe -B -m tests.cli_check`。该测试用独立配置目录生成一条会话，核对重命名与删除后的 `/resume` 列表。

## 连接本地客户端

直接启动会读取当前 Windows 用户的实际数据。先备份重要会话并退出相应客户端及后台进程，检查 [local_adapters](session_manager/service.py) 中的目录映射。

| 来源 | 默认发现位置 |
| --- | --- |
| Claude Code | `CLAUDE_CONFIG_DIR` 和用户目录下的 `.claude`，解析到同一位置时去重 |
| Antigravity CLI | 用户目录下的 `.gemini/antigravity-cli`，配置 `ASM_AGY_EXE` 后启用 |
| Codex | 用户目录下的 `.codex` |
| ZCode | 用户目录下的 `.zcode` |

```powershell
.\.venv\Scripts\python.exe -B main.pyw
```

也可以用 [构建脚本](launcher/build.ps1) 编译可选的 Windows 启动器。它依赖 .NET Framework 的 C# 编译器，生成的 EXE 仍需同目录下的源码和 `.venv`。

**永久删除不会经过回收站。** 本工具不处理云端副本或磁盘取证级擦除。共享数据库删除部分记录后，文件大小可能保持不变。跨数据库、外部命令和文件的操作无法保证整体回滚，遇到中断请重新扫描并检查备份。

## 从哪里开始改

以一次重命名为例，界面传入选中的会话和新标题，服务层调用适配器生成变更计划。提交前服务层再次检查会话状态、文件身份及共享引用。确认后才发生的变化会使原计划失效。

1. [会话模型与变更计划](session_manager/model.py) 定义 `Session`、`Plan` 及允许执行的操作。[存储层](session_manager/storage.py) 负责路径边界、链接检查和数据库事务。
2. [Claude Code](session_manager/claude.py)、[Antigravity](session_manager/antigravity.py)、[Codex](session_manager/codex.py) 和 [ZCode](session_manager/zcode.py) 分别实现 `scan()`、`plan()` 和 `residues()`。接入新来源时，先定义如何证明文件归属，以及哪些状态必须阻止删除。
3. [服务层](session_manager/service.py) 负责发现客户端、检查占用、重新生成计划并提交。[界面](session_manager/window.py) 负责筛选、操作和确认。
4. 从 [合成样例](tests/samples.py) 和 [残留清理用例](tests/test_residues.py) 开始，给新格式补充“仍被引用”“已恢复”“确认后发生变化”等反例。不要提交真实会话、数据库、日志或账号配置。

## 许可

本仓库的原创源码和文档采用 [MIT License](LICENSE)。仓库不附带客户端、第三方品牌图片或预编译程序。第三方依赖保留各自的许可条款，打包或分发时请核对 [PyQt 的许可说明](https://www.riverbankcomputing.com/software/pyqt/intro#license)。
