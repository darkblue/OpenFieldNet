# 模拟巡视操作

本协议只接受 sim-01、sim-02、sim-03。每次操作作用于所选虚拟飞行器。场景不向任何硬件接口发消息。

## 登录和授权

`make demo` 会为现有演示补上独立的操作令牌，保留原查看令牌、证书及数据库卷。`make viewer` 登录查看模式；`make operator` 登录 demo-operator。登录后也可以在页面上切换身份。初始操作账号获授三个虚拟目标。具名操作账号从环境变量 `OFN_OPERATOR_GRANTS` 注入，格式为 JSON 数组，每项包含 actor、token、devices。在 .env 中明确设置空的 OFN_OPERATOR_TOKEN 可禁用通用演示账号。各账号的令牌须互异，具名账号令牌至少 24 字符。轮换配置后重启 API 生效。HttpOnly 操作会话使用对应账号密钥签名；每次请求按服务端授权表核对目标。

## 消息与确认

| 路径 | 内容 |
|---|---|
| POST /api/v1/simulation/requests | request_id、device_id、action、epoch、expires_at。epoch 取当前状态。前端给请求 9 秒有效期，中心和模拟器各自校验。 |
| GET /api/v1/simulation/requests/{request_id} | 已认证查看者查询持久化意图、操作者和最终状态。过期且无回执显示 unconfirmed。 |
| GET /api/v1/state、WS /api/v1/live | simulation.devices 为最新模拟状态，simulation.audit 按中心入库顺序列出最近 30 条审计事件，operator 为当前会话的具名授权。 |

所有 MQTT 操作主题均在 `ofn/v1/simulation/{device_id}/` 之下，与遥测分开。中心只向具体虚拟目标写入 request、lease 和 settled。模拟器只向自己的 status、receipt 和 notice 发布。request 为 QoS 0、无 retained、干净会话。每次重连或链路失效更换 epoch。lease 回送模拟状态以检查双向连通。状态机在操作前检查当前连接、身份、有效期和请求 ID。

中心先登记 request_id，再尝试发送一次。相同意图重试返回原记录；已使用的 ID 携带其他意图返回 HTTP 409。中心崩溃或确认丢失可能导致结果暂时未知。数据库记录不触发补发请求。模拟器在同一 SQLite 事务内写入状态及回执。receipt 和自主安全暂停 notice 使用 QoS 1，中心持久化并去重后发送 settled。未确认的回执由模拟器重新报告，每设备每类每次最多 4 条。人工操作与自主暂停均可追溯。unconfirmed 可在收到持久化回执后更新。

## 运行语义

| 操作 | 可观察结果 |
|---|---|
| start / pause / end | 在运行、暂停、结束之间按状态机切换。暂停和结束保持遥测更新，轨迹停止、模拟速度归零。 |
| survey / inspection | 以常速或半速推进合成轨迹。遥测 v1 的 survey 巡视任务类型继续有效，回放模式见 simulation.devices。 |
| link_outage | 选中飞行器自身的模拟链路中断 8 秒。地图上数据变陈旧，其余飞行器和站点继续更新。 |
| position_jump | 注入标记为无效的合成坐标跳变，地图移除无效位置标记。 |
| time_discontinuity | 合成采集时间回跳 90 秒并标记时钟未知。 |
| missing_position | 位置为空，位置有效性为 false。 |
| clear_fault | 清除当前演练告警并保持暂停。恢复运动还需单独 start。 |

首次演示沿用已运行的合成轨迹。模拟器重启、MQTT 失联或连续约 5 秒无有效中心心跳会使活动巡视进入安全暂停。已有告警保留；已结束巡视保持结束。连接恢复不会解除安全暂停。操作审计表仅追加事件，查询结果为请求当前视图。迁移 0002 增加两张中心表，原遥测消息格式保持兼容。合成故障已知来源为演练，独立的被动导航完整性检测属于后续阶段。
