import json
import shlex
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


class RepositoryInstallGuidanceTests(unittest.TestCase):
    def test_skill_names_and_workflow_dependencies(self) -> None:
        skills = ROOT / "skills"
        names = {entry.parent.name for entry in skills.glob("*/SKILL.md")}
        aliases = set()
        for name in sorted(names):
            with self.subTest(skill=name):
                skill = skills / name
                self.assertRegex(name, r"^smedc-[a-z0-9]+(?:-[a-z0-9]+)*$")
                front = (skill / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[1]
                self.assertEqual(yaml.safe_load(front)["name"], name)
                config = yaml.safe_load((skill / "agents/openai.yaml").read_text(encoding="utf-8"))
                alias = config["interface"]["display_name"]
                self.assertRegex(alias, r"^企业智脑-[^\s-]")
                self.assertNotIn("SMEDC", alias.upper())
                self.assertNotIn(alias, aliases)
                aliases.add(alias)
        manifest = json.loads((skills / "smedc-workflows/manifest.json").read_text(encoding="utf-8"))
        for workflow in manifest["workflows"].values():
            self.assertLessEqual(set(workflow["dependencies"]), names)

    def test_companions_do_not_publish_independent_launcher_install_pins(self) -> None:
        documents = list((ROOT / "skills").rglob("*.md"))
        documents += list((ROOT / "skills").rglob("*.yaml"))
        documents += [ROOT / "README.md", ROOT / "README.zh.md"]
        for path in documents:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertNotRegex(path.read_text(encoding="utf-8"),
                                    r"smedc-mcp-launcher@[^\s`]+|launcher[/\\]+versions[/\\]+\d")

    def test_readmes_install_only_the_core_skill_subtree(self) -> None:
        source = "https://github.com/YinXiaoyu-1998/smedc-mcp-skill.git"
        destination = "~/.agents/skills/smedc-mcp"
        for name in ("README.md", "README.zh.md"):
            with self.subTest(readme=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                commands = [
                    shlex.split(line) for line in text.splitlines()
                    if line.startswith(("git clone ", "cp "))
                ]
                clones = [args for args in commands if args[:3] == ["git", "clone", source]]
                self.assertEqual(len(clones), 1)
                self.assertEqual(len(clones[0]), 4)
                checkout = clones[0][3].rstrip("/")
                self.assertNotEqual(checkout, destination)
                self.assertIn(
                    ["cp", "-R", f"{checkout}/skills/smedc-mcp", destination], commands
                )


if __name__ == "__main__":
    unittest.main()
