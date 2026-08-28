# s03+s04 · 章末复盘

> 章末亲自写：遇到的问题、怎么解决的、收获总结。

## 遇到的问题

1. 虽然想的很简单，Hooks 和 Permission 的实现，它的作用听起来都挺直接，但是实现起来发现缺乏实践经验，也不太了解最佳实践要怎么做，就导致问题很多。缺乏框架，无从下手。
2. 一开始尝试在最后的 REPL 里直接嵌入 `UserPromptSubmit` 的 Hook，发现嵌入之后并没有做好返回值和如何消费的规定约定，同时也没有做到与具体 callback 函数无关的原则。

## 怎么解决的

1. 对于 Hooks 从 register 到 trigger，一开始实现发现问题，不知道怎么写，也没有标准化流程。就借助 AI 辅助，让它提示我最佳实践应该怎么做，以及对应需要的技术知识，比如不定数量的传参使用 `*args` 这些。
2. 对于 Hook 它的认识不太清楚，和 AI 交流，包括学习原仓库，得到了答案。各个 Hooks 根据它们的触发机制分为不同的 Event，每个 Event 对应一个 Hook，Hook 里有多个 Callback，每个 Callback 它所接受的参数都是相同的，都是到了那个 Event 有什么参数，那就传给它什么。

## 收获总结
1. UserPromptSubmit, Stop, PreToolUse, PostToolUse，每个是一个字符串，对应一个 callback 函数的列表。当对应的 event 发生时，调用对应的**所有** callback
2. 这里有一个问题，同一个 event 里的不同 callback 函数，如何给它们传参呢？答案是没法也不需要区分，**触发 event 那一刻有什么参数，就给各个 callback 函数就传什么**, hook register 只负责触发
   a. UserPromptSubmit (安全性检查等): query str; 
   b. PreToolUse (权限): block (有且仅有 block)
   c. PostToolUse (上下文压缩, 记忆): block + output
   d. Stop (记忆, 强制续写): messages
4. 通过返回值判断。None 代表没问题, non-None 代表该函数要干预
5. 按注册顺序执行。PreToolUse 干预 = 拦截; Stop 干预 = 强制继续。同一个 event 多个 callback, 第一个返回 non-None 决定执行顺序，后面的短路不执行。短路是不会跨 block 的, 后面不执行指的是，对于同一个 block, callback 列表里第一个 non-None, 列表后面就不执行了

**所有 callback 及其在 hook 中的 wrapper, 都遵循同一个接口约定：返回 None 代表”我没意见“；返回的第一个 non-None 代表”我要干预“，而且第一个 non-None 就会导致短路。non-None 具体意味着什么, 是和 event 绑定的。一个 event 下只应该放 non-None 含义符合的 callback, 如 PreToolUse 是 deny 原因, Stop 是强制继续的消息, ...**
也因此，如果你想放一个 non-None 的含义是要对工具结果进行包装的 callback 到 PreToolUse, 那不行，因为不符合返回值含义的约定，必须定义新的 Hook，或者把它放到合适的 Hook 里。

Stop 回调只收到 messages，而"是否被 max_tokens 截断"这个信息在 resp.stop_reason 里，messages 里看不出来（content block 不携带 stop_reason）。所以"截断续写"这个策略要成立，需要扩展 Stop 事件的签名：
```
trigger_hooks("Stop", messages, resp)   # 触发点多传一个 resp
  # 回调: def continuation_hook(messages, resp):
  #           if resp.stop_reason == "max_tokens":
  #               return "Your answer was truncated. Please continue."
  #           return None
```

这又回到你自己写过的原则：**触发点那一刻手里有什么、回调需要什么，就传什么——签名是事件的契约，不够用就显式改契约**，而不是让 loop 替回调做判断（loop 本身不因为 callback 膨胀，否则可能无止境扩张）。