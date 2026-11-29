"""Generate a SKILL.md so a coding agent can drive a profile over the CLI.

web2mcp already exposes a profile three ways: an MCP server (`web2mcp serve`), a generated
Python client, and the `web2mcp call` / `web2mcp list` commands. What a terminal-using agent
(Claude Code, Codex, …) still needs is a short instruction sheet telling it which tools exist,
which are reads vs writes, and exactly how to call them from the shell — including the write
safety flow. That sheet is SKILL.md. The same write safety (preview → confirm → read-back →
dedupe) applies over the CLI, so this is a CLI with guardrails, not a raw fetch wrapper.
"""

import json
from pathlib import Path


def _placeholder(schema):
    if not isinstance(schema, dict):
        return "<value>"
    if schema.get("anyOf"):
        return _placeholder(schema["anyOf"][0])
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        props = schema.get("properties", {})
        required = schema.get("required") or list(props)[:3]
        return {k: _placeholder(props[k]) for k in props if k in required}
    if kind == "array":
        return [_placeholder(schema.get("items", {}))]
    if kind in ("integer", "number"):
        return 0
    if kind == "boolean":
        return False
    return "<string>"


def _example_args(input_schema):
    props = (input_schema or {}).get("properties", {})
    args = {}
    for key in ("path", "query", "body"):
        if key in props:
            value = _placeholder(props[key])
            if value or value == 0 or value is False:
                args[key] = value
    return args


def generate_skill(profile):
    """Write SKILL.md into the profile from its currently published tools. Returns a summary."""
    from .product import Product

    root = Path(profile).resolve()
    with Product(root) as product:
        tools = product.tools()
    reads = [t for t in tools if t.get("read_only")]
    writes = [t for t in tools if not t.get("read_only")]

    out = [
        f"# {root.name} (web2mcp profile)",
        "",
        "Call this web app's recorded API from the command line — no browser needed. The tools",
        "below were learned from real browser traffic; writes are previewed and must be confirmed.",
        "",
        f"Profile path: `{root}`",
        "",
        "## How to call",
        "",
        "List the available tools:",
        "",
        "```sh",
        f"web2mcp list {root}",
        "```",
        "",
        "Call a read tool (safe — just returns data):",
        "",
        "```sh",
        f"web2mcp call {root} <operation> --args '<json>'",
        "```",
        "",
        "Call a write tool. It previews first and sends nothing; add `--confirm` to send it once:",
        "",
        "```sh",
        f"web2mcp call {root} <operation> --args '<json>'            # preview only",
        f"web2mcp call {root} <operation> --args '<json>' --confirm  # actually send, once",
        "```",
        "",
        "Writes are previewed, sent a single time on `--confirm`, read back from the server to",
        "verify the business result, and protected by a duplicate-submission lock. Never retry a",
        "write whose result is uncertain — inspect first.",
        "",
        "## Tools",
        "",
    ]
    if not tools:
        out.append(
            "_No published tools yet. Trial and publish reads, or install a reviewed write pack first._"
        )
    for tool in reads + writes:
        kind = "read" if tool.get("read_only") else "write"
        out.append(f"### `{tool['name']}` ({kind})")
        if tool.get("description"):
            out.append("")
            out.append(tool["description"])
        example = json.dumps(_example_args(tool.get("input_schema", {})), ensure_ascii=False)
        out.append("")
        out.append("```sh")
        if kind == "read":
            out.append(f"web2mcp call {root} {tool['name']} --args '{example}'")
        else:
            out.append(f"web2mcp call {root} {tool['name']} --args '{example}'            # preview")
            out.append(f"web2mcp call {root} {tool['name']} --args '{example}' --confirm  # send")
        out.append("```")
        out.append("")

    (root / "SKILL.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    return {
        "skill": str(root / "SKILL.md"),
        "tools": len(tools),
        "reads": len(reads),
        "writes": len(writes),
        "next": "Point a terminal agent (Claude Code, Codex, …) at this SKILL.md; it can then "
        "drive the app over the CLI, with the same write safety as the MCP server.",
    }
