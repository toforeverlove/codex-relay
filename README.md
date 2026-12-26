# Codex Relay

在 **Antigravity** 里和 Gemini 讨论需求，由本机 **Codex** 改文件、跑测试，再由 **Gemini** 检查实际结果。你可以在同一个聊天里确认方案、查看验收结果，或按任务编号继续返工。

**Windows 和 macOS 共用一个安装包。** 支持普通文件夹、Git 仓库和独立工作树。在每台电脑分别安装和登录，旧电脑上的任务编号与会话不会自动迁移。

[下载 v1.2.0 通用包](https://github.com/toforeverlove/codex-relay/releases/download/v1.2.0/codex-relay-v1.2.0.zip) · [版本与校验文件](https://github.com/toforeverlove/codex-relay/releases/tag/v1.2.0) · [指定模型、强度和 Fast](#指定模型推理强度和-fast) · [准备环境](#准备环境) · [手动安装](#手动安装) · [第一次验证](#第一次验证) · [日常使用规范](#日常使用规范) · [调试与排错](#调试与排错)

## 交给 Agent 下载和安装

在能访问本机的 Agent 里打开**要使用技能的项目**，复制下面一段话。执行安装的 Agent 需要本机文件访问、命令执行和这个私有仓库的读取权限。安装后在 Antigravity 的本地工作区使用技能。

```text
请把私有仓库 https://github.com/toforeverlove/codex-relay 的 v1.2.0 安装到我当前打开的本地项目。先识别 Windows 或 macOS，项目不明确时只问我目标路径。使用已有 GitHub 授权，把 Release 中的 codex-relay-v1.2.0.zip 和 SHA256SUMS 下载到项目外，校验通过后完整解压，保留独立核验工具。也可直接检出同名版本标签。若无权限请提示我登录有权账号，不索要令牌。阅读 README，核对 Python 3.9+ 和本机 Codex CLI，按系统选择 Python 启动器，运行 install.py 并通过 --project 传入项目绝对路径。仅当安装器明确识别出未改动的 v1.0.0 或 v1.1.0 时，可加 --upgrade 备份升级。不要覆盖本地修改、初始化 Git 或更改全局设置。安装失败就停止。核对四个技能文件后，在项目根目录运行 relay.py 的 check 自检，不启动模型任务。最后告诉我版本、安装路径、Codex 入口和登录状态、核验工具位置及下一步。
```

## 指定模型、推理强度和 Fast

在 Antigravity 里直接说你要的执行设置。Gemini 从你的要求里提取偏好，Skill 校验后把它们交给本机 Codex。只修改执行方的本次任务设置，不改全局默认，也不改变规划和审核用的 Gemini。

| 目的 | 可以发给 Gemini 的完整请求 |
| --- | --- |
| 查支持范围 | /codex-relay 列出我的 Codex 模型、可用推理强度和 Fast 支持情况，不执行任务。 |
| 只预览 | /codex-relay 用 GPT-6.3 Astra，极致推理，开启 Fast，只预览参数。 |
| 新任务 | /codex-relay 新建 list-01，用 GPT-6.3 Astra，高推理，关闭 Fast。列出一级子目录，禁止修改业务文件，完成后复核。 |
| 只改两项 | /codex-relay 继续 list-01，推理改为中等，打开 Fast，其他保持。按字母顺序重新列出并复核。 |
| 指定新模型 | /codex-relay 继续 list-01，换用 GPT-6.2 Sol，推理强度 High，关掉快速模式。检查有无遗漏。 |

**如何理解选择结果**

- 新任务里省略的选项交给本机 Codex 默认设置处理。若你的默认设置已开 Fast，希望这次不用加速，请说“关闭 Fast”。同一任务返工继承上一次成功请求的显式选项。不同任务互相独立。
- 低、中等、高、超高、最大、极致依次对应 Low、Medium、High、XHigh、Max、Ultra。不同模型可选档位有区别。模型名不唯一、可选档位不匹配时会停止。所列能力来自当前 CLI 目录，账号权限及后端可用性以执行结果为准。
- [Fast 模式](https://learn.chatgpt.com/docs/agent-configuration/speed) 和推理强度各自独立。开启 Fast 会请求优先服务，可能消耗更多额度。说“尽快处理”不会主动打开 Fast。校验工具会分别显示各轮请求和 Codex 会话当前配置。CLI 可能转换实际请求档位，服务层信息也可能缺失，工具无法证明后台实际计费或速度。
- 只预览不会启动模型任务或创建任务记录。模型查询和预览会读取本机 Codex 信息。示例名称仅在本机清单支持时可用。

## 准备环境

两种系统都需要在本机打开 Antigravity、选择可用的 Gemini，并让 Codex CLI 完成登录。只在 Git 项目中需要 Git。普通文件夹可以直接选用。建议使用 Codex CLI 0.180.0 或更新的兼容版本。安装器仅复制技能文件，不会安装软件、更改系统配置或发送模型任务。

| | Windows 原生环境 | macOS |
| --- | --- | --- |
| Python | [Python 3.9 或以上](https://www.python.org/downloads/windows/)，建议保留 Tcl/Tk 和 Python 启动器，确保 py 或 python 可用 | 系统 Python 3.9 或以上，缺失时检查 Mac 命令行开发工具 |
| Codex | 按 [OpenAI 的 Windows 安装说明](https://learn.chatgpt.com/docs/cli) 安装 Codex CLI，用 Windows 终端打开一次并登录。确认本机能找到 codex.exe 或 npm 安装的 codex.cmd | 优先使用应用程序文件夹中 ChatGPT.app 自带的 Codex，其次查找已安装的 Codex CLI |
| 安装入口 | **install-windows.cmd** | **安装到项目.command** |
| 调用核验入口 | **verify-windows.cmd** | **核验Codex调用.command** |

Windows 直接用本地磁盘上的项目和原生 PowerShell，无需额外配置 WSL。若只在 WSL 内安装了 Codex，Windows 侧仍需准备可用的原生 CLI。桌面应用已登录时也请以本技能自检显示的实际 CLI 登录状态为准。安装 Python 或 Codex 后，请完全退出并重启 Antigravity 以刷新环境。

## 手动安装

1. 用有权限的 GitHub 账号打开 [v1.2.0](https://github.com/toforeverlove/codex-relay/releases/tag/v1.2.0)，在 **Assets** 下载 **codex-relay-v1.2.0.zip** 和 **SHA256SUMS**。可让 Agent 对照校验文件检查压缩包，校验失败就停止。完整解压到项目外，保留文件夹供以后核验。
2. 双击上表对应的安装入口，选择在 Antigravity 中打开的项目根文件夹。每个项目安装一次。同版会保留现状。原版 v1.0.0 和 v1.1.0 可按弹窗提示备份升级。若含本地改动，安装器会停止。
3. 重新打开 Antigravity 本地项目，选择 Gemini，输入 `/codex-relay`。若没有显示，先看[调试与排错](#调试与排错)。

**手动复制也可以。** 将解压目录里直接含有 SKILL.md 的 **codex-relay** 子文件夹复制到项目的 `.agents/skills/` 下。缺少的上级目录可以创建，遇到同名目录先核对内容。项目中应有以下四个文件。

| 相对项目根目录的路径 | 用途 |
| --- | --- |
| `.agents/skills/codex-relay/SKILL.md` | Gemini 读取分工、交接和复核规则 |
| `.agents/skills/codex-relay/scripts/relay.py` | 调用 Codex、记录回执并续接会话 |
| `.agents/skills/codex-relay/scripts/runtime_support.py` | 识别 Codex 位置、管理项目记录和跨进程锁 |
| `.agents/skills/codex-relay/scripts/selection.py` | 识别独立的偏好短语，校验模型、推理档位和 Fast |

<details>
<summary>供安装 Agent 使用的无弹窗入口</summary>

以下从解压目录运行。Windows 的 Python 前缀为 `py -3 -I -X utf8`，没有 py 时使用 `python -I -X utf8`。macOS 使用 `/usr/bin/python3 -I -X utf8`。将下列参数接在 Python 前缀后面，替换占位内容并为带空格的路径保留引号。

- 安装使用 `install.py --project "项目绝对路径"`。仅对原版 v1.0.0 和 v1.1.0 可加 `--upgrade`。
- 自检先切换到已安装技能的项目根目录，再使用 `.agents/skills/codex-relay/scripts/relay.py check`。
- 核验回到解压目录，使用 `verify.py --project "项目绝对路径" --task 任务编号`。已核实返回 0，未核实返回非零值。
- 安装后按相同自检路径把 check 换成 models 即可列出模型。用 preview 预览，start 和 fix 执行。参数和正文的传入方式见 [技能说明](codex-relay/SKILL.md)。指定 Fast 的返工通过 Codex CLI 本地服务在原会话上发起。
- Windows 如果 PowerShell 传入中文乱码，请按 [SKILL.md](codex-relay/SKILL.md) 约定使用 UTF-8，或对 start、review、fix 使用 `--input-file "UTF-8 文本路径"`。

</details>

## 第一次验证

### 1. 检查环境

在 Antigravity 的 Gemini 聊天中发送下列请求。

> /codex-relay 只做环境自检，告诉我打开的项目目录、项目模式、Codex 版本和登录状态。不要启动任务。

预期能看到普通文件夹或 Git 模式、Codex 版本和登录成功提示。自检不会向 Codex 发送任务，也无法单独证明模型能完成请求。

### 2. 交接一个只读任务

> /codex-relay 新建任务 relay-check-01。先概括方案，再通过本技能把任务交给本机 Codex。让 Codex 通过终端列出项目根目录下非隐藏的一级子文件夹名称与总数，没有就报告 0。不要读取文件内容、修改业务文件或安装依赖。请你独立复核结果，保存审核意见，并告诉我任务编号、Codex 会话编号和两边的统计结果。

第一次实际交接会产生本地任务记录，并可能消耗两个平台的使用额度。若目录名称也属于敏感信息，先用临时示例项目验证。编号用过后请另换一个，例如 `relay-check-02`。

### 3. 从 Codex 一侧核对

完成后在解压目录里双击 Windows 的 **verify-windows.cmd** 或 macOS 的 **核验Codex调用.command**，选择相同项目和任务编号。只有一条记录时会自动选中。核验器通过本机 Codex 读取该会话最近 10 轮，在已完成的轮次中核对最后一次交接的工作目录、会话编号、任务正文和最终回执。

| 看到的结果 | 可以确认什么 |
| --- | --- |
| 已核实 Codex 收到任务并完成回复 | Codex 侧保存了匹配的任务与回复 |
| 终端命令成功数大于 0 | 本轮确实运行过命令。再核对目录清单和总数，确认做对了事 |
| 已记录审核意见 | 交接记录中有本轮审核文本，工具无法鉴别审核模型的身份或判断结论是否正确 |

**可选的续接验证**　在同一项目发送「/codex-relay 继续任务 relay-check-01，沿用原 Codex 会话，把上次目录名称按字母顺序排列，再复核一次」。比较两轮返回的 Codex 会话编号，应保持一致。每次检查都以最后一次执行为准。

## 日常使用规范

| 场景 | 可以直接发给 Gemini 的话 |
| --- | --- |
| 先讨论，确认后再改 | /codex-relay 给列表增加状态筛选。保留现有接口，不改数据库。先说方案、风险和验收标准，等我确认。 |
| 确认后执行 | 按刚才的方案交给本机 Codex。请你独立检查筛选、清空及刷新后的状态，记录测试结果。 |
| 小任务直接做完 | /codex-relay 新建任务 empty-list-01，修正列表为空时的提示。列出方案后直接执行，别改其他页面。检查空列表和非空列表。 |
| 返工 | /codex-relay 继续任务 empty-list-01。筛选后零条结果仍然显示旧提示，把复现步骤交回原 Codex 会话，修复后复测。 |
| 换了聊天 | /codex-relay 列出本项目的任务编号，查看 empty-list-01 的需求、执行和审核记录，先汇报还有哪些未验证项。 |

- **定范围。** 写明目标、不能改的内容、是否等你确认，以及怎样算通过。图片、长讨论和被否决的方案里有重要约束时，请让 Gemini 写进交接说明。双方各自保留聊天历史，交接只传递整理后的任务信息。
- **用对编号。** 新需求用新编号，返工沿用原编号。编号最长 56 个字符，以小写英文字母或数字开头，后续可含短横线和下划线。脚本用编号匹配 [Codex 会话](https://learn.chatgpt.com/docs/non-interactive-mode)，不会自动选取最近的其他任务。同一项目一次只交给一个任务写入。
- **核对结果。** Gemini 应打开实际改动和新增文件，必要时复跑测试，区分已通过、失败和未验证。默认最多自动返工两轮。遇到权限不足、需求扩大或同一问题反复出现时停下说明。两轮是给模型的协作约定，脚本本身不计次。
- **保留控制权。** Codex 使用工作区可写模式。只允许符合需求的操作，不要关闭全局保护。技能要求执行方不提交、不推送、不部署。重要修改前请保存可恢复的副本。

## 调试与排错

出错时先让 Gemini 报告**项目路径、任务编号、失败步骤和原始错误摘要**，避免连续启动相同任务。反馈错误前隐去账号、密钥和私人内容。

| 现象 | 具体操作 |
| --- | --- |
| 私有仓库返回 404 或下载被拒 | 核实浏览器或 Agent 当前登录的 GitHub 账号有仓库读取权限。在已授权的账号下重试，勿把令牌粘贴给模型。 |
| 双击安装器打不开 | 先确认已完整解压，按系统检查 Python。缺少 Tcl/Tk 时可以通过无弹窗入口操作。不要关闭系统保护。 |
| 找不到技能 | 核对四个文件的层级，避免多套一层目录。重新打开本地工作区，在自定义设置中查看 [Antigravity 项目技能](https://antigravity.google/docs/skills/)。也可以直接说「按本项目 .agents/skills/codex-relay/SKILL.md 做环境自检」。 |
| 找不到 Codex 或未登录 | Windows 先在原生终端确认 CLI 可启动并登录。Mac 可检查 ChatGPT.app。自检显示的路径应与预期一致。需要自定义时，两端均支持环境变量 CODEX_RELAY_BIN 指向可信可执行文件的绝对路径，Windows 可选 .exe 或 .cmd。确保核验器和 Antigravity 使用同一环境。 |
| 未列出模型或推理档位被拒 | 让 Gemini 先列出本机模型和档位，再用完整名称预览。如果本机 CLI 不支持目录查询或参数，请先核对版本与账号。 |
| 只看到请求，核验没有返回服务层 | 保存成功的回执可核对任务交接。服务层未返回时无法确认 Fast 是否生效，不要据此自动重试。 |
| 终端权限或网络错误 | 展开 Antigravity 的操作记录，确认具体被拦截的命令。只批准本次必要操作。检查登录、网络和可用额度后再继续。 |
| 编号已存在、正在执行或中断 | 先查看该编号的记录和项目现状，等待仍在运行的进程结束。有会话编号就续接原任务。没有编号时先核对已产生的改动，再决定是否另开任务。 |
| 核验器报暂无任务或无法核实 | 仅自检不会生成任务。确认选的是同一项目、同一工作树、同一台电脑 和同一账号。任务未完成、历史已删除、匹配轮次超出最近 10 轮或本机接口变化都可能导致无法核实。 |

## 记录、升级和卸载

- 普通文件夹将交接记录保存在 `.codex-relay-local/`，按文件大小和时间戳提示可能的变动。它会跳过常见缓存、虚拟环境等目录，无法还原旧内容。后续在此项目启用 Git 时会沿用原记录。
- Git 仓库通常使用 `.git/codex-relay/`。独立工作树使用自己的 Git 元数据目录。换电脑、重新克隆或更换工作树时，原任务记录不会随代码自动迁移。
- **交接说明、回执和审核意见以明文保存在本机。** 只在允许 Google 和 OpenAI 处理的项目使用。分享目录时排除任务记录、凭证和私人数据。安装的四个技能文件可能出现在 Git 的未跟踪文件列表中，提交前请逐个核对。
- 升级前等待正在运行的交接结束。对未改过的 v1.0.0 或 v1.1.0，确认升级后原文件会移到项目下的 `.codex-relay-backups/`，新版本保留任务记录。本地修改过的目录请先移出项目备份，核对后再安装。回退时先移走新版目录再恢复旧版备份。
- 卸载只需移走 `.agents/skills/codex-relay/` 并重新打开项目。备份、交接记录和两款应用的聊天历史会分别保留。打包分享项目时请同时排除备份和本地记录。

## 兼容性测试

[Windows 测试记录](https://github.com/toforeverlove/codex-relay/actions/workflows/windows.yml) 包括安装与冲突保护、中文输入及路径、并发锁、模拟任务与核验，以及实际 Codex CLI 的版本、参数和本地服务握手。端到端参数测试把真实 CLI 的请求发送到隔离的本地模拟服务，核对新任务、返工、开关 Fast 和默认配置。自动测试没有使用个人登录，也没有向模型发送任务。首次在自己的电脑上使用时，请完成上面的只读任务。

维护者可以在源码根目录用对应的 Python 前缀加 `-m unittest discover -s tests -v` 运行离线测试。离线测试只使用临时项目和模拟 Codex。另可用相同的 Python 前缀运行 `tests/cli_loopback.py`，需要本机安装 Codex CLI。
