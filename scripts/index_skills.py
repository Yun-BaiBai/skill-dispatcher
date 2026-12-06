#!/usr/bin/env python3
"""skill-dispatcher indexer — enumerate SKILL.md files under given skills roots.

Pure Python 3 standard library, zero dependencies. Walks each root directory
recursively, finds every SKILL.md (including sub-skills inside multi-skill
repos), extracts frontmatter name/description, and prints a JSON inventory
to stdout. Diagnostics go to stderr so stdout stays pure JSON.

Usage:
    python3 index_skills.py <dir> [<dir> ...]

Output JSON:
    {
      "roots": [...],
      "total_skills": <int>,
      "total_repos": <int>,
      "repos_without_skill_md": [<top-level dir names with no SKILL.md>],
      "skills": [
        {
          "name": <frontmatter name, or parent dir name as fallback>,
          "repo": <top-level dir directly under the scanned root>,
          "path": <absolute path to SKILL.md>,
          "relative_path": <path relative to the repo dir>,
          "is_sub_skill": <true when SKILL.md lives in a subdir of the repo>,
          "description": <frontmatter description, may be empty>
        }, ...
      ]
    }

Notes:
- A repo with N SKILL.md files counts as N skills, not 1.
- Hidden dirs (.git, .venv, ...) and node_modules are skipped.
- Symlinked dirs are not followed (no loop risk).
- Never writes anything; read-only.
"""

import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv"}

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", re.S)
KEY_VALUE_RE = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$")


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\"", "'"):
        return value[1:-1]
    return value


def parse_frontmatter(text):
    """Parse the YAML frontmatter block at the top of a SKILL.md.

    Minimal hand-rolled parser (no PyYAML): handles `key: value`,
    quoted values, and folded/literal blocks (`>` / `|`) by joining
    the following indented lines. Returns a dict; empty when absent.
    """
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}
    data = {}
    current_key = None
    folded = False
    for line in m.group(1).splitlines():
        kv = KEY_VALUE_RE.match(line)
        if kv and not line.startswith((" ", "\t")):
            key = kv.group(1).strip()
            val = kv.group(2).strip()
            if val in (">", "|", ">-", "|-", ">+", "|+"):
                data[key] = ""
                folded = True
            else:
                data[key] = _unquote(val)
                folded = False
            current_key = key
        elif current_key is not None and line.startswith((" ", "\t")):
            # Indented continuation: part of a folded block, or a
            # multi-line value. Join with a space.
            piece = line.strip()
            if piece:
                if data.get(current_key):
                    data[current_key] += " " + piece
                else:
                    data[current_key] = piece
            folded = False
        else:
            current_key = None
            folded = False
    return data


def read_skill_md(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(65536)
    except OSError as exc:
        print("warn: cannot read %s: %s" % (path, exc), file=sys.stderr)
        return None


def scan_repo(repo_path, repo_name):
    """Return (skills, found_any) for one top-level repo directory."""
    found = []
    for dirpath, dirnames, filenames in os.walk(repo_path, followlinks=False):
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            if fn.lower() == "skill.md":
                found.append(os.path.join(dirpath, fn))
    skills = []
    for path in sorted(found):
        rel = os.path.relpath(path, repo_path)
        parent = os.path.dirname(rel)
        is_sub = parent not in ("", ".")
        text = read_skill_md(path)
        if text is None:
            continue
        fm = parse_frontmatter(text)
        name = fm.get("name") or os.path.basename(os.path.dirname(path)) or repo_name
        skills.append({
            "name": name,
            "repo": repo_name,
            "path": os.path.abspath(path),
            "relative_path": rel,
            "is_sub_skill": is_sub,
            "description": fm.get("description", ""),
        })
    return skills, bool(found)


def scan_root(root):
    """Scan one root dir. Returns (skills, repos_without_skill_md, repo_count)."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        print("warn: not a directory, skipped: %s" % root, file=sys.stderr)
        return [], [], 0
    # If the root itself is a single skill (SKILL.md at its top level),
    # treat it as one repo named after the dir.
    if os.path.isfile(os.path.join(root, "SKILL.md")):
        skills, found = scan_repo(root, os.path.basename(root))
        return skills, [] if found else [os.path.basename(root)], 1
    skills_all = []
    repos_without = []
    repo_count = 0
    try:
        entries = sorted(os.listdir(root))
    except OSError as exc:
        print("warn: cannot list %s: %s" % (root, exc), file=sys.stderr)
        return [], [], 0
    for entry in entries:
        full = os.path.join(root, entry)
        if not os.path.isdir(full) or entry.startswith("."):
            continue
        if os.path.islink(full):
            continue
        repo_count += 1
        skills, found = scan_repo(full, entry)
        skills_all.extend(skills)
        if not found:
            repos_without.append(entry)
    return skills_all, repos_without, repo_count


def main(argv):
    roots = argv[1:]
    if not roots:
        print("usage: index_skills.py <dir> [<dir> ...]", file=sys.stderr)
        return 2
    all_skills = []
    all_without = []
    total_repos = 0
    for root in roots:
        skills, without, count = scan_root(root)
        all_skills.extend(skills)
        all_without.extend(without)
        total_repos += count
    all_skills.sort(key=lambda s: (s["repo"].lower(), s["relative_path"].lower()))
    inventory = {
        "roots": [os.path.abspath(r) for r in roots],
        "total_skills": len(all_skills),
        "total_repos": total_repos,
        "repos_without_skill_md": sorted(all_without),
        "skills": all_skills,
    }
    print(json.dumps(inventory, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
