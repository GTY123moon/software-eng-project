# 非功能测试

本目录补充两类不进入 Django 常规测试套件的验证：

| 文件 | 用途 | 是否进入 `manage.py test` |
| --- | --- | --- |
| `locustfile.py` | 1000+ 用户并发压测，验证问诊消息响应 <2 秒 | 否 |
| `mobile_viewport.cjs` | 375px/768px 手机与平板视口横向溢出检查 | 否 |

常规自动化基线在 `core/test_performance.py` 与 `core/test_mobile.py` 中，随全量测试一起运行。

## 并发压测

```powershell
python -m pip install locust
$env:MEDICAL_PATIENT_PHONE="13990000001"
$env:MEDICAL_PATIENT_PASSWORD="<测试账号口令>"
$env:CONSULT_ID="<一个已存在的问诊 ID>"
locust -f performance/locustfile.py --headless -u 1000 -r 50 `
  -H https://47.93.133.228.sslip.io --run-time 5m
```

`PatientUser` 会登录后轮询 `/accounts/`、`/accounts/consult/<id>/messages/`、`/accounts/todo/`；`VisitorUser` 覆盖身份选择、登录、注册页。压测结束在 Locust 报告中查看 P50/P95 与失败率，再判断是否满足“1000+ 在线、消息响应 <2 秒”。

## 手机端视口验收

```powershell
npm install playwright
$env:BASE_URL="http://127.0.0.1:8000"
node performance/mobile_viewport.cjs
```

脚本会分别以 375×812 和 768×1024 打开公开入口页，断言 `documentElement.scrollWidth` 不超过视口宽度；若失败会打印具体页面与像素差。
