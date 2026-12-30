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
    ("视觉语言模型", "VLM", "vision language model", "vision-language model"),
    ("生成式人工智能", "生成式AI", "生成式 AI", "generative AI"),
    ("文本生成视频", "文生视频", "text to video", "text-to-video"),
    ("文本生成图像", "文生图", "text to image", "text-to-image"),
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


# Short terms must not match fragments such as RAG in storage or AI in training.
ACRONYM = re.compile(r"[a-z]{2,4}")


def contains(text, term):
    if ACRONYM.fullmatch(term):
        return re.search(r"(?<![a-z0-9])" + term + r"(?![a-z0-9])", text) is not None
    return term in text


def match_score(row, words, groups):
    title = topic_key(row.get("title") or "")
    body = topic_key(
        " ".join(
            filter(
                None,
                [
                    title,
                    row["text"],
                    row.get("organizer"),
                    row.get("venue"),
                    *row.get("variants", []),
                ],
            )
        )
    )
    word_hits = [contains(body, w) for w in words]
    matched = [g for g in groups if any(contains(body, w) for w in g)]
    if not all(word_hits) or (groups and not matched):
        return all(word_hits), not groups or bool(matched), 0
    # One vote per requested subject, regardless of how many synonyms are present.
    score = sum(4 if contains(title, w) else 1 for w in words)
    score += sum(4 if any(contains(title, w) for w in g) else 1 for g in matched)
    return True, True, score
