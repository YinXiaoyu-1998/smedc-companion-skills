import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from lifecycle import prepare_workspace
from wecom import cli, digest, file_hash, operate


class WecomCliTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.local = {
            "workflowId": "weekly", "installationId": "device", "workspaceRoot": str(root),
        }
        prepare_workspace({**self.local, "path": str(root)})
        self.report = root / "runs" / "period" / "weekly.html"
        self.report.parent.mkdir(parents=True)
        self.report.write_text("<html>Synthetic weekly report</html>")
        self.target = {"chatId": digest("opaque+/handle=="), "chatType": "group"}
        self.action = {
            **self.local,
            "botId": "bot-a", "target": self.target, "part": "attachment",
            "identityHash": "1" * 64, "artifactHash": file_hash(self.report),
            "runId": "run", "actionId": "action", "correlationMarker": "marker",
            "liveChatId": "opaque+/handle==", "reportPath": str(self.report),
        }

    def run_action(self, operation, **options):
        return operate({**self.action, **options, "operation": operation})

    def test_isolated_cli_readiness_and_no_writes(self):
        profile_a = self.run_action("add_bot", displayName="Weekly")["configurationDirectory"]
        profile_b = self.run_action("add_bot", botId="bot-b", displayName="Other")["configurationDirectory"]
        self.assertNotEqual(profile_a, profile_b)
        self.assertEqual(self.run_action("add_bot", displayName="Weekly")["configurationDirectory"], profile_a)
        for version, marker, authorized, exact, expected in [
            (FileNotFoundError(), True, False, False, ("unavailable", "unavailable")),
            ("wecom-cli 1.2.1", True, False, False, ("unsupported", "unavailable")),
            ("wecom-cli 1.3.4 (test)", False, False, False, ("unavailable", "unavailable")),
            ("wecom-cli 1.3.4 (test)", True, False, False, ("ready", "needs_login")),
            ("wecom-cli 1.3.4 (test)", True, True, False, ("ready", "permission_denied")),
            ("wecom-cli 1.3.4 (test)", True, True, True, ("ready", "ready")),
        ]:
            with self.subTest(expected=expected):
                calls = []

                def fake(profile, *args, **_):
                    calls.append((profile, args))
                    if args == ("--version",):
                        if isinstance(version, Exception):
                            raise version
                        stdout = version
                    elif args == ("auth", "show", "--status"):
                        stdout = "authorized" if authorized else "unauthorized"
                    elif args == ("auth", "show"):
                        Bot = {Path(profile_a): "bot-a", Path(profile_b): "bot-b"}
                        stdout = "Status: authorized\nBot ID: " + (Bot[profile] if exact else "wrong-bot")
                    elif args == ("message", "aibot", "sessions", "list"):
                        self.assertIn(str(profile), (profile_a, profile_b))
                        stdout = '{"sessions":[{"chat_id":"opaque+/handle==","chat_type":"group","chat_name":"Synthetic"}]}'
                    else:
                        self.fail(f"unexpected readiness action {args}")
                    return subprocess.CompletedProcess(args, 0, stdout)

                with (
                    patch("wecom.cli", side_effect=fake),
                    patch("wecom.official_skill_available", return_value=marker),
                    patch("wecom.capability_schema", return_value=True),
                ):
                    observed = self.run_action("probe", targets=[self.target])
                self.assertEqual(tuple(check["status"] for check in observed["checks"][:2]), expected)
                if exact:
                    self.assertEqual(observed["discovery"]["bots"][0]["targets"], [
                        {**self.target, "displayName": "Synthetic"}
                    ])
                    self.assertEqual(observed["checks"][2]["status"], "ready")
                    self.assertNotIn("opaque+/handle==", str(observed))

    def test_never_inherits_a_token_header_endpoint_or_debug_override(self):
        profile = Path(self.run_action("add_bot", displayName="Weekly")["configurationDirectory"])
        with patch.dict(os.environ, {
            "WECOM_CLI_CONFIG_DIR": "/another-profile",
            "WECOM_CLI_ACCESS_TOKEN": "synthetic-token",
            "WECOM_CLI_LOG_LEVEL": "debug",
            "WECOM_CLI_ADDITIONAL_HEADERS_TEST": "synthetic-header",
            "WECOM_AUTH_ENDPOINT": "https://example.invalid",
        }):
            with patch("wecom.subprocess.run") as invoked:
                cli(profile, "auth", "show")
        self.assertEqual(invoked.call_args[0][0], ["wecom-cli", "auth", "show"])
        env = invoked.call_args.kwargs["env"]
        self.assertEqual({key: value for key, value in env.items() if key.startswith("WECOM_")}, {
            "WECOM_CLI_CONFIG_DIR": str(profile),
        })

    def test_exact_attachment_upload_and_acknowledgment_recovery(self):
        self.run_action("add_bot", displayName="Weekly")
        calls = []

        def fake(_profile, *args, **kwargs):
            calls.append(args)
            if args[:2] == ("media", "upload"):
                uploaded = Path(args[args.index("--file-path") + 1])
                self.assertEqual(uploaded.read_bytes(), self.report.read_bytes())
                self.assertEqual(uploaded.name, self.report.name)
                self.assertEqual(args[-2:], ("--type", "file"))
                self.assertEqual(kwargs["cwd"], uploaded.parent)
                stdout = '{"media_id":"upload-ref","type":"file"}'
            else:
                self.assertIn('"chat_id": "opaque+/handle=="', args[-1])
                self.assertIn('"media_id": "upload-ref"', args[-1])
                stdout = '{"success":true,"secret":"synthetic-extra-provider-field"}'
            return subprocess.CompletedProcess(args, 0, stdout)

        with (
            patch("wecom.cli", side_effect=fake),
            patch("wecom.identity", return_value=("ready", "")),
            patch("wecom.sessions", return_value=[{**self.target, "liveChatId": "opaque+/handle=="}]),
        ):
            upload = self.run_action("upload")
            self.assertIsNone(self.run_action("outcome")["outcome"])
            with self.assertRaisesRegex(ValueError, "differs from the authorized target"):
                self.run_action("send", **upload, liveChatId="other")
            result = self.run_action("send", **upload)
            self.assertEqual(result["state"], "confirmed")
            self.assertEqual(self.run_action("outcome")["outcome"], result)
            self.assertEqual(self.run_action("send", **upload), result)
            self.assertNotIn("synthetic-extra", str(result))
        self.assertEqual(len(calls), 2)

    def test_timeout_remains_unknown_until_explicit_resolution(self):
        self.run_action("add_bot", displayName="Weekly")
        with (
            patch("wecom.identity", return_value=("ready", "")),
            patch("wecom.cli", side_effect=subprocess.TimeoutExpired("synthetic", 5)) as calls,
        ):
            result = self.run_action("send", mediaId="upload-ref")
            self.assertEqual(result["state"], "unknown")
            self.assertEqual(self.run_action("send", mediaId="upload-ref"), result)
        self.assertEqual(calls.call_count, 1)
