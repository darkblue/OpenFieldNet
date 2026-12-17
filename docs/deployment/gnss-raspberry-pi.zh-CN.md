# GNSS 台架安装 · 0.8.0

树莓派 OS Lite 64-bit，3B 1 GB 或 4B 8 GB。沿用已有系统。采集进程以普通用户运行，不改变接收机和主机时钟。先确认没有运行中的长测或串口采集。

1. 断电后按板卡说明书确认电源与 TTL 电平兼容。M8N TX 接 CH340G RX，连接共地，供电遵循模块要求。CH340G TX 留空。不接车辆、飞控或执行器。插入 USB。
2. 检查驱动与实际设备。常见 CH340 为 ch341，CP210x 为 cp210x，FT232 为 ftdi_sio，原生 USB 可能为 cdc_acm。CH343/CH9102 以当前内核枚举为准。

```bash
uname -m
lsusb
ls -l /dev/serial/by-id /dev/serial/by-path
ls -l /dev/ttyUSB0
id
readlink -f /sys/class/tty/ttyUSB0/device/driver
```

预期 aarch64、对应设备已识别且用户有读权限。仅当设备组确为 dialout 且获管理员批准，可运行 `sudo usermod -aG dialout "$USER"` 后重新登录并确认用户管理器也有此组。不要放宽到全员读写。

3. 按[统一安装手册](edge-install-quickstart.zh-CN.md)从本阶段 PR 的原生 Actions 成功运行下载对应架构唯一 ofn-install 套件。核对提交、构建 ID 和外层 SHA-256，在空目录解压后核验 SHA256SUMS。仅限已审核的未签名候选。已有同版本号的早期候选须按 Build ID 区分。首次安装运行 `bash install.sh` 选 2，选择本机角色与 core。已有标准部署在获批停机后使用选项 3。若已有同版本不同构建，先执行 dry-run 核对来源和审批摘要。禁止为安装取消签名要求。

4. 已有安装包含 ofn-gnss 时，仅安装可选服务。此步骤不会启用或启动服务。

```bash
bash install.sh gnss install --approve ofn-gnss.service
export PATH="$HOME/.local/bin:$PATH"
ofn-gnss --build-info
ofn-gnss devices
nano ~/.config/openfieldnet/gnss.toml
ofn-gnss validate
ofn-gnss probe
```

独立升级 GNSS 时，可在尚未绑定 ofn-gnss 的主机使用单独 core 前缀。运行 `bash install.sh install --instance gnss --node pi4-fixed --features core --unsigned-index "$PIN" --dry-run`。核实后将 --dry-run 换成 --approve 加清单摘要，再执行 `bash install.sh gnss install --instance gnss --approve ofn-gnss-gnss.service`，使用 ofn-gnss-gnss 和 gnss-gnss.toml。维护此实例使用 `bash install.sh upgrade --instance gnss --unsigned-index "$PIN" --dry-run` 或 `bash install.sh rollback --instance gnss --dry-run`，复核后同样追加批准。更新前停止 GNSS 并确认没有保护任务，切换后检查 --build-info、配置和历史，再手动启动。保持配置及数据库，若退到不含 GNSS 的版本则服务不可用。

5. 将 node.id 改成本机身份。receiver 下填实际 id、device 和 baudrate，优先使用 by-id 或 by-path，可另填 devices 输出的字符串 vid、pid、serial、port。默认 115200 8N1。未知时停用所有该串口读者后用 `ofn-gnss probe --scan`。连续三个有效帧才报告速率，UNKNOWN 时检查接线和设备。仅调整 Linux 主机参数。普通 Edge 取消同一串口的 hardware.serial 及 serial_protocol，在原配置保留备份；默认状态路径下自动读取只读快照。首次记录固定设备特征，更换接收机须明确选择新的 receiver.id。无唯一序列号时同端口同特征仍可能无法区分设备。

6. 执行[300 秒短测](gnss-selftest.zh-CN.md)，通过后按[开机记录](gnss-auto-recording.zh-CN.md)配置。读数缺失请先核对接收机实际输出能力。原始数据含敏感位置，仅转交获准人员。
