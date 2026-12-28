"""Private host adapter for the official WeCom CLI (no credential input)."""
from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from workflow import atomic, digest, load, manifest, regular

SEND = ("message", "aibot", "send")
SESSIONS = ("message", "aibot", "sessions", "list")
UPLOAD = ("media", "upload")
HASH = re.compile(r"[0-9a-f]{64}")
BOT_ID = re.compile(r"[A-Za-z0-9._:@-]{1,128}")
CHECKS = ("wecom_cli", "wecom_identity", "wecom_targets")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def private_directory(path, *, create=False):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Unsafe local WeCom directory")
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    metadata = path.stat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError("WeCom directory must be private and owned by the current user")
    return path


def workspace(value):
    root = Path(value["workspaceRoot"])
    if not root.is_absolute() or any(p.is_symlink() for p in (root, *root.parents)):
        raise ValueError("Canonical workflow workspace required")
    if root.stat().st_uid != os.getuid() or load(root / ".smedc-workspace.json") != {
        "schemaVersion": 1,
        "workflowId": value["workflowId"],
        "installationId": value["installationId"],
    }:
        raise ValueError("Workflow workspace identity differs")
    return root


def bot_profile(root, bot_id, *, create=False):
    if not isinstance(bot_id, str) or not BOT_ID.fullmatch(bot_id):
        raise ValueError("Invalid WeCom Bot ID")
    return private_directory(root / digest(bot_id), create=create)


def display_name(value):
    return (
        isinstance(value, str) and 0 < len(value.encode("utf-16-le")) // 2 <= 255 and value == value.strip()
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    )


def cli(profile, *args, cwd=None):
    # The CLI resolves endpoint, token, headers, profile and logging via WECOM_*.
    # Do not let inherited overrides change the sender or expose provider output.
    env = {key: item for key, item in os.environ.items() if not key.startswith("WECOM_")}
    env["WECOM_CLI_CONFIG_DIR"] = str(profile)
    if (profile / "config.json").exists() or (profile / "config.json").is_symlink():
        raise ValueError("Managed WeCom profile requires the official default endpoints")
    return subprocess.run(
        ["wecom-cli", *args], env=env, cwd=cwd or profile,
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=45,
    )


def checked(result):
    if result.returncode:
        raise ValueError("Official WeCom CLI request was unavailable")
    return result.stdout.strip()


def payload(result):
    value = json.loads(checked(result))
    if not isinstance(value, dict):
        raise ValueError("Invalid official WeCom CLI response")
    return value


def available_version(profile):
    try:
        version = checked(cli(profile, "--version"))
    except FileNotFoundError:
        return "unavailable", "安装官方 WeCom CLI：npm install -g @wecom/cli@1.3.4"
    found = re.fullmatch(r"wecom-cli (\d+)\.(\d+)\.(\d+)(?: \([^\r\n]*\))?", version)
    if not found or int(found[1]) != 1 or tuple(map(int, found.groups())) < (1, 3, 4):
        return "unsupported", "安装已验证的官方 WeCom CLI 1.3.4，并重查版本"
    return "ready", found[0].split()[1]


def official_skill_available():
    root = Path.home() / ".agents" / "skills"
    return all((root / name / "SKILL.md").is_file() for name in (
        "wecomcli-shared", "wecomcli-message", "wecomcli-media",
    )) or all((root / "wecom-unified" / part).is_file() for part in (
        "SKILL.md", "references/wecomcli-message.md", "references/wecomcli-media.md",
    ))


def identity(profile, bot_id):
    status = checked(cli(profile, "auth", "show", "--status"))
    if status == "unauthorized":
        return "needs_login", "在指定电脑以交互式终端完成此机器人授权"
    if status != "authorized":
        return "unavailable", "企微授权状态无法核实，请在指定电脑复查 CLI"
    output = checked(cli(profile, "auth", "show"))
    if re.findall(r"^Bot ID: (.+)$", output, flags=re.MULTILINE) != [bot_id]:
        return "permission_denied", "当前企微身份与本任务所选机器人不同，请重新绑定"
    return "ready", "已核对隔离配置中的机器人身份"


def sessions(profile):
    result = payload(cli(profile, *SESSIONS))
    rows = result.get("sessions", [] if result.get("sessions_count") == 0 else None)
    if not isinstance(rows, list) or result.get("sessions_count", len(rows)) != len(rows):
        raise ValueError("Unexpected WeCom session results")
    targets = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        chat_id, chat_type, name = (row.get(field) for field in ("chat_id", "chat_type", "chat_name"))
        if (
            not isinstance(chat_id, str) or not 1 <= len(chat_id) <= 512
            or chat_type not in {"group", "single"} or not display_name(name)
        ):
            continue
        targets.append({
            "chatId": digest(chat_id), "chatType": chat_type, "displayName": name,
            "liveChatId": chat_id,
        })
    return targets


def capability_schema(profile):
    send = payload(cli(profile, *SEND, "--schema"))
    upload = payload(cli(profile, *UPLOAD, "--schema"))

    def fields(schema, side):
        return schema["schemas"][schema[side]["$ref"]]["properties"]

    try:
        send_request = fields(send, "request")
        upload_request = fields(upload, "request")
        return (
            send["method"] == ".".join(SEND)
            and upload["method"] == ".".join(UPLOAD)
            and {"chat_id", "msg_type", "markdown", "file"} <= send_request.keys()
            and {"markdown", "file"} <= set(send_request["msg_type"]["enum"])
            and fields(send, "response")["success"]["type"] == "boolean"
            and {"file_path", "type"} <= upload_request.keys()
            and "file" in upload_request["type"]["enum"]
            and "media_id" in fields(upload, "response")
        )
    except (AttributeError, KeyError, TypeError):
        return False


def catalog(root):
    path = root / "bots.json"
    bots = load(path) if path.exists() or path.is_symlink() else {}
    if (
        not isinstance(bots, dict) or len(bots) > 10
        or any(not BOT_ID.fullmatch(key) or not display_name(name) for key, name in bots.items())
    ):
        raise ValueError("Invalid local WeCom bot bindings")
    return bots


def exact_target(targets, selected):
    matched = [item for item in targets if all(item[k] == selected[k] for k in ("chatId", "chatType"))]
    unique_id = sum(item["chatId"] == selected["chatId"] for item in targets) == 1
    return matched[0] if len(matched) == 1 and unique_id else None


def probe(root, value):
    bots = catalog(root)
    selected = value.get("botId")
    configured = value.get("targets", [])
    results = []
    detail = {}
    try:
        version = available_version(root)
    except (OSError, ValueError, subprocess.SubprocessError):
        version = "unavailable", "无法读取官方 WeCom CLI 版本，请在指定电脑复查"
    tool_state = version
    if version[0] == "ready" and not official_skill_available():
        tool_state = "unavailable", "从 WeComTeam/wecom-cli 安装官方身份、消息、媒体 Skill"
    if tool_state[0] == "ready":
        for bot_id, name in bots.items():
            try:
                profile = bot_profile(root, bot_id)
                state = identity(profile, bot_id)
                if state[0] == "ready":
                    if not capability_schema(profile):
                        state = "unsupported", "当前 CLI 的消息发送或文件能力与已验证接口不兼容"
                    else:
                        targets = sessions(profile)
                        unique = [
                            {key: target[key] for key in ("chatId", "chatType", "displayName")}
                            for target in targets if exact_target(targets, target)
                        ]
                        results.append({"botId": bot_id, "displayName": name, "targets": unique})
            except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
                state = "unavailable", "无法核实此机器人的企微能力或会话，请在指定电脑复查"
            detail[bot_id] = state
    matched = next((bot for bot in results if bot["botId"] == selected), None)
    if not selected and not results and detail:
        identity_state = next(iter(detail.values()))
    else:
        identity_state = detail.get(selected, (
            ("ready", "已验证本机注册的机器人") if not selected and results
            else ("needs_configuration", "在指定电脑为此工作流登记并授权企业微信机器人")
        ))
    if tool_state[0] != "ready":
        identity_state = "unavailable", "补齐官方 CLI／Skill 后复查机器人身份"
    candidates = matched["targets"] if matched else []
    if matched and (not configured or all(exact_target(candidates, target) for target in configured)):
        target_state = "ready", "已核对当前机器人可达的已选会话"
    elif not selected and any(bot["targets"] for bot in results):
        target_state = "ready", "已获取当前机器人可达候选"
    else:
        target_state = "unavailable", "已选会话有缺失或不可达，请在企业微信与机器人互动后刷新"
    checked_at = now()
    return {
        "cliVersion": version[1] if version[0] == "ready" else None,
        "checks": [
            {"capability": check, "status": state[0], "nextStep": state[1], "checkedAt": checked_at}
            for check, state in zip(CHECKS, (tool_state, identity_state, target_state))
        ],
        "discovery": {"discoveredAt": checked_at, "bots": results},
    }


def scoped_profile(root, bot_id):
    if bot_id not in catalog(root):
        raise ValueError("WeCom bot has no local binding")
    profile = bot_profile(root, bot_id)
    if identity(profile, bot_id)[0] != "ready":
        raise ValueError("Current WeCom bot differs from the authorized identity")
    return profile


def report_file(root, value):
    report = regular(value["reportPath"])
    if (root / "runs" not in report.parents or report.suffix.lower() != ".html"
            or "temporary" in report.relative_to(root / "runs").parts):
        raise ValueError("Verified final HTML must be retained inside the workflow runs directory")
    if b'<meta name="smedc-local-only" content="labor-efficiency">' in report.read_bytes():
        raise ValueError("Local workforce aggregates are excluded from weekly delivery")
    return report


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def attempt_path(root, value):
    attempt_root = private_directory(root / "attempts", create=True)
    run = private_directory(attempt_root / digest(value["runId"]), create=True)
    return run / (digest(value["actionId"]) + ".json")


def attempt_binding(value):
    binding = {key: value[key] for key in ("runId", "actionId", "identityHash", "artifactHash", "correlationMarker")}
    if not all(isinstance(item, str) and item for item in binding.values()):
        raise ValueError("Incomplete WeCom action binding")
    if not all(HASH.fullmatch(binding[key]) for key in ("identityHash", "artifactHash")):
        raise ValueError("Invalid WeCom action hash")
    return binding


def read_outcome(path, binding):
    if not path.exists():
        return None
    outcome = load(path)
    if outcome["binding"] != binding:
        raise ValueError("Saved WeCom outcome differs from the original action")
    return outcome


def send(root, value):
    path = attempt_path(root, value)
    binding = attempt_binding(value)
    lock = path.with_suffix(".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old = read_outcome(path, binding)
        if old and (old["state"] == "confirmed" or
                    (old["state"] == "unknown" and not value.get("resolvedNotSent"))):
            return old
        # The exact destination must come from the current live target check,
        # and the currently authorized profile must still match immediately before dispatch.
        profile = scoped_profile(root, value["botId"])
        part = value["part"]
        if part == "message":
            msg_type = "markdown"
            window = value["window"]
            content = {"content": (
                f"企业全景驾驶舱｜自然周 · {window['startDate']} 至 {window['endDate']}"
                f"\n\n本周报告以 HTML 文件发送，请查看本会话的附件。\n\n[{binding['correlationMarker']}]"
            )}
        elif part == "attachment":
            msg_type = "file"
            media_id = value["mediaId"]
            if not isinstance(media_id, str) or not media_id:
                raise ValueError("A WeCom upload result is required to send the attachment")
            content = {"media_id": media_id}
        else:
            raise ValueError("Unsupported WeCom delivery part")
        live_id = value["liveChatId"]
        if not isinstance(live_id, str) or digest(live_id) != value["target"]["chatId"]:
            raise ValueError("Current WeCom conversation differs from the authorized target")
        request = {"chat_id": live_id, "msg_type": msg_type, msg_type: content}
        outcome = {"binding": binding, "state": "unknown", "verifiedAt": now()}
        atomic(path, outcome)
        try:
            result = payload(cli(profile, *SEND, "--json", json.dumps(request, ensure_ascii=False)))
        except (OSError, ValueError, subprocess.SubprocessError):
            return outcome
        if result.get("success") is True:
            outcome.update(state="confirmed", verifiedAt=now())
        elif result.get("success") is False:
            outcome.update(state="failed", verifiedAt=now())
        atomic(path, outcome)
        return outcome


def operate(value):
    command = value["operation"]
    base = workspace(value)
    root = private_directory(base / "wecom", create=True)
    if command == "add_bot":
        bots = catalog(root)
        bot_id, name = value["botId"], value["displayName"]
        if not display_name(name) or (len(bots) >= 10 and bot_id not in bots):
            raise ValueError("Expected a readable WeCom bot name and at most ten local bots")
        profile = bot_profile(root, bot_id, create=True)
        bots[bot_id] = name
        atomic(root / "bots.json", bots)
        return {"configurationDirectory": str(profile)}
    if command == "probe":
        return probe(root, value)
    if command == "freeze":
        report = report_file(base, value)
        artifact_hash = file_hash(report)
        if artifact_hash != value["verifiedArtifactHash"]:
            raise ValueError("Final HTML differs from the verified artifact")
        frozen_root = private_directory(root / "reports", create=True)
        path = frozen_root / (digest(value["runId"]) + ".json")
        binding = {
            "runId": value["runId"], "artifactHash": artifact_hash,
            "configurationVersion": value["configurationVersion"],
        }
        if path.exists() and load(path) != binding:
            raise ValueError("Final HTML differs from this run's frozen delivery artifact")
        atomic(path, binding)
        return binding
    if command == "outcome":
        return {"outcome": read_outcome(attempt_path(root, value), attempt_binding(value))}
    if command == "send":
        return send(root, value)
    profile = scoped_profile(root, value["botId"])
    target = exact_target(sessions(profile), value["target"])
    if command == "target" or not target:
        return {"target": target}
    if command == "upload":
        report = report_file(base, value)
        # Preserve the final filename, using a private staged copy with the exact frozen bytes.
        with tempfile.TemporaryDirectory(prefix="smedc-wecom-", dir=private_directory(root / "media", create=True)) as scratch:
            staged = Path(scratch) / report.name
            shutil.copyfile(report, staged)
            if value["artifactHash"] != file_hash(staged):
                raise ValueError("Final HTML differs from the frozen delivery artifact")
            result = payload(cli(profile, *UPLOAD, "--file-path", str(staged), "--type", "file", cwd=staged.parent))
        media_id = result.get("media_id")
        if result.get("type") != "file" or not isinstance(media_id, str) or not media_id:
            raise ValueError("Official CLI did not return a file upload reference")
        return {"mediaId": media_id}
    raise ValueError("Unknown WeCom host operation")
