# s01 · Anthropic Messages API 结构笔记

> 对象示例用本地 SDK (anthropic 0.121.0) 真实类型构造打印，非手写；连接的是
> Anthropic 兼容端点（GLM），结构与官方 API 一致。

## 1. 响应对象 `resp` 的解剖

### Case 1：`stop_reason == 'tool_use'` —— 模型还想用工具，content 混排两种 block

```python
Message(
    id='msg_01XFDUDYJgAACzvnptvVoYEL',
    content=[
        TextBlock(citations=None, text='Let me check the current directory first.', type='text'),
        ToolUseBlock(id='toolu_01A09q90qw90lq917835lq9',
                     input={'command': 'ls -la'},      # input is a dict, NOT a str
                     name='bash', type='tool_use'),
    ],
    model='glm-5.3', role='assistant',
    stop_reason='tool_use', stop_sequence=None, type='message',
    usage=Usage(input_tokens=312, output_tokens=47, ...),
)
```

### Case 2：`stop_reason == 'end_turn'` —— 模型说完了，content 只有 text

```python
Message(
    id='msg_01XFDUDYJgAACzvnptvVoYEL',
    content=[
        TextBlock(citations=None, text='Done. The directory has 3 Python files...', type='text'),
    ],
    model='glm-5.3', role='assistant',
    stop_reason='end_turn', stop_sequence=None, type='message',
    usage=Usage(input_tokens=312, output_tokens=23, ...),
)
```

真正要消费的字段一共五个：

| 字段 | 用途 |
|---|---|
| `resp.stop_reason` | `"tool_use"` / `"end_turn"` / `"max_tokens"` / ... |
| `block.type` | `"text"` 或 `"tool_use"`，按 type 分发而不是按位置 |
| `TextBlock.text` | 文本内容 |
| `ToolUseBlock.id` / `.name` / `.input` | 配对 id、工具名、参数 dict |

### 常见坑

- **`resp.content[-1]` 不保险**：tool_use 轮通常 text 在前、tool_use 在后，`[-1]`
  落在 ToolUseBlock 上，取 `.text` 直接 AttributeError。按 type 过滤才对。
- **`ToolUseBlock.input` 是 dict**：`block.input["command"]` 才是字符串。
- **`id` 是配对钥匙**：回填 tool_result 时靠它对上，丢了或对错 → 400。

## 2. 往 `messages` 里添加的三种消息形态

### 2.1 assistant 回合：原样透传，不要手工重组

```python
messages.append({"role": "assistant", "content": resp.content})
```

`content` 直接用响应里的 block 对象列表原封不动放回去。不要自己拼
`{"type": "text", ...}` 字典，更不要只挑文本部分——tool_use block 必须留在
里面，否则下一步的 tool_result 找不到配对的 `tool_use_id`，API 报 400。
（SDK block 对象和等价 dict 混用没问题，API 两种都收。）

### 2.2 工具结果：user 角色包一组 tool_result block

```python
messages.append({
    "role": "user",
    "content": [
        {
            "type": "tool_result",
            "tool_use_id": "toolu_01A09q90qw90lq917835lq9",  # from ToolUseBlock.id
            "content": "total 48\ndrwxr-xr-x  12 kalin staff ...",  # a str is enough
        }
    ],
})
```

- 内层 `content` 字符串即可（也可以是 block 列表，s01 用不上）
- 标记失败可加 `"is_error": True`，模型会当错误处理
- **一轮里模型发了几个 tool_use，下一个 user 消息里就得有几个 tool_result**——
  一个都不能少，且紧跟在那一轮 assistant 后面（多个调用放在同一条 user 消息里）

### 2.3 用户输入：纯字符串是语法糖

```python
{"role": "user", "content": "帮我看看这个目录"}
# 等价于 [{"type": "text", "text": "..."}]
```

## 3. 完整一轮演变

```python
messages = [
    {"role": "user", "content": "这个目录里有什么？"},                    # ① 用户问
]
# → 模型返回 stop_reason="tool_use"（Case 1）
messages.append({"role": "assistant", "content": resp.content})          # ② 透传 block 列表
messages.append({"role": "user", "content": [                            # ③ 回填结果
    {"type": "tool_result", "tool_use_id": "toolu_01A...",
     "content": "total 48\ndrwxr-xr-x ..."},
]})
# → 带着 3 条消息再调 API，模型这次返回 end_turn
messages.append({"role": "assistant", "content": resp.content})          # ②' 透传，循环结束
```

## 4. 两条硬规则 + 一个伏笔

1. **配对规则**：assistant 消息里的每个 tool_use，必须在紧随其后的 user 消息里
   有对应 `tool_use_id` 的 tool_result。孤儿 tool_result（前面没有对应 tool_use）
   在官方端点直接 400——宽容的兼容端点可能放过它，但这是协议违规，换端点就炸。
2. **交替规则**：role 必须严格交替 user → assistant → user → ...。tool_result 走
   user 角色是因为对模型来说，工具结果是从"环境/用户侧"送回来的；①user →
   ②assistant → ③user → ②'assistant，循环天然维持交替。
3. **伏笔（s08）**：`usage.input_tokens` 因为每轮全量重传 messages 会持续增长——
   这就是 context compaction 要解决的问题。

## 5. 枚举白名单事故：stop_reason 与默认出口

### 事故记录

循环里枚举了 `tool_use` / `end_turn` 两个分支。当 `stop_reason` 是第三种值
（如 `max_tokens`）时：两个分支都不进 → 没有 `break` → `while True` 继续 →
`messages` 没有任何变化 → **用完全相同的请求无限重发**。且两个分支里都没有
print，屏幕上什么都不显示——一个**静默的、每轮都在烧 token 的死循环**。

### 为什么第一次测试没触发

`max_tokens` 截断只有在**单轮输出超过 max_tokens** 时才会发生。max_tokens=50
配一个短任务（工具调用轮几十 token、答案刚好卡在边界内）可能全程不出现第三种
stop_reason。逼它现形的条件：max_tokens 调小 + 要求长文本输出（如"写 300 字
自我介绍"）。现象：文本在半句中间被切断 + `stop_reason` 是没枚举的值。

### 修复原则：默认出口

只有 `tool_use` 才继续循环，**其余值一律出口**（`!= "tool_use"` 即退出）。
原版的写法不是随手写的。stop_reason 常见值：`end_turn` / `tool_use` /
`max_tokens` / `stop_sequence` / `refusal`——不管列举多全，永远可能有没见过的。

### 一般化教训

agent loop 的 `while True` 必须显式回答：**每个可能的 stop_reason 通向哪里**——
继续、退出、还是显式处理，任何值都要有归宿。同理，`client.messages.create()`
抛异常（网络/限流）时循环怎么退出也要想清楚：当前版本异常自然冒泡，整个 REPL
带栈崩掉——至少"能退出"（fail fast），要不要捕获后回到提示符，是后面的设计
决策。

## 6. 两个时刻的结尾规则与组装不变式

### 两个时刻，两种结尾

**发起 API 调用的那一刻，messages 必须以 user 结尾；agent loop 退出的那一刻
（end_turn 后），以 assistant 结尾。** 两条规则不冲突——两个时刻之间永远隔着
一次模型响应：

```
user(query) → [API] → assistant(tool_use) → user(results) → [API] → assistant(…) → user(results) → [API] → assistant(final)
                                                                                                                   ↑ loop 退出，REPL 收下一条 query
```

### 为什么 tool_result 是 user 却不会出现连续 user

tool_result 本质上**不是新的提问**——它是"为了回答最初那个用户问题，在环境里
执行得到的反馈"。它以 user 结尾后，循环立刻带着这条历史再调一次 API（模型
总是回应最后那条 user 消息），模型的 assistant 回应 append 进来，角色翻转。
REPL 的下一条 query 只会接在 assistant(final) 之后，两个 user 永远不会相邻。

### 底层不变式：每次 append 翻转一次角色

- query 的 user 只接在 assistant 后（end_turn 之后）
- tool_result 的 user 只接在 assistant(tool_use) 后
- 模型的 assistant 总是作为对某条 user 的回应出现

只要组装单位是"一回合两拍"，这三类 append 永远不会撞车；反之，逐 block
append 允许在角色没翻转的位置连续 append 同 role，一旦出现"user 结尾 + 再
append user"，交替断裂，官方端点直接 400。

### 组装规则（一回合两拍）

- **assistant**：`resp.content` 原样透传。所有 block（text / tool_use 任意
  混排、任意顺序）留在原位，不拆、不挪、不重排——模型叙事顺序的完整性由
  "不动它"来保证。
- **user**：本轮每个 tool_use 各产出一个 tool_result，**全部拼进同一个
  content 列表**，组成一条 user 消息。tool_result 在列表里的位置不承载语义，
  `tool_use_id` 才是配对钥匙。
- 不管一轮吐出什么 block 组合，结构固定两拍：`user(query) → assistant(原样) →
  user(全部 result) → 下一轮`。
