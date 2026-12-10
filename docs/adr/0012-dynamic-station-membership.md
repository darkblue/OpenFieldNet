# ADR 0012 · 动态仿真站点成员身份

状态 · 已采用

SITL 站点继续沿用五阶段的 TelemetryEvent、ReceptionRecord、SQLite WAL 与中心提交确认。节点注册使用开发主机上的独立实验 CA。CA 私钥留在主机，API 仅有独立注册凭据，broker 持有信任链和热加载 ACL。每个动态站按需颁发两个身份。观测身份仅有 ArduCopter 证据读取权。回传身份可发送本站存在报告、收件和运行日志，并读取本站确认。注销先撤中心成员权限，再向 broker 送出 SIGHUP 热加载 ACL。

持久化身份与运行时序分离。SQLite 保存单调进程代次，进程每次启动生成会话 UUID，回传连接重建时递增连接代次。中心按进程代次、连接代次、序号投影。已结束链路拒绝同一连接的晚到心跳。租约超时允许同一连接的新心跳恢复。历史同步走独立主题和数据库提交确认。

PresenceProvider 归一化协议存在事件。MQTT 的 Last Will、过期心跳，以及 Zenoh 的 Liveliness 提供可达性证据。Zenoh 实验使用证书绑定的键，ArduCopter 业务成员管理和 SQLite 回传继续使用 MQTT。浏览器查看拓扑，通过受信实验主机 CLI 管理进程和权限。

[协议与运维](../architecture/dynamic-stations.md)
