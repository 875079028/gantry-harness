"""Custom agent tools."""

from langchain_core.tools import tool
from langgraph.types import interrupt


@tool
def ask_user(question: str) -> str:
    """当缺少关键信息、需要用户在多个方案中做选择、或需要用户确认时，
    调用此工具向用户提问。工具返回值就是用户的回答。
    不要用它询问可以自行合理推断的细节。"""
    return interrupt({"kind": "user_input", "prompt": question})