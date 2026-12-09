"""Subscription CLI adapters. Paper content is data; these runs have no tools."""

import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

TEXT = {"type": "string"}
FIELDS = ("problem", "setting", "method", "evaluation", "results", "limitations")
RELATIONS = ["extends", "competes", "complements", "applies", "none"]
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
    )
    prose = obj(**dict.fromkeys(FIELDS, TEXT), read_first=TEXT)
    return dict(
        judge=obj(items=array(entry)),
        card=obj(
            en=prose,
            zh=prose,
            source=obj(**dict.fromkeys(FIELDS, choice(["abstract", "fulltext"]))),
            code_url=TEXT,
            data_urls=array(TEXT),
            models_used=array(TEXT),
        ),
        brief=obj(sentences=array(obj(ids=array(TEXT), en=TEXT, zh=TEXT))),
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


def run(backend, task, prompt, schema, model):
    with TemporaryDirectory(prefix="hyperlens-reader-") as tmp:
        output = Path(tmp) / "result.json"
        if backend == "codex":
            spec = Path(tmp) / "schema.json"
            spec.write_text(json.dumps(schema))
            cmd = [
                "codex",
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
                'model_reasoning_effort="low"',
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
        result = subprocess.run(cmd, cwd=tmp, input=prompt, capture_output=True, text=True, timeout=300)
        if result.returncode:
            message = (result.stderr + result.stdout).lower()
            limited = any(t in message for t in ("rate limit", "usage limit", "quota exceeded", "429"))
            raise RuntimeError(
                "usage limit" if limited else f"{backend} exited {result.returncode} during {task}"
            )
        if backend == "codex":
            return json.loads(output.read_text())
        return json.loads(result.stdout)["structured_output"]
