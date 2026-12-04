"""Step 1 patcher for HANDOFF (branch: fix/architect-entity-extraction).

Run from the repository root:  python apply_step1.py

* adds backend/agents/text_utils.py (already provided next to this script)
* planner.py : normalizes the requirement at the entry of create_plan()
* architect.py: imports the normalizer, normalizes inside
  extract_model_field_contract(), and repairs mojibake in regex literals
  (only if it is actually present in the file)

Every edit asserts that its anchor exists exactly once, so it fails loudly
instead of silently patching the wrong place. Line endings are preserved.
"""

import sys
from pathlib import Path

ROOT = Path.cwd()
PLANNER = ROOT / "backend" / "agents" / "planner.py"
ARCHITECT = ROOT / "backend" / "agents" / "architect.py"
TEXT_UTILS = ROOT / "backend" / "agents" / "text_utils.py"

MOJIBAKE = {
    "\u00e2\u20ac\u00a2": "\\u2022",   # bullet
    "\u00e2\u20ac\u201d": "\\u2014",   # em dash
    "\u00e2\u20ac\u201c": "\\u2013",   # en dash
    "\u00ef\u00bc\u0161": "\\uff1a",   # full-width colon
}


def read(path: Path):
    raw = path.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    return raw.replace("\r\n", "\n"), crlf


def write(path: Path, text: str, crlf: bool):
    if crlf:
        text = text.replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8"))


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        sys.exit(f"ABORT: anchor for '{label}' found {count} times (need 1).")
    return text.replace(old, new)


def patch_planner():
    text, crlf = read(PLANNER)

    if "normalize_requirement_text" in text:
        print("planner.py already patched - skipped.")
        return

    text = replace_once(
        text,
        "from pydantic import BaseModel, Field, ValidationError\n",
        "from pydantic import BaseModel, Field, ValidationError\n\n"
        "from backend.agents.text_utils import normalize_requirement_text\n",
        "planner import",
    )
    text = replace_once(
        text,
        "    requirement = requirement.strip()\n",
        "    # Normalize pasted-text artifacts (exotic bullets, BOM, CRLF, ...)\n"
        "    # once, so every downstream agent sees the same clean requirement.\n"
        "    requirement = normalize_requirement_text(requirement).strip()\n",
        "create_plan strip",
    )
    write(PLANNER, text, crlf)
    print("planner.py patched.")


def patch_architect():
    text, crlf = read(ARCHITECT)

    if "normalize_requirement_text" in text:
        print("architect.py already patched - skipped.")
        return

    text = replace_once(
        text,
        "from backend.agents.planner import DevelopmentPlan, llm\n",
        "from backend.agents.planner import DevelopmentPlan, llm\n"
        "from backend.agents.text_utils import normalize_requirement_text\n",
        "architect import",
    )
    text = replace_once(
        text,
        '    requirement = getattr(plan, "source_requirement", "") or ""\n'
        '    constraints = getattr(plan, "explicit_constraints", []) or []\n',
        '    requirement = normalize_requirement_text(\n'
        '        getattr(plan, "source_requirement", "") or ""\n'
        '    )\n'
        '    constraints = getattr(plan, "explicit_constraints", []) or []\n',
        "extract_model_field_contract requirement",
    )

    fixed = 0
    for bad, good in MOJIBAKE.items():
        n = text.count(bad)
        if n:
            text = text.replace(bad, good)
            fixed += n
    print(f"architect.py patched (mojibake sequences repaired: {fixed}).")
    write(ARCHITECT, text, crlf)


def main():
    for path in (PLANNER, ARCHITECT, TEXT_UTILS):
        if not path.is_file():
            sys.exit(f"ABORT: missing {path}. Run from the repo root and "
                     "copy text_utils.py into backend/agents/ first.")
    patch_planner()
    patch_architect()
    print("Done. Now run: python -m unittest test_architect_extraction -v")


if __name__ == "__main__":
    main()
