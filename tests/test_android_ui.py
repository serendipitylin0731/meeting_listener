"""Exercise the phone entry against an isolated server with no billable provider calls."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def phone_url(tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        env = {**os.environ, "DATA_DIR": str(tmp_path), "PUBLIC_BASE_URL": origin, "COOKIE_SECURE": "false"}
        with subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--fd", str(listener.fileno()), "--log-level", "error"],
            env=env, pass_fds=(listener.fileno(),),
        ) as server:
            try:
                for _ in range(100):
                    try:
                        with urllib.request.urlopen(origin + "/api/health", timeout=.3):
                            break
                    except OSError:
                        if server.poll() is not None:
                            pytest.fail("Preview backend exited during startup")
                        time.sleep(.05)
                else:
                    pytest.fail("Preview backend did not start")
                yield origin + "/static/mobile/index.html"
            finally:
                server.terminate()
                server.wait(timeout=10)


def test_mobile_navigation_settings_and_meeting(phone_url):
    with playwright.sync_playwright() as engine:
        if not Path(engine.chromium.executable_path).is_file():
            pytest.skip("Install Playwright Chromium to exercise the Android view")
        browser = engine.chromium.launch(channel="chromium")
        page = browser.new_page(viewport={"width": 360, "height": 760}, is_mobile=True, has_touch=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(phone_url)
        page.get_by_role("button", name="注册", exact=True).click()
        page.get_by_label("昵称").fill("移动测试")
        page.get_by_label("邮箱").fill("android@example.test")
        page.get_by_label("密码").fill("android-preview-test")
        page.get_by_role("button", name="创建账号").click()
        expect = playwright.expect
        nav = page.get_by_role("navigation", name="底部导航")
        expect(nav.get_by_role("button")).to_have_count(4)
        expect(nav.get_by_role("button", name="设置")).to_have_attribute("aria-current", "page")
        expect(page.locator(".topbar, .sidebar")).to_have_count(0)
        expect(page.locator("#phoneBalances")).to_contain_text("按量额度包")
        page.get_by_role("button", name="编辑个人资料").click()
        page.get_by_label("昵称").fill("测试昵称")
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page.locator("#mobileProfile")).to_contain_text("测试昵称")
        nav.get_by_role("button", name="录音").click()
        expect(page.get_by_role("button", name="开始实时录入")).to_be_visible()
        expect(page.locator("#homeAudio")).to_have_attribute("multiple", "")
        nav.get_by_role("button", name="会议").click()
        page.get_by_role("button", name="新建会议").click()
        page.get_by_label("名称", exact=True).fill("手机会议")
        page.get_by_role("button", name="创建", exact=True).click()
        expect(page.get_by_role("heading", name="手机会议")).to_be_visible()
        page.locator(".phone-menu summary").click()
        expect(page.get_by_role("button", name="分享码", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth") == 360
        assert not errors
        browser.close()


def test_purchase_buttons_on_phone_and_download_links_on_web(phone_url):
    from urllib.parse import urlsplit
    origin = phone_url.split('/static/')[0]
    with playwright.sync_playwright() as engine:
        if not Path(engine.chromium.executable_path).is_file():
            pytest.skip("Install Playwright Chromium to exercise payments")
        browser = engine.chromium.launch(channel="chromium")
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
        expect = playwright.expect
        page.goto(origin)
        expect(page.get_by_role("link", name="下载安卓版")).to_have_attribute("href", "/download/android")
        expect(page.get_by_role("link", name="iPhone / iPad 网页版")).to_have_attribute("href", "/static/mobile/index.html")
        assert page.request.post(origin + '/api/register', data={
            'email': 'mobile-checkout@example.test', 'password': 'mobile-purchase-test', 'name': '手机测试'
        }).ok
        page.reload()
        expect(page.get_by_role('navigation').get_by_role('link', name='下载安卓版')).to_be_visible()
        actions = []
        page.on("request", lambda r: actions.append(urlsplit(r.url).path) if r.method == "POST" else None)

        def billing(route):
            response = route.fetch()
            value = response.json()
            value.update(payment_enabled=True, orders=[{'id': 'aa'*16, 'status': 'pending', 'plan_name': '额度包', 'amount': 1990}])
            route.fulfill(response=response, json=value)

        page.route('**/api/billing', billing)
        page.goto(phone_url)
        page.get_by_role('navigation').get_by_role('button', name='设置').click()
        for label in ('选择订阅', '购买额度包', '继续支付'):
            if label == '购买额度包':
                page.get_by_role('tab', name='按量额度包').click()
            elif label == '继续支付':
                page.get_by_role('button', name='购买记录').click()
            page.get_by_role('button', name=label).first.click()
            expect(page.get_by_role('status')).to_have_text('请前往网页端进行订阅购买')
            expect(page.get_by_role('heading', name='确认购买')).to_have_count(0)
        assert len(page.context.pages) == 1
        assert not any(p.startswith(('/api/orders', '/api/checkout/')) for p in actions)
        browser.close()
