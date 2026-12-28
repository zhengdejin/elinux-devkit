#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""export_audit.py —— 外发前本地风险线索扫描（fail-closed 的辅助清单）

定位：它只查找“已知模式”，不是脱敏器，也不是审批通过证明。无法读取/解析的文件、
未知二进制和加密文档必须进入人工核验，不能静默当作通过。

扫描：
  1. IPv4、邮箱（任意域名）、MAC、本地绝对路径
  2. HTML 里的 snippet/diff-code 类或 data:*;base64 内嵌
  3. 专利交底/权利要求词
  4. 私钥、常见密钥/令牌字面量
  5. Office Open XML（docx/xlsx/pptx）与文本型 PDF 的文本提取
  6. UTF-8/UTF-16/GB18030 文本解码；编码不可靠时提示
输出 SHA256 与 Markdown 清单（--manifest，默认仅使用文件名，避免把绝对路径再写进外发清单）。

退出码：0 未检出 HIGH/WARN 规则项（仍不是安全保证）；1 需人工核验；2 参数/读取错误。
"""
import argparse
import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from html import unescape

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".codegraph"}
TEXT_EXTS = {
    ".html", ".htm", ".md", ".txt", ".json", ".jsonl", ".yaml", ".yml", ".toml",
    ".ini", ".conf", ".cfg", ".properties", ".c", ".h", ".dts", ".dtsi", ".patch",
    ".diff", ".log", ".sh", ".bash", ".py", ".mjs", ".js", ".jsx", ".ts", ".tsx",
    ".css", ".csv", ".tsv", ".xml", ".svg", ".rst", ".adoc", ".tex",
}
OFFICE_ZIP_EXTS = {".docx", ".xlsx", ".pptx"}
PDF_EXTS = {".pdf"}

RE_IPV4 = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b")
RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
RE_WIN_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[/\\][^\s\"'<>|]+")
RE_UNIX_WORK_PATH = re.compile(r"(?<![A-Za-z0-9_.-])/(?:work|home|opt|root|mnt|srv|data)/[^\s\"'<>|]+")
RE_SNIPPET = re.compile(
    r"class\s*=\s*['\"](?:[^'\"]*\s)?(?:snippet|diff-code|diff-scroll)(?:\s[^'\"]*)?['\"]"
    r"|data:text/[^;]+;base64,",
    re.I,
)
RE_PATENT = re.compile(r"技术交底书|独立权利要求|从属权利要求|发明内容")
RE_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")
RE_SECRET = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bsk_(?:live|test)_[A-Za-z0-9_]{12,}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}\b"
)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_files(targets):
    files = []
    for t in targets:
        if not os.path.exists(t):
            raise FileNotFoundError(f"路径不存在: {t}")
        if os.path.isfile(t):
            files.append(os.path.abspath(t))
        else:
            for dirpath, dirnames, filenames in os.walk(t):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for fn in sorted(filenames):
                    files.append(os.path.abspath(os.path.join(dirpath, fn)))
    seen, uniq = set(), []
    for p in files:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def _decode_text(raw):
    """返回 (text, encoding, reliable)。不把乱码当成功扫描。"""
    if raw.startswith(b"\xef\xbb\xbf"):
        candidates = ["utf-8-sig"]
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates = ["utf-16"]
    else:
        candidates = ["utf-8", "gb18030"]
    for enc in candidates:
        try:
            return raw.decode(enc), enc, True
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8(replacement)", False


def _office_text(raw):
    """从 OOXML zip 提取可见文本；失败返回 None。不依赖第三方包。"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            parts = []
            for name in zf.namelist():
                low = name.lower()
                if not low.endswith(".xml"):
                    continue
                if not (low.startswith(("word/", "xl/", "ppt/")) or "/" not in low):
                    continue
                try:
                    data = zf.read(name).decode("utf-8", "replace")
                except (KeyError, RuntimeError):
                    continue
                data = re.sub(r"</(?:w:p|a:p|text:p|row|c)>", "\n", data)
                text = unescape(re.sub(r"<[^>]+>", " ", data))
                if text.strip():
                    parts.append(text)
            joined = "\n".join(parts)
            return joined if joined.strip() else None
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return None


def _pdf_text(raw):
    """优先 pypdf，其次 pdftotext；都不可用返回 None。"""
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(io.BytesIO(raw))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        return text if text.strip() else None
    except Exception:
        pass
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-", "-"], input=raw, capture_output=True, timeout=30)
        if proc.returncode == 0:
            text = proc.stdout.decode("utf-8", "replace")
            return text if text.strip() else None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def extract_text(path, raw):
    """返回 (text|None, encoding_label, scan_kind)。None 表示必须人工核验。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in OFFICE_ZIP_EXTS:
        text = _office_text(raw)
        return (text, "ooxml", "office") if text is not None else (None, "", "office")
    if ext in PDF_EXTS:
        text = _pdf_text(raw)
        return (text, "pdf", "pdf") if text is not None else (None, "", "pdf")
    if ext in TEXT_EXTS:
        text, enc, reliable = _decode_text(raw)
        return (text if reliable else None), enc, "text"
    # 未知扩展名：仅当它看起来是可靠文本才扫描；否则标未扫描而不是通过。
    if b"\x00" not in raw[:8192]:
        try:
            text = raw.decode("utf-8")
            return text, "utf-8", "unknown-text"
        except UnicodeDecodeError:
            pass
    return None, "", "binary"


def _is_safe_ip(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified or ip.is_multicast or value == "255.255.255.255"


def _add(findings, level, rule, detail):
    findings.append({"level": level, "rule": rule, "detail": detail})


def audit_file(path):
    ext = os.path.splitext(path)[1].lower()
    size = os.path.getsize(path)
    digest = sha256_file(path)
    findings = []
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        return {"path": path, "size": size, "sha256": digest, "findings": [
            {"level": "WARN", "rule": "read_error", "detail": str(e)}], "binary": False, "scanned": False}

    text, encoding, kind = extract_text(path, raw)
    if text is None:
        _add(findings, "WARN", "unscanned_content",
             f"无法可靠提取/解码该 {ext or '无扩展名'} 文件（{kind}）；必须人工打开核验，不能视为通过")
        return {"path": path, "size": size, "sha256": digest, "findings": findings,
                "binary": kind in ("binary", "office", "pdf"), "scanned": False}

    ips = sorted({ip for ip in RE_IPV4.findall(text) if not _is_safe_ip(ip)})
    if ips:
        _add(findings, "WARN", "ip_address", f"发现 {len(ips)} 个非回环 IPv4（示例: {', '.join(ips[:3])}）")
    emails = sorted(set(RE_EMAIL.findall(text)))
    if emails:
        _add(findings, "WARN", "email_address", f"发现 {len(emails)} 个邮箱地址（示例: {', '.join(emails[:3])}）")
    macs = sorted(set(RE_MAC.findall(text)))
    if macs:
        _add(findings, "WARN", "mac_address", f"发现 {len(macs)} 个 MAC 地址（示例: {', '.join(macs[:2])}）")
    paths = sorted(set(RE_WIN_PATH.findall(text) + RE_UNIX_WORK_PATH.findall(text)))
    if paths:
        _add(findings, "WARN", "local_path", f"发现 {len(paths)} 处本地/服务器绝对路径（示例: {paths[0][:80]}）")
    if RE_SNIPPET.search(text):
        _add(findings, "WARN", "embedded_source", "包含代码块/base64 内嵌线索；外发前必须人工核验其中是否含源码或隐私")
    if RE_PATENT.search(text):
        _add(findings, "HIGH", "patent_content", "疑似包含专利交底/权利要求内容，受 confidentiality.patent_mode 约束")
    if RE_SECRET.search(text):
        _add(findings, "WARN", "secret_material", "疑似包含私钥或令牌字面量，外发前必须移除并轮换")
    if ext in (".c", ".h") and "AI-GENERATED" not in text:
        _add(findings, "INFO", "missing_ai_tag", "C/H 文件未检测到 AI-GENERATED 标识（如适用请按团队约定补齐）")

    return {"path": path, "size": size, "sha256": digest, "findings": findings,
            "binary": False, "scanned": True, "scan_kind": kind, "encoding": encoding}


def render_manifest_md(report):
    lines = [
        "# 外发风险线索清单（export_audit）",
        "",
        "> 本清单是已知模式的辅助扫描，不是脱敏工具，也不构成“无敏感信息”的保证。任何 HIGH/WARN 或未扫描项都需人工核验。",
        "",
        f"- **扫描文件数**：{report['total_files']}",
        f"- **高危项（HIGH）**：{report['summary']['HIGH']}",
        f"- **告警项（WARN）**：{report['summary']['WARN']}",
        f"- **提示项（INFO）**：{report['summary']['INFO']}",
        f"- **人工核验**：{'必须逐项核验/脱敏，未完成前不得外发' if report['needs_review'] else '未检出已知规则项，仍须人工复核全文'}",
        "",
        "## 1. 文件指纹（文件名不泄露绝对路径）",
        "",
        "| 文件 | 大小 (Bytes) | SHA256 | 风险计数 (H/W/I) | 已解析 |",
        "|---|---:|---|---|---|",
    ]
    for item in report["files"]:
        h = sum(1 for f in item["findings"] if f["level"] == "HIGH")
        w = sum(1 for f in item["findings"] if f["level"] == "WARN")
        i = sum(1 for f in item["findings"] if f["level"] == "INFO")
        name = os.path.basename(item["path"]).replace("|", "\\|").replace("`", "'")
        lines.append(f"| `{name}` | {item['size']} | `{item['sha256']}` | {h} / {w} / {i} | {'是' if item.get('scanned') else '否'} |")

    lines.extend(["", "## 2. 风险线索与人工核验项", ""])
    any_finding = False
    for item in report["files"]:
        if not item["findings"]:
            continue
        any_finding = True
        lines.append(f"### `{os.path.basename(item['path'])}`")
        for f in item["findings"]:
            lines.append(f"- **[{f['level']}]** `{f['rule']}`：{f['detail']}")
        lines.append("")
    if not any_finding:
        lines.append("未检出已知规则项。人工仍须复核上下文、图片/截图、隐写和未覆盖格式。")
    return "\n".join(lines) + "\n"


def run_audit(targets):
    files = collect_files(targets)
    results = [audit_file(p) for p in files]
    summary = {"HIGH": 0, "WARN": 0, "INFO": 0}
    for item in results:
        for f in item["findings"]:
            summary[f["level"]] = summary.get(f["level"], 0) + 1
    needs_review = (summary["HIGH"] + summary["WARN"]) > 0
    return {"ok": not needs_review, "needs_review": needs_review, "total_files": len(results),
            "summary": summary, "files": results, "method": "pattern-audit-not-proof"}


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="外发前已知风险线索扫描（非通过证明）")
    ap.add_argument("targets", nargs="+", help="待检查的文件或目录")
    ap.add_argument("--manifest", help="输出 Markdown 人工核验清单路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    try:
        report = run_audit(args.targets)
        if args.manifest:
            os.makedirs(os.path.dirname(os.path.abspath(args.manifest)), exist_ok=True)
            with open(args.manifest, "w", encoding="utf-8", newline="\n") as f:
                f.write(render_manifest_md(report))
    except (OSError, ValueError) as e:
        print(f"[export_audit] 错误: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        s = report["summary"]
        state = "需人工核验（未完成前不得外发）" if report["needs_review"] else "未检出已知规则项（仍需人工复核，非通过证明）"
        print(f"[export_audit] 文件={report['total_files']} HIGH={s['HIGH']} WARN={s['WARN']} INFO={s['INFO']} -> {state}")
        for item in report["files"]:
            for f in item["findings"]:
                if f["level"] in ("HIGH", "WARN"):
                    print(f"  [{f['level']}] {os.path.basename(item['path'])} ({f['rule']}): {f['detail']}")
    return 1 if report["needs_review"] else 0


if __name__ == "__main__":
    sys.exit(main())
