#!/usr/bin/env python3
"""Check local WorkBuddy prerequisites from a checkout or an installed skill."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

SCRIPT = Path(__file__).resolve()
PACKAGE = SCRIPT.parents[2]
CHECKOUT = PACKAGE if (PACKAGE / "workbuddy/bsk/build.py").is_file() else None
DEFAULT_ROOT = Path.home() / ".workbuddy" / "skills" if CHECKOUT else PACKAGE.parent
MANIFEST = "workbuddy/install-manifest.json"
INSTALL_GUIDE = "https://github.com/Tencent/BrowserSkill/blob/main/AGENT_INSTALL.md"
CORE_GUIDE = "https://github.com/YinXiaoyu-1998/smedc-mcp-skill/blob/main/skills/smedc-mcp/SKILL.md"
CORE_SKILL = "smedc-mcp"
CORE_SOURCE_REPOSITORY = "https://github.com/YinXiaoyu-1998/smedc-mcp-skill"
CORE_SOURCE_PATH = "skills/smedc-mcp"
BOOTSTRAP_OPERATIONS = ("preflight", "config")


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ | {"BSK_AUTO_START": "0", "BSK_AUTO_UPDATE": "0"}
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=15, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(command, 1, "", str(exc))


def json_output(process: subprocess.CompletedProcess[str]):
    try:
        return json.loads(process.stdout)
    except ValueError:
        return None


def platform_name() -> str:
    return "nt" if os.name == "nt" else "posix"


def is_absolute_path(value: str, platform: str) -> bool:
    if not value or any(ord(character) < 32 for character in value):
        return False
    path = PureWindowsPath(value) if platform == "nt" else PurePosixPath(value)
    return path.is_absolute() and ".." not in path.parts


def frontmatter_fields(skill_md: Path) -> tuple[dict[str, str], dict[str, str]]:
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("缺少 YAML frontmatter")
    try:
        end = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
    except StopIteration:
        raise ValueError("YAML frontmatter 未闭合") from None
    top: dict[str, str] = {}
    metadata: dict[str, str] = {}
    in_metadata = False
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        if not raw[0].isspace():
            in_metadata = False
            key, separator, value = raw.partition(":")
            if not separator:
                continue
            key = key.strip()
            value = value.strip()
            if key == "metadata" and not value:
                in_metadata = True
            elif key == "name":
                top[key] = value.strip("'\"")
            continue
        if in_metadata and raw.startswith("  ") and (len(raw) == 2 or raw[2] != " "):
            key, separator, value = raw.strip().partition(":")
            if separator:
                metadata[key.strip()] = value.strip().strip("'\"")
    return top, metadata


def core_source_problem(root: Path, platform: str, reference: Path | None) -> str | None:
    trusted_root = (Path.home() / ".workbuddy" / "skills").resolve()
    if root.resolve() != trusted_root:
        return "仅核验当前用户的 WorkBuddy 用户级发现目录；项目级、仓库或自定义目录不执行核心引导脚本"
    skill = root / CORE_SKILL
    scripts = skill / "scripts"
    bootstrap = scripts / ("bootstrap.ps1" if platform == "nt" else "bootstrap.sh")
    entries = ((skill, "目录"), (scripts, "目录"), (bootstrap, "文件"), (skill / "SKILL.md", "文件"))
    for path, kind in entries:
        expected = path.is_dir() if kind == "目录" else path.is_file()
        if path.is_symlink() or not expected or not path.resolve().is_relative_to(root.resolve()):
            return f"核心 Skill 的 {path.name} 不是受信任的普通{kind}（缺失、为链接或越出发现目录）"
    try:
        top, metadata = frontmatter_fields(skill / "SKILL.md")
    except (OSError, ValueError) as exc:
        return f"核心 Skill 标识无效（{exc}）"
    if top.get("name") != CORE_SKILL:
        return "核心 Skill 的 name 不是 smedc-mcp"
    if metadata.get("source-repository", "").rstrip("/") != CORE_SOURCE_REPOSITORY:
        return "核心 Skill 未声明官方 source-repository"
    if metadata.get("source-path") != CORE_SOURCE_PATH:
        return "核心 Skill 未声明官方 source-path"
    if not re.fullmatch(r"smedc-mcp-launcher@\S+", metadata.get("launcher-package", "")):
        return "核心 Skill 的 launcher-package 元数据无效"
    # Frontmatter is a claim, not proof. Only the invoking agent can supply a
    # separately verified checkout. Never run code based on discovery alone.
    if not reference or reference.resolve() == skill.resolve():
        return "需要独立核验的官方核心 Skill 目录（--verified-core）"
    try:
        for rel in ("SKILL.md", "scripts/" + bootstrap.name, "scripts/launcher-config.mjs",
                    "scripts/node-runtime.tsv", "scripts/launcher-install/package.json",
                    "scripts/launcher-install/package-lock.json"):
            installed = skill / rel
            source = reference / rel
            if (not installed.is_file() or installed.resolve() != installed
                    or not source.is_file() or source.resolve() != reference.resolve() / rel
                    or installed.read_bytes() != source.read_bytes()):
                return "核心引导文件与已核验的官方目录不符"
    except OSError:
        return "无法核对核心引导文件"
    return None


def bootstrap_script(root: Path, platform: str) -> Path:
    name = "bootstrap.ps1" if platform == "nt" else "bootstrap.sh"
    return root / CORE_SKILL / "scripts" / name


def bootstrap_command(script: Path, operation: str, platform: str) -> list[str]:
    if operation not in BOOTSTRAP_OPERATIONS:
        raise ValueError("Unsupported core bootstrap operation")
    if platform == "nt":
        return [
            "powershell.exe", "-NoProfile", "-NonInteractive",
            "-File", str(script), operation,
        ]
    return ["/bin/sh", str(script), operation]


def valid_config(value, platform: str) -> str | None:
    if not isinstance(value, dict) or set(value) != {"command", "args", "env"}:
        return "配置必须只含 command、args、env 三项"
    command = value["command"]
    if not isinstance(command, str) or not is_absolute_path(command, platform):
        return "command 必须是专属 Node 的绝对路径"
    arguments = value["args"]
    if (not isinstance(arguments, list) or len(arguments) != 2
            or not all(isinstance(argument, str) for argument in arguments)):
        return "args 必须是两个字符串：Launcher JS 绝对路径和 serve"
    if not is_absolute_path(arguments[0], platform):
        return "Launcher JS 必须是绝对路径"
    if arguments[1] != "serve":
        return "args 只允许以 serve 作为唯一参数"
    env = value["env"]
    if not isinstance(env, dict) or set(env) != {"SMEDC_BASE_URL"}:
        return "env 只允许设置 SMEDC_BASE_URL"
    if env["SMEDC_BASE_URL"] != "https://api.smedatacenter.xyz":
        return "SMEDC_BASE_URL 必须为官方服务地址"
    return None


def read_manifest(skill: Path) -> dict:
    receipt = json.loads((skill / MANIFEST).read_text(encoding="utf-8"))
    if not isinstance(receipt, dict):
        raise ValueError("invalid install manifest")
    names = receipt.get("skills")
    files = receipt.get("files")
    if (not isinstance(names, list) or not names
            or not all(isinstance(name, str) and re.fullmatch(r"[a-z0-9-]+", name) for name in names)
            or not isinstance(files, dict) or "SKILL.md" not in files):
        raise ValueError("invalid install manifest")
    return receipt


def installed_problems(root: Path, names: list[str]) -> list[str]:
    issues = []
    for name in names:
        skill = root / name
        try:
            if skill.is_symlink() or (skill / "workbuddy").is_symlink() or (skill / MANIFEST).is_symlink():
                raise ValueError("linked skill or manifest")
            receipt = read_manifest(skill)
            if receipt["skills"] != names:
                raise ValueError("install manifest disagrees on the skill list")
            for rel, digest in receipt["files"].items():
                relative = Path(rel)
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("invalid manifest path")
                target = skill / relative
                if not target.is_file() or target.resolve() != target or (
                    hashlib.sha256(target.read_bytes()).hexdigest() != digest
                ):
                    issues.append(f"{name}/{rel}")
        except (OSError, ValueError) as exc:
            issues.append(f"{name}/{MANIFEST}: {exc}")
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="WorkBuddy skill discovery root")
    parser.add_argument("--verified-core", type=Path, help="Independently verified official skills/smedc-mcp directory")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    platform = platform_name()
    results = []

    def add(item: str, status: str, detail: str, fix: str = "") -> None:
        results.append({"item": item, "status": status, "detail": detail, "fix": fix})

    mode = "checkout" if CHECKOUT else "installed"
    install = f"python3 workbuddy/bsk/build.py install --root {shlex.quote(str(root))}"
    if CHECKOUT:
        builder = CHECKOUT / "workbuddy/bsk/build.py"
        generation = run([sys.executable, "-B", str(builder), "check"])
        add("仓库中的生成文件", "OK" if generation.returncode == 0 else "MISSING",
            generation.stdout.strip() or generation.stderr.strip(),
            "从正确版本的源码仓库运行 python3 workbuddy/bsk/build.py build")
        names = sorted(path.parent.name for path in (builder.parent / "generated").glob("*/SKILL.md"))
    else:
        try:
            names = read_manifest(root / PACKAGE.name)["skills"]
        except (OSError, ValueError):
            names = []

    add("WorkBuddy 发现根", "OK" if root.is_dir() else "MISSING", str(root),
        f"从源码仓库运行 {install}")
    issues = installed_problems(root, names)
    installed = bool(names) and not issues
    detail = f"{len(names)} 个 Skill 的安装文件通过校验" if installed else (
        f"缺失或内容不符，共 {len(issues)} 项，例如 " + "，".join(issues[:3])
        if issues else "缺少安装清单"
    )
    add("WorkBuddy 配套 Skills", "OK" if installed else "MISSING", detail,
        f"从源码仓库重新运行 {install}")

    core_problem = core_source_problem(root, platform, args.verified_core)
    core_verified = core_problem is None
    pending_core = "WARN" if not args.verified_core and (root / CORE_SKILL / "SKILL.md").is_file() else "MISSING"
    core_fix = ("按核心 Skill 的官方安装、更新或修复流程核验当前用户的 WorkBuddy 用户级安装；"
                f"配套不运行未核验目录中的程序，也不安装核心组件。{CORE_GUIDE}")
    add("SMEDC 核心 Skill 来源", "OK" if core_verified else pending_core,
        "用户级核心 Skill 官方标识与引导文件已核验；版本和批准配置由核心 Skill 负责"
        if core_verified else f"需由核心 Skill 核验：{core_problem}", core_fix)
    if core_verified:
        script = bootstrap_script(root, platform)
        preflight = run(bootstrap_command(script, "preflight", platform))
        preflight_json = json_output(preflight)
        preflight_ok = (preflight.returncode == 0 and isinstance(preflight_json, dict)
                        and preflight_json.get("ok") is True)
        add("SMEDC 核心 Skill 本地预检", "OK" if preflight_ok else "MISSING",
            "核心引导 preflight 返回 ok:true（纯本地预检；未检查登录或读取凭据）"
            if preflight_ok else "核心引导 preflight 未通过、非零退出或未返回 ok:true",
            f"按核心 Skill 的官方安装、修复或核验流程处理；配套不调用 install、联网、登录或凭据检查。{CORE_GUIDE}")
        config = run(bootstrap_command(script, "config", platform))
        config_json = json_output(config)
        if config.returncode != 0:
            config_problem = "核心引导 config 未成功执行"
        elif config_json is None:
            config_problem = "核心引导 config 未返回有效 JSON"
        else:
            config_problem = valid_config(config_json, platform)
        add("SMEDC MCP 启动配置", "OK" if config_problem is None else "MISSING",
            "核心引导 config 返回专属 Node 绝对路径、Launcher JS 绝对路径加 serve，仅设置 SMEDC_BASE_URL"
            if config_problem is None else config_problem,
            f"按核心 Skill 的官方安装或更新流程生成完整配置；不要用系统 node、裸命令或单项 command 替代。{CORE_GUIDE}")
    else:
        add("SMEDC 核心 Skill 本地预检", pending_core,
            "未运行：核心 Skill 来源未核验，需由核心 Skill 核验", core_fix)
        add("SMEDC MCP 启动配置", pending_core,
            "未读取：核心 Skill 来源未核验，需由核心 Skill 核验", core_fix)

    browser = root / "browser-skill" / "SKILL.md"
    add("WorkBuddy BrowserSkill", "OK" if browser.is_file() else "MISSING", str(browser),
        f"按官方指引安装或启用 WorkBuddy 的 Skill。{INSTALL_GUIDE}")

    # Never resolve a workbook interpreter from SMEDC's private runtime.
    host = shutil.which("node")
    node = (run([host, "--version"]) if host and "/smedc/runtime/" not in Path(host).resolve().as_posix().lower()
            else subprocess.CompletedProcess([], 1, "", ""))
    version = re.fullmatch(r"v(\d+)\.\d+\.\d+(?:[-+].*)?", node.stdout.strip())
    host_node_ready = node.returncode == 0 and version is not None and int(version[1]) >= 22
    add("工作簿等工作流依赖的宿主 Node.js 22+",
        "OK" if host_node_ready else "WARN",
        f"宿主命令环境 {node.stdout.strip()}（仅工作簿/文档等所选任务使用；基础接入使用核心管理的专属运行时）"
        if host_node_ready else
        "未在宿主命令环境确认 Node.js 22+；仅影响需要工作簿或文档的任务，不影响 SMEDC 基础接入",
        "仅在所选工作簿/文档任务需要时启用或更新宿主提供的 Node.js 与库；不得调用 SMEDC 专属 Node 代替或加入 PATH")

    bsk = shutil.which("bsk")
    if not bsk:
        candidate = Path.home() / ".local" / "bin" / ("bsk.exe" if os.name == "nt" else "bsk")
        if candidate.is_file() and os.access(candidate, os.X_OK):
            bsk = str(candidate)
    cli = run([bsk, "--version"]) if bsk else None
    add("bsk CLI", "OK" if cli and cli.returncode == 0 else "MISSING",
        cli.stdout.strip() if cli and cli.returncode == 0 else "未找到可运行的 bsk",
        f"安装 CLI，再在 WorkBuddy 的命令调用中验证 PATH 或使用完整路径。{INSTALL_GUIDE}")

    if cli and cli.returncode == 0:
        status = run([bsk, "status", "--json"])
        raw = json_output(status)
        active = status.returncode == 0 and isinstance(raw, dict) and bool(raw.get("pid"))
        add("bsk daemon", "OK" if active else "MISSING", "已运行" if active else "状态未确认",
            "先排除权限错误及启动中的后台任务，再按上手指南启动 daemon 并另开一次调用复查")
        if active:
            browsers = raw.get("browsers")
            chrome = [
                browser for browser in browsers
                if isinstance(browser, dict)
                and "chrome" in str(browser.get("browser_name", "")).casefold()
                and not browser.get("unresponsive")
            ] if isinstance(browsers, list) else []
            add("Chrome 扩展连接", "OK" if chrome else "MISSING",
                f"{len(chrome)} 个 Chrome 实例已连接" if chrome else "未检测到可响应的 Chrome 连接",
                f"启动 Chrome，安装并启用本地连接。{INSTALL_GUIDE}#4-connect-the-browser-extension")
            if raw.get("version_skew_browsers"):
                add("CLI / 扩展版本", "WARN", "检测到版本差异", "按腾讯指引核对版本及发布说明")

    # BrowserSkill's doctor may synchronize installed harness skills.
    add("bsk doctor", "WARN", "由员工按上手指南运行诊断并检查退出码和 FAIL 项",
        "BSK_AUTO_START=0 bsk doctor。该命令可能同步宿主 Skill，因此由上手步骤单独执行。")

    add("WorkBuddy 会话验证", "WARN",
        "需在新会话确认实际生效的 MCP 入口、WorkBuddy 首次信任及真实 mcp__smedc__* 工具调用；本地预检不代表已登录或已连接",
        "执行上手指南的 WorkBuddy 会话验证和首次下载")

    pending = [item for item in results if item["status"] == "MISSING"]
    if args.json:
        print(json.dumps({"mode": mode, "root": str(root), "ok": not pending,
                          "results": results, "missing": len(pending)},
                         ensure_ascii=False, indent=2))
    else:
        print(f"=== SMEDC · WorkBuddy 本地环境自检（{mode}）===")
        for item in results:
            mark = "MISS" if item["status"] == "MISSING" else item["status"]
            print(f"[{mark}] {item['item']}：{item['detail']}")
            if item["status"] != "OK" and item["fix"]:
                print(f"  → {item['fix']}")
        print(f"=== 还需要做（{len(pending)} 项）===" if pending else "=== 本地检查通过 ===")
    return 1 if pending else 0


if __name__ == "__main__":
    raise SystemExit(main())
