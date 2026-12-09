# 重建索引（skill-dispatcher 参考）

用户说"重建技能索引"、刚装或删了技能、`--check` 报过期、索引超过一周没更新，或者 `<本目录>` 里还没有 `SKILLS-INDEX.md` 时读这份。

## 步骤

1. 运行（先试 `python3`，不行换 `python`，Windows 上还可以用 `py`）：
   ```bash
   python3 <本目录>/scripts/index_skills.py --write-index
   ```
   脚本会重写 `SKILLS-INDEX.md` 和 `SKILLS-LIBRARY.html`，打印本次新增、移除、内容有变的技能。
   它还会读本机 Claude Code、Codex、Antigravity 的对话记录，统计每个技能在几段对话里用过（只记次数和日期，不存对话内容）。用户不想统计时加 `--no-usage`。
2. 用一两句告诉用户：一共多少技能，新增和移除了哪些；并告诉用户可以双击 `SKILLS-LIBRARY.html` 在浏览器里查看所有技能（第一次建索引时一定要提）。
   脚本报了"没找到 SKILL.md 的文件夹"或"断掉的链接"，提醒用户这些技能可能没装好、链接失效，现在用不了。
3. 补笔记（只补需要的，不用一次补完）：新增或内容有变的技能里，说明写着"需读正文"、标了 *正文*、或者含糊看不出用途的，`--peek` 或读它的 SKILL.md，在 `SKILLS-NOTES.md` 写一行人话用途（格式见 `reference/notes.md`）。说明本身清楚的不用补。
4. 移除的技能，在 `SKILLS-NOTES.md` 里把它那一节标成"（已卸载）"，不要删掉，用户可能会重装。

## 扫描哪些目录

不带目录参数时，脚本扫描各工具的标准技能目录：`~/.claude/skills`、`~/.agents/skills`、`~/.codex/skills`、`~/.gemini/skills`、`~/.gemini/config/skills`、`~/.cursor/skills`、`~/.trae/skills`、`~/.openclaw/skills`、`~/.doubao/skills`，以及 `CLAUDE_CONFIG_DIR`、`CODEX_HOME` 指向的位置，外加上次扫过的自定义目录。

用户另有技能目录时，把目录作为参数传进去，以后重建会自动带上：
```bash
python3 <本目录>/scripts/index_skills.py --write-index D:/my-skills
```

`python3 <本目录>/scripts/index_skills.py --check` 只检查索引是否过期（过期时退出码为 1），拿不准索引新不新时先跑它。

## 文件

都在 `<本目录>`（分发员自己的 SKILL.md 所在的文件夹）：

| 文件 | 谁写 | 内容 |
| --- | --- | --- |
| `SKILLS-INDEX.md` | 脚本，**不要手改** | 全部技能的名字、来源、说明、关键词、用过几次、路径。不要整份读进上下文，用 `--find` |
| `SKILLS-LIBRARY.html` | 脚本 | 给用户看的技能库 |
| `SKILLS-NOTES.md` | 你 | 人话用途、首选、实战记录，重建时不会被覆盖 |
| `.skills-inventory.json` | 脚本 | 机器用的清单，`--find`、`--peek`、`--check` 读它 |

## 没有 Python 时

扫描得你手动做：列出上面那些标准目录里的文件夹，找到每个 `SKILL.md`，读它开头的 `name` 和 `description`，按 `SKILLS-INDEX.md` 的格式写总表。这样慢很多，也费上下文，建议用户装 Python 3。
