# Phase 8.6 只读链路健康

沿用现有 Edge 配置和授权台架。默认使用 Mock，不接执行器。可用 `ofn-edge --config /path/to/edge.toml run --samples 3` 获取本地 JSON 的 `link_health`。节点启用现有授权历史链路时，中心可在 Telemetry Observation 的 Overview 按节点查看最新摘要和最近 12 条历史记录。历史部分有独立的 RECORDED 标记。

Linux 读取已有网卡信息。已授权的 Linux 台架可为 Edge 进程设置 `OFN_OBSERVE_MODEM=0`（将 0 替换为获准的 ModemManager 设备索引）。每 30 秒读取该设备的注册信息和现有信号指标。接口、modem 和中心状态分别显示。ModemManager 未安装、无权限或未提供信号指标时保留 UNKNOWN 或原有连接证据。中心耗时由已配置 HTTPS 检查测得，包含建连和服务响应，不表示单向时延。浏览器看到的媒体状态来自边缘媒体探测，观看端验证单独进行。

检查网卡在线时中心是否可达。独立检查 MAVLink 心跳、CRSF 和 GNSS。心跳失效不能推断返航、降落或控制权变化。通用飞控模式保留原值。恢复操作只在虚拟设备 Simulation Console 中演练。现场测试使用原 [Phase 8.5 台架手册](phase-08-5-hardware-acceptance.zh-CN.md)核对供电、存储、权限和采集配置，保留只读证据。未经授权的物理测试保持 NOT_RUN。
