"""Install the owner's daily macOS reading worker for all eligible Hyperlens papers."""

import os
import plistlib
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from pathlib import Path
import yaml

root = Path(__file__).resolve().parents[1]
settings = yaml.safe_load((root / "lens.yaml").read_text())["llm"]["backends"]["codex"]
hour, minute = map(int, settings["run_at"].split(":"))
if sys.platform != "darwin":
    sys.exit(
        "Use your system scheduler to run scripts/enrich-local.sh at "
        + settings["run_at"]
        + " Singapore time."
    )
sys.path.insert(0, str(root / "src"))
from hyperlens.llm.base import codex_binary
from hyperlens import enrich  # Verify the reader dependencies before scheduling.

for tool in (codex_binary(), "gh", "git"):
    if not shutil.which(tool):
        sys.exit(f"Missing {tool} in PATH")
if not os.path.isfile(root / "src/hyperlens/enrich.py"):
    sys.exit("M4 checkout required")
name = "io.github.zgj19stat.hyperlens-enrich"
state = Path.home() / ".local/state/hyperlens"
state.mkdir(parents=True, exist_ok=True)
# A preview checkout can switch branches or be removed between two scheduled runs.
bundle = Path.home() / ".local/share/hyperlens-reader"
bundle.mkdir(parents=True, exist_ok=True)
snapshot = Path(mkdtemp(prefix="source-", dir=bundle))
for folder in ("src", "abstracts"):
    shutil.copytree(
        root / folder,
        snapshot / "hyperlens" / folder,
        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
    )
for filename in (
    "lens.yaml",
    "docs/prompts/style-zh.md",
    "scripts/publish-enrichment.py",
    "scripts/enrich-local.sh",
):
    dest = snapshot / "hyperlens" / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(root / filename, dest)
(snapshot / "_data").mkdir()
for filename in ("publications.yml", "hyperlens_themes.yml"):
    shutil.copy2(root.parent / "_data" / filename, snapshot / "_data" / filename)
agents = Path.home() / "Library/LaunchAgents"
agents.mkdir(parents=True, exist_ok=True)
plist = agents / (name + ".plist")
search_path = list(
    dict.fromkeys(
        [
            str(Path(path).parent)
            for tool in ("gh", "git", "pdftotext", codex_binary())
            if (path := shutil.which(tool))
        ]
        + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    )
)
config = dict(
    Label=name,
    ProgramArguments=[str(snapshot / "hyperlens/scripts/enrich-local.sh"), "--scheduled"],
    EnvironmentVariables=dict(PATH=os.pathsep.join(search_path), HYPERLENS_PYTHON=sys.executable),
    StartCalendarInterval=dict(Hour=hour, Minute=minute),
    StandardOutPath=str(state / "worker.log"),
    StandardErrorPath=str(state / "worker.err"),
)
if settings.get("poll_minutes"):
    config["RunAtLoad"] = True
    config["StartInterval"] = settings["poll_minutes"] * 60
plist.write_bytes(plistlib.dumps(config))
domain = "gui/" + str(os.getuid())
subprocess.run(["launchctl", "bootout", domain + "/" + name], capture_output=True)
subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
print(f"Installed {name} for {hour:02}:{minute:02} local time.")
