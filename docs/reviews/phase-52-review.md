# Phase 5.2 动态站点验收

基于合并到 main 的第五阶段代码开发。首次 Compose 验收在 GitHub 的 AMD64 runner 运行实际 ArduCopter 4.6.3 和私有 Mosquitto。中心收件及拓扑使用 PostgreSQL，站点使用独立 SQLite WAL。三类动态站共收到 16 个相同源事件。车载站回传断开后在本地积累 8 条待确认接收记录，恢复后中心收到了这批历史记录以及中断日志。同一次试验始终使用同一个 SITL 会话，broker 的启动时间保持一致。

| 场景 | 证据 |
| --- | --- |
| D01、D02 加入固定、车载和船载站 | 在已产生实际遥测的 SITL 上在线加入。原始源事件身份在三站一致。 |
| D03、D04 主动退出与异常终止 | 观察到主动离开、MQTT Will 及租约超时。离线过程健康未知，位置保留为最后已知。 |
| D05–D07 回传中断、本站保存、恢复 | 中心收件数在中断期保持稳定，本站接收仍增长。恢复后确认缓存和本地中断日志。 |
| D08、D09 节点重启和旧消息 | Compose 验证重启建立新会话。自动化数据库测试在新会话建立后注入旧 Will，验证无状态回退。 |
| D10 事件去重 | 不同站保留独立接收记录，共用原始事件身份。继承重复收件和冲突事件测试。 |
| D11 观测路径不可用 | 关闭余下观测连接并暂停静态观察组。中心显示无在线观测路径，SITL 维持同一会话。 |
| D12 授权 | 未经认证的注册被拒，已撤权的现场站点无法继续取得观测。未注册但持有实验 CA 证书的客户端取得三次 MQTT PUBACK 135，中心注册接口拒绝未认证操作。 |
| D13 中心重启 | 显式重启中心，验证持久化成员、退出历史与同一 SITL 会话恢复。 |
| D14 媒体隔离 | 沿用独立 MediaMTX 流程，实际复测默认 RTSP 与可选 SRT 输入的 WebRTC 播放和媒体停机后的 MQTT 遥测。 |
| D15 拓扑历史 | 比较相邻游标序号并查看站点历史。界面展示最后已知位置、未知维度和事件时点重建，Chromium 验证返回实时拓扑。 |

Zenoh 1.10.2 在隔离的 loopback mTLS router 上实际观察到固定站 token 出现、进程被终止后的消失、移动站 token 出现与主动取消。无权限的证书不能广播该站点标识。Zenoh 验收范围为协议存在状态和访问控制；ArduCopter 成员管理、拓扑投影与历史恢复由 MQTT 完成。

这些结果用于软件仿真验收。模拟回传中断是独立 MQTT 连接的切断。长时间存储上限、独立路由与硬件通信行为留待专项验证。浏览器只读，进程和故障控制从实验主机 CLI 执行。

[首次 ArduCopter Compose 验收](https://github.com/darkblue/OpenFieldNet/actions/runs/48536398651) · [启动和数据路径](../architecture/dynamic-stations.md)

最终 Compose 回归确认动态操作期间 broker 与中心启动时间保持一致。控制脚本另行有意重启中心以验证持久化恢复，ArduCopter 会话贯穿整个试验。同一次回归观察到三个三站共同源事件，故障窗口积累八条本地待确认记录。两项专用 Chromium 测试通过。

[最终 SITL 与 Chromium](https://github.com/darkblue/OpenFieldNet/actions/runs/48538082342) · [Zenoh 实测及 ARM64](https://github.com/darkblue/OpenFieldNet/actions/runs/48537363930) · [独立媒体复测](https://github.com/darkblue/OpenFieldNet/actions/runs/48537362652) · [默认核心回归](https://github.com/darkblue/OpenFieldNet/actions/runs/48537363807)
