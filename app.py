#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PRD 工作台服务端 —— 用例生成 + 泳道图，单文件标准库实现。

设计约束：
1. 零第三方依赖，仅用 Python 标准库，避免在云主机留下脆弱环境。
2. 用例规范集中在下方 SPEC 常量，页面展示与提示词共用同一份，不另立口径。
3. 删除线是硬约束：docx 精确解析 <w:strike>/<w:dstrike>，粘贴走前端标记，
   PDF/纯文本无法判定，一律标注"未验证删除线"。
4. key 只在服务端，绝不下发前端。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from xml.etree import ElementTree as ET

import swimlane as swimlane_mod

BASE = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv(path: str) -> None:
    """极简 .env 解析：KEY=VALUE，支持 # 注释与引号，不覆盖已有环境变量。"""
    if not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except OSError:
        pass


_load_dotenv(os.path.join(BASE, ".env"))

DATA = os.path.join(BASE, "data")
OUT_DIR = os.path.join(DATA, "out")
LOG_DB = os.path.join(DATA, "usage.db")
SECRET_FILE = os.path.join(DATA, "secret.key")
BRIDGE_TOKEN_FILE = os.path.join(DATA, "bridge_token.txt")
BOARD_DIR = os.path.join(DATA, "boards")
STATIC_DIR = os.path.join(BASE, "static")

for _d in (DATA, OUT_DIR, BOARD_DIR):
    os.makedirs(_d, exist_ok=True)

BIND = os.environ.get("CG_BIND", "127.0.0.1")
PORT = int(os.environ.get("CG_PORT", "3000"))
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")
# 推理档位 fixed=max（用户 2026-11-30 指定）。可用 low/high/max，默认 high。
REASONING_EFFORT = os.environ.get("LLM_REASONING_EFFORT", "max")
VISION_MODEL = os.environ.get("LLM_VISION_MODEL", "")   # 留空则不读图
USERNAME = os.environ.get("CG_USER", "admin")
PASSWORD_HASH = os.environ.get("CG_PASSWORD_HASH", "")
MAX_INPUT_CHARS = 60000
SESSION_TTL = 12 * 3600
MAX_UPLOAD = 20 * 1024 * 1024

# 演示账号：独立口令 + 独立配额，和主账号完全隔离。
# 未配置 CG_DEMO_PASSWORD_HASH 时演示登录直接不可用，不会退化成"无密码"。
DEMO_USER = os.environ.get("CG_DEMO_USER", "demo")
DEMO_PASSWORD_HASH = os.environ.get("CG_DEMO_PASSWORD_HASH", "")
DEMO_DAILY_RUNS = int(os.environ.get("CG_DEMO_DAILY_RUNS", "3"))
DEMO_MAX_CHARS = int(os.environ.get("CG_DEMO_MAX_CHARS", "8000"))

# ---------------------------------------------------------------- 用例规范
# 唯一真相源：手册第 3 节 + 第 4 节删除线规则。页面展示与提示词共用此份。
SPEC = [
    ("输出格式", "旧版 XMind。业务模块 → 子模块 → 单条用例，三层结构。"),
    ("编号", "不写 TC 编号，任何层级都不出现编号。"),
    ("删除线", "被删除线（横线划掉）的内容是已废弃需求，一律不得生成用例，也不得作为前置条件或预期结果。"),
    ("范围", "只做功能测试用例，不自行扩展性能、安全、兼容性等非功能大类。"),
    ("接口", "不为第三方接口擅自增加用例，除非原文明确要求。"),
    ("颗粒度", "业务模块 → 子模块 → 单条单一断言。一条用例只验一个点。"),
]

SPEC_TEXT = "\n".join(f"{i}. {k}：{v}" for i, (k, v) in enumerate(SPEC, 1))

SYSTEM_PROMPT = f"""你是资深软件测试工程师，只做功能测试用例设计。严格遵守以下铁律，任何情况都不例外：

{SPEC_TEXT}

关于删除线（最高优先级）：输入文本中被 [DEL]...[/DEL] 包裹的片段，是 PRD 里被横线划掉的废弃内容。
它们绝对不得生成用例，也不得出现在前置条件、操作步骤、预期结果里。若整个子模块都被标记为 [DEL]，则整个子模块不产出。

输出必须是严格 JSON，不要 Markdown 代码块，不要任何解释文字：
{{
  "title": "文档标题（取自原文，没有则用主题概括）",
  "issues": [
    {{
      "where": "章节号 / 流程节点 / 字段名",
      "a": "原文说法 A（不超过 40 字，可摘原文）",
      "b": "原文说法 B（不超过 40 字，可摘原文）",
      "impact": "会让哪些用例产生分歧（不超过 50 字）",
      "suggest": "需要产品确认什么（不超过 50 字）"
    }}
  ],
  "modules": [
    {{
      "name": "业务模块名",
      "children": [
        {{
          "name": "子模块名",
          "cases": [
            {{
              "title": "用例标题：一句话说明测什么场景，不写预期、不加编号、不写优先级",
              "pre": "前置条件，没有就写『无』",
              "steps": "操作步骤，写成 1)… 2)…",
              "expect": "预期结果，只允许一条断言",
              "priority": "P0 或 P1 或 P2"
            }}
          ]
        }}
      ]
    }}
  ]
}}

优先级判定口径（一条只能取一档，必须判）：
- P0 = 主流程。正常路径、正向操作、核心链路上能走通的验证。
- P1 = 边界。数量上限/下限、长度边界、时间临界、临界值、恰好取到极值。
- P2 = 异常。失败、报错、校验拦截、链接失效、超时、无权限、非法输入。
同一条既像边界又像异常时，按『这件事主要因为什么没走通』取一档。

要求：
- 每个子模块 2 到 8 条用例，覆盖主流程、边界、异常三类，不多不少。
- 每条的 title / pre / steps / expect / priority 五个字段都必须有内容，不许留空字符串。
- title 只写场景名，不要重复预期结果；预期只写在 expect 里。
- expect 必须是单一断言，出现"并且""同时"就拆成两条用例。
- 不要臆造 PRD 里没有的字段、按钮、接口。
- 遇到 PRD 前后矛盾、同一事有两种说法、或与基本业务逻辑不符（先付款后审批、状态无法到达、必填项没有来源、"新增"却要求填历史单号）时：**禁止自行取舍，也禁止挑一种沉默生成**。两种原文都写进 issues，用例按更保守的一种生成，不额外编造前提。
- issues 只记原文自身的矛盾与硬缺口，不写"建议加个功能"这类产品意见；没有就返回空数组。
- issues 不影响 JSON 结构合法性，有矛盾也要正常输出 modules。
- 如果原文几乎没有可测内容，返回 modules 为空数组，并在 issues 里写明原因。"""

# ---------------------------------------------------------------- 工具

def now_ts() -> float:
    return time.time()


def _age_seconds(ts, file_path: str) -> float:
    """产物已经存在多久（秒）。文件在就按文件修改时间算，文件没了退回按记录时间算。"""
    if file_path and os.path.exists(file_path):
        try:
            return time.time() - os.path.getmtime(file_path)
        except Exception:
            pass
    try:
        dt = datetime.fromisoformat(str(ts))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds()
    except Exception:
        return 0.0


def load_secret() -> bytes:
    if os.path.exists(SECRET_FILE):
        with open(SECRET_FILE, "rb") as f:
            return f.read()
    s = secrets.token_bytes(48)
    with open(SECRET_FILE, "wb") as f:
        f.write(s)
    os.chmod(SECRET_FILE, 0o600)
    return s


SECRET = load_secret()


def pbkdf2_make(password: str, iters: int = 220000) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iters)
    return f"pbkdf2${iters}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def pbkdf2_check(password: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, hash_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), base64.b64decode(salt_b64), int(iters)
        )
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except Exception:
        return False


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user: str, role: str = "full") -> str:
    payload = b64u(json.dumps({"u": user, "r": role, "exp": now_ts() + SESSION_TTL}).encode())
    sig = b64u(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_token(token: str | None) -> dict | None:
    """返回 {"u": 用户名, "r": 角色}。旧 token 无 r 字段，按 full 处理。"""
    if not token or "." not in token:
        return None
    payload, sig = token.rsplit(".", 1)
    want = b64u(hmac.new(SECRET, payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, want):
        return None
    try:
        data = json.loads(b64u_dec(payload))
    except Exception:
        return None
    if data.get("exp", 0) < now_ts():
        return None
    return {"u": data.get("u"), "r": data.get("r", "full")}


def bridge_token() -> str:
    """浏览器插件用的桥接令牌。优先环境变量，其次本地文件，都没有就生成一个。"""
    env = (os.environ.get("CG_BRIDGE_TOKEN") or "").strip()
    if env:
        return env
    try:
        with open(BRIDGE_TOKEN_FILE, "r", encoding="utf-8") as f:
            saved = f.read().strip()
        if saved:
            return saved
    except FileNotFoundError:
        pass
    token = secrets.token_urlsafe(24)
    with open(BRIDGE_TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    try:
        os.chmod(BRIDGE_TOKEN_FILE, 0o600)
    except OSError:
        pass
    print(f"[init] 已生成插件桥接令牌，写到 {BRIDGE_TOKEN_FILE}", flush=True)
    return token


def init_db() -> None:
    con = sqlite3.connect(LOG_DB)
    con.execute(
        """CREATE TABLE IF NOT EXISTS runs(
            id TEXT PRIMARY KEY,
            ts TEXT, ip TEXT, user TEXT,
            source TEXT, del_verified INTEGER, del_count INTEGER,
            title TEXT, modules INTEGER, cases INTEGER,
            status TEXT, note TEXT, elapsed REAL, prompt_chars INTEGER,
            kind TEXT DEFAULT 'case'
        )"""
    )
    # 老库补列：kind 区分「用例生成」与「泳道图」
    cols = [r[1] for r in con.execute("PRAGMA table_info(runs)").fetchall()]
    if "kind" not in cols:
        con.execute("ALTER TABLE runs ADD COLUMN kind TEXT DEFAULT 'case'")
    con.commit()
    con.close()


def demo_runs_24h(user: str) -> int:
    """演示账号最近 24 小时已生成次数（按 runs 表统计，重启不丢）。"""
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=86400)).isoformat()
        con = sqlite3.connect(LOG_DB)
        n = con.execute(
            "SELECT COUNT(*) FROM runs WHERE user=? AND ts>=?", (user, cutoff)
        ).fetchone()[0]
        con.close()
        return int(n)
    except Exception:
        return 0


def log_run(**kw) -> None:
    kw.setdefault("kind", "case")
    try:
        con = sqlite3.connect(LOG_DB)
        con.execute(
            "INSERT INTO runs(id,ts,ip,user,source,del_verified,del_count,title,modules,cases,status,note,elapsed,prompt_chars,kind)"
            " VALUES(:id,:ts,:ip,:user,:source,:del_verified,:del_count,:title,:modules,:cases,:status,:note,:elapsed,:prompt_chars,:kind)",
            kw,
        )
        con.commit()
        con.close()
    except Exception as e:  # 日志失败不能影响主流程
        print("[warn] log_run failed:", e, flush=True)


# ---------------------------------------------------------------- docx 解析
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _is_struck(rpr) -> bool:
    if rpr is None:
        return False
    for tag in ("strike", "dstrike"):
        el = rpr.find(W + tag)
        if el is not None:
            val = el.get(W + "val", "true")
            if val not in ("false", "0", "off"):
                return True
    return False


def parse_docx(raw: bytes) -> tuple[str, int]:
    """返回 (带 [DEL] 标记的文本, 删除线段落数)。"""
    zf = zipfile.ZipFile(io.BytesIO(raw))
    name = "word/document.xml"
    if name not in zf.namelist():
        raise ValueError("不是有效的 docx：缺少 word/document.xml")
    root = ET.fromstring(zf.read(name))

    body = root.find(W + "body")
    if body is None:
        return "", 0

    lines: list[str] = []
    del_blocks = 0

    def render_para(p) -> str:
        out = []
        run_any = False
        for r in p.iter(W + "r"):
            rpr = r.find(W + "rPr")
            struck = _is_struck(rpr)
            txt = "".join(t.text or "" for t in r.iter(W + "t"))
            txt += "".join(t.text or "" for t in r.iter(W + "delText"))
            if not txt:
                continue
            run_any = True
            out.append(f"[DEL]{txt}[/DEL]" if struck else txt)
        if not run_any:
            return ""
        return "".join(out).strip()

    def walk(node) -> None:
        nonlocal del_blocks
        for child in list(node):
            tag = child.tag
            if tag == W + "p":
                txt = render_para(child)
                if txt:
                    lines.append(txt)
                    if "[DEL]" in txt:
                        del_blocks += 1
            elif tag == W + "tbl":
                for row in child.findall(W + "tr"):
                    cells = []
                    for cell in row.findall(W + "tc"):
                        sub = []
                        for p in cell.iter(W + "p"):
                            t = render_para(p)
                            if t:
                                sub.append(t)
                        cells.append(" / ".join(sub))
                    row_txt = " | ".join(c for c in cells if c)
                    if row_txt.strip():
                        lines.append(row_txt)
                        if "[DEL]" in row_txt:
                            del_blocks += 1
            elif tag == W + "sdt":
                content = child.find(W + "sdtContent")
                if content is not None:
                    walk(content)

    walk(body)
    text = "\n".join(lines)
    # 相邻 [DEL] 合并，避免碎片化影响模型判断
    text = re.sub(r"\[/DEL\]\s*\[DEL\]", "", text)
    return text, del_blocks


def parse_pdf(raw: bytes) -> str:
    """尽力而为：PDF 无法判断删除线，只抽取文字。"""
    try:
        import pypdf  # 可选依赖，没装就降级
    except Exception:
        return ""
    try:
        reader = pypdf.PdfReader(io.BytesIO(raw))
        chunks = []
        for page in reader.pages[:60]:
            chunks.append(page.extract_text() or "")
        return "\n".join(chunks).strip()
    except Exception:
        return ""


# ---------------------------------------------------------------- XMind 生成
NS_CONTENT = "urn:xmind:xmap:xmlns:content:2.0"
NS_META = "urn:xmind:xmap:xmlns:meta:2.0"
NS_STYLE = "urn:xmind:xmap:xmlns:style:2.0"
NS_MANIFEST = "urn:xmind:xmap:xmlns:manifest:1.0"


def _topic(parent_children, title: str, note: str = "", depth: int = 0):
    t = ET.SubElement(parent_children, "topic")
    t.set("id", uuid.uuid4().hex[:26])
    ET.SubElement(t, "title").text = title
    if note:
        notes = ET.SubElement(t, "notes")
        ET.SubElement(notes, "plain").text = note
    return t


PRIO_EXC = re.compile(
    r"(失败|报错|错误|超时|无权限|未授权|不通过|未通过|拦截|失效|无效|异常|拒绝|锁定|禁止|非法"
    r"|不可用|不允许|不能|未被?(加入|保存|显示|生效|成功|通过|提交|刷新)|不在)"
)
PRIO_EDGE = re.compile(
    r"(边界|上限|下限|最多|最少|临界|恰好|临近|极限|超过|未满|以内|满\s*\d+"
    r"|第\s*\d+\s*个"
    r"|\d+\s*(个|条|次|天|位|字|小时|分钟|秒|MB|KB|%))"
)


def norm_priority(raw, *texts) -> str:
    """统一成 P0/P1/P2。模型自己写歪了就按『主流程 P0、边界 P1、异常 P2』兜底推断。"""
    m = re.search(r"P\s*([012])", str(raw or "").upper())
    if m:
        return "P" + m.group(1)
    blob = " ".join(str(t) for t in texts if t)
    if PRIO_EXC.search(blob):
        return "P2"
    if PRIO_EDGE.search(blob):
        return "P1"
    return "P0"


def build_xmind_modern(tree: dict) -> bytes:
    """新版 XMind（Zen / 2020+）格式：zip 内是 content.json + metadata.json + manifest.json。

    新版由 App 自己算布局，不会走旧版兼容转换，行距和节点尺寸正常。
    """
    sheet_id = uuid.uuid4().hex[:26]

    def topic(title: str) -> dict:
        return {"id": uuid.uuid4().hex[:26], "class": "topic", "title": title}

    doc_title = (tree.get("title") or "测试用例").strip()[:120]
    root = topic(doc_title)
    root["structureClass"] = "org.xmind.ui.map.unbalanced"

    modules = tree.get("modules") or []
    mod_nodes = []
    for mod in modules:
        m_node = topic(str(mod.get("name", "")).strip() or "未命名模块")
        sub_nodes = []
        for sub in (mod.get("children") or []):
            s_node = topic(str(sub.get("name", "")).strip() or "未命名子模块")
            case_nodes = []
            for case in (sub.get("cases") or []):
                if isinstance(case, str):
                    case = {"title": case}
                title = str(case.get("title", "")).strip()
                exp = str(case.get("expect", "")).strip()
                if not title and exp:
                    title = exp
                if not title:
                    continue
                prio = norm_priority(case.get("priority"), title, exp)
                c_node = topic(f"{title}【{prio}】")
                # 一条线：用例 → 【前置条件】 → 【步骤】 → 【预期结果】
                prev = c_node
                for label, key in (("【前置条件】", "pre"), ("【步骤】", "steps"), ("【预期结果】", "expect")):
                    val = str(case.get(key, "") or "").strip()
                    if not val:
                        continue
                    t = topic(label + val)
                    prev["children"] = {"attached": [t]}
                    prev = t
                case_nodes.append(c_node)
            if case_nodes:
                s_node["children"] = {"attached": case_nodes}
            sub_nodes.append(s_node)
        if sub_nodes:
            m_node["children"] = {"attached": sub_nodes}
        mod_nodes.append(m_node)

    if mod_nodes:
        root["children"] = {"attached": mod_nodes}

    content = [{
        "id": sheet_id,
        "class": "sheet",
        "title": "Sheet 1",
        "rootTopic": root,
        "topicPositioning": "fixed",
    }]
    metadata = {
        "creator": {"name": "Xmind", "version": "11.0.0"},
        "activeSheetId": sheet_id,
        "dataStructureVersion": "2",
        "layoutEngineVersion": "3",
    }
    manifest = {"file-entries": {"content.json": {}, "metadata.json": {}}}

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("content.json", json.dumps(content, ensure_ascii=False))
        z.writestr("metadata.json", json.dumps(metadata, ensure_ascii=False))
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
    return buf.getvalue()


def build_xmind(tree: dict) -> bytes:
    """生成旧版 XMind（zip 包），三层：模块 → 子模块 → 用例。"""
    ET.register_namespace("", NS_CONTENT)
    root = ET.Element(f"{{{NS_CONTENT}}}xmap-content")
    root.set("version", "2.0")
    root.set("timestamp", str(int(now_ts() * 1000)))

    sheet = ET.SubElement(root, "sheet")
    sheet.set("id", uuid.uuid4().hex[:26])
    ET.SubElement(sheet, "title").text = "Sheet 1"

    doc_title = (tree.get("title") or "测试用例").strip()[:120]
    root_topic = ET.SubElement(sheet, "topic")
    root_topic.set("id", uuid.uuid4().hex[:26])
    root_topic.set("structure-class", "org.xmind.ui.map.unbalanced")
    ET.SubElement(root_topic, "title").text = doc_title

    modules = tree.get("modules") or []
    if modules:
        lvl1 = ET.SubElement(root_topic, "children")
        topics1 = ET.SubElement(lvl1, "topics")
        topics1.set("type", "attached")
        for mod in modules:
            m_node = _topic(topics1, str(mod.get("name", "")).strip() or "未命名模块")
            children = mod.get("children") or []
            if not children:
                continue
            lvl2 = ET.SubElement(m_node, "children")
            topics2 = ET.SubElement(lvl2, "topics")
            topics2.set("type", "attached")
            for sub in children:
                s_node = _topic(topics2, str(sub.get("name", "")).strip() or "未命名子模块")
                cases = sub.get("cases") or []
                if not cases:
                    continue
                lvl3 = ET.SubElement(s_node, "children")
                topics3 = ET.SubElement(lvl3, "topics")
                topics3.set("type", "attached")
                for case in cases:
                    if isinstance(case, str):
                        case = {"title": case}
                    title = str(case.get("title", "")).strip()
                    pre = str(case.get("pre", "")).strip()
                    steps = str(case.get("steps", "")).strip()
                    exp = str(case.get("expect", "")).strip()
                    if not title and exp:
                        title = exp
                    if not title:
                        continue
                    # 前置条件/步骤/预期结果各自成一个子节点，不写备注
                    prio = norm_priority(case.get("priority"), title, exp)
                    case_node = _topic(topics3, f"{title}【{prio}】")
                    fields = [
                        ("【前置条件】", pre),
                        ("【步骤】", steps),
                        ("【预期结果】", exp),
                    ]
                    fields = [(k, v) for k, v in fields if v]
                    if fields:
                        # 一条线：用例 → 【前置条件】 → 【步骤】 → 【预期结果】
                        # 每段挂在上一段下面，XMind 里横向排成一条链，不是三条并列挤在一起
                        parent = case_node
                        for label, val in fields:
                            lvl = ET.SubElement(parent, "children")
                            tps = ET.SubElement(lvl, "topics")
                            tps.set("type", "attached")
                            parent = _topic(tps, label + val)

    content_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>'
        f'<xmap-styles xmlns="{NS_STYLE}" version="2.0"/>'
    )
    meta = (
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>'
        f'<meta xmlns="{NS_META}" version="2.0"/>'
    )
    manifest = (
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>'
        f'<manifest xmlns="{NS_MANIFEST}">'
        '<file-entry full-path="content.xml" media-type="text/xml"/>'
        '<file-entry full-path="META-INF/" media-type=""/>'
        '<file-entry full-path="META-INF/manifest.xml" media-type="text/xml"/>'
        '<file-entry full-path="meta.xml" media-type="text/xml"/>'
        '<file-entry full-path="styles.xml" media-type="text/xml"/>'
        "</manifest>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("content.xml", content_xml)
        z.writestr("styles.xml", styles.encode())
        z.writestr("meta.xml", meta.encode())
        z.writestr("META-INF/manifest.xml", manifest.encode())
    return buf.getvalue()


# ---------------------------------------------------------------- LLM 调用

def chat_endpoint(base: str) -> str:
    """把用户填的 base_url 归一成 chat/completions 地址。

    允许三种写法：https://host、https://host/、https://host/v1，结果都是 host/v1/chat/completions。
    """
    b = (base or "").rstrip("/")
    if b.endswith("/chat/completions"):
        return b
    if re.search(r"/v\d+$", b):          # 已经写到版本号，如 /v1、/v4
        return b + "/chat/completions"
    return b + "/v1/chat/completions"


def call_llm(user_content: str, system_prompt: str | None = None,
             max_tokens: int = 16000, images: list | None = None) -> dict:
    if not LLM_API_KEY:
        raise RuntimeError("服务端未配置 LLM_API_KEY")

    use_vision = bool(images) and bool(VISION_MODEL)
    if use_vision:
        parts = [{"type": "text", "text": user_content[:MAX_INPUT_CHARS]}]
        for data_url in images[:8]:
            parts.append({"type": "image_url", "image_url": {"url": data_url}})
        user_msg = parts
    else:
        user_msg = user_content[:MAX_INPUT_CHARS]

    payload = {
        "model": VISION_MODEL if use_vision else LLM_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt or SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.2,
        # max 档推理会吃掉一部分输出预算，上限放到 16000 防止长 PRD 被截断
        "max_tokens": max_tokens,
        "reasoning_effort": REASONING_EFFORT,
        "response_format": {"type": "json_object"},
    }
    ctx = ssl.create_default_context()
    endpoint = chat_endpoint(LLM_BASE_URL)
    last_err = None
    for attempt in range(2):
        if attempt == 1:
            # 非 OpenAI 官方实现常拒绝这两个字段，降级重试一次
            payload.pop("reasoning_effort", None)
            payload.pop("response_format", None)
        try:
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + LLM_API_KEY,
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=180, context=ctx) as resp:
                body = json.loads(resp.read().decode())
            msg = body["choices"][0]["message"]
            content = (msg.get("content") or "").strip()
            if not content:
                # 推理型模型在 token 不够时会把内容全放在 reasoning_content
                content = (msg.get("reasoning_content") or "").strip()
            if not content:
                raise ValueError("模型返回为空，可能触发了输出长度上限")
            return extract_json(content), body.get("usage", {})
        except Exception as e:
            last_err = e
            if attempt == 0:
                print(f"[warn] LLM 第 1 次失败({type(e).__name__}: {e})，重试一次", flush=True)
                time.sleep(1.5)
    raise last_err if last_err else RuntimeError("模型调用失败")


def extract_json(text: str) -> dict:
    """从模型输出里抠出 JSON 对象。

    模型常见两种毛病：包一层 ```json 代码块，或者 JSON 后面又追加一段解释。
    后者用 rfind('}') 截断会连带尾巴一起解析失败，所以用 raw_decode 只吃第一个完整对象。
    """
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    dec = json.JSONDecoder()
    tried = 0
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        tried += 1
        if tried > 40:  # 防止病态输入里到处是大括号
            break
        try:
            obj, _ = dec.raw_decode(text[i:])
            if isinstance(obj, dict) and obj:
                return obj
        except Exception:
            continue
    raise ValueError("模型未返回合法 JSON")


# ---------------------------------------------------------------- 任务队列
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
MAX_JOBS = 200
RETENTION_SECONDS = 12 * 3600      # 产物保留 12 小时
CLEANUP_INTERVAL = 600             # 每 10 分钟扫一次


def _cap_jobs() -> None:
    """内存任务表的硬上限，防止短时间高频调用把内存撑爆。"""
    if len(JOBS) <= MAX_JOBS:
        return
    done = [(jid, j.get("started", 0)) for jid, j in JOBS.items()
            if j.get("status") in ("done", "error")]
    done.sort(key=lambda x: x[1])
    for jid, _ in done[: max(0, len(JOBS) - MAX_JOBS)]:
        job = JOBS.pop(jid, None)
        if job and job.get("file") and os.path.exists(job["file"]):
            try:
                os.remove(job["file"])
            except OSError:
                pass


def _cleanup_once() -> int:
    """删掉超过保留期的产物文件和内存任务记录，返回删除的文件数。"""
    cutoff = now_ts() - RETENTION_SECONDS
    removed = 0
    try:
        for fn in os.listdir(OUT_DIR):
            if not (fn.endswith(".xmind") or fn.endswith(".html")):
                continue
            fp = os.path.join(OUT_DIR, fn)
            try:
                if os.path.getmtime(fp) < cutoff:
                    os.remove(fp)
                    removed += 1
            except OSError:
                pass
    except OSError:
        pass
    with JOBS_LOCK:
        dead = [
            jid for jid, j in JOBS.items()
            if j.get("status") in ("done", "error") and j.get("started", 0) < cutoff
        ]
        for jid in dead:
            JOBS.pop(jid, None)
    if removed:
        print(f"[cleanup] 删除过期产物 {removed} 个（保留 {RETENTION_SECONDS//3600} 小时）", flush=True)
    return removed


def _cleanup_loop() -> None:
    while True:
        time.sleep(CLEANUP_INTERVAL)
        try:
            _cleanup_once()
        except Exception as e:  # 清理失败不能把服务带崩
            print("[warn] cleanup failed:", e, flush=True)


def boards_as_data_urls(paths: list) -> list:
    out = []
    for fp in paths[:8]:
        try:
            with open(fp, "rb") as f:
                out.append("data:image/png;base64," + base64.b64encode(f.read()).decode())
        except OSError:
            continue
    return out


def _run_job(job_id: str, text: str, source: str, del_verified: bool,
             del_count: int, ip: str, user: str, kind: str = "case") -> None:
    t0 = now_ts()
    stats = {"modules": 0, "cases": 0}
    title = ""
    issues = []
    try:
        if not text.strip():
            raise ValueError("没有解析到任何正文内容")
        if len(text) > MAX_INPUT_CHARS:
            text = text[:MAX_INPUT_CHARS]

        if kind == "swimlane":
            # ---- 泳道图：PRD → 结构化流程 → 自包含 HTML
            with JOBS_LOCK:
                board_files = list((JOBS.get(job_id) or {}).get("boards") or [])
            imgs = []
            if VISION_MODEL and board_files:
                imgs = boards_as_data_urls([os.path.join(BOARD_DIR, b) for b in board_files])
            flow, usage = call_llm(text, system_prompt=swimlane_mod.SWIM_SYSTEM_PROMPT,
                                   max_tokens=12000, images=imgs)
            flow = swimlane_mod.normalize(flow)
            # 出图前自检：几何/完整性异常进 warns，不静默出一张有问题的图
            try:
                extra = swimlane_mod.self_check(flow)
                if extra:
                    flow["warns"] = list(flow.get("warns") or []) + extra
            except Exception as e:
                print("[warn] 泳道图自检异常:", e, flush=True)
            path = os.path.join(OUT_DIR, f"{job_id}.html")
            with open(path, "wb") as f:
                f.write(swimlane_mod.build_html(flow))
            st = swimlane_mod.stats(flow)
            stats = {"modules": st["lanes"], "cases": st["nodes"]}
            title = flow.get("title") or "业务流程泳道图"
            detail = flow
        else:
            # ---- 用例：PRD → XMind（新旧两版）
            tree, usage = call_llm(text)
            modules = tree.get("modules") or []
            n_cases = 0
            for m in modules:
                for s in (m.get("children") or []):
                    n_cases += len(s.get("cases") or [])
            stats = {"modules": len(modules), "cases": n_cases}

            # 矛盾与硬缺口清单：单独落一份 md，方便直接甩给产品确认
            issues = [i for i in (tree.get("issues") or []) if isinstance(i, dict)]
            if issues:
                lines = [f"# {tree.get('title') or 'PRD'} · 待确认事项", ""]
                for i, it in enumerate(issues, 1):
                    lines.append(f"{i}. **{str(it.get('where') or '未标注位置')}**")
                    lines.append(f"   - 说法 A：{it.get('a') or '—'}")
                    lines.append(f"   - 说法 B：{it.get('b') or '—'}")
                    lines.append(f"   - 影响：{it.get('impact') or '—'}")
                    lines.append(f"   - 需确认：{it.get('suggest') or '—'}")
                    lines.append("")
                with open(os.path.join(OUT_DIR, f"{job_id}-issues.md"), "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
            stats["issues"] = len(issues)

            xm = build_xmind_modern(tree)
            path = os.path.join(OUT_DIR, f"{job_id}.xmind")
            with open(path, "wb") as f:
                f.write(xm)
            # 同时留一份旧版格式，兼容 XMind 8
            try:
                with open(os.path.join(OUT_DIR, f"{job_id}-legacy.xmind"), "wb") as f:
                    f.write(build_xmind(tree))
            except Exception as e:
                print("[warn] 旧版格式生成失败:", e, flush=True)
            title = tree.get("title") or "测试用例"
            detail = tree

        with JOBS_LOCK:
            JOBS[job_id].update(
                status="done",
                kind=kind,
                tree=detail,
                stats=stats,
                del_verified=del_verified,
                del_count=del_count,
                file=path,
                title=title,
                tokens=usage,
                issues=issues,
            )
            _cap_jobs()
        log_run(
            id=job_id, ts=datetime.now(timezone.utc).isoformat(), ip=ip, user=user,
            source=source, del_verified=int(del_verified), del_count=del_count,
            title=title[:120], modules=stats["modules"],
            cases=stats["cases"], status="done", note="", elapsed=now_ts() - t0,
            prompt_chars=len(text), kind=kind,
        )
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        with JOBS_LOCK:
            JOBS[job_id].update(status="error", error=msg, del_verified=del_verified,
                                del_count=del_count)
        log_run(
            id=job_id, ts=datetime.now(timezone.utc).isoformat(), ip=ip, user=user,
            source=source, del_verified=int(del_verified), del_count=del_count,
            title="", modules=0, cases=0, status="error", note=msg[:300],
            elapsed=now_ts() - t0, prompt_chars=len(text),
        )


# ---------------------------------------------------------------- 登录限速
LOGIN_FAILS: dict[str, list] = {}
LOGIN_LOCK = threading.Lock()
MAX_FAILS, LOCK_SECONDS = 5, 900

# 全局失败计数：防止通过轮换出口 IP 绕过单 IP 限速。
# 只加延迟、不做全局硬锁，避免被人故意把主人锁在门外。
GLOBAL_FAILS: list = [0, 0.0]  # [count, window_start]
GLOBAL_WINDOW = 600


def note_global_fail() -> int:
    with LOGIN_LOCK:
        now = now_ts()
        if GLOBAL_FAILS[1] == 0 or now - GLOBAL_FAILS[1] > GLOBAL_WINDOW:
            GLOBAL_FAILS[0], GLOBAL_FAILS[1] = 0, now
        GLOBAL_FAILS[0] += 1
        return GLOBAL_FAILS[0]


def global_delay() -> float:
    """失败越多，单次尝试越慢；上限 3 秒，正常用户无感。"""
    with LOGIN_LOCK:
        n = GLOBAL_FAILS[0]
    if n < 8:
        return 0.0
    return min(3.0, 0.3 + (n - 8) * 0.2)


def login_blocked(ip: str) -> int:
    with LOGIN_LOCK:
        rec = LOGIN_FAILS.get(ip)
        if not rec:
            return 0
        fails, until = rec
        if until and until > now_ts():
            return int(until - now_ts())
        return 0


def note_fail(ip: str) -> None:
    with LOGIN_LOCK:
        fails, until = LOGIN_FAILS.get(ip, [0, 0])
        if until and until <= now_ts():
            fails, until = 0, 0
        fails += 1
        if fails >= MAX_FAILS:
            until = now_ts() + LOCK_SECONDS
            fails = 0
        LOGIN_FAILS[ip] = [fails, until]


def clear_fail(ip: str) -> None:
    with LOGIN_LOCK:
        LOGIN_FAILS.pop(ip, None)


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "CaseGen/1.0"
    sys_version = ""

    def log_message(self, fmt, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {self.address_string()} {fmt % args}", flush=True)

    # -- helpers
    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj, extra: dict | None = None):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), extra=extra)

    def _cookie(self) -> str | None:
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() == "cg_session":
                    return v.strip()
        return None

    def _session(self) -> dict | None:
        return verify_token(self._cookie())

    def _user(self) -> str | None:
        s = self._session()
        return (s or {}).get("u")

    def _role(self) -> str:
        s = self._session()
        return (s or {}).get("r", "full")

    def _need_auth(self) -> bool:
        if self._user():
            return True
        self._json(401, {"error": "未登录或会话已过期"})
        return False

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            raise ValueError("文件超过 20MB")
        return self.rfile.read(length) if length else b""

    # -- routes
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            fp = os.path.join(STATIC_DIR, "index.html")
            if not os.path.exists(fp):
                return self._send(500, b"frontend missing", "text/plain")
            return self._send(200, open(fp, "rb").read(), "text/html; charset=utf-8",
                              {"Cache-Control": "no-store"})

        if path == "/api/spec":
            return self._json(200, {"spec": [{"k": k, "v": v} for k, v in SPEC]})

        if path == "/api/health":
            return self._json(200, {"ok": True, "model": LLM_MODEL})

        if path == "/api/history":
            if not self._need_auth():
                return
            q = parse_qs(urlparse(self.path).query)
            kind = (q.get("kind") or ["case"])[0]
            if kind not in ("case", "swimlane"):
                kind = "case"
            try:
                page = max(1, int((q.get("page") or ["1"])[0]))
            except Exception:
                page = 1
            try:
                size = int((q.get("page_size") or ["20"])[0])
            except Exception:
                size = 20
            size = max(1, min(100, size))
            con = sqlite3.connect(LOG_DB)
            if self._role() == "demo":
                # 演示账号只看自己的记录，看不到主账号或其他客户的产物
                total = con.execute(
                    "SELECT COUNT(*) FROM runs WHERE user=? AND kind=?", (self._user(), kind)
                ).fetchone()[0]
                rows = con.execute(
                    "SELECT id,ts,title,modules,cases,status,source,del_verified,del_count,elapsed,kind"
                    " FROM runs WHERE user=? AND kind=? ORDER BY ts DESC, rowid DESC LIMIT ? OFFSET ?",
                    (self._user(), kind, size, (page - 1) * size),
                ).fetchall()
            else:
                total = con.execute("SELECT COUNT(*) FROM runs WHERE kind=?", (kind,)).fetchone()[0]
                rows = con.execute(
                    "SELECT id,ts,title,modules,cases,status,source,del_verified,del_count,elapsed,kind"
                    " FROM runs WHERE kind=? ORDER BY ts DESC, rowid DESC LIMIT ? OFFSET ?",
                    (kind, size, (page - 1) * size),
                ).fetchall()
            con.close()
            cols = ["id", "ts", "title", "modules", "cases", "status",
                    "source", "del_verified", "del_count", "elapsed", "kind"]
            items = []
            for r in rows:
                d = dict(zip(cols, r))
                # 过期判断以产物文件为准（重启后内存任务会丢，但文件还在）；
                # 文件已删就看记录时间，超过保留期同样算失效。
                suffix = ".html" if d.get("kind") == "swimlane" else ".xmind"
                fp = os.path.join(OUT_DIR, f"{d['id']}{suffix}")
                age = _age_seconds(d.get("ts"), fp)
                d["expired"] = age >= RETENTION_SECONDS
                d["downloadable"] = os.path.exists(fp) and not d["expired"]
                items.append(d)
            pages = max(1, (total + size - 1) // size)
            return self._json(200, {
                "items": items, "total": total, "page": page, "page_size": size,
                "pages": pages, "retention_hours": RETENTION_SECONDS // 3600,
            })

        if path.startswith("/api/job/"):
            jid = path.rsplit("/", 1)[-1]
            with JOBS_LOCK:
                job = JOBS.get(jid)
            if not job:
                return self._json(404, {"error": "任务不存在"})
            # 插件投递的任务用 job_id 本身当凭证（128 位随机串，猜不到）
            if job.get("user") != "ext":
                if not self._need_auth():
                    return
                if self._role() == "demo" and job.get("user") != self._user():
                    return self._json(404, {"error": "任务不存在"})
            out = {k: v for k, v in job.items() if k != "file"}
            return self._json(200, out)

        if path.startswith("/view/"):
            # 泳道图在线预览：内联渲染，不强制下载
            raw = path[len("/view/"):]
            if not raw.endswith(".html"):
                return self._send(404, b"not found", "text/plain; charset=utf-8")
            jid = raw[: -len(".html")]
            if not re.fullmatch(r"[0-9a-f]{32}", jid):
                return self._send(404, b"not found", "text/plain; charset=utf-8")
            with JOBS_LOCK:
                is_ext = (JOBS.get(jid) or {}).get("user") == "ext"
            if not is_ext and not self._need_auth():
                return
            fp = os.path.join(OUT_DIR, f"{jid}.html")
            if not os.path.exists(fp) or _age_seconds(None, fp) >= RETENTION_SECONDS:
                return self._send(404, "产物已失效（保留 12 小时）".encode("utf-8"),
                                  "text/plain; charset=utf-8")
            return self._send(
                200, open(fp, "rb").read(), "text/html; charset=utf-8",
                {"X-Frame-Options": "SAMEORIGIN"},
            )

        if path.startswith("/download/"):
            raw = path.rsplit("/", 1)[-1]
            ext = "xmind"
            if raw.endswith(".xmind"):
                raw = raw[: -len(".xmind")]
            elif raw.endswith(".html"):
                raw = raw[: -len(".html")]
                ext = "html"
            fmt = "modern"
            if raw.endswith("-legacy"):
                fmt = "legacy"
                raw = raw[: -len("-legacy")]
            jid = raw
            if not re.fullmatch(r"[0-9a-f]{32}", jid):
                return self._json(400, {"error": "非法任务号"})
            with JOBS_LOCK:
                is_ext = (JOBS.get(jid) or {}).get("user") == "ext"
            if not is_ext and not self._need_auth():
                return
            if not is_ext and self._role() == "demo":
                con = sqlite3.connect(LOG_DB)
                row = con.execute("SELECT user FROM runs WHERE id=? LIMIT 1", (jid,)).fetchone()
                con.close()
                if not row or row[0] != self._user():
                    return self._json(403, {"error": "演示账号只能下载自己生成的产物"})
            # 先看内存，内存没有（比如重启过）就按文件找，只要没超 12 小时都能下
            if ext == "html":
                fp = os.path.join(OUT_DIR, f"{jid}.html")
            else:
                fp = os.path.join(OUT_DIR, f"{jid}.xmind")
                if fmt == "legacy":
                    fp = os.path.join(OUT_DIR, f"{jid}-legacy.xmind")
                else:
                    with JOBS_LOCK:
                        job = JOBS.get(jid)
                    if job and job.get("status") == "done":
                        fp = job.get("file") or fp
            title = None
            with JOBS_LOCK:
                job = JOBS.get(jid)
            if job and job.get("status") == "done":
                title = job.get("title")
            if not os.path.exists(fp):
                return self._json(404, {"error": "产物已失效（保留 12 小时），请重新生成"})
            try:
                if time.time() - os.path.getmtime(fp) >= RETENTION_SECONDS:
                    return self._json(404, {"error": "产物已失效（保留 12 小时），请重新生成"})
            except Exception:
                pass
            if not title:
                try:
                    con = sqlite3.connect(LOG_DB)
                    row = con.execute("SELECT title FROM runs WHERE id=? LIMIT 1", (jid,)).fetchone()
                    con.close()
                    title = row[0] if row else None
                except Exception:
                    title = None
            suffix = "（旧版兼容）" if fmt == "legacy" else ""
            default_name = "业务流程泳道图" if ext == "html" else "测试用例"
            name = re.sub(r'[\\/:*?"<>|]', "_", f"{title or default_name}{suffix}.{ext}")
            from urllib.parse import quote
            ctype = "text/html; charset=utf-8" if ext == "html" else "application/octet-stream"
            return self._send(
                200, open(fp, "rb").read(), ctype,
                {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
            )

        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        ip = self.client_address[0]

        if path == "/api/login":
            wait = login_blocked(ip)
            if wait:
                return self._json(429, {"error": f"尝试过多，请 {wait//60+1} 分钟后再试"})
            try:
                data = json.loads(self._body() or b"{}")
            except Exception:
                return self._json(400, {"error": "参数错误"})
            user = str(data.get("username", "")).strip()
            pwd = str(data.get("password", ""))
            role = None
            if PASSWORD_HASH and user == USERNAME and pbkdf2_check(pwd, PASSWORD_HASH):
                role = "full"
            elif DEMO_PASSWORD_HASH and user == DEMO_USER and pbkdf2_check(pwd, DEMO_PASSWORD_HASH):
                role = "demo"
            if not role:
                note_fail(ip)
                note_global_fail()
                time.sleep(0.6 + global_delay())
                return self._json(401, {"error": "账号或密码不对"})
            clear_fail(ip)
            token = make_token(user, role)
            return self._json(
                200, {"ok": True, "user": user, "role": role},
                {"Set-Cookie": f"cg_session={token}; HttpOnly; Path=/; SameSite=Strict; Max-Age={SESSION_TTL}"},
            )

        if path == "/api/logout":
            return self._json(200, {"ok": True},
                              {"Set-Cookie": "cg_session=; HttpOnly; Path=/; SameSite=Strict; Max-Age=0"})

        if path == "/api/ingest":
            # 浏览器插件投递入口：不依赖登录 cookie，用桥接令牌校验
            got = (self.headers.get("X-Bridge-Token", "") or "").strip()
            want = bridge_token()
            if not hmac.compare_digest(got, want):
                return self._json(403, {
                    "error": "桥接令牌不对，见服务端 data/bridge_token.txt",
                    "hint": "你填的 %d 位，开头 %s；服务端 %d 位，开头 %s" % (
                        len(got), (got[:6] or "(空)"), len(want), want[:6]
                    ),
                })
            try:
                data = json.loads(self._body() or b"{}")
            except Exception:
                return self._json(400, {"error": "请求体不是合法 JSON"})

            text = str(data.get("text") or "").strip()
            title = str(data.get("title") or "").strip()
            page_url = str(data.get("url") or "")[:500]
            kind = "swimlane" if data.get("kind") == "swimlane" else "case"
            if len(text) < 20:
                return self._json(400, {"error": "正文太短，至少 20 个字"})
            if len(text) > MAX_INPUT_CHARS:
                text = text[:MAX_INPUT_CHARS]

            jid = uuid.uuid4().hex
            saved = []
            for idx, durl in enumerate((data.get("images") or [])[:8]):
                if not isinstance(durl, str) or not durl.startswith("data:image/"):
                    continue
                try:
                    _head, b64 = durl.split(",", 1)
                    raw = base64.b64decode(b64)
                except Exception:
                    continue
                if not raw or len(raw) > 8 * 1024 * 1024:
                    continue
                fn = os.path.join(BOARD_DIR, f"{jid}_board{idx}.png")
                with open(fn, "wb") as f:
                    f.write(raw)
                saved.append(os.path.basename(fn))

            with JOBS_LOCK:
                JOBS[jid] = {"status": "running", "started": now_ts(),
                             "user": "ext", "kind": kind, "page_url": page_url,
                             "boards": saved}
            threading.Thread(
                target=_run_job,
                args=(jid, text, "ext", False, 0, self.client_address[0], "ext", kind),
                daemon=True,
            ).start()
            return self._json(200, {
                "job_id": jid, "kind": kind, "boards": saved,
                "chars": len(text), "title": title,
                "noted": f"附带 {len(saved)} 张画板截图" if saved else "",
            })


        if path in ("/api/generate", "/api/generate-swimlane"):
            kind = "swimlane" if path.endswith("swimlane") else "case"
            if not self._need_auth():
                return
            try:
                data = json.loads(self._body() or b"{}")
            except Exception:
                return self._json(400, {"error": "参数错误"})

            source = str(data.get("source") or "paste")
            text = str(data.get("text") or "")
            del_verified = bool(data.get("del_verified"))
            del_count = int(data.get("del_count") or text.count("[DEL]") // 2)

            if self._role() == "demo":
                if len(text) > DEMO_MAX_CHARS:
                    return self._json(413, {"error": f"演示账号单次最多 {DEMO_MAX_CHARS} 字（约 10 页以内）；完整 PRD 请走正式交付"})
                if demo_runs_24h(self._user()) >= DEMO_DAILY_RUNS:
                    return self._json(429, {"error": f"演示账号每 24 小时限 {DEMO_DAILY_RUNS} 次，今天已用完；需要更多直接找我"})
                with JOBS_LOCK:
                    running = sum(
                        1 for j in JOBS.values()
                        if j.get("status") == "running" and j.get("user") == self._user()
                    )
                if running >= 1:
                    return self._json(429, {"error": "上一次还在跑，等它出完再提下一次"})

            if source not in ("paste", "plain", "docx", "pdf"):
                return self._json(400, {"error": "来源类型不支持"})
            if len(text.strip()) < 20:
                return self._json(400, {"error": "正文太短，至少 20 个字"})
            if not del_verified and source in ("plain", "pdf"):
                del_count = 0

            jid = uuid.uuid4().hex
            with JOBS_LOCK:
                JOBS[jid] = {"status": "running", "started": now_ts(),
                             "user": self._user(), "kind": kind}
            threading.Thread(
                target=_run_job,
                args=(jid, text, source, del_verified, del_count, ip, self._user(), kind),
                daemon=True,
            ).start()
            return self._json(200, {"job_id": jid, "kind": kind})

        if path == "/api/parse-docx":
            if not self._need_auth():
                return
            raw = self._body()
            if self._role() == "demo" and len(raw) > 5 * 1024 * 1024:
                return self._json(413, {"error": "演示账号 docx 不超过 5MB"})
            try:
                text, del_blocks = parse_docx(raw)
            except Exception as e:
                return self._json(400, {"error": f"docx 解析失败：{e}"})
            return self._json(200, {"text": text, "del_count": del_blocks,
                                    "del_verified": True, "chars": len(text)})

        return self._json(404, {"error": "not found"})


def main() -> None:
    init_db()
    if not PASSWORD_HASH:
        print("[WARN] CG_PASSWORD_HASH 未设置：网页登录不可用，浏览器插件通道不受影响", flush=True)
    if not LLM_API_KEY:
        print("[WARN] LLM_API_KEY 未设置，生成接口将报错", flush=True)
    bridge_token()  # 启动就把令牌准备好，方便用户去文件里抄
    srv = ThreadingHTTPServer((BIND, PORT), Handler)
    srv.daemon_threads = True
    _cleanup_once()  # 启动先清一遍，重启也能立刻生效
    threading.Thread(target=_cleanup_loop, daemon=True).start()
    print(f"prd-workbench listening on {BIND}:{PORT} model={LLM_MODEL} "
          f"retention={RETENTION_SECONDS//3600}h bridge={BRIDGE_TOKEN_FILE}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
