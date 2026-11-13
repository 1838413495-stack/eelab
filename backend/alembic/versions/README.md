# alembic/versions

基线迁移是 `429fe21c8dba_core_tables.py`（#5，32 张表）。往这个目录加迁移时守两条规则：

1. **降级里不要写 `op.drop_index`。** MySQL 禁止删除仍被外键使用的索引（错误 1553，`SET FOREIGN_KEY_CHECKS=0`
   也挡不住），而 `DROP TABLE` 本来就会连带删掉表上的索引。autogenerate 会照样生成一批 `drop_index`，
   提交前手工删掉，否则 `downgrade base` 会卡在半途留下半个库。基线迁移的 `downgrade()` 已按此处理。
2. **业务模块新建 `models.py` 后，同步在 `../env.py` 补一行导入。** 只有被导入的模型才参与 autogenerate，
   漏导入的表现是"迁移跑成功但库里没有这张表"。`tests/test_data_models.py::test_metadata_covers_every_module_model`
   会拦住它。

`UTCDateTime` 由 `env.py::render_item` 渲染成 `UTCDateTime()`，迁移文件顶部会多出
`from app.db.types import UTCDateTime` 一行导入——这是预期的，不要手工换成 `sa.DateTime()`。

本目录不进 ruff 与 mypy 的目标范围（CI 只查 `app tests scripts`）：autogenerate 生成的 `sa.Column(...)`
行普遍超过 100 字符，格式化只会把每次生成的 diff 变成排版噪声。若将来把 `alembic/` 纳入检查，
需要长行时用局部 `# noqa: E501` 豁免，不要为此放开全局配置。

改动这个目录后，验证顺序（需要一个可丢弃的空库，见 `docs/data-model.md` 第 6 节）：

```bash
MIGRATION_TEST_URL='mysql+pymysql://…/eelab_migration_test?charset=utf8mb4' uv run pytest tests/test_migrations.py
uv run alembic upgrade head && uv run alembic check && uv run alembic downgrade base && uv run alembic upgrade head
uv run alembic upgrade base:head --sql >/dev/null && uv run alembic downgrade head:base --sql >/dev/null
```
