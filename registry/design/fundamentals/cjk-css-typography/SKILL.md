---
name: cjk-css-typography
description: 使用现代 CSS 优化 CJK（中文、日文、韩文）网页排版（CJK / Chinese / Japanese Web Typography），涵盖行首禁则（kinsoku / line-break）、语义断行（BudouX / auto-phrase）、段落孤字与标点悬挂（text-wrap / hanging-punctuation）、中/日/欧混排间距与标点挤压（text-autospace / text-spacing-trim / palt）、假斜体消除与下划线偏移、可变字体字重区间映射与 Web Font 防偏移回退（CLS fallback）、注释悬挂缩进及 Ruby 注音。当构建或审查中文、日文、多语言文档博客、或调优 CJK 混排 CSS 细节时使用。
---

# CJK 现代 CSS 排版指南（CJK CSS Typography）

Web 浏览器的默认排版引擎以西文（Latin）为基准。直接沿用浏览器默认样式渲染中文、日文等 CJK 页面，会出现标点/小假名落入行首、标题词中断裂、中/日与西文混排粘连、代码块等宽列错位、伪斜体变形与下划线切字等问题。

本技能将现代 CSS 文字组版特性提炼为可直接执行的工程准则与生产级样式基线（部分跨浏览器实测结论源自 [日本語の文字組みをCSSで改善しよう](https://unvalley.me/ja/blog/1797519428)）。

> **适用范围与分工边界**：
> - **与 `/design-typography` 互补**：视觉层级、亲密性、行宽行高、版面灰度、选字与 x-height 协调等设计原则见 `/design-typography`；本技能专注 **CJK 现代 CSS 工程基线与跨浏览器避坑**（禁则、BudouX、Safari 兼容坑、代码块重置、`@font-face` 字重区间映射等）。
> - **CJK 通用规则（中文 / 日文 / 多语言混排）**：语义化 `lang` 标记、`overflow-wrap: anywhere` 防撑破、`text-autospace` 与 `text-spacing-trim`（含 `pre, code` 强制重置）、假斜体禁用、`text-underline-offset` 下划线避让、`hanging-punctuation: allow-end`、Web Font 度量对齐与 `※` 注释悬挂缩进。
> - **日文专项细节**：`:lang(ja)` 促音/拗音严格禁则、`word-break: auto-phrase` 文节断行、Safari 日文 `text-wrap: pretty` 缺陷规避、标题 `palt` 比例字宽、ヒラギノ（Hiragino）离散字重区间映射。

---

## 一、前置铁律：语义化 `lang` 语言锚点

一切 CJK 排版特性的前提是正确的 HTML 语言标记：

- **单语页面**：在根节点声明 `<html lang="zh-CN">`（或 `zh-Hans` / `zh-Hant` / `ja` / `ko`）；
- **多语言混排页面**：在局部容器或文本节点精确声明 `lang="zh-CN"`、`lang="ja"`、`lang="en"` 等。

`line-break: strict`、`word-break: auto-phrase`、中日韩汉字字形差异以及所有 `:lang(...)` 选择器均依赖该属性；缺失或标错 `lang` 会导致断行规则与语言级样式回退全部失效。

---

## 二、分场景工程判断准则

### 1. 断行、禁则与布局防撑破

- **启用严格行首禁则（`line-break: strict`）**
  规范虽要求 `normal` 也避开行首标点与小假名，但 Chromium 在 `auto` / `normal` 下仍可能将促音、拗音、长音符（`ッ`、`ャ`、`ィ`、`ー`）或部分全角符号排到行首。不要只给正文加，应直接作用于全站 `:lang(zh), :lang(ja)`（页面主标题常在 `<article>` 之外，遗漏后窄屏极易出现断裂）。
- **长 URL 与 Flex/Grid 防撑破（`overflow-wrap: anywhere`）**
  正文容器统一使用 `overflow-wrap: anywhere`。
  - 严禁用 `word-break: break-all`（会把本可完整放下的正常英文单词拦腰切断）；
  - 相比 `overflow-wrap: break-word`，`anywhere` 在计算 Flex / Grid 子项的 `min-content` 最小宽度时也会计入折行，避免长 URL 把网格列宽强行撑开。
- **标题语义断行（按重要度采用双轨方案）**
  - **页面主标题（跨浏览器一致，支持中文与日文）**：用 BudouX（提供中文简体/繁体与日文模型，约 15KB）在词组/文节间插入 `<wbr>`，并同时声明 `word-break: keep-all; overflow-wrap: anywhere; text-wrap: balance;`。**注意**：只插 `<wbr>` 而不写 `keep-all` 在 CJK 里完全无效（浏览器仍会在任意字间折行）；`anywhere` 用于兜底超长单一词组。
  - **正文内各级子标题（零 DOM 侵入，含 `<code>` / `<a>` 时更干净）**：设 `text-wrap: balance;`，日文场景可配合 `word-break: auto-phrase;`（Chromium 原生文节分词，未支持浏览器平滑退化为常规折行）。`balance` 仅对短行数生效（Chromium 上限 6 行、Firefox 上限 10 行），只用于标题。
  - **严禁用于正文段落**：正文按词组/文节折行会导致行尾大幅参差。
- **段落孤字消除与 Safari 日文缺陷规避（`text-wrap: pretty`）**
  为 `p` 设置 `text-wrap: pretty` 以减少段末仅剩 1~2 字的孤行。**重大兼容陷阱**：Safari 的 `text-wrap: pretty` 对日文段落存在未修复缺陷，会导致每一行都提早折行、右侧留空且总行数增加。必须利用目前仅 Safari 命中的 `@supports (hanging-punctuation: first)` 将 `p:lang(ja)` 重置回 `text-wrap: wrap`。
- **句读点行末悬挂（`hanging-punctuation: allow-end`）**
  CJK 段落与列表项启用 `hanging-punctuation: allow-end`（Safari 生效，其他浏览器安全忽略），让行末放不下的 `，`、`、`、`。` 悬挂到行框外侧以对齐视觉右缘。**前提**：容器右侧必须留有 padding 或余白，否则悬挂标点会贴边或触发横向溢出。
- **两端对齐（`text-align: justify`）的工程取舍**
  技术博客或夹杂大量长英文单词（如 `JavaScript`、`Cloudflare`）的 CJK 正文，**默认保持左对齐（`start`），不启用 `justify`**。因为长英文词换到下一行后，剩余空白会全部摊入前一行的汉字/假名字距（若加 `text-justify: inter-character` 又会把英文单词字母拉散），视觉割裂感远大于自然的右端微差；仅纯 CJK 文学/新闻长文可按需启用。

### 2. 字距、中西/和欧混排与等宽代码保护

- **CJK 与西文自动留白 + 连续标点挤压**
  在正文与标题显式声明 `text-autospace: normal; text-spacing-trim: normal;`：
  - `text-autospace: normal` 在汉字/假名与半角英数之间自动插入约 `1/8em` 间距，无需在原稿手敲半角空格。**注意**：尽管 CSS 规范初始值为 `normal`，部分 Chromium 版本不显式声明时实效为 `no-autospace`，因此必须显式写出。
  - `text-spacing-trim: normal` 借助字体 OpenType `halt` / `chws` 特性，将 `「（`、`」『`、`），` 等连续全角括弧/标点之间的空白压缩半角宽。
- **等宽代码区强制重置（硬性红线）**
  `pre, code` **必须**显式覆盖为：
  `text-autospace: no-autospace; text-spacing-trim: space-all;`
  否则继承自正文的 `1/8em` 自动留白与标点挤压会破坏等宽字体的字符网格，导致代码缩进、ASCII 表格与对齐注释列发生错位。
- **日文标题比例字宽（`font-feature-settings: "palt"`）**
  全角日文字体的假名与标点自带字面留白，字号放大作标题时会显得松散。为日文 `h1`~`h3` 启用 `font-feature-settings: "palt"` 按字形真实比例收紧间距；**不要对正文开启 `palt`**（`palt` 会连假名一并收紧，正文保持等宽「ベタ組み」阅读呼吸感最佳）。

### 3. 强调、假斜体消除与链接下划线

- **禁用 CJK 伪斜体**
  绝大多数中文与日文字体没有原生斜体字形，浏览器对 `em`、`i`、`cite` 合成机械倾斜会破坏汉字与假名结构：
  - 在 `html:lang(zh), html:lang(ja), html:lang(ko)` 设 `font-synthesis-style: none` 全局禁止合成伪斜体；
  - 将 `em:lang(zh), em:lang(ja)` 设为 `font-style: normal; font-weight: 500;`（略细于 `strong` 的 `600`/`700`，保留语义层级），或改用着重号（傍点）`font-style: normal; text-emphasis: filled dot;`（中文）/ `filled sesame;`（日文）。
- **下划线避让字形下缘（`text-underline-offset`）**
  默认下划线紧贴西文基线（baseline），而汉字/假名字形延伸至基线下方，默认 `auto` 会贴死甚至切穿字底。在 `html`（或 `a`）设置 `text-underline-offset: 0.3em`，配合 `1px` 柔和色下划线即可干净分离。

### 4. 字重区间映射、防偏移回退与按钮盒裁剪

- **可变西文字体 + 离散字重 CJK 系统字体的区间映射**
  当西文采用可变字体（如 `Inter`）并将正文设为 `font-weight: 450`（搭配如 `16px` 字号、`30px` 行高、`0.03em` 字距），若 CJK 使用离散字重的系统字体（如 macOS ヒラギノ `W3=400` / `W5=500`，或部分仅含 Regular/Medium 的中文字体），按 CSS 字重匹配规则，`400~500` 间的 `450` 会向上查找并命中偏粗字重。
  解法：用 `@font-face` + `unicode-range` 将常规字重的 `font-weight` 声明为区间 `400 450`，使正文 `450` 保持纤细，而 `500`（如 `em`）精准切换到中等字重。
- **Web Font 加载期防布局偏移（CLS Fallback）**
  为自定义 Web Font 定义本地回退 `@font-face`，配置 `size-adjust`、`ascent-override`、`descent-override` 与 `line-gap-override` 对齐行高与折行位置（Next.js 项目优先通过 `next/font` 自动生成）。
- **按钮与徽标光学垂直对齐（`text-box`）**
  小型 UI 标签或按钮可设 `text-box: trim-both cap alphabetic` 裁去行高上下多余空白。若需维持按钮原有总高度不变，在 `@supports (text-box: trim-both cap alphabetic)` 内把裁掉的 `(1lh - 1cap) / 2` 补回上下 padding；因 `cap` / `alphabetic` 属西文度量线，含 CJK 文字的按钮启用后需实测确认字形未溢出背景框。

### 5. 注释悬挂缩进与 Ruby 注音

- **`※` 注释悬挂缩进（`text-indent: 1em hanging each-line`）**
  以 `※` 或全角符号开头的注释多行折行时，使用 `text-indent: 1em hanging each-line` 让第 2 行起自动缩进 `1em` 对齐正文。相比传统的 `padding-left: 1em; text-indent: -1em;`，现代写法加上 `each-line` 后，同一段落内用 `<br>` 换行的多条注释也能逐条保持悬挂对齐。
- **`<ruby>` 注音与行高余量**
  使用 `<ruby>欅<rt>けやき</rt></ruby>` 或拼音注音 `<ruby>汉字<rt>hàn zì</rt></ruby>`。现代浏览器默认 `ruby-overhang: auto` 会让较长注音适度悬伸至相邻字符上方以消除两侧空隙；短注音分布可用 `ruby-align` 调整。**注意行高**：行高不足时含 `<ruby>` 的单行会被局部撑开（例如 `16px` 字号 / `30px` 行高在 Chrome 可容纳，但在 Safari 仍会撑高约 `5px`），高频使用注音的页面应预留更充裕的 `line-height`。

---

## 三、开箱即用的生产级 CSS 基线

```css
/* 1. 语言级基础：禁伪斜体、严格行首禁则、下划线偏移 */
html {
  text-underline-offset: 0.3em;
}

html:lang(zh),
html:lang(ja),
html:lang(ko) {
  font-synthesis-style: none;
}

:lang(zh),
:lang(ja) {
  line-break: strict;
}

/* 2. 正文与代码区：混排留白、标点挤压、防撑破与等宽列保护 */
article {
  overflow-wrap: anywhere;
  text-autospace: normal;
  text-spacing-trim: normal;
}

pre,
code {
  text-autospace: no-autospace;
  text-spacing-trim: space-all;
}

/* 3. 标题：行长均衡 + 语义断行（日文标题额外开启比例字宽） */
/* 页面大标题（配合 BudouX 插入 <wbr> 实现全浏览器语义折行） */
.article-title {
  word-break: keep-all;
  overflow-wrap: anywhere;
  text-wrap: balance;
}

.article-title:lang(ja) {
  font-feature-settings: "palt";
}

/* 正文内子标题（零 DOM 侵入） */
article :is(h1, h2, h3) {
  text-wrap: balance;
}

article :is(h1, h2, h3):lang(ja) {
  font-feature-settings: "palt";
  word-break: auto-phrase;
}

/* 4. 段落、列表与注释：孤字优化（规避 Safari 日文缺陷）与标点悬挂 */
p {
  text-wrap: pretty;
}

@supports (hanging-punctuation: first) {
  p:lang(ja) {
    text-wrap: wrap;
  }
}

article :is(p, li):lang(zh),
article :is(p, li):lang(ja) {
  hanging-punctuation: allow-end; /* 确保容器右侧留有余白 */
}

.note-kome {
  text-indent: 1em hanging each-line;
}

/* 5. CJK 强调：用字重（或 text-emphasis 着重号）替代斜体 */
em:lang(zh),
em:lang(ja) {
  font-style: normal;
  font-weight: 500;
}

/* 6. 可选：西文可变字体 450 字重搭配 macOS ヒラギノ W3/W5 区间映射 */
@font-face {
  font-family: "Japanese Gothic";
  src: local("HiraginoSans-W3"), local("Hiragino Sans W3");
  font-weight: 400 450;
  unicode-range: U+3000-30FF, U+3400-4DBF, U+4E00-9FFF, U+FF00-FFEF;
}

@font-face {
  font-family: "Japanese Gothic";
  src: local("HiraginoSans-W5"), local("Hiragino Sans W5");
  font-weight: 500;
  unicode-range: U+3000-30FF, U+3400-4DBF, U+4E00-9FFF, U+FF00-FFEF;
}

/* 7. 可选：小型按钮光学盒裁剪与等高补偿 */
.btn-label {
  padding-block: 0.5rem;
  text-box: trim-both cap alphabetic;
}

@supports (text-box: trim-both cap alphabetic) {
  .btn-label {
    padding-block: calc(0.5rem + (1lh - 1cap) / 2);
  }
}
```

---

## 四、常见反模式避坑对照

| 常见反模式 | 导致的问题 | 正确工程做法 |
| :--- | :--- | :--- |
| 用 `word-break: break-all` 防长链接溢出 | 行内正常英文单词也被随意切断 | 改用 `overflow-wrap: anywhere`（兼容 Flex/Grid 最小列宽计算） |
| 仅在 `<article>` 内设 `line-break: strict` | `<article>` 外的页面大标题在手机端仍出现行首标点或 `ッ`/`ィ` | 直接在全站 `:lang(zh), :lang(ja)` 级别声明 `line-break: strict` |
| 用 BudouX 插了 `<wbr>` 却保持 `word-break: normal` | 浏览器依旧在任意 CJK 字间断行，`<wbr>` 形同虚设 | 必须搭配 `word-break: keep-all` 与 `overflow-wrap: anywhere` |
| 给正文段落也开启 `font-feature-settings: "palt"` | 假名/标点间距被过度压缩，长文阅读压迫感强 | `palt` 仅用于日文标题；正文保持全角等宽并用 `text-spacing-trim: normal` |
| 开启 `text-autospace` 后未重置 `pre, code` | 代码块内中日英混排产生 `1/8em` 偏移，等宽列对不齐 | `pre, code` 强制设 `text-autospace: no-autospace; text-spacing-trim: space-all` |
| 无条件对日文段落使用 `text-wrap: pretty` | Safari 下日文段落每行提早折行，右侧空出一截 | 在 `@supports (hanging-punctuation: first)` 内将 `p:lang(ja)` 回退为 `wrap` |
| 用 `padding-left: 1em; text-indent: -1em` 排多条 `<br>` 注释 | `<br>` 后的第 2 条 `※` 连同符号一起被缩进 | 改用 `text-indent: 1em hanging each-line` |

---

## 五、交付前窄屏验收清单（Mobile 320px~390px）

- [ ] **语言属性**：HTML 根节点或局部容器均已声明准确的 `lang`（`zh-CN` / `ja` / `ko` 等）。
- [ ] **行首禁则**：缩窄至手机视口，页面主标题、卡片标题与正文均无禁则标点或 `ッ`、`ャ`、`ィ`、`ー` 出现在行首。
- [ ] **标题与长串折行**：主标题按词组/文节自然折行、无词中断裂；长 URL 不会撑破 Flex/Grid 列宽或产生横向滚动条。
- [ ] **Safari 段落与悬挂标点**：Safari 下日文段落右缘饱满、未提早断行；`hanging-punctuation: allow-end` 悬挂出的句读点有充足右侧留白承接。
- [ ] **代码块列对齐**：含中文/日文注释的 `pre`、`code` 代码块中，等宽字符与 ASCII 竖线严格垂直对齐。
- [ ] **强调与下划线**：CJK `<em>` 无机械倾斜伪斜体；链接下划线与汉字/假名下缘留有清晰间距。
