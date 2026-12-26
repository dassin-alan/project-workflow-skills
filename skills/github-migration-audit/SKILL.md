---
name: github-migration-audit
description: Audit a GitHub migration or a restored Git clone against an approved commit and file manifest. Use for pre-publication privacy checks, nested README link checks, visibility checks and recovery after uncertain pushes. Supports private repositories and non-default branches.
---

# GitHub 仓库迁移核验

先确定被批准的仓库、目标分支、可见性、提交和允许保留的历史。只核验获准材料。此技能仅做检查，建仓、提交、推送、改变可见性和清理都需要独立授权。遇到结果未知的写操作，先检查远端状态，避免重放。

## 核验本地提交

从本技能目录运行。需要 Python 3.10+、Git 和完整的本地克隆。传入工作树根目录，避免在子目录误审整个父仓。不要把凭据写进命令。

```sh
python scripts/audit.py --repo /path/to/approved-clone --noreply
```

- 范围为已提交的 `HEAD`。另用 `git --no-optional-locks -C <repo> status --short --branch` 核对本地改动。未跟踪、暂存、忽略和外部文件均不包含在快照内。未经许可不要读取个人文件。
- `--noreply` 只检查当前提交的作者与提交者邮箱域。保留历史时另行审查所有可达提交、标签、提交消息、大文件对象和二进制素材授权。不得由一次快照通过推断整个历史安全。
- JSON 的 `files` 使用 Git 原始 blob 字节的 SHA-256。符号链接、子模块、常见敏感路径和超过 8 MiB 的文件会标记待审并跳过。二进制或非 UTF-8 也会标记。文本规则按行报告，不展示命中值。Markdown 检查覆盖各级目录的常见行内相对链接，不检查网页、锚点、引用式链接和复杂括号语法。启发式检查可能漏报。
- 清单包含文件名和提交标识，按私有资料处理。获得保存授权后，将已审查的完整 JSON 作为 UTF-8 文件保存在仓库外。先确认来源可信，指纹只能检查内容一致性。不要在差异出现后自动更新基线。

## 比较恢复副本

```sh
python scripts/audit.py --repo /path/to/restored --baseline /safe/approved.json
```

检查 `added`、`missing`、`changed`。分别核对输出的 `head` 和获批提交。路径与文件内容一致仍可能存在可执行位或历史差异。只有事先获准的干净快照可以接受历史变化。旧清单如基于 Windows 检出字节生成，先排除换行转换。

明确允许联网时，可加上三个参数，通过已登录的 GitHub CLI 只读核对目标仓库和分支。示例为虚构项目。默认分支和快照分支需分别核对。

```sh
python scripts/audit.py --repo /path/to/restored --github example/demo --branch main --visibility public
```

## 交付

按范围报告退出码、文件数、分支和差异类别。`0 / PASS` 代表本次检查未发现问题，`1 / REVIEW` 代表有待核项，`2 / UNKNOWN` 代表输入、Git 或远端查询未完成。单独列出没有检查的历史、运行测试与人工验收。不得输出私密内容，遇到不确定性保留原件。

## 文件一致与提交一致

新版清单包含 `modes` 和文本的 `lf_sha256`。默认比较原字节并在可用时比较模式。`mode-changed` 表示可执行位变化。`line-endings` 表示仅将 CRLF 转换为 LF 后摘要相同，仍返回 REVIEW。旧清单只有 `files` 时只可比较内容。`lfs-pointer` 只标识指针，实际大对象可用性需要另行核实。

```sh
python scripts/audit.py --repo /path/to/restored --baseline /safe/approved.json --strict-ref
python scripts/audit.py --repo /path/to/restored --noreply --redact
```

- `--strict-ref` 同时要求本地分支名和提交与基线一致。分离 HEAD 或旧清单缺失引用信息时返回 UNKNOWN。`--branch` 指定 GitHub 端的目标，两者分别核对。
- `--redact` 将有效报告压缩为状态、条目数、分类计数。出错时只给状态和错误类别。该结果不能用作基线。完整模式会隐藏匹配敏感规则的文件名，其他名称仍可能包含个人信息。
- GitHub 失败按认证、权限、限流、网络、资源不存在或无权查看分类。404 无法证明仓库不存在。遇到 UNKNOWN 先补证，不据此重新建仓或推送。
