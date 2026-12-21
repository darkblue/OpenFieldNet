# Phase 8.5 树莓派实机验收

| 板卡 | 建议角色 | 起始负载 | 持续验收 |
|---|---|---|---|
| Pi 4B-1 | pi4-mobile | Standard Edge、获准 GNSS。按外设准备情况增加 CRSF 或 MAVLink | 72 小时 |
| Pi 4B-2 | pi4-fixed | Standard Edge、固定观测。Remote ID 仅用于授权 BLE 台架 | 72 小时 |
| Pi 3B | pi3-observer | Lite Edge 与一个获准采集器 | 24 小时 |

已有设备保留原节点身份、证书、配置、历史和状态路径。选择各自的串口稳定路径并确认设备输出和电平。主机 TX 物理断开，执行器保持断开。每台只启用已授权且存在的外设。自定义 XDG 安装沿用其维护绑定。

## 一页现场清单

1. 在 [Actions](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) 选择经审查的**同一候选提交和 Run Attempt**，下载本机架构的安装套件。Pi OS Lite 64 位应显示 `aarch64`。把独立取得的外层 SHA-256 与 `sha256sum` 或 Windows `Get-FileHash -Algorithm SHA256` 输出对照。内层校验、索引 PIN、安装许可仍按[快速安装手册](edge-install-quickstart.zh-CN.md)执行。候选为 UNSIGNED。
2. 保持已有长测运行。先执行下方只读检查，逐台核对节点名、运行与安装构建、storage 绑定、盘余量、CA、服务和采集器。发现不一致就保留原报告。需要迁移、安装、启用、停止、重启或回滚时安排批准的维护窗口。
3. 每台依次取 Level 0–3 证据。Level 3 观察 300 秒。检查有效记录、水位、SQLite 完整性、状态和报告路径。缺少外设的科目标明 BLOCKED 或 NOT_RUN。
4. 核对供电、物理安装与空间，再确认 Level 4。另一终端查进度，期间保持相同配置与构建。Pi 3B 核对 150 MiB Agent 峰值 RSS 和 350 MiB 独立核心服务 cgroup 预算。
5. 导出后离线核验 ZIP。人工审阅摘要中可能包含的节点身份、目录、挂载和设备诊断。只将审阅后的 `dashboard.json` 导入该节点既有 Hardware Acceptance Center。原件 ZIP 和获准备份分开保管，记录独立 SHA-256。复测保留前一次失败或中止证据。

## 逐台执行

这些命令只读配置、服务和状态，bench 另在 `~/ofn-results/<节点>/<run-id>/` 写入证据。用同一有记录的试验 UUID 关联三台报告，或省略 `--experiment` 保留各次运行 ID。

```bash
uname -m
ofn-edge --build-info
ofn-edge update status
ofn-edge service status
ofn-edge recorders boot-report
ofn-edge bench plan
```

```bash
EXP=11111111-1111-4111-8111-111111111111  # 换为本轮实际 UUID
BOARD=4B                             # Pi 3B 用 3B
for level in 0 1 2 3; do
  ofn-edge bench --level "$level" --reference "$BOARD" --experiment "$EXP"
done
# 在维护人确认供电、空间、授权与角色后单独执行
ofn-edge bench --level 4 --confirm-long --reference "$BOARD" --experiment "$EXP"
```

```bash
ofn-edge bench status
ofn-edge bench report --run-id <实际运行编号>
ofn-edge bench export --run-id <实际运行编号>
ofn-edge bench verify --source ~/ofn-results/<节点>/<实际运行编号>/evidence.zip
```

`plan`、`verify` 和 `integration.json` 由 0.8.5 候选提供。较旧安装仍可使用其原有 bench。Level 0 检查资格和绑定。Level 1 查看运行进程及已持久化记录。Level 2 在合格板卡上对已经启用的独立采集器取两个快照。Level 3/4 保留原有核心采样和时长条件，对各独立采集器比较起止快照、进程、配置、构建、原始水位、有效帧和只读 SQLite 检查。缺少数据或存在共享设备/目录冲突时查看每个采集器的诊断。快照不能确认两次采样之间的每一条报文。包含 POSIX 本地路径或设备指纹的文件在对外分享前应审查。校验 ZIP 证明成员字节与摘要一致，真实性仍需核对板卡、运行环境和取得过程。

## 独立物理科目

- **无人值守**：管理员在获准窗口确认用户服务已启用并人工确认 Linger。保留同一 boot ID 的用户服务启动与第一条有效已持久化记录的单调时钟证据，从授权系统日志取得首次登录时间。延迟 SSH 以便采集器先记录，证据缺少任何一环时保持 BLOCKED。接收器晚到、USB 拔插、断网及恢复各留独立报告。
- **真实断电**：只使用已备份的专用测试台架，由负责人操作。先建立获准数据源的独立序列及时间证据，记录中止前水位，重启后保留原件，在副本检查哈希、字节前缀及索引重建。分开统计尚未读取、已读取未同步、存储缓存及派生索引缺口。应用层 5 秒目标及 SIGKILL 测试的范围不涵盖真实断电。实测超目标明确标为 FAIL。低磁盘试验仅用限额或隔离测试空间。
- **普通网络中断**：在批准的 LAN 和节点中，以合成数据或只读观测标记发送、最后新鲜、断开、恢复及首条新记录。保存中心到达年龄、同会话缺口、队列深度、历史待确认和本地原始摘要。独立核对历史重传后的新旧投影和本地原件。无线实际配置由负责人查看，保存加密类型及授权证据，省略 Wi-Fi 密码、SSID、地址及密钥。
- **桌面媒体**：按[媒体架构](../architecture/media.md)启动获准的私有发布源和独立观看服务。核对摄像头/源标签、实际帧、Viewer OSD 开关、冻结或中断、录像原件哈希及时间锚点。按中心授权分别验证观看和拒绝。摄像头到媒体服务、信令与浏览器画面为独立跳。媒体保持独立，录像不写入 MQTT。
- **升级及回滚**：先保留报告、原始证据和旧构建收据。遵循[升级与回滚手册](edge-upgrade-rollback.zh-CN.md)，保持 `previous`，逐项核验目标版本包含已配置采集器。核对软件盘上身份与重启后的实际进程。回滚不恢复数据库，暂停活动服务须独立批准。
