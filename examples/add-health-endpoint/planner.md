---
change: add-health-endpoint
stage: planner
revision: 1
status: approved
---

# Planner Contract

## Human Intent

让部署平台能够判断服务进程是否存活，而不依赖业务接口。

## Current Behavior

服务没有专用健康检查端点。

## Target Behavior

匿名请求健康检查端点时，服务返回稳定、可机器读取的成功响应。

## Scope

- 包含：新增只表达进程存活状态的 HTTP 端点。
- 不包含：数据库、缓存或第三方依赖的深度健康检查。

## Constraints

- 健康检查不得要求身份认证。

## Acceptance Criteria

### AC-01

请求 `GET /health` 返回 HTTP 200 和 JSON `{"status":"ok"}`。

### AC-02

未认证客户端可以访问 `GET /health`，且现有受保护接口的认证行为不变。

## Human Approval

- Decision: APPROVED
- Evidence: Human 于 2026-08-27 确认上述范围与 AC。
