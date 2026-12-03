---
change: add-health-endpoint
stage: planner
revision: 1
status: approved
---

# Planner Contract

静态演示。先建立 `.evo-specs/changes/add-health-endpoint/`，两轮预实验完成后才创建本文件。以下为示例的完整获批计划。

## 当前完整计划

### 目标与现状

部署平台需要判断服务进程是否存活。当前没有专用端点；目标是提供稳定、匿名可读的存活响应。探针范围根据 [两轮预实验](memory/index.md) 收敛，采用 [第二轮样稿](memory/round-2-process-only.md)。

### 边界与约束

仅新增进程存活端点，不检查数据库、缓存或第三方依赖；现有受保护接口的认证行为保持不变。

### Acceptance Criteria

#### AC-01

请求 `GET /health` 返回 HTTP 200 和 JSON `{"status":"ok"}`。

#### AC-02

未认证客户端可以访问 `GET /health`，且现有受保护接口的认证行为不变。

## Human Approval

静态演示：Human 于 2026-08-27 明确批准 revision 1 的范围与全部 AC；不代表任何真实运行项已获批准。
