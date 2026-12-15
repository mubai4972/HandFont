"""在浏览器离线模式下检查由 rebuild.py 生成的演示页面。"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from fontTools.ttLib import TTFont
from PIL import Image
from playwright.sync_api import sync_playwright


def check(path, channel):
    errors, requests = [], []
    with TemporaryDirectory() as temp, sync_playwright() as engine:
        browser = engine.chromium.launch(channel=channel, headless=True)
        page = browser.new_page(offline=True, accept_downloads=True, viewport={"width": 1440, "height": 960})
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url) if r.url.startswith(("https:", "http:")) else None)
        page.goto(path.resolve().as_uri())
        try:
            page.wait_for_selector('html[data-ready="1"]')
            page.click('[data-tab="report"]')
            assert '合成演示' in page.inner_text('#training')
            page.click('#reportlib')
            assert page.locator('#matrix .tile').count() > 0
            page.click('#allSamples')
            assert page.locator('#allpieces .piece').count() > 0
            page.keyboard.press('Escape')
            page.click('[data-tab="edit"]')
            page.select_option('#demo', 'series')
            page.click('[data-paper="photo"]')
            page.click('#samplepaper')
            page.click('#export')
            with page.expect_download() as dl:
                page.click('[data-kind="paper"]')
            png = Path(temp) / 'sample.png'
            dl.value.save_as(png)
            with Image.open(png) as paper:
                assert paper.height > paper.width > 1000
                assert paper.convert('L').getextrema()[0] < 100
            with page.expect_download() as dl:
                page.click('#font')
            otf = Path(temp) / 'sample.otf'
            dl.value.save_as(otf)
            with TTFont(otf) as font:
                assert 'MATH' in font and ord('一') in font.getBestCmap()
            assert not errors and not requests, (errors, requests)
            print('离线试写、字库、合成纸张、PNG 和 OTF 导出通过。')
        except Exception:
            print('页面错误', errors, '网络请求', requests, '载入状态', page.text_content('#loading'))
            raise
        finally:
            browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', nargs='?', type=Path, default=Path('dist/HandFont.html'))
    parser.add_argument('--channel', choices=['chrome', 'msedge'])
    args = parser.parse_args()
    check(args.path, args.channel)
