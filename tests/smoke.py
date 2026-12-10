#!/usr/bin/env python3
"""离线回归测试：不联网、不调模型，只测结构不变量。

跑法：python3 tests/smoke.py
目的：任何一次改布局/改契约/改渲染，先跑这里。历史教训——泳道图分支曾因
`issues` 变量只在用例分支定义而 100% 崩溃，冒烟只测了静态函数所以没发现。
"""

import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
import zipfile
from io import BytesIO

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import swimlane  # noqa: E402


def tiny(**over):
    """最小可用结构，测试里按需覆盖字段。"""
    d = {
        "title": "测试流程",
        "lanes": [{"name": "客户"}, {"name": "系统"}],
        "flows": [{
            "name": "主流程",
            "nodes": [
                {"lane": "客户", "title": "发起", "pre": "无", "op": "点一下",
                 "res": "进入系统", "type": "start", "branches": []},
                {"lane": "系统", "title": "处理", "pre": "已进入", "op": "校验",
                 "res": "返回结果", "type": "end", "branches": []},
            ],
        }],
        "warns": [],
    }
    d.update(over)
    return d


class TestNormalize(unittest.TestCase):
    def test_rejects_missing_lanes(self):
        with self.assertRaises(ValueError):
            swimlane.normalize({"title": "x", "lanes": [], "flows": []})

    def test_rejects_missing_flows(self):
        with self.assertRaises(ValueError):
            swimlane.normalize({"title": "x", "lanes": [{"name": "a"}], "flows": []})

    def test_unknown_lane_falls_back(self):
        d = tiny()
        d["flows"][0]["nodes"][0]["lane"] = "不存在的角色"
        out = swimlane.normalize(d)
        self.assertEqual(out["flows"][0]["nodes"][0]["lane"], "客户")

    def test_start_end_type_forced(self):
        d = tiny()
        d["flows"][0]["nodes"][0]["type"] = "process"
        d["flows"][0]["nodes"][-1]["type"] = "process"
        out = swimlane.normalize(d)
        self.assertEqual(out["flows"][0]["nodes"][0]["type"], "start")
        self.assertEqual(out["flows"][0]["nodes"][-1]["type"], "end")

    def test_branch_self_reference_cleared(self):
        d = tiny()
        d["flows"][0]["nodes"][0]["type"] = "decision"
        d["flows"][0]["nodes"][0]["branches"] = [
            {"label": "继续", "goto": "主流程"},
            {"label": "转出", "goto": "不存在的分支"},
        ]
        d["flows"].append({
            "name": "分支A",
            "nodes": [
                {"lane": "客户", "title": "分支起点", "pre": "无", "op": "x",
                 "res": "y", "type": "start", "branches": []},
                {"lane": "系统", "title": "分支终点", "pre": "无", "op": "x",
                 "res": "y", "type": "end", "branches": []},
            ],
        })
        d["flows"][0]["nodes"][0]["branches"] = [
            {"label": "继续", "goto": "主流程"},
            {"label": "转出", "goto": "分支A"},
        ]
        out = swimlane.normalize(d)
        br = out["flows"][0]["nodes"][0]["branches"]
        self.assertEqual(br[0]["goto"], "", "指向自身应清空，避免冗余箭头")
        self.assertEqual(br[1]["goto"], "分支A", "指向真实分支应保留")

    def test_branch_bad_target_cleared(self):
        d = tiny()
        d["flows"][0]["nodes"][0]["type"] = "decision"
        d["flows"][0]["nodes"][0]["branches"] = [{"label": "转出", "goto": "查无此流程"}]
        out = swimlane.normalize(d)
        self.assertEqual(out["flows"][0]["nodes"][0]["branches"][0]["goto"], "")

    def test_node_cap(self):
        d = tiny()
        d["flows"][0]["nodes"] = [
            {"lane": "客户", "title": f"步骤{i}", "pre": "", "op": "", "res": "",
             "type": "process", "branches": []} for i in range(40)
        ]
        out = swimlane.normalize(d)
        self.assertLessEqual(len(out["flows"][0]["nodes"]), 24)


class TestRender(unittest.TestCase):
    def test_html_contains_data_and_guards(self):
        html = swimlane.build_html(tiny()).decode("utf-8")
        self.assertIn("var DATA =", html)
        self.assertIn("lanesForFlow", html, "空泳道裁剪逻辑必须在产物里")
        self.assertIn("orderLanes", html, "泳道排序逻辑必须在产物里")
        self.assertIn("applyZoom", html, "超宽自适应必须在产物里")
        self.assertNotIn("</script>", html.replace("</script>\n</body>", ""),
                         "数据里不应出现未转义的 </script>")

    def test_script_tag_in_content_escaped(self):
        d = tiny()
        d["flows"][0]["nodes"][0]["title"] = "</script><script>alert(1)</script>"
        html = swimlane.build_html(d).decode("utf-8")
        body = html.split("var DATA =", 1)[1].split(";\nvar COL_W", 1)[0]
        self.assertNotIn("</script>", body, "标题里的 </script> 必须被转义，否则可被注入")

    def test_branches_rendered(self):
        d = tiny()
        d["flows"][0]["nodes"][0]["type"] = "decision"
        d["flows"][0]["nodes"][0]["branches"] = [{"label": "通过", "goto": ""}]
        html = swimlane.build_html(d).decode("utf-8")
        self.assertIn('"label": "通过"', html)


class TestSelfCheck(unittest.TestCase):
    def test_decision_without_branches_flagged(self):
        d = swimlane.normalize(tiny())
        d["flows"][0]["nodes"][0]["type"] = "decision"
        notes = swimlane.self_check(d)
        self.assertTrue(any("判断节点" in n for n in notes))

    def test_long_flow_flagged(self):
        d = tiny()
        d["flows"][0]["nodes"] = [
            {"lane": "客户", "title": f"步骤{i}", "pre": "", "op": "", "res": "",
             "type": "process", "branches": []} for i in range(16)
        ]
        d = swimlane.normalize(d)
        notes = swimlane.self_check(d)
        self.assertTrue(any("图会偏宽" in n for n in notes))

    def test_idle_lane_flagged(self):
        d = tiny(lanes=[{"name": "客户"}, {"name": "系统"}, {"name": "财务"}, {"name": "法务"}])
        d = swimlane.normalize(d)
        notes = swimlane.self_check(d)
        self.assertTrue(any("没有出现" in n for n in notes))

    def test_clean_data_no_noise(self):
        d = swimlane.normalize(tiny())
        self.assertEqual(swimlane.self_check(d), [])


class TestXMind(unittest.TestCase):
    CASETREE = {
        "title": "测试用例集",
        "issues": [{"where": "2.1 与 3.4", "a": "写 30%", "b": "写 20%",
                    "impact": "金额断言冲突", "suggest": "确认取值"}],
        "modules": [{
            "name": "下单",
            "children": [{
                "name": "选房型",
                "cases": [{
                    "title": "选择标准间", "pre": "已登录",
                    "steps": "1) 选日期 2) 选房型 3) 提交",
                    "expect": "预约单生成", "priority": "P0",
                }],
            }],
        }],
    }

    def test_modern_zip(self):
        import app
        raw = app.build_xmind_modern(self.CASETREE)
        with zipfile.ZipFile(BytesIO(raw)) as z:
            names = z.namelist()
            self.assertIn("content.json", names)
            content = json.loads(z.read("content.json"))
            self.assertEqual(content[0]["rootTopic"]["title"], "测试用例集")
            self.assertIn("children", content[0]["rootTopic"])

    def test_legacy_zip(self):
        import app
        raw = app.build_xmind(self.CASETREE)
        with zipfile.ZipFile(BytesIO(raw)) as z:
            self.assertIn("content.xml", z.namelist())
            root = ET.fromstring(z.read("content.xml"))
            self.assertTrue(root.tag.endswith("xmap-content") or "xmap-content" in root.tag)
            text = z.read("content.xml").decode("utf-8")
            self.assertIn("选择标准间", text)
            self.assertIn("【P0】", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
