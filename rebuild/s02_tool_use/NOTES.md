# s02 · Rebuild Notes

> Write this yourself at the end of the chapter.

## 遇到的问题

1. 如何从上一章的固定一个工具，改进为这一节的有一个工具列表，可供模型选择和分发？
2. 具体 Bash 相关的很多工具涉及到文件操作相关逻辑还有库函数的使用。

## 怎么解决的

1. 使用 tool handlers 本质就是一个 object name 就是工具名，value 就是工具对应执行的函数。这样模型说它要调用这个工具，那就调用对应的函数。并且每个工具有 name、 description 和 input schema。这样让模型根据 schema 里的 properties 直接用 JSON 的形式给出参数。用于拆包后调用函数。
2. 了解了 `pathlib.Path`， `str` 相关的常用 API，如 `path.resolve()`, `path.is_relative_to(DIR)`, `path.read_text()`, `path.write_text()`, `str.replace(old, new, count)`, `path.glob(pattern)`。

## 收获总结

1. 具体的 API 格式和参数很难说之后能一直记得住，关键是知道我想实验这个工具有哪些已有的库，它已经可以提供支持，并且对于每个工具它的输入输出，以及可能要考虑的边界情况，有所了解。**参数细节会忘，但接口的形状不该忘**：tools 有三个字段、tool_use block 有四个字段、结果走 user 角色的 tool_result 回传、stop_reason 驱动 loop...
2. 工具输入和输出的含义。输入当然就是模型为了调用这个工具所要传入的参数。输出的含义其实是告诉模型，这个工具的执行情况。对于 read，我们很好理解，要让模型能看到它读了什么。但对于 write 或者 edit，还有 glob，它执行成功和失败也有相应的返回。比如 write 执行成功，就让模型知道写入了多少个字符或者字节，本质上是要让模型对环境的修改有所感知。**tool_result 是模型感知环境的唯一感官，静默失败等于让模型失明**
3. **Loop 的不变性**。本章从 1 个工具扩展到 5 个工具，agent_loop 的骨架一行没动，只是把写死的 `run_bash(...)` 换成 `TOOL_HANDLERS[name](**input)`。可扩展性来自注册 + 分发，而不是改控制流——这是 harness 架构最核心的收获。
4. **错误也是数据，走同一条通道**。未知工具名、bash 超时这些失败路径不抛异常、不崩溃，而是翻译成 tool_result 送回上下文，**模型据此自我纠正。系统的韧性来自反馈回路，不来自事前预防。**