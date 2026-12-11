# Phase 7.1 边缘发布候选

1. 从 GitHub Actions 的 Standalone Linux edge runtime 手动运行目标分支，填写 `release_version`。当前 Python wheel 版本为 `0.1.0`。流水线同时核对原生 AMD64、ARM64 和 wheel 版本。
2. 下载同一次运行的双架构产物。ARM64 的 `pi-arm64` 目录包含 wheelhouse、脚本、参考配置、systemd 单元和部署说明。核对清单 `release.json` 的 Git 对象 ID、wheel 版本、架构及每个 SHA-256。下载时记录工作流运行 ID 和 GitHub 产物摘要。
3. 先在参考环境执行离线安装、启动、升级、失败校验、回滚、保留数据卸载。工具默认只修改安装前缀。原生 cloud runner 和物理板卡分别留存结果。
4. 获得发布授权并核对第三方分发条件后，可创建版本标签及 GitHub Release 草稿，把复验包、清单、校验摘要、许可证清单及变更记录作为附件。当前流程产出 CI 候选，未对候选签名。pip 安装的依赖也保留各 wheel 原有许可证文件。

## 签名方案

后续在受保护的版本标签和发布环境上，用 GitHub OIDC 配合 Sigstore 为整包摘要和构建来源生成证明。验证端绑定仓库、工作流引用和提交，并保存可离线核验的签名 bundle。验证步骤需在安装前拒绝无效证明与不匹配来源。当前清单用 `UNSIGNED` 明示状态，SHA-256 只用于完整性比对。现阶段不执行自动更新。

[工作流](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) · [许可证清单](../dependencies.md)
