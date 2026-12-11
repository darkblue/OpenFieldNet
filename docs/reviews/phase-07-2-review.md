# Phase 7.2 软件交付和实机交接

Phase 7.1 PR #12 已合并于 main 的 `034cb6e`。Phase 7.2 候选在 `25cc1b7e59f3678a77ae9e2f4629055f94d950016340ccf6416f126b382357a4` 构建，Python 软件包版本为 0.1.0。交付分支和 PR 保持可审阅。

| 验证范围 | 结果 |
| --- | --- |
| 本地与原生测试 | 基线 75 项。变更新增反例及探测回归，本地 97 项通过，Ruff、格式检查、mypy 通过。原生两架构用同一锁定依赖运行。保留 Starlette 已有客户端弃用通知。 |
| 判定反例 | 任一必需 SQLite 库损坏或缺失、库被替换、进程重启、来源和配置不符、资源超标、时间不足、缺测及外设无证据均阻止通过。实际 SQLite 文件损坏和缺失由回归程序直接验证。 |
| 单 worker 诊断 | 长阻塞中可见逻辑超时。慢返回、异常、不可用、陈旧及有界关闭分别报告，单一故障下本地记录继续。V4L2 模拟驱动掉线后可重新查询，未验证实体驱动。 |
| 软件供应链 | 完整 SHA-256 清单，离线 wheel 解析结果和安装收据，额外文件拒绝，同版本异构建升级与回滚。安装包保持 UNSIGNED。 |
| 台架工具 | 原生 Linux 运行短期模拟配置，SQLite 核验通过。采样和导入各生成结构化结果，物理验收为 NOT_RUN。导入时重新判定 JSONL，Markdown、日志和系统信息仅保留内容指纹。 |
| 联网站点回归 | AMD64 回环 MQTT mTLS 与应用层确认仍通过。ArduCopter 动态站点 Compose 和 Chromium 回归通过。 |

两台树莓派的物理安装、用户 systemd、普通 GNSS、实际 UVC、SSD 和 24／72 小时验收均为 NOT_RUN。联网 Phase 5.2 Station 与独立媒体要单独记录工作负载。Mission Planner Windows GUI 保持人工验收。暂未接入 RMC、GSA、GST。签名尚未部署。

## Pi 4B 可选外设配置补充

使用只读的受控设备节点。创建私密令牌文件时保留旧令牌，若文件已有内容就沿用。令牌只用于本机回环测试。

~~~sh
TOKEN_FILE="$HOME/.config/openfieldnet/diagnostics-token"
if test ! -e "$TOKEN_FILE"; then
  (umask 077; openssl rand -hex 32 >"$TOKEN_FILE")
fi
~~~

在现有 TOML 的表内设置这些键。替换示例设备节点，保留已有 provider 和独立存储配置。

~~~toml
[hardware]
provider = "linux"
serial = "/dev/ttyUSB0"
serial_protocol = "nmea"
camera = "/dev/video0"

[diagnostics]
listen = "127.0.0.1"
port = 8765
token_file = "diagnostics-token"
~~~

关闭服务后编辑配置，运行 validate，再重新启动服务。记录接入、缺数据、有效 GGA、断开与重接。对实际独立媒体源，可在现有 media 表设 provider = "recorded" 和源文件路径，或使用隔离的凭据外置 RTSP 入口；摄像头枚举、视频读取和独立服务资源为不同证据。

[PR #13](https://github.com/darkblue/OpenFieldNet/pull/13) · [前置审计](phase-07-2-audit.md) · [中文安装手册](../deployment/raspberry-pi-quickstart.zh-CN.md) · [分级验收](../deployment/phase-07-hardware-bench.md) · [资源样本](../benchmarks/phase-07-2/README.md) · [ArduCopter 回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48680592970)

## 可安装候选

原生候选工作流 `48681126676`。ARM64 产物 26,845,252 B，整份 GitHub 产物 SHA-256 为 `846d4e0122c04b8eefa8b06b2de2cd81bc63b06fc6d889a9a99e44cfb3fefbde`。解压后从 pi-arm64 目录执行安装与校验。AMD64 产物 26,714,671 B，SHA-256 为 `7aa44924099297ef613368a10438b8f8a189094095da68958c6c61739c91df89`。候选包内 release.json 和 SHA256SUMS 提供逐文件核验。

[ARM64 安装包](https://github.com/darkblue/OpenFieldNet/actions/runs/48681126676/artifacts/16471781817) · [AMD64 安装包](https://github.com/darkblue/OpenFieldNet/actions/runs/48681126676/artifacts/16470824764) · [原生 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48681126676) · [云端 PR CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48681132542)
