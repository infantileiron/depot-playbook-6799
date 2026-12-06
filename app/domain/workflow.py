from .conversation import ACCESS, terms


def _existing(payload, records):
    row = next((r for r in records if r["id"] == payload.get("id") and not r.get("withdrawn")), None)
    expected = payload.get("expected_version")
    if row is None or type(expected) is not int or row["version"] != expected:
        raise ValueError("段落不存在或预期源版本已变化")
    return row


def _passage(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 1500:
        raise ValueError("规程内容须为 1 至 1,500 字")
    return value.strip()


def apply(command, payload, records, policy, context):
    role = context.get("role")
    if command == "change-access":
        if set(payload) != {"id", "expected_version", "access"}:
            raise ValueError("权限修改须指定段落、预期版次和可见级别")
        if role != "publisher":
            raise ValueError("权限修改只允许发布员执行")
        access = payload["access"]
        if not isinstance(access, str) or access not in ACCESS:
            raise ValueError("可见范围须为 public、staff 或 publisher")
        row = _existing(payload, records)
        changed = dict(row, access=access, version=row["version"] + 1)
    elif command == "revise-passage":
        if set(payload) != {"id", "expected_version", "passage", "terms"}:
            raise ValueError("段落修订须指定段落、预期版次、新正文与检索词")
        row = _existing(payload, records)
        if role not in {"editor", "publisher"} or (row["access"] == "publisher" and role != "publisher"):
            raise ValueError("当前角色无权编辑该段")
        values = payload["terms"]
        if not isinstance(values, list) or not 1 <= len(values) <= 20:
            raise ValueError("请提供 1 至 20 个独立检索词")
        normalized = []
        for value in values:
            tokens = terms(value)
            if len(tokens) != 1:
                raise ValueError("每个检索词须标准化为一个词")
            normalized.extend(tokens)
        changed = dict(row, passage=_passage(payload["passage"]), terms=sorted(set(normalized)),
                       version=row["version"] + 1)
    else:
        raise ValueError("未知规程维护动作")
    return {"changes": [changed], "response": {"id": changed["id"], "version": changed["version"],
                                              "access": changed["access"]}}
