# Project Workflow Skills

[跨平台检出冲突与清单核验](docs/engineering.md) · [CI](https://github.com/dassin-alan/project-workflow-skills/actions/workflows/ci.yml)

四个面向 Codex 的 Agent Skills，覆盖从接手项目、研发验收到创意成品交付及 GitHub 迁移核验的常见工作。每个 Skill 可独立安装。

Four Chinese-language Agent Skills for project handoff, engineering delivery, creative production and GitHub migration audits.

| Skill | 适用任务 | 调用示例 |
|---|---|---|
| [项目搭档](skills/project-copilot/SKILL.md) | 盘点多个项目、定位仓库或 worktree、接手已有交付 | 用 `$project-copilot`，确认这个项目该从哪个工作区继续。 |
| [研发交付](skills/project-delivery/SKILL.md) | 实现和修复软件、编排验证、整理验收证据 | 用 `$project-delivery` 修复报告导出，并做本地回归。 |
| [创意制作与交付](skills/creative-delivery/SKILL.md) | 根据素材或模板制作视频、图片、Word 或 PPT，检查导出成品 | 用 `$creative-delivery` 把现有分镜和音轨做成 30 秒预览。 |
| [GitHub 迁移核验](skills/github-migration-audit/SKILL.md) | 比较已提交文件、审核清单、GitHub 可见性及分支 | 用 `$github-migration-audit` 核对恢复副本，报告新增、缺失和变化的文件。 |

## 安装

在 Codex 中发送以下请求。也可以删掉这句话中暂时不需要的 Skill 路径。

> 使用 `$skill-installer`，从 GitHub 仓库 `dassin-alan/project-workflow-skills` 的 `main` 分支安装 `skills/project-copilot`、`skills/project-delivery`、`skills/creative-delivery`、`skills/github-migration-audit`。

手动安装时，克隆或下载本仓库，将 `skills/` 下所需的完整 Skill 目录复制到 `$CODEX_HOME/skills`，未设置 `CODEX_HOME` 时使用 `~/.codex/skills`。目录已存在时先保留自己的版本，再对照更新。安装后启动新的 Codex 会话，使用上面的 `$skill-name` 调用。

## 自定义项目地图

如需长期记录自己的项目，在已安装的 `project-copilot/references/` 下复制 [项目地图模板](skills/project-copilot/references/project-map.example.md) 为 `project-map.local.md`，再填写自己的项目路径和交接入口。仓库默认忽略该本地文件。

前三项 Skill 使用文本指令，无需安装运行依赖。具体开发与制作沿用项目工具，也可以调用当前环境中已有的专业 Skill。

## 试用迁移核验

在仓库根目录使用 Python 3.10+ 和 Git。默认只检查本地 HEAD，不建立远端连接。要比对远端需另装并登录 GitHub CLI。清单包含路径和文件摘要，请勿直接发布清单。

```sh
python skills/github-migration-audit/scripts/audit.py --repo .
python -m unittest discover -s tests
```

退出码 0 表示当前检查通过，1 表示有待审项，2 表示检查未完成。审核不覆盖未提交改动、全部提交历史或素材授权。更多用法见[核验说明](skills/github-migration-audit/SKILL.md)。

[MIT 许可证](LICENSE)

## 用一次交接试跑

先看[工作流](docs/workflows.md)，再按[验收说明](docs/verification.md)选择需要的证据。使用[本地定制指南](docs/customization.md)让项目路径和个人规则留在本机。

- [交接示例](examples/project-handoff.md)展示怎样区分两个文件相同的副本。
- [验收示例](examples/delivery-report.md)分别记录真实依赖、模拟结果和未执行项。
- [迁移示例](examples/migration-review.md)解释权限位和换行差异。

[更新记录](CHANGELOG.md)

## 练习一次报告交接

在仓库根目录运行 `python examples/handoff/check.py examples/handoff`。示例用合成的任务统计表演示构建和恢复两份记录应绑定同一份文件。复制 [样例](examples/handoff/handoff.json) 所在目录，在副本里改动结果表任意一个数字，或让恢复记录指向旧版本，再用副本路径运行。完整样例返回 PASS，漂移、缺项或重复记录返回 BLOCKED 和退出码 2。工具只核对清单与字节是否一致，无法证明填表人确实运行过构建，也不执行清单里的命令。
