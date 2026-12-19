# CRSF 恢复与历史导出

停机后备份整个 CRSF 状态目录，包括数据库、WAL、sessions、时间索引和会话元数据。在副本上操作。SIGKILL 测试只验证进程异常。实际断电可能丢失未同步缓存及硬件写缓存中的数据。

```bash
ofn-crsf check-store
ofn-crsf recover
ofn-crsf sessions
read -r -p '会话 ID ' OFN_CRSF_SESSION
ofn-crsf describe --session "$OFN_CRSF_SESSION"
ofn-crsf export --session "$OFN_CRSF_SESSION" --format json --limit 1000 --output crsf-page.json
ofn-crsf export --session "$OFN_CRSF_SESSION" --format raw --output crsf.raw
```

索引本身损坏时，可在备份副本上运行 `ofn-crsf recover --rebuild-index`。原数据库及侧文件保存在 index-backup-*。恢复验证完整性清单，尾部缺失的时间标记 UNKNOWN，保留可读取的原始字节。导出指定新文件，后续用 next_start 对应的 --start 读取下一页。将 JSON 文件导入 CRSF Observation。若有同一节点、同一 Boot ID 和重叠时间窗的 GNSS 导出，选关联 GNSS 历史。跨主机对齐保持 UNKNOWN。在本地审核原始数据和摘要后再转交获准人员。
