# Phase 8.3 边缘记录与中心历史

## 树莓派部署

使用 Raspberry Pi OS Lite 64 位和通过原生 CI 的 ARM64 套件。按[统一安装手册](edge-install-quickstart.zh-CN.md)核对候选索引及摘要。已有安装通过批准的维护窗口升级，保留配置、状态目录和用户单元。现场接收机仅提供输出，主机 TX 物理断开。使用获准设备稳定的 by-id 或 by-path 地址。

在 Edge 配置中设置该板独有的 node.id。以下示例选择三个协议。Pi 3B 可只选择 Lite Edge 及一个协议，其余参数省略。已有 Edge 用户单元可略去 --include-edge。

~~~bash
export PATH="$HOME/.local/bin:$PATH"
ls -l /dev/serial/by-id/ /dev/serial/by-path/
ofn-edge --build-info
read -r -p 'GNSS device: ' GNSS_DEV
read -r -p 'CRSF device: ' CRSF_DEV
read -r -p 'MAVLink device: ' MAVLINK_DEV
read -r -p 'Existing Edge node.id: ' NODE
ofn-edge recorders plan --include-edge --receiver "gnss=$GNSS_DEV" \
  --receiver "crsf=$CRSF_DEV,420000" --receiver "mavlink=$MAVLINK_DEV"
ofn-edge recorders configure --include-edge --approve "$NODE" \
  --receiver "gnss=$GNSS_DEV" --receiver "crsf=$CRSF_DEV,420000" --receiver "mavlink=$MAVLINK_DEV"
systemctl --user daemon-reload
loginctl show-user "$USER" -p Linger
ofn-edge recorders enable --include-edge --approve "$NODE" \
  --receiver "gnss=$GNSS_DEV" --receiver "crsf=$CRSF_DEV,420000" --receiver "mavlink=$MAVLINK_DEV"
~~~

configure 仅创建缺失配置和相符的单元。若已有配置，向导核对绑定后沿用。重复串口、目录重叠及示例节点 ID 会阻止配置。采集模板默认禁用真实接收；向导仅启用用户明确选定的配置。设备管理员可在批准后设置 Linger。enable 只登记自启，不启动现场服务。获批后可用对应采集器的 service start 和单元名批准参数启动短测。

## 本地历史和循环保留

~~~bash
ofn-mavlink catalogue --limit 25
ofn-mavlink storage
ofn-mavlink cleanup
ofn-mavlink audit
read -r -p 'Sealed session ID: ' SESSION
ofn-mavlink protect field-test --session "$SESSION" --approve "$SESSION"
ofn-mavlink archive --session "$SESSION" --output "./$SESSION.zip"
sha256sum "./$SESSION.zip"
~~~

GNSS 和 CRSF 提供相同历史命令。cleanup 默认预演；单次手动清理须在预演后同时传入 --session 和 --approve，值均为选择的会话 ID。解除保护同样需要批准会话 ID。

自动回收默认关闭。维护者在停止对应服务的授权窗口备份配置后，可在该采集器 TOML 的 [storage] 中设 auto_delete = true。默认年龄 30 天，容量上限 0（不设上限），磁盘保留 1024 MiB，每 300 秒检查，保护带标签的会话。经明确批准可再设 allow_early_eviction = true，按设备预算调整 max_history_mib、min_free_mib、warning_free_mib、reclaim_trigger_mib 和 reclaim_target_mib。策略开启后，符合条件的本地单副本也会过期。活动会话、读租约、完整性异常和显式保护会阻止清理。SQLite 复用空闲页以避免主动 VACUUM。有限配额按会话文件和数据库占用页计算，存储预警仍使用文件系统的实际剩余空间。生效的策略版本及变化可通过 audit 查询。

ofn-edge 摘要日志的年龄清理须在自身配置独立设定 storage.auto_delete = true。已确认和仅本地事件可按年龄批量清理，待 MQTT 确认记录继续受保护。

默认原始批处理周期 1000 毫秒，缓冲 1 MiB，最大目标持久化窗口 5000 毫秒，派生库独立提交。写入和时间索引均同步后才更新原始水位。正常退出刷新缓冲，异常终止后先保留原件再运行对应 recover。默认原始 256 MiB 或 3600 秒后轮换会话。会话边界可能切开单条报文，保留原始字节并记录解析边界。

## 中心和历史查询

在原部署命令加入 compose.history.yaml。通过部署秘密注入 OFN_HISTORY_ADMIN_TOKEN（至少 24 字符），并经 TLS 访问。普通 viewer 只读。Data Center 的 Import Center 接受封存的 ZIP 和独立 SHA-256。客户端也可以把 ZIP 请求体提交到 /api/v1/data-center/import，使用既有 viewer 会话、历史管理 Bearer 令牌和 X-Content-SHA256。成功返回 ARCHIVED_VERIFIED 及摘要。单包上限 512 MiB，默认完整归档配额 8 GiB。

Data Center 分别显示完整归档和独立中心采样。选择会话，按时间和类别查询历史。结构化导出覆盖服务端所有匹配记录。Statistics 可对选中会话分别计算字段的有效样本、最小值、均值及最大值。每个会话最多扫描 25 万条，超出时缩小区间或限定报文类型。Storage Management 和 Edge Device Management 可按节点读取实际存储摘要。整会话 ZIP、原始或 gzip 下载使用独立链接。缺少时钟锚点的不同主机独立查看。既有日志、地理格式和媒体继续使用 Flight Review、Ground Review 及 Series Review 入口。

中心策略由 OFN_HISTORY_POLICY 设置，例如 {"archives_days":90,"protocol_observation_days":30,"max_archive_mib":8192,"interval_s":300}。天数为 0 或省略表示该类自动清理关闭。管理者可在 Retention Policy 预演并批准 UTC 截止点。带保护标签的中心完整归档保留。中心策略和边缘策略独立。

## 开机及持续运行验收

1. 分别完成 300 秒独立、并行短测，保存状态、SQLite 完整性、分卷、磁盘及构建身份。
2. 在批准的台架窗口重启。关闭中心和网页，延迟 SSH 登录。登录后运行 ofn-edge recorders boot-report，并传入安装时的 --receiver 参数。
3. 保存启动、服务开始、首条有效记录已持久化时刻、首次登录、软件版本及配置摘要。系统日志不可读时保持 UNKNOWN。核对重启前后会话、摘要和原始记录完整性。
4. 对设备晚到、USB 拔插、单个进程退出、断网、磁盘压力和正常重启分别提交证据。实际断电单独验收。
5. Pi 3B 验收 24 小时，Pi 4B 验收 72 小时。SD 卡和 SSD 分别记录温度、CPU、内存、空间及实际块设备写入量。保留设备型号、文件系统和采样时段。

回退前确认目标版本具备所绑定服务且能解析 TOML。0.8.2 不识别新保留键，先备份并在批准的窗口准备兼容配置。升级和回退保留原始状态目录。
