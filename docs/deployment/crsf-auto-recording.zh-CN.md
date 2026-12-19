# CRSF 开机记录

先确认实际设备和存储配额，完成安装与短测。GNSS、Edge 与 CRSF 各有独立用户服务。相同物理端口只分配给一个读取者。查看登入保留状态。用户管理员明确批准后可配置 `loginctl enable-linger "$USER"`，这会影响该用户的全部用户服务。

```bash
loginctl show-user "$USER" -p Linger
systemctl --user daemon-reload
ofn-crsf service status
ofn-crsf service enable --approve ofn-crsf.service
ofn-crsf service start --approve ofn-crsf.service
ofn-crsf status --json
journalctl --user -u ofn-crsf.service -n 50
```

维护窗口执行 `ofn-crsf service stop --approve ofn-crsf.service`，备份整个状态目录。回滚到 0.8.0 前同时使用 disable，保留 CRSF 配置和证据。采集进程持有共享安装锁。检查接收机独占、存储和最近有效观测，再继续维护。开机验证在重启后延迟登录，结合上一启动的采集证据与本次自启日志判断。长测保持现有配置和保护标记，由操作员单独批准。
