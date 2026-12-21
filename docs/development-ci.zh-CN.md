# OpenFieldNet 测试和 CI

使用 Python 3.12、仓库锁定的 uv 版本和 Node 22。涉及真实浏览器及集成服务时还需要 Docker Compose 与 Chromium 的系统依赖。端口和运行配置沿用原开发手册。

| 入口 | 内容 |
| --- | --- |
| make test-fast | Python 快速回归。仅排除显式标记为 paced 的时序、进程和采集试验 |
| make test-edge | Native 相关的 Edge 安装、采集、SQLite、权限、站点兼容测试 |
| make test-integration | 完整 pytest 集成目录 |
| make test | 全量 Python 回归，包括 timed PTY、恢复、权限和发布契约 |
| make test-full | 完整 Python、lint、真实 Compose Dashboard 和历史回放 Chromium 测试 |
| Cloud telemetry slice 手动运行 | L3，增加双架构 Native 完整验证、PX4/ArduCopter、媒体与 QGC、通信压力和 PostgreSQL 长测 |
| Standalone Linux edge runtime 手动运行 | L4，在所选提交构建双架构候选并回读上传产物 |

用 PYTEST_ARGS 追加 pytest 参数。示例：

~~~bash
make test-fast PYTEST_ARGS="-q --durations=20 --junitxml=fast.xml"
make test-edge PYTEST_ARGS="-k collector --durations=15"
make test PYTEST_ARGS="-q"
~~~

L1 对普通分支 push 运行快速 Python，已有同源开放 PR 且 SHA 一致时交由 L2。Push 和 PR 使用独立取消组。L2 在 PR 或 merge queue 中运行全量 Python 一次，始终输出 acceptance。修改公共协议、传输、MAVLink、锁文件、基础容器或工作流时，所有相关专项保守运行。未识别的生产路径和比较失败走全专项。已知文档路径走基础回归，安装包文档归入 Native。未选中的专项显式 SKIPPED。选中的专项须全部成功。

L3 在每周一 03:37 UTC 运行，也可手动运行全量专项。MQTT 100 节点基准在 PR 中运行 60 秒，L3 运行 60 和 600 秒。PostgreSQL 持续测试在相关 PR 中运行 60 秒，L3 运行 600 秒。各专项工作流仍可单独手动启动。物理树莓派测试保持 NOT_RUN。

| PR 变更样例 | L2 在基础回归之上运行的检查 |
| --- | --- |
| 普通说明文档 | 无专项 |
| Dashboard 地图组件 | 通用和回放 Chromium、真实 Compose 环境检查 |
| Edge 运行代码、部署模板或打包手册 | 双架构 Edge 测试及安装冒烟 |
| API 路由或站点采集 | 云端 ARM64、真实浏览器、相关 SITL。API 路由也运行媒体专项 |
| PostgreSQL 写入或迁移 | 云端 ARM64、PostgreSQL 重启与负载、MQTT 压力，以及涉及的回放和仿真 |
| 公共协议、基础依赖、锁文件、CI 或未识别生产路径 | 全部相关专项 |

同一次 PR 匹配多行时取并集。完整路径规则见 [`scripts/ci_scope.py`](../scripts/ci_scope.py)。

## L4 正式及 Preview 发布门槛

保持 Standalone Linux edge runtime 工作流路径和产物命名。默认分支发布相关修改触发候选构建，其他提交可手动构建。两架构都执行全量 Python、离线轮子安装、真实候选安装、校验错误拒绝、升级和回滚、GNSS/CRSF/MAVLink 采集及产物字节验证。阶段试验和产物必须来自同一构建、提交、Run ID 与 Attempt。

发布用原生候选从同一提交独立构建。缓存仅保存依赖和浏览器层，完整轮子合集、清单、回执、旧构建证据与候选 ZIP 重新生成及校验。固定 0.8.2 基线仍按 Git Commit 从源码重建，以便保留实际升级和回滚证据。Preview 和 Stable 继续使用现有受保护的发布入口并验证提交和校验值。若默认分支保护仍直接引用旧的可选 job，迁移到 Cloud telemetry slice 的 acceptance。

[审计及测量报告](reviews/phase-08-3-1-ci-audit.md)

Phase 8.5 双架构候选使用既有 Native Edge 工作流的手动版本入口。分发门禁核对实际安装后的 bench 计划与离线证据核验、同一发布清单摘要和架构，并验证从固定的 0.8.4 候选基线升级和回退。真实板卡验收与原生 Linux 执行结果独立登记。
