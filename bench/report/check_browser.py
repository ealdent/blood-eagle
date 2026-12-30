"""Optional offline interaction tests. Requires Playwright and Chromium."""
from base64 import b64decode
from io import BytesIO
from pathlib import Path
import shutil
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RES = ROOT / "bench/results/phoenix-2d9710d"


def downloads(page):
    files = page.locator("a[download]").all()
    assert len(files) == 15
    for link in files:
        name = link.get_attribute("download")
        blob = b64decode(link.get_attribute("href").split(",", 1)[1], validate=True)
        base = RES / "contention" if name.startswith("contention-") else ROOT
        if name.endswith(".zip"):
            with ZipFile(BytesIO(blob)) as archive:
                assert archive.testzip() is None and len(archive.namelist()) > 5
                for entry in archive.namelist():
                    if entry != "START.md":
                        assert archive.read(entry) == (base / entry).read_bytes(), entry
        else:
            assert blob == (RES / name.replace("-", "/", 1)).read_bytes(), name


def charts(page):
    # Change all dependent selects, including the zero-lock and mixed-only cases.
    page.evaluate("""() => {
        const byId = id => document.getElementById(id);
        function select(id, value) {
            const node = byId(id);
            node.value = value;
            node.dispatchEvent(new Event('change'));
        }
        const options = id => Array.from(byId(id).options).filter(o => !o.disabled).map(o => o.value);
        for (const [load, metric, target] of [
            ['web-load','web-metric','web-bars'],
            ['pg-load','pg-metric','matrix'],
            ['policy-load','policy-metric','policies']
        ]) {
            for (const type of options(load)) {
                select(load, type);
                for (const key of options(metric)) {
                    select(metric, key);
                    const mixed = load === 'pg-load' && !byId('pg-group').disabled;
                    for (const group of mixed ? options('pg-group') : ['all']) {
                        if (mixed) select('pg-group', group);
                        const chart = byId(target);
                        const bars = chart.querySelectorAll('.bar i');
                        if (!bars.length || /undefined|NaN|Infinity/.test(chart.innerHTML) ||
                            [...bars].some(b => !b.style.width || parseFloat(b.style.width) > 100.001)) {
                            throw new Error([type, key, group].join(' '));
                        }
                    }
                }
            }
        }
        for (const key of options('wire-case')) {
            select('wire-case', key);
            if (byId('bytes').querySelectorAll('.wire').length !== 2) throw new Error(key);
        }
        for (const key of options('table-list')) {
            select('table-list', key);
            const rows = byId('tables').querySelectorAll('tr');
            if (rows.length < 2 || [...rows].some(r => r.cells.length !== rows[0].cells.length)) {
                throw new Error('Broken table ' + key);
            }
        }
    }""")


def check(browser, width, theme):
    page = browser.new_page(viewport={"width": width, "height": 960}, color_scheme=theme)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: errors.append(r.url[:60]) if r.url.startswith("http") else None)
    page.set_default_timeout(5000)
    page.set_content((HERE / "index.html").read_text())
    assert page.locator("#web-bars .group").count() == 11
    assert page.locator("#matrix .cell").count() == 15
    assert page.locator("#wins .link-line").count() == 18
    assert page.locator("#table-list option").count() == 60
    assert page.locator("#wins .count").all_text_contents() == [
        "Phoenix led 6/6 rounds", "Phoenix led 6/6 rounds", "Phoenix led 4/6 rounds"]
    page.click("#theme")
    assert page.locator("html").get_attribute("data-theme") == ("iron" if theme == "light" else "parchment")
    for n, values in [(1, ["16,129", "9,562"]), (4, ["33,752", "25,048"]),
                      (64, ["77,972", "25,454"]), (16, ["60,193", "29,460"])]:
        page.click(f'#load [data-value="{n}"]')
        assert page.locator("#score .score-row:nth-child(2) b").all_text_contents() == values
    page.click('#lookup-metric [data-value="p99_ms"]')
    assert page.locator("#score .score-row:nth-child(2) b").all_text_contents() == ["1.125", "1.475"]
    page.click('#trace [data-value="2"]')
    page.click('#clock [data-value="all"]')
    assert "1.670" in page.locator("#paced").inner_text()
    if width < 800:
        page.click("#menu")
    page.click('#chapters a[href="#database"]')
    assert 50 < page.locator("#database").bounding_box()["y"] < 120
    page.click("#open-steal")
    assert page.locator("#steal-chart svg g title").count() == 18
    page.click("#close-steal")
    page.click("#open-data")
    downloads(page)
    page.click('#data-type [data-value="tables"]')
    assert page.locator("#tables").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#data").is_visible()
    charts(page)
    for w in (320, 375, 390, 560, 800, 960, 1100, 1360, 1600):
        page.set_viewport_size({"width": w, "height": 930})
        page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), w
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for size, scheme in [(1360, "light"), (390, "dark")]:
            check(browser, size, scheme)
            print(f"Verified {size}px · {scheme} · charts, navigation, 60 tables and 15 downloads")
        browser.close()
