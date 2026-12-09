"""Install the owner's daily macOS reading worker after deploying M4."""

import os
import plistlib
import shutil
import subprocess
import sys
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
for tool in ("codex", "gh", "git"):
    if not shutil.which(tool):
        sys.exit(f"Missing {tool} in PATH")
if not os.path.isfile(root / "src/hyperlens/enrich.py"):
    sys.exit("M4 checkout required")
name = "io.github.zgj19stat.hyperlens-enrich"
state = Path.home() / ".local/state/hyperlens"
state.mkdir(parents=True, exist_ok=True)
agents = Path.home() / "Library/LaunchAgents"
agents.mkdir(parents=True, exist_ok=True)
plist = agents / (name + ".plist")
config = dict(
    Label=name,
    ProgramArguments=[str(root / "scripts/enrich-local.sh")],
    EnvironmentVariables=dict(PATH=os.environ["PATH"], HYPERLENS_PYTHON=sys.executable),
    StartCalendarInterval=dict(Hour=hour, Minute=minute),
    StandardOutPath=str(state / "worker.log"),
    StandardErrorPath=str(state / "worker.err"),
)
plist.write_bytes(plistlib.dumps(config))
domain = "gui/" + str(os.getuid())
subprocess.run(["launchctl", "bootout", domain + "/" + name], capture_output=True)
subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
print(f"Installed {name} for {hour:02}:{minute:02} local time.")
