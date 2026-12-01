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


def test_downloads_from_login_and_public_deep_link(phone_url):
    origin = phone_url.split('/static/')[0]
    with playwright.sync_playwright() as engine:
        if not Path(engine.chromium.executable_path).is_file():
            pytest.skip("Install Playwright Chromium to exercise downloads")
        browser = engine.chromium.launch(channel="chromium")
        page = browser.new_page(viewport={"width": 360, "height": 760}, color_scheme="dark")
        expect = playwright.expect
        page.goto(origin)
        entry = page.get_by_role("link", name="下载客户端", exact=True)
        expect(entry).to_have_attribute("href", "/downloads")
        document_start = page.evaluate("performance.timeOrigin")
        entry.click()
        expect(page.get_by_role("heading", name="下载客户端")).to_be_visible()
        expect(page.get_by_role("heading", name="下载客户端")).to_be_focused()
        assert page.evaluate("performance.timeOrigin") == document_start
        assert len(page.context.pages) == 1
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        for platform in ("Windows", "macOS", "Linux", "Android"):
            link = page.get_by_role("link", name=f"下载 {platform} 安装包")
            expect(link).to_be_visible()
            expect(link).to_have_attribute("href", f"/download/{platform.lower()}")
        assert page.evaluate("document.documentElement.scrollWidth") == 360
        page.go_back()
        expect(page.locator("#authForm")).to_be_visible()
        page.goto(origin + "/downloads")
        expect(page.get_by_role("link", name="下载 Windows 安装包")).to_be_visible()
        browser.close()


def register_download_test_user(page, origin):
    assert page.request.post(origin + '/api/register', data={
        'email': 'client-downloads@example.test', 'password': 'download-test', 'name': '下载测试'
    }).ok


@pytest.mark.parametrize("open_catalog", ["套餐与额度", "返回"])
def test_direct_download_visit_preserves_first_plan_welcome(phone_url, open_catalog):
    origin = phone_url.split('/static/')[0]
    with playwright.sync_playwright() as engine:
        if not Path(engine.chromium.executable_path).is_file():
            pytest.skip("Install Playwright Chromium to exercise downloads")
        browser = engine.chromium.launch(channel="chromium")
        page = browser.new_page()
        register_download_test_user(page, origin)
        page.goto(origin + '/downloads', wait_until='networkidle')
        playwright.expect(page.get_by_role('heading', name='下载客户端')).to_be_visible()
        playwright.expect(page.get_by_role('heading', name='当前剩余额度')).to_be_hidden()
        assert page.request.get(origin + '/api/me').json()['show_plans'] is True
        with page.expect_response(lambda r: r.url == origin + '/api/me/billing-welcome'
                                  and r.request.method == 'POST') as welcome:
            page.get_by_role('button', name=open_catalog, exact=True).click()
        assert welcome.value.ok
        playwright.expect(page.get_by_role('heading', name='当前剩余额度')).to_be_visible()
        assert page.request.get(origin + '/api/me').json()['show_plans'] is False
        browser.close()


def create_download_test_meeting(page, origin):
    register_download_test_user(page, origin)
    r = page.request.post(origin + '/api/meetings', data={'title': '下载入口测试会'})
    assert r.ok
    return r.json()['id']


def test_downloads_sidebar_and_recording_context(phone_url):
    origin = phone_url.split('/static/')[0]
    with playwright.sync_playwright() as engine:
        if not Path(engine.chromium.executable_path).is_file():
            pytest.skip("Install Playwright Chromium to exercise downloads")
        browser = engine.chromium.launch(channel="chromium")
        page = browser.new_page(viewport={"width": 1280, "height": 850}, color_scheme="dark")
        expect = playwright.expect
        meeting = create_download_test_meeting(page, origin)
        recording = page.request.post(f'{origin}/api/meetings/{meeting}/recordings/live').json()['id']
        title = '下载导航测试录音'
        assert page.request.put(f'{origin}/api/recordings/{recording}', data={'title': title, 'tags': []}).ok
        recording_url = f'{origin}/?meeting={meeting}&recording={recording}'
        page.goto(recording_url)
        expect(page.get_by_role("heading", name=title)).to_be_visible()
        summary = page.get_by_role("tab", name="纪要", exact=True)
        summary.click()

        nav = page.get_by_role("navigation", name="主导航")
        entry = page.get_by_role("link", name="下载客户端", exact=True)
        expect(entry).to_be_visible()
        expect(nav.get_by_role("link", name="下载客户端")).to_have_count(0)
        last_item = nav.get_by_role("button").last.bounding_box()
        download = entry.bounding_box()
        quota = page.locator("#sidebarQuota").bounding_box()
        assert last_item["y"] + last_item["height"] <= download["y"]
        assert 0 <= quota["y"] - (download["y"] + download["height"]) <= 32
        assert 0 <= page.viewport_size["height"] - (quota["y"] + quota["height"]) <= 64

        page.get_by_role("button", name="收起侧栏").click()
        expect(entry.locator("span")).to_be_hidden()
        expect(entry.locator("svg")).to_be_visible()
        document_start = page.evaluate("performance.timeOrigin")
        entry.click()
        expect(page.locator("main.main").get_by_role("heading", name="下载客户端")).to_be_visible()
        expect(nav.get_by_role("button", name="会议记录")).to_be_visible()
        expect(page.get_by_role("button", name="我的账号")).to_be_visible()
        expect(page.get_by_role("button", name="展开侧栏")).to_be_visible()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        assert page.evaluate("performance.timeOrigin") == document_start
        assert len(page.context.pages) == 1
        page.go_back()
        expect(page.get_by_role("heading", name=title)).to_be_visible()
        expect(summary).to_have_attribute("aria-selected", "true")
        expect(page).to_have_url(recording_url)

        page.goto(origin + "/downloads")
        expect(page.locator("main.main").get_by_role("link", name="下载 Windows 安装包")).to_be_visible()
        nav.get_by_role("button", name="会议记录").click()
        expect(page.get_by_role("heading", name="会议记录")).to_be_visible()

        browser.close()


def test_live_audio_continues_while_browsing_downloads(phone_url):
    origin = phone_url.split('/static/')[0]
    with playwright.sync_playwright() as engine:
        if not Path(engine.chromium.executable_path).is_file():
            pytest.skip("Install Playwright Chromium to exercise live capture")
        browser = engine.chromium.launch(channel="chromium", args=["--use-fake-device-for-media-stream"])
        page = browser.new_page(permissions=["microphone"])
        received_audio = []

        def receive_capture(socket):
            def on_message(message):
                if message == "stop":
                    socket.close()
                elif isinstance(message, bytes) and not received_audio:
                    received_audio.append(len(message))
            socket.on_message(on_message)

        page.route_web_socket("**/api/recordings/*/live", receive_capture)
        meeting = create_download_test_meeting(page, origin)
        page.goto(f"{origin}/?meeting={meeting}")
        page.get_by_role("tab", name="录音列表").click()
        page.evaluate("""() => {
            const capture = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
            navigator.mediaDevices.getUserMedia = options => new Promise((resolve, reject) => {
                window.grantTestMicrophone = () => capture(options).then(resolve, reject);
            });
        }""")
        page.get_by_role("button", name="实时录入", exact=True).click()
        page.wait_for_function("typeof window.grantTestMicrophone === 'function'")
        page.get_by_role("link", name="下载客户端", exact=True).click()
        heading = page.get_by_role("heading", name="下载客户端")
        playwright.expect(heading).to_be_visible()
        page.evaluate("window.grantTestMicrophone()")
        deadline = time.monotonic() + 6
        while not received_audio and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert received_audio and received_audio[0] > 0
        playwright.expect(heading).to_be_visible()
        assert len(page.context.pages) == 1
        page.go_back()
        page.get_by_role("button", name="结束录入", exact=True).click()
        playwright.expect(page.get_by_role("button", name="实时录入", exact=True)).to_be_visible()
        browser.close()


def test_purchase_buttons_on_phone(phone_url):
    from urllib.parse import urlsplit
    origin = phone_url.split('/static/')[0]
    with playwright.sync_playwright() as engine:
        if not Path(engine.chromium.executable_path).is_file():
            pytest.skip("Install Playwright Chromium to exercise payments")
        browser = engine.chromium.launch(channel="chromium")
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
        expect = playwright.expect
        assert page.request.post(origin + '/api/register', data={
            'email': 'mobile-checkout@example.test', 'password': 'mobile-purchase-test', 'name': '手机测试'
        }).ok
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
