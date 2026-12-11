# Phase 7.4 软件实验复现

```sh
make communication-lab OFN_COMMUNICATION_OUTPUT=.local/phase-07-4.json
uv run --locked --all-packages pytest -q tests/unit/test_communication_labs.py tests/integration/test_flight_review.py
npm --prefix apps/dashboard run test:e2e -- --config playwright.flight.config.ts
```

默认启动的 Dashboard 读取仓库中的 `software.json`。直接运行中心服务可将 `OFN_COMMUNICATION_REPORT` 指向新报告的绝对路径。原始文件包含实验 ID、运行环境、四组场景原始记录、各路径会话统计、SQLite 时延工作负载、HTTP 回环大包和本机视频解码。固定种子可重复交付结果。SQLite、浏览器和解码耗时依机器及当前资源而变动。

GitHub Actions 分别保留新生成的软件报告、Chromium DOM 时间样本和双协议回环 CLI 报告。跨设备时钟和真实无线覆盖待实机证据确认。

[软件测试原始数据](software.json) · [浏览器原始数据](browser.json) · [台架手册](../../deployment/phase-07-4-network-bench.zh-CN.md) · [阶段验收](../../reviews/phase-07-4-review.md)
