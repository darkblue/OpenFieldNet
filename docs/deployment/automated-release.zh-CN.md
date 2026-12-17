# 维护者手册 · Preview 发布

普通开发使用 Actions 临时制品。Preview 是长期保留的 GitHub 预发布，未经稳定版签名。Stable 仍按[离线签名及审批](edge-release-management.zh-CN.md)执行。禁止向仓库、日志或附件提供私钥。

## 前提

合并工作流到默认分支后才可通过网页触发。确认仓库政策允许发布作业使用 GITHUB_TOKEN 写 contents，限制预览标签创建权限，保护 main 和工作流审核。无需长期 PAT。先查看 [原生构建](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml)，确认目标 main 提交两个架构、候选组装均成功。没有对应运行时在 main 手动触发该构建，等待结束。历史标签所在提交必须包含该工作流且有完全匹配的成功构建。

## 模式 A · 建议先建草稿

1. 在 Actions 选择 **Publish OpenFieldNet Preview**，点 **Run workflow**，选 main。
2. 查看目标 VERSION 和 [现有标签](https://github.com/darkblue/OpenFieldNet/tags)。例如基础版本为 0.8.0，preview.1 已占用时，核对 preview.2 未用再填 `v0.8.0-preview.2`。run_id 可留空，默认在该提交的成功原生构建中选最新一次。显式指定时也必须同一提交。
3. 保持 publish 未勾选。validate 只读取并核验。publish 作业复核相同制品后建立草稿，逐件上传和比对。查看 Summary 的提交、构建身份、文件和摘要。草稿仅有仓库写权限的维护人员可见。此时新标签可能尚未创建，源码归档在标签存在后由 GitHub 提供。
4. 检查双架构 ZIP、候选索引、两个试验报告、两份 SBOM、构建元数据、发布说明、清单和 SHA256SUMS。确认没有 stable-index 或签名。用隔离设备按[安装说明](release-download.zh-CN.md)复核。
5. **仅经授权公开**时，以相同 main 提交、标签、Run ID 及 Attempt 重跑并勾选 publish。也可首次直接勾选。工作流仅在公开步骤创建缺失标签，随后直接发布 Pre-release，make_latest 为 false，不依赖二次 push。若改用 GitHub 草稿页面，维护者必须自行复核完整性、目标提交、预发布标记和非 Latest 设置。

## 模式 B · 推送标签即授权公开

此操作将自动公开，不能用来演练。仅在已批准、目标提交包含工作流、可确认对应成功构建且无标签冲突时执行。标签不要推送到未经审核的分支。以下命令从仓库根目录运行。

```bash
git fetch origin main --tags
read -r -p '已批准的新 Preview Tag ' TAG
git tag "$TAG" origin/main && git push origin "refs/tags/$TAG"
```

## 故障与追溯

- 只读演练可在本地已有 GitHub CLI 登录的完整克隆中运行 `python3.12 scripts/preview_release.py --tag v0.8.0-preview.2 --mode dry-run`，按实际情况替换标签。禁止为下载绕过 TLS。
- 只接受同仓 main 的 push / workflow_dispatch 成功记录。同次运行重试后若混有旧 Attempt，选择重跑全部作业。制品过期须从相同源码重新构建。main 已移动时不要用新提交冒充旧草稿，应先核对旧记录并选新的标签。
- 同标签串行，读取请求最多三次。上传失败后草稿保留。同输入重跑时只补齐缺失附件。内容、标签目标、制品摘要不同或出现未完成的空附件时停止，交维护人员审核。禁止自动删改历史标签和公开附件。
- Preview 清单保存基础版本、阶段、完整提交、Build ID、原生运行、构建时间和制品摘要。草稿无法预知实际公开时刻，published_at 保留 null，公开后按清单的 publication_time_source 查询 GitHub Release 的 published_at，同时查发布作业 Summary。避免为填写时间改写已核验文件。
- 只接受 preview.N。正式标签、rc.N、缺失标签及非法输入不走该渠道。普通 main push 不会公开。实际设备的升级和重启仍需本地批准。

## Phase 8.0.1 验证要求

合并后使用合并提交在 main 的完整成功原生运行，不使用 PR 运行发布。双架构必须取自同一 Run ID 和 Attempt。重试请重跑全部任务。检查两个 trial 的 gnss 结果、开发阶段和原生清单摘要。验证任务传递 sha、tag、run、attempt 和 manifest，写入任务重读并核对摘要。缺少 GNSS 证明的旧 main 仅允许只读 dry-run。若 main 已移动且目标草稿对应旧提交，停止并人工复核，不改历史标签。候选标签暂定 v0.8.0-preview.2，发布前重新检查占用。未经维护者批准不要创建标签或公开发布。
