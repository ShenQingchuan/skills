<div align="center">

<img src="./assets/logo-256.png" alt="Boss logo" width="200" />

# Boss

**让 Agent 更有条理地调度技能。**

一个基于「渐进式披露」理念的个人 Agent 技能治理框架。
常驻上下文的只有一个技能路由器，其余技能用到才载入。
内置跨平台 CLI 工具 `boss`，一行命令完成全套安装与技能同步。

[为什么](#为什么需要它) · [工作原理](#工作原理) · [一键安装与快速开始](#一键安装与快速开始) · [CLI 使用指引](#cli-使用指引-boss) · [目录结构](#目录结构) · [日常使用](#日常使用) · [Agent 指引](#agent-使用指引) · [设计原则](#设计原则)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-1_routed-informational.svg)](https://agentskills.io/specification)
[![Sync skills](https://github.com/ShenQingchuan/skills/actions/workflows/sync-skills.yml/badge.svg)](https://github.com/ShenQingchuan/skills/actions/workflows/sync-skills.yml)

</div>

---

## 为什么需要它

现在流行的 Skill 管理方式是**平铺**的：一个目录里躺几十个技能目录，Agent 一启动就把所有技能的 `description` 灌进系统提示。

后果很直接：

- **Token 白烧** —— 几十条技能描述常年占着上下文，而你绝大多数时间只用得上其中一两个。
- **注意力被稀释** —— 候选越多，模型越容易挑错人。
- **规则互相打架** —— 不同技能对同一件事说法不一致时，平铺结构没有任何优先级可言。
- **不敢多装** —— 于是你被迫做减法，宁可少装也不愿污染上下文。

这个仓库给出的答案是：**只暴露一个入口。**

## 工作原理

三层，层层收窄，每一层只为下一层付一次代价。

- **① 常驻** —— Agent 默认只认识一个技能：`boss`。它自己只说一句话：「有技能树，先查再读」。成本恒定，约 40 tokens。
- **② 查阅** —— 任务明确时运行 `search_skills.py`，直接取得少量候选；任务不明确时运行 `list_skills.py`，先看顶层分类，再完整展开选定的子树。
- **③ 装载** —— 它按搜索结果或技能树输出的真实绝对路径读取 `SKILL.md`；文件里指向 `references/` 时再往下钻。

一次典型的根目录查阅输出：

```text
📦 boss（共 59 个技能）
  ├── 📂 artwork/（2 个技能） - 视觉创作与设计技能……
  ├── 📂 dev/（23 个技能） - 开发工具、项目规约、前端开发与测试。
  ├── 📂 office/（28 个技能） - 办公软件与协作平台能力。
  ├── 📂 workflow/（3 个技能） - 需求、任务、方案评审与交付管理。
  └── 📂 writing/（3 个技能） - 文档撰写、图表绘制与变更说明。
搜索：boss search-skills "<关键词>"；展开分类：boss list-skills <路径>
```

**关键点**：`registry/` 里的技能不会自动进入上下文。它们只有被路由器点名、并被显式读取时才会出现。

## 一键安装与快速开始

本框架提供了一键安装脚本，**自动配置环境变量、自动管理脚本权限、自动准备独立运行时并同步完整技能库，全程零手动 `chmod`**：

### 1. 克隆仓库

```bash
git clone git@github.com:ShenQingchuan/skills.git ~/.agents/skills
cd ~/.agents/skills
```

### 2. 一键安装 `boss` CLI

- **macOS / Linux**：
  ```bash
  sh install.sh
  ```
  *(脚本会自动配置 `~/.local/bin` 软包装器、写入 shell profile 并同步技能库，全程无需 sudo)*

- **Windows**：
  直接双击 `install.cmd`，或在命令行运行：
  ```cmd
  install.cmd
  ```
  *(自动以 Bypass 策略调用安装，免除 PowerShell 执行策略阻拦，自动注册用户 PATH 并同步技能库。没有 Python 时会通过 uv 自动安装独立的 Python 3.12，无需管理员权限)*

### 3. 验证就绪

```bash
boss list-skills
```

你的 Agent 默认**只感知到 `boss` 这一个入口技能**；`registry/` 下的所有技能对它保持静默，直到真正需要时由路由器按需展开。

### Claude Code 技能目录

Claude Code 从 `~/.claude/skills/` 发现用户技能。安装脚本会把这个目录换成指向本仓库的链接（Windows 使用目录联接，无需管理员），这样 Claude Code 也只看到 `boss`：

- 目录不存在、为空或已指向本仓库：直接处理，不询问；
- 目录已有内容或指向别处：先询问，确认后把原目录移到同级的 `skills.backup-<时间>`，再建链接；
- 没有交互终端时不替换，只给出提示。

需要跳过询问时加参数：

```bash
sh install.sh --replace-claude-skills
```

```powershell
.\install.ps1 -ReplaceClaudeSkills
```

已安装的环境也可以单独执行 `boss link-claude-skills`。

安装脚本还会自动为本机已安装的 Claude Code（`~/.claude/settings.json`）与 Antigravity（`~/.gemini/config/hooks.json`）注入 `SessionStart` 钩子，在会话开始前提供轻量路由引导并自动检测平铺技能泄露；后续也可随时执行 `boss install-hooks` 手动补装或更新。

安装脚本会从 `config.example.json` 创建本机 `config.json`，并创建 `registry/.synced/` 与 `profiles/`。`config.json` 和私有 Profile 都被 Git 忽略，重复安装不会覆盖已有配置。

### Shell Tab 自动补全

安装脚本会自动配置 Tab 补全，支持子命令、常用参数和 `boss list-skills` 的技能分类目录：

- macOS / Linux：支持当前使用的 **zsh 或 Bash**
- Windows：支持 **PowerShell**

重新打开终端后生效，也可以在当前终端重新加载对应的 Shell 配置文件。已有安装需要补全功能时，重新执行对应平台的安装脚本即可：

```bash
sh install.sh
```

```powershell
.\install.ps1
```

补全脚本安装在用户目录的 `.local/share/boss/completions/`。所有安装脚本都可以重复执行：程序与补全脚本会更新到最新版，PATH 和 Shell 加载配置不会重复写入。

---

## CLI 使用指引 (`boss`)

框架提供自包含的 `boss` 命令，既方便人类日常打理，也是 Agent 调度的绝佳接口：

| 命令 | 职责说明 |
| :--- | :--- |
| `boss kanban [路径] [--port 5173]` | 启动当前项目的 `.agents/kanban/` 网页看板；同一目录重复调用直接复用原地址，不换端口、不新开进程 |
| `boss kanban stop [路径] [--port 5173]` | 停止当前项目记录的看板；显式传 `--port` 时也可按端口停止 |
| `boss code [路径] [--port 6063]` | 启动网页版 VS Code（coderaft），自动打开浏览器并预装常用插件；同一目录重复调用只重新激活，不换端口；闲置 2 小时自动关闭 |
| `boss code stop [路径] [--port 6063]` | 停止当前项目记录的网页编辑器；显式传 `--port` 时也可按端口停止 |
| `boss list-skills [分类路径]` | 无参数时只显示顶层分类、递归技能数与分类说明；指定路径时完整展开该子树，展示技能描述与绝对入口路径 |
| `boss search-skills "<关键词>" [--limit 5]` | 搜索全部技能；一个带引号的字符串可包含多个空白分隔的关键词，命中越多、字段越重要、词越少见则排名越前；短英文词按整词匹配 |
| `boss show-skill <技能名>` | 按名字精确定位技能入口；技能文档中写的 `/技能名` 可直接传入 |
| `boss overview [Profile名] [--tree \| --json \| -i]` | 默认输出全部 Profile、激活状态与分类简略纵览（便于 Agent 与命令行直接检索）；指定 `<Profile名>` 或 `--tree` 展开完整技能树、描述与来源，`--json` 输出结构化数据，传 `-i` / `--interactive` 进入只读交互式浏览 |
| `boss list-profiles` | 列出默认 Profile 与 `profiles/` 下全部私有 Profile，显示是否启用、技能数和目录 |
| `boss doctor [-s \| --skill] [--all] [--include-synced] [--strict]` | 综合自检：默认检查各 AI 客户端目录是否有平铺技能泄露、以及 Claude Code / Antigravity 是否已注入 `SessionStart` 钩子；传 `-s`/`--skill` 检查技能 frontmatter 与手写技能死链，`--all` 同时执行两项 |
| `boss install-hooks [--client all\|claude\|antigravity] [--check]` | 为本机已安装的 Claude Code / Antigravity 注入 `SessionStart` 钩子（会话开始前注入轻量路由引导并自动告警泄露）；`--check` 只检查不写入 |
| `boss upgrade [--check]` | 升级 boss 框架：拉取本仓库的 Git 更新，并按变更自动重新安装或同步技能；`--check` 只检查不拉取 |
| `boss link-claude-skills [--replace-claude-skills]` | 把 `~/.claude/skills` 指向本仓库，让 Claude Code 发现 `boss` |
| `boss build-system-prompt [--replace-system-targets] [--no-link]` | 按 Profile 合成全局系统上下文到 `.local/SYSTEM.md`，并链接到 `config.json` 的 `systemTargets` |
| `boss sync-skills [--check] [--only-private]` | 同步默认 Profile 及 `config.json` 中启用的私有 Profile，对齐指纹锁定（支持 `--check` 纯只读检查、`--only-private` 仅同步私有 Profile） |
| `boss service <start\|stop\|restart\|status\|run\|logs\|uninstall>` | 管理跨平台系统级用户态后台定时同步服务（macOS `launchd` / Linux `systemd --user` / Windows 任务计划程序，默认每天 `09:00` 自动同步，无需 sudo / 管理员权限） |
| `boss setup-runtime` | 一键部署/检查独立绿色沙盒引擎 (Node/Bun/uv/Python/rg，支持 `-s` 查看状态) |
| `boss bun [参数...]` | 使用 boss 内置 Bun 运行时，后续参数原样交给 Bun |
| `boss uv [参数...]` | 使用 boss 内置 uv 工具，后续参数原样交给 uv |
| `boss python [参数...]` | 使用 boss 内置 Python 运行时，后续参数原样交给 Python |
| `boss node [参数...]` | 使用 boss 内置 Node.js 运行时，后续参数原样交给 Node.js |
| `boss npm [参数...]` | 使用 boss 内置 npm 工具，后续参数原样交给 npm |

看板和编辑器的本机运行记录保存在 `.local/services.json`，后台定时同步服务的配置、状态与日志保存在 `.local/`，该目录已被 Git 忽略。后台进程不接管终端键盘输入，不会影响当前 Shell。

Skill 调用工具时统一使用以上命令，不需要关心 `.runtime` 的跨平台路径。例如：

```bash
boss node scripts/render.mjs input.mmd -o output.svg
boss npm ci --prefix registry/writing/draw-with-pele
boss uv run python main.py
boss python -m unittest discover -s tests -v
```

这些命令只使用仓库内的 `.runtime`，不会回退到系统工具。运行时目录缺失、目标工具未安装或没有执行权限时会直接报错，并提示运行 `boss setup-runtime` 修复；工具自身的退出码会原样保留。

---

## 目录结构

```text
.
├── config.example.json            ← 本机配置模板（Git 跟踪）
├── config.json                    ← 当前电脑启用的 Profile 与系统上下文链接位置（Git 忽略，安装时自动创建）
├── BOOTSTRAP.md                   ← 与 Agent 工具无关的 boss 用法引导，系统上下文的第一段（Git 跟踪）
├── SYSTEM.md                      ← 可选：默认 Profile 的全局系统上下文片段（Git 跟踪）
├── sources.json                   ← 默认 Profile 的上游清单（Git 跟踪）
├── sources.lock.json              ← 默认 Profile 的同步锁定状态（Git 跟踪）
├── registry/
│   ├── dev/                       ← 共享手写技能，直接按逻辑分类存放（Git 跟踪）
│   ├── workflow/                  ← 共享手写技能（Git 跟踪）
│   └── .synced/                   ← 默认 Profile 的下载产物（Git 整体忽略）
├── profiles/                      ← 本机私有 Profile（Git 整体忽略）
│   └── private/                   ← 示例：一个本机私有 Profile
│       ├── SYSTEM.md                  ← 可选：本机特有的全局系统上下文片段
│       ├── sources.json
│       ├── sources.lock.json
│       └── registry/
│           ├── skills/                ← 手写、未分类技能
│           └── .synced/skills/        ← 下载、未分类技能
├── install.sh                     ← macOS / Linux 免 chmod 一键安装脚本
├── install.ps1                    ← Windows PowerShell 一键安装脚本
├── install.cmd                    ← Windows 双击即装批处理脚本
├── .githooks/                     ← git pull 后自动重新安装、同步技能或重新合成系统上下文
├── .local/                        ← 本机运行记录、定时同步日志与合成的 SYSTEM.md（Git 忽略）
├── bin/
│   ├── boss                       ← 框架统一 CLI 入口
│   ├── boss_runtime.py            ← 沙盒工具定位、检查与参数透传
│   ├── boss_services.py           ← 看板与网页编辑器服务
│   ├── boss_sync_service.py       ← 跨平台用户态后台定时同步服务（launchd / systemd / schtasks）
│   ├── overview.py                ← Profile 与技能树「纵览」（静态输出与交互式 TUI）
│   ├── skill_boss_profiles.py     ← Profile 路径与本机配置的统一约定
│   ├── doctor.py                  ← 综合自检（平铺技能泄露、客户端钩子、技能规范）
│   ├── client_hooks.py            ← Claude Code / Antigravity SessionStart 钩子注入与检查
│   ├── session_start_hook.py      ← 客户端会话开始前执行的轻量引导与泄露告警钩子
│   ├── skill_doctor.py            ← 技能规范与死链检查（由 boss doctor -s 调用）
│   ├── claude_skills.py           ← 让 ~/.claude/skills 指向本仓库
│   ├── system_context.py          ← 合成全局系统上下文并链接到各工具
│   ├── link_utils.py              ← 链接替换时共用的备份与询问工具
│   ├── install-python.ps1         ← Windows Python 检测与自动安装引导
│   ├── sync_skills.py             ← 依赖同步与下载方法分派
│   ├── sync_common.py             ← 各下载方法共用的指纹与文件工具
│   ├── setup-runtime.sh           ← Unix 运行环境部署引擎
│   └── setup-runtime.ps1          ← Windows 运行环境部署引擎
├── boss/                          ← 唯一被 Agent 默认感知的入口技能
│   ├── SKILL.md                   ← 路由规则（刻意写得极短）
│   └── scripts/
│       ├── list_skills.py         ← 合并默认与已启用 Profile，展示概览或完整子树
│       ├── search_skills.py       ← 按多关键词搜索全部技能并输出少量候选
│       └── show_skill.py          ← 按技能名精确定位入口
└── .github/workflows/
    └── sync-skills.yml            ← 每 3 天自动同步默认 Profile
```

**`registry/` 下怎么分类随你，多少层都行。** 唯一的硬约束来自 [Agent Skills 规范](https://agentskills.io/specification)：**一个 skill 的最小单元是一个目录**，目录里至少有一个 `SKILL.md`。

`scripts/`、`references/`、`assets/` 这些是目录内部的约定，属于技能自己的私事。`list_skills.py` 据此工作——见到 `SKILL.md` 就认定这是一个完整技能，不再往里看，所以技能内部的文件名不会泄露到技能树上。

`boss list-skills` 的根视图只显示第一层分类及递归技能数；指定分类路径后会完整展开整棵子树，不再按技能数量折叠。为了让概览和搜索都能说明分类用途，把分类的一句话写在对应 Profile 的 `sources.json` 里，字段是 `categories`。键和 `install` 的 `to` 用同一套逻辑目录，不要带 Profile 名。值只写一句话。同步下来的目录会被覆盖，所以这句话不放进那些目录。

```json
"categories": {
  "dev/frontend": "前端技能：Vue、Vite、样式和测试的写法参考，以及对应的避坑规约。",
  "office/lark": "飞书开放能力，按审批、文档、日历、消息等产品拆开。"
}
```

Agent 的技能发现只认**仓库根目录下的第一层**。`bin/` 里没有 `SKILL.md`，`registry/` 也不是技能（它只是技能的上级分类），所以两者都不会被自动发现——这正是整个结构成立的原因。

手写技能和下载产物共享同一套逻辑分类。例如 `registry/dev/frontend/my-skill/` 与 `registry/.synced/dev/frontend/vue/` 会合并显示在 `dev/frontend/` 下；`.synced/` 只是存储细节，不会成为逻辑分类。同一逻辑技能路径出现冲突时，路由会直接报错。每个技能条目都会输出可直接读取的真实绝对路径，因此 router 主技能不需要理解这些存储映射。

### 本机配置与私有 Profile

顶层就是默认 Profile；`profiles/<name>/` 则使用完全相同的清单、锁文件和 `registry/` 结构。默认 Profile 始终加载，额外 Profile 由本机 `config.json` 启用。在技能树中，私有 Profile 以自身名称作为顶层命名空间，例如 `profiles/private/registry/dev/demo/` 显示为 `private/dev/demo/`，不会把内部分类提升到共享根目录。`registry/skills/` 和 `registry/.synced/skills/` 分别存放手写与下载的未分类技能；它们直接显示在所属 Profile 名称下，不额外增加 `skills/` 分类。如果需要更细的分类，可以使用 `dev/`、`workflow/` 等其他目录，手写与下载仍然分开放置：

```json
{
  "activeProfiles": ["private"]
}
```

私有技能清单只需放在 `profiles/private/sources.json`，其锁文件和下载目录由同步程序维护。其他电脑没有该目录且未启用该 Profile，就只同步和展示共享技能。

私有 Profile 也可以携带自己的下载器：在来源中声明 `method` 后，把实现放在 `profiles/private/bin/sync_<method>.py`，并导出 `sync_source()`。公开同步器只负责加载插件和写入统一锁文件，具体实现随私有 Profile 一起被 Git 忽略；默认 Profile 只允许内置的 Git 下载。

根目录 `.gitignore` 是人工维护的固定规则，程序不会改写：

```gitignore
/config.json
/profiles/
/registry/.synced/
```

因此 GitHub 只展示共享清单、共享锁文件和手写技能；本机配置、私有 Profile 与下载产物都不会进入远端。

### 全局系统上下文

各 Agent 工具都有一份全局系统提示，例如 pi 的 `~/.pi/agent/SYSTEM.md`、Claude Code 的 `~/.claude/CLAUDE.md`。每台机器想要的内容可能不同，所以它和技能一样按 Profile 组织：

1. `BOOTSTRAP.md`：boss 自己的用法引导，所有机器都一样；
2. 默认 Profile 的 `SYSTEM.md`：可以公开、各机器通用的规则（可选）；
3. 已启用私有 Profile 的 `SYSTEM.md`：按 `activeProfiles` 的顺序追加，放本机特有或不想公开的规则（可选）。

`boss build-system-prompt` 按上面的顺序合成 `.local/SYSTEM.md`，再把 `config.json` 里 `systemTargets` 列出的每个位置链接过去：

```json
{
  "activeProfiles": ["private"],
  "systemTargets": ["~/.pi/agent/SYSTEM.md", "~/.claude/CLAUDE.md"]
}
```

目标不存在就直接建链接；已有文件或指向别处的链接时先询问，确认后把原文件移到同级的 `*.backup-<时间>`（原链接指向的文件不动）。加 `--replace-system-targets` 跳过询问。Windows 上没有软链接权限时改用硬链接。

安装脚本会执行一次 `boss build-system-prompt`；`boss sync-skills` 结束后也会重新合成（只合成，不处理链接）。修改了某个 `SYSTEM.md` 后，手动运行一次 `boss build-system-prompt` 即可生效。

不能读取本地文件位置的工具（例如只能填一段全局说明的界面），写一句「请先读 `~/.agents/skills/.local/SYSTEM.md`」即可。

## 日常使用

### 拉取仓库更新

最省事的方式是运行 `boss upgrade`：它会拉取本仓库的更新，并按下面的规则刷新本机，不依赖钩子是否启用。

安装脚本还会把本仓库的 Git 钩子目录设为 `.githooks/`。之后 `git pull`（合并或 `--rebase` 都可以）会按拉下来的变更自动刷新本机：

- 安装脚本、`bin/`、补全脚本、`boss/` 或钩子本身有变化：重新运行安装脚本；
- `sources.json` 或 `sources.lock.json` 变化：执行 `boss sync-skills`，因为下载产物不进 Git（同步后会顺带重新合成系统上下文）；
- 只有 `BOOTSTRAP.md` 或默认 Profile 的 `SYSTEM.md` 变化：执行 `boss build-system-prompt`；
- 其他变化：不做任何事。

临时跳过可以写 `BOSS_SKIP_HOOKS=1 git pull`。

如果安装前已经有生效的钩子目录（例如全局 `~/.gitconfig` 里的 `core.hooksPath`，或仓库自己的 `.git/hooks/`），安装脚本会把它记到本仓库的 `boss.chainedHooksPath`。`.githooks/` 里的每个钩子都先调用原有的同名钩子，再执行 boss 自己的逻辑；原钩子失败时直接以它的退出码结束，`pre-commit`、`commit-msg`、`pre-push` 等检查照常生效。

### 同步上游更新

```bash
boss sync-skills          # 更新默认与已启用 Profile 的 registry/.synced/
boss sync-skills --check  # 只检查全部已加载 Profile（有更新则退出码 1，不写文件）
```

也可以完全交给 CI：`.github/workflows/sync-skills.yml` 每 3 天自动跑一次，有变化就自动提交回 `main`，没变化就什么也不做。你只需要 `git pull`。

同步的可靠性来自三条设计：**幂等**（跑一百遍结果一样）、**可重复**（内容只取决于上游 commit 或技能版本，不取决于时间或机器）、**可无人值守**（CI 里也能跑）。

### 后台定时同步服务（`boss service`）

GitHub Actions 只会同步公开仓库的默认 Profile；如果你在本机启用了私有 Profile（如公司内网或个人私有源），可以直接启用 `boss service`，让操作系统以用户态后台服务每天自动同步，全程无需 `sudo` 或管理员权限：

```bash
boss service start                  # 默认每天 09:00 自动同步默认 + 已启用的私有 Profile
boss service start --at 08:30       # 指定每天 08:30 同步
boss service start --interval 6h    # 按固定间隔同步（支持 Nh / Nm）
boss service start --only-private   # 仅定时同步本机已启用的私有 Profile
boss service run                    # 立即前台跑一次，验证同步与日志是否正常
boss service status                 # 查看后端状态、调度规则与最近一次执行摘要（支持 --json）
boss service logs -n 50             # 查看最近 50 行同步日志
boss service restart --at 10:00     # 修改配置并重启服务
boss service stop                   # 暂停后台定时触发（保留历史日志与状态）
boss service uninstall              # 彻底移除系统级定时服务与本地调度配置
```

跨平台后端自动适配：

- **macOS**：`launchd` LaunchAgent（`~/Library/LaunchAgents/com.shenqingchuan.boss.sync.plist`）
- **Linux**：`systemd --user` Timer + Service（`~/.config/systemd/user/boss-sync.{service,timer}`，开启 `Persistent=true` 休眠/关机后自动补跑）
- **Windows**：Task Scheduler（任务名 `BossSkillSync`，使用 UTF-16 XML 注册，开启休眠补跑与电池模式运行，并优先使用 `pythonw.exe` 避免弹出黑窗）

服务的调度配置、并发锁、最近执行状态与日志（超过 2MB 自动轮转）统一存放在 `.local/` 下，不进入 Git。

### 新增一个技能或技能套件

Git 来源支持「单品挑选」与「整套镜像」两种引入方式：

#### 方式一：单点选品（Pick 模式，适合散装仓库）
上游仓库是个大杂烩，你只想要其中一两个技能时：
1. 在 `sources.json` 的 `sources` 里登记仓库（如果还没有）。
2. 在 `install` 里指定具体的相对路径：
   ```json
   { "skill": "productivity/grilling", "from": "mattpocock", "to": "workflow/grilling" }
   ```

#### 方式二：套件整包镜像（Suite 模式，适合官方套件库）
像 `larksuite/cli` 这种官方自成体系的完整能力套件，内部技能紧密联动且随版本动态演进，不需要逐个维护清单：
1. 在 `sources` 里登记套件仓库与 `skillsDir`。
2. 在 `install` 里使用通配符 `"*"`，并指定归属分类目录：
   ```json
   { "skill": "*", "from": "larksuite", "to": "office/lark" }
   ```
3. 跑一次 `boss sync-skills`，上游全部技能会自动同步到 `registry/.synced/office/lark/` 下。未来上游无论新增、更名还是废弃子技能，同步脚本都会自动对齐，零人工维护成本。

#### 方式三：仓库根目录即技能（Whole-repo 模式）
有些上游把整个仓库当成**一个**技能，`SKILL.md` 就放在根目录（如 `video-shotcraft`）。这种仓库没有 `skills/` 分层，`skillsDir` 和 `skill` 都写 `"."`：

```json
"video-shotcraft": { "repo": "https://github.com/Vincentwei1021/video-shotcraft", "ref": "main", "skillsDir": "." },
"install": [{ "skill": ".", "from": "video-shotcraft", "to": "artwork/video-shotcraft" }]
```

同步时会整仓克隆（`sparse-checkout` 只能勾选子目录，勾根目录会漏掉 `references/`、`assets/` 等），`.git`、`node_modules` 仍然会被排除。

### 移除一个技能或套件

把 `install` 里对应的那一行删掉，再跑一次同步脚本。脚本会连目录一起清理，让对应 Profile 的 `registry/.synced/` 始终等于清单。

## Agent 使用指引

> 这一节同时是 [`AGENTS.md`](./AGENTS.md) 的内容——本仓库的 README 就直接充当 Agent 的工作须知。
> 在其他项目里使用技能时，Agent 只需要读 [`BOOTSTRAP.md`](./BOOTSTRAP.md)，它会随系统上下文一起出现在各工具里。

### 运行时：需要技能时

1. 任务明确时跑 `boss search-skills "<能力关键词>"`。关键词由 Agent 自己提炼成空格分隔的短词，并同时给出中英文说法，例如「写单测」搜 `boss search-skills "单测 unit test vitest"`——搜索本身不做中文分词和翻译，这部分交给更擅长的 Agent；默认只看前 5 个候选，可用 `--limit` 调整。任务不明确时先跑 `boss list-skills` 查看顶层分类，再用 `boss list-skills <分类路径>` 完整展开。
2. 按描述挑最匹配的 **1 个**；确有互补需要时最多再加 1 个（例如「架构规约」配「API 参考」）。
3. **只**读选中技能目录下的 `SKILL.md`；其中若指向 `references/`、`reference/` 或 `scripts/`，再按需下钻；提到 `/技能名` 时用 `boss show-skill <技能名>` 定位。

硬性约束：

- 不要一次性读完 `registry/` 下所有 `SKILL.md`。
- 不要把 `registry/` 下的技能批量加载进上下文——这会直接毁掉这个仓库存在的意义。
- `registry/.synced/` 中由 `sources.json` 管理的目录是**产物**，不要手改；下次同步会原样覆盖。
- 本仓库原创技能需要 Bun、uv、Python、Node.js 或 npm 时，统一使用 `boss bun`、`boss uv`、`boss python`、`boss node`、`boss npm`；不要拼写 `.runtime` 路径，也不要回退到系统工具。未就绪先执行 `boss setup-runtime`。

### 修改时：要动这个仓库

| 你想做的事 | 推荐做法 |
| --- | --- |
| 新增 / 移除第三方技能 | 改 `sources.json` 后执行 `boss sync-skills` |
| 升级上游技能 | 跑 `boss sync-skills` |
| 本地新建原创技能 | 在 `registry/` 对应分类下新建即可，受 Git 自动跟踪保护 |
| 调整路由规则 | `boss/SKILL.md` |
| 调整技能概览或子树展示 | `boss/scripts/list_skills.py` |
| 调整 Profile 与技能纵览 | `bin/overview.py` |
| 调整技能搜索与排序 | `boss/scripts/search_skills.py` |
| 给分类目录写概览与搜索说明 | 对应 Profile 的 `sources.json` 里的 `categories` |
| 环境自检（平铺泄露与钩子状态） | 跑 `boss doctor` |
| 为客户端注入 SessionStart 钩子 | 跑 `boss install-hooks` |
| 新增或修改原创技能后自查 | 跑 `boss doctor -s`（或 `boss doctor --skill`） |
| 调整同步分派或 Git 下载 | `bin/sync_skills.py` |
| 开启或管理本机每日定时同步（含私有 Profile） | 跑 `boss service start`（实现见 `bin/boss_sync_service.py`） |
| 部署绿色运行时沙盒 | 跑 `boss setup-runtime` |
| 启动项目任务看板 | 跑 `boss kanban [项目路径]` |
| 调整自动同步节奏 | `.github/workflows/sync-skills.yml` |
| 调整给 Agent 的通用引导 | `BOOTSTRAP.md`，改完跑 `boss build-system-prompt` |
| 调整全局系统上下文 | 对应 Profile 的 `SYSTEM.md`，改完跑 `boss build-system-prompt` |
| 调整系统上下文的合成与链接 | `bin/system_context.py` |

`sources.lock.json` 由脚本自动生成，不要手改。它记录上游版本与每个技能目录的内容指纹，同步脚本靠它判断「有没有变」。

运行自动化测试：

```bash
python3 -m unittest discover -s tests -v
```

### 提交信息

遵循 [Conventional Commits](https://www.conventionalcommits.org/)：

```text
<type>(<scope>): <subject>

[optional body]
```

- `type`：`feat` / `fix` / `docs` / `chore` / `ci` / `refactor`
- `scope`：用目录或模块名，如 `router`、`sync`、`registry`
- `subject`：一句话说清「做了什么」，不加句号

示例：

```text
feat(sync): 支持按技能粒度校验内容指纹
docs(registry): 补充 antfu 与 vuejs-ai 的对照结论
chore(registry): 同步上游技能
```

## 设计原则

1. **单一入口** —— 路由器是唯一常驻上下文的技能。它的 `SKILL.md` 必须保持极短，任何一句多余的叮嘱都在收全体技能的税。
2. **渐进式披露** —— 描述 → `SKILL.md` → `references/`，三级递进。每一级只在上一级明确指向时才展开。
3. **产物与源头分离（依赖不入库 No-Vendoring）** —— 第三方技能统一下载到 `registry/.synced/`，就像前端项目的 `node_modules`。Git 仓库只维护声明（`sources.json`）、事实与指纹（`sources.lock.json`）以及 `registry/` 下的原创技能；忽略规则固定在目录边界上，不需要程序维护。
4. **共享与私有隔离** —— 顶层默认 Profile 对大家一致，`profiles/` 和 `config.json` 只保留在本机，私有能力不会进入公开仓库。
5. **幂等优先** —— 同步跑一百遍和跑一遍结果相同。CI 才可以放心定期跑，你也才敢随时手动跑。
6. **冲突先在安装前解决** —— 装之前先比对同一话题的几个上游，明确各自分工；装进来之后靠「最多 1+1」的规则避免同时加载。

## 参与贡献

这是一个高度个人化的技能库（比较 opinionated），服务于个人的工作习惯与 Agent 架构思考。

- **不接收 Pull Request**：本项目不合并外部代码 PR，请勿提交 Pull Request；
- **欢迎提 Issue**：如果你在使用过程中发现了 Bug、规则缺陷或有建设性的想法，非常欢迎在 [Issues](../../issues) 区讨论与反馈问题；
- **Feel free to Fork**：代码完全开源，欢迎自由 Fork 到你自己的账号下进行二次开发与个性化定制。

## 致谢

技能库的内容来自这些优秀的开源项目，版权归各自作者所有：

- [antfu/skills](https://github.com/antfu/skills) —— Anthony Fu
- [vuejs-ai/skills](https://github.com/vuejs-ai/skills) —— vuejs-ai
- [mattpocock/skills](https://github.com/mattpocock/skills) —— Matt Pocock
- [larksuite/cli](https://github.com/larksuite/cli) —— Lark / Feishu
- [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser) —— Vercel Labs
- [Vincentwei1021/video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) —— Wei Yihao

## 许可

本仓库自身的代码（`boss/` 与 `bin/`）以 [MIT](./LICENSE) 授权。
`registry/.synced/` 下的第三方技能保留其上游许可证，详见各技能目录。

<div align="center">

由 [@ShenQingchuan](https://github.com/ShenQingchuan) 维护

</div>
