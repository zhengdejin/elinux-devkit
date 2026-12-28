#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interview.json 的严格 schema 校验与归一化（HTML / XLSX 构建器共用）。

设计目标（审计 P2-19）：
- 非法 track / difficulty / kind / 数值 / 重复 ID / 评分卡权重和 != 100 一律失败；
- scorecard 省略或为空时，按 track 注入 references/rubric.md §5.4 的默认评分卡；
- 返回深拷贝，不修改调用方数据。

用法（在构建器里）::

    from interview_schema import normalize_interview, SchemaError
    data = normalize_interview(json.loads(...))   # 失败抛 SchemaError
"""

from __future__ import annotations

import copy
from datetime import date as _date

TRACKS = ("bsp", "security", "iot-security")
DIFFICULTIES = ("基础", "中", "困难", "开放")
KINDS = ("概念", "检测", "攻击面", "防御", "实操", "设计")
GRADES = ("A", "B", "C", "D", "E")

# track → 主题色（HTML hero 顶边使用的 --track；不覆盖语义化的 --acc）
TRACK_ACCENTS = {
    "bsp": "#3fb950",
    "security": "#f85149",
    "iot-security": "#bc8cff",
}

# references/rubric.md §5.4「默认评分卡（按轨）」；权重之和必须为 100
DEFAULT_SCORECARDS = {
    "bsp": [
        {"dim": "基础功底（C / OS）", "weight": 20},
        {"dim": "内核与驱动深度", "weight": 30},
        {"dim": "调试与问题定位", "weight": 25},
        {"dim": "工程与协作", "weight": 15},
        {"dim": "学习与表达", "weight": 10},
    ],
    "security": [
        {"dim": "Linux 与网络基础", "weight": 20},
        {"dim": "攻防深度（攻/防对称性）", "weight": 25},
        {"dim": "检测与应急能力", "weight": 25},
        {"dim": "工程与自动化", "weight": 15},
        {"dim": "合规意识与职业伦理", "weight": 15},
    ],
    "iot-security": [
        {"dim": "嵌入式基础（板子/系统）", "weight": 15},
        {"dim": "设备攻防深度（固件/物理/协议）", "weight": 25},
        {"dim": "安全设计能力（信任链/密钥/OTA）", "weight": 25},
        {"dim": "工程落地与成本权衡", "weight": 20},
        {"dim": "合规意识与职业伦理", "weight": 15},
    ],
}


class SchemaError(ValueError):
    """interview.json 不符合 schema；errors 为所有问题的列表。"""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("interview.json schema 校验失败:\n" + "\n".join(
            f"  - {e}" for e in self.errors))


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _nonempty_str(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _check_str(errors, where, value, required=False, nonempty=True):
    if value is None:
        if required:
            errors.append(f"{where}: 必填，不能为空")
        return
    if not isinstance(value, str):
        errors.append(f"{where}: 应为字符串，实际为 {type(value).__name__}")
        return
    if nonempty and required and not value.strip():
        errors.append(f"{where}: 必填，不能为空白字符串")


def _check_str_list(errors, where, value, required=False, nonempty_items=True):
    if value is None:
        if required:
            errors.append(f"{where}: 必填，应为字符串数组")
        return
    if not isinstance(value, list):
        errors.append(f"{where}: 应为字符串数组，实际为 {type(value).__name__}")
        return
    if required and not value:
        errors.append(f"{where}: 至少需要 1 项")
        return
    for i, item in enumerate(value):
        if not isinstance(item, str) or (nonempty_items and not item.strip()):
            errors.append(f"{where}[{i}]: 应为非空字符串")


def _check_optional_dict(errors, where, value):
    if value is None:
        return
    if not isinstance(value, dict):
        errors.append(f"{where}: 应为对象，实际为 {type(value).__name__}")


def _validate_scorecard(errors, scorecard, track):
    where = "scorecard"
    if not isinstance(scorecard, list) or not scorecard:
        errors.append(f"{where}: 必须是非空数组（省略时按 track 使用默认评分卡）")
        return
    seen = set()
    total = 0.0
    all_numeric = True
    for i, item in enumerate(scorecard):
        w = f"{where}[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{w}: 应为对象，实际为 {type(item).__name__}")
            all_numeric = False
            continue
        dim = item.get("dim")
        if not _nonempty_str(dim):
            errors.append(f"{w}.dim: 应为非空字符串")
        elif dim in seen:
            errors.append(f"{w}.dim: 重复的评分维度 {dim!r}")
        else:
            seen.add(dim)
        weight = item.get("weight")
        if not _is_number(weight):
            errors.append(f"{w}.weight: 应为数字（百分比，不带 % 号），实际为 {weight!r}")
            all_numeric = False
        elif weight <= 0:
            errors.append(f"{w}.weight: 必须 > 0，实际为 {weight!r}")
        else:
            total += float(weight)
    if all_numeric and abs(total - 100.0) > 1e-6:
        errors.append(f"{where}: 权重之和必须等于 100，当前为 {total:g}（track={track}）")


def _validate_question(errors, where, q, anchor_ids, has_anchors, track):
    if not isinstance(q, dict):
        errors.append(f"{where}: 应为对象，实际为 {type(q).__name__}")
        return None

    qid = q.get("id")
    if not _nonempty_str(qid):
        errors.append(f"{where}.id: 应为非空字符串")
        qid = None

    for key in ("domain", "question", "answer"):
        val = q.get(key)
        if key == "domain":
            if not _nonempty_str(val):
                errors.append(f"{where}.domain: 应为非空字符串")
        elif not _nonempty_str(val):
            errors.append(f"{where}.{key}: 必填，应为非空字符串")

    diff = q.get("difficulty")
    if diff not in DIFFICULTIES:
        errors.append(f"{where}.difficulty: 必须是 {list(DIFFICULTIES)} 之一，实际为 {diff!r}")

    if "kind" in q and q.get("kind") not in (None, ""):
        if q.get("kind") not in KINDS:
            errors.append(f"{where}.kind: 必须是 {list(KINDS)} 之一，实际为 {q.get('kind')!r}")

    _check_str_list(errors, f"{where}.key_points", q.get("key_points"), required=True)
    for key in ("followups", "bonus", "red_flags", "refs", "tools"):
        _check_str_list(errors, f"{where}.{key}", q.get(key))
    _check_str(errors, f"{where}.intent", q.get("intent"))
    _check_str(errors, f"{where}.anchor", q.get("anchor"))
    _check_str(errors, f"{where}.attack", q.get("attack"))
    _check_str(errors, f"{where}.defense", q.get("defense"))
    _check_optional_dict(errors, f"{where}.hands_on", q.get("hands_on"))
    _check_optional_dict(errors, f"{where}.code", q.get("code"))

    if q.get("sensitive") is not None and not isinstance(q.get("sensitive"), bool):
        errors.append(f"{where}.sensitive: 应为 true/false，实际为 {q.get('sensitive')!r}")
    if q.get("time_min") is not None:
        tm = q.get("time_min")
        if not _is_number(tm) or tm <= 0:
            errors.append(f"{where}.time_min: 应为 > 0 的数字，实际为 {tm!r}")

    # 攻防成对：只要写了 attack 或 defense，另一边就不能为空
    attack = q.get("attack")
    defense = q.get("defense")
    if isinstance(attack, str) and attack.strip() and not (isinstance(defense, str) and defense.strip()):
        errors.append(f"{where}.defense: 写了 attack 时必须同时给出 defense（攻防成对）")
    if isinstance(defense, str) and defense.strip() and not (isinstance(attack, str) and attack.strip()):
        errors.append(f"{where}.attack: 写了 defense 时必须同时给出 attack（攻防成对）")

    # 锚点引用：仅当文件声明了 anchors 时做交叉校验（入口 B 可无锚点）
    if has_anchors and isinstance(q.get("anchor"), str) and q["anchor"].strip():
        if q["anchor"] not in anchor_ids:
            errors.append(f"{where}.anchor: 引用了不存在的锚点 {q['anchor']!r}")

    return qid


def normalize_interview(data):
    """校验 data 并返回注入默认评分卡后的深拷贝；不合法抛 SchemaError。"""
    if not isinstance(data, dict):
        raise SchemaError([f"顶层: 应为 JSON 对象，实际为 {type(data).__name__}"])

    errors = []
    out = copy.deepcopy(data)

    meta = out.get("meta")
    track = None
    if not isinstance(meta, dict):
        errors.append("meta: 必填，应为对象")
    else:
        track = meta.get("track")
        if track not in TRACKS:
            errors.append(f"meta.track: 必须是 {list(TRACKS)} 之一，实际为 {track!r}")
        if not _nonempty_str(meta.get("candidate")):
            errors.append("meta.candidate: 必填，应为非空字符串")
        for key in ("position", "level", "resume_summary", "ethics_notice"):
            _check_str(errors, f"meta.{key}", meta.get(key))
        _check_str_list(errors, "meta.focus", meta.get("focus"))
        d = meta.get("date")
        if d is not None:
            if not isinstance(d, str):
                errors.append(f"meta.date: 应为 YYYY-MM-DD 字符串，实际为 {type(d).__name__}")
            else:
                try:
                    _date.fromisoformat(d)
                except ValueError:
                    errors.append(f"meta.date: 应为 YYYY-MM-DD，实际为 {d!r}")
        dm = meta.get("duration_min")
        if dm is not None and (not _is_number(dm) or dm <= 0):
            errors.append(f"meta.duration_min: 应为 > 0 的数字，实际为 {dm!r}")

    # anchors
    anchors = out.get("anchors")
    anchor_ids = set()
    if anchors is not None:
        if not isinstance(anchors, list):
            errors.append("anchors: 应为数组")
            anchors = []
        for i, a in enumerate(anchors):
            w = f"anchors[{i}]"
            if not isinstance(a, dict):
                errors.append(f"{w}: 应为对象，实际为 {type(a).__name__}")
                continue
            aid = a.get("id")
            if not _nonempty_str(aid):
                errors.append(f"{w}.id: 应为非空字符串")
            elif aid in anchor_ids:
                errors.append(f"{w}.id: 重复的锚点 ID {aid!r}")
            else:
                anchor_ids.add(aid)
            for key in ("source", "quote", "note"):
                _check_str(errors, f"{w}.{key}", a.get(key))
            _check_str_list(errors, f"{w}.tech", a.get("tech"))
        has_anchors = bool(anchors)
    else:
        has_anchors = False
        out["anchors"] = []

    # sections / questions
    sections = out.get("sections")
    question_ids = set()
    question_count = 0
    if not isinstance(sections, list) or not sections:
        errors.append("sections: 必填，应为非空数组")
        sections = []
    for si, sec in enumerate(sections):
        sw = f"sections[{si}]"
        if not isinstance(sec, dict):
            errors.append(f"{sw}: 应为对象，实际为 {type(sec).__name__}")
            continue
        if not _nonempty_str(sec.get("title")):
            errors.append(f"{sw}.title: 应为非空字符串")
        _check_str(errors, f"{sw}.desc", sec.get("desc"))
        qs = sec.get("questions")
        if not isinstance(qs, list) or not qs:
            errors.append(f"{sw}.questions: 必填，应为非空数组")
            continue
        for qi, q in enumerate(qs):
            qw = f"{sw}.questions[{qi}]"
            question_count += 1
            qid = _validate_question(errors, qw, q, anchor_ids, has_anchors, track)
            if qid is not None:
                if qid in question_ids:
                    errors.append(f"{qw}.id: 重复的题目 ID {qid!r}（题目 ID 必须全局唯一）")
                else:
                    question_ids.add(qid)

    if question_count == 0 and not any(e.startswith("sections") for e in errors):
        errors.append("sections: 至少需要 1 道题")

    # scorecard：省略/为空 → 默认；显式提供 → 权重数字且和为 100
    sc = out.get("scorecard")
    if sc is None or sc == [] or sc == "":
        if track in DEFAULT_SCORECARDS:
            out["scorecard"] = [dict(d) for d in DEFAULT_SCORECARDS[track]]
        else:
            errors.append("scorecard: 缺省且 track 无效，无法套用默认评分卡")
    _validate_scorecard(errors, out.get("scorecard"), track)

    if errors:
        raise SchemaError(errors)
    return out


def validate_interview(data):
    """只校验不返回值；不合法抛 SchemaError。"""
    normalize_interview(data)
