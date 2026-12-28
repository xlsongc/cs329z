from ..tokens import count_message_tokens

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