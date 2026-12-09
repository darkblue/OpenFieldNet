# 第一阶段实测记录

测试环境为一台 amd64 Linux 云开发机。解释器为 CPython 3.12.14，uv 0.13.9、Node 24.22.3、Docker Engine 29.9.2、Compose 2.40.3。初始 main 仅含 Apache-2.0 LICENSE。已将 AGENTS.md 与原附件逐字节比对。

| 验证 | 实际结果 |
|---|---|
| make lint | Ruff 检查和格式、mypy（9 个源文件）、TypeScript 检查通过 |
| make test | 13 项通过；FastAPI TestClient 的 httpx 适配器有一条上游弃用提示 |
| npm run build | 生成 JS、CSS 及第三方许可证；地图 JS 主包超过 Vite 500 kB 提示阈值 |
| Compose 服务 | 在私有网络上实际运行 Mosquitto、PostgreSQL 17.11 / PostGIS 3.5.7、FastAPI、飞行器模拟器、三个站点和 Nginx |
| Playwright / Chromium | 两项真实浏览器测试通过；六个标记可见、移动站序号推进、窄屏无横向溢出；断线后六个状态变陈旧，重连后恢复 |
| MQTT 权限 | 用 sim-01 证书向 sim-02 遥测主题发布，broker 返回 MQTT 5 原因码 135（无权限） |
| 重启 | 中心停止并重新连接既有数据库卷，保留了 982 条历史记录；各站点在独立卷中继续记录 |
| ARM64 | 锁定的 29 个第三方运行时依赖完成 Linux aarch64 / CPython 3.12 二进制 wheel 解析；本云机仅执行 amd64 容器 |
| 兼容性和许可 | 对照 uv.lock、npm lock、已安装包元数据及浏览器运行时的许可证原文；详情见 dependencies.md 及 ADR 0002 |

## 模拟负载

运行 scripts/benchmark.py，六个源每秒各产生一条状态，一个 WebSocket 测量客户端采集 12 个快照，历时 11.05 秒。快照刷新频率 1.00 Hz。采集至客户端收到快照的数据龄 p50 为 299.3 ms，p95 为 953.3 ms，包括等待下一次投影广播的时间。中心累计持久化计数为 580，未观察到队列溢出。此短窗使用同机 UTC 时钟。

Docker stats 单次采样显示 API CPU 为 9.38%，内存为 2.066 GiB / 8 GiB。嵌套环境中其他容器报告了几乎相同的内存值；这些值不适合作为逐服务独占资源用量。完整样本见 baseline.json。后续应在具备独立 cgroup 统计的环境中复测。所有数值仅描述本次云端仿真。

## 环境差异与限制

本机 Docker VFS 驱动在 8 GiB 磁盘上曾因层复制耗尽空间。云端复验将同一上游 PostGIS digest 的 amd64 文件系统合并为一个本地层，保留原数据库卷；仓库默认直接使用上游镜像。构建时通过 BuildKit secret 挂载本机 CA。代理环境的 Web 健康检查显式直连环回地址。

本阶段仅有只读查看者和合成遥测，重要事件离线确认与补传、命令授权审计、完整性监测、视频同步、DEM 安全评价、中心长期归档及配额均待后续开发。Dev Container 提供了可复现配置，本机运行测试使用预装工具链。

最终数据库连接复核返回用户与 schema 均为 ofn_app，is_superuser 为 off；六个源均有独立的当前状态。Cloud 环境的 BuildKit 在写入本地镜像标签后，附加描述符导出曾报告 ENOSPC。Web 镜像用经典 Docker 构建器完成构建，Python 镜像经导入模块及端到端运行验证。GitHub Actions 的首轮执行在检出 SHA-256 仓库时失败，工作流已改用支持此对象格式的 checkout 版本。

## 第二阶段 · 模拟操作

基于 main 的 96e980e 验证了升级既有数据库至 Alembic 0002。云机磁盘沿用第一阶段的 VFS 限制，预览用只读挂载加载本阶段应用源码、迁移与 Web 产物，仍使用真实 Mosquitto、PostGIS、独立模拟器和证书 ACL。仓库默认 Compose 使用 OCI 构建。

- `make test` 实际运行 29 项并全部通过。覆盖具名账号按目标授权、查看者降权、过期、旧连接代次、重复与冲突请求、迟到回执、模拟安全锁存、重启持久化和硬件隔离。
- `make lint` 通过 Ruff、格式、mypy（15 个源文件）及 TypeScript 检查。前端生产构建成功；既有地图主包仍触发 Vite 体积提示。
- `CHROMIUM_PATH=/usr/bin/chromium make e2e` 在实际云端演示中运行 4 项并全部通过（31.8 秒）。三项由 Chromium 操作页面，一项通过 HTTP 核对位置跳变、时钟未知与缺测后的真实遥测，并检查同一请求 ID 的重复提交。
- 模拟链路中断期间 sim-03 数据变陈旧，sim-01 持续更新。链路恢复后 sim-03 保持暂停；页面提交明确的清除告警、切换模式和启动请求后才恢复巡视。
- 另外实际停止中心 8 秒。运行中的 sim-02 和 sim-03 均进入 center_lost 安全暂停并更换连接代次。恢复后查询到仍为暂停，恢复前后中心请求数均为 21。随后用操作账号逐台提交解除告警及启动，并收到确认。
