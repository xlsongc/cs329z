from ..tokens import count_message_tokens

SUMMARY_MAX_CHARS = 2000  # prompt 里要求 1000 字符，模型可能写超，这里兜底
SUMMARY_PROMPT_TOKENS = 500  # 给写摘要的 prompt 自己留的空间

def compact(messages: list[dict], budget: int) -> list[dict]:
    """返回一份不超预算的messages, 不改之前的列表"""
    result = list(messages)
    for i in range(len(result)):
        if count_message_tokens(result) <= budget: # 这里是如果没有超过budget就直接跳过这一轮的压缩 
            break
        # TODO1:
        if result[i]["role"] != "user" or not result[i]["content"].startswith("<tool_result"):
            continue
        # TODO2:模型还没看过的 那条 跳过
        if i == len(result) - 1:
            continue
        # TODO3：进行工具内容的压缩
        result[i] = {"role": "user", "content": "<old tool result removed to save space; call the tool again if you need it>"}
    # TODO4: 工具输出内容删除之后如果还超，考虑删除旧的工具调用空间，找到最旧的一条工具调用，标记为i
    while count_message_tokens(result) > budget:
        found = False
        for i in range(len(result) - 1):
            if result[i]["role"] == "user" and result[i]["content"].startswith("<old tool"):
                found = True
                del(result[i-1:i+1])
                break
        if not found:
            break
    return result

def summarize(old: list[dict], aux_lm) -> str:
    """把旧对话写成一段摘要"""
    message_list = [f"role: {mes['role']}; content: {mes['content']}" for mes in old]
    text = "\n".join(message_list)
    prompt = (
        "Summarize the conversation below between a user and an assistant. "
        "The assistant will see only your summary, not the original messages.\n"
        "Always keep:\n"
        "- every requirement, rule or preference the user stated, including what NOT to do\n"
        "- numbers, dates, names, places and reference codes, copied exactly as written\n"
        "- what was asked and what was done or decided\n"
        "Leave out greetings and repeated details. Write at most 1000 characters.\n\n"
        f"Conversation:\n{text}"
    )
    return aux_lm([{"role":"user", "content": prompt}])

def fold_history(messages: list[dict], current: int, budget: int, aux_lm) -> list[dict]:
    """把当前用户消息之前的旧对话换成一条摘要。current 是当前用户消息的位置。"""
    # 写摘要也是一次模型调用，同样不能超预算，所以先删旧的工具内容
    limit = budget - SUMMARY_PROMPT_TOKENS
    old = compact(messages[1:current], limit)
    # 没有工具内容可删还超，就掐掉最长那条的中间，直到放得下。
    # 掐掉的内容摘要里就没有了，所以先掐模型的回答，实在不够才动用户的话
    while count_message_tokens(old) > limit:
        long = [k for k in range(len(old)) if len(old[k]["content"]) >= 100]
        if not long:  # 都很短了，再掐也没用
            break
        answers = [k for k in long if old[k]["role"] == "assistant"]
        i = max(answers or long, key=lambda k: len(old[k]["content"]))
        content = old[i]["content"]
        quarter = len(content) // 4
        old[i] = {"role": old[i]["role"], "content": content[:quarter] + " ... " + content[-quarter:]}
    summary = summarize(old, aux_lm)[:SUMMARY_MAX_CHARS]
    note = {"role": "user", "content": f"<summary of earlier conversation>\n{summary}\n</summary>"}
    return [messages[0], note] + messages[current:]
