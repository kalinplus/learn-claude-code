# s02 · Tool Use API Notes

## 目标

本章保持 s01 的 Agent Loop 不变，只把单一的 bash 工具扩展成多个专用工具，并通过 dispatch map 按工具名选择处理函数。

## Anthropic Messages API

模型响应仍然通过以下字段判断下一步：

```python
response.stop_reason
response.content
```

一个 `tool_use` block 需要关注：

```python
block.type
block.id
block.name
block.input
```

各字段的作用：

| 字段 | 作用 |
| --- | --- |
| `block.name` | 选工具——查 dispatch map 用 |
| `block.input` | 传参数——dict，key 即 schema `properties` 的参数名 |
| `block.id` | 对账——回传 `tool_result` 时填 `tool_use_id`，内容无需理解但不可漏传/传错 |
| `block.type` | 恒为 `"tool_use"`，用于从 content 中筛出工具调用 |

其中 `block.input` 是传给处理函数的字典，`block.id` 用于构造对应的 `tool_result`。

`**block.input` 解包的本质：把 dict **第一层**的 key-value 逐个变成 `key=value` 关键字参数（按名字匹配，与顺序无关）；value 原样传入，内层嵌套 dict 不会继续解包。因此要求三者一致：schema `properties` 的 key == `block.input` 的 key == handler 参数名。key 对不上时 Python 抛 `TypeError`，自然冒泡即可。

工具结果仍然使用 `user` message 回传：

```python
{
    "role": "user",
    "content": [
        {
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": output,
        },
    ],
}
```

## Tool Definition Format

`messages.create(..., tools=[...])` 中每个工具是一个 dict，三个核心字段：

```python
{
    "name": "read_file",                    # 必填，dispatch 用的名字
    "description": "Read a file's content.",  # 必填，模型靠它决定何时调用
    "input_schema": {                       # 必填，标准 JSON Schema
        "type": "object",                   # 顶层必定 object
        "properties": {                     # 参数名 -> 各自 schema
            "path": {"type": "string", "description": "File path to read"},
            "limit": {"type": "integer", "description": "Max lines"},
        },
        "required": ["path"],               # 不在 required 里 = 可选参数
    },
}
```

- 嵌套结构（array / object）在 `properties` 里递归写 JSON Schema。
- 无参数工具：`{"type": "object", "properties": {}}`。
- `tool_use.input` 就是按此 schema 生成的 JSON 对象（解析后的 dict）。

## Tool Definition Contract

每个工具需要同时出现在：

```python
TOOLS
TOOL_HANDLERS
```

工具 schema 中的参数名必须和 handler 的参数名一致，才能使用：

```python
handler(**block.input)
```

## pathlib 常用 API

`pathlib.Path` 是面向对象的路径抽象，优先于 `os.path` 的字符串函数。

```python
from pathlib import Path

p = Path("src/main.py")

p.name            # "main.py"        文件名
p.parent          # Path("src")      上一级目录
p.suffix          # ".py"            扩展名
p.exists()        # 是否存在
p.is_file() / p.is_dir()

Path.cwd()        # 当前工作目录
p.resolve()       # 转绝对路径，并消解 ".." 和符号链接（对不存在的路径也能解析）

WORKDIR / p       # 路径拼接（/ 运算符，代替 os.path.join）

p.read_text()     # 读整个文件为 str
p.write_text(s)   # 写 str 到文件
p.parent.mkdir(parents=True, exist_ok=True)  # 递归建目录，已存在不报错

p.is_relative_to(other)  # p 是否位于 other 之下（Python 3.9+）
```

`os` 等价物（了解即可）：`os.getcwd()`、`os.path.join(a, b)`、`os.path.abspath(p)`、`os.path.exists(p)`。

## str / list 常用 API（文件工具）

文件编辑 = 读出 → 改字符串 → 写回，pathlib 没有原地编辑 API。

```python
text = p.read_text()          # 一次性读整个文件（返回 str；write_text 返回写入字符数，通常忽略）
lines = text.splitlines()     # str -> list[str]，len(lines) 即行数统计
"\n".join(lines)              # list[str] -> str

old_text in text              # 替换前先检查，否则 replace 静默不换、模型误以为编辑生效
text.replace(old, new, 1)     # 第三个参数 count=1 只换第一处；不传则全部替换（edit vs 全局重命名的语义区别）
```

- limit 截断：`limit and limit < len(lines)`——`None`/`0` falsy 短路；比较用 `<`，行数恰等于 limit 时不加 "... (0 more lines)" 误导行。
- marker 行作为列表最后一个元素 append 后再 join，而不是 join 完拼字符串。
- handler 异常处理：try/except 把异常翻译成 `f"Error: {e}"` 字符串——tool 失败是给模型的正常反馈，不是程序崩溃；用宽泛 `Exception` 捕获。

## run_write 设计点

- **建父目录**：`file_path.parent.mkdir(parents=True, exist_ok=True)`——模型写 `a/b/c.txt` 时中间目录可能不存在，不建会直接 `FileNotFoundError`；`parents=True` 递归建多层，`exist_ok=True` 容忍已存在。
- **`Wrote N bytes to path` 回执**：写工具的返回值是操作回执（对比读工具返回内容本身）。带规模信息让模型后续无需再调工具确认；不回显写入内容（模型刚生成过，回显浪费 token）。
- **try/except 必要性**：`write_text` 失败（权限、磁盘、越界）只通过异常表达，返回值恒为字符数、无错误码约定；handler 是系统边界，必须把异常翻译成 Error 字符串放进 tool_result，否则异常冒泡使整个 agent loop 崩溃、模型无法知道自己错在哪。

## glob 核心 API 与注意事项

两个入口（不用调 find 命令，标准库自带）：

```python
import glob
glob.glob("**/*.py", root_dir=WORKDIR)   # glob 模块：返回相对 root_dir 的匹配路径 list（原版选择）

Path(WORKDIR).glob("**/*.py")            # pathlib 方法：生成器，yield Path 对象
Path(WORKDIR).rglob("*.py")              # r = recursive，等价于 glob("**/*.py")
```

pattern 语法（同 shell）：`*` 单层任意字符、`**` 任意深度递归、`?` 单个字符。

注意事项：

1. **作用域限定 WORKDIR**：`root_dir=WORKDIR` 或 `WORKDIR.glob(...)`，pattern 相对 WORKDIR。
2. **结果逐个过安全检查**：pattern 是不可信输入，匹配中可能混入指向 WORKDIR 外的符号链接——对每个 match 做 `resolve().is_relative_to(WORKDIR)` 过滤。与 safe_path 同思路，但这里是"列举"不是"定点访问"，静默丢弃越界项即可，不用 raise。
3. **空结果显式返回 `"(no matches)"`**：空串在 tool_result 里语义模糊（模型分不清"没匹配"还是"工具坏了"），输出是给模型读的，必须明确。

## 本章工具

| Tool | Handler | Input |
| --- | --- | --- |
| `bash` | `run_bash` | `command` |
| `read_file` | `run_read` | `path`, optional `limit` |
| `write_file` | `run_write` | `path`, `content` |
| `edit_file` | `run_edit` | `path`, `old_text`, `new_text` |
| `glob` | `run_glob` | `pattern` |

## 待记录

- [ ] 真实响应中多个 `tool_use` block 的顺序和结构
- [ ] `safe_path` 对相对路径、`..` 和绝对路径的行为
- [ ] 多个 `tool_result` 为什么必须合并到一条 `user` message
- [ ] 未知工具名和参数不匹配时的实际行为
- [ ] 本章实现与原版的设计差异
