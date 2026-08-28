# s05 · Todo Write API Notes

## 目标

s03_s04 的 agent loop、hooks、5 个工具全部不变。本章只做两件事：

1. 新增 `todo_write` 工具——只管理内存中的规划状态，不改环境（给规划能力，不给执行能力）。
2. reminder 机制——连续 3 个 tool-use 轮次没碰 todo_write，就往该轮的 tool results 里塞一条提醒。

## 解析字符串输入（不用 eval）

> **误区澄清**：s02 的五个工具参数全是 str（command、path、content……），容易下意识以为 `block.input` 里的值都是 str。**错。`block.input` 的值类型由 schema 的 `type` 决定**：模型输出 JSON 文本 → API 服务端按 schema 解析校验 → Python SDK 反序列化成 Python 对象。schema 说 `"type": "array"`，到手就是 list；说 `"type": "integer"`（如 read_file 的 limit），到手就是 int。之前全是 str，只是因为那些参数的 schema 恰好都写了 `"type": "string"`。
>
> 所以正常路径下 `block.input["todos"]` **就是 list**。字符串路径是异常情况：模型违反 schema，把数组序列化成 string 塞进 `todos` 字段，API 不拦这种类型错误、原样透传——这就是本节要兼容的场景（原版 issue #340 的真实事故）。

handler 签名因此是 `todos: list | str`，入口先按类型分流：

```python
if isinstance(todos, str):
    # 走下面的两个解析器
# 已是 list：跳过解析，直接校验
```

模型有时不按 schema 传 list，而是传 string。两种格式、两个标准库解析器：

```python
import json, ast

json.loads('[{"content": "a", "status": "pending"}]')   # JSON: 双引号、true/false/null
ast.literal_eval("[{'content': 'a', 'status': 'pending'}]")  # Python literal: 单引号、True/False/None
```

- `ast.literal_eval` 只接受字面量（str/num/tuple/list/dict/bool/None），表达式和调用抛 `ValueError`/`SyntaxError`——这就是"不用 eval"的安全替代。
- 两种格式哪个先试？抛什么异常时 fall back 到下一个？（过程中记录你的选择）
- 解析出来不是 list、或元素不是 dict 时怎么办？（参考答案的语义：当成 invalid update，走 "Error: ..."）

## JSON Schema: array of objects

`todo_write` 的 schema 与前面工具的唯一区别是参数是**对象数组**。完整形态：

```python
"input_schema": {
    "type": "object",
    "properties": {
        "todos": {
            "type": "array",
            "description": "The full todo list, replacing the current one.",
            "items": {                          # 数组里每个元素的 schema
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "What the task is",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["pending", "in_progress", "completed"],
                    },
                },
                "required": ["content", "status"],
            },
        },
    },
    "required": ["todos"],
}
```

要点：

- **递归结构**：顶层 `{"type": "object", "properties": {...}, "required": [...]}` 三段式，在 `items` 里原样再来一遍——顶层描述"整个工具输入"，`items` 描述"数组的单个元素"。
- **`required` 每层独立生效**：顶层 `"required": ["todos"]` 管"参数必须给"；`items` 里的管"每个元素必须同时有 content 和 status"。漏了内层，模型可能送来缺字段的元素。
- **description 是给模型读的文档**：`"replacing the current one"` 直接声明了"整体替换"语义，不只是格式约束。

### `items` 是标准关键字，不可替换

`"type": "array"` 配的元素 schema 字段**就叫** `items`，写 `elements`/`children` 校验器和模型都不认。注意三个语境撞名，互不相干：

```python
schema["properties"]["todos"]["items"]   # JSON Schema 关键字：数组元素的 schema
{"a": 1}.items()                          # dict 方法：遍历键值对
TODO.items                                # TodoManager 的属性：todo 列表
```

### 常见 type 配套关键字（标准词汇表）

| type | 配套关键字 | 含义 |
| --- | --- | --- |
| `object` | `properties`, `required` | 各字段的 schema、必填字段 |
| `array` | `items` | 元素的 schema |
| `string` | `enum`, `minLength` | 取值集合、长度约束 |
| `integer` | `minimum`, `maximum` | 范围约束 |

不用背，用到某个 type 时查它配什么关键字即可。

### schema 是提示，校验是边界

`enum` 限制取值集合——但模型仍可能违反（送 `"doing"` 甚至中文）。schema 只起**引导**作用，没有强制力；handler 内的 `status in VALID_STATUSES` 校验不能省。两层各管各的。

## Reminder 注入点

- reminder 是一个 `{"type": "text", "text": "<reminder>...</reminder>"}` block（注意字段是 `text` 不是 `content`），和该轮的 `tool_result` blocks 拼在**同一条** user message 里——单独发一条 user message 会破坏 s01 的配对规则。
- 计数器语义："每 3 轮提醒一次"——触发即清零，否则退化成每轮都发。
- 检测本轮是否用了 todo_write：先按 `block.type` 分流再碰 `.name`——text block 没有 `.name` 属性，直接访问会 `AttributeError`。

## 函数内读写模块级变量（global 规则）

本章计数器 `rounds_since_todo` 是模块级变量，在 `agent_loop` 内修改时踩到的坑：

- **只读**：函数体内直接读模块级变量，不需要任何声明（如 handler 读 `TODO`、读 `TOOL_HANDLERS`）。
- **要写**：必须先在函数体内声明 `global x`，否则 Python 把 `x` 当作该函数的**局部变量**——只要函数体内任何地方对 `x` 赋值，整个函数里 `x` 都是局部的，赋值前读它就抛 `UnboundLocalError`。
- 直觉记忆：读可以顺着作用域链向外找；写必须明说写到哪一层。
- 注意作用范围：`global` 针对的是**模块级可变状态**（int 等不可变对象的重新绑定）。`TODO.items = []` 这种对可变对象**内容**的修改不算"写变量"，不需要 `global`——只有 `TODO = ...`、`rounds_since_todo = ...` 这种重新绑定名字才需要。

## 本章工具

| Tool | Handler | Input |
| --- | --- | --- |
| （前 5 个同 s02） | | |
| `todo_write` | `run_todo_write` | `todos`（list 或 string） |

## 待记录

- [ ] 校验规则的完整清单（条数上限、content 非空、in_progress 唯一、status 合法）及各自的拒绝顺序
- [ ] render 格式：三种 marker、`(n/m completed)` 汇总；为什么返回值是渲染后的列表而不是 "ok"
- [ ] 字符串输入：JSON 与 python repr 的尝试顺序，异常如何归一为 "Error: ..."
- [ ] reminder 计数器的归属（loop 局部 vs 模块状态）及理由
- [ ] SYSTEM prompt 加了什么话，实际效果如何（第一次工具调用是不是 todo_write）
- [ ] 本章实现与原版的设计差异
