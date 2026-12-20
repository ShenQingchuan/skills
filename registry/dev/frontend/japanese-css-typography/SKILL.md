---
name: japanese-css-typography
description: 使用现代 CSS 优化日文/日语及 CJK 网页排版（Japanese Web Typography / 日本語の文字組み），涵盖行首禁则（kinsoku / line-break）、文节断行（BudouX / auto-phrase）、段落孤字与标点悬挂（text-wrap / hanging-punctuation）、和欧混排间距与标点挤压（text-autospace / text-spacing-trim / palt）、假斜体消除与下划线偏移、可变字体字重区间映射与 Web Font 防偏移回退（CLS fallback）、注释悬挂缩进及 Ruby 振假名。当构建或审查日文网站、多语言文档博客、或调优 CJK 混排 CSS 细节时使用。
---

# 日文与 CJK 现代 CSS 排版指南（Japanese CSS Typography）

Web 浏览器的默认排版引擎以西文（Latin）为基准。直接沿用浏览器默认样式渲染日文页面，会出现小假名落入行首、标题词中断裂、和欧混排粘连、代码块等宽列错位、伪斜体变形与下划线切字等问题。

本技能将现代 CSS 文字组版特性提炼为可直接执行的工程准则与生产级样式基线（核心方法论与跨浏览器实测结论源自 [日本語の文字組みをCSSで改善しよう](https://unvalley.me/ja/blog/1797519428)）。

> **适用范围区分**：
> - **日文专属规则**：`:lang(ja)` 促音/拗音严格禁则、BudouX / `auto-phrase` 日文文节断行、Safari 日文 `text-wrap: pretty` 缺陷规避、ヒラギノ（Hiragino）离散字重区间映射。
> - **CJK 混排通用规则**：`overflow-wrap: anywhere` 防撑破、`text-autospace` 与 `text-spacing-trim`（含 `pre, code` 强制重置）、假斜体禁用、`text-underline-offset` 下划线避让、Web Font 度量对齐与 `※` 注释悬挂缩进，同样适用于中文及多语言混排页面。

---

## 一、前置铁律：语义化 `lang="ja"` 锚点

一切日文排版特性的前提是正确的 HTML 语言标记：

- **日文单语页面**：在根节点声明 `<html lang="ja">`；
- **多语言混排页面**：在日文局部容器或文本节点精确声明 `lang="ja"`。

`line-break: strict`、`word-break: auto-phrase` 及所有 `:lang(ja)` 选择器均依赖该属性；缺失 `lang="ja"` 会导致文节断行与语言级样式回退全部失效。

---

## 二、分场景工程判断准则

### 1. 断行、禁则与布局防撑破

- **全站日文启用严格禁则（`line-break: strict`）**
  规范虽要求 `normal` 也避开行首小假名，但 Chromium 在 `auto` / `normal` 下仍会将促音、拗音与长音符（`ッ`、`ャ`、`ィ`、`ー`）排到行首。不要只给正文加，应直接作用于全站 `:lang(ja)`（页面主标题常在 `<article>` 之外，遗漏后窄屏极易出现「アクテ / ィビティ」这类断裂）。
- **长 URL 与 Flex/Grid 防撑破（`overflow-wrap: anywhere`）**
  正文容器统一使用 `overflow-wrap: anywhere`。
  - 严禁用 `word-break: break-all`（会把本可完整放下的正常英文单词拦腰切断）；
  - 相比 `overflow-wrap: break-word`，`anywhere` 在计算 Flex / Grid 子项的 `min-content` 最小宽度时也会计入折行，避免长 URL 把网格列宽强行撑开。
- **标题文节断行（按重要度采用双轨方案）**
  - **页面主标题（跨浏览器一致，覆盖 Safari / Firefox）**：用 BudouX（含模型约 15KB）在文节间插入 `<wbr>`，并同时声明 `word-break: keep-all; overflow-wrap: anywhere; text-wrap: balance;`。**注意**：只插 `<wbr>` 而不写 `keep-all` 在日文里完全无效（浏览器仍会在任意字间折行）；`anywhere` 用于兜底超长单一文节。
  - **正文内各级子标题（零 DOM 侵入，含 `<code>` / `<a>` 时更干净）**：设 `word-break: auto-phrase; text-wrap: balance;`（Chromium 原生文节分词，未支持浏览器平滑退化为常规折行）。`balance` 仅对短行数生效（Chromium 上限 6 行、Firefox 上限 10 行），只用于标题。
  - **严禁用于正文段落**：正文按文节折行会导致行尾大幅参差。
- **段落孤字消除与 Safari 日文缺陷规避（`text-wrap: pretty`）**
  为 `p` 设置 `text-wrap: pretty` 以减少段末仅剩 1~2 字的孤行。**重大兼容陷阱**：Safari 的 `text-wrap: pretty` 对日文段落存在未修复缺陷，会导致每一行都提早折行、右侧留空且总行数增加。必须利用目前仅 Safari 命中的 `@supports (hanging-punctuation: first)` 将 `p:lang(ja)` 重置回 `text-wrap: wrap`。
- **句读点行末悬挂（`hanging-punctuation: allow-end`）**
  日文段落与列表项启用 `hanging-punctuation: allow-end`（Safari 生效，其他浏览器安全忽略），让行末放不下的 `、`、`。` 悬挂到行框外侧以对齐视觉右缘。**前提**：容器右侧必须留有 padding 或余白，否则悬挂标点会贴边或触发横向溢出。
- **两端对齐（`text-align: justify`）的工程取舍**
  技术博客或夹杂大量长英文单词（如 `JavaScript`、`Cloudflare`）的日文正文，**默认保持左对齐（`start`），不启用 `justify`**。因为长英文词换到下一行后，剩余空白会全部摊入前一行的和文字距（若加 `text-justify: inter-character` 又会把英文单词字母拉散），视觉割裂感远大于自然的右端微差；仅纯和文文学/新闻长文可按需启用。

### 2. 字距、和欧混排与等宽代码保护

- **和欧自动留白与连续约物挤压**
  在正文与标题显式声明 `text-autospace: normal; text-spacing-trim: normal;`：
  - `text-autospace: normal` 在和文与半角英数之间自动插入约 `1/8em` 间距，无需在原稿手敲半角空格。**注意**：尽管 CSS 规范初始值为 `normal`，部分 Chromium 版本不显式声明时实效为 `no-autospace`，因此必须显式写出。
  - `text-spacing-trim: normal` 借助字体 OpenType `halt` / `chws` 特性，将 `「（`、`」『` 等连续全角括弧/标点之间的空白压缩半角宽。
- **等宽代码区强制重置（硬性红线）**
  `pre, code` **必须**显式覆盖为：
  `text-autospace: no-autospace; text-spacing-trim: space-all;`
  否则继承自正文的 `1/8em` 自动留白与标点挤压会破坏等宽字体的字符网格，导致代码缩进、ASCII 表格与对齐注释列发生错位。
- **标题比例字宽（`font-feature-settings: "palt"`）**
  全角字体的假名与标点自带字面留白，字号放大作标题时会显得松散。为 `h1`~`h3` 启用 `font-feature-settings: "palt"` 按字形真实比例收紧间距；**不要对正文开启 `palt`**（`palt` 会连假名一并收紧，正文保持等宽「ベタ組み」阅读呼吸感最佳）。

### 3. 强调、假斜体消除与链接下划线

- **禁用日文伪斜体**
  绝大多数日文字体没有原生斜体字形，浏览器对 `em`、`i`、`cite` 合成机械倾斜会破坏汉字与假名结构：
  - 在 `html:lang(ja)` 设 `font-synthesis-style: none` 全局禁止合成伪斜体；
  - 将 `em:lang(ja)` 设为 `font-style: normal; font-weight: 500;`（略细于 `strong` 的 `600`/`700`，保留语义层级），或改用日式着重号（傍点）`font-style: normal; text-emphasis: filled sesame;`。
- **下划线避让字形下缘（`text-underline-offset`）**
  默认下划线紧贴西文基线（baseline），而日文字形延伸至基线下方，默认 `auto` 会贴死甚至切穿字底。在 `html`（或 `a`）设置 `text-underline-offset: 0.3em`，配合 `1px` 柔和色下划线即可干净分离。

### 4. 字重区间映射、防偏移回退与按钮盒裁剪

- **可变西文字体 + 系统和文字体的字重区间映射**
  当西文采用可变字体（如 `Inter`）并将正文设为 `font-weight: 450`（搭配如 `16px` 字号、`30px` 行高、`0.03em` 字距），若和文使用离散字重的系统字体（如 macOS ヒラギノ，`W3=400`、`W5=500`），按 CSS 字重匹配规则，`400~500` 间的 `450` 会向上查找并命中偏粗的 `W5`。
  解法：用 `@font-face` + `unicode-range` 将 `W3` 的 `font-weight` 声明为区间 `400 450`，使正文 `450` 保持纤细的 `W3`，而 `500`（如 `em`）精准切换到 `W5`。
- **Web Font 加载期防布局偏移（CLS Fallback）**
  为自定义 Web Font 定义本地回退 `@font-face`，配置 `size-adjust`、`ascent-override`、`descent-override` 与 `line-gap-override` 对齐行高与折行位置（Next.js 项目优先通过 `next/font` 自动生成）。
- **按钮与徽标光学垂直对齐（`text-box`）**
  小型 UI 标签或按钮可设 `text-box: trim-both cap alphabetic` 裁去行高上下多余空白。若需维持按钮原有总高度不变，在 `@supports (text-box: trim-both cap alphabetic)` 内把裁掉的 `(1lh - 1cap) / 2` 补回上下 padding；因 `cap` / `alphabetic` 属西文度量线，含日文的按钮启用后需实测确认字形未溢出背景框。

### 5. 注释悬挂缩进与 Ruby 振假名

- **`※` 注释悬挂缩进（`text-indent: 1em hanging each-line`）**
  以 `※` 开头的注释多行折行时，使用 `text-indent: 1em hanging each-line` 让第 2 行起自动缩进 `1em` 对齐正文。相比传统的 `padding-left: 1em; text-indent: -1em;`，现代写法加上 `each-line` 后，同一段落内用 `<br>` 换行的多条 `※` 注释也能逐条保持悬挂对齐。
- **`<ruby>` 振假名与行高余量**
  使用 `<ruby>欅<rt>けやき</rt></ruby>` 标注读音。现代浏览器默认 `ruby-overhang: auto` 会让长假名适度悬伸至相邻假名上方以消除汉字两侧空隙；短假名分布可用 `ruby-align` 调整。**注意行高**：行高不足时含 `<ruby>` 的单行会被局部撑开（例如 `16px` 字号 / `30px` 行高在 Chrome 可容纳，但在 Safari 仍会撑高约 `5px`），高频使用振假名的页面应预留更充裕的 `line-height`。

---

## 三、开箱即用的生产级 CSS 基线

```css
/* 1. 语言级基础：禁伪斜体、严格行首禁则、下划线偏移 */
html {
  text-underline-offset: 0.3em;
}

html:lang(ja) {
  font-synthesis-style: none;
}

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

/* 3. 标题：比例字宽 + 文节折行 + 行长均衡 */
/* 页面大标题（配合 BudouX 插入 <wbr> 实现全浏览器文节折行） */
.article-title {
  font-feature-settings: "palt";
  word-break: keep-all;
  overflow-wrap: anywhere;
  text-wrap: balance;
}

/* 正文内子标题（零 DOM 侵入，Chromium 原生文节折行） */
article :is(h1, h2, h3) {
  font-feature-settings: "palt";
  word-break: auto-phrase;
  text-wrap: balance;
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

article :is(p, li):lang(ja) {
  hanging-punctuation: allow-end; /* 确保容器右侧留有余白 */
}

.note-kome {
  text-indent: 1em hanging each-line;
}

/* 5. 日文强调：用字重（或 text-emphasis: filled sesame）替代斜体 */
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
| 仅在 `<article>` 内设 `line-break: strict` | `<article>` 外的页面大标题在手机端仍出现行首 `ッ`/`ィ` | 直接在全站 `:lang(ja)` 级别声明 `line-break: strict` |
| 用 BudouX 插了 `<wbr>` 却保持 `word-break: normal` | 浏览器依旧在任意日文字间断行，`<wbr>` 形同虚设 | 必须搭配 `word-break: keep-all` 与 `overflow-wrap: anywhere` |
| 给正文段落也开启 `font-feature-settings: "palt"` | 假名间距被过度压缩，长文阅读压迫感强 | `palt` 仅用于标题；正文保持全角等宽并用 `text-spacing-trim: normal` |
| 开启 `text-autospace` 后未重置 `pre, code` | 代码块内中日英混排产生 `1/8em` 偏移，等宽列对不齐 | `pre, code` 强制设 `text-autospace: no-autospace; text-spacing-trim: space-all` |
| 无条件对日文段落使用 `text-wrap: pretty` | Safari 下日文段落每行提早折行，右侧空出一截 | 在 `@supports (hanging-punctuation: first)` 内将 `p:lang(ja)` 回退为 `wrap` |
| 用 `padding-left: 1em; text-indent: -1em` 排多条 `<br>` 注释 | `<br>` 后的第 2 条 `※` 连同符号一起被缩进 | 改用 `text-indent: 1em hanging each-line` |

---

## 五、交付前窄屏验收清单（Mobile 320px~390px）

- [ ] **语言属性**：HTML 根节点或日文局部容器均已声明 `lang="ja"`。
- [ ] **行首禁则**：缩窄至手机视口，页面主标题、卡片标题与正文均无 `ッ`、`ャ`、`ィ`、`ー` 等小假名或长音符出现在行首。
- [ ] **标题与长串折行**：主标题按文节自然折行、无词中断裂；长 URL 不会撑破 Flex/Grid 列宽或产生横向滚动条。
- [ ] **Safari 段落与悬挂标点**：Safari 下日文段落右缘饱满、未提早断行；`hanging-punctuation: allow-end` 悬挂出的句读点有充足右侧留白承接。
- [ ] **代码块列对齐**：含日文/中文注释的 `pre`、`code` 代码块中，等宽字符与 ASCII 竖线严格垂直对齐。
- [ ] **强调与下划线**：日文 `<em>` 无机械倾斜伪斜体；链接下划线与汉字/假名下缘留有清晰间距。
