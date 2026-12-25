# TODO

可选改进（不影响测试分数），以及给 P17 设计备忘录攒的素材。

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
