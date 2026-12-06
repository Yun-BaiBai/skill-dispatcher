# Skill Dispatcher（技能分发员）

> 你装了很多技能，干活时却想不起用哪个，这个 skill 就是解决这个问题的。
> 它先把你库里所有技能都读一遍，弄清每个到底会什么，写成一张索引；
> 以后每个任务来了，先查索引再动手，该调的技能一个不漏。
> 召回优先：宁可多调一个可能有用的，也不漏掉一个好用的。

## 解决什么问题

- 技能越装越多，真正用到的没几个，大量技能闲置。
- 用量统计只能告诉你过去用过什么，告诉不了你“没用过的好东西”。
- 现有的找技能工具要么是向外找新技能（find-skills），要么是为了省 token
  尽量少装（agent-token-saver-skill-router），没有一个是“把已装的好技能
  都调出来”这个方向的。

## 安装（3 步）

### 1. 把文件夹拷进全局 skills 目录

按你用的工具选一个（下面是常见位置，拷到其中一个就行）：

| 工具 | 全局 skills 目录 |
| --- | --- |
| Claude Code | `~/.claude/skills/skill-dispatcher/` |
| Codex / 通用 Agents | `~/.agents/skills/skill-dispatcher/` |
| Codex（另一位置） | `~/.codex/skills/skill-dispatcher/` |
| Antigravity | `~/.gemini/config/skills/skill-dispatcher/` |
| Cursor | `~/.cursor/skills/skill-dispatcher/` |
| Trae / OpenClaw / 豆包工作 | `~/.trae/skills/`、`~/.openclaw/skills/`、`~/.doubao/skills/` 下同名文件夹 |

拷完确认里面有 `SKILL.md`、`README.md`、`scripts/index_skills.py`。

### 2. 加一行路由规矩（最关键的一步）

在你的 agent 配置里加一行（`AGENTS.md` 或系统提示词）：

```text
接到任务先让 skill-dispatcher 按索引检索，命中就读对应 SKILL.md 再动手。
```

**这行不加，skill 装了也白装。** 没有任何 skill 能强迫自己被运行，
agent 只会在两种情况下想起分发员：一是配置里写了这行规矩，二是任务描述
撞上了它的 description。路由规矩是唯一可靠的触发方式。

### 3. 首次重建索引

在对话里对你的 agent 说一句话：

```text
重建技能索引
```

agent 会扫描你的技能库、通读每个 SKILL.md、打标签，生成
`SKILLS-INDEX.md`。第一次要花一点时间（几十个技能大约十几分钟），
以后只重建变化的部分。

## 日常怎么用

- **不用你管**：有了路由规矩，每个任务 agent 会先查索引再动手，
  汇报时会说用了哪几个技能、为什么选它们。
- **想查自己装了什么**：问一句“我的技能库里都有什么”或“这个任务该用哪个技能”，
  agent 直接查索引回答。
- **装了新技能 / 删了旧技能**：说一句“重建技能索引”，不然分发按的是旧名单。

## 索引脚本（可选，但推荐）

`scripts/index_skills.py` 是纯 Python 3 标准库写的机械扫描工具，
零依赖，只读不写。它走一遍你指定的技能目录，找出所有 SKILL.md
（多技能仓库里的子技能也分别算），输出一份 JSON 清单。
agent 用这份清单枚举，不用把文件列表全塞进上下文。

```bash
python3 scripts/index_skills.py ~/.agents/skills ~/.claude/skills
python3 scripts/index_skills.py D:/AgentHub/skill-src   # Windows 示例
```

没有 Python 3 也能用这个 skill，只是扫描那步得 agent 手动做，会慢一些。

## 诚实限制

- 分发员**不能保证**每次都找对技能：匹配靠触发词加判断，触发词没覆盖到的任务可能漏掉。漏掉时 agent 会直接做，并告诉你这次没用技能。
- 索引是快照，不是实时的：装了新技能不重建索引，分发员就不知道它存在。
- 它不替你判断技能质量：一个技能写得好不好、有没有 bug，得你自己用过才知道；
  分发员只负责“这个技能是干什么的、什么时候该用它”。
- 它不改任何第三方技能文件：索引只写在分发员自己的 `SKILLS-INDEX.md` 里。

## 文件结构

```text
skill-dispatcher/
├── SKILL.md                  # skill 本体：工作流、规则、索引格式
├── README.md                 # 本文件：安装与使用说明
├── SKILLS-INDEX.md           # 索引（首次重建后生成，各人各不相同，不随 skill 分发）
└── scripts/
    └── index_skills.py       # 机械扫描脚本（Python 3 标准库，零依赖，只读）
```

## 版本

- v0.1.0（2026-12-07）：首版。扫描、通读、打标签、写索引、分发五步工作流；
  索引脚本；多技能任务按阶段分发；实战记录反馈。
