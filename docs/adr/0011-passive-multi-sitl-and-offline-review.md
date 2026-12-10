# ADR 0011 · 多 SITL 独立来源与离线审阅

状态 · 已采用

PX4 与 ArduCopter 的会话、模式和厂商字段分别保留。沿用现有 pymavlink、Transport、中心采集器及发送网关。默认仍运行 Python Mock 和 MQTT，ArduCopter 是按需下载的外部模拟器。在同一中心存储中按后端隔离 MAVLink 来源，旧数据迁移保留 PX4 默认来源。

由采集器为被动观测分配全局事件身份。通过独立 MQTT 主题传输观测信封，原始 MAVLink 主题保持完整二进制。站点使用独立凭据与持久化收件库。中心分别以事件 ID 与接收记录 ID 去重，数据库提交后才向站点确认。证据可以回答哪些站收到同一广播，独立定位验证需要不同测量来源及误差模型。

飞控原始日志、派生离线报告、Ground Truth 与实时投影使用各自的数据路径。日志解析工具按可选依赖安装，配准采用 pyproj。时间映射采用有证据和不确定度的局部锚点，几何变换使用带基准的场景清单。解析或变换证据不足时保留未知状态。

现有 `SimulationBackend` 用于确定性实验，需要调用方可步进虚拟时间并读取评估侧 Ground Truth。PX4 和 ArduCopter 通过共用的进程适配器及 `VehicleCapabilities` 宣告被动遥测、启动和原生日志能力。预留多旋翼、固定翼、地面车辆和水面艇类型。

仿真进程与 GCS 共用本机私有观察边界，UDP 网关只发出遥测。默认保留既有 Web 和媒体栈。真实 ARM 硬件、Windows GCS 兼容和 Gazebo 世界证据另做集成验收。

[架构及部署](../architecture/multi-sitl.md)
