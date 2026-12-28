# HTML 报告 / 手册 视觉规范（shared/html-style.md）

> 适用于套件内所有**分析报告、用户手册**类 HTML 交付物。**强制**遵守。
> 例外：`elinux-patent-writer` 与 `elinux-interview-designer` 的输出保持各自原有独立设计，**不套用本规范**。

视觉底子取自 archify **3.3.3** 的 `explainer/reader.css`（见 `external/archify/`）。本规范只保留两项「配置」——**横屏舞台**与**翻页机制**；配色、字体、卡片、留白、组件观感一律沿用 archify。默认风格为 **clean**，另提供 editorial / product / swiss 三套，通过顶栏下拉框切换。

## 1. 画布与翻页（强制）

| 项目 | 要求 |
|---|---|
| 分辨率 | 固定 **1920 × 1080** 舞台，横版 |
| 适配 | `#stage` 固定 1920×1080，JS 按 `min(winW/1920, winH/1080)` 等比 `scale()`，`transform-origin` 居中 |
| 翻页 | 每页一个 `.page` section，同一时刻只显示一页；**必备**：顶栏目录导航（点击跳页）、上一页/下一页按钮、键盘 `← → PageUp PageDown Space Home End`、`#pN` hash 定位 |
| 全屏 | 顶栏提供**全屏按钮**（Fullscreen API：`documentElement.requestFullscreen()` / `exitFullscreen()`，含 `webkit` 前缀兜底）；进入/退出后重新 `fit()` 缩放；可选 `F` 键快捷键 |
| 滚动 | 禁止页面内滚动条；内容超出一页时**拆页**，不要缩小字号 |
| 单文件 | CSS/JS 全部内联，不依赖外部资源和网络，双击可开 |

## 2. 字体与配色（archify clean）

- **字体**：**本地优先、系统回退，不加载网络字体**——
  - 正文/标题：优先本机安装的**阿里巴巴普惠体（Alibaba PuHuiTi）**；未安装时回退系统字体栈：
    `"PuHuiTi", "Alibaba-PuHuiTi", "Alibaba PuHuiTi 3.0", "Alibaba PuHuiTi 2.0", "Alibaba PuHuiTi", AlibabaPuHuiTi, -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Segoe UI", "Microsoft YaHei", "Noto Sans SC", sans-serif`
  - 接入方式（单文件、离线）：用 `@font-face { src: local(...) }` 声明本地字体，`local()` 需覆盖多种注册名（如 `Alibaba-PuHuiTi-Regular`、`Alibaba PuHuiTi 3.0 Regular`、`AlibabaPuHuiTi-Regular`、`阿里巴巴普惠体`）；Medium/Bold 仅在真实字重文件存在时启用，缺失时由浏览器合成粗体，避免标题变细。
  - **禁止** `src: url(http…)`、`@import` 或任何远程字体链接——必须保持单文件离线可开。
  - 代码：`"SF Mono", ui-monospace, "JetBrains Mono", Menlo, Consolas, monospace`（代码保持等宽，不套用普惠体）
- **数字**：统一 `font-variant-numeric: tabular-nums`。
- **观感**：安静的纸面 + 白色卡片；结论先行；颜色只用于表达语义（好 / 注意 / 危险 / 强调）。

clean 根令牌（逐字取自 reader.css）：

```css
:root{color-scheme:light;--paper:#f4f5f7;--panel:#fff;--surface:#fff;--sunk:#f6f7f9;--zebra:#f8f9fa;--ink:#111318;--secondary:#2c3038;--muted:#6a707c;--faint:#9aa0aa;--rule:#e5e7eb;--rule-strong:#d3d7dd;--accent:#2457d6;--accent-soft:#eaf0fd;--accent-ink:#1b46b4;--marker:#dbe6fd;--good:#13834b;--good-soft:#e8f5ee;--caution:#b26a00;--caution-soft:#fdf3e2;--bad:#c4321f;--bad-soft:#fcebe8;--violet:#6a4fc8;--violet-soft:#f0ecfb;--code:#f6f7f9;--badge:#111318;--badge-ink:#fff;--shadow:0 1px 2px rgb(16 24 40/.04),0 1px 3px rgb(16 24 40/.03);
--sans:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Segoe UI","Microsoft YaHei","Noto Sans SC",sans-serif;--mono:"SF Mono",ui-monospace,"JetBrains Mono",Menlo,Consolas,monospace}
```

> 注：上面 `--sans` 为 reader.css 基线值。按 §2 的默认规则，实现时须替换为**普惠体优先栈**：
> `--sans:"PuHuiTi","Alibaba-PuHuiTi","Alibaba PuHuiTi 3.0","Alibaba PuHuiTi 2.0","Alibaba PuHuiTi",AlibabaPuHuiTi,-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Segoe UI","Microsoft YaHei","Noto Sans SC",sans-serif;`
> 并配合 `@font-face { src: local(...) }`，保持单文件、离线、无网络字体。

## 3. 四套风格（可切换，默认 clean）

- 根 `<html data-style="clean">`；其它取值 `editorial` / `product` / `swiss`。
- 切换控件：顶部一个下拉框 `<select id="style-select" aria-label="视觉风格">`，选项 `clean`（简洁）/ `editorial`（报刊）/ `product`（产品）/ `swiss`（瑞士）；当前值即 `<html data-style>`，切换后立即生效。
- 持久化：选择写入 `localStorage['elinux-deck-style']`；启动读 `?style=` → localStorage → `clean`，全部用 `try/catch` 兜底，非法值回退 `clean`。
- 各风格令牌（逐字取自 reader.css light 调色板）：

```css
[data-style=editorial]{--paper:#f6f2ea;--panel:#fbf8f2;--surface:#fbf8f2;--sunk:#f1ece2;--zebra:#f3eee5;--code:#f1ece2;--ink:#1d1a16;--secondary:#3a352e;--muted:#7a7166;--faint:#a39a8e;--rule:#e4dccf;--rule-strong:#d4c9b8;--accent:#9c2f1f;--accent-soft:#f4e6df;--accent-ink:#86261a;--marker:#f0d9cf;--badge:#1d1a16;--badge-ink:#fbf8f2;--shadow:none;--serif:"Songti SC","Noto Serif SC","Source Han Serif SC",Georgia,"Times New Roman",serif}
[data-style=product]{--paper:#f3f4f8;--panel:#fff;--surface:#fff;--sunk:#f5f6fb;--zebra:#f7f8fc;--code:#f5f6fb;--ink:#0b0d12;--secondary:#272b35;--muted:#626a7b;--faint:#99a0ae;--rule:#e7e9f0;--rule-strong:#d7dbe6;--accent:#5b4bf5;--accent-soft:#f1efff;--accent-ink:#4a3be0;--marker:#e4e0ff;--badge:#5b4bf5;--badge-ink:#fff;--shadow:0 1px 2px rgb(16 24 40/.04),0 8px 24px rgb(16 24 40/.06)}
[data-style=swiss]{--control-border:#d4d4d4;--paper:#fff;--panel:#fff;--surface:#fff;--sunk:#f4f4f4;--zebra:#f7f7f7;--code:#f4f4f4;--ink:#000;--secondary:#1f1f1f;--muted:#6b6b6b;--faint:#a0a0a0;--rule:#e6e6e6;--rule-strong:#000;--accent:#ff4f00;--accent-soft:#fff0e8;--accent-ink:#d94300;--marker:#ffe0cf;--badge:#000;--badge-ink:#fff;--shadow:none}
```

风格结构差异（按需覆盖，保持同一语义）：
- editorial：衬线标题、发丝线、去卡片（`.page-body` 透明 + 顶部线）。
- product：大圆角、无边框卡片、结论卡片带柔和的强调色渐变。
- swiss：纯白、黑色粗规则线、方角、超大编号。

## 4. 页面骨架

```html
<header id="top">  固定顶栏：品牌 · 页目录 nav · 风格下拉框 · 全屏按钮 · ‹ › 按钮 · 页码 </header>
<div id="stage">
  <section class="page cover" data-title="封面"> … </section>   <!-- 浅色 masthead 观感 -->
  <section class="page" data-title="章节名"> … </section>       <!-- 可多页 -->
</div>
```

- `.page`：背景 `var(--paper)`，禁止滚动，`padding` 约 40×56。
- `.page-body`：内容卡片——`background:var(--panel)`、`border:1px solid var(--rule)`、`border-radius:12px`、`box-shadow:var(--shadow)`、内边距约 32×40；页脚 `.foot` 落在纸面上。
- 封面：archify masthead 观感——`kicker`（强调色、字距放大的小标签）→ `h1`（ink）→ `sub` / `cover-meta`（muted），**不使用深色底色**。
- 原生 SVG：钉 `data-theme="light"`；`.diagram-preview[data-theme="light"]` 的 `--arrow-emphasis / --reader-accent / --reach-color` 指向 `var(--accent)`，切风格时图内强调色随变。

## 5. 组件尺度与版面（1920×1080 基准）

### 5.1 字号阶梯

> 一套协调的阶梯：标题 / 小节 / 正文 / 辅助约按 **34 : 24 : 20 : 15（px）** 收敛；同一份报告内层级关系必须一致，允许 ±2px 微调，但不要出现正文接近标题、或辅助文字过小的失衡。

| 元素 | 规格 |
|---|---|
| 封面主标题 h1 | 64–68px / 700，ink，行高 ~1.15 |
| 封面副标 | 24–26px / 1.6，secondary |
| 封面 kicker / meta | kicker 16–17px 强调色、字距放大、大写；meta 16–17px muted，mono |
| 页面标题 h2 | 32–34px / 600，ink |
| 页导语 | 18–20px，muted |
| 小节标题 h3 | 22–24px / 600 |
| 正文段落 / 列表 | 19–20px / 1.6 |
| 表格 | 19–20px / 1.5；表头 15–16px muted + 底部 1px `rule`；隔行 `zebra` |
| 结论 `.verdict` | 21–22px / 600，`accent-soft` 底 + 左侧 `inset 6px` 的 `accent` 竖条 |
| 代码 | 16px / mono（相对正文 `.9em`），`code` 底 + `rule` 边框 |
| 原生图内文字 | 主标签 17–18px，次标签 / 函数名 14–15px；SVG 一律加 `class="dg"` 作用域，用 `.dg .t1/.t2/.fn` 控制 |
| 页脚 / 来源 / 注 | 14–15px muted；`.note` 15–16px |
| 顶栏目录 / 按钮 | 14px；页码 mono 14px |
| 编号徽标 | 圆 24px，数字 12–13px，tabular-nums |

### 5.2 版面与对齐（强制）

- **卡片高度固定**：`#stage` 固定 1920×1080，`.page-body` 用 `flex:1` 填满，所有页等高；不要按内容多少改变卡片高度。
- **正文顶部对齐**：步骤、表格、双栏、列表一律从卡片顶部开始排列，**禁止在卡片内用 `justify-content:center` 之类的垂直居中**。
- **标题↔正文间距固定一致**：该间距 = 页面 `gap`（约 14px）+ 卡片上 `padding`（约 26px）≈ **40px**，全篇相同，不随内容多少漂移。
- **允许内容下方留白**：内容较少时留白落在卡片底部即可，**不要靠居中“摊匀”留白**来制造平衡。
- 例外：纯图型页（`.diagram` 内嵌 SVG）可垂直撑满并居中；一旦该页含文字正文（步骤 / 表格 / 双栏），正文部分必须按上面的规则顶部对齐。

## 6. 翻页脚本（最小实现，可直接复用）

```js
(function(){
  var pages=[].slice.call(document.querySelectorAll('.page'));
  var stage=document.getElementById('stage'),cur=0;
  function go(i){
    cur=Math.max(0,Math.min(pages.length-1,i));
    pages.forEach(function(p,j){p.classList.toggle('on',j===cur);});
    var b=document.querySelectorAll('#nav button');
    for(var k=0;k<b.length;k++)b[k].classList.toggle('on',k===cur);
    var c=document.getElementById('counter'); if(c)c.textContent=(cur+1)+' / '+pages.length;
    if(history.replaceState)history.replaceState(null,'','#p'+(cur+1));
  }
  function fit(){
    var s=Math.min(window.innerWidth/1920,(window.innerHeight-52)/1080);
    stage.style.transform='scale('+s+')';
  }
  document.getElementById('prev').onclick=function(){go(cur-1);};
  document.getElementById('next').onclick=function(){go(cur+1);};
  var nb=document.querySelectorAll('#nav button');
  for(var n=0;n<nb.length;n++)(function(k){nb[k].onclick=function(){go(k);};})(n);
  document.addEventListener('keydown',function(e){
    if(e.key==='ArrowRight'||e.key==='PageDown'||e.key===' '){go(cur+1);e.preventDefault();}
    else if(e.key==='ArrowLeft'||e.key==='PageUp'){go(cur-1);e.preventDefault();}
    else if(e.key==='Home'){go(0);}
    else if(e.key==='End'){go(pages.length-1);}
  });
  window.addEventListener('resize',fit);
  var h=parseInt((location.hash||'').replace('#p',''),10);
  fit();go(isNaN(h)?0:h-1);
})();
```

风格下拉框（与上面的翻页脚本并存）：

```js
var root=document.documentElement,styleSel=document.getElementById('style-select');
var STYLES=['clean','editorial','product','swiss'];
function setStyle(s){if(STYLES.indexOf(s)<0)s='clean';root.dataset.style=s;if(styleSel)styleSel.value=s;}
if(styleSel)styleSel.onchange=function(){setStyle(styleSel.value);try{localStorage.setItem('elinux-deck-style',styleSel.value);}catch(e){}};
(function(){var s='clean';try{s=new URLSearchParams(location.search).get('style')||localStorage.getItem('elinux-deck-style')||'clean';}catch(e){}setStyle(s);})();
```

全屏按钮（同一段脚本内，`fit()` 来自翻页脚本）：

```js
var fsBtn=document.getElementById('fullscreen');
function fsOn(){return !!(document.fullscreenElement||document.webkitFullscreenElement);}
function toggleFs(){try{
  if(fsOn()){(document.exitFullscreen||document.webkitExitFullscreen).call(document);}
  else{var el=document.documentElement,p=el.requestFullscreen?el.requestFullscreen():el.webkitRequestFullscreen();if(p&&p.catch)p.catch(function(){});}
}catch(e){}}
if(fsBtn)fsBtn.onclick=toggleFs;
document.addEventListener('keydown',function(e){if(e.key==='f'||e.key==='F')toggleFs();});
['fullscreenchange','webkitfullscreenchange'].forEach(function(ev){document.addEventListener(ev,function(){
  if(fsBtn){fsBtn.setAttribute('aria-pressed',String(fsOn()));fsBtn.setAttribute('aria-label',fsOn()?'退出全屏':'全屏');}
  setTimeout(fit,60);
});});
```

## 7. 自检清单

- [ ] 舞台 1920×1080，窗口变化时等比缩放，无滚动条
- [ ] 顶栏目录 / ‹ › 按钮 / 键盘 / hash 四种翻页方式均可用
- [ ] 默认 clean，四套风格用下拉框切换，刷新后保持
- [ ] 全屏按钮可进入 / 退出全屏，退出后舞台缩放正确
- [ ] 页面为纸面 + 白卡片；封面为浅色 masthead 观感
- [ ] 字体优先阿里巴巴普惠体（`@font-face { src: local(...) }` 兜底），未安装时回退系统栈；无网络字体；数字 tabular-nums
- [ ] 原生图强调色随 `--accent` 变化
- [ ] 单文件、内联 CSS/JS、离线可开
- [ ] 内容不溢出；溢出则拆页而非缩字号
- [ ] 字号符合 §5.1 阶梯，标题明显大于正文，层级关系一致
- [ ] 正文顶部对齐，标题↔正文间距固定（≈40px），卡片内无垂直居中
- [ ] 卡片高度由固定舞台决定，所有页等高；原生图含 `class="dg"` 作用域