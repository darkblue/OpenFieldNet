# 用户级静默记录

完成[安装和设备复核](gnss-raspberry-pi.zh-CN.md)，确认同一串口没有其他读者。查询当前登录用户的 linger。若为 no，仅在管理员明确同意后执行第二行。这会影响该用户的所有用户服务。

```bash
loginctl show-user "$USER" -p Linger
loginctl enable-linger "$USER"
systemctl --user daemon-reload
ofn-gnss service status
ofn-gnss service enable --approve ofn-gnss.service
ofn-gnss service start --approve ofn-gnss.service
systemctl --user is-enabled ofn-gnss.service
systemctl --user is-active ofn-gnss.service
ofn-gnss status --json
journalctl --user -u ofn-gnss.service -n 40
```

enabled 表示随用户管理器启动，active 表示服务进程存在。检查 connection、frame_age_s、bytes_durable 和 sqlite。未插设备时为 WAITING_DEVICE，接入后观察递增计数。IDENTITY_MISMATCH 须核对物理端口和设备，DEVICE_BUSY 检查其他占用者。STORAGE_BLOCKED 保留证据后释放无关空间。禁止在长测期间重启。专用台架在维护窗口正常重启后不登录，稍后登录检查 journalctl --user -b -u ofn-gnss.service 和 sessions 的首条时间，确认确实早于 SSH 登录。

```bash
ofn-gnss service stop --approve ofn-gnss.service
ofn-gnss service disable --approve ofn-gnss.service
ofn-gnss sessions
ofn-gnss check-store
```

仅在决定停止或停用自启时运行对应命令。普通 Edge 不依赖此服务。默认不通过 MQTT 发送原始数据。
