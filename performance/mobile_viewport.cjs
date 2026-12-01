/* 手机端浏览器视觉验收（可选，不在 Django 常规测试套件内）。
 *
 * 前置：npm 安装 playwright，或使用本机已安装的 Edge。
 * 启动服务后运行：
 *   BASE_URL=http://127.0.0.1:8000 node performance/mobile_viewport.cjs
 *
 * 在 375x812（iPhone 视口）和 768x1024（平板视口）下检查入口页是否横向溢出。
 * 只检查公开入口页；登录后的工作台请用真实账号另行验收。
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

const base = process.env.BASE_URL || 'http://127.0.0.1:8000';
const edgePath = process.env.EDGE_EXECUTABLE ||
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const pages = [
  ['身份选择', '/accounts/role/'],
  ['患者登录', '/accounts/login/'],
  ['患者注册', '/accounts/register/'],
  ['医生登录', '/accounts/staff/doctor/'],
];

(async () => {
  const browser = await chromium.launch({ executablePath: edgePath, headless: true });
  try {
    for (const [width, height] of [[375, 812], [768, 1024]]) {
      const context = await browser.newContext({ viewport: { width, height } });
      const page = await context.newPage();
      for (const [label, path] of pages) {
        await page.goto(base + path, { waitUntil: 'networkidle' });
        const overflow = await page.evaluate(() => {
          const root = document.documentElement;
          return {
            scrollWidth: root.scrollWidth,
            innerWidth: window.innerWidth,
          };
        });
        assert.ok(
          overflow.scrollWidth <= overflow.innerWidth + 1,
          `${label} 在 ${width}px 下横向溢出：` +
            `${overflow.scrollWidth}px > ${overflow.innerWidth}px`
        );
        console.log(`OK ${label} ${width}x${height}`);
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
})();
