#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提交前敏感信息扫描器。

用法:
    python3 tools/scan_sensitive.py            # 扫描当前仓库
    python3 tools/scan_sensitive.py --strict   # 命中即非零退出，可挂 pre-push

规则来源:
    1) 内置规则: 密钥 / 手机号 / 邮箱 / 身份证 / 银行卡 / 内网地址 / 私有路径
    2) 自定义黑名单: denylist.txt 一行一个词（项目名、客户名、公司名等）
"""
import argparse
import os
import re
import sys

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".idea", ".vscode"}
TEXT_EXT = {
    ".md", ".txt", ".py", ".js", ".ts", ".json", ".html", ".htm", ".css",
    ".yml", ".yaml", ".toml", ".ini", ".cfg", ".sh", ".svg", ".xml",
}

BUILTIN = [
    ("密钥-OpenAI风格", re.compile(r"sk-[A-Za-z0-9]{16,}")),
    ("密钥-Google", re.compile(r"AIza[0-9A-Za-z_-]{30,}")),
    ("密钥-GitHub", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("密钥-云厂商AK", re.compile(r"AKID[A-Za-z0-9]{10,}")),
    ("密钥-私钥块", re.compile(r"BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY")),
    ("赋值型密钥", re.compile(r"(?i)(api[_-]?key|secret|passwd|password|access[_-]?token)\s*[:=]\s*['\"][^'\"]{8,}['\"]")),
    ("手机号", re.compile(r"\b1[3-9]\d{9}\b")),
    ("邮箱", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("身份证", re.compile(r"\b\d{17}[\dXx]\b")),
    ("银行卡", re.compile(r"\b\d{16,19}\b")),
    ("内网IP", re.compile(r"\b(10\.\d{1,3}|192\.168|172\.(1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b")),
    ("私有路径", re.compile(r"(/home/[A-Za-z0-9_.-]+/|[A-Za-z]:\\\\?(Users|用户)\\\\?)")),
    ("内网域名", re.compile(r"(?i)\b(?!chrome\.)[\w-]+\.(internal|corp|intra|lan)\b")),
]


def load_denylist(root):
    path = os.path.join(root, "denylist.txt")
    words = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                w = line.strip()
                if w and not w.startswith("#"):
                    words.append(w)
    return words


def iter_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            ext = os.path.splitext(name)[1].lower()
            if ext in TEXT_EXT:
                yield os.path.join(dirpath, name)


def scan(root, denylist):
    hits = []
    for path in iter_files(root):
        rel = os.path.relpath(path, root)
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
        except OSError:
            continue
        for no, line in enumerate(lines, 1):
            for label, rx in BUILTIN:
                for m in rx.finditer(line):
                    hits.append((rel, no, label, m.group(0)[:60]))
            if "README.md" not in rel and "denylist.txt" not in rel:
                for w in denylist:
                    if w in line:
                        hits.append((rel, no, "黑名单:" + w, w))
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    args = ap.parse_args()

    denylist = load_denylist(args.root)
    hits = scan(args.root, denylist)

    print("扫描根目录:", args.root)
    print("自定义黑名单词:", len(denylist), "个", denylist if denylist else "")
    print("-" * 60)
    if not hits:
        print("结果: 0 命中（内置规则 + 黑名单）")
        return 0
    for rel, no, label, text in hits:
        print(f"[{label}] {rel}:{no}  ->  {text}")
    print("-" * 60)
    print(f"结果: 共 {len(hits)} 处命中，处理后再提交")
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
