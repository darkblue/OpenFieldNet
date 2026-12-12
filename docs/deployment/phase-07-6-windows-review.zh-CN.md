# Windows 历史兼容性验收单

本轮 Mission Planner GUI 和 QGroundControl GUI 均为 NOT_RUN。以下各项单独登记，不能用 MAVProxy、内部解析、XML 合法性或其他版本的测试代替。

1. 在隔离的 Windows 测试账户启动已获准的客户端，记录 Windows 版本、客户端完整版本、插件和语言。禁用自动连接，拔除设备，断开真实网络输入，确认没有载具连接。不要使用上传、同步、参数写入或执行按钮。
2. 准备授权的 SITL 记录副本。保留 DataFlash BIN、ULog、TLog、QGC Plan、WPL 及 Review 导出的 KML、KMZ、GPX 原件。PowerShell 执行下方命令。校对 SHA-256，记录导出卷、区间、原始基准、固件与软件版本。
3. 逐项在空白离线会话中检查菜单，优先使用下表入口。没有对应入口或明确不支持时保存原文，记为 BLOCKED 并说明版本限制。不要改扩展名假装兼容。每份文件分别记录打开、显示、时间、坐标和高度结果。
4. 对有时间及位置的记录核对首尾及至少一个中间点。区分 UTC、接收机时间、飞控启动秒和无日期时刻。检查经纬顺序、角度、米与英尺、MSL、相对高度、离地高度及未知基准。定位无效段不应当被作为可信连续位置。缺少基准时写 UNKNOWN。
5. 退出后再次核验摘要。将脱敏截图与软件版本、错误文本和样本行号留在实验目录。只提交获准公开的结果。

~~~powershell
$folder = Read-Host '历史副本目录'
Get-ChildItem -LiteralPath $folder -File | Get-FileHash -Algorithm SHA256
~~~

| 样例 | 操作 | 应核对项 |
|---|---|---|
| DataFlash | Mission Planner → Data → DataFlash Logs → Review a Log，选择本地 BIN | GPS、ATT、MODE 主题各自原始采样和单位 |
| ULog | 在该版本 QGC 查找离线日志浏览入口，确认是否仅支持下载或上传 | 无本地解析功能时记录限制，禁止将文件上传公网 |
| TLog | Mission Planner 的 Telemetry Logs 或 QGC 的离线 Replay，手动选择文件、播放、暂停、跳转 | 设备发现、接收时间、姿态、缺口和回放速度 |
| KML、KMZ、GPX | 分别查找本地历史轨迹或地图参考层导入 | 仅有转任务功能时停止，不能将其算作历史参考兼容 |
| QGC Plan、MAVLink WPL | Ground Review 只读附加计划，第三方客户端仅在离线副本中查看原件 | 核对支持的简单全局项、坐标参考及摘要，不将历史轨迹另存为任务 |
| 损坏副本、不支持格式 | 单独打开截断样例 | 明确拒绝或报告限制，原件不变 |

记录格式为每行一项。只有看到并核实对应结果才填 PASS，结果错误填 FAIL，受环境或版本限制填 BLOCKED，未执行填 NOT_RUN。

~~~text
实验编号 | 软件及版本 | 插件 | 文件摘要 | 操作 | 预期 | 观察 | 时间依据 | 坐标与高度 | 证据编号 | 判定
~~~
