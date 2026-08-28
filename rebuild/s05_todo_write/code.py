#!/usr/bin/env python3
"""
s05 todo write -- rebuild from memory.

s03_s04's loop, hooks, and five tools stay unchanged below. This chapter adds
ONE new tool -- todo_write -- that manages planning state ONLY (it never
touches the environment), plus a reminder mechanism that nudges the model when
it goes too many tool-use rounds without updating its todos.

    user query
        |
        v
    agent loop (same dispatch path, same four hook points as s03_s04)
        |
        +-- tool_use round
        |       |
        |       +-- NEW: rounds_since_todo counter
        |           round used todo_write?  -> reset to 0
        |           otherwise               -> +1
        |           counter hits 3          -> append a reminder block to
        |                                      THIS round's tool results,
        |                                      then reset
        v
    todo_write itself: validate -> replace in-memory list -> render.
    Planning capability, not execution capability.

Acceptance interface (test_todo_write.py checks these exact names):
    TODO            -- module-level TodoManager instance, exposes .items
    run_todo_write  -- handler; returns rendered list, or "Error: ..."
                       accepts a real list OR a string (JSON / python repr)
    agent_loop      -- reminder injection observable in appended messages

Builds on rebuild/s03_s04_hooks (your own code, carried over unchanged below).
"""

import os
import subprocess
from pathlib import Path
import ast
import json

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

# TODO(you): s05 adds "plan before executing" guidance to SYSTEM -- what
# sentence makes the model reach for todo_write FIRST on a multi-step task?
SYSTEM = f"You are a assistant working in {WORKDIR}. Your task is to use the provided tools to answer the user's questions and help for the user's work. For a complex / multi-step task, plan before executing."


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

# From rebuild/s02: five tool definitions (unchanged).
TOOLS = [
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
                    "description": "the path of the file to be edited",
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

# From rebuild/s02: tool name -> handler (unchanged).
TOOL_HANDLERS = {
    "bash": run_bash,
    "read_file": run_read,
    "write_file": run_write,
    "edit_file": run_edit,
    "glob": run_glob,
    "todo_write": run_todo_write,
}


# ---- core: todo_write (yours to write) ----
#
# 回答完下面这些问题，todo 工具自然就写出来了：
# 1. 状态：一个模块级 TODO 实例，持有 .items -- 元素是
#    {"content": str, "status": "pending"|"in_progress"|"completed"}。
#    除此之外还需要存别的吗？
# 2. 输入：按 schema，block.input["todos"] 应该是 list——但模型有时会
#    传 STRING。要接受哪两种字符串格式（提示：一种是 JSON，一种长得像
#    python literal）？标准库里哪两个解析器能在不用 eval 的前提下
#    分别处理它们？
# 3. 校验（拒绝时不替换现有状态，返回 "Error: ..."）：
#    - 每次 update 最多允许多少条？
#    - 单条 item 什么情况算非法？（content 为空？status 不在枚举里？）
#    - 最多允许几条同时是 in_progress？
# 4. 渲染：模型拿回什么？每行一个 marker（[ ] / [>] / [x]），再加一行
#    "(n/m completed)" 汇总。为什么要返回渲染后的整个列表，而不是
#    只回一个 "ok"？
# 5. 注册：TOOLS 里加 todo_write 条目（schema 是对象数组，status 用
#    enum）+ TOOL_HANDLERS 里登记。和其他五个工具走同一条 dispatch
#    路径。（schema JSON 在 s05 README 里有——抄胶水代码没问题。）
# 6. run_todo_write 还要把渲染结果 print 到终端——为什么？
#    （除了模型，还有谁想看这个计划？）
#
# TODO(you): class TodoManager, TODO = TodoManager(), run_todo_write,
#            TOOLS entry, TOOL_HANDLERS["todo_write"]
"""
1. 不需要。但是对于 self.items 中元素的校验，应该放在 update，其他时候默认合法
2. 没看懂。AI 解释：按 schema，block.input["todos"] 理论上已经是解析好的list。但模型生成 tool input 本质是生成一段 JSON文本，它有时会把整个数组序列化成字符串塞进 todos字段——你拿到的不是 [{...}]，而是 '[{"content": ...}]'
3. update 条数最多 20 条，保护模型注意力不被稀释；单条 item 的非法情况包括 content 为空、status 不在枚举；同时 in_progress 的条数最多 1 条，保证专注。这些 validate 在 update 内完成。拒绝则直接返回错误，不update
4. 模型拿回使用 .items 渲染的字符串，这是它感知最新进展最准确的途径
5. 注册。没问题
6. 人也要看计划。但是 print 交给 run_todo_write。render 保持纯函数
"""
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
    # TODO: 规则表怎么实现，没搞懂。我们先用最简单的 if-else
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

# ---- From rebuild/s03_s04: agent loop with four hook points; s05 adds the
# reminder counter inside the tool_use branch (below) ----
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
                        continue
                    # 实际调用工具
                    tool_handler = TOOL_HANDLERS.get(name)
                    output = f"Unknown: {name}" if tool_handler is None else tool_handler(**args)

                    if tool_handler is not None:
                        # 显示层：回显命令 + 前 200 字符摘要；全量 bash_out 进历史
                        # （终端只回答"进行得顺不顺利"，模型才需要完整输出）
                        print(f"\033[33m$ {name}\033[0m")
                        print(output[:200])

                    tool_result_list.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output
                    })
                    # NOTE: 由于没有具体实现，只调用，不做返回值的约定，自然也没有处理返回值
                    trigger_hooks("PostToolUse", block, output)
                elif block.type == 'text':
                    print(block.text)
            # 每个 block 的文本结果分别打印，但是最终所有的执行结果都汇总到同一个 tool result list 里，作为 content 对应的值，保证不管有多少工具调用，只有一个 user 对象
            # TODO(you): s05 reminder goes HERE, before appending the user
            # message -- the reminder must ride on THIS round's tool results.
            # Questions to answer first:
            # 1. Where does rounds_since_todo live? 
            # 2. How do you detect "this round used todo_write"? 
            # 3. Update order: reset on todo_write, else +1; if it reaches 3,
            #    append a {"type": "text", ...} reminder block to
            #    tool_result_list and reset. Why a text block alongside
            #    tool_result blocks, not a separate user message?
            """
            1. rounds_since_todo 应该是一个 module state，因为它要在多个 query 之间保持（局部变量不行）。而且决定的是 agent loop 是否要加提醒，和 TodoManager 本身无关，所以不适合成为该类的属性
            2. 通过 resp.content block 的 name 即可检测本轮是否有调用 todo_write 工具
            3. 附加到 tool_result_list 里，维持 user-assistant 块配对原则
            """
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
            # NOTE: 返回后会打印 block.text，这里就不打印了。agent_loop 只负责命令+输出（执行过程）的显示
            # for block in resp.content:
                # if block.type == 'text':
                    # print(block.text)
            # NOTE: 由于没有具体实现，只调用，不做返回值的约定，自然也没有处理返回值
            trigger_hooks("Stop", messages)
            if resp.stop_reason == 'max_tokens':
                print("[Warning] 回答达到最大长度，回复可能被截断")
            break

if __name__ == "__main__":
    print("s05: Todo Write - rebuild")
    print("Enter a question, press Enter to send. Type q to quit.\n")

    history = []
    while True:
        try:
            query = input("\033[36ms05 >> \033[0m")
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
