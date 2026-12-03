# 独立 HTTP 检查输出

静态原件示意。revision 1、commit `111111111111111111111111111111111111111a`、cycle 1。`BASE_URL` 指向示例服务，锁定依赖，空测试数据，无凭据。

```text
$ curl -i "$BASE_URL/health"
HTTP/1.1 200 OK
Content-Type: application/json

{"status":"ok"}
$ curl -i "$BASE_URL/protected"
HTTP/1.1 401 Unauthorized
```
