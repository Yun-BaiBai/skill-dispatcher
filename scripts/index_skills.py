#!/usr/bin/env python3
"""skill-dispatcher indexer: find every installed skill and list what it does.

Pure Python 3 standard library (3.8+), zero dependencies.
On Windows run it with `python` or `py` instead of `python3`.

    python3 index_skills.py                 # scan the default skill dirs, print JSON
    python3 index_skills.py DIR [DIR ...]   # scan these dirs instead, print JSON
    python3 index_skills.py --write-index   # scan and write SKILLS-INDEX.md
    python3 index_skills.py --check         # is SKILLS-INDEX.md still up to date?
    python3 index_skills.py --list-default-roots

It only reads your skills and never changes a SKILL.md. The only files it ever
writes are SKILLS-INDEX.md, SKILLS-MAP.html and .skills-inventory.json, and
only with --write-index (into this skill's own folder, unless --out-dir says
otherwise).

What it handles:
- A repo with N SKILL.md files counts as N skills (sub-skills), not 1.
- Symlinks and Windows junctions directly in a skills dir are followed (each
  real directory once, so a library linked into several tools' skill dirs is
  listed once, see `linked_duplicates`). Links inside a skill or repo are
  never followed, so a repo cannot steer the scan elsewhere on the disk.
- UTF-8 with or without BOM, LF or CRLF line endings.
- Hidden dirs such as `.claude/skills` or `.system` are scanned; only VCS,
  dependency and cache dirs (.git, node_modules, ...) are skipped.
- No frontmatter description? The first paragraph of the body is used,
  marked `description_source: "body"`.
- Each skill gets a content fingerprint, so a rebuild reports which skills
  were added, removed or changed since last time.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".idea", ".vscode",
    ".next", ".cache",
}
MAX_READ = 256 * 1024
INDEX_NAME = "SKILLS-INDEX.md"
INVENTORY_NAME = ".skills-inventory.json"
MAP_NAME = "SKILLS-MAP.html"
MAP_TEMPLATE = os.path.join("assets", "skills-map.html")
MAP_PLACEHOLDER = "/*__SKILLS_DATA__*/null"
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
KEY_VALUE_RE = re.compile(r"^([A-Za-z0-9_-]+):[ \t]*(.*)$")
BLOCK_MARKERS = {">", "|", ">-", "|-", ">+", "|+"}


# ---------------------------------------------------------------- locations

def default_roots():
    """Global skill dirs of common agent tools. Dirs that do not exist are skipped later."""
    home = os.path.expanduser("~")
    roots = []
    for env, sub in (("CLAUDE_CONFIG_DIR", "skills"), ("CODEX_HOME", "skills")):
        if os.environ.get(env):
            roots.append(os.path.join(os.environ[env], sub))
    for rel in (
        ".agents/skills",
        ".claude/skills",
        ".codex/skills",
        ".gemini/skills",
        ".gemini/config/skills",
        ".cursor/skills",
        ".trae/skills",
        ".openclaw/skills",
        ".doubao/skills",
    ):
        roots.append(os.path.join(home, *rel.split("/")))
    seen, unique = set(), []
    for r in roots:
        key = os.path.normcase(os.path.abspath(r))
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def real(path):
    return os.path.normcase(os.path.realpath(path))


def is_skill_file(name):
    return name.lower() == "skill.md"


# ---------------------------------------------------------------- parsing

def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\"", "'"):
        inner = value[1:-1]
        if value[0] == "'":
            return inner.replace("''", "'")
        return inner.replace('\\"', '"')
    return value


def parse_frontmatter(text):
    """Parse the YAML frontmatter at the top of a SKILL.md.

    Minimal parser, no PyYAML: top-level `key: value`, quoted values, folded
    and literal blocks (`>` / `|`), values continued on indented lines (joined
    with spaces), and block lists (`- item` lines, returned as a list).
    Returns (dict, body_text).
    """
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    data, items = {}, {}
    current = None
    for line in m.group(1).splitlines():
        kv = KEY_VALUE_RE.match(line)
        stripped = line.strip()
        if kv and not line[:1].isspace():
            current = kv.group(1)
            val = kv.group(2).strip()
            data[current] = "" if val in BLOCK_MARKERS else val
        elif current is not None and (stripped.startswith("- ") or stripped == "-") and not data[current]:
            item = _unquote(stripped[1:])
            if item:
                items.setdefault(current, []).append(item)
        elif current is not None and line[:1].isspace():
            if stripped:
                data[current] = (data[current] + " " + stripped) if data[current] else stripped
        elif stripped and not stripped.startswith("#"):
            current = None
    out = {k: _unquote(v) for k, v in data.items()}
    for k, v in items.items():
        if not out.get(k):
            out[k] = v
    return out, text[m.end():]


KEYWORD_FIELDS = ("zh_name", "tags", "triggers", "keywords", "category")


def as_list(value):
    """A frontmatter value as a list of short strings (`[a, b]`, `a, b` or a YAML list)."""
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    value = (value or "").strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    if not value:
        return []
    parts = re.split(r"\s*[,，、]\s*", value) if re.search(r"[,，、]", value) else [value]
    return [_unquote(p) for p in parts if _unquote(p)]


def keywords_of(fm):
    seen, out = set(), []
    for field in KEYWORD_FIELDS:
        for k in as_list(fm.get(field)):
            if k.lower() not in seen:
                seen.add(k.lower())
                out.append(k)
    return out


def first_paragraph(body, limit=300):
    """First prose paragraph of the body; skips headings, code blocks, tables and HTML."""
    para, in_code = [], False
    for raw in body.splitlines():
        line = raw.strip()
        if line.startswith(("```", "~~~")):
            in_code = not in_code
            if para:
                break
            continue
        if in_code:
            continue
        if not line or line.startswith(("#", "|", "<", "---", "![", "[!")):
            if para:
                break
            continue
        para.append(line.lstrip("> ").strip())
    text = re.sub(r"\s+", " ", " ".join(p for p in para if p)).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def read_skill(path):
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_READ)
    except OSError as exc:
        print("warn: cannot read %s: %s" % (path, exc), file=sys.stderr)
        return None, None
    return raw.decode("utf-8-sig", errors="replace"), hashlib.sha256(raw).hexdigest()[:16]


# ---------------------------------------------------------------- scanning

# Windows reparse tag of a directory junction. Only junctions and symlinks
# count as links: OneDrive placeholders and other reparse points are files.
_IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003


def _is_link(entry):
    if entry.is_symlink():
        return True
    if os.name == "nt":
        try:
            return getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0) == _IO_REPARSE_TAG_MOUNT_POINT
        except OSError:
            return False
    return False


def find_skill_files(top, visited):
    """All SKILL.md under `top`, entering each real dir once.

    `top` itself may be a link (that is how shared libraries are wired into
    each tool's skills dir), but nothing inside it is followed: a link inside
    a repo could point at the whole disk, and a linked SKILL.md could point at
    a private file whose text would then land in the index.
    """
    found = []
    stack = [(top, real(top))]
    while stack:
        path, key = stack.pop()
        if key in visited:
            continue
        visited.add(key)
        try:
            entries = list(os.scandir(path))
        except OSError:
            continue
        for e in entries:
            if e.name in SKIP_DIRS:
                continue
            try:
                if _is_link(e):
                    continue
                if e.is_dir():
                    stack.append((e.path, os.path.join(key, os.path.normcase(e.name))))
                elif is_skill_file(e.name) and e.is_file():
                    found.append(e.path)
            except OSError:
                continue
    return sorted(found)


def make_entry(path, repo_dir, repo_name):
    text, fingerprint = read_skill(path)
    if text is None:
        return None
    fm, body = parse_frontmatter(text)
    rel = os.path.relpath(path, repo_dir)
    desc = fm.get("description", "")
    desc = " ".join(desc) if isinstance(desc, list) else desc.strip()
    zh_desc = fm.get("zh_description")
    if isinstance(zh_desc, str) and zh_desc.strip() and zh_desc.strip() not in desc:
        desc = (desc + " / " + zh_desc.strip()) if desc else zh_desc.strip()
    source = "frontmatter"
    if not desc:
        desc = first_paragraph(body)
        source = "body" if desc else "none"
    name = fm.get("name")
    return {
        "name": (name if isinstance(name, str) else "") or os.path.basename(os.path.dirname(os.path.abspath(path))) or repo_name,
        "repo": repo_name,
        "path": os.path.abspath(path),
        "relative_path": rel.replace(os.sep, "/"),
        "is_sub_skill": os.path.dirname(rel) not in ("", "."),
        "description": desc,
        "description_source": source,
        "keywords": keywords_of(fm),
        "fingerprint": fingerprint,
    }


class Scan:
    def __init__(self):
        self.visited = set()
        self.skills = []
        self.without = []
        self.linked_duplicates = []
        self.broken_links = []
        self.repo_count = 0

    def repo(self, path, name):
        if real(path) in self.visited:
            # Same folder already scanned through another path (symlink/junction).
            self.linked_duplicates.append(os.path.abspath(path))
            return
        self.repo_count += 1
        files = find_skill_files(path, self.visited)
        self.skills.extend(s for s in (make_entry(p, path, name) for p in files) if s)
        if not files:
            self.without.append(name)

    def root(self, root):
        try:
            entries = os.listdir(root)
        except OSError as exc:
            print("warn: cannot list %s: %s" % (root, exc), file=sys.stderr)
            return
        if any(is_skill_file(e) and os.path.isfile(os.path.join(root, e)) for e in entries):
            # The root itself is one skill (or one multi-skill repo).
            self.repo(root, os.path.basename(root.rstrip("\\/")))
            return
        for entry in sorted(entries):
            full = os.path.join(root, entry)
            if entry in SKIP_DIRS:
                continue
            if not os.path.exists(full):
                # Listed but unreachable: a symlink/junction whose target is gone.
                self.broken_links.append(os.path.abspath(full))
            elif os.path.isdir(full):
                self.repo(full, entry)


def _copy_rank(s):
    """Prefer the plainest path when the same file sits in several places."""
    parts = s["relative_path"].split("/")
    hidden = sum(1 for p in parts if p.startswith("."))
    return (hidden, len(parts), len(s["relative_path"]), s["path"].lower())


def merge_copies(skills):
    """Byte-identical SKILL.md files with the same name are one skill.

    Many repos ship the same skill under skills/, .claude/skills/, plugins/...
    Keep the plainest path and list the others under `copies`.
    """
    groups = {}
    for s in skills:
        groups.setdefault((s["name"], s["fingerprint"]), []).append(s)
    merged = []
    for group in groups.values():
        group.sort(key=_copy_rank)
        keep = dict(group[0], copies=[g["path"] for g in group[1:]])
        merged.append(keep)
    return merged


def build_inventory(roots):
    scan = Scan()
    scanned, missing = [], []
    for r in roots:
        absroot = os.path.abspath(os.path.expanduser(r))
        if os.path.isdir(absroot):
            scanned.append(absroot)
            scan.root(absroot)
        else:
            missing.append(absroot)
    skills = sorted(merge_copies(scan.skills), key=lambda s: (s["name"].lower(), s["repo"].lower(), s["relative_path"].lower()))
    names = {}
    for s in skills:
        names[s["name"]] = names.get(s["name"], 0) + 1
    return {
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "roots": scanned,
        "roots_missing": missing,
        "total_skills": len(skills),
        "total_repos": scan.repo_count,
        "sub_skills": sum(1 for s in skills if s["is_sub_skill"]),
        "merged_copies": sum(len(s["copies"]) for s in skills),
        "without_description": sum(1 for s in skills if s["description_source"] == "none"),
        "duplicate_names": {k: v for k, v in sorted(names.items()) if v > 1},
        "repos_without_skill_md": sorted(set(scan.without)),
        "linked_duplicates": scan.linked_duplicates,
        "broken_links": scan.broken_links,
        "skills": skills,
    }


# ---------------------------------------------------------------- compare

def _paths(s):
    return [os.path.normcase(p) for p in [s["path"]] + list(s.get("copies") or [])]


def compare(old, new):
    """Added / removed / changed skills. A skill is the same skill when any of
    its file paths (the kept one or a merged copy) is shared, so a new copy
    that changes which path is kept does not count as a change."""
    new_skills = new.get("skills", [])
    by_path = {}
    for i, s in enumerate(new_skills):
        for p in _paths(s):
            by_path.setdefault(p, i)
    matched, removed, changed = set(), [], []
    for o in old.get("skills", []):
        hit = next((by_path[p] for p in _paths(o) if p in by_path), None)
        if hit is None:
            removed.append(o)
            continue
        matched.add(hit)
        if o.get("fingerprint") != new_skills[hit].get("fingerprint"):
            changed.append(new_skills[hit])
    added = [s for i, s in enumerate(new_skills) if i not in matched]

    def brief(xs):
        return sorted(({"name": s["name"], "repo": s["repo"], "path": s["path"]} for s in xs),
                      key=lambda d: (d["name"].lower(), d["path"]))

    return {"added": brief(added), "removed": brief(removed), "changed": brief(changed)}


# ---------------------------------------------------------------- markdown

def _cell(text, limit=160):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text.replace("|", "\\|")


def render_markdown(inv, changes=None):
    out = [
        "# 技能索引 / Skills Index",
        "",
        "> 由 skill-dispatcher 的 `scripts/index_skills.py --write-index` 自动生成。请勿手改，重建时会整份覆盖。",
        "> 人话标签、触发词和实战记录写在同目录的 `SKILLS-NOTES.md`，那份不会被覆盖。",
        "",
        "- 生成时间：%s" % inv["generated_at"],
        "- 扫描目录：%s" % ("、".join("`%s`" % r for r in inv["roots"]) or "（无）"),
        "- 技能总数：%d（来自 %d 个文件夹，其中子技能 %d 个）"
        % (inv["total_skills"], inv["total_repos"], inv["sub_skills"]),
    ]
    if inv["merged_copies"]:
        out.append("- 内容完全相同的重复拷贝：%d 份，已合并（同一个技能在仓库里放了好几处）" % inv["merged_copies"])
    if inv["without_description"]:
        out.append("- 完全没有说明的技能：%d 个（用途栏标“需读正文”）" % inv["without_description"])
    if inv["duplicate_names"]:
        out.append("- 同名技能：%s" % "、".join("%s ×%d" % kv for kv in inv["duplicate_names"].items()))
    if inv["repos_without_skill_md"]:
        out.append("- 没找到 SKILL.md 的文件夹（可能没装好）：%s" % "、".join(inv["repos_without_skill_md"]))
    if inv["broken_links"]:
        out.append("- 断掉的链接（指向的文件夹已不存在）：%s" % "、".join("`%s`" % b for b in inv["broken_links"]))
    if changes is not None:
        for label, k in (("本次新增", "added"), ("本次移除", "removed"), ("本次内容有变", "changed")):
            names = "、".join(x["name"] for x in changes[k][:20]) or "无"
            if len(changes[k]) > 20:
                names += " ……另有 %d 个，见 %s" % (len(changes[k]) - 20, INVENTORY_NAME)
            out.append("- %s：%s" % (label, names))
    out += [
        "",
        "## 总表",
        "",
        "用途栏是技能作者自己写的说明原文；标 *正文* 的取自 SKILL.md 正文第一段。关键词取自作者写的中文名、标签和触发词（没有就空着）。",
        "",
        "| 技能 | 来源 | 用途 | 关键词 |",
        "| --- | --- | --- | --- |",
    ]
    for s in inv["skills"]:
        if s["description_source"] == "none":
            cell = "（无说明，需读正文）"
        elif s["description_source"] == "body":
            cell = "*正文*：" + _cell(s["description"], 240)
        else:
            cell = _cell(s["description"], 240)
        sub = os.path.dirname(s["relative_path"])
        repo = "%s/%s" % (s["repo"], sub) if sub else s["repo"]
        kw = _cell("、".join(s.get("keywords", [])), 80)
        out.append("| %s | %s | %s | %s |" % (_cell(s["name"], 60), _cell(repo, 60), cell, kw))
    out += ["", "## 路径", "", "用到某个技能时，按这里的路径读它的 SKILL.md 全文。", ""]
    out += ["- %s：`%s`" % (s["name"], s["path"]) for s in inv["skills"]]
    out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- html map

def render_map(inv, template_text):
    """Fill the skills-map template with a trimmed copy of the inventory."""
    keep = ("name", "repo", "path", "relative_path", "description", "description_source", "keywords")
    data = {
        "generated_at": inv["generated_at"],
        "roots": inv["roots"],
        "duplicate_names": inv["duplicate_names"],
        "repos_without_skill_md": inv["repos_without_skill_md"],
        "broken_links": inv["broken_links"],
        "skills": [dict({k: s.get(k) for k in keep}, copies=len(s.get("copies", []))) for s in inv["skills"]],
    }
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # No "<" may reach the <script> element at all: "</script>" would close it
    # early and "<!--<script>" would keep it from ever closing. "<" only occurs
    # inside JSON strings, where the < escape means the same character.
    blob = blob.replace("<", "\\u003c")
    if MAP_PLACEHOLDER not in template_text:
        raise ValueError("map template has no data placeholder")
    return template_text.replace(MAP_PLACEHOLDER, blob, 1)


def write_map(inv, out_dir):
    """Write SKILLS-MAP.html next to the index. Returns its path, or None if the template is missing."""
    template = os.path.join(SKILL_DIR, MAP_TEMPLATE)
    try:
        with open(template, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        print("warn: 找不到 %s，跳过技能地图" % template, file=sys.stderr)
        return None
    path = os.path.join(out_dir, MAP_NAME)
    write_text(path, render_map(inv, text))
    return path


# ---------------------------------------------------------------- commands

def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def print_changes(changes):
    for label, key in (("新增", "added"), ("移除", "removed"), ("内容有变", "changed")):
        items = changes[key]
        names = "、".join(x["name"] for x in items[:20])
        print("%s %d 个%s" % (label, len(items), "：" + names if items else ""))
        if len(items) > 20:
            print("  ……另有 %d 个，完整名单见 %s" % (len(items) - 20, INVENTORY_NAME))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Find every installed skill (SKILL.md) and list what it does. Read-only unless --write-index.")
    ap.add_argument("roots", nargs="*",
                    help="skill dirs to scan (default: the standard dirs of common agent tools, "
                         "plus any dirs scanned last time)")
    ap.add_argument("--write-index", action="store_true",
                    help="write %s, %s and %s, and report what changed since last time"
                         % (INDEX_NAME, MAP_NAME, INVENTORY_NAME))
    ap.add_argument("--check", action="store_true",
                    help="only say whether the saved index is out of date (exit code 1 if it is)")
    ap.add_argument("--out-dir", default=SKILL_DIR, help="where the index files live (default: this skill's folder)")
    ap.add_argument("--only", action="store_true",
                    help="with --write-index/--check: scan exactly the given dirs, without the default and saved ones")
    ap.add_argument("--list-default-roots", action="store_true", help="print the default dirs and whether they exist")
    args = ap.parse_args(argv)

    if args.list_default_roots:
        for r in default_roots():
            print("%s %s" % ("[有]" if os.path.isdir(r) else "[无]", r))
        return 0

    inv_path = os.path.join(args.out_dir, INVENTORY_NAME)
    old = load_json(inv_path) if (args.write_index or args.check) else None

    index_mode = args.write_index or args.check
    if args.roots and (args.only or not index_mode):
        candidates = args.roots                 # exactly what was asked for
    elif index_mode:
        # Index and check always cover the same set: the standard dirs, every
        # dir scanned before, and any dir given now. So a dir added once stays.
        candidates = default_roots() + ((old or {}).get("roots") or []) + args.roots
    else:
        candidates = default_roots()
    roots, seen = [], set()
    for r in candidates:
        key = os.path.normcase(os.path.abspath(os.path.expanduser(r)))
        if key not in seen:
            seen.add(key)
            roots.append(r)

    inv = build_inventory(roots)
    if not inv["roots"]:
        print("没找到任何技能目录。试过：", file=sys.stderr)
        for r in inv["roots_missing"]:
            print("  " + r, file=sys.stderr)
        print("请把技能目录当参数传进来，例如：python index_skills.py <你的技能目录>", file=sys.stderr)
        return 2

    if args.check:
        if old is None:
            print("还没有索引。运行 --write-index 生成。")
            return 1
        changes = compare(old, inv)
        print("索引生成于 %s，记录了 %d 个技能。" % (old.get("generated_at", "?"), old.get("total_skills", 0)))
        if any(changes.values()):
            print("索引已过期：")
            print_changes(changes)
            print("运行 --write-index 重建。")
            return 1
        print("索引是最新的。")
        return 0

    if args.write_index:
        changes = compare(old, inv) if old else None
        try:
            os.makedirs(args.out_dir, exist_ok=True)
            write_text(os.path.join(args.out_dir, INDEX_NAME), render_markdown(inv, changes))
            write_text(inv_path, json.dumps(dict(inv, changes=changes), ensure_ascii=False, indent=2) + "\n")
            map_path = write_map(inv, args.out_dir)
        except OSError as exc:
            print("写不进索引文件夹：%s" % args.out_dir, file=sys.stderr)
            print("原因：%s" % exc, file=sys.stderr)
            print("这个文件夹可能是只读的。可以给它加上写权限，或者用 --out-dir 换一个能写的文件夹。", file=sys.stderr)
            return 2
        print("已写入 %s" % os.path.join(args.out_dir, INDEX_NAME))
        if map_path:
            print("技能地图：%s（双击用浏览器打开）" % map_path)
        print("共 %d 个技能，扫描了：%s" % (inv["total_skills"], "、".join(inv["roots"])))
        if inv["duplicate_names"]:
            dups = list(inv["duplicate_names"])
            print("同名技能 %d 组：%s%s" % (len(dups), "、".join(dups[:10]), " ……" if len(dups) > 10 else ""))
        if inv["repos_without_skill_md"]:
            print("没找到 SKILL.md 的文件夹：%s" % "、".join(inv["repos_without_skill_md"]))
        for b in inv["broken_links"]:
            print("断掉的链接：%s" % b)
        if changes is None:
            print("首次生成。")
        else:
            print_changes(changes)
        return 0

    print(json.dumps(inv, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
