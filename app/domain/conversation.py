import re
import unicodedata
from collections import Counter

TOKENS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
EMAIL = re.compile(r"(?i)[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d[- ]?\d{4}[- ]?\d{4}(?!\d)")
INTERNAL = re.compile(r"(?i)\binternal:[a-z0-9_-]+")
ROLE_LEVEL = {"viewer": 0, "editor": 1, "publisher": 2}
ACCESS = {"public": 0, "staff": 1, "publisher": 2}
TOPIC_TOKENS = {
    "pickup": {"pickup", "booking", "取件"},
    "return": {"return", "归还", "交还"},
    "inspection": {"inspection", "intake", "验收", "清点", "暂存"},
}


def terms(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 180:
        raise ValueError("问句须为 1 至 180 字")
    return set(TOKENS.findall(unicodedata.normalize("NFKC", text).casefold()))


def lexical_matches(tokens, vocabulary):
    contained = {key for key in vocabulary if any(ord(ch) > 127 for ch in key)
                 and any(key in word for word in tokens)}
    return (tokens & vocabulary) | contained


def topic_for(tokens):
    matches = [topic for topic, vocabulary in TOPIC_TOKENS.items() if lexical_matches(tokens, vocabulary)]
    return matches[0] if len(matches) == 1 else None


def parse(query):
    if set(query) - {"text", "history", "limit"}:
        raise ValueError("问句只接受 text、history、limit")
    history = query.get("history", [])
    if not isinstance(history, list) or len(history) > 4:
        raise ValueError("history 最多接受四轮用户问句")
    previous = [terms(value) for value in history]
    current = terms(query.get("text", ""))
    explicit = topic_for(current)
    latest = next((value for tokens in reversed(previous) if (value := topic_for(tokens))), None)
    limit = query.get("limit", 3)
    if type(limit) is not int or not 1 <= limit <= 5:
        raise ValueError("limit 须为 1 至 5 的整数")
    return current, explicit or latest, limit


def visible(records, context):
    level = ROLE_LEVEL.get(context.get("role"), 0)
    return [row for row in records if not row.get("withdrawn") and level >= ACCESS[row["access"]]]


def score_rows(rows, tokens, topic, threshold):
    result = []
    frequencies = Counter(key for row in rows for key in set(row["terms"]))
    for row in rows:
        hits = lexical_matches(tokens, set(row["terms"]))
        if not hits or (topic and row["topic"] != topic):
            continue
        score = sum(3 if frequencies[hit] == 1 else 2 for hit in hits) + (2 if topic == row["topic"] else 0)
        if score >= threshold:
            result.append((score, row, sorted(hits)))
    return sorted(result, key=lambda entry: (-entry[0], -entry[1]["version"], entry[1]["id"]))


def redact(text, redact_contacts):
    count = 0
    if redact_contacts:
        text, emails = EMAIL.subn("[联系信息已隐藏]", text)
        text, phones = PHONE.subn("[联系信息已隐藏]", text)
        count = emails + phones
    text, internal = INTERNAL.subn("[内部编号已隐藏]", text)
    return text, count + internal
