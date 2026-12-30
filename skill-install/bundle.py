"""Assemble explicitly ordered, dependency-free Python snippets for SKILL.md."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "registration"
MODULES = (
    "records",
    "providers",
    "protection",
    "receipts",
    "interface",
    "profile",
    "adapters",
    "sessions",
    "submission",
    "workflow",
    "cli",
)


def bundle(modules=MODULES):
    imports = set()
    blocks = []
    included = set()
    for name in modules:
        source = (ROOT / f"{name}.py").read_text(encoding="utf8")
        lines = source.splitlines(keepends=True)
        for node in ast.parse(source).body:
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.ImportFrom) and node.level:
                if node.module not in included or any(
                    alias.asname for alias in node.names
                ):
                    raise ValueError(f"Unsupported local import in {name}")
            else:
                imports.add(ast.get_source_segment(source, node))
            for index in range(node.lineno - 1, node.end_lineno):
                lines[index] = ""
        included.add(name)
        blocks.append("# " + name + "\n" + "".join(lines).strip())
    result = "\n".join(sorted(imports)) + "\n\n\n" + "\n\n\n".join(blocks) + "\n"
    compile(result, "<ai-event-radar>", "exec")
    return result
