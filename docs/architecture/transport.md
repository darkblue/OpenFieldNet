# 第五阶段通信架构

业务消息仍通过 Transport 的字节载荷、UTC 接收时间、连接回调和原始来源进入各自存储。Transport 的能力声明区分连接模型、认证、MQTT QoS、字节支持、查询和持久化确认。MQTT 5 是默认实时路径。Zenoh 是隔离实验室的选择，UDP/TCP 是仅回环的参考。真实发送、收到并验证、入库确认分别计数。

| 适配器 | 通信模型 | 身份 | 交付与查询 |
| --- | --- | --- | --- |
| MQTT | 经 Mosquitto 的主题发布和订阅 | 现有设备、站点与中心 mTLS / ACL | 支持 QoS 0/1/2。PUBACK、PUBCOMP 和中心持久化为独立事件。 |
| Zenoh | TLS 客户端经私有路由器，键表达式发布订阅 | 独立开发 CA、证书 CN 策略 | 支持二进制、结构化和针对实验快照的查询。拥塞时丢弃可替代数据，未声明 MQTT QoS 等价语义。 |
| UDP / TCP | Linux 回环数据报 / 字节流 | 回环隔离 | UDP 以包为边界。TCP 用原有 pymavlink 解码器分帧。 |
| Mock / Replay | 内存回调 / 显式历史输入 | 测试上下文 | 回放帧附带历史标记；实时中心、站点观察与 GCS 网关拒绝该标记。 |

原始 MAVLink 帧作为不可变字节穿过参考链路。规范化 JSON 用于字段查询、显示和分析，含来源、坐标或单位及源时钟依据。请求活跃快照从 Zenoh queryable 获得，查询端没有将结果注入实时中心投影的入口。多站收到同一报文时保留各站身份与接收时间；实时业务去重仍使用现有设备、代际与序列规则。

```sh
python3 scripts/bootstrap.py --zenoh
docker compose -f compose.zenoh.yaml --profile zenoh up -d zenoh-router
docker compose -f compose.zenoh.yaml --profile zenoh run --rm --build zenoh-probe
```

本实验配置使用一次性开发身份。基准在同一 Linux 内核下以单调钟评估真实软件传输。中心状态、操作回执、原始归档和连续媒体仍为独立生命周期。

[传输决策](../adr/0010-keep-mqtt-evaluate-zenoh.md) · [MQTT](../protocols/mqtt.md) · [Zenoh](../protocols/zenoh.md) · [实验说明](../benchmarks/phase-05/README.md)

## Phase 8.5 实时接收与历史同步

MQTT 5 清洁会话、QoS 0 和消息到期限制适用于仿真快照。TCP 已入队字节仍受有序交付与重传约束。满队列时，合法仿真快照只替换同一设备的较旧待处理快照。没有同源可替换项时保留原有队列上限。中心按消息类别计数，按节点展示当前提交记录的到达年龄及可观察的同会话序列缺口。缺口原因缺少证据时显示 UNKNOWN。跨设备 AoI 与回放时间轴使用独立时钟证据。站点观测、不可替代事件、历史持久化确认及视频保留现有通路。

[入队与报告契约](../adr/0028-bench-and-snapshot-admission.md)
