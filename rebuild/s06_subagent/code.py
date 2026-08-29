#!/usr/bin/env python3
"""
s06 subagent -- rebuild from memory.

DIVERGENCE FROM THE COURSE: the original s06 builds on s03/s04 (no todo). This rebuild builds on rebuild/s05_todo_write -- each chapter accumulates on top of the previous rebuild, so todo_write + the reminder mechanism stay in the baseline. (Recorded in API_NOTES.md and the project CLAUDE.md.)

This chapter adds ONE new tool -- task -- that runs a SECOND agent loop with a fresh message list. The two loops share the working directory, but only the subagent's final text comes back to the parent as the tool_result.

    Parent agent                    Subagent
    +------------------+            +------------------+
    | messages=[...]   |   task     | messages=[prompt]|
    | tool: task       | ---------> | own agent loop   |
    | tool_result      | <--------- | base tools only  |
    +------------------+            | final text       |
                                    +------------------+

The subagent has NO task tool -- it cannot delegate again.

Acceptance interface (test_subagent.py checks these exact names):
    run_subagent(prompt: str) -> str  -- the task tool handler; turn cap 30
    SUB_SYSTEM                        -- subagent system prompt
    SUB_TOOLS / SUB_HANDLERS          -- subagent set, MUST exclude "task"
    TOOLS / TOOL_HANDLERS             -- parent set, includes "task"
    agent_loop(messages)              -- parent loop, signature unchanged
    HOOKS                             -- subagent tool calls must still pass through PreToolUse / PostToolUse

Builds on rebuild/s05_todo_write (your own code, carried over unchanged below).
"""

import os
import subprocess
from pathlib import Path
import ast
import json
from typing import List

try:
    import readline
    readline.parse_and_bind('set bind-tty-special-chars off')
    readline.parse_and_bind('set input-meta on')
    readline.parse_and_bind('set output-meta on')
    readline.parse_and_bind('set convert-meta off')
except ImportError:
    pass

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=True)

if os.getenv("ANTHROPIC_BASE_URL"):
    os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

WORKDIR = Path.cwd()
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]

SYSTEM = f"You are a assistant working in {WORKDIR}. Your task is to use the provided tools to answer the user's questions and help for the user's work. For a complex / multi-step task, plan before executing."

SUB_SYSTEM = f"You are a subagent assistant working in {WORKDIR}. Your task is to solve the provided task."

SUB_MAX_TURN = 30


# ---- From rebuild/s02: tool implementations (your code, unchanged) ----

def run_bash(command: str) -> str:
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=WORKDIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        output = (result.stdout + result.stderr).strip()
        return output[:50000] if output else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout"
    except (FileNotFoundError, OSError) as e:
        return f"Error: {e}"

def safe_path(path: str) -> Path:
    """From rebuild/s02: resolve a path and keep it inside WORKDIR."""
    path = Path(path)
    path = WORKDIR / path
    abs_path = path.resolve()
    if abs_path.is_relative_to(WORKDIR):
        return abs_path
    else:
        raise ValueError(f"Invalid path (out of workdir '{WORKDIR}', or not exist)")

def run_read(path: str, limit: int | None = None) -> str:
    """From rebuild/s02: read a file through safe_path."""
    try:
        file_path = safe_path(path)
        content = file_path.read_text()
        if limit is not None:
            lines = content.splitlines()
            if (len(lines) <= limit):
                return content
            else:
                more = len(lines) - limit
                lines = lines[:limit]
                lines.append(f"{more} more lines")
                return "\n".join(lines)
        else:
            return content
    except Exception as e:
        return f"Error: {e}"

def run_write(path: str, content: str) -> str:
    """From rebuild/s02: write content through safe_path."""
    try:
        file_path = safe_path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content)
        return f"Wrote {len(content)} bytes to {path}"
    except Exception as e:
        return f"Error: {e}"

def run_edit(path: str, old_text: str, new_text: str) -> str:
    """From rebuild/s02: replace old_text once through safe_path."""
    try:
        file_path = safe_path(path)
        content = file_path.read_text()
        if old_text not in content:
            return f"Error: old text not found in {path}"
        new_content = content.replace(old_text, new_text, count=1)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(new_content)
        return f"Edit {path} by replace {len(old_text)} lengths of old text with {len(new_text)} characters"
    except Exception as e:
        return f"Error: {e}"

def run_glob(pattern: str) -> str:
    """From rebuild/s02: find matching files under WORKDIR."""
    cwd_path = Path(WORKDIR)
    valid_match_paths = []
    for match_path in cwd_path.glob(pattern):
        if match_path.resolve().is_relative_to(WORKDIR):
            valid_match_paths.append(str(match_path.relative_to(cwd_path)))
    if len(valid_match_paths) == 0:
        return "(no matches)"
    else:
        return "\n".join(valid_match_paths)

def run_todo_write(todos: str | list) -> str:
    # 正常情况下拿到的 todos 就是列表，但是模型有时候会把数组序列化成 string 塞到 todos 里面，API 就不会解析，而是原样传递，所以要做这种防御。
    output = TODO.update(todos)
    if output is not None:  # 和其他工具/hook callback 一样的约定。non-None 说明要干预；None 说明正常
        return output
    rendered = TODO.render()
    print(rendered)
    return rendered

def run_subagent(prompt: str) -> str:
    messages = []
    messages.append({"role": "user", "content": prompt})
    i = 0
    while i < SUB_MAX_TURN:
        resp = client.messages.create(
            model=MODEL,
            system=SUB_SYSTEM,
            messages=messages,
            tools=SUB_TOOLS,
            max_tokens=8192,
        )
        messages.append({
            "role": "assistant",
            "content": resp.content
        })
        if resp.stop_reason == 'tool_use':
            tool_result_list = []
            for block in resp.content:
                if block.type == 'tool_use':
                    result = execute_tool(block, SUB_HANDLERS, tool_result_list)
                    if result is not None:
                        continue
                elif block.type == 'text':
                    print(block.text)
            messages.append({
                "role": "user",
                "content": tool_result_list
            })
        else:  # 理论上只希望出现 'end_turn'，但是也有可能是 'max_token' 等，此时返回最后一次调用的 text block 内容给主 agent（如果没有 text block, 返回默认兜底）。
            # NOTE: 由于没有具体实现，只调用，不做返回值的约定，自然也没有处理返回值
            trigger_hooks("Stop", messages)
            text_list = []
            for block in resp.content:
                if block.type == 'text':
                    text_list.append(block.text)
            if len(text_list) == 0:
                return "(no subagent summary)"
            return "\n".join(text_list)  
        i = i + 1
    if i == SUB_MAX_TURN:
        return f"subagent reach the maximum {SUB_MAX_TURN} turns without a final result"

# From rebuild/s02 + s05: six tool definitions (unchanged).
# TODO(you): s06 需要把这份集合拆成 BASE_TOOLS / BASE_HANDLERS（父子共用）和 TOOLS / TOOL_HANDLERS（parent = base + task）。见下方 core 区第 8 问。
# raw materials
BASE_TOOLS = [
    {
        "name": "bash",
        "description": "run the bash command you specified",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "the command to run",
                },
            },
            "required": ["command"],
        },
    },
    {
        "name": "read_file",
        "description": "read the content of the specified file",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "the file path to read with current working dir as root"
                },
                "limit": {
                    "type": "integer",
                    "description": "the limit of lines to read",
                }
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "write the content into a file",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "the path of file to be written",
                },
                "content": {
                    "type": "string",
                    "description": "the content to be written to the file",
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "edit the file by replacing old text with new text; must run after reading the file with 'run_read' tool",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "the path of file to be edited",
                },
                "old_text": {
                    "type": "string",
                    "description": "the old text to be replaced",
                },
                "new_text": {
                    "type": "string",
                    "description": "the new text used to replace",
                }
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "name": "glob",
        "description": "find the matching files under the working dir",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "the pattern used to search the file name",
                },
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "todo_write",
        "description": "write the todo tasks list to replace the current one",
        "input_schema": {
            "type": "object",
            "properties": {
                "todos": {
                    "type": "array",
                    "description": "the full todo tasks list, replacing the current one. The upper limit of the number of items is 20.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "content": {
                                "type": "string",
                                "description": "the content of this task",
                            },
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "completed"],
                                "description": "the status of each todo item. The 'in_progress' item can be 1 at most at the same time."
                            }
                        },
                        "required": ["content", "status"],
                    },
                },
            },
            "required": ["todos"],
        }
    }
]
TASK_TOOL = {
    "name": "task",
    "description": "Run a subagent with fresh conversation context and return its final text.",
    "input_schema": {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string", 
                "minLength": 1
            }
        },
        "required": ["prompt"],
    },
}
# From rebuild/s02 + s05: tool name -> handler (unchanged).
BASE_HANDLERS = {
    "bash": run_bash,
    "read_file": run_read,
    "write_file": run_write,
    "edit_file": run_edit,
    "glob": run_glob,
    "todo_write": run_todo_write,
}

# for main agent
TOOLS = [*BASE_TOOLS, TASK_TOOL]
TOOL_HANDLERS = {
    **BASE_HANDLERS,
    "task": run_subagent,
}

# for sub agent
SUB_TOOLS = BASE_TOOLS
SUB_HANDLERS = BASE_HANDLERS

# ---- From rebuild/s05: TodoManager (your code and Q&A notes, unchanged) ----
class TodoManager:
    VALID_STATUSES = {"pending", "in_progress", "completed",}
    STATUS_MARKER = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]",}

    def __init__(self):
        self.items = []  # 只有 update 更新它，保证每个元素都符合 {"content": str, "status": "pending"|"in_progress"|"completed"} 的格式

    # update 和 render 为什么分开？update 是写，会改变状态；render 是读，不改变状态；二者调用方不同；update 可能面对非法状态，render 则信任输入
    def update(self, new_items: list | str) -> str | list:
        items = None
        if isinstance(new_items, str):
            for parser in (json.loads, ast.literal_eval):
                try:
                    items = parser(new_items)
                except (ValueError, SyntaxError, TypeError):
                    continue
        else:
            items = new_items
        if items is None:
            return f"Error: {new_items} parse failed with both json.loads() and ast.literal_eval()"
        if len(items) > 20:
            return f"Error: updated todo list contains {len(items)} items, more than the limit 20"
        in_progress_counter = 0
        for item in items:
            if item["content"] == "":
                return f"Error: {str(item)} contains empty content"
            if item["status"] not in self.VALID_STATUSES:
                return f"Error: {str(item)} uses invalid status (not in {str(self.VALID_STATUSES)})"
            if item["status"] == "in_progress":
                in_progress_counter = in_progress_counter + 1
        if in_progress_counter > 1:
            return f"Error: updated todo list have more than 1 in_progress item"

        self.items = items
        return None

    def render(self):
        """将 self.item 渲染为带有 markder 和汇总的字符串"""
        rendered_list = []
        complete_count = 0
        for item in self.items:
            rendered_list.append(self.STATUS_MARKER[item["status"]] + " " + item["content"])
            if item["status"] == "completed":
                complete_count += 1
        rendered_list.append(f"({complete_count}/{len(self.items)} completed)")
        return "\n".join(rendered_list)

TODO = TodoManager()
rounds_since_todo = 0

# ---- core: task tool + subagent loop (yours to write) ----
#
# 回答完下面这些问题，subagent 自然就写出来了：
# 1. 上下文隔离：run_subagent 的 messages 初值是什么？为什么不是 parent history + prompt？子代理跑完后，parent 的 messages 里多了什么？
# 2. 返回值：task 对 parent 来说只是个普通工具，handler 必须返回 str。子代理"做完了"的信号是什么？最终 response.content 是 block 列表，怎么只提取 text？一个 text 都没有时返回什么？
# 3. 防递归：SUB_TOOLS 里为什么没有 task？如果有，会发生什么？
# 4. 轮次上限：为什么子代理必须有硬上限，而 parent 是 while True？上限耗尽时返回什么？
# 5. dispatch 复用：子代理的工具调用要不要过 PreToolUse / PostToolUse hooks？parent loop 和子 loop 都需要同一段 dispatch 逻辑，代码怎么组织？
# 6. system prompt：SUB_SYSTEM 和 SYSTEM 应该差在哪？
# 7. 显示层：子代理的每一动怎么 print，才能让你一眼看出它发生在子上下文里？
# 8. 注册：parent 和 subagent 的工具集 / handler 表怎么从现有的 TOOLS / TOOL_HANDLERS 派生？
# 9. 基线分歧带来的新问法（原版没有这一问）：todo_write 现在属于 base 工具。子代理要不要也有 todo_write？注意 TODO 是模块级单例——共享它意味着什么，隔离它又意味着什么？子 loop 要不要带 reminder 机制？（没有标准答案，在 API_NOTES.md 记下你的选择和理由。）
"""
1. 初始值是 agent 给的 prompt；没必要给 parent history，对于 subagent 要完成的任务可能反而是干扰。Subagent 的定位就是把 parent agent 交代的一件事——它可能比较复杂，但是并不需要用户介入——给做好。因为子代理只是一次工具调用，跑完之后，parent 的 messages 里会多一个 tool use result。
2. 子代理做完的信号，和父代理一样，!= 'tool_use'，因为它不会接受用户输入，也就不会到 REPL 循环，而是只在结束后返回。我们要取最后一次循环（最终回复）里的所有 text block。一个 text block 都没有，则返回兜底“no summary"
3. 防止递归调用 subagent 而不开始实际任务
4. 防止 subagent “变成”主 agent，而不返回导致主 agent 阻塞，无法返回结果给用户。上限耗尽时最后一轮是 tool_use round，按 Q2 的提取会拿到空文本，所以这里返回一句固定的说明字符串（原版："Subagent stopped after 30 turns without a final answer."）
5. 要。subagent 的工具调用也需要权限审批、记录等。parent loop 和子 loop 都需要同一段 dispatch 逻辑，代码怎么组织？这里更清晰的做法是写两个 agent loop，因为 sub 和 parent 的终止条件，返回值不同，而且 sub 有轮次上限。剩下的重复只有中间那段 dispatch（PreToolUse -> handler -> PostToolUse -> 拼 tool_result）。原版把它抽成 execute_tool(block, handlers)，两个 loop 各传各的 handlers。
6. SUB_SYSTEM 应该提示给它它是 subagent 的**身份**，**目标**是没有用户交互情况下解决问题。prompt 则给具体任务，验收标准，风格偏好等。这就是 prompt engineer 的原则
7. 理想情况下，让它在一个隔离的 shell 里跑，就像 Claude Code 做的一样。但是我们做不到，所以采用额外缩进加上单独的颜色来标记。
8. 有一个 Base Tool 和 Base Handler, 以及完整的。subagent 只能用 base，但是主 agent 能用完整的。这需要把 tool set 及其 handler 作为一个参数传入 agent loop
9. 不要。因为 TODO 是模块级共享单例，如果要有，要么要有第二个单例，要么它和主 Agent 共享单例。在 subagent 的 loop 不写就好了。
"""

#
# TODO(you): BASE_TOOLS / BASE_HANDLERS 拆分, SUB_SYSTEM / SUB_TOOLS / SUB_HANDLERS,
#            execute_tool(block, handlers) 重构（Q5 批注）, 文本提取（Q2 批注）,
#            run_subagent（Q4 批注）, TOOLS / TOOL_HANDLERS 注册

# ---- From rebuild/s03_s04: hook system (unchanged; Q&A notes live there) ----
HOOKS = {
    "UserPromptSubmit": [],
    "PreToolUse": [],
    "PostToolUse": [],
    "Stop": [],
}

def register_hook(event: str, callback):
    """将 callback 注册到 event 对应的 hook"""
    hooks = HOOKS.get(event)
    if hooks is not None:
        hooks.append(callback)
    else:
        raise ValueError(f"'{event}' hook not exist")

def trigger_hooks(event: str, *args):  # args 是除了 hook 外所有多余的参数，会打包成一个 tuple
    hooks = HOOKS.get(event)
    if hooks is not None:
        for callback in hooks:
            result = callback(*args)
            if result is not None: return result
        return None
    else:
        raise ValueError(f"'{event}' hook not exist")

# ---- From rebuild/s03_s04: permission gates as PreToolUse hook (unchanged) ----
def check_permission(block) -> str | None:
    """
    实现上述的 3 层门控权限审批
    1. 拒绝列表：针对 bash, 对于 'rm -rf /', 'sudo', 'shutdown' 等高危命令，自动拒绝
    2. 上下文相关：针对 read/write/edit_file 超出当前工作目录则报告；带有删改性质的，进入 3.
    3. 打印 tool name + args + reason, input() y/N, 由用户审批

    @param: block: client.messages.create 得到的 resp.content 中的一个 block
    @return: None (allow) or str (deny reason for block.content)
    """
    # 危险 = 模式 x 这个工具拿它做什么的效果。不是文本本身
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    destructive = ["rm ", "> /etc/", "chmod 777"]
    tool_name = block.name
    if tool_name == "bash":  #
        command = block.input["command"]
        if any(item in command for item in dangerous):
            return f"Error: Extreme dangerour command {command} blocked"
        if any(item in command for item in destructive):
            choice = input(f"tool: {tool_name}, args: {command} (y/yes): ")
            if choice == 'y' or choice == 'yes':
                return None
            else:
                return f"Error: {tool_name} tool is refused by the user"
    elif tool_name in ["read_file", "write_file", "edit_file"]:
        path = WORKDIR / Path(block.input["path"])  # 必须先拼 WORKDIR 再 resolve 再看是否相对
        if not path.resolve().is_relative_to(WORKDIR):
            return f"Warning: {tool_name} reaches {str(path)}, which is not in current working dir {WORKDIR}"
    return None

register_hook("PreToolUse", check_permission)

# ---- From rebuild/s05: agent loop with hooks + todo reminder ----
# TODO(you): 循环体里的 dispatch 段（PreToolUse -> handler -> PostToolUse -> 拼 tool_result）抽成 execute_tool()，这里只剩一行调用；子 loop 复用同一个函数。reminder 注入和 Stop / UserPromptSubmit hook 点不动。
def execute_tool(block, handlers, tool_result_list):
    args = block.input  # 一个 dict，key 就是 schema 中 properties 的参数们的名称
    name = block.name

    result = trigger_hooks("PreToolUse", block)
    # 处理 PreToolUse hook
    if result is not None:
        print(f"{name} tool use is denied. Reason: {result}")
        tool_result_list.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": result
        })
        return result
    # 实际调用工具
    tool_handler = handlers.get(name)
    output = f"Unknown: {name}" if tool_handler is None else tool_handler(**args)

    if tool_handler is not None:
        # 显示层：回显命令 + 前 200 字符摘要；全量 bash_out 进历史
        # （终端只回答"进行得顺不顺利"，模型才需要完整输出）
        print(f"\033[33m$ {name}\033[0m")
        print(output[:200])
        
    # NOTE: 由于没有具体实现，只调用，不做返回值的约定，自然也没有处理返回值
    trigger_hooks("PostToolUse", block, output)

    tool_result_list.append({
        "type": "tool_result",
        "tool_use_id": block.id,
        "content": output
    })
    return None

def agent_loop(messages: list):
    global rounds_since_todo
    while True:
        resp = client.messages.create(
            model=MODEL,
            system=SYSTEM,
            messages=messages,
            tools=TOOLS,
            max_tokens=8192,
        )
        # 原样透传 assistant 的回复。分两种情况分析。
        # 1. 如果没有 tool_use, 当前回复就是 end_turn，直接以 assistant 结尾，本轮结束。
        # 2. 如果有 tool_use, tool_use 的角色是 user, 会触发新一轮 agent loop 继续回答
        # 这样看来刚好符合调用时要以 User 为最新回复结束时要以 Assistant 为结尾的规则保证用户的问题都被回答。
        messages.append({
            "role": "assistant",
            "content": resp.content
        })
        if resp.stop_reason == 'tool_use':  # 只意味着这轮 response 的 block 里包含 tool use，并不保证没有 text。
            tool_result_list = []
            for block in resp.content:
                if block.type == 'tool_use':
                    result = execute_tool(block, TOOL_HANDLERS, tool_result_list)
                    if result is not None:
                        continue
                elif block.type == 'text':
                    print(block.text)
            # 每个 block 的文本结果分别打印，但是最终所有的执行结果都汇总到同一个 tool result list 里，作为 content 对应的值，保证不管有多少工具调用，只有一个 user 对象
            rounds_since_todo = rounds_since_todo + 1
            for block in resp.content:
                if block.type == "tool_use" and block.name == "todo_write":
                    rounds_since_todo = 0
            if rounds_since_todo >= 3:  # 语义是每 3 轮提醒一次
                tool_result_list.append({
                    "type": "text",
                    "text": "<reminder>Update your todos.</reminder>"
                })
                rounds_since_todo = 0
            messages.append({
                "role": "user",
                "content": tool_result_list
            })
        else:  # 理论上只希望出现 'end_turn'，但是也有可能是 'max_token' 等，此时退出并且打印文字。
            # NOTE: 由于没有具体实现，只调用，不做返回值的约定，自然也没有处理返回值
            trigger_hooks("Stop", messages)
            if resp.stop_reason == 'max_tokens':
                print("[Warning] 回答达到最大长度，回复可能被截断")
            break


if __name__ == "__main__":
    print("s06: Subagent - rebuild")
    print("Enter a question, press Enter to send. Type q to quit.\n")

    history = []
    while True:
        try:
            query = input("\033[36ms06 >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            break

        result = trigger_hooks("UserPromptSubmit", query)
        if result is not None:
            print(f"[Warning] your prompt is blocked for {result} reason")
            continue

        history.append({"role": "user", "content": query})
        agent_loop(history)
        for block in history[-1]["content"]:
            if getattr(block, "type", None) == "text":
                print(block.text)
        print()
