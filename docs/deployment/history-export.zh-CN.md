# 地面历史分析、导出与第三方复核

Phase 7.6 支持同一主题按分卷查看。每次导出仅包含当前卷的选定范围。证据包增加 source-index.json 和 clock-evidence.json。录像及输入原件独立保管。参见[采集与转换](phase-07-6-data-recorder.zh-CN.md)和[Windows 验收单](phase-07-6-windows-review.zh-CN.md)。

## 1. 开启工作区

在隔离的云端开发工作区使用 Docker Compose、Python 3.12、uv 和 Node 22.12+。首次使用先构建基础服务。仅在独立演示环境执行，避免切换现有长测服务。

~~~sh
make demo
make review
make operator
~~~

在私有 3000 端口页面输入本机产生的操作员令牌。不要把令牌写入报告。关闭 Review 时上传不可用。Viewer 可以浏览已有记录。注意浏览器下载目录内可能保留精确历史位置。

## 2. 载入与定位

1. 打开 Flight Review，展开 Ground Test Review。点击“载入两组合成轨迹”，或批量选择符合[观测格式](../protocol/observation-schema.md)的 JSON。真实台架记录先按[采集与转换](phase-07-5-ground-mobility-test.zh-CN.md)操作。相同会话重复上传相同字节会返回既有记录，修改内容后请使用新会话。
2. 也可在 Log Review 导入授权的 ULog、DataFlash 或 TLog，再回到 Flight Review 选择“选择归档日志”和“提取独立主题”。每个主题和时钟时段分开查看，缺少有效性依据时不绘制位置。未提供经纬度的日志仍可在原日志页查看。保留原文件和 SHA-256。
3. 在主记录下拉框选择地面会话。切换地面速度、高度、航向、GNSS、网络记录或事件着色。蓝到橙表示本会话数值由小到大，灰色表示指标缺失。无坐标事件在左栏定位，不在地图造点。标尺和方向基于历史坐标，地图无在线外部底图。
4. 点击轨迹点、事件或曲线定位。播放、暂停、倍速、单步和跳转使用原回放时间轴。事件时间使用来源秒，跳转框使用距本次回放起点的秒数。右栏显示选中的原始样本及归档元数据。未同步来源仅手动浏览。录像在既有历史录像面板单独选择，只有具备明确共同事件和时间误差依据才设置同步锚点。记录时间相近本身不证明已同步。
5. 在左栏用空格分隔设备、日期、来源、固件、环境、协议、UUID 等筛选词。勾选其他会话，最多六组。主轨迹按指标着色，对照只叠加历史位置，表格逐会话给出统计。选择不同信号字段时核对单位和安装条件。接收汇总和 GNSS 各有独立来源，不做空间预测。
6. 在可选计划对照处选择已有 .plan、.waypoints、.wpl 或文本。每个会话只允许一份原始计划。展开格式查看原始文件摘要、行号和可识别位置。紫色仅为历史参考，不参与距离和信号统计。未识别项不连线。未定义时间的计划不直接对齐录像或日志阶段。

## 3. Export Center

可输入主记录的原时钟起始秒和结束秒，留空导出全段。原始时钟为 UTC 时用 Unix 秒。区间须包含至少一条记录。过滤后重新分段和计算，保留全会话身份及原始摘要。多次试验 CSV 使用所有勾选记录的完整时间范围。PNG 仅捕获当前 WebGL 地图、画布曲线和所选比较指标摘要，不含 HTML 浮标、视频或原件。导出前确认地图加载完成。

| 文件 | 内容与约束 |
|---|---|
| trajectory.geojson | WGS 84 经纬度，坐标顺序为经度、纬度。无效位置 geometry 为 null，属性保留高度、速度、基准和一般标注 |
| trajectory.kml / .kmz | 历史点和分段线，KMZ 包含 doc.kml。仅 MSL 高度作为绝对点高写入，其他高度保留在说明 |
| trajectory.gpx | 分段 GPX 1.1。仅 MSL 记录写入 ele，仅明确 UTC 时间写入 time |
| motion.csv / navigation-summary.csv | 时序运动字段及各项逐会话统计。原始信号序列分表 |
| gnss-diagnostics.csv / receiver-diagnostics.csv / communication-statistics.csv / resource-statistics.csv | 四组独立表格，不带经纬度。Excel 中以 UTF-8 导入，身份、日期列选择文本 |
| experiment.json / hardware.json / statistics.json | 实验条件、硬件及派生统计 |
| events.json / time-anchors.json / video-index.json | 事件、时钟依据和录像引用 |
| evidence.zip | 包含上述归档文件、manifest.json、export-metadata.json、SHA256SUMS。原日志、录像与计划原件另行保管 |

在新建空目录核验由本系统导出的 ZIP。Windows 使用 WSL 或 Git Bash 运行以下命令。已有目录时换新名称。

~~~sh
mkdir check-ground && cd check-ground
unzip ../evidence.zip
sha256sum -c SHA256SUMS
~~~

每项应显示 OK。摘要用于内容一致性校验，当前无数字签名。私钥和令牌禁止作为字段、笔记或原件附件导入。导出前人工检查数据授权和位置隐私。信号 CSV 与位置文件分开授权、分开保存。完整 ZIP 仅供受授权的复核人员使用。

## 4. 第三方历史兼容性

| 对象 | 官方依据及本次验证 | GUI |
|---|---|---|
| QGroundControl Stable 5.1 | [Plan View](https://docs.qgroundcontrol.com/Stable_V5.1/en/qgc-user-guide/plan_view/plan_view.html)说明导出 KML。[Plan 格式](https://docs.qgroundcontrol.com/master/en/qgc-dev-guide/file_formats/plan.html)用于核对 JSON 结构。已测试本系统读取简化 Plan 和 WPL 样本 | 5.1.5 历史 KML、KMZ、GPX 及日志导入 NOT_RUN |
| Mission Planner | [官方 TLog 文档](https://ardupilot.org/planner/docs/mission-planner-telemetry-logs.html)说明日志回放及生成 KML、GPX、KMZ 的工作流程。本系统读取仓库 PX4 SIH 重置接收时钟的 TLog | Windows 版本及各格式导入 NOT_RUN |
| 本系统历史参考文件 | XML、JSON、分段和归档摘要有自动化验证。此处不涉及第三方 GUI 插件和完整标准认证 | 不自动转换成可执行任务 |

官方支持导出某格式不能证明客户端可直接导入同格式历史轨迹。按[Windows 人工验收模板](mission-planner-acceptance.md)，在无外设连接的独立测试环境中记录软件版本、文件摘要、所用历史浏览入口、可见段数、首末时间、高度基准与错误信息。若只有任务编辑入口，停止测试并记录不支持历史图层。禁止上传或执行任务。
