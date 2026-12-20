# Phase 8.4 基线审计

基线为 main 的 9970e0d，PR #29、#30、#31 已合并。源码版本 0.8.3，最新公开候选为 v0.8.3-preview.1。工作使用基线的新分支。云端 Linux AMD64 的完整 pytest 基线为 343 通过，51.79 秒。

| 区域 | 源码结论 |
| --- | --- |
| GNSS、CRSF、MAVLink | 串口配置与接收线程复用 acquisition，写盘、原始分卷、时间索引及 SQLite 投影复用 gnss_store |
| Phase 8.3 | 已有归档 ZIP、原件校验、中心目录、分页与回放、读租约、边缘/中心独立清理、无人值守配置证据 |
| Edge 诊断和中心 | 协议白名单、中心观测字段白名单及维护工具当前枚举三个记录器；扩大枚举需保留串口校验与存量归档 |
| MAVLink | 封装使用 pymavlink；工程未建立 OPEN_DRONE_ID 专有观测字段映射。MAVLink 自身遥测不产生外部交通观测 |
| 发布 | 已有 XDG、服务独占维护锁、wheel 清单、双架构原生候选及 Preview 校验 |
| 无线 | 未发现 Remote ID provider 或完成的板载蓝牙/Wi-Fi 能力实测 |

协议参照 Apache-2.0 的 OpenDroneID Core C 项目 9af94af4f55e90636ddf6499ee20db629622e6f3。参照报文布局与未知值语义，项目无新增 C 运行依赖。Bluetooth HCI monitor 只读观察，与外围控制发送接口隔离。实际 Pi 3B/4B、BLE 接收、无登录自启和断电测试初始状态均为 NOT_RUN。
