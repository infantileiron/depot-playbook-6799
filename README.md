# 共具里·共享工具借还规程问答

社区共享工具馆按回合查找借还规程段落，返回版本、段号、原文证据并限制角色可见范围。

## 本地运行

运行环境为 Python 3.11.2。只使用标准库，SQLite 以 WAL 模式保存状态。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app deltas --limit 4
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m unittest
```

正常样例首条结果为 `pickup-window`。异常样例结果为空或需澄清。

## 业务流程

- 08:40 导入借出取件、逾时交还和验收的规程段落
- 08:50 访客在取件问题后追问延误怎么办
- 09:00 值守员核对同一问题的段落和源版本
- 09:10 发布员调整内部联系段的权限
- 09:20 访客重新查询，仍只收到可引用且已脱敏的段落

## HTTP 服务

设置三个不同的 CATALOG_*_TOKEN 后运行 `python3 -m app serve --seed`。使用 Docker 时，也可运行 `docker compose up --build`。默认绑定同机的 8000 端口。

可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。
