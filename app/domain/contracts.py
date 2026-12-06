PROFILE = {
    "title": "共具里·共享工具借还规程问答",
    "summary": "社区共享工具馆按回合查找借还规程段落，返回版本、段号、原文证据并限制角色可见范围。",
    "direction": "对话检索、段落权限与版本引证",
    "object": "规程版本、独立权限段落、澄清话题、脱敏引证",
    "outcome": "提供有出处的借还答复或拒答，按发布权限逐段变更",
    "workflow": [
        "08:40 导入借出取件、逾时交还和验收的规程段落",
        "08:50 访客在取件问题后追问延误怎么办",
        "09:00 值守员核对同一问题的段落和源版本",
        "09:10 发布员调整内部联系段的权限",
        "09:20 访客重新查询，仍只收到可引用且已脱敏的段落",
    ],
}
RECORDS = [
    {"id": "pickup-window", "topic": "pickup", "title": "到馆取件", "terms": ["pickup", "booking", "取件", "最迟"],
     "source": "GL-PICKUP", "version": 3, "section": "2.1", "access": "public",
     "passage": "请在预约起始时间后 20 分钟内到借出柜台。超时后该预约转候补。"},
    {"id": "pickup-late", "topic": "pickup", "title": "取件延误处理", "terms": ["late", "delay", "pickup", "延误"],
     "source": "GL-PICKUP", "version": 3, "section": "2.3", "access": "public",
     "passage": "预计无法准时取件时，请通过馆内预约页选择改期。有候补的预约不可延长保留时间。"},
    {"id": "return-late", "topic": "return", "title": "归还超时", "terms": ["late", "delay", "return", "延误", "归还"],
     "source": "GL-RETURN", "version": 2, "section": "1.2", "access": "public",
     "passage": "预计不能按时归还时，请用预约页提出延时。已被下位借用人预订的工具须联系柜台安排。"},
    {"id": "intake-inspection", "topic": "inspection", "title": "还件清点", "terms": ["inspection", "intake", "验收", "清点"],
     "source": "GL-INTAKE", "version": 5, "section": "3.1", "access": "staff",
     "passage": "按包装清单逐项点交。值守记录含 contact staff-desk@example.org 与电话 138-1234-5678 的模拟字段。"},
    {"id": "intake-hold", "topic": "inspection", "title": "异常单件暂存", "terms": ["inspection", "hold", "暂存"],
     "source": "GL-INTAKE", "version": 5, "section": "3.3", "access": "publisher",
     "passage": "先建立异常单，再移交挂签架。正文引用不得包含保管码 INTERNAL:INV-731-A。"},
]
POLICY = {"minimum_score": 3, "redact_contacts": True}
OTHER_POLICY = {**POLICY, "minimum_score": 7}
DEMOS = [
    ({"text": "pickup booking"}, "pickup-window"),
    ({"text": "late", "history": ["pickup booking"]}, "pickup-late"),
    ({"text": "late", "history": ["return"]}, "return-late"),
    ({"text": "late"}, None),
    ({"text": "inspection intake"}, None),
]
COMMANDS = {
    "revise-passage": "以预期版本和段号编辑引证段落",
    "change-access": "发布员按预期版本单独更改段落可见范围",
}
