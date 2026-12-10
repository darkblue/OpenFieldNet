# Station Edge 配置

普通固定站、车载站、船载站、便携站的 TOML 类型分别为 fixed-station、vehicle-station、vessel-station、portable-station。它们共用边缘采集、诊断与存储核心。configs/edge/station.toml 可脱离中心独立验证。

建立专用 SITL 站点镜像

    docker build --build-arg EDGE_PACKAGE=ofn-mavlink -f deployments/edge.Dockerfile -t openfieldnet-edge-station:dev .

沿用 OFN_STATION_CONFIG 定义的站点身份 JSON、OFN_STATION_STATE 的 WAL 目录与分离 mTLS 证书。设置 OFN_STATION_RUNTIME_IMAGE=openfieldnet-edge-station:dev 后可用 scripts/station_lab.py join 启动固定、车载或船载站。观测与回传连接分开，历史在数据库提交后确认。可重开既有 receptions、notices、incarnation 表，升级不删除证据。[动态站点](../architecture/dynamic-stations.md)
