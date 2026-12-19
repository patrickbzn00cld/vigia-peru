"""A scripted stand-in for a chat model, so the agent graph runs without an API key."""

from langchain_core.messages import AIMessage


def tool_call(name, args, call_id="call_1"):
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
        usage_metadata={"input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050},
    )


def text(content):
    return AIMessage(
        content=content,
        usage_metadata={"input_tokens": 1500, "output_tokens": 100, "total_tokens": 1600},
    )


class ScriptedModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []
        self.bound_tools = None

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self

    def invoke(self, messages):
        self.seen.append(list(messages))
        if not self.replies:
            raise AssertionError("ScriptedModel ran out of replies")
        return self.replies.pop(0)
