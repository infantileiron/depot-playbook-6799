from .conversation import parse, redact, score_rows, visible


def evaluate(query, records, policy, context):
    tokens, topic, limit = parse(query)
    if not isinstance(policy.get("redact_contacts"), bool):
        raise ValueError("redact_contacts 须为布尔值")
    threshold = policy.get("minimum_score")
    if type(threshold) is not int or not 2 <= threshold <= 24:
        raise ValueError("minimum_score 须为 2 至 24 的整数")
    ranked = score_rows(visible(records, context), tokens, topic, 2)
    ambiguous = topic is None and ranked and len({
        row["topic"] for score, row, _ in ranked if score == ranked[0][0]
    }) > 1
    candidates = [entry for entry in ranked if entry[0] >= threshold]
    if ambiguous or not candidates:
        return {"items": [], "metadata": {"status": "clarify" if ambiguous else "abstain",
                                           "recognized_topic": topic,
                                           "reply": "请补充取件、归还或验收及具体情形。"}}
    items = []
    for score, row, hits in candidates[:limit]:
        evidence, count = redact(row["passage"], policy["redact_contacts"])
        label, title_count = redact(row["title"], policy["redact_contacts"])
        items.append({
            "id": row["id"], "title": label, "passage": evidence, "score": score,
            "redaction_count": count + title_count, "matched_terms": hits,
            "citation": {"source": row["source"], "document_version": row["version"], "section": row["section"]},
        })
    return {"items": items, "metadata": {"status": "cited", "recognized_topic": topic}}
