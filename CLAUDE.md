# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Repo Is

A teaching repo: 17 progressive lessons (s01..s17) that rebuild Claude Code's agent harness one mechanism at a time. Each chapter folder holds `README.md` (English, canonical), `README.zh.md`, `README.ja.md`, and a standalone runnable `code.py`.

Two tracks coexist — never mix their chapter numbers (mapping table in README.md):

- Root `s01_*` .. `s17_*` — the current, canonical course. All changes target these.
- `agents/` + `docs/` — legacy 12-lesson track kept for old links. Do not modify.

## Commands

```sh
# Run a chapter (needs .env with ANTHROPIC_API_KEY / MODEL_ID; see .env.example)
python s01_agent_loop/code.py

# Tests — offline, no API key needed (they inject fake keys, never call the API)
pytest tests/
pytest tests/test_task_system.py                 # one file
pytest tests/test_task_system.py::test_name      # one test

# Web platform (Next.js, content extracted from the course)
cd web && npm install && npm run dev             # http://localhost:3000
```

Dependencies: `pip install -r requirements.txt` (anthropic, python-dotenv, pyyaml). A local uv venv lives in `c/` (self-ignoring via `c/.gitignore`); use `c/bin/python` if the system python lacks deps.

## Chapter Anatomy & Invariants

- `code.py` is a standalone script, not a package module. Tests import it via `importlib.util.spec_from_file_location` — chapters have no `__init__.py`.
- Three-language sync is mandatory: any change to a chapter's `code.py` or README must be reflected in all three language READMEs with identical code blocks. `tests/test_chapter_readmes.py` enforces: exactly 17 chapters, the nav line `[English](README.md) · [中文](README.zh.md) · [日本語](README.ja.md)` on line 3 of every README, and `code.py` compiling on Python 3.11.
- Teaching code stays deliberately minimal (see CONTRIBUTING.md): no production hardening, defensive parsing, or extra abstraction. A simplification that looks like a bug is usually intentional — flag it, don't silently "fix" it.
- Runtime state dirs written by agent code during tests (`.tasks/`, `.teams/`, `.mailboxes/`, `.worktrees/`, `.scheduled_tasks.json`, ...) are gitignored artifacts; safe to delete.
- `skills/` holds skill files loaded by s07's SkillLoader. `backend/` is a legacy sample app (refactor exercise target), not part of the course runtime. `web/` content is generated from the course via `web/scripts/extract-content.ts`.

## Rebuild 学习模式（本仓库对用户的核心用途）

用户已完成全书通读（Phase 1），现在处于 Phase 2：**从记忆重写精选章节**。目标是内化 harness 设计——产出是用户的能力，不是代码。这份契约约束 Claude 在 rebuild 会话中的行为。

- 重写位置：`rebuild/sXX_<name>/code.py`，对照原版 `sXX_<name>/code.py`。`rebuild/`只在 `rebuild` 分支提交，练习代码不会混进任何上游 PR。
- 每章必须产出两份文档（与 code.py 同目录）：
  - `API_NOTES.md`：**过程中**随时记录——API 格式与接口契约、loop / 工具的标准做法、思考和踩坑。用户可请 Claude 代笔或补充。
  - `NOTES.md`：**章末**复盘——遇到的问题、怎么解决的、收获总结。必须用户亲自写，Claude 不代写。格式为：
```
# sXX_<name> · 章末复盘

## 遇到的问题

## 怎么解决的

## 收获总结
```
- 完成标准：核心实现跑通 + 验收测试通过 + 两份文档就位。变体不是过关条件。
- 精选章节（按序）：✅ s01 agent loop（2026-08-25 完成）→ ✅ s02 tool use → ✅ s03+s04 hooks → ✅ s05 todo write（2026-08-28 完成）→ s06 subagent（当前）→ s08 context compact → s10 task system → s13 agent teams。
- 基线规则（与原教程的分歧）：每章 rebuild 基于**上一期 rebuild 的代码**累积（如 s06 基于 rebuild/s05，含 todo_write + reminder），而不是原教程的章节基线（原版 s06 基于 s03/s04，无 todo）。由此产生的、原版没有的设计问题（如"子代理是否共享 TODO 单例"）记录在该章 API_NOTES.md。

### 对 Claude 的行为约束

**核心原则：生成环节去 AI 化，反馈环节重度 AI 化。**

- **不代写核心控制流**：agent loop、tool dispatch、todo 状态机、subagent 上下文隔离、compaction 策略、任务依赖图、团队协作协议。这些代码的第一行必须出自用户之手。除非用户明确说"这一环我放弃，你来写"，否则只给思路不给代码。
- **可以做**：概念问答（README 层面的原理）、API/SDK 语法与工具链帮助、环境配置、外围胶水代码（tool schema JSON、参数格式）的提示。
- **脚手架语言**：code.py 里的引导注释/问题、API_NOTES.md 等 Claude 产出的说明性文字用中文写，只保留必要英文术语（API 名、字段名、marker 等）。
- **卡住求助时**：给一句话提示或反问，不给代码。API 用法错误（参数名、返回结构）可以直接答。
- **脚手架引导问题只问不答**：问题里不嵌提示或答案（函数名、参数、兜底值、原版做法等都不给），答案由用户自己写。验收测试需要固定的接口名除外（那是契约，不是提示）。
- **Debug 分工**：API 用法错 → 直接帮；逻辑错（loop 不终止、状态没更新）→ 让用户自己定位，可帮忙验证假设。
- 用户写完一章后，按请求执行两类任务：
  1. **结构化对比**：diff `rebuild/sXX/code.py` 与原版，列出 (1) 漏掉的 edge case (2) 多写的防御/抽象 (3) 设计不同的点及各自 trade-off。不重写用户代码。
  2. **变体推荐（可选）**：基于该章机制推荐 2-4 个变体，分两档标注：**原理契合型**——改动触及本章机制的核心、能验证是否真懂，推荐做；**锦上添花型**——特判或 UX 修补，对理解无增益，可跳过。做哪些由用户决定。
