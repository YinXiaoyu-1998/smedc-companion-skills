"""Install the local preparation skill and one report in fresh, synthetic host roots."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "workbuddy/bsk/build.py"
PREP = "smedc-restaurant-pos-cleaning"
REPORTS = {
    "smedc-menu-profit-diagnosis-sop": 9,
    "smedc-yishuai-jiujiang-design": 9,
    "smedc-menu-sku-slimming": 11,
    "smedc-menu-quarterly-refresh": 15,
}


class MenuInstallationTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(prefix="菜单验证 ")
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name).resolve()
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            USERPROFILE=str(self.home),
            PYTHONPATH="",
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.root = self.home / ".workbuddy" / "skills"

    def run_cli(self, script, *args, ok=True):
        proc = subprocess.run(
            [sys.executable, "-B", str(script), *map(str, args)],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        else:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
        return proc

    def workbuddy(self, verb, *names, ok=True):
        args = [word for name in names for word in ("--menu", name)]
        return self.run_cli(BUILDER, verb, "--root", self.root, *args, ok=ok)

    def prepare(self, root, label, excel=False):
        # Two checks and three lines. Repeated dish A in check 001 counts as one table.
        source = self.home / "合成 POS.csv"
        with source.open("w", encoding="utf-8-sig", newline="") as stream:
            headers = "门店|营业日期|订单号|用餐人数|用餐方式|订单状态|菜品名称|规格|SKU|菜品大类|销售数量|单价|成本|品项收入".split("|")
            first = ["演示店", "2026-11-01", "001", 2, "堂食", "已结账", "甲菜", "小", "01", "热菜", 1, 20, 8, 20]
            second = ["演示店", "2026-11-01", "002", 4, "堂食", "已结账", "乙菜", "大", "02", "冷菜", 2, 30, 12, 60]
            csv.writer(stream).writerows([headers, first, first, second])
        config = self.home / "本轮范围.json"
        config.write_text(
            json.dumps(
                {
                    "source": "pos",
                    "files": [source.name],
                    "enterprise": "演示企业",
                    "store": "演示店",
                    "start": "2026-11-01",
                    "end": "2026-11-01",
                }
            ),
            encoding="utf-8",
        )
        prepared = self.home / label
        self.run_cli(
            root / PREP / "scripts/prepare.py",
            "--config",
            config,
            "--output",
            prepared,
            *(["--excel"] if excel else []),
        )
        facts = prepared / "facts.json"
        metadata = json.loads((prepared / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(facts.read_bytes()).hexdigest(), metadata["files"]["facts.json"])
        data = json.loads(facts.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["store"], "演示店")
        self.assertEqual(
            [data["summary"][k] for k in ("orders", "people", "units", "revenue", "profit")],
            [2, 6, 4, 100, 60],
        )
        self.assertEqual(sorted(p["orders"] for p in data["products"]), [1, 1])
        self.assertEqual(len(list(prepared.glob("*.xlsx"))), int(excel))
        return facts

    def test_documents_name_every_entry_and_keep_the_public_commands(self):
        for doc in ("README.md", "README.zh.md", "workbuddy/INSTALL.md"):
            text = (ROOT / doc).read_text(encoding="utf-8")
            self.assertIn("scripts/prepare.py --config", text)
            self.assertIn("scripts/build_report.py --facts", text)
            self.assertIn("--excel", text)
            self.assertIn("--answers", text)
            for name in (PREP, *REPORTS):
                self.assertIn(name, text)
                if not doc.startswith("workbuddy/"):
                    self.assertIn(f"skills/{name}/SKILL.md", text)
                    self.assertIn(f"skills/{name} ~/.agents/skills/{name}", text)

    def test_distributed_menu_components_match(self):
        for rel in ("scripts/report_ui.py", "assets/report.js", "assets/report.css"):
            self.assertEqual(len({(ROOT / "skills" / name / rel).read_bytes() for name in REPORTS}), 1)

    def test_trace_is_portable_and_bound_to_verified_lines(self):
        for rel in ("scripts/trace_graph.py","assets/trace.css","assets/trace.js"):
            copies = [(ROOT / "skills" / n / rel).read_bytes() for n in (PREP,*REPORTS)]
            self.assertEqual(len(set(copies)),1)
        self.workbuddy("install",*REPORTS)
        path=self.prepare(self.root,"匿名档案",excel=True)
        directory=path.parent
        index=directory/"trace.json"
        facts=json.loads(path.read_text())
        self.assertEqual(facts["traceHash"],hashlib.sha256(index.read_bytes()).hexdigest())
        snapshot=json.loads(index.read_text())
        self.assertEqual(len(snapshot["orders"]),2)
        self.assertEqual(len(snapshot["lines"]),3)
        self.assertTrue((directory/"菜单数据核对.html").is_file())
        self.assertEqual(len({r[1] for r in snapshot["lines"]}),2)
        for n in REPORTS:
            out=self.home/(n+".html")
            self.run_cli(self.root/n/"scripts/build_report.py","--facts",path,"--output",out)
            doc=out.read_text()
            self.assertIn('data-trace="index"',doc)
            self.assertIn('id="trace-panel"',doc)
            self.assertNotIn(str(self.home),doc)
        index.write_bytes(index.read_bytes()+b" ")
        for n in REPORTS:
            self.run_cli(self.root/n/"scripts/build_report.py","--facts",path,"--output",self.home/(n+"-bad.html"),ok=False)

    def test_v3_same_sale_sources_in_four_isolated_reports(self):
        from importlib.util import spec_from_file_location, module_from_spec
        spec = spec_from_file_location("synthetic_inputs", ROOT/"skills"/PREP/"tests"/"test_inputs.py")
        fixture = module_from_spec(spec)
        spec.loader.exec_module(fixture)
        fixture.mixed_bundle(self.home/"input")
        self.workbuddy("install", *REPORTS)
        config = self.home/"config.json"
        config.write_text(json.dumps(dict(fixture.POS, source="smedc", files=["input"], **fixture.CONTEXT)))
        out = self.home/"ready"
        self.run_cli(self.root/PREP/"scripts/prepare.py", "--config", config, "--output", out)
        for report in REPORTS:
            output = self.home/(report+".html")
            self.run_cli(self.root/report/"scripts/build_report.py", "--facts", out/"facts.json", "--output", output)
            html = output.read_text()
            self.assertIn('"source":"group"', html)
            self.assertIn('"day":"2026-04-14"', html)
            self.assertIn('"day":"2026-04-11"', html)
            self.assertIn('"lineCost":"6"', html)
            self.assertIn('"profit":14', html)
            self.assertNotIn(str(self.home), html)
            self.assertIn("按行分别选取最近的菜单和适用配方", html)

    def test_preparation_only_and_additive_selection(self):
        self.workbuddy("install", PREP)
        self.workbuddy("verify", PREP)
        self.assertEqual({p.name for p in self.root.iterdir()}, {PREP})
        self.prepare(self.root, "只整理", excel=True)
        self.workbuddy("install", *REPORTS)
        self.workbuddy("verify", *REPORTS)
        self.assertEqual({p.name for p in self.root.iterdir()}, {PREP, *REPORTS})
        stale = self.root / PREP / "scripts" / "old_runner.py"
        stale.write_text("# custom", encoding="utf-8")
        self.workbuddy("verify", *REPORTS, ok=False)
        self.workbuddy("install", *REPORTS, ok=False)
        self.assertEqual(stale.read_text(encoding="utf-8"), "# custom")

    def test_each_report_works_with_just_preparation(self):
        for report, sections in REPORTS.items():
            for host in ("workbuddy", "codex"):
                with self.subTest(report=report, host=host):
                    label = f"{host}-{report}"
                    root = (
                        self.home
                        / label
                        / (".workbuddy" if host == "workbuddy" else ".agents")
                        / "skills"
                    )
                    if host == "workbuddy":
                        self.root = root
                        self.workbuddy("install", report)
                        self.workbuddy("verify", report)
                    else:
                        for name in (PREP, report):
                            shutil.copytree(
                                ROOT / "skills" / name,
                                root / name,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                            )
                    self.assertEqual({p.name for p in root.iterdir()}, {PREP, report})
                    for name in (PREP, report):
                        entry = (root / name / "SKILL.md").read_text(encoding="utf-8")
                        self.assertIn(f"name: {name}", entry.split("---", 2)[1].splitlines())
                        self.assertIn("企业智脑（SMEDC）", entry.split("---", 2)[1])
                        self.assertNotIn("WorkBuddy overlay", entry)
                        self.assertFalse((root / name / "workbuddy").exists())
                        self.assertTrue((root / name / "agents/openai.yaml").is_file())
                    facts = self.prepare(root, label + " 数据")
                    output = self.home / (label + " 诊断.html")
                    self.run_cli(
                        root / report / "scripts/build_report.py", "--facts", facts, "--output", output
                    )
                    html = output.read_text(encoding="utf-8")
                    self.assertEqual(html.count('<section id="p'), sections)
                    self.assertIn("演示店", html)
                    self.assertEqual(html.count("<summary>数据口径与排除范围</summary>"),1)
                    main,footer=html.split('<footer id="quality">')
                    self.assertNotRegex(main,"不代表|不构成|不等同|仅供|仅用于|只用于|口径说明|数据覆盖与剔除|测试假设|不在此项判定|不能据|分母为|数据不可信")
                    self.assertIn("<details><summary>",footer)
                    self.assertNotIn("beforeprint", html)
                    self.assertNotIn("details[open]", footer.split("<script>")[-1])
                    self.assertNotIn(str(self.home), html)
                    self.assertNotRegex(html, r'(?i)(?:src|href)=["\x27]https?://')

    def test_private_handoff_binds_report_answers_and_requires_offline_receipt(self):
        report = next(iter(REPORTS))
        self.workbuddy("install", report)
        path = self.prepare(self.root, "本轮材料")
        command = (self.root / report / "scripts/build_report.py", "--facts", path)
        facts = json.loads(path.read_text())
        answers = {k: facts[k] for k in ("enterprise", "store", "start", "end", "fingerprint")}
        answers["assessment"] = {
            "judgment": "甲菜有一桌点过，先核实午市库存。",
            "action": "按小时记录售罄时间。",
            "basis": "本轮门店销售记录",
            "productIds": [facts["products"][0]["id"]],
        }
        answer = self.home / "回答.json"
        answer.write_text(json.dumps(answers))
        output = self.home / "本轮.html"
        self.run_cli(*command, "--answers", answer, "--output", output)
        body, footer = output.read_text().split('<footer id="quality">')
        self.assertIn(answers["assessment"]["judgment"], body)
        self.assertNotIn(answers["assessment"]["basis"], body)
        self.assertIn(answers["assessment"]["basis"], footer)
        answer.write_text(json.dumps({**answers, "fingerprint": "previous"}))
        self.run_cli(*command, "--answers", answer, "--output", self.home / "旧回答.html", ok=False)
        path.with_name("manifest.json").unlink()
        self.run_cli(*command, "--output", self.home / "无清单.html", ok=False)
        path.write_text(json.dumps({k:v for k,v in facts.items() if k not in ("source", "fingerprint", "rulesVersion")}))
        self.run_cli(*command, "--output", self.home / "去标识.html", ok=False)

    def test_legacy_discovery_preservation_and_path_guards(self):
        self.workbuddy("install")
        self.assertTrue((self.root / "smedc-workflows/SKILL.md").is_file())
        self.assertFalse(any((self.root / ident).exists() for ident in (PREP, *REPORTS)))
        target = self.root / "smedc-menu-sku-slimming"
        target.mkdir()
        entry = target / "SKILL.md"
        entry.write_text("local customization", encoding="utf-8")
        self.workbuddy("install", target.name, ok=False)
        self.assertFalse((self.root / PREP).exists(), "all paths must be checked before the first write")
        self.assertEqual(entry.read_text(encoding="utf-8"), "local customization")
        self.workbuddy("verify", target.name, ok=False)
        self.run_cli(
            BUILDER, "install", "--menu", PREP, "--root", self.home / ".agents/skills", ok=False
        )
        self.assertFalse((self.home / ".agents/skills").exists())
        self.workbuddy("install", "../other", ok=False)
        if os.name == "posix":
            (self.root / PREP).symlink_to(target, target_is_directory=True)
            self.workbuddy("install", PREP, ok=False)
            self.assertEqual(entry.read_text(encoding="utf-8"), "local customization")
