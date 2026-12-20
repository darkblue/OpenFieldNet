# Remote ID 台架安装与运行

使用与设备架构匹配的已核验离线套件，按[统一安装手册](edge-install-quickstart.zh-CN.md)完成校验与安装。采用 Raspberry Pi OS Lite 64-bit、Python 3.12。CLI 和历史查询可单独使用，记录器与 Edge、GNSS、CRSF、MAVLink 独立运行。

```bash
bash install.sh remoteid install --approve ofn-remoteid.service
"$HOME/.local/bin/ofn-remoteid" --build-info
"$HOME/.local/bin/ofn-remoteid" devices
"$HOME/.local/bin/ofn-remoteid" self-test --output "$HOME/remoteid-software.json"
```

安装器创建配置 `~/.config/openfieldnet/remoteid.toml`、状态目录 `~/.local/state/openfieldnet-remoteid` 和用户服务。自定义 XDG 与受管理安装绑定保持有效。初次配置关闭记录与位置共享。已有配置和历史保留。

## 授权台架采集

通过测试设备自身界面或经管理者授权的标识记录确定测试广播器，选择专用控制器。名单条目格式为 `0/aa:bb:cc:dd:ee:ff`（public）或 `1/aa:bb:cc:dd:ee:ff`（random），请使用自己的测试配置。地址轮换后需要重新审核。白名单筛选仅用于授权台架，广播身份未经认证。保留 `share_positions = false` 可独立离线运行。经授权打开共享时，中心存储按边缘既有采样周期发送的位置摘要，使用十分钟轮换别名。自动清理默认关闭，应根据证据用途设定容量和保护标签。

HCI monitor 只读取 Linux 已收到的扫描事件。需由维护人员在专用环境提供已受控运行的被动扫描和必要的 monitor 访问权限。工具不会配置扫描、联网接口、BlueZ 权限或系统服务。常规用户可能收到 PERMISSION_DENIED。没有专用条件时使用离线文件步骤。控制器存在时能力仍为 NOT_RUN，收到并验明受支持的报文后才报告对应能力；Wi-Fi Beacon、NAN 和 BLE 分片重组本版不可用。

在已核对控制器、名单和访问权限后，在配置里将 `enabled` 设为 `true`。

```bash
ofn-remoteid validate
systemctl --user daemon-reload
ofn-remoteid service status
ofn-remoteid service start --approve ofn-remoteid.service
ofn-remoteid status --json
journalctl --user -u ofn-remoteid.service -n 50
```

无人值守由系统维护人员确认用户 Linger 和服务权限后，通过 `ofn-remoteid service enable --approve ofn-remoteid.service` 启用。以延后 SSH 登录、同一次 Boot ID 的首条有效观测和持久化发生在登录前为实机验收依据。软件自检、云端 ARM64、真实 BLE 及断电恢复均独立判定。已有长测期间不要切换版本或重启服务。

## 历史导入、导出与恢复

离线文件为单一授权发射器的 UTF-8 JSONL，每行含 `payload`（25 字节 OpenDroneID 报文或 Message Pack 的十六进制）和 `received_utc`（含偏移的 ISO 8601 或 null）。先审查来源文件。导入不会改写原文件，不自动与中心或实时状态合并。原始分卷内仅保留合法 Location 子报文字节和 OFN 接收元数据。其他消息类别统计不含原文。

```bash
ofn-remoteid decode --input approved-bench.jsonl
ofn-remoteid import --input approved-bench.jsonl --approve authorized-history
ofn-remoteid catalogue
ofn-remoteid check-store
ofn-remoteid export --session SESSION --format csv --output local.csv
ofn-remoteid archive --session SESSION --output local.zip
ofn-remoteid cleanup
```

可通过授权 Data Center 导入密封包，检索、回放及下载。对外共享前确认位置脱敏及授权。需要停止时使用 `ofn-remoteid service stop --approve ofn-remoteid.service`。停止该采集器后，使用 `ofn-remoteid recover --rebuild-index` 从原始证据重建 SQLite，既有数据库备份保留。回滚至无 Remote ID 的版本前需人工处理已绑定服务，维护工具会阻止不兼容切换。

记录树莓派 3B/4B 型号、系统、控制器驱动、已验证广播方式、启动和登录时间、原始校验、采集和持久化计数。Pi 3B/4B 的长测建议分别至少 24/72 小时；真实电源故障另行台架验收。
