# Linux 边缘部署

## 独立安装

Python 3.12。轻量配置用独立 wheel；标准配置可从仓库锁安装 MQTT 及完整性扩展；扩展配置另装 FFprobe、GStreamer 或 MediaMTX。

    uv build --package ofn-edge --wheel --out-dir dist
    mkdir -p ~/.config/openfieldnet
    cp configs/edge/robot.toml ~/.config/openfieldnet/edge.toml
    python3 scripts/edge_install.py --config ~/.config/openfieldnet/edge.toml install --wheel dist/ofn_edge-0.1.0-py3-none-any.whl --sha256 TRUSTED_SHA256
    ~/.local/share/openfieldnet-edge/current/bin/ofn-edge --config ~/.config/openfieldnet/edge.toml run --samples 3

替换 TRUSTED_SHA256 为可信发布清单中的摘要。首次运行创建配置中指定的 0700 状态目录。validate、check-store、export 和 --version 分别检查配置、应用库、导出本地数据和显示版本。签名发布待加入供应链流程。

## systemd 用户服务与回滚

将 deployments/systemd/ofn-edge.service 安装到 ~/.config/systemd/user/，用 systemctl --user daemon-reload 后执行 enable --now ofn-edge。status 显示进程，journalctl --user -u ofn-edge 读取日志，可用 stop 和 restart 维护。默认使用当前账号。设备读取权限由台架管理员分配。

安装器校验候选版本、创建隔离 venv，并在校验成功后切换活动版本。执行 python3 scripts/edge_install.py rollback，再重启用户服务，可切回上一已安装版本。停止并禁用服务后执行 uninstall 可移除登记的软件版本。配置和持久化目录独立保存。

## 容器、回传与诊断

docker compose -f compose.edge.yaml up --build 启动离线 Mock。新建开发 PKI 后可用 compose.edge-sync.yaml 覆盖文件及 edge-history profile 运行 MQTT 归档。既有 CA 需由授权人员单独签发 edge-robot-lab 证书。其他节点需要独立证书和明确 ACL。认证查看 GET /api/v1/edge-history?node_id=edge-robot-lab，返回 REPLAY。

诊断默认关闭。配置 diagnostics.port 与 diagnostics.token_file 打开回环 API。令牌至少 16 个可打印字符，权限 0600。Authorization: Bearer 令牌用于读取 /v1/state、/v1/events 与 /v1/logs。远程管理可使用已有 SSH 转发。 [ARM64](arm64.md) · [站点配置](station-profiles.md)
