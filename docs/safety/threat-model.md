# 仿真平台威胁模型

| 风险 | 当前约束与证据 | 剩余条件 |
|---|---|---|
| 身份混用或写入其他设备 | 每身份 mTLS 证书，broker 按 CN 限制主题，中心再次核对设备 ID | 仿真主机及证书目录为受信边界 |
| 操作触达硬件 | 三个模拟操作目标白名单、封闭动作集合、身份 ACL、严格请求契约，容器无硬件映射 | 真实设备接口未接入 |
| 未授权操作 | 具名授权、独立操作令牌、按目标核验、同源检查与拒绝审计 | 演示账号使用共享凭据，生产身份提供方待接入 |
| 重复、积压、乱序 | 唯一约束和原子投影；替代状态队列满时增加计数 | QoS 0 可丢；重要事件需要专用持久化协议 |
| 假刷新或时钟异常 | 界面显示连接、新鲜度、采集时刻和位置精度；时钟不确定时返回未知 | 相同可信主机的模拟时钟，尚无 GNSS 证据评估 |
| 开发端口或凭据外泄 | 仅 Web 有宿主端口，默认回环；开发密钥位于忽略目录，Compose 按角色挂载 | 云入口负责 HTTPS，生产需要独立秘密管理及证书生命周期 |
| 本地存储耗尽 | 站点本地保留最近 3600 条可替代自身位置样本 | 重要未确认事件配额、持久化确认和恢复同步留待后续 |

合成底图描述虚构场景。任何坐标与地物标记仅用于演示。所有真实设备接口均未接入。

## Optional SITL telemetry

The SIM network hosts a separate mTLS broker with distinct capture, center and gateway identities. Raw MQTT packets and capture status use exact ACL topics. The GCS process can subscribe to raw telemetry only. PX4 UDP and the GCS destination stay inside the simulation namespace. System/component identifiers and a valid CRC describe packet provenance and integrity; neither authenticates an actual flight controller. MAVLink signing bytes remain intact and explicitly unverified.

The gateway rechecks each frame against the telemetry allowlist. It sends on loopback and consumes no UDP replies. The authenticated history API is read-only and has no path into the broker or a live device projection. Archive depth, message sizes, and working queues are bounded.

## Phase 8.5 网络中断及证据边界

把局域网接入、MQTT 证书信任、主题授权、发布身份匹配、时钟可信度、业务内容和物理射频分别审查。受控台架中断只用于只读诊断与本地归档。监视端保留最后已知状态及年龄和缺口。复核重复、乱序和认证拒绝后，历史补传不参与实时投影。签名未验证的 MAVLink、CRSF 链路统计、Remote ID 广播及无可信时钟的延时均保留明确的来源或未知标记。

[传输与媒体安全](../security/transport-security.md)
