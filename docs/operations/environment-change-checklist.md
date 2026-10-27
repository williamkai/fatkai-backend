# 環境變更驗收清單

這些項目只在對應的環境或信任邊界變動時才查核，平時不是待辦。已接受的取捨理由看 [known-design](../decisions/known-design-decisions.md)。

| 既有參照 | 觸發條件 | 查核方式 |
|---|---|---|
| Q-018 | Push 上游或 egress 信任邊界變更 | 驗 redirect／DNS 可達性；證實可繞過後再選 allowlist／egress 防護 |
| Q-030／Q-031 | 網域、CORS 或同 site 信任邊界變更 | 核對正式站 allowlist 與 Cookie／WebSocket Origin，確認不可信來源可達性 |
| Q-032／UPLOAD_DIR | 主機重建或 uploads 設定變更 | 比對 API／Nginx／Worker／backup 路徑、UID 與目錄權限 |
| Q-033／Q-034 | 監控或網路暴露變更 | 查告警／log retention 與區網 8080；正式站 Tunnel 與 CF IP 採信已確認 |
| Worker 實機 | 換模型／硬體或要承諾容量 | 沿[引擎計畫](../planning/image-transform-engine.md)記錄 AVX、單張耗時、記憶體與真模型輸出 |
| migration／備份 | 換 DB image、migration 或還原流程 | 沿[備份手冊](backup-and-restore.md)核對 recovery set 與資料相容性；RTO 已決議不設目標 |
