"""摘要这一步的测试：原话离开上下文之后，用户的要求还能不能用。

课程的测试走不到写摘要这一步（删工具内容就够了），所以这里用纯聊天，
没有工具内容可删，聊到超预算就一定会写摘要。
"""

import pytest

from cs329z_hw1 import adapters
from cs329z_hw1.types import AgentConfig
from tests.fixture_tools import make_fixture_tools
from tests.helpers import contains
from tests.test_compaction import (
    COMPACTION_BUDGET,
    CONSTRAINT_MESSAGE,
    FINAL_QUESTION,
    ScriptThenLive,
    assert_within_budget,
)

CHAT_TURNS = 40  # 第 35 轮左右超预算
GOOD_SUMMARY = "Budget cap: 18,450 dollars. The offsite must be in Boulder, not in Oakland."


def chat_message(i: int) -> str:
    return f"Request {i}: " + "please note this detail about the offsite plan. " * 6


def run_chat(final_lm, aux_lm):
    """先说两个要求，再用台词聊 40 轮，最后一问交给 final_lm。"""
    aux_calls = []

    def recording_aux(messages):
        aux_calls.append(messages)
        return aux_lm(messages)

    lm = ScriptThenLive(["Noted."] * (CHAT_TURNS + 1), final_lm)
    config = AgentConfig(context_budget=COMPACTION_BUDGET, aux_lm=recording_aux)
    session = adapters.run_agent_session(lm, make_fixture_tools().tools, config)
    session.send(CONSTRAINT_MESSAGE)
    for i in range(CHAT_TURNS):
        session.send(chat_message(i))
    result = session.send(FINAL_QUESTION)
    return lm, aux_calls, result


def check_only_summary_has_the_constraints(lm, aux_calls):
    """最后一次调用里，原话不在了，两个要求只出现在摘要里。"""
    assert len(aux_calls) == 1, f"摘要应该只写一次，实际写了 {len(aux_calls)} 次"
    assert_within_budget(aux_calls, COMPACTION_BUDGET)
    assert_within_budget(lm.calls, COMPACTION_BUDGET)

    contents = [m["content"] for m in lm.calls[-1]]
    assert not any(CONSTRAINT_MESSAGE in c for c in contents), "原话还在，这个测试就证明不了摘要有用"
    for fact in ("18,450", "Boulder"):
        holders = [c for c in contents if fact in c]
        assert len(holders) == 1 and holders[0].startswith("<summary"), (
            f"{fact} 应该只出现在摘要里，实际出现在 {len(holders)} 条消息里"
        )


def test_original_message_is_replaced_by_the_summary():
    lm, aux_calls, result = run_chat(lambda messages: "Done.", lambda messages: GOOD_SUMMARY)
    assert result.status == "done"
    assert any(CONSTRAINT_MESSAGE in m["content"] for m in aux_calls[0]), "写摘要的模型没看到原话"
    check_only_summary_has_the_constraints(lm, aux_calls)


@pytest.mark.live
def test_live_constraint_survives_in_the_summary(live_lm, live_aux):
    """2 次真调用：写一次摘要，回答最后一问。"""
    lm, aux_calls, result = run_chat(live_lm, live_aux)
    summary = next((m["content"] for m in lm.calls[-1] if m["content"].startswith("<summary")), "没有摘要")
    print(f"\n{summary}\n\nanswer: {result.text!r}")
    check_only_summary_has_the_constraints(lm, aux_calls)
    assert contains(result.text, "18,450") or contains(result.text, "18450")
    assert contains(result.text, "Boulder")
