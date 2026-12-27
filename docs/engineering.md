# 换一台机器还能完整检出吗？

Git 可以在同一个提交中保存仅大小写不同的两个名字。换到不区分大小写的文件系统后，这两个名字可能落在同一路径上。单纯比对每个文件的字节摘要无法发现这个风险。

~~~sh
python -m unittest discover -s tests -p test_migration_audit.py -v
python skills/github-migration-audit/scripts/audit.py --repo . --redact
~~~

第一条命令用临时仓库构造冲突，第二条检查当前仓库提交。测试不依赖本机能够同时创建两个同名文件。它将第二个名字直接写入临时 Git 索引，再提交并检查报告。

| 场景 | 工具行为 |
| --- | --- |
| 已提交的两个路径在大小写折叠和 NFC 规范化后相同 | REVIEW，按冲突路径组计数。脱敏输出不含原名 |
| 基线 JSON 含重复字段或重复的文件名 | UNKNOWN，拒绝用最后一项覆盖前一项 |
| 嵌套文档通过斜杠开头的路径引用根目录文件 | 从仓库根解析，保留不存在的目标及越界提示 |

核查包含隐式目录。规范化是跨平台预警，不能保证目标系统支持全部文件名。确认冲突后先保留两份原件，核实目标文件系统和引用关系，再决定是否重命名。工具不会写入被查仓库。

[实现](../skills/github-migration-audit/scripts/audit.py) · [隔离测试](../tests/test_migration_audit.py)

[Baseline a882e2e](https://github.com/dassin-alan/project-workflow-skills/tree/a882e2ef0f728f4732a3d0c9217ff68b959deced) · 本次更新使用了 AI 辅助开发和测试。
