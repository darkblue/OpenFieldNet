# Phase 8.0 · GNSS 开发审计

主线 69b32de（#23，0.7.9）中的普通 Edge 按 tick 读取串口，不能保留完整混合流。已有 GGA、历史 NMEA、Linux 时钟诊断、Ground Recorder、Edge 安装收据与历史地图。复用这些组件。以待审 #24 的 7e083b7 标准目录为依赖，#25 添加独立服务。两者同为 0.8.0 候选，仅凭版本号无法选择制品。按完整提交及构建 ID 区分。未合并、未发布稳定版。

## 可复核软件证据

- [首版原生 CI](https://github.com/darkblue/OpenFieldNet/actions/runs/49992101505) 对应 efdfe54，ARM64 和 AMD64 原生、候选构建通过。[最终提交及检查](https://github.com/darkblue/OpenFieldNet/pull/25/checks)按最新 head 核对。原生 runner 不等于 Raspberry Pi。
- Linux 云端 244 项 pytest 通过，含 tests/integration/test_edge_gnss.py 的 39 项。mypy 覆盖 97 个源文件。Chromium 独立挂载 GNSS 页面，导入 PTY 导出的三话题记录，播放到第 5 帧、显示 GPS/10/1，原始下载与输入 cmp 一致。
- [P1 首测](../benchmarks/phase-08/pty-30s.json) 与 [P2 复测](../benchmarks/phase-08/retest.json) 使用云端 Linux 容器文件系统、合成 GGA 与 NAV-CLOCK 混合流，按 115200 8N1 等效字节率调度，2 秒分卷。底层物理介质未知。两次各 345515 字节、7274 帧、15 卷，逐字节一致，应用丢弃 0。P1 读至同步最大 1766.75 ms，fdatasync 峰值 1098.4 ms。P2 分别为 465.41 和 7.38 ms，读至提交最大 923.69 ms。子进程 CPU 秒除以运行秒约 3.24% / 2.91% 单核，峰值 RSS 20268 / 20044 KiB。P1 同步调用本身超限，不能把 P2 当成问题消失。后续在独立存储上量测 WAL、原始卷及目录同步排队，先实测再调度，不削弱刷盘。
- [K 进程中断](../benchmarks/phase-08/kill.json) 5 秒 SIGKILL，57570 字节、1212 帧、3 卷恢复，最后已发布水位落后 760 字节。内核页缓存仍存在，不能证明断电持久性。

## 逐项验收

下表代码默认位于 packages/edge/src/ofn_edge，测试省略 test_ 前缀。性能栏横线表示未单独计时。所有实体结论均为 NOT_RUN。

|OFN-GNSS|实现及代码|用例及软件结果|性能|限制|实机|
|---|---|---|---|---|---|
|001|acquisition.py 独立读线程、无中心依赖|pty PASS|P1/P2|独立进程|NOT_RUN|
|002|acquisition.py sysfs 特征、稳定路径、互斥|ownership PASS|—|USB 驱动、拔插待测|NOT_RUN|
|003|acquisition.py 8N1、被动扫描|config、pty PASS|P2|扫描需接收机持续输出|NOT_RUN|
|004|gnss_stream.py、nmea_history.py 九类 NMEA|nmea、sat_and_sbas_are_distinct PASS|P2 含 GGA|厂商扩展未知|NOT_RUN|
|005|gnss_stream.py 15 种 UBX、混流重同步|ubx、resync、capabilities_need_valid_evidence PASS|P2 含 CLOCK|RAWX 等只存字节|NOT_RUN|
|006|gnss_store.py 会话、块时间、原始偏移|durable_offsets_and_rebuild PASS|P2|跨卷需连续读取|NOT_RUN|
|007|gnss_cli.py describe、GnssObservation.tsx|durable_offsets_and_rebuild、卫星测试 PASS|—|分页面统计，非绝对精度|NOT_RUN|
|008|gnss_stream.py、acquisition.py 主机及接收机时钟|time_evidence、stale_fix_and_host_step PASS|—|PPS NOT_AVAILABLE，无跨机同步推断|NOT_RUN|
|009|gnss_store.py 原始流优先、SQLite 投影|database_blocked_raw_survives PASS|P1/P2|积压可触发重建|NOT_RUN|
|010|gnss_store.py 双文件同步、水位、卷摘要|low_space_and_sync_failure、pty PASS|K|断电尾部损失未知|NOT_RUN|
|011|gnss_store.py 自动及显式恢复|missing_index_rebuilt_but_missing_seal_rejected、pty PASS|K|损坏库须副本重建|NOT_RUN|
|012|gnss_store.py 软配额及空间估计|low_space_and_sync_failure PASS|P2|不自动清理|NOT_RUN|
|013|deployments/systemd/ofn-gnss.service|edge_setup_trial.py 安装 PASS|—|linger、重启未验|NOT_RUN|
|014|configs/edge/gnss.toml、acquisition.py|config PASS|—|只读双轨模式|NOT_RUN|
|015|gnss_cli.py 原始流、JSON、CSV、引用|原生 trial 和本地 export PASS|—|需选择已关闭会话|NOT_RUN|
|016|gnss_test.py、scripts/gnss_*.py|pty、原生 Level 2/4 PASS|P2/K|3/5 待板卡|NOT_RUN|
|017|gnss_test.py 归档、哈希、JUnit|本地打包 PASS|P2/K|原始位置单独授权导出|NOT_RUN|
|018|gnss_test.py 字节及时间分别判定|字节 PASS，同步目标 FAIL|P1/P2/K|CPU、内存和 10 秒重连须实测|NOT_RUN|
|019|apps/dashboard/src/GnssObservation.tsx|Chromium 本地导入播放下载 PASS|—|离线页，非实时串口展示|NOT_RUN|
|020|runtime.py、recorder.py、hardware.py|ownership、stale_fix_and_host_step PASS|—|默认目录快照，引用附件手动关联|NOT_RUN|
|021|scripts/edge_bundle.sh、edge_setup.py|edge_setup_trial.py 双架构 PASS|—|共享 core wheel，可选部署独立实例，未签名|NOT_RUN|

[安装](../deployment/gnss-raspberry-pi.zh-CN.md) · [开机记录](../deployment/gnss-auto-recording.zh-CN.md) · [恢复](../deployment/gnss-recovery.zh-CN.md) · [分级测试](../deployment/gnss-selftest.zh-CN.md) · [架构和数据语义](../architecture/gnss-acquisition.md)

实机下一步按独立台架、300 秒、无登录重启、USB 断连及更换防误接、24/72 小时、备用介质断电顺序取证。不得操作正在长测的节点。u-center 实际导入、外部时钟精度、车载及物理射频结论均无证据。
