# Phase 8.2 树莓派多协议台架

使用 Raspberry Pi OS Lite 64 位、Python 3.12 和经过核验的 ARM64 套件。先按[统一安装指南](edge-install-quickstart.zh-CN.md)核对来源和摘要。预留原始记录、时间索引、SQLite 和 WAL 的空间。现有 24/72 小时试验结束后再进入批准的维护窗口，停用会受影响的用户服务，备份配置和完整状态目录。

## 三种独立记录

~~~bash
bash install.sh
export PATH="$HOME/.local/bin:$PATH"
ofn-edge --build-info
bash install.sh gnss install --approve ofn-gnss.service
bash install.sh crsf install --approve ofn-crsf.service
bash install.sh mavlink install --approve ofn-mavlink.service
ofn-mavlink --build-info
ofn-mavlink devices
ofn-mavlink status --json
~~~

MAVLink 模板的 receiver.enabled 默认是 false。软件测试无需改动。实测须先确认批准、端口身份、电平、串口权限和厂家速率。三种采集器各占一个不同的物理串口及独立数据目录。只接收设备输出，主机 TX 保持断开，不接执行器。修改 ~/.config/openfieldnet/mavlink.toml 的 device、baudrate 和 enabled。优先使用 /dev/serial/by-id 或 by-path。相同端口被占用时核对现有读取者。

~~~bash
ofn-mavlink self-test --level 1
ofn-mavlink self-test --level 2 --seconds 3
ofn-mavlink self-test --level 4 --seconds 2
ofn-mavlink self-test --level 2 --parallel-gnss --seconds 15
ofn-mavlink validate
ofn-mavlink probe
ofn-mavlink self-test --level 0 --profile pi4 --approve mavlink-rx
ofn-mavlink self-test --level 3 --profile pi4 --approve mavlink-rx
ofn-mavlink check-store
ofn-mavlink sessions
~~~

Level 1/2/4 是软件验证。实体科目需输入实际 receiver.id。Pi 3B 改用 pi3。Level 5 须另加 --confirm-long，并在监测短测盘耗后单独执行。实际前台 300 秒记录时保存设备型号、授权记录、串口诊断和状态。检查帧、摘要、丢弃字节、存储增量及实际延迟。按测量结果为 Pi 3B 的 24 小时或 Pi 4B 的 72 小时试验配盘。其余两种协议按[GNSS 自检](gnss-selftest.zh-CN.md)和[CRSF 自检](crsf-selftest.zh-CN.md)执行。

## 服务、离线记录和回放

~~~bash
loginctl show-user "$USER" -p Linger
systemctl --user daemon-reload
ofn-mavlink service status
ofn-mavlink service enable --approve ofn-mavlink.service
ofn-mavlink service start --approve ofn-mavlink.service
~~~

只有在管理员同意时才调整 Linger。自启验收记录开机、首次读取和首次登录时间及进程构建。获批停止时执行 ofn-mavlink service stop --approve ofn-mavlink.service。降级至缺少该程序的版本前同时 disable。离线采集依赖本地磁盘。启用现有 Edge TLS 历史配置后，中心接收限量状态及结构化样本。原始数据保留本地。

~~~bash
read -r -p 'MAVLink session ID ' OFN_MAVLINK_SESSION
ofn-mavlink describe --session "$OFN_MAVLINK_SESSION"
ofn-mavlink export --session "$OFN_MAVLINK_SESSION" --limit 1000 --output mavlink-page.json
ofn-mavlink export --session "$OFN_MAVLINK_SESSION" --format raw-gzip --output mavlink.raw.gz
ofn-mavlink recover --rebuild-index
~~~

停止记录后先备份，在副本上重建索引。独立 GNSS 可在 recording 下设置 compact_index = true，减少派生索引重复字段。原始分卷保持原状。用 next_start 分页导出。在 Telemetry Observation → Raw Inspector 导入同一台架试验的三类 JSON 页，原始分卷按摘要校验后再查看。Flight Review 也有同一回放入口。跨主机或启动证据不足时显示 UNKNOWN。真实断电和拔插需独立记录，不使用 PTY 成功报告作硬件结论。

旧 GNSS Observation 页面也可打开新的 SYNTHETIC 历史导出，同时保留旧版 RECORDED 文件兼容。统一回放只接受本地历史页，不接收实时输入。
