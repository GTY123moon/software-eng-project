"""1000+ 用户并发压测脚本（可选，不在 Django 常规测试套件内）。

安装：python -m pip install locust
运行示例：
  $env:MEDICAL_PATIENT_PHONE="13990000001"
  $env:MEDICAL_PATIENT_PASSWORD="***"
  $env:CONSULT_ID="123"
  locust -f performance/locustfile.py --headless -u 1000 -r 50 `
    -H https://47.93.133.228.sslip.io --run-time 5m

说明：
- VisitorUser 覆盖身份选择/登录页等未登录入口；
- PatientUser 登录后轮询患者工作台与问诊消息，用来验证“问诊消息响应 <2 秒”；
- 压测前请确认目标环境允许压测，并使用测试账号，不要打生产真实患者数据。
"""
import os

from locust import HttpUser, between, task


class VisitorUser(HttpUser):
    wait_time = between(1, 3)

    @task(3)
    def role_select(self):
        self.client.get('/accounts/role/')

    @task(1)
    def login_page(self):
        self.client.get('/accounts/login/')

    @task(1)
    def register_page(self):
        self.client.get('/accounts/register/')


class PatientUser(HttpUser):
    wait_time = between(1, 2)

    def on_start(self):
        phone = os.environ.get('MEDICAL_PATIENT_PHONE')
        password = os.environ.get('MEDICAL_PATIENT_PASSWORD')
        if not phone or not password:
            raise RuntimeError(
                '请设置 MEDICAL_PATIENT_PHONE / MEDICAL_PATIENT_PASSWORD 环境变量')
        response = self.client.post(
            '/accounts/login/',
            data={'phone': phone, 'password': password},
            allow_redirects=False,
        )
        if response.status_code not in (200, 302):
            raise RuntimeError('患者压测账号登录失败：HTTP %s' % response.status_code)
        self.consult_id = os.environ.get('CONSULT_ID')

    @task(2)
    def dashboard(self):
        self.client.get('/accounts/')

    @task(1)
    def poll_messages(self):
        if self.consult_id:
            self.client.get('/accounts/consult/%s/messages/' % self.consult_id)

    @task(1)
    def todo(self):
        self.client.get('/accounts/todo/')
