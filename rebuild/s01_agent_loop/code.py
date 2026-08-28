#!/usr/bin/env python3
"""
s01 agent loop -- rebuild from memory.

TODO(you): in your own words, 2-3 sentences -- what does this loop do,
and when does it stop?
Answer: 这个循环完成的是 Agent 最基础要做的，接收用户输入 - LLM 生成回复 - 根据 LLM 回复判断是执行工具调用（并循环）或者给出最终结果
"""

import os
import subprocess
from pathlib import Path

try:
    import readline
    # macOS libedit UTF-8 fix
    readline.parse_and_bind('set bind-tty-special-chars off')
    readline.parse_and_bind('set input-meta on')
    readline.parse_and_bind('set output-meta on')
    readline.parse_and_bind('set convert-meta off')
except ImportError:
    pass

from anthropic import Anthropic
from dotenv import load_dotenv

# .env lives at the repo root (two levels up from this file);
# an explicit path means the script works no matter where you run it from
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=True)

# Anthropic-compatible providers (GLM/Kimi/DeepSeek/...) come in via
# ANTHROPIC_BASE_URL; drop AUTH_TOKEN so the two auth schemes don't conflict
if os.getenv("ANTHROPIC_BASE_URL"):
    os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]  # KeyError if unset: fail fast

# TODO(you): tell the model who it is, where it works, and how to behave.
# (The cwd f-string below is a hint; finish the sentence.)
SYSTEM = f"You are a coding agent working at {os.getcwd()}. Your task is to use your bash tool to solve the user's problems."

# The only tool. The schema is the "manual" the model reads -- keep it precise.
TOOLS = [{
    "name": "bash",
    "description": "Run a shell command.",
    "input_schema": {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    },
}]


def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"
    try:
        r = subprocess.run(command, shell=True, cwd=os.getcwd(),
                           capture_output=True, text=True, timeout=120)
        out = (r.stdout + r.stderr).strip()
        return out[:50000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"
    except (FileNotFoundError, OSError) as e:
        return f"Error: {e}"


# ---- API cheat sheet (format reference; how to use it is your call) ----
# resp = client.messages.create(
#     model=MODEL,          # required
#     system=SYSTEM,        # str
#     messages=messages,    # full conversation history, passed every round
#     tools=TOOLS,          # list of tool schemas
#     max_tokens=8000,      # required
# )
# resp.stop_reason -> "tool_use" | "end_turn" | "max_tokens" | ...
# resp.content -> list of blocks, two kinds you care about:
#   text     block: .type == "text"     -> .text
#   tool_use block: .type == "tool_use" -> .id / .name / .input (dict)
# Feeding results back (note the role is "user"):
# {"role": "user", "content": [{"type": "tool_result",
#                               "tool_use_id": <that .id>,
#                               "content": <output string>}]}


# ---- core: the agent loop (yours to write) ----
def agent_loop(messages: list):
    # Answer these five questions and the loop writes itself:
    # 1. How is the loop organized? What is the first thing each round does?
    # 2. Does the assistant reply go back into messages? In what shape?
    # 3. How do you tell "model wants a tool" apart from "model is done"?
    # 4. On a tool_use block: what do you execute, and how does the result
    #    get appended (role? content shape)?
    #    (Side thought: do you want to echo the running command to the user?)
    # 5. When do you return?
    """
    回答：
    1. 循环的构造：
        a. 构造包含完整历史和用户输入的消息，发送给模型
        b. 接受模型回复，根据 stop_reason 判断下一步是调用工具、将工具调用结果插入消息并继续循环，还是回复并退出循环
        c. 如果调用工具，可能有很多个 block，遍历，并且逐个调用工具，将结果插入消息
    2. assistant 的回复会加入到 messages 中，作为对话历史，这样下一次交互也可以看到；作为 messages 中的一个元素加入。注意如果是 tool_use，它的 role 是 user
    3. 通过 resp.stop_reason 的值来区分模型需要调用工具还是完成了
    4. 在 tool_use block 中，直接使用 run_bash 执行工具调用；将结果以 user 身份（因为不是模型做的，是我们(用户)在本地做的）；run_bash 的返回值只是字符串，但是由于可能有多个 tool use block，要将每个结果分别按照 type, tool_use_id, content 组装，然后拼接到一个列表里，统一作为一个 user 回复的 content 插入 messages，保证回复中 user - assistant 的配对
    5. 返回空值
    """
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
                    command = block.input['command']
                    # name = block.name  # 本节不用，但是下一节可能用上
                    bash_out = run_bash(command=command)
                    # 显示层：回显命令 + 前 200 字符摘要；全量 bash_out 进历史
                    # （终端只回答"进行得顺不顺利"，模型才需要完整输出）
                    print(f"\033[33m$ {command}\033[0m")
                    print(bash_out[:200])
                    tool_result_list.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": bash_out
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
    print("s01: Agent Loop (rebuild)")
    print("Enter a question, press Enter to send. Type q to quit.\n")

    history = []
    while True:
        try:
            query = input("\033[36ms01 >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit"):
            break
        elif query.strip().lower() == "":
            print("输入为空，请重新输入！")
            continue
        history.append({"role": "user", "content": query})
        agent_loop(history)

        # 渲染归属：入口负责最终答案（history[-1] 是 assistant 的最后一轮），
        # agent_loop 只回显执行过程。s06 subagent 复用 loop 时回头审视这个选择。
        last = history[-1]["content"]
        if isinstance(last, list):
            for block in last:
                if getattr(block, "type", None) == "text":
                    print(block.text)
        print()
