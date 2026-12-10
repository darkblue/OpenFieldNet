# 动态 SITL 站点与拓扑

ArduCopter SITL 发布现有证据主题。Station Agent 通过独立 MQTT 观测会话接收，在本地 SQLite WAL 保存实际收件。第二个 MQTT 会话发出心跳并回传缓存。中心分别维护站点当前状态、拓扑事件、原始业务事件与分站接收证据。浏览器从认证 API 只读查看。

AMD64 Linux 执行 `make ardupilot` 后使用下列命令。现有 5.1 部署执行一次常规升级，将新的 ACL 目录和信任链挂载到 broker。升级保留用户卷、历史和原有 CA。其后的入网、退出、撤权和故障切换可在 SITL 运行时执行。

```sh
python3 scripts/station_lab.py join station-lab-north --kind fixed --north 40
python3 scripts/station_lab.py join station-lab-road --kind vehicle --east 30
python3 scripts/station_lab.py join station-lab-surface --kind vessel --east -35
python3 scripts/station_lab.py backhaul station-lab-road --down
python3 scripts/station_lab.py cache station-lab-road
python3 scripts/station_lab.py backhaul station-lab-road
python3 scripts/station_lab.py observation station-lab-road --down
python3 scripts/station_lab.py observation station-lab-road
python3 scripts/station_lab.py pause station-lab-road
python3 scripts/station_lab.py resume station-lab-road
python3 scripts/station_lab.py restart station-lab-road
python3 scripts/station_lab.py leave station-lab-north
python3 scripts/station_lab.py revoke station-lab-road
```

退出终止进程并保留 SQLite 与中心历史。撤权保留进程，便于验证权限生效，之后可用退出命令关闭节点。重新加入使用同一身份和状态目录，递增进程代次。可用类型还包括 portable 与 edge。所有坐标为合成 ENU，单位米。回传故障由节点侧开关切断专属连接。两个连接可共用实验 broker，broker 故障会同时影响两条路径。

打开 Dashboard 的 **Dynamic Topology**。页面分别显示成员身份、进程、回传、独立观测、存储、媒体和时钟。心跳间隔两秒，租约十秒，MQTT keepalive 五秒，关闭离线会话积压。失联节点显示最后已知位置，内部状态标记为 UNKNOWN。拓扑事件由中心按写入 ID 分页。选择事件重建该时点的成员及连接状态，返回实时拓扑后恢复查看当前状态。回放基于已记录的变化事件。

`GET /api/v1/sitl-topology?limit=40&before=…` 要求 viewer 会话。未确认收件配额 20,000 条，运行记录配额 2,000 条。达到配额时优先回收已确认旧记录。中心按记录 ID 去重并在提交后确认。未确认记录占满配额时站点报告存储降级。媒体仍由独立服务提供。

Zenoh 的实验路由验证证书作用域与 Liveliness 加入、退出和异常终止。在 MQTT 中心链路之外运行。

[审计](../reviews/phase-52-audit.md) · [ADR](../adr/0012-dynamic-station-membership.md)
