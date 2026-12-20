"""Subscription CLI adapters. Paper content is data; these runs have no tools."""

import json
import subprocess
import re
import os
from pathlib import Path
from tempfile import TemporaryDirectory

DESKTOP_CODEX = Path(
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
)


def codex_binary():
    return os.environ.get("HYPERLENS_CODEX") or (str(DESKTOP_CODEX) if DESKTOP_CODEX.is_file() else "codex")


TEXT = {"type": "string"}
FIELDS = ("headline", "summary", "comparison", "method", "results", "limitations", "takeaway", "brief")
RELATIONS = ["extends", "competes", "complements", "applies", "none"]
CORE_BASES = ("research_question", "method", "evaluation")
CONTRIBUTIONS = [
    "theory",
    "method",
    "application",
    "benchmark",
    "empirical",
    "survey",
    "position",
]


def obj(**properties):
    return dict(
        type="object",
        properties=properties,
        required=list(properties),
        additionalProperties=False,
    )


def array(items):
    return dict(type="array", items=items)


def choice(options):
    return dict(type="string", enum=list(options))


def schemas(themes, anchors):
    entry = obj(
        id=TEXT,
        grade={"type": "integer", "enum": [0, 1, 2, 3]},
        themes=array(choice(themes)),
        closest_anchor=choice(anchors),
        relation=choice(RELATIONS),
        why_en=TEXT,
        why_zh=TEXT,
        contribution=choice(CONTRIBUTIONS),
        core_basis=choice((*CORE_BASES, "none")),
    )
    prose = obj(**dict.fromkeys(FIELDS, TEXT))
    return dict(
        judge=obj(items=array(entry)),
        card=obj(
            en=prose,
            zh=prose,
            references=obj(method=array(TEXT), results=array(TEXT), limitations=array(TEXT)),
            chart=obj(en=TEXT, zh=TEXT, unit=choice(["percent", "count", "none"]),
                      rows=array(obj(label=TEXT, value=TEXT))),
            code_url=TEXT,
            data_urls=array(TEXT),
            models_used=array(TEXT),
        ),
    )


def check(value, schema):
    kind = schema["type"]
    cls = {"object": dict, "array": list, "string": str, "integer": int}[kind]
    if type(value) is not cls or ("enum" in schema and value not in schema["enum"]):
        raise ValueError("Invalid structured response type or value")
    if kind == "object":
        if value.keys() != schema["properties"].keys():
            raise ValueError("Incomplete structured response")
        for key, item in value.items():
            check(item, schema["properties"][key])
    if kind == "array":
        for item in value:
            check(item, schema["items"])


def run_with_model(backend, task, prompt, schema, model, effort=None):
    with TemporaryDirectory(prefix="hyperlens-reader-") as tmp:
        output = Path(tmp) / "result.json"
        if backend == "codex":
            spec = Path(tmp) / "schema.json"
            spec.write_text(json.dumps(schema))
            cmd = [
                codex_binary(),
                "exec",
                "--ignore-user-config",
                "--ephemeral",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "-c",
                "features.shell_tool=false",
                "-c",
                'web_search="disabled"',
                "-c",
                "model_reasoning_effort=" + json.dumps(effort or "low"),
                "--output-schema",
                str(spec),
                "-o",
                str(output),
            ]
            if model != "default":
                cmd.extend(["--model", model])
            cmd.append("-")
        else:
            cmd = [
                "claude",
                "-p",
                "--tools",
                "",
                "--strict-mcp-config",
                "--mcp-config",
                '{"mcpServers":{}}',
                "--no-session-persistence",
                "--output-format",
                "json",
                "--json-schema",
                json.dumps(schema),
                "--model",
                model,
            ]
        result = subprocess.run(
            cmd,
            cwd=tmp,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=900 if effort == "xhigh" else 300,
        )
        if result.returncode:
            logs = (result.stderr + result.stdout).lower()
            # The Codex CLI echoes the input. Only inspect diagnostic lines for service errors.
            message = (
                "\n".join(line for line in logs.splitlines() if line.startswith("error:"))
                if backend == "codex"
                else logs
            )
            if "model_not_in_accessible_catalog" in message or '"code":"model_not_found"' in message:
                raise RuntimeError("model unavailable")
            limited = any(
                t in message
                for t in ("rate limit", "usage limit", "quota exceeded", "http 429", "status 429")
            )
            raise RuntimeError(
                "usage limit" if limited else f"{backend} exited {result.returncode} during {task}"
            )
        if backend == "codex":
            header = result.stderr.partition("\nuser\n")[0]
            selected = re.search(r"^model:\s*(\S+)\s*$", header, re.M)
            reasoning = re.search(r"^reasoning effort:\s*(\S+)\s*$", header, re.M)
            if effort and (not reasoning or reasoning[1] != effort):
                raise ValueError("CLI did not confirm the configured reasoning effort")
            if not selected:
                raise ValueError("CLI did not confirm the selected model")
            return json.loads(output.read_text()), selected[1]
        return json.loads(result.stdout)["structured_output"], model


def run(backend, task, prompt, schema, model, effort=None):
    return run_with_model(backend, task, prompt, schema, model, effort)[0]
