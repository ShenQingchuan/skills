# design

产品与界面设计大类：沉淀**视觉基础专题**、**审美方向设定**与**界面审查打磨**能力。

---

## 与相邻大类的边界

| 顶层分类 | 定位与职责 | 典型技能 |
| :--- | :--- | :--- |
| **`design/`** | 产品与界面设计决策：字体排版、色彩、布局、组件与信息架构等基础专题，以及全局设计方向与界面精修工作流 | `design-typography`、`cjk-css-typography`、`impeccable`、`interface-craft` |
| **`dev/frontend/`** | 前端工程实现：Vue、Vite、UnoCSS、测试规约与调试排错；仅保留轻量设计种子入口 `web-design-guide` 负责向 `design/` 路由 | `vue`、`vite`、`vitest`、`web-design-guide` |
| **`artwork/`** | 视觉资产、交互交付物与动态媒体创作：图标创作、交互演示产物、视频分镜与动态视觉 | `artideck-artifacts`、`design-playful-app-icons`、`video-shotcraft` |

---

## 现有技能分工表

| 子目录 | 技能名 | 来源 | 核心职责与使用时机 |
| :--- | :--- | :--- | :--- |
| `design/craft/` | `impeccable` | 上游同步（`pbakaus/impeccable`） | 完整的前端界面设计、视觉审计与多轮界面打磨命令流 |
| `design/craft/` | `interface-craft` | 手写维护 | 产品界面五维方向透镜（Product / Character / World / Moments / Signature）与客观缺陷审计（Create / Repair / Edit 模式） |
| `design/fundamentals/` | `design-typography` | 手写维护 | 界面字体排版设计决策：亲密性、层级克制、行宽行高、字距与版面灰度、可变字体、断行与孤字、选字、x-height 视觉对齐与中英混排规律 |
| `design/fundamentals/` | `cjk-css-typography` | 手写维护 | CJK 现代 CSS 工程基线与跨浏览器避坑：行首禁则、BudouX、Safari 日文 `text-wrap: pretty` 缺陷、代码块重置、`@font-face` 字重区间映射等 |

### 与前端设计种子入口的联动

`dev/frontend/web-design-guide` 作为前端开发场景的轻量**设计种子入口**，负责在动手写页面前完成业务锚定三问、两步 Design Plan、AI 模板风反模式警示与基础文案底线，并通过技能路由按需引导 Agent 使用 `boss show-skill` 装载本目录下的专项技能（遵守「最多 1+1」原则，不一次性批量读入）。

---

## `Notes by Cuvii` 12 期基础专题路线图

`design/fundamentals/` 以 [Notes by Cuvii](https://cuvii.dev/notes/zh/) 系列笔记为蓝本，持续将每个专题提炼为面向 Agent 可执行的判断准则、参数基线与验收清单。

> **落位原则**：坚持**不建空壳 `SKILL.md`**，避免未完成占位技能污染 `boss list-skills` 与 `boss search-skills` 的检索精度；每期仅在原作者正式发布且完成提炼后新建目录与 `SKILL.md`。

| 期数 | Cuvii 专题 | 规划技能名 | 状态 | 备注 |
| :---: | :--- | :--- | :---: | :--- |
| 01 | Token | `design-tokens` | ⏳ 待作者发布后落位 | 设计 Token 命名、分层与语义体系 |
| 02 | 色彩 | `design-color` | ⏳ 待作者发布后落位 | 中性灰阶、语义色、对比度与主题映射 |
| 03 | 字体排版 | `design-typography` | ✅ 已落位 | 位于 `fundamentals/design-typography/`，与 `cjk-css-typography` 互补 |
| 04 | 图标 | `design-icons` | ⏳ 待作者发布后落位 | 图标尺寸、光学对齐、描边一致性与选型 |
| 05 | 布局 | `design-layout` | ⏳ 待作者发布后落位 | 栅格、留白节奏、容器密度与响应式结构 |
| 06 | 组件 | `design-components` | ⏳ 待作者发布后落位 | 基础交互组件状态、尺寸体系与组合边界 |
| 07 | 信息架构 | `design-ia` | ⏳ 待作者发布后落位 | 导航结构、页面层级与心智模型组织 |
| 08 | Wording | `design-wording` | ⏳ 待作者发布后落位 | 上线后将承接 `dev/frontend/web-design-guide` 中暂驻的界面文案设计指南 |
| 09 | 反馈 | `design-feedback` | ⏳ 待作者发布后落位 | 加载、空状态、报错、Toast 与操作确认反馈 |
| 10 | 动效 | `design-motion` | ⏳ 待作者发布后落位 | 缓动曲线、时长节奏、微交互与减弱动效适配 |
| 11 | 与 AI 协作 | `design-ai-collab` | ⏳ 待作者发布后落位 | 设计师 / 工程师与 AI 协作界面的交互与工作流 |
| 12 | 精修清单 | `design-polish-checklist` | ⏳ 待作者发布后落位 | 上线前全维度视觉与交互精修验收表 |
