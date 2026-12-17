# 发布索引

优先使用 [GitHub Releases](https://github.com/darkblue/OpenFieldNet/releases) 的公开制品。[下载和安装](release-download.zh-CN.md) · [自动预览发布](automated-release.zh-CN.md)。下列 Actions 入口仅供临时测试。

- [当前候选入口](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml)。0.7.9 按[快速安装](edge-install-quickstart.zh-CN.md)选择成功的 ofn-install 单架构制品。0.7.8 历史流程才需要两包。开发分支只生成临时制品。
- [正式发布入口](https://github.com/darkblue/OpenFieldNet/releases/latest)。尚无经批准正式版，未发布时此地址可能返回 404。
- [安装、离线及联网升级](edge-update-client.zh-CN.md) · [故障恢复](edge-update-recovery.zh-CN.md)。

维护者核对主分支、CI、SHA256SUMS、版本、依赖、SBOM、变更和实机状态。stable-index.json 只是待签提案。经批准后创建受保护的 v版本 标签指向相同完整提交，在离线受信环境用 OpenSSL 3 的 pkeyutl -sign -rawin 对未改动的 stable-index.json 签名，私钥绝不上传。独立配置受保护 release 环境、审批人和公钥，人工触发正式工作流。复核摘要及标签。正式资产一经发布不再修改。失败后检查草稿，不能覆盖重发。Actions 产物有保留期限，需自行保留可信副本。
