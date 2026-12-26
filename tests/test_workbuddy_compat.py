"""Regression tests for the additive WorkBuddy host adapter.

These tests are host-neutral: no browser CLI, mail server, MCP server or
network access is required. They prove (a) the Codex sources and repository
CI assertions are untouched, and (b) the new local components behave as
documented. Browser CLI calls are mocked so argument wiring is verified
without a live daemon.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
WORKBUDDY = ROOT / "workbuddy"
SCRIPTS = WORKBUDDY / "scripts"
GENERATED = WORKBUDDY / "bsk" / "generated"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


wb_state = load_module("wb_state", SCRIPTS / "wb_state.py")
wb_mail = load_module("wb_mail", SCRIPTS / "wb_mail.py")
wb_schedule = load_module("wb_schedule", SCRIPTS / "wb_schedule.py")
wb_browser = load_module("wb_browser", SCRIPTS / "wb_browser.py")
wb_overlays = load_module("wb_overlays", WORKBUDDY / "bsk" / "build.py")


def committed_overlays() -> dict[tuple[str, str], str]:
    return wb_overlays.committed_files()


class RepositoryInvariantTests(unittest.TestCase):
    def test_codex_source_skill_files_are_not_overlays(self) -> None:
        for path in (ROOT / "skills").glob("*/SKILL.md"):
            with self.subTest(path=path.relative_to(ROOT)):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("WorkBuddy overlay", text)
                self.assertTrue(text.startswith("---"))

    def test_no_launcher_pin_in_distributed_documents(self) -> None:
        documents = list((ROOT / "skills").rglob("*.md"))
        documents += list((ROOT / "skills").rglob("*.yaml"))
        documents += [ROOT / "README.md", ROOT / "README.zh.md"]
        documents += list(WORKBUDDY.rglob("*.md"))
        pattern = r"smedc-mcp-launcher@[^\s`]+|launcher[/\\]+versions[/\\]+\d"
        for path in documents:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertNotRegex(path.read_text(encoding="utf-8"), pattern)

    def test_readme_install_assertions_still_hold(self) -> None:
        source = "https://github.com/YinXiaoyu-1998/smedc-mcp-skill.git"
        destination = "~/.agents/skills/smedc-mcp"
        for name in ("README.md", "README.zh.md"):
            with self.subTest(readme=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                commands = [shlex.split(line) for line in text.splitlines()
                            if line.startswith(("git clone ", "cp "))]
                clones = [args for args in commands if args[:3] == ["git", "clone", source]]
                self.assertEqual(len(clones), 1)
                self.assertEqual(len(clones[0]), 4)
                checkout = clones[0][3].rstrip("/")
                self.assertNotEqual(checkout, destination)
                self.assertIn(["cp", "-R", f"{checkout}/skills/smedc-mcp", destination],
                              commands)

    def test_hard_limits_are_documented(self) -> None:
        text = (WORKBUDDY / "HOST_MAP.md").read_text(encoding="utf-8")
        for marker in ("禁用邮件", "企业微信", "Goal", "JS", "blocked"):
            self.assertIn(marker, text)


class StateMachineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "runs" / "run-001"
        self.root.mkdir(parents=True)
        self.evidence = self.root / "proof.json"
        self.evidence.write_text('{"verified": true}', encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def init_state(self):
        args = wb_state.build_parser().parse_args([
            "init", "--root", str(self.root),
            "--workflow", "meituan-daily-ingestion",
            "--run-id", "run-001", "--binding-hash", "a" * 64,
            "--window", json.dumps({"startDate": "2026-11-06", "endDate": "2026-11-06"}),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_init(args)
        return wb_state.load(self.root)

    def test_init_load_and_hash_chain(self) -> None:
        state = self.init_state()
        self.assertEqual(state["runId"], "run-001")
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["prevHash"], "")
        self.assertEqual(state["stateHash"], wb_state.state_hash(state))
        raw = (self.root / "state.json").read_text(encoding="utf-8")
        tampered = json.loads(raw)
        tampered["completed"]["fake"] = {"scopeHash": "x", "evidence": []}
        (self.root / "state.json").write_text(json.dumps(tampered), encoding="utf-8")
        with self.assertRaises(ValueError):
            wb_state.load(self.root)

    def test_progress_evidence_and_verify(self) -> None:
        self.init_state()
        parser = wb_state.build_parser()
        save_args = parser.parse_args([
            "save-progress", "--root", str(self.root),
            "--task-id", "business", "--scope-hash", "b" * 64,
            "--evidence", str(self.evidence),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_save_progress(save_args)
        state = wb_state.load(self.root)
        entry = state["completed"]["business"]
        self.assertEqual(entry["evidence"][0]["sha256"],
                         hashlib.sha256(self.evidence.read_bytes()).hexdigest())
        verify_args = parser.parse_args(["verify", "--root", str(self.root)])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(wb_state.cmd_verify(verify_args), 0)
        self.assertTrue(json.loads(out.getvalue())["ok"])
        self.evidence.write_text("changed", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as out2:
            self.assertEqual(wb_state.cmd_verify(verify_args), 1)
        self.assertEqual(len(json.loads(out2.getvalue())["brokenEvidence"]), 1)

    def test_empty_evidence_is_rejected(self) -> None:
        self.init_state()
        args = wb_state.build_parser().parse_args([
            "save-progress", "--root", str(self.root),
            "--task-id", "business", "--scope-hash", "b" * 64,
        ])
        with self.assertRaises(ValueError):
            wb_state.cmd_save_progress(args)
        self.assertEqual(wb_state.load(self.root)["completed"], {})

    def test_blocked_run_cannot_close_as_succeeded(self) -> None:
        self.init_state()
        parser = wb_state.build_parser()
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_mark_blocked(parser.parse_args([
                "mark-blocked", "--root", str(self.root),
                "--task-id", "business", "--reason", "blocked collection"]))
        with self.assertRaises(ValueError):
            wb_state.cmd_close(parser.parse_args([
                "close", "--root", str(self.root), "--outcome", "succeeded"]))
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_close(parser.parse_args([
                "close", "--root", str(self.root), "--outcome", "partial"]))
        self.assertEqual(wb_state.load(self.root)["outcome"], "partial")

    def test_obsolete_email_blocks_remain_in_history_only(self):
        self.init_state()
        parser = wb_state.build_parser()
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_mark_blocked(parser.parse_args([
                "mark-blocked", "--root", str(self.root),
                "--task-id", "email", "--reason", "legacy mailbox unavailable"]))
        with contextlib.redirect_stdout(io.StringIO()) as result:
            wb_state.cmd_resume(parser.parse_args(["resume", "--root", str(self.root)]))
        self.assertEqual(json.loads(result.getvalue())["blocked"], [])
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_close(parser.parse_args([
                "close", "--root", str(self.root), "--outcome", "succeeded"]))
        self.assertIn("email", wb_state.load(self.root)["blocked"])

    def test_rollback_is_detected_by_journal(self) -> None:
        self.init_state()
        revision_one = (self.root / "state.json").read_text(encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_save_progress(wb_state.build_parser().parse_args([
                "save-progress", "--root", str(self.root),
                "--task-id", "business", "--scope-hash", "b" * 64,
                "--evidence", str(self.evidence)]))
        self.assertEqual(wb_state.load(self.root)["revision"], 2)
        (self.root / "state.json").write_text(revision_one, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "rollback|journal"):
            wb_state.load(self.root)

    def test_resume_matches_run_id_and_close_is_final(self) -> None:
        self.init_state()
        parser = wb_state.build_parser()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(wb_state.cmd_resume(parser.parse_args(
                ["resume", "--root", str(self.root), "--run-id", "run-001"])), 0)
        with self.assertRaises(ValueError):
            wb_state.cmd_resume(parser.parse_args(
                ["resume", "--root", str(self.root), "--run-id", "other"]))
        with contextlib.redirect_stdout(io.StringIO()):
            wb_state.cmd_close(parser.parse_args(
                ["close", "--root", str(self.root), "--outcome", "partial"]))
        with self.assertRaises(ValueError):
            wb_state.cmd_resume(parser.parse_args(["resume", "--root", str(self.root)]))
        self.assertEqual(wb_state.load(self.root)["outcome"], "partial")

    def test_shared_root_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            wb_state.resolve_root(str(Path.home()))
        with self.assertRaises(ValueError):
            wb_state.resolve_root("relative/path")


class BrowserBridgeTests(unittest.TestCase):
    def fake_run(self, payload: dict, returncode: int = 0):
        return mock.Mock(returncode=returncode,
                         stdout=json.dumps(payload), stderr="")

    def download_args(self, *extra: str):
        return wb_browser.build_parser().parse_args([
            "download", "--session", "s1", "--dest", "/tmp/a.xlsx", *extra])

    def test_download_uses_bsk_out_flag(self) -> None:
        with mock.patch.object(wb_browser.subprocess, "run",
                               return_value=self.fake_run({"ok": True})) as run:
            args = self.download_args("--target", "@e3",
                                      "--context", "ctx", "--observation", "obs")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(wb_browser.cmd_download(args), 0)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "bsk")
        self.assertIn("--out", cmd)
        self.assertNotIn("--output", cmd)
        self.assertIn("/tmp/a.xlsx", cmd)
        self.assertIn("--timeout", cmd)
        self.assertIn("--json", cmd)

    def test_download_requires_a_trigger(self) -> None:
        args = self.download_args("--context", "ctx", "--observation", "obs")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(wb_browser.cmd_download(args), 1)
        self.assertIn("trigger", json.loads(out.getvalue())["error"])

    def test_download_requires_context_and_observation(self) -> None:
        args = self.download_args("--target", "@e3")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(wb_browser.cmd_download(args), 1)
        self.assertIn("context", json.loads(out.getvalue())["error"])

    def test_download_wires_trigger_and_context(self) -> None:
        with mock.patch.object(wb_browser.subprocess, "run",
                               return_value=self.fake_run({"ok": True})) as run:
            args = self.download_args("--target", "@e3", "--context", "ctx",
                                      "--observation", "obs", "--overwrite")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(wb_browser.cmd_download(args), 0)
        cmd = run.call_args.args[0]
        for token in ("@e3", "--context", "ctx", "--observation", "obs", "--overwrite"):
            self.assertIn(token, cmd)

    def test_session_lost_error_has_recovery_hint(self) -> None:
        payload = {"code": "not_found",
                   "message": "session not registered or already stopped"}
        with mock.patch.object(wb_browser.subprocess, "run",
                               return_value=self.fake_run(payload, returncode=1)):
            result = wb_browser.run_bsk(["snapshot", "--session", "s1"])
        self.assertFalse(result["ok"])
        self.assertIn("recovery", result)

    def test_exit_code_only_errors_are_reported(self) -> None:
        payload = {"code": None, "message": "missing target", "exit_code": 2}
        with mock.patch.object(wb_browser.subprocess, "run",
                               return_value=self.fake_run(payload, returncode=1)):
            result = wb_browser.run_bsk(["download", "--session", "s1"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["message"], "missing target")



class DisabledMailTests(unittest.TestCase):
    def plan_args(self, artifact: Path, workspace: Path):
        return wb_mail.build_parser().parse_args([
            "plan", "--workflow", "weekly-business-report",
            "--artifact", str(artifact), "--workspace", str(workspace),
            "--allowed-sender", "sender@example.invalid",
            "--host-sender", "agent@example.invalid",
            "--recipients", json.dumps(["reader@example.invalid"]),
        ])

    def test_legacy_plan_retains_locally_without_addresses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifact = root / "weekly-report.html"
            artifact.write_text("<html>report</html>", encoding="utf-8")
            workspace = root / "runs" / "run-002"
            plan = wb_mail.build_plan(self.plan_args(artifact, workspace))
            self.assertEqual(plan["status"], "not_applicable")
            self.assertEqual(plan["reason"], "WORKFLOW_EMAIL_DISABLED")
            self.assertFalse(plan["sent"])
            self.assertNotIn("@example.invalid", json.dumps(plan))
            local = wb_mail.build_parser().parse_args([
                "plan", "--workflow", "weekly-business-report",
                "--artifact", str(artifact), "--workspace", str(workspace),
            ])
            self.assertTrue(wb_mail.build_plan(local)["localDelivery"]["reused"])
            delivered = Path(plan["localDelivery"]["path"])
            self.assertTrue(delivered.is_file())
            self.assertEqual(plan["localDelivery"]["sha256"],
                             hashlib.sha256(delivered.read_bytes()).hexdigest())

    def test_delivery_never_overwrites_earlier_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifact = root / "weekly-report.html"
            workspace = root / "runs" / "run-003"
            artifact.write_text("A", encoding="utf-8")
            first = wb_mail.build_plan(self.plan_args(artifact, workspace))
            artifact.write_text("B", encoding="utf-8")
            second = wb_mail.build_plan(self.plan_args(artifact, workspace))
            first_path = Path(first["localDelivery"]["path"])
            second_path = Path(second["localDelivery"]["path"])
            self.assertNotEqual(first_path, second_path)
            self.assertEqual(first_path.read_text(encoding="utf-8"), "A")
            self.assertEqual(second_path.read_text(encoding="utf-8"), "B")
            artifact.write_text("A", encoding="utf-8")
            third = wb_mail.build_plan(self.plan_args(artifact, workspace))
            self.assertEqual(third["localDelivery"]["path"], str(first_path))
            self.assertTrue(third["localDelivery"]["reused"])

    def test_note_forbids_sender_override(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            wb_mail.cmd_note(wb_mail.build_parser().parse_args(["note"]))
        note = json.loads(out.getvalue())
        self.assertIn("sender override", note["forbidden"])


class ScheduleTests(unittest.TestCase):
    def test_specs_never_guess_a_rrule(self) -> None:
        for workflow in wb_schedule.WORKFLOWS:
            spec = wb_schedule.spec_for(workflow, "/tmp/dedicated-workspace")
            self.assertIsNone(spec["rrule"])
            self.assertTrue(spec["requiresUserConfirmation"])
            self.assertEqual(spec["status"], "PAUSED")
            self.assertIn("wb_state.py", spec["prompt"])
            self.assertIn("自动任务禁用邮件", spec["prompt"])
            self.assertNotIn("wb_mail.py", spec["prompt"])
            self.assertIn("mcp__smedc__", spec["prompt"])
            self.assertIn("workbuddy/references/browser-skill.md", spec["prompt"])
            self.assertNotIn("web-access", spec["prompt"])

    def test_spec_declares_tool_binding(self) -> None:
        spec = wb_schedule.spec_for("weekly-business-report", "/tmp/dedicated-workspace")
        self.assertIn("requiredTools", spec)
        self.assertIn("toolBinding", spec)
        self.assertIn("notificationPolicyNote", spec)
        self.assertNotIn("notificationPolicy", spec)

    def test_specs_command_reports_created_false(self) -> None:
        args = wb_schedule.build_parser().parse_args([
            "--workspace", "/tmp/dedicated-workspace", "specs"])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            wb_schedule.cmd_specs(args)
        payload = json.loads(out.getvalue())
        self.assertFalse(payload["created"])
        self.assertEqual(len(payload["workflows"]), 3)


class OverlayTests(unittest.TestCase):
    def test_combo_export_scope_is_shared_with_upstream(self):
        relative = Path("smedc-download-meituan-combo-sales/SKILL.md")
        def scope(root):
            text = (root / relative).read_text(encoding="utf-8")
            return text.split("## 确定本次范围\n", 1)[1].split("\n## ", 1)[0].strip()
        self.assertEqual(scope(ROOT / "skills"), scope(ROOT / "workbuddy/bsk/generated"))

    def test_generated_overlays_match_sources(self) -> None:
        generated = committed_overlays()
        expected = {(name, rel): text
                    for name, files in wb_overlays.generate().items()
                    for rel, text in files.items()}
        self.assertEqual(set(generated), set(expected))
        for key, text in expected.items():
            with self.subTest(overlay="/".join(key)):
                self.assertEqual(generated[key], text)
                self.assertIn("WorkBuddy", text)

    def test_no_host_specific_tokens_survive(self) -> None:
        for key, text in committed_overlays().items():
            for pattern in wb_overlays.FORBIDDEN_PATTERNS:
                with self.subTest(overlay="/".join(key), pattern=pattern):
                    self.assertIsNone(re.search(pattern, text))

    def test_references_are_adapted_too(self) -> None:
        keys = set(committed_overlays())
        self.assertIn(("smedc-workflows", "references/browser.md"), keys)
        self.assertIn(("smedc-download-meituan-business-data", "SKILL.md"), keys)

    def test_check_subcommand_exits_zero(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(wb_overlays.cmd_check(None), 0)

    def test_browser_skill_is_the_only_path(self) -> None:
        self.assertFalse((WORKBUDDY / "overlays/build_overlays.py").exists())
        for (name, relative), text in committed_overlays().items():
            if relative == "SKILL.md":
                with self.subTest(skill=name):
                    self.assertIn("WorkBuddy overlay", text)
                    self.assertIn("workbuddy/references/browser-skill.md", text)
                    self.assertIn("bsk", text)
                    self.assertNotIn("web-access", text)

    def test_business_flow_chooses_the_iframe_trigger_before_export(self) -> None:
        text = committed_overlays()[("smedc-download-meituan-business-data", "SKILL.md")]
        steps = text.split("## 操作", 1)[1].split("## 下载落地与恢复", 1)[0]
        self.assertIn("按下节的 iframe 方案执行一次", steps)
        self.assertNotIn("bsk download", steps)
        self.assertIn("`evaluate --expect`", text)
        self.assertNotIn("不需要处理 Chrome 临时文件", text)
        self.assertIn("企业智脑（SMEDC）", text.split("---", 2)[1])

    def test_overlay_output_is_isolated_from_codex_sources(self) -> None:
        self.assertNotIn(wb_overlays.SKILLS, wb_overlays.OUT.parents)
        self.assertEqual(wb_overlays.OUT, GENERATED)
        for files in wb_overlays.generate().values():
            for relative in files:
                self.assertNotIn("..", Path(relative).parts)


class NewUserOnboardingTests(unittest.TestCase):
    def test_guide_starts_daemon_before_pairing_and_verifies_mcp(self) -> None:
        text = (WORKBUDDY / "GETTING_STARTED.md").read_text(encoding="utf-8")
        self.assertLess(text.index("daemon start --foreground"), text.index("daemon pair"))
        self.assertLess(text.index("smedc_auth_status"), text.index("第一次下载验收"))
        self.assertIn("official-install-or-update", text)
        self.assertIn("WorkBuddy 的 MCP 指南", text)

    def test_guide_and_references_distinguish_runtime_trust_and_host_node(self) -> None:
        guide = (WORKBUDDY / "GETTING_STARTED.md").read_text(encoding="utf-8")
        for marker in (
            "不需要预装全局 Node.js 或 npm", "宿主提供的 Node.js", "专属 Node",
            "不复制 Launcher 批准版本号", "不要求管理钥匙串",
            "用户级", "项目级", "首次使用/连接时的信任确认", "审批数据库",
            "macOS 钥匙串授权", "mcp__smedc__*", "实际调用",
            "不读取凭据", "需由核心 Skill 核验",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, guide)

        installation = (ROOT / "skills/smedc-workflows/references/installation.md").read_text(encoding="utf-8")
        for marker in (
            "运行组件归属与预检", "不复制、固定或自行安装这些版本", "不管理钥匙串",
            "配套预检不调用安装、联网、登录或凭据检查", "未核验来源",
            "报告需由核心 Skill 核验", "宿主提供的 Node.js",
            "禁止调用 SMEDC 专属 Node 代替宿主 Node", "不得把专属 Node 加入 PATH",
        ):
            with self.subTest(installation_marker=marker):
                self.assertIn(marker, installation)

        generated_installation = (GENERATED / "smedc-workflows/references/installation.md").read_text(encoding="utf-8")
        for marker in (
            "运行组件归属", "专属 Node 运行时", "不复制批准版本号", "不管理钥匙串",
            "宿主", "提供的 Node.js", "无法核验时报告需由核心 Skill 核验",
        ):
            with self.subTest(generated_marker=marker):
                self.assertIn(marker, generated_installation)

        generated_skill = (GENERATED / "smedc-workflows/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("不要求系统 Node/npm", generated_skill)
        self.assertIn("预检只读本地", generated_skill)


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / ".workbuddy/skills"
        self.output = io.StringIO()

    def command(self, verb: str, root: Path | None = None) -> int:
        with contextlib.redirect_stdout(self.output), contextlib.redirect_stderr(self.output):
            with mock.patch.object(Path, "home", return_value=self.home):
                return wb_overlays.main([verb, "--root", str(root or self.root)])

    @property
    def core_platform(self) -> str:
        return "nt" if os.name == "nt" else "posix"

    def write_core_fixture(
        self,
        *,
        root: Path | None = None,
        repository: str = "https://github.com/YinXiaoyu-1998/smedc-mcp-skill",
        source_path: str = "skills/smedc-mcp",
        name: str = "smedc-mcp",
    ) -> Path:
        core = (root or self.root) / "smedc-mcp"
        (core / "scripts").mkdir(parents=True, exist_ok=True)
        (core / "SKILL.md").write_text(
            "---\n"
            f"name: {name}\n"
            "metadata:\n"
            "  launcher-package: smedc-mcp-launcher@fixture\n"
            f"  source-repository: {repository}\n"
            f"  source-path: {source_path}\n"
            "---\n# synthetic core fixture\n",
            encoding="utf-8",
        )
        for filename in ("bootstrap.sh", "bootstrap.ps1"):
            script = core / "scripts" / filename
            script.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            if os.name == "posix":
                script.chmod(0o755)
        (core / "scripts/launcher-install").mkdir(exist_ok=True)
        for rel in ("launcher-config.mjs", "node-runtime.tsv", "launcher-install/package.json",
                    "launcher-install/package-lock.json"):
            (core / "scripts" / rel).write_text("fixture")
        if root is None:
            shutil.copytree(core, self.home / "independent", dirs_exist_ok=True)
        return core

    def write_browser_fixture(self, root: Path | None = None) -> None:
        target = (root or self.root) / "browser-skill" / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("fixture", encoding="utf-8")

    def core_bootstrap_commands(self, preflight):
        script = self.root / "smedc-mcp/scripts" / (
            "bootstrap.ps1" if os.name == "nt" else "bootstrap.sh"
        )
        return (
            preflight.bootstrap_command(script, "preflight", self.core_platform),
            preflight.bootstrap_command(script, "config", self.core_platform),
            script,
        )

    def preflight_config(self) -> dict:
        runtime = self.home / "smedc-runtime"
        return {
            "command": str(runtime / "bin" / ("node.exe" if os.name == "nt" else "node")),
            "args": [str(runtime / "launcher" / "index.js"), "serve"],
            "env": {"SMEDC_BASE_URL": "https://api.smedatacenter.xyz"},
        }

    def standard_responses(
        self, preflight, *, node_available: bool = True,
        bootstrap_preflight: str = '{"ok": true}', bootstrap_config: object | None = None,
    ) -> dict:
        boot_preflight, boot_config, _ = self.core_bootstrap_commands(preflight)
        config = self.preflight_config() if bootstrap_config is None else bootstrap_config
        config_text = config if isinstance(config, str) else json.dumps(config)
        return {
            ("/node", "--version"): (0, "v22.9.0", "") if node_available else (1, "", "not found"),
            ("/bsk", "--version"): (0, "bsk 0.4.2", ""),
            ("/bsk", "status", "--json"): (
                0, '{"pid": 42, "browsers": [{"browser_name": "Chrome"}]}', "",
            ),
            tuple(boot_preflight): (0, bootstrap_preflight, ""),
            tuple(boot_config): (0, config_text, ""),
        }

    def run_installed_preflight(self, preflight, responses: dict, *, root: Path | None = None):
        def run(command):
            response = responses.get(tuple(command))
            if response is None:
                return subprocess.CompletedProcess(command, 1, "", f"unexpected command: {command!r}")
            return subprocess.CompletedProcess(command, *response)

        which_calls = []

        def which(name):
            which_calls.append(name)
            return "/" + name

        with mock.patch.object(Path, "home", return_value=self.home), \
                mock.patch.object(preflight, "run", side_effect=run) as runner, \
                mock.patch.object(preflight.shutil, "which", side_effect=which):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = preflight.main(["--json", "--root", str(root or self.root),
                                       "--verified-core", str(self.home / "independent")])
        calls = [call.args[0] for call in runner.call_args_list]
        return code, json.loads(output.getvalue()), calls, which_calls

    def loaded_preflight(self):
        path = self.root / "smedc-workflows/workbuddy/scripts/preflight.py"
        return load_module("wb_preflight_installed", path)

    def test_installs_then_checks_all_shipped_files(self) -> None:
        self.assertEqual(self.command("install"), 0, self.output.getvalue())
        self.assertEqual(self.command("verify"), 0, self.output.getvalue())
        verifier = Path("smedc-download-meituan-combo-sales/scripts/verify_combo_sales.py")
        self.assertEqual((self.root / verifier).read_bytes(), (ROOT / "skills" / verifier).read_bytes())
        skill = self.root / "smedc-workflows"
        state = skill / "workbuddy/scripts/wb_state.py"
        state.unlink()
        (skill / "references/execution.md").write_text("stale", encoding="utf-8")
        self.assertEqual(self.command("verify"), 1)
        self.assertIn("wb_state.py", self.output.getvalue())
        self.assertIn("out of date or modified: smedc-workflows/references/execution.md",
                      self.output.getvalue())
        self.assertEqual(self.command("install"), 0)
        self.assertEqual(self.command("verify"), 0)

    def test_rejects_codex_roots_and_repository_sources(self) -> None:
        for root in (self.home / ".agents/skills", self.home / ".codex/skills/custom",
                     ROOT / "skills", self.home):
            with self.subTest(root=root):
                self.assertEqual(self.command("install", root), 1)

    def test_rejects_linked_skill_directory_or_file_before_copying(self) -> None:
        codex = self.home / ".agents/skills/smedc-workflows"
        codex.mkdir(parents=True)
        other = codex / "SKILL.md"
        other.write_text("Codex original", encoding="utf-8")
        self.root.mkdir(parents=True)
        destination = self.root / "smedc-workflows"
        destination.symlink_to(codex, target_is_directory=True)
        self.assertEqual(self.command("install"), 1)
        self.assertEqual(list(self.root.iterdir()), [destination])
        destination.unlink()
        destination.mkdir()
        (destination / "SKILL.md").symlink_to(other)
        self.assertEqual(self.command("install"), 1)
        self.assertEqual(other.read_text(encoding="utf-8"), "Codex original")
        self.assertEqual(list(destination.iterdir()), [destination / "SKILL.md"])

    def test_installed_preflight_uses_verified_core_bootstrap_without_system_node_or_npm(self) -> None:
        self.assertEqual(self.command("install"), 0, self.output.getvalue())
        self.write_browser_fixture()
        self.write_core_fixture()
        preflight = self.loaded_preflight()
        responses = self.standard_responses(preflight, node_available=False)
        code, result, calls, which_calls = self.run_installed_preflight(preflight, responses)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["mode"], "installed")
        self.assertEqual(result["root"], str(self.root))
        self.assertTrue(result["ok"])
        self.assertEqual(result["missing"], 0)
        items = {row["item"]: row for row in result["results"]}
        self.assertEqual(items["SMEDC 核心 Skill 来源"]["status"], "OK")
        self.assertEqual(items["SMEDC 核心 Skill 本地预检"]["status"], "OK")
        self.assertEqual(items["SMEDC MCP 启动配置"]["status"], "OK")
        self.assertEqual(items["工作簿等工作流依赖的宿主 Node.js 22+"]["status"], "WARN")
        self.assertIn("不影响 SMEDC 基础接入", items["工作簿等工作流依赖的宿主 Node.js 22+"]["detail"])
        self.assertNotIn("npm", which_calls)
        self.assertFalse(any("SMEDC launcher 所需的 Node.js 22+ 和 npm" in row["item"]
                             for row in result["results"]))
        _, _, script = self.core_bootstrap_commands(preflight)
        bootstrap_calls = [command[-1] for command in calls if str(script) in command]
        self.assertEqual(sorted(bootstrap_calls), ["config", "preflight"])
        for command in calls:
            for forbidden in ("install", "self-check", "login", "logout"):
                self.assertNotIn(forbidden, command)

    def test_preflight_requires_unverified_core_source_without_executing_it(self) -> None:
        self.assertEqual(self.command("install"), 0, self.output.getvalue())
        untrusted = self.home / "project" / "skills"
        self.write_core_fixture(root=untrusted)
        preflight = self.loaded_preflight()
        responses = self.standard_responses(preflight)
        code, result, calls, _ = self.run_installed_preflight(preflight, responses, root=untrusted)
        self.assertEqual(code, 1)
        row = next(row for row in result["results"] if row["item"] == "SMEDC 核心 Skill 来源")
        self.assertEqual(row["status"], "MISSING")
        self.assertIn("需由核心 Skill 核验", row["detail"])
        self.assertIn("仅核验当前用户的 WorkBuddy 用户级发现目录", row["detail"])
        self.assertFalse(any("bootstrap." in part for command in calls for part in command))

        self.write_core_fixture(repository="https://example.invalid/core")
        responses = self.standard_responses(preflight)
        code, result, calls, _ = self.run_installed_preflight(preflight, responses)
        self.assertEqual(code, 1)
        row = next(row for row in result["results"] if row["item"] == "SMEDC 核心 Skill 来源")
        self.assertEqual(row["status"], "MISSING")
        self.assertIn("source-repository", row["detail"])
        self.assertFalse(any("bootstrap." in part for command in calls for part in command))

    @unittest.skipIf(os.name == "nt", "symlink fixture uses POSIX permissions")
    def test_preflight_rejects_linked_core_bootstrap(self) -> None:
        self.assertEqual(self.command("install"), 0, self.output.getvalue())
        self.write_core_fixture()
        _, _, script = self.core_bootstrap_commands(self.loaded_preflight())
        outside = self.home / "outside-bootstrap.sh"
        outside.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        script.unlink()
        script.symlink_to(outside)
        preflight = self.loaded_preflight()
        responses = self.standard_responses(preflight)
        code, result, calls, _ = self.run_installed_preflight(preflight, responses)
        self.assertEqual(code, 1)
        row = next(row for row in result["results"] if row["item"] == "SMEDC 核心 Skill 来源")
        self.assertEqual(row["status"], "MISSING")
        self.assertIn("链接", row["detail"])
        self.assertFalse(any(str(script) in command for command in calls))

    def test_core_metadata_alone_cannot_authorize_a_changed_script(self) -> None:
        self.assertEqual(self.command("install"), 0)
        core = self.write_core_fixture()
        preflight = self.loaded_preflight()
        self.assertIsNotNone(preflight.core_source_problem(self.root, self.core_platform, None))
        (core / "scripts/launcher-config.mjs").write_text("changed")
        code, _, calls, _ = self.run_installed_preflight(preflight, self.standard_responses(preflight))
        self.assertEqual(code, 1)
        self.assertFalse(any("bootstrap." in arg for call in calls for arg in call))

    def test_preflight_reports_bootstrap_failures_and_invalid_config(self) -> None:
        self.assertEqual(self.command("install"), 0, self.output.getvalue())
        self.write_browser_fixture()
        self.write_core_fixture()
        preflight = self.loaded_preflight()

        responses = self.standard_responses(preflight, bootstrap_preflight='{"ok": false}')
        code, result, calls, _ = self.run_installed_preflight(preflight, responses)
        self.assertEqual(code, 1)
        items = {row["item"]: row for row in result["results"]}
        self.assertEqual(items["SMEDC 核心 Skill 本地预检"]["status"], "MISSING")
        self.assertEqual(items["SMEDC MCP 启动配置"]["status"], "OK")
        boot_preflight, boot_config, script = self.core_bootstrap_commands(preflight)
        self.assertEqual([command for command in calls if str(script) in command],
                         [boot_preflight, boot_config])

        bad_config = self.preflight_config()
        bad_config["args"] = [bad_config["args"][0], "self-check"]
        responses = self.standard_responses(preflight, bootstrap_config=bad_config)
        code, result, _, _ = self.run_installed_preflight(preflight, responses)
        self.assertEqual(code, 1)
        items = {row["item"]: row for row in result["results"]}
        self.assertEqual(items["SMEDC 核心 Skill 本地预检"]["status"], "OK")
        self.assertEqual(items["SMEDC MCP 启动配置"]["status"], "MISSING")
        self.assertIn("serve", items["SMEDC MCP 启动配置"]["detail"])

        responses = self.standard_responses(preflight, bootstrap_config="not json")
        code, result, _, _ = self.run_installed_preflight(preflight, responses)
        self.assertEqual(code, 1)
        items = {row["item"]: row for row in result["results"]}
        self.assertEqual(items["SMEDC MCP 启动配置"]["status"], "MISSING")

        good = self.standard_responses(preflight)
        status_key = ("/bsk", "status", "--json")
        good[status_key] = (1, "", "status could not run")
        code, result, _, _ = self.run_installed_preflight(preflight, good)
        self.assertEqual(code, 1)
        self.assertEqual([row["item"] for row in result["results"]
                          if row["status"] == "MISSING"], ["bsk daemon"])
        doctor = next(row for row in result["results"] if row["item"] == "bsk doctor")
        self.assertEqual(doctor["status"], "WARN")

    def test_core_bootstrap_commands_are_fixed_and_platform_specific(self) -> None:
        preflight = load_module("wb_preflight_contract", SCRIPTS / "preflight.py")
        root = Path("/synthetic/root")
        self.assertEqual(preflight.bootstrap_script(root, "posix").name, "bootstrap.sh")
        self.assertEqual(preflight.bootstrap_script(root, "nt").name, "bootstrap.ps1")
        posix_script = preflight.bootstrap_script(root, "posix")
        windows_script = Path(r"C:\Users\Demo\bootstrap.ps1")
        self.assertEqual(preflight.bootstrap_command(posix_script, "config", "posix"),
                         ["/bin/sh", str(posix_script), "config"])
        self.assertEqual(
            preflight.bootstrap_command(windows_script, "preflight", "nt"),
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(windows_script), "preflight"],
        )
        for operation in ("install", "self-check", "login", "logout", "--help", ""):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                preflight.bootstrap_command(posix_script, operation, "posix")

    def test_core_config_contract_is_strict(self) -> None:
        preflight = load_module("wb_preflight_config", SCRIPTS / "preflight.py")
        posix_js = "/opt/smedc/launcher/index.js"
        posix = {
            "command": "/opt/smedc/runtime/bin/node",
            "args": [posix_js, "serve"],
            "env": {"SMEDC_BASE_URL": "https://api.smedatacenter.xyz"},
        }
        self.assertIsNone(preflight.valid_config(posix, "posix"))
        windows = {
            "command": r"C:\Users\Demo\SMEDC\runtime\node.exe",
            "args": [r"C:\Users\Demo\SMEDC\launcher\index.js", "serve"],
            "env": {"SMEDC_BASE_URL": "https://api.smedatacenter.xyz"},
        }
        self.assertIsNone(preflight.valid_config(windows, "nt"))

        def payload(**overrides):
            value = {"command": posix["command"], "args": list(posix["args"]),
                     "env": dict(posix["env"])}
            value.update(overrides)
            return value

        bad = (
            payload(extra=True),
            payload(command="node"),
            payload(command="/opt/../smedc/node"),
            payload(command="C:\\smedc\\node.exe"),
            payload(args=["serve"]),
            payload(args=[posix_js, "self-check"]),
            payload(args=[posix_js, "serve", "--inspect"]),
            payload(args=["index.js", "serve"]),
            payload(env={}),
            payload(env={"SMEDC_BASE_URL": "https://api.smedatacenter.xyz",
                         "NODE_OPTIONS": "--require /tmp/x.js"}),
            payload(env={"SMEDC_BASE_URL": "http://api.smedatacenter.xyz"}),
            payload(env={"SMEDC_BASE_URL": "https://other.invalid"}),
            payload(env={"SMEDC_BASE_URL": "https://user:pass@api.smedatacenter.xyz"}),
            payload(env={"SMEDC_BASE_URL": "https://api.smedatacenter.xyz/?x=1"}),
            payload(env={"SMEDC_BASE_URL": "https://api.smedatacenter.xyz/#fragment"}),
            payload(args=None),
        )
        for value in bad:
            with self.subTest(value=value):
                self.assertIsNotNone(preflight.valid_config(value, "posix"))


class IframeExportTests(unittest.TestCase):
    def test_only_the_verified_frame_and_unique_control_receive_events(self) -> None:
        script = WORKBUDDY / "scripts/meituan-iframe-export.js"
        node_test = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const dispatch = vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), {URL});
const events = [];
const url = "https://pos.meituan.com/report#business";
function button(id, label = "导出") {
  return {
    isConnected: true, innerText: label,
    matches: () => false, closest: () => null,
    getBoundingClientRect: () => ({x: 5, y: 5, width: 10, height: 10}),
    dispatchEvent: (event) => events.push([id, event.type]),
  };
}
function page(href, controls, nested = []) {
  return {
    location: {href},
    defaultView: {
      MouseEvent: class { constructor(type) { this.type = type; } },
      getComputedStyle: () => ({visibility: "visible"}),
    },
    querySelectorAll(selector) {
      if (selector === "iframe") return nested.map(contentDocument => ({contentDocument}));
      return selector === "#report" ? [{
        querySelectorAll: (controlSelector) => controlSelector === "#export" ? controls : [],
      }] : [];
    },
  };
}
const params = {frameUrl: url, reportSelector: "#report", controlSelector: "#export", label: "导出"};
const outer = (frames) => page("https://pos.meituan.com/shell", [button("outer")], frames);
const report = page(url, [button("target")]);
assert.equal(dispatch(params, outer([report])).dispatched, true);
assert.deepEqual(events.splice(0), ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]
  .map(type => ["target", type]));
assert.equal(dispatch(params, outer([report, report])).dispatched, false);
assert.equal(dispatch(params, outer([page(url, [button("one"), button("two")])])).dispatched, false);
assert.equal(dispatch(params, outer([page(url, [button("changed", "删除")])])).dispatched, false);
assert.equal(dispatch({...params, frameUrl: url + "-other"}, outer([report])).dispatched, false);
assert.deepEqual(events, []);
"""
        result = subprocess.run(["node", "-e", node_test, str(script)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
