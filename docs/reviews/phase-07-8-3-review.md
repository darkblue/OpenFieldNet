# Phase 7.8.3 · 自动发布评审

## 审计

实际主线 7398a010db74114f7787506d38d3adff9282f877c00c31497efafda683861910，VERSION 与 Edge 等内部包均为 0.8.0。#24 已合并。#25 在旧开发分支合并，其 GNSS 变更不在本次 main 树中，本专项不夹带业务改动。已有公开 v0.8.0-preview.1，标签指向该主线提交，审计时仅列 AMD64 安装包。保留原件。原生运行 [49995039356.1](https://github.com/darkblue/OpenFieldNet/actions/runs/49995039356) 成功，含两种架构的调试包、单架构部署 ZIP 及候选全集。未发现正式版。无版本变更需求。

## 实现及验证

|编号|文件和行为|验证|
|---|---|---|
|001|scripts/preview_release.py 核对 VERSION、Edge pyproject、内部版本、提交及 gha-run.attempt|版本和错误标签反例|
|002|.github/workflows/preview-release.yml 网页默认草稿、标签公开、PR 仅读、同标签串行|真实 PR 校验和工作流边界断言|
|003|复用 phase-06-edge.yml、edge_publish、edge_install.verify 及候选索引，检查来源、锁、摘要、试验和 ZIP|真实 main 制品和双架构合成反例|
|004|单架构 ZIP 原字节、两份 SBOM、试验报告及 release.json、候选索引、清单、说明和 SHA256SUMS|校验内外文件集合，无多余外层压缩|
|005|双语说明提取变更日志、阶段和 Git 历史，链接评审及限制|说明生成测试，实机 NOT_RUN|
|006|edge-release.yml 和稳定版客户端未修改，预览不提供 stable-index 或签名|拒绝未签名 Stable，正式发布 NOT_RUN|
|007|README.md、README.zh-CN.md、edge-release-management、edge-install-quickstart、automated-release、release-download|下载渠道、单个 ZIP、升级与恢复说明|
|008|沿用 install.sh、用户级稳定路径、批准和历史回滚，不运行下载代码|原生工作流验证，树莓派 NOT_RUN|
|009|只恢复同一草稿，拒绝已公开版本及文件冲突，上传成功后逐件核验|模拟上传中断、恢复、重试及缺件|
|010|tests/integration/test_preview_release.py 新增 30 个测试，ADR 0023|本地基线 205，通过 235，Ruff 和 mypy 通过|

## CI 与限制

[实际只读演练](https://github.com/darkblue/OpenFieldNet/actions/runs/50002172519/job/154130851042) 为 preview.2 选中上述 main 运行，完成双架构校验，publish 跳过。本地终端直连 Actions 存储被拒绝，由只读 CI 完成真实下载。首轮 [push 回归](https://github.com/darkblue/OpenFieldNet/actions/runs/50002139148) 的模拟输入用例加载实验失败。登录点击和 API 请求之间缺少会话就绪检查，apps/dashboard/tests/flight.live.ts 增加等待受保护导航可见，保留原断言。原日志未记录响应码，不能确定唯一原因。最终结果见 [PR #26 检查](https://github.com/darkblue/OpenFieldNet/pull/26/checks)。

本次未授权公开。新工作流尚未进入默认分支，无法从网页调度写作业。未创建新草稿、标签或公开版本。GitHub 写路径、真实草稿恢复、源代码归档及设备升级仍待维护人员验证。合并后先等 main 双架构构建通过，再按[手册](../deployment/automated-release.zh-CN.md)选未占用标签，以 publish=false 创建并检查草稿。独立核对双架构后由维护者决定是否公开。实际发布时间取 GitHub 发布记录，清单内不预填。后续评估制品证明和受保护标签策略。
