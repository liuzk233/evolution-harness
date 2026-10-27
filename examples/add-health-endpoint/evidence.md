# 静态原始证据示意

以下全部为虚构记录，用于演示可定位引用和跨阶段复用，不是本仓库运行过的业务测试。真实执行须保存自己的原始输出；地址取目标环境变量，不在通用协议固定端口。

共同对象：revision 1、commit `111111111111111111111111111111111111111a`、cycle 1。环境：示例服务测试环境、锁定依赖、空测试数据，无凭据。各记录之间实现、依赖、配置和数据条件未改变。

## G1

Generator，2026-08-27，目标服务仓库中执行：

```text
$ npm test
health response: PASS (200, {"status":"ok"})
anonymous health request: PASS
protected request without credentials: PASS (401)
42 tests passed, 0 failed
```

## E1

Evaluator，2026-08-27，独立 HTTP 检查（BASE_URL 指向示例服务）：

```text
$ curl -i "$BASE_URL/health"
HTTP/1.1 200 OK
Content-Type: application/json

{"status":"ok"}
$ curl -i "$BASE_URL/protected"
HTTP/1.1 401 Unauthorized
```

检查挂载路由与认证测试，既有认证规则未变。这里匿名访问及受保护拒绝是独立复现的关键风险。

## A1

Agent，2026-08-28，真实部署工作流补充观察示意：

```text
探针路径设为 /health -> 进程运行时探针成功
停止示例进程 -> 探针失败
恢复示例进程 -> 探针重新成功
```

人工最终反馈及日期见 [Acceptance](acceptance.md#反馈依据)。
