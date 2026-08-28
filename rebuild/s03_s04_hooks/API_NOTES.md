# s03+s04 · Hooks & Permission 过程笔记

> 合并形态：直接按 s04 写——loop 里只有 hook 触发点；s03 的三关权限作为
> PreToolUse hook 注册进去。过程中随时记录，可请 Claude 补充。

## 1. Hook 机制设计（我的答案）

1. 事件集合与注册表结构：`UserPromptSubmit` / `PreToolUse` / `PostToolUse` / `Stop`
   四个固定事件；HOOKS 是 dict，key 为事件名，value 为回调函数列表。
2. register_hook 语义：往对应事件的列表里 append 函数引用（注册时不执行）。
3. 各事件回调签名——**触发点那一刻手里有什么，就传什么**；机制不区分参数，
   签名是触发点与回调之间的约定：
   - `UserPromptSubmit`：query str（安全性检查等）
   - `PreToolUse`：block（有且仅有 block；权限）
   - `PostToolUse`：block + output（上下文压缩、记忆）
   - `Stop`：messages（记忆、强制续写）
4. 返回值约定：`None` = 没意见，放行；非 `None` = 干预。PreToolUse 干预 = 拦截
   （返回值即 deny 原因，成为 tool_result 内容）；Stop 干预 = 强制继续（返回值
   作为 user 消息塞回，loop 不退出）。
5. 多回调顺序与短路：按注册顺序执行，第一个返回非 None 的决定结果，后面的
   短路。**短路作用域是"某事件的一次触发"，不跨 block**——一轮里多个 tool_use
   block 各自独立触发一轮回调链，互不影响。
6. 侵入下限的判定标准：不是触发点的行数，是 **loop 里有没有出现具体策略的
   名字**。触发点三要素 = 事件名 + 位置 + 消费职责；消费分支（如 PreToolUse
   被拒后回填 tool_result）是触发点的工作，不算侵入。s03 的
   `check_permission(block)` 把策略名写进 loop 是侵入；s04 的
   `trigger_hooks("PreToolUse", block)` 只有事件名，不是。
7. 返回值必须有消费者：每个事件的返回值"有没有、由谁消费"是设计时就定的，
   不能暧昧。案例：UserPromptSubmit 从"flag 拦截"简化为"忽略返回值"后，
   要么显式只作日志用，要么恢复拦截判断——回调返回了原因却没人接收，
   信息就断在中间。

## 2. 三关权限 → hook 的映射

- 危险 = 模式 × 这个工具拿它做什么的效果，不是文本本身 → 检测逻辑按工具
  专门化，不扫描所有 input value。
- Gate 1 hard deny list：只管 bash 的 command，命中自动拒，不问用户。
- Gate 2 规则匹配：路径逃逸管 read/write/edit 三个工具；destructive keywords
  管 bash。命中不自动拒，转 Gate 3。
- Gate 3 用户批准：不是独立规则集，是 Gate 2 命中后的**处置动作**（打印
  工具+参数+原因，input() y/N）。
- 管线 = 两关检查 + 两种处置（auto-deny / ask-user）。
- 单 hook 全做 vs 多 hook 按序注册——我的选择与理由：（待填）
- 规则表形态（备选）：纯数据列表，每行 = 适用工具（可多个）+ 判定 + 动作；
  按"检查项"组织而非按工具组织，顺序即管线顺序，将来可搬进配置文件。
  （当前先用 if-else 最简实现，规则表留作变体）

## 3. register_hook / trigger_hooks 的实现机制

### register_hook：一次注册一个函数

- 签名 `(event, callback)` 两个参数；列表已存在于 HOOKS 内（初始为空列表），
  register 就是往对应列表 append。
- **传 `check_permission`（函数对象）而非 `check_permission()`（调用）**——
  注册时只存引用，触发那一刻才执行。
- 这层包装控制失败模式：事件名打错（`"PreTooUse"`）应显式 KeyError 报错；
  直接操作 `HOOKS[...]` 可能静默创建新 key，回调永不触发还查不出来。

### trigger_hooks：可变参数靠 `*args`，机制是"打包 → 透传 → 拆包"

- 定义时 `def f(*args)`：把所有多余位置参数打包成 tuple；
  调用时 `callback(*args)`：把 tuple 拆包回位置参数（对称逆操作）。
- trigger_hooks 是透明管道：入口打包触发点给的一切，出口原样喂给每个回调。
  **它不知道也不需要知道每个事件有几个参数**——参数数量是触发点与回调签名
  之间的约定，管道不参与。这就是同一套机制能服务四种签名不同事件的原因：

  ```
  trigger_hooks("PreToolUse", blk)      → args=(blk,)     → callback(blk)
  trigger_hooks("PostToolUse", blk, o)  → args=(blk, o)   → callback(blk, o)
  trigger_hooks("Stop", msgs)           → args=(msgs,)    → callback(msgs)
  ```

### 空列表 = 无人有意见

trigger_hooks 对一个没注册任何回调的事件返回 None，触发点不需要特判"这个
事件有没有 hook"——空即放行。这让"先挂触发点、后加回调"的开发顺序成立。

## 4. 踩坑记录

- （待填）被 block 的 tool_use 也必须回填 tool_result，否则破坏配对规则 → 400。

### 坑 1：把 hook 机制代码内联进触发点（REPL 里的 for+flag 体操）

**现象**：第一版 UserPromptSubmit 直接在 REPL 里手写
`for callback in HOOKS[...]` + `flag` + `break` + `continue` 来判断是否拦截。

**问题**：
1. 机制代码（怎么遍历、怎么短路）侵入业务流程——触发点应该只有一行
   `trigger_hooks(event, *args)`，机制只写一次、住在 trigger_hooks 里。
2. `flag` 变量是内联的副产物：为了把循环内的判决搬到循环外。**普适信号：
   循环外设 flag、循环内 break、循环外再判 flag → 这段循环想成为一个函数。**
3. 同样的体操 PreToolUse / PostToolUse / Stop 还要写三遍，短路语义要在
   四处手工保持一致，改一处忘三处行为就分叉。
4. 回调返回的 reason 被丢弃，警告文案是 REPL 硬编码的通用句子——
   "谁负责告诉用户为什么被拦"要想清楚，信息不该断在中间。

**修法**：遍历+短路提升为 `trigger_hooks(event, *args)`，各触发点各收一行。

### 坑 2：类型标注 `callback: function` 模块加载即 NameError

Python 的参数标注在 `def` 执行时就被求值，`function` 不是内置类型，模块一
import 就炸，根本轮不到调用。要么不写标注，要么
`from typing import Callable` 后用 `Callable`。

### 坑 3：`is_relative_to` 前必须先拼 WORKDIR 再 resolve（相对路径误判）

**现象**（test_hooks.py::test_write_inside_workspace_relative_path_allowed 抓到）：
模型写工作区内的普通相对路径 `notes.txt`，被权限误判为"超出工作区"而拒绝。

**原因**：`Path("notes.txt")` 是相对路径，相对路径和绝对路径 WORKDIR 比较
`is_relative_to` 永远是 False——不是"逃逸了"，是"根本没法比"。

**修法**：s02 的 `safe_path` 里已有正确解法——先 `WORKDIR / path` 拼接、
`.resolve()` 解析为绝对路径，再做包含判断。check_permission 里不能 raise，
只报告，所以要把 safe_path 的"判断"部分借过来而不是直接调它。（已修）

### 坑 4：Stop 的"强制继续"语义断裂（已知不一致，待决策）

契约（§1 第 4 条）承诺"Stop 干预 = 强制继续"，但 loop 里
`trigger_hooks("Stop", messages)` 的返回值被丢弃——返回非 None 的 Stop 回调
被静默忽略。原版这里消费返回值：非 None 就 append 成 user 消息并 continue。
当前实现选择 Stop 仅观察（loop 里注释明示不做返回值约定）。
**待收尾二选一**：补上消费分支兑现契约，或把契约改成"Stop 仅观察"。

### 坑 5：PostToolUse 只对已知工具触发（已修）

最初 `trigger_hooks("PostToolUse", ...)` 写在 `tool_handler is not None` 分支
内部，unknown 工具的调用不触发 PostToolUse——审计类回调恰恰最不该漏掉
unknown 调用。原版在执行后无条件触发。修法：把 unknown 分支并入主流程
（`output = f"Unknown: {name}" if handler is None else handler(**args)`），
PostToolUse 在 append 之后无条件触发。

### 坑 6：destructive 关键词无词边界（已修）

`"rm"` 子串匹配会误命中 `format`、`warmup` 等含 "rm" 的命令 → 无辜命令被
拉去问用户。原版的 `"rm "`（带尾空格）不是随手写的。教训：关键词匹配的
误报面要想清楚，权限规则宁可漏报给用户判断，也不要高频误报消耗信任。

## 5. 与原版的关键差异（章末对比时补充）

- 原版 s03：`if not check_permission(block)` 硬编码在 loop 里
- 原版 s04：`trigger_hooks("PreToolUse", block)`，permission 只是众多 hook 之一
- 我的实现：（待填）

## 6. 顺带发现

- run_bash 里的 in-handler deny list（s02 遗留）：**已移除**。权限职责归
  PreToolUse hook 单点承担，工具实现只负责执行——这正是 s03→s04 的核心教训
  （权限不该散在工具实现或 loop 里）。移除前存在两层 deny list 且内容不一致，
  是双重维护负担。
