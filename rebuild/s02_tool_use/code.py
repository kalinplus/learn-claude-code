#!/usr/bin/env python3
"""
s02 tool use -- rebuild from memory.

The loop from s01 should stay the same. This chapter adds specialized tools
and replaces hard-coded tool execution with name-based dispatch.

Agent loop flow (one query -> final answer):

  user query
        │
        ▼
  send messages to model (SYSTEM + TOOLS)
        │
        ▼
  append assistant reply (as-is)
        │
        ▼
  stop_reason == "tool_use"?
    ┌────────┴───────────┐
   yes                   no
    │                    │
    ▼                    ▼
  run each tool     print final text,
  via TOOL_HANDLERS exit loop (done)
    │
    ▼
  append tool_result blocks as ONE user message
    │
    └────► back to "send messages to model"
"""

import os
import subprocess
from pathlib import Path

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

SYSTEM = f"You are a assistant working in {WORKDIR}. Your task is to use the provided tools to answer the user's questions and help for the user's work."  # TODO(you): describe the agent and its workspace


def run_bash(command: str) -> str:
    """Copied from s01; keep this tool unchanged for now."""
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(item in command for item in dangerous):
        return "Error: Dangerous command blocked"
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
    """
    TODO(you): resolve a path and keep it inside WORKDIR.
    Path 可能会反复运用父路径(..)来逃逸 WORKDIR。而调用约定 path 是以 WORKDIR 为根的。
    所以思路是先拼接，再解析为绝对路径，最后看它是否在 WORKDIR 里面。
    """
    # 1. 拼接
    path = Path(path)
    path = WORKDIR / path
    # 2. 解析
    abs_path = path.resolve()
    # 3. 检查
    if abs_path.is_relative_to(WORKDIR):
        return abs_path
    else:
        raise ValueError(f"Invalid path (out of workdir '{WORKDIR}', or not exist)")

def run_read(path: str, limit: int | None = None) -> str:
    """
    TODO(you): read a file through safe_path.
    limit: (optional) 可选的最大读取行数限制
    整个逻辑是尝试读取所有内容，然后如果有传入 limit 就要做判断，行数超过 limit 了就要截断，并且加上一行，还有额外多少行，没超过就正常返回，没传入也正常返回。
    """
    try:
        file_path = safe_path(path)
        content = file_path.read_text()
        if limit is not None:
            lines = content.splitlines()
            if (len(lines) <= limit):
                # return "\n".join(lines)  # 把列表 lines 里面的每一个字符串元素，用换行符 \n拼接成一整个大字符串。不会在末尾插入  # 但是直接返回 content 更简单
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
    """TODO(you): write content through safe_path."""
    try:
        file_path = safe_path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)  # file_path.parent 获取父目录；parents=True 保证递归创建多层父目录；exist_ok=True 让父目录已存在也行
        file_path.write_text(content)
        return f"Wrote {len(content)} bytes to {path}"
    except Exception as e:
        return f"Error: {e}"

def run_edit(path: str, old_text: str, new_text: str) -> str:
    """
    TODO(you): replace old_text once through safe_path.
    首先要把内容全部读出来，然后把旧的 Text 用新的替换，最后再写回去。
    考虑边界情况：old_text 不存在；替换失败；write 过程的注意事项同 run_write
    """
    try:
        file_path = safe_path(path)
        content = file_path.read_text()
        if old_text not in content:
            return f"Error: old text not found in {path}"
        new_content = content.replace(old_text, new_text, count=1)  # count=1 保证只替换一次，即第一次见到的 old_text。这也是等价实现 Claude Code 的 Edit 工具要求 old string 唯一。
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(new_content)
        return f"Edit {path} by replace {len(old_text)} lengths of old text with {len(new_text)} characters"
    except Exception as e:
        return f"Error: {e}"

def run_glob(pattern: str) -> str:
    """
    TODO(you): find matching files under WORKDIR.
    基本思路是使用 Path.glob(pattern)，但是对于检索出的结果还要进行一次确认，保留合法的
    """
    cwd_path = Path(WORKDIR)
    valid_match_paths = []
    for match_path in cwd_path.glob(pattern):
        if match_path.resolve().is_relative_to(WORKDIR):  # 如果遇到不合法的，并不会像 safe_path 里面一样 raise ValueError，因为 glob 本质是列举，允许找到不合法的（WORKDIR 内部的符号链接可以指向外部）。保留合法的即可
            valid_match_paths.append(str(match_path.relative_to(cwd_path)))  # 返回相对 WORKDIR 的路径，与 pattern 的相对语境一致，也不暴露工作区外的文件系统布局
    if len(valid_match_paths) == 0:
        return "(no matches)"
    else:
        return "\n".join(valid_match_paths)

# TODO(you): add five tool definitions. Each schema must match its handler.
TOOLS = [
    {
        "name": "bash",
        "description": "run the bash command you specified",
        "input_schema": {
            "type": "object",
            "properties": {  # 无参数的工具也要写，不过这里是一个空壳
                "command": {
                    "type": "string",
                    "description": "the command to run",
                },
            },
            "required": ["command"],  # 每一层同级的 properties 都要有配套的 required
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
]

# TODO(you): map each tool name to its handler.
TOOL_HANDLERS = {
    "bash": run_bash,
    "read_file": run_read,
    "write_file": run_write,
    "edit_file": run_edit,
    "glob": run_glob
}


# ---- From rebuild/s01: the agent loop (Q&A notes live there) ----
def agent_loop(messages: list):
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
                    # tool_handler = TOOL_HANDLERS[name]
                    tool_handler = TOOL_HANDLERS.get(name)
                    if tool_handler is not None:
                        result = tool_handler(**args)
                        # 显示层：回显命令 + 前 200 字符摘要；全量 bash_out 进历史
                        # （终端只回答"进行得顺不顺利"，模型才需要完整输出）
                        print(f"\033[33m$ {name}\033[0m")
                        print(result[:200])
                        tool_result_list.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result
                        })
                    else:
                        tool_result_list.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": f"Unknown: {name}"
                        })
                elif block.type == 'text':
                    print(block.text)
            # 每个 block 的文本结果分别打印，但是最终所有的执行结果都汇总到同一个 tool result list 里，作为 content 对应的值，保证不管有多少工具调用，只有一个 user 对象
            messages.append({
                "role": "user",
                "content": tool_result_list
            })
        else:  # 理论上只希望出现 'end_turn'，但是也有可能是 'max_token' 等，此时退出并且打印文字。
            # NOTE: 返回后会打印 block.text，这里就不打印了。agent_loop 只负责命令+输出（执行过程）的显示
            # for block in resp.content:
                # if block.type == 'text':
                    # print(block.text)
            if resp.stop_reason == 'max_tokens':
                print("[Warning] 回答达到最大长度，回复可能被截断")
            break


if __name__ == "__main__":
    print("s02: Tool Use - rebuild")
    print("Enter a question, press Enter to send. Type q to quit.\n")

    history = []
    while True:
        try:
            query = input("\033[36ms02 >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            break
        history.append({"role": "user", "content": query})
        agent_loop(history)
        for block in history[-1]["content"]:
            if getattr(block, "type", None) == "text":
                print(block.text)
        print()
