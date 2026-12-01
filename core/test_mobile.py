"""手机端适配测试：viewport、窄屏断点与共享布局规则。

这些用例检查模板和 CSS 的可验证约定，真实 375px/768px 浏览器视觉验收
由 performance/mobile_viewport.cjs 可选执行。
"""
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

MOBILE_META = 'name="viewport" content="width=device-width, initial-scale=1.0"'


class MobileAdaptationTests(TestCase):
    def _read(self, *parts):
        return Path(settings.BASE_DIR, *parts).read_text(encoding='utf-8')

    def test_shared_base_has_mobile_viewport(self):
        base = self._read('templates', 'base.html')
        self.assertIn(MOBILE_META, base)

    def test_entry_pages_render_mobile_viewport(self):
        urls = [
            reverse('accounts:role_select'),
            reverse('accounts:login'),
            reverse('accounts:register'),
            reverse('accounts:staff_login', kwargs={'role': 'doctor'}),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, MOBILE_META, html=False)

    def test_mobile_breakpoints_are_declared(self):
        expected = {
            'accounts.css': ['@media (max-width: 768px)', 'grid-template-columns: 1fr'],
            'his-layout.css': ['@media (max-width: 768px)', '@media (max-width: 480px)'],
            'doctor.css': ['@media (max-width: 768px)'],
            'chat_image_preview.css': ['@media (max-width: 640px)'],
        }
        for name, needles in expected.items():
            css = self._read('static', 'css', name)
            for needle in needles:
                with self.subTest(css=name, needle=needle):
                    self.assertIn(needle, css)

    def test_narrow_screen_navigation_and_role_select_rules(self):
        role_css = self._read('static', 'css', 'accounts.css')
        layout_css = self._read('static', 'css', 'his-layout.css')
        role_html = self._read('templates', 'accounts', 'role_select.html')
        self.assertIn('.login-wrap.split', role_css)
        self.assertIn('flex-direction: column', role_css)
        self.assertIn('.his-rail', layout_css)
        self.assertIn('width: 56px', layout_css)
        self.assertIn('class="login-wrap split"', role_html)
