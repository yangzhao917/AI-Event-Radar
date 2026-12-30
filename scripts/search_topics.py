"""Shared topic vocabulary and expansion order for search planning and filtering."""

import re
import unicodedata

MAX_TOPICS = 12
MAX_TERMS_PER_TOPIC = 4
MAX_SEARCH_TERMS = MAX_TOPICS * MAX_TERMS_PER_TOPIC

TOPIC_GROUPS = (
    ("人工智能安全", "AI安全", "AI 安全", "AI Safety"),
    ("大模型安全", "LLM安全", "LLM 安全", "LLM Safety"),
    ("机器人灵巧手", "灵巧手", "dexterous hand"),
    (
        "检索增强生成",
        "RAG",
        "retrieval augmented generation",
        "retrieval-augmented generation",
    ),
    ("提示词工程", "提示工程", "prompt engineering"),
    ("模型上下文协议", "MCP", "model context protocol"),
)


def topic_key(word):
    return " ".join(unicodedata.normalize("NFKC", word).casefold().split())


TOPIC_ALIASES = {topic_key(word): group for group in TOPIC_GROUPS for word in group}


TOPIC_PATTERN = re.compile(
    r"(?<![a-z0-9])(?:"
    + "|".join(re.escape(word) for word in sorted(TOPIC_ALIASES, key=len, reverse=True))
    + r")(?![a-z0-9])",
    re.IGNORECASE,
)


def search_terms(groups):
    return [
        group[i]
        for i in range(MAX_TERMS_PER_TOPIC)
        for group in groups
        if i < len(group)
    ]
