#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
route_intent.py —— el-router 意图打分（对应 references/intent-patterns.md 的特征表与打分规则）

用法:
  route_intent.py [TEXT] [--json] [--files FILE ...] [--threshold N]
  echo "..." | route_intent.py [--json]

评分（intent-patterns.md 第 3 节）:
  score = Σ强信号×5 + Σ文件特征×3 + min(关键词种类,2)×2 + 负向信号(-3)
  阈值 THRESHOLD = 4
  - |候选|==0 → 澄清
  - |候选|==1 → 单意图
   - 存在动作连接词 → 多意图编排
   - 最高分 ≥ 次高分×2（且无强制多意图规则）→ 取最高分
   - 否则 → 多意图编排，按依赖层级排序：
     诊断/测量（BUG/OPT/KAN）→ 实施（DRV/BSP）→ 审查（REV）
     → 转化（PAT/INT）→ 可视化（VIS，永远收尾）
   - W1/W2/W3/W6 会补齐阶段表中的必需意图（如 W1 自动补 REV），
     输出 workflow / workflow_stages；W3 新驱动默认提示轻量自检
  VIS（画图/一页报告）不走打分：命中画图动词即进候选，并永远排在最后；
  负向“只要文字 / 不用画图”时 VIS 出局。

输出: 默认人类可读摘要；--json 输出完整得分与判定。
退出码: 0 正常（不抛出错误结论）；2 参数/读取错误。
"""
import argparse
import json
import re
import sys

THRESHOLD = 4

INTENTS = {
    "BUG": "elinux-bug-analysis",
    "DRV": "elinux-driver-dev",
    "OPT": "elinux-code-optimize",
    "REV": "elinux-code-review",
    "KAN": "elinux-kernel-analyze",
    "BSP": "bsp-bringup",
    "PAT": "elinux-patent-writer",
    "INT": "elinux-interview-designer",
    "VIS": "el-archify",
}

# 2.1 强信号（+5）
# 每条用 (正则, 是否要求附近有 BUG/WARNING/Oops 等词)
STRONG = {
    "BUG": [
        (r"Unable to handle kernel (NULL pointer dereference|paging request)", False),
        (r"Internal error: Oops", False),
        (r"Kernel panic - not syncing", False),
        (r"Call ?[Tt]race:", True),   # 附近要有 BUG:/WARNING:/Oops
        (r"BUG: (KASAN|KFENCE|scheduling while atomic|sleeping function called|spinlock|soft lockup)", False),
        (r"WARNING: possible (circular|recursive) locking dependency", False),
        (r"INFO: task .* blocked for more than \d+ seconds", False),
        (r"rcu: INFO: rcu_(sched|preempt) detected stalls", False),
        (r"Out of memory: Killed process", False),
        (r"invoked oom-killer", False),
        (r"watchdog: (BUG: soft lockup|Watchdog detected hard LOCKUP)", False),
        (r"Synchronous External Abort|SError Interrupt|Unhandled fault", False),
    ],
    "REV": [
        (r"^diff --git a/", False),
        (r"^--- a/.*\n\+\+\+ b/", False),
        (r"^@@ -\d+,\d+ \+\d+,\d+ @@", False),
        (r"Signed-off-by:", False),
        (r"^Subject: \[PATCH", False),
    ],
    "OPT": [
        (r"# Samples:", False),
        (r"# Overhead", False),
        (r"# tracer:", False),
        (r"initcall .* returned .* after \d+ usecs", False),
        (r"T: \d+ \(.*\) P:.* Max:", False),
        (r"^\s*MemTotal:", False),
        (r"^\s*slabinfo\b", False),
    ],
    "DRV": [
        (r"module_(platform|i2c|spi)_driver\(", False),
        (r"struct (platform|i2c|spi)_driver", False),
        (r"of_device_id", False),
        (r"Reset value", False),
    ],
    "BSP": [
        (r"U-Boot \d{4}\.\d{2}", False),
        (r"DDR .* MHz", False),
        (r"Starting kernel", False),
        (r"BR2_", False),
        (r"bitbake", False),
        (r"MACHINE\s*=", False),
    ],
}
BUG_NEAR_RE = re.compile(r"BUG:|WARNING:|Oops")

# 2.2 文件特征（+3）：对文件名/路径样式 token 匹配（忽略大小写）
# 元组中第 2 项为 True 表示仅匹配显式 --files 或带文件扩展名，避免纯中文词汇在正文误命中
FILE_FEATS = {
    "BUG": [(r"dmesg[^/\s]*\.log", False), (r"console-ramoops[^/\s]*", False), (r"vmcore", False), (r"[^/\s]*\.crash", False), (r"last_kmsg", False)],
    "REV": [(r"[^/\s]*\.patch", False), (r"[^/\s]*\.diff", False)],
    "OPT": [(r"perf\.data", False), (r"trace\.dat", False), (r"[^/\s]*\.svg", False), (r"bootchart[^/\s]*", False)],
    "DRV": [(r"[^/\s]*\.c", False), (r"Kconfig", False), (r"Makefile", False), (r"[^/\s]*dt-binding[^/\s]*\.yaml", False), (r"[^/\s]*binding[^/\s]*\.yaml", False)],
    "BSP": [(r"[^/\s]*\.dtsi?", False), (r"_defconfig", False), (r"local\.conf", False), (r"u-boot[^/\s]*\.bin", False)],
    "PAT": [(r"交底书[^/\s]*\.docx", False), (r"[^/\s]*专利[^/\s]*", True)],
    "INT": [(r"JD[^/\s]*\.md", False), (r"[^/\s]*岗位[^/\s]*", True), (r"[^/\s]*面试[^/\s]*", True)],
}

# 2.3 关键词（+2，同意图最多计 2 种）
KEYWORDS = {
    "BUG": ["崩溃", "崩", "死机", "重启", "卡死", "挂了", "报错", "异常", "panic", "复现", "偶现", "根因", "死锁",
            "crash", "hang", "reboot", "oops", "root cause", "deadlock", "bug"],
    "DRV": ["写驱动", "移植", "适配", "probe", "设备树节点", "设备树", "驱动", "编译报错", "注册", "字符设备", "sysfs", "ioctl", "修复",
            "修一下", "修改", "改一下", "开发驱动", "编写驱动", "新增驱动", "新驱动",
            "driver", "port", "bring up a device"],
    "OPT": ["慢", "太慢", "性能", "优化", "延迟", "卡顿", "吞吐", "启动时间", "内存占用", "功耗", "实时性", "耗时",
            "optimize", "latency", "throughput", "boot time", "performance"],
    "REV": ["review", "审查", "检视", "评审", "看看代码有没有问题", "帮我检查", "审查上个提交",
            "review HEAD", "审查这个 commit", "audit", "check my patch", "review this commit",
            "帮我看看", "看看", "看一下", "看下", "帮我看下", "检查", "有没有问题", "有没有什么问题",
            "上个提交", "上一个提交", "上次提交", "上个 commit", "commit", "diff", "patch", "补丁"],
    "BSP": ["点亮", "bring up", "新板", "uboot", "启动不了", "上电没输出", "Buildroot", "Yocto",
            "根文件系统", "u-boot", "rootfs", "board bring-up"],
    "PAT": ["专利", "申请专利", "写专利", "交底书", "权利要求", "发明点", "创新点", "知识产权",
            "patent", "claims", "invention disclosure"],
    "INT": ["面试", "面试题", "出题", "笔试", "考察", "招聘", "候选人", "评分", "简历", "网络安全面试", "固件安全面试",
            "interview", "hiring", "quiz", "resume-based interview"],
    "KAN": ["分析源码", "怎么实现", "调用链", "函数在哪", "源码分析", "实现机制", "追一下", "追踪", "追溯", "追查",
            "how does", "call chain", "source analysis"],
    "VIS": ["可视化", "做一页报告", "一页纸", "用页面讲", "visualize", "one-pager", "explain with a page"],
}

# 2.4 动作连接词
CONNECTORS = ["并", "然后", "再", "顺便", "同时", "之后", "帮我修复", "给出补丁", "写成专利", "出成题",
              "修一下", "改一下", "帮我改", "修改"]

# 3.1 VIS 画图动词（独立于分数）
VIS_TRIGGERS = [
    "画一下", "画个", "画张", "画图", "架构图", "时序图", "状态图", "状态机", "流程图", "调用链图",
    "er 图", "er图", "数据流图", "时间线", "瀑布图", "可视化", "做成一页", "用页面讲", "做一页报告", "一页纸",
    "draw", "diagram", "visualize", "one-pager", "explain with a page", "architecture chart",
]
VIS_NEGATIVE = [
    r"(?:不用|不要|无需|无须|不需要|不必|别|勿|禁止|不想|不做|不画|不想要?)\s*(?:再|去|给我|帮我)?\s*"
    r"(?:画|做|生成|给|出|要)?\s*(?:任何)?\s*"
    r"(?:架构图|时序图|状态图|状态机|流程图|调用链图|er\s*图|数据流图|时间线|瀑布图|图表|图|页面|一页纸?|报告|可视化|deck|diagram|chart|visuali[sz]ation)",
    r"(?:只要|只给|只出|只用|仅要|仅需)\s*(?:文字|文本)",
    r"(?:文字|文本)\s*(?:就|即可)?\s*(?:行|说清楚|说明)",
]

NEGATIVE = [
    (r"不用改代码|只要分析", ["DRV"]),
    (r"只看规范", ["BUG", "OPT"]),
    (r"只要文字|不用做页面|不用做图|不用图|不用画", ["VIS"]),
]

# 用户空间应用上下文：仅当同时没有嵌入式/内核信号时才判 out_of_scope，
# 不因 "Web"/"Qt" 子串误杀“板子上跑 Web 服务时 panic”这类板端问题。
USERSPACE_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])(?:qt|web)(?![A-Za-z0-9_])|前端|后端|业务逻辑|python\s*业务|"
    r"手机\s*app|android\s*app|小程序|网页|浏览器|桌面应用|上位机"
)
EMBEDDED_RE = re.compile(
    r"(?i)内核|kernel|驱动|driver|设备树|\bdtsi?\b|u-boot|uboot|\bbsp\b|\bsoc\b|"
    r"板子|板端|开发板|单片机|固件|firmware|dmesg|串口|rootfs|buildroot|yocto|嵌入式|启动日志|bootloader"
)
LAYER = {"BUG": 0, "OPT": 0, "KAN": 0, "DRV": 1, "BSP": 1, "REV": 2, "PAT": 3, "INT": 3, "VIS": 4}
GENERIC_REVIEW_KEYWORDS = {"帮我看看", "看看", "看一下", "看下", "帮我看下"}


# 虚词归一并：让"审查一下上个提交"能匹配关键词"审查上个提交"
_FILLER_RE = re.compile(r"一下|一个|这个|那个|这|那|个|请|帮我|帮忙|可以|能否|吗|呢|吧|的|了|啊")
_SYMBOL_RE = re.compile(r"(?<![A-Za-z0-9_])[a-z][a-z0-9]*_[a-z0-9_]+(?![A-Za-z0-9_])")


def _fold(s):
    return _FILLER_RE.sub("", s.lower())


def _has(text_lower, kw, folded=None):
    if kw.lower() in text_lower:
        return True
    if folded is not None and _fold(kw) and _fold(kw) in folded:
        return True
    return False


def _first_hit_pos(text, intent):
    tl = (text or "").lower()
    best = None
    for kw in KEYWORDS.get(intent, []):
        pos = tl.find(kw.lower())
        if pos >= 0 and (best is None or pos < best):
            best = pos
    for rx, _need in STRONG.get(intent, []):
        m = re.search(rx, text or "", re.M)
        if m and (best is None or m.start() < best):
            best = m.start()
    return best if best is not None else 10 ** 9


def order_by_dependency(intents, scores, text):
    """诊断/测量 → 实施 → 审查 → 转化 → 可视化；同级内按分数、叙述顺序。"""
    order_index = list(INTENTS.keys())
    return sorted(set(intents), key=lambda k: (
        LAYER.get(k, 9), -scores.get(k, 0), _first_hit_pos(text, k), order_index.index(k)))


def _has_fix_request(text):
    return bool(re.search(
        r"修一下|修复|修好|修掉|修一修|改一下|改成|改为|修改|帮我改|改代码|改驱动|"
        r"给出?补丁|(?:打|写|出|生成|做)\s*(?:个|一个)?\s*(?:补丁|patch)|"
        r"\bpatch\b|\bfix(?:es|ed|ing)?\b",
        text or "", re.I))


def _wants_opt(text):
    return bool(re.search(
        r"优化|提速|加速|性能|太慢|慢|耗时|延迟|卡顿|吞吐|启动时间|内存占用|功耗|实时性|"
        r"optimize|optimis|performance|latency|throughput|boot time|speed",
        text or "", re.I))


NEW_DRIVER_RE = re.compile(
    r"(?:写|编写|开发|实现|新增|添加|新建|创建|设计)[^，。；,;\n]{0,12}驱动|"
    r"新驱动|驱动[^，。；,;\n]{0,8}(?:开发|编写|怎么写|如何写|实现)"
)


def _is_new_driver_request(text):
    return bool(NEW_DRIVER_RE.search(text or ""))


def _rev_only_generic(hits_rev):
    if hits_rev.get("strong") or hits_rev.get("files"):
        return False
    kws = hits_rev.get("keywords") or []
    return bool(kws) and all(k in GENERIC_REVIEW_KEYWORDS for k in kws)


def _pin_workflow_head(order, code):
    """让 order 的首个技能与标准工作流的第一阶段一致（如 W2 必须 OPT 开头）。"""
    head = {"W1": "BUG", "W2": "OPT", "W3": "DRV", "W5": "BSP", "W6": "BUG"}.get(code)
    if head and head in order and order[0] != head:
        return [head] + [k for k in order if k != head]
    return order


def score_text(text, files=None, threshold=THRESHOLD):
    text = text or ""
    tl = text.lower()
    files_text = " ".join(files or [])
    fl = files_text.lower()
    hay = tl + "\n" + fl

    scores = {k: 0 for k in INTENTS}
    hits = {k: {"strong": [], "files": [], "keywords": [], "negative": []} for k in INTENTS}

    # 强信号（对原文逐行也能匹配 ^ 锚点）
    for intent, rules in STRONG.items():
        for rx, need_near in rules:
            flags = re.M
            m = re.search(rx, text, flags)
            if not m:
                continue
            if need_near:
                # 只检查匹配之外的前后文，避免 "Call trace:" 自己满足自己
                around = text[max(0, m.start() - 300): m.start()] + "\n" + text[m.end(): m.end() + 300]
                if not BUG_NEAR_RE.search(around):
                    continue
            scores[intent] += 5
            hits[intent]["strong"].append(rx)

    # 文件特征
    for intent, pats in FILE_FEATS.items():
        for p, files_only in pats:
            target = fl if files_only else hay
            if files_only and not target:
                # 若未传 --files，仅当正文中出现带常见扩展名的文件名时才匹配
                ext_pat = p + r"\.(?:md|txt|docx|pdf|xlsx|csv)"
                if re.search(ext_pat, tl, re.I):
                    scores[intent] += 3
                    hits[intent]["files"].append(p)
                continue
            if re.search(p, target, re.I):
                scores[intent] += 3
                hits[intent]["files"].append(p)

    # 关键词（同意图最多计 2 种）；虚词归一后再匹配
    folded = _fold(hay)
    for intent, kws in KEYWORDS.items():
        found = [k for k in kws if _has(hay, k, folded)]
        if found:
            n = min(len(found), 2)
            scores[intent] += n * 2
            hits[intent]["keywords"] = found
            # KAN 补充启发式：已命中源码分析关键词 + 出现 snake_case 符号名 → 视为第 2 种关键词
            if intent == "KAN" and n < 2 and _SYMBOL_RE.search(text):
                scores[intent] += 2
                hits[intent]["keywords"].append("<符号名>")

    # 负向信号
    vis_out = any(re.search(rx, text, re.I) for rx in VIS_NEGATIVE)
    for rx, targets in NEGATIVE:
        if re.search(rx, text, re.I):
            if "VIS" in targets:
                vis_out = True
            for t in targets:
                if t in scores:
                    scores[t] -= 3
                    hits[t]["negative"].append(rx)

    # VIS 画图动词（独立于分数）
    vis_trigger = [w for w in VIS_TRIGGERS if _has(text, w)]
    vis_eligible = bool(vis_trigger) and not vis_out
    if vis_out:
        vis_trigger = []

    # “看看/帮我看下”这类泛化查看词：有更具体的意图时让位于具体意图
    generic_rev_dropped = False
    if _rev_only_generic(hits["REV"]) and any(
            scores[k] > 0 for k in INTENTS if k not in ("REV", "VIS")):
        scores["REV"] = 0
        hits["REV"]["keywords"] = []
        generic_rev_dropped = True

    out_of_scope = bool(USERSPACE_RE.search(text)) and not bool(EMBEDDED_RE.search(text))

    non_vis = [k for k in INTENTS if k != "VIS"]
    candidates = [k for k in non_vis if scores[k] >= threshold]
    weak = [k for k in non_vis if 0 < scores[k] < threshold]

    # 动作连接词；单字"并/再"排除"合并/一并/并不/不再"，"并"也不匹配"合并"
    connectors_present = []
    for c in CONNECTORS:
        if c == "并":
            if re.search(r"(?<![合兼一])并(?![不未没])", text):
                connectors_present.append(c)
        elif c == "再":
            if "再" in text and not re.search("不再", text):
                connectors_present.append(c)
        elif c in text:
            connectors_present.append(c)

    def ensure(intent):
        if intent not in candidates:
            candidates.append(intent)

    # W6：根据 bug/方案出面试题 → BUG 提炼案例 + INT
    w6_link = ("INT" in candidates and "BUG" in weak and "根据" in text)
    if w6_link:
        ensure("BUG")

    # 动作连接词 + 弱信号 → 纳入多意图
    if connectors_present and weak:
        for w in weak:
            ensure(w)

    # 故障 + 修复动作 → W1 的 BUG→DRV→REV（REV 在阶段补全时加入）
    want_fix = _has_fix_request(text)
    fix_context = False
    if want_fix and ("BUG" in candidates or "BUG" in weak):
        ensure("BUG")
        ensure("DRV")
        fix_context = True

    # 单个弱信号但含义明确（诊断/源码/审查）→ 单意图，而不是一律澄清
    if not candidates:
        positive = [k for k in non_vis if scores[k] > 0]
        if len(positive) == 1 and positive[0] in ("BUG", "OPT", "KAN", "REV"):
            candidates.append(positive[0])

    # 只有代码、没有日志的故障描述：先按代码推断 BUG，再做针对性审查
    code_context = bool(re.search(r"代码|源码|函数|\bcode\b|source code", text, re.I))
    code_risk = False
    if ("BUG" in candidates and code_context and not hits["BUG"]["strong"]
            and not hits["BUG"]["files"]):
        code_risk = True
        if "REV" not in candidates:
            scores["REV"] = max(scores["REV"], 2)
            hits["REV"]["keywords"].append("<代码故障针对性审查>")
            ensure("REV")

    # VIS 与其他正向弱意图并存时保留这些意图（DRV 的 probe/驱动 等偶然名词除外）
    if vis_eligible:
        for w in weak:
            if w not in candidates and w not in ("DRV", "BSP"):
                ensure(w)

    # 用户空间应用上下文且无强内核证据 → out_of_scope（VIS 明确命中时仍可画图）
    has_strong_evidence = any(hits[k]["strong"] or hits[k]["files"] for k in non_vis)
    if out_of_scope and not vis_eligible and not has_strong_evidence:
        note = "用户空间应用开发（与内核/BSP 无关）→ 交还通用能力处理"
        if generic_rev_dropped:
            note += "；泛化“看看”信号已让位于具体意图"
        return {
            "scores": scores, "hits": hits, "candidates": [],
            "connectors": connectors_present, "vis_trigger": vis_trigger,
            "vis_negative": vis_out, "decision": "out_of_scope", "order": [],
            "skills": [], "note": note, "threshold": threshold,
            "workflow": "", "workflow_stages": [],
        }

    non_vis_candidates = [k for k in candidates if k != "VIS"]
    order = order_by_dependency(non_vis_candidates, scores, text)
    if vis_eligible:
        order = order + ["VIS"]

    # 工作流推荐 + 阶段表一致性补全
    wf = recommend_workflow(order, text) if order else ""
    code = wf.split()[0] if wf else ""
    added = []
    required = []
    if code == "W1":
        required = ["BUG", "DRV", "REV"]
    elif code == "W2":
        required = ["OPT", "BSP" if "BSP" in order else "DRV", "REV"]
    elif code == "W3":
        required = ["DRV", "REV"]
    elif code == "W6":
        required = ["BUG", "INT"]
    for k in required:
        if k not in order:
            order.append(k)
            added.append(k)
    if added:
        order = order_by_dependency([k for k in order if k != "VIS"], scores, text)
        if vis_eligible:
            order = order + ["VIS"]
        wf = recommend_workflow(order, text) or wf
        code = wf.split()[0] if wf else ""
        for k in added:
            ensure(k)
    if code:
        order = _pin_workflow_head(order, code)

    # 证据主导（无强制多意图规则时）仍可取最高分；有连接词/W1-W6/代码故障/修复诉求则保持多意图
    force_multi = bool(connectors_present or w6_link or vis_eligible or code_risk
                       or fix_context or added or wf)
    note_dom = ""
    if not force_multi and len(order) >= 2 and "VIS" not in order:
        ranked = sorted(order, key=lambda k: scores[k], reverse=True)
        if scores[ranked[0]] >= scores[ranked[1]] * 2:
            order = [ranked[0]]
            note_dom = f"最高分 {scores[ranked[0]]} ≥ 次高分 {scores[ranked[1]]}×2 → 取最高分"

    workflow_stages = list(WORKFLOW_STAGES.get(code, [])) if code else list(order)

    if not order:
        decision = "clarify"
        note = "无意图达到阈值 → 进入澄清（intent-patterns.md 第 5 节模板）"
    elif len(order) == 1:
        decision = "single"
        note = "单意图"
    else:
        decision = "multi"
        note = "多意图按依赖排序（诊断/测量→实施→审查→转化→可视化）"
    if wf:
        note += f"；参考 {wf}"
    if code == "W3":
        note += "；新驱动默认执行轻量自检（至少一行自检结论）"
    if generic_rev_dropped:
        note += "；泛化“看看”信号已让位于具体意图"
    if note_dom:
        note = note_dom + ("；" + note if note else "")
    if order == ["VIS"]:
        note = "仅 VIS 命中画图动词 → el-archify 场景一（画图）"
    elif "VIS" in order and len(order) > 1:
        note = "VIS 与其他意图并存 → 专业技能先执行，el-archify 收尾（不再询问）"
        if wf:
            note += f"；参考 {wf}"

    return {
        "scores": scores,
        "hits": hits,
        "candidates": [k for k in order if k != "VIS"] + (["VIS"] if order and order[-1] == "VIS" else []),
        "connectors": connectors_present,
        "vis_trigger": vis_trigger,
        "vis_negative": vis_out,
        "decision": decision,
        "order": order,
        "skills": [INTENTS[k] for k in order],
        "note": note,
        "threshold": threshold,
        "workflow": wf,
        "workflow_stages": workflow_stages,
    }


WORKFLOW_STAGES = {
    "W1": ["BUG", "DRV", "REV"],
    "W2": ["OPT", "DRV", "REV", "OPT"],
    "W3": ["DRV", "REV", "DRV"],
    "W4": ["PAT"],
    "W5": ["BSP", "DRV", "BUG"],
    "W6": ["BUG", "INT"],
}


def recommend_workflow(order, text):
    s = set(order)
    want_fix = _has_fix_request(text)
    want_opt = _wants_opt(text)
    if "PAT" in s:
        return "W4 成果转化（技术方案 → 专利）"
    if "INT" in s and ("BUG" in s or "W6" in (text or "")):
        return "W6 案例转题（故障/方案 → 面试题）"
    if "BUG" in s and want_fix and ("DRV" in s or "REV" in s):
        return "W1 故障闭环（日志 → 修复 → 审查）"
    if "OPT" in s and want_opt and ("DRV" in s or "BSP" in s or "REV" in s):
        return "W2 性能闭环（测量 → 分析 → 实施 → 审查 → 验证）"
    if "BSP" in s:
        return "W5 新板启动（BSP → 外设驱动 → 故障排查循环）"
    if "DRV" in s and _is_new_driver_request(text):
        return "W3 新驱动交付（开发 → 自检审查 → 测试）"
    return ""


def format_human(r, text=""):
    lines = []
    lines.append(f"阈值 {r['threshold']}；候选: {', '.join(r['candidates']) if r['candidates'] else '无'}")
    for k in INTENTS:
        h = r["hits"][k]
        if r["scores"][k] != 0 or h["strong"] or h["files"] or h["keywords"]:
            parts = []
            if h["strong"]:
                parts.append(f"强信号×{len(h['strong'])}")
            if h["files"]:
                parts.append(f"文件×{len(h['files'])}")
            if h["keywords"]:
                parts.append(f"关键词×{r['scores'][k] // 2 if False else min(len(h['keywords']), 2)}")
            lines.append(f"  {k:<4} {r['scores'][k]:>3}  " + " ".join(parts))
    if r["vis_trigger"]:
        lines.append(f"VIS 画图动词命中: {', '.join(r['vis_trigger'])}")
    if r["vis_negative"]:
        lines.append("VIS 被负向信号排除（用户明确不要图/页面）")
    if r["connectors"]:
        lines.append(f"动作连接词: {', '.join(r['connectors'])}")
    lines.append(f"判定: {r['decision']} — {r['note']}")
    if r["order"]:
        lines.append("建议顺序: " + " → ".join(f"{k}({INTENTS[k]})" for k in r["order"]))
        wf = r.get("workflow") or recommend_workflow(r["order"], text)
        if wf:
            lines.append(f"参考工作流: {wf}")
        stages = r.get("workflow_stages") or []
        if stages and stages != r["order"]:
            lines.append("阶段顺序: " + " → ".join(stages))
    return "\n".join(lines)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="el-router 意图打分（intent-patterns.md）")
    ap.add_argument("text", nargs="*", help="用户输入文本；缺省从 stdin 读")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--files", nargs="*", default=[], help="额外的文件名/路径（用于文件特征）")
    ap.add_argument("--threshold", type=int, default=THRESHOLD, help=f"阈值（默认 {THRESHOLD}）")
    a = ap.parse_args(argv)

    text = " ".join(a.text).strip()
    if not text and not a.files:
        # Windows 控制台/管道默认以 GBK 读 stdin，按 UTF-8 解码以支持中文输入
        if hasattr(sys.stdin, "buffer"):
            text = sys.stdin.buffer.read().decode("utf-8", "replace")
        else:
            text = sys.stdin.read()
        text = text.strip()
    if not text and not a.files:
        ap.error("需要 TEXT 或 stdin 输入")
    r = score_text(text, a.files, a.threshold)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(format_human(r, text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
