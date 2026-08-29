# s06_subagent · API_NOTES

> 过程中随时记：API 契约、loop/工具的标准做法、思考与踩坑。

## 与原教程的分歧

- 原版 s06 接在 s03/s04 之后（无 todo_write）；本 rebuild 接在 rebuild/s05 之后，**每章基于上一期 rebuild 累积**。后续 s08 / s10 / s13 同样如此。
- 由此多出一个原版没有的设计问题：todo_write 属于 base 工具后，子代理要不要共享模块级 TODO 单例？子 loop 要不要带 reminder？（见 code.py core 区第 9 问，做出选择后记在这里）

## API 契约

- task 工具：input_schema 只有必填的 `prompt`（string, minLength 1）。handler 返回 str——对 dispatch 路径来说它和 bash / read_file 没有任何区别。
- 子 loop 的终止信号和 parent 相同：`stop_reason != "tool_use"` 即结束。
- 一切皆文本（本 harness 的简化）：所有 handler 返回 str，错误也翻译成 `"Error: ..."` 文本进 tool_result——**工具层不出异常，错误也是数据**，因为配对规则（每个 tool_use 必须有 tool_result）比报告成功更重要。完整 API 里 tool_result 是多态的：`content` 可以是 text/image block 列表（Claude Code 的 Read 读 PNG 就返回 image block），还有显式的 `is_error` 字段，不靠 `"Error:"` 前缀约定。不变的只是"必须返回一个配对的结果"。

## 标准做法

- BASE / parent 工具集组装：现有的 `TOOLS` / `TOOL_HANDLERS`（六个工具）直接**改名**为 `BASE_*`；`SUB_TOOLS` / `SUB_HANDLERS` 引用或拷贝 base；parent 再组装——`TOOLS = [*BASE_TOOLS, TASK_TOOL]`、`TOOL_HANDLERS = {**BASE_HANDLERS, "task": run_subagent}`（list / dict 解包）。
- 踩坑：`BASE_TOOLS = TOOLS + [TASK_TOOL]` 方向反了，把 task 加进了 base，子代理就能委派了。base/parent 的包含关系方向 = 本章的权限边界。能跑但语义颠倒的错最难查。
- 实现顺序：`{**BASE_HANDLERS, "task": run_subagent}` 执行时 `run_subagent` 必须已定义，注册代码放在它的 def 之后，否则 import 即 NameError。
- Python 名字解析时机（本章循环引用疑问的答案）：**函数体里的全局名字是调用时才解析的**——函数互相引用不会在 import 时报错；**模块级语句是定义时（import 时）就执行的**——里面的名字必须已绑定。所以"会不会循环引用"看的是依赖图方向（parent → run_subagent → SUB → BASE，单向无环），而不是 def 的先后；def 先后只影响模块级语句。
- （边写边补：fresh messages、extract_text、turn cap、dispatch 复用……）

## 元问题清单：新机制来了，从哪些方向自己提问

1. **挂载点**：它以什么形式存在？目前只有四个挂载点：工具（模型主动调）、hook callback（事件触发）、loop 内部逻辑（每轮必跑）、REPL / 系统 prompt（用户侧、纯文本）。三个追问定位：触发者是谁？模型需要感知它吗（要"决定用不用"→ 必须有 schema + description）？它改变控制流还是只观察（观察/拦截 → hook，新能力 → 工具，节奏 → loop）？
2. 注意：**一个机制经常横跨两个挂载点**——todo_write 的计划状态是工具、reminder 是 loop 内联；task 的委派入口是工具、执行体是一整个 loop。更准的拆法：入口 + 执行体 + 状态，分别问挂载点。
3. **状态**：需要持久状态吗？所有者是谁（模块单例 / 实例 / messages 列表）？跨多少轮？多个执行上下文共享还是隔离？（本章 Q9 就是。）
4. **契约**：输入来自谁、输出到哪去？返回值约定和现有惯例一致吗（None = 没意见，str = 干预）？
5. **不变量**：出错时会不会破坏已有不变量（s01 配对规则、user/assistant 交替）？
6. **交互**：新机制 × 每个已有机制两两有没有干扰？（reminder × subagent 曾是漏网之鱼。）
7. **可观测**：离线怎么验收？接口名定什么？
- 回测题：s05 的 reminder 为什么落在 loop 里而不是 hook 里？——hook 回调是无状态的事件响应，"每三轮"需要跨轮计数状态，状态只能放 loop 层。

## 思考与踩坑

- fake client 记录 create 调用时**必须快照 messages**（`[dict(m) for m in messages]`），不能只存引用——实现会在后续轮次继续 append 同一个列表，引用会被污染。真实 API 在调用那一刻就序列化，所以实现没错，错在测试的保真度。
- （边写边补）
