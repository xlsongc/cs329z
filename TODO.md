# TODO

可选改进（不影响测试分数），以及给 P17 设计备忘录攒的素材。

## P10 Terminal

- [x] **重要：截断的同时，把完整输出存进文件，并把路径告诉模型。**
      提示写成：`Full output saved to output_1.txt. To see line N: sed -n 'Np' output_1.txt`
      存在 workspace 里：模型的命令就在那里运行，沙箱第四层也允许读。live 从 8/10 到 9/10。

## P8 Cardinal 工具

- [ ] `read_email` 的截断标记：现在是 `...CloTruncated...`，和正文粘在一起，也没说截断了多少。
      改成类似 ` [truncated: 3000 of 50021 chars shown]`。
      注意 `format_email`（`pipelines/email_qa.py:40`）是 P4 `answer_question` 和 `read_email` 共用的：
      直接改它的话要重跑 `uv run pytest tests/test_email_qa.py`；不想碰 Part 1 的代码，就在 `read_email` 里自己处理。
- [ ] `read_email` 的 description 改通顺，并说明 body 超过 3000 字符会被截断。
- [ ] `email_qa`：`support` 为空时显示 `(none)`，而不是空白。
- [ ] `search_emails` 摘要：现在取 body 的前 200 个字符，可以改成取"匹配到关键词的那一段"。
- [ ] import 方式：`from ..data import load_emails` 改成 `from cs329z_hw1 import data` + `data.load_emails()`，
      这样测试的 monkeypatch 才能替换掉它。
- [ ] `read_email` 每次调用都要遍历全部邮件来找 id。如果太慢，可以像 `get_index` 那样，用 `nonlocal` 懒加载一个 `id -> email` 的 dict。

## P7 Agent loop

- [ ] 空回复（`""`）现在会被当成最终答案，直接 `done`（P9 live test 的 d18）。应该提醒模型再答一次。
- [ ] 回复里有工具调用的 JSON、但没写 `<tool_call>` 标签时，也被当成最终答案（d02）。应该当作格式错误，把反馈发回去。
- [ ] system prompt 补上 "Call one tool per reply"：P9 live test 里 6 道题出现过 "more than one <tool_call>"。
      删掉 "Act, don't announce" 那条，它和 "A reply without a <tool_call> ends the conversation" 重复。
      注意：改 prompt 会让 LM 缓存全部失效，live test 要重新付费，所以几处改动攒在一起做。
- [ ] 重构 `send`：malformed 计数重复了三遍，抽成 `_finish(text, status)` 和 `_count_malformed()`。最好在 P11/P13 之前做。
- [ ] `format_tool_result` 的属性值加引号：`name="{name}" status="{status}"`。
- [ ] unknown_tool / invalid_args 的反馈也走 `format_tool_result`；error 事件的 content 和发给模型的反馈文字保持一致。

## P6 Tool protocol

- [ ] 用新的 system prompt 重跑 live 测试。
- [ ] 修 `_RULES` 里的拼写错误：`onlt`、`descriiption`。

## P17 设计备忘录素材

- 终止规则（Q3）：truncation 也算一个 turn；先检查 turns 再检查 tokens；在超出预算的那一次调用里给出的最终答案仍然算 `done`；最后一个允许的 turn 里的 tool call 照样执行。
- malformed 的定义：parse error、unknown_tool、invalid_args、OutputTruncated 算；tool_error 不算（工具正常运行，只是报错，模型可以据此调整）。连续 3 次才停，中间有一次正常回复就清零。
- "Announce without acting"：prompt 里要求模型需要工具时直接调用，不要只说"我将会……"。
- `aux_lm` 和 `lm` 分开：工具内部的 LLM 调用不算 agent 的轮次，可以用更便宜的模型；测试里各用各的剧本，互不干扰。
- 工具输出的设计（ACI）：`search_emails` 从 1037 tokens 降到 517 tokens。其中 `To:` 列表原来占 58%，改成前 3 个 + "and N more"；压缩空白，只取 200 字符的摘要；只在真正截断时显示标记。
- 索引层和展示层分开：BM25 索引用 `data.email_text`（原文），给模型看的用格式化后的文本。
- Lazy loading：创建 session 时不读邮件库，第一次调用工具时才建索引（闭包 + `nonlocal` 缓存）。
- Agent 的可靠性 = 模型 × harness。

### P9 search_docs：设计决策

- 按行建 chunk（一行就是一段，最长 129 tokens），跳过空行，但保留原始行号，这样搜索结果的 `line` 可以直接当 `read_doc` 的 `start_line`。共 24 份文档、1265 个 chunk。
- `read_doc` 窗口 600 tokens：上限是 1500，但按 1500 读四次就到 6000 了。没读完时，输出末尾告诉模型下一次的 `start_line`。
- snippet 从命中的行开始往下取整行，最多 140 tokens。一开始设 80，看真实输出才发现很多 snippet 只剩标题：

  | SNIPPET_TOKENS | 只剩标题的（共 273 个标题） | 6 个测试查询里，搜一次最多的 tokens |
  |---|---|---|
  | 80 | 82 | 338 |
  | 120 | 10 | 524 |
  | 140 | 0 | 621 |

- 每条结果带日期（`Effective:` / `Posted:` 等整行原文），建索引时提取一次。工具描述提醒模型：后来的公告可能修改旧政策，要比较日期。
- 没有按文档去重：试过的查询里，新公告没有被旧政策挤掉。

### P9 search_docs：live test 的 debug 过程（2026-12-27）

| 版本 | 结果 | 改动 |
|---|---|---|
| 1 | 9/20 | 原来的 prompt |
| 2 | 跑完 11 题，对 5 题（遇到 429 中断） | 加了身份，以及 "you can search the company docs" |
| 3 | **18/20** | 重写规则，见下 |

1. **先分类，不逐题修。** 版本 1 的 11 个错误只有三种：只说不做 7 题（"I'll check the policy."），没搜就放弃 3 题，搜了但没找到 1 题。
2. **定位到哪一层。** 调用过工具的 10 题对了 9 题，没调用的 10 题全错。所以问题在 prompt 和 loop，不在检索。
3. **版本 2 的新问题**：放弃太早，或者反问用户 "if you'd like"。"can search" 只是允许，不是要求；原来的 "answer directly" 也还在。
4. **版本 3 的规则**：公司相关的问题先搜索；说明没有 tool call 的回复会结束对话；结果只指向某一节时，要读那一节；至少换关键词搜两次、并读过最相关的结果，才能说找不到。`search_docs` 的描述也补了一句：snippet 里没有答案就用 `read_doc`。
5. **结果**：被修改过的政策 5 题全对（版本 1 是 2 题）；单次对话最多 2982 tokens，平均 830（上限 6000）。检索代码没有改。

- 剩下的 d02、d18 都是 loop 的问题，见上面 P7。
- 局限：prompt 是看着这 20 题的错误改的，18/20 可能偏乐观，换一批新问题可能会低一些。每个版本只跑了一次。
- 工具层的 bug（`totallines` 拼错、把整个 list 传给格式化函数）确定性测试发现不了，因为它们只测 adapter。要直接调用 `tools.py` 里的工具试一下。
- 省钱的办法：LM 回答有缓存，可以把 `LM._complete` 换成直接报错，离线重放完整对话来分析。429 限流后，prompt 不变就能接着跑，已完成的部分不再收费。

### P10 terminal：输出太长时给模型看什么（备忘录 Q5）

核心想法：**截断不等于丢掉。** 上下文里只放一小段，完整内容存成文件，模型需要时自己去读。

live test 里 t09（打印 6931 行）和它的追问（第 6201 行是什么）的变化：

| 截断方式 | t09 | 追问 |
|---|---|---|
| 只留开头，提示只写字符数 | 错：只看到 251 行，编了个 2,491 | 错：根据 2,491 推出"第 6201 行不存在" |
| 头尾都留，提示写总行数 | 对 | 错：先是空回复，修好后说"看不到"，但没有重新去取 |
| 再加上：完整输出存文件 | 对 | 对：多跑了一次命令，回去取到了第 6201 行 |

- 提示要包含三样：总量（多少行）、现在看到的是哪部分、**怎么拿到剩下的**（能直接照抄的命令）。
  之前的提示只说 "use sed -n"，没说对什么用，而完整输出已经没了，所以模型没有去取。
- 和 P11 的关系：存成文件的输出，压缩对话时可以放心丢掉，之后能再读；只存在于上下文里的，丢了就没了。
- 别的 harness（handout P10）：mini-swe-agent 全部原样给模型；Codex CLI 截断，留头尾；OpenHands、Gemini CLI、Claude Code 截断，并把完整输出存成文件。
