# boss 技能框架 · Agent 引导

本机装有 boss：一套用到才加载的技能库，外加自带运行时的命令行工具。

1. **找技能**：按 `~/.agents/skills/skills-router/SKILL.md` 的流程走（先搜 → 最多选 1+1 个 → 只读选中的 `SKILL.md`）。如果你的环境已经自动加载了 skills-router，直接照它做，不用再读。
2. **运行时**：技能需要 Bun / uv / Python / Node.js / npm 时，用 `boss bun`、`boss uv`、`boss python`、`boss node`、`boss npm`；不要自己拼 `.runtime` 路径，也不要换成系统自带的工具。提示缺失时先跑 `boss setup-runtime`。若 `boss` 不在 PATH，改用 `~/.local/bin/boss`。
3. **禁止**：一次读完 `registry/` 下所有 `SKILL.md`；手动修改 `registry/.synced/`。
4. 要修改 boss 仓库本身时，再读 `~/.agents/skills/README.md`。
