# Phase 7.5 研发报告

交付三节点台架计划、原生离线包预检与只读采集工具。发布、接收及导入共享一份报告契约。中心按实验、发布会话和序号配对证据。Communication Quality 支持按协议、来源和接收节点筛选。Flight Review 保留各节点原始 UTC 和未同步标记。

## 验收矩阵

| 项目 | 软件或 CI | 物理或额外验收 |
| --- | --- | --- |
| H01 三节点配置 | PASS，离线安装后的三个独立角色通过预检和启动 | NOT_RUN，三台 Pi 联调 |
| H02 ARM64 安装与来源 | PASS，原生 runner、离线清单、安装收据及启动 | NOT_RUN，候选包实机安装 |
| H03 两个接收身份 | PASS，TLS ACL 独立身份和 SQLite 接收库 | NOT_RUN，两台实际接收节点 |
| H04 实机 LAN 报告 | PASS，隔离软件回环报告与来源识别 | NOT_RUN，物理 LAN 证据 |
| H05 发布与接收比对 | PASS，按发布会话和序号集合逐站比对 | NOT_RUN，物理样本 |
| H06 归档及分类 | PASS，原始文件幂等、冲突拒绝、浏览器导入 | NOT_RUN，物理报告导入 |
| H07 历史与实时隔离 | PASS，台架轨道保留原始时间并显示未同步 | NOT_RUN，物理历史回放 |
| H08 SQLite 完整性及 WAL | PASS，接收库完整性及软件计数器检查点压力 | NOT_RUN，物理板卡 |
| H09 持续负载 | PASS，100 源 60 秒和 10 分钟 | NOT_RUN，一小时及实机 |
| H10 PostgreSQL 持续写入 | PASS，专用 CI 服务 10 分钟写入、确认及重启 | NOT_RUN，长期部署 |
| H11 事务及回执 | PASS，原有回执缺失和恢复实验，以及新增固定读快照和幂等记录实验 | NOT_RUN，物理环境的普通事务负载 |
| H12 摄像头 | PASS，既有独立媒体软件回归基线 | NOT_RUN，实际 UVC、录像、重连 |
| H13 Xbox 1708 | PASS，既有浏览器模拟输入 | NOT_RUN，Windows USB 和蓝牙 |
| H14 SITL 与历史日志 | PASS，既有 PX4 和 ArduCopter 的隔离只读遥测与日志检验 | NOT_RUN，新任务计划和实际模拟轨迹对照 |
| H15 Mission Planner | NOT_RUN，本轮未执行 Windows GUI | NOT_RUN，人工验收 |
| H16 24 小时实机 | NOT_RUN，等待可归档报告 | NOT_RUN |
| H17 72 小时实机 | NOT_RUN，等待可归档报告 | NOT_RUN |
| H18 安装、升级、回滚 | PASS，原生 AMD64/ARM64 安装、旧候选保留及回滚 | NOT_RUN，实机升级 |
| H19 原有回归 | PASS，Python、Chromium、中心部署、独立边缘及 PostgreSQL 回归 | NOT_RUN，硬件专项 |

## 测试与产物

- 云端工作区运行 114 个 pytest，Ruff、mypy 和 TypeScript 检查通过。GitHub Actions 运行 9 个常规及 8 个历史回放 Chromium 用例。Starlette 报告一项既有测试客户端弃用提醒。 [中心与浏览器回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48913460625)
- 软件回环使用一个发布者、两份独立接收账本和一个共享 Broker。MQTT 与 Zenoh 的 Phase 7.4 传输回归保持可用。Phase 7.5 原生包回环检验使用 MQTT。
- 100 源 MQTT/SQLite 60 秒保存 12,000／12,000，600 秒保存 120,000／120,000。PostgreSQL 10 分钟确认 19,200／19,200，重启后记录数一致。报告保留延迟分布、测量边界和资源证据。 [性能结果](../benchmarks/phase-07-5/README.md)
- 候选包使用 Python 软件包 0.1.0、项目阶段 7.5、完整 Git 对象 ID、构建 ID 及 SHA-256 清单。当前 UNSIGNED。GitHub Artifact Attestation 需要可用的 OIDC 和归档证明写入权限。现有工作流只声明仓库读取权限。 [原生 AMD64 包](https://github.com/darkblue/OpenFieldNet/actions/runs/48913765710/artifacts/16589411989) · [原生 ARM64 包](https://github.com/darkblue/OpenFieldNet/actions/runs/48913765710/artifacts/16589477561)

## 仍需提交的证据

实机报告由项目负责人在合适的窗口运行并脱敏导入。既有树莓派长测按原流程继续。接收证据只证明相应应用账本，跨节点时钟无同步证据时保持 UNKNOWN。台架回放当前覆盖连接变更及资源摘要。逐条原始收件流和连续资源、外设、视频、GNSS 组合轨道仍待纳入。任务计划与 SITL 实际轨迹比较、Mission Planner Windows 人工验收及飞控只读台架保留为后续工作。

[基线审计](phase-07-5-audit.md) · [中文台架部署](../deployment/phase-07-5-integrated-bench.zh-CN.md) · [架构决策](../adr/0019-integrated-bench-archive.md)
