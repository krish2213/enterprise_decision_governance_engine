"""Find environment variable names in the app code and in the docs."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE_DIRS = ("edge", "rag", "scripts")
_NAME = re.compile(r"^[A-Z][A-Z0-9]*_[A-Z0-9_]+$")
# Upper-snake-case strings in the code that are not environment variables.
NOT_ENV = {
    "EDGE_REPO",  # Flask app.config key (test injection)
    "MAX_CONTENT_LENGTH",  # Flask app.config key
    "RETRIEVAL_DOCUMENT",  # Gemini embedding task type
    "RETRIEVAL_QUERY",  # Gemini embedding task type
}


def code_files() -> list[Path]:
    files = list(ROOT.glob("*.py"))
    for d in CODE_DIRS:
        files += list((ROOT / d).rglob("*.py"))
    return files


def names_in_code() -> dict[str, set[str]]:
    """{name: {files}} for every upper-snake-case string literal in the app code."""
    found: dict[str, set[str]] = {}
    for path in code_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _NAME.match(node.value) and node.value not in NOT_ENV:
                    found.setdefault(node.value, set()).add(path.relative_to(ROOT).as_posix())
    return found


def names_in_env_example() -> set[str]:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"^([A-Z][A-Z0-9_]+)=", text, flags=re.M))


def documented() -> dict[str, str]:
    """{name: required column} from the tables in docs/configuration.md."""
    text = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([A-Z][A-Z0-9_]+)` \| ([^|]+) \|", text, flags=re.M)
    return {name: required.strip() for name, required in rows}
