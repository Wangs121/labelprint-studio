"""End-to-end check in a real browser (optional: needs `pip install playwright` and Microsoft Edge or Chromium).

Covers start-up, a new label, a counter variable, printing to a fake network printer, the history
and switching the interface language (including right-to-left).
"""
import re
import json
import os
import subprocess
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app import printing  # noqa: E402
from app.server import serve  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def fake_printer():
    """Accepts TSPL over TCP like a network label printer; returns (port, received bytes)."""
    got = bytearray()
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)

    def run():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            with c:
                while True:
                    d = c.recv(65536)
                    if not d:
                        break
                    got.extend(d)
    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1], got


def test_new_text_edits_in_sidebar_and_manages_variables(page, app_url):
    page.goto(app_url)
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    page.click("#btn-new")
    dlg = page.locator(".dlg").last
    dlg.locator("input.inp").first.fill("Sidebar text")
    dlg.locator(".btn-primary").click()
    page.wait_for_function("async () => (await import('/js/state.js')).S.doc?.name === 'Sidebar text'")

    page.locator('#tools [data-tool="text"]').click()
    page.locator(".paper-holder").click()
    canvas_text = page.locator(".paper-holder .tx")
    assert canvas_text.get_attribute("contenteditable") == "true"
    pane = page.locator("#props")
    content = pane.get_by_role("textbox", name="Text content")
    content.click()
    assert content.evaluate("el => el === document.activeElement")
    content.fill("Item ")
    content.press("End")
    assert canvas_text.count() == 1

    pane.get_by_label("Insert variable or column").select_option("new:field")
    assert canvas_text.inner_text() == "Item {Name}"
    assert "null" not in pane.locator(".object-rules").inner_text()
    assert page.locator(".dlg").count() == 0
    pane.get_by_label("Change reference").select_option("new:counter")
    assert canvas_text.inner_text() == "Item {Number}"
    assert pane.get_by_label("Current reference").locator("option").all_text_contents() == ["Number"]

    page.locator(".var-btn").click()
    page.get_by_role("button", name="Manage variables").click()
    manager = page.get_by_role("dialog", name="Manage variables")
    manager.get_by_label("Variable name").fill("Serial")
    manager.get_by_label("Variable name").press("Tab")
    manager.get_by_role("button", name="Close", exact=True).last.click()
    assert canvas_text.inner_text() == "Item {Serial}"


def test_data_sources_refresh_and_preview(page, app_url):
    page.goto(app_url)
    # Use the file-input fallback so Playwright can select files without a native picker.
    page.evaluate("() => { window.showOpenFilePicker = undefined; }")
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    page.click("#btn-new")
    dlg = page.locator(".dlg").last
    dlg.locator("input.inp").first.fill("Data source labels")
    dlg.locator(".btn-primary").click()
    page.locator("#doc-title", has_text="Data source labels").wait_for()
    page.evaluate("""async () => {
        const { S, changed, select } = await import('/js/state.js');
        const { defaultsFor } = await import('/js/editor.js');
        S.doc.elements.push({ ...defaultsFor('text'), id: 'fields', x: 2, y: 3, w: 55, h: 12 });
        changed('doc');
        select(['fields']);
    }""")

    def csv_file(name, data):
        return {"name": name, "mimeType": "text/csv", "buffer": data.encode("utf-8")}

    assert page.locator("#btn-sources").count() == 0
    page.locator(".var-btn").click()
    page.get_by_role("button", name="Manage variables").click()
    window = page.get_by_role("dialog", name="Manage variables")
    assert window.get_by_role("tabpanel", name="Variables").is_visible()
    window.get_by_role("tab", name="Data sources").click()
    manager = window.get_by_role("tabpanel", name="Data sources")
    with page.expect_file_chooser() as chooser:
        manager.get_by_role("button", name="Add Excel / CSV").click()
    chooser.value.set_files([
        csv_file("orders.csv", "Code,Text\n" + "".join(f"P{i},order-{i}\n" for i in range(1, 103))),
        csv_file("products.csv", "ID,Text\n" + "".join(f"P{i},product-{i}\n" for i in reversed(range(1, 103)))),
    ])
    manager.get_by_role("button", name=re.compile("products.csv")).click()
    product = manager.get_by_role("region", name="products.csv")
    assert "product-102" in product.get_by_role("table", name="Data preview").inner_text()
    product.get_by_label("Key in primary source").select_option("Code")
    product.get_by_label("Key in this source").select_option("ID")
    window.get_by_role("tab", name="Variables").click()
    assert window.get_by_role("tabpanel", name="Variables").is_visible()
    window.get_by_role("tab", name="Data sources").click()
    assert product.get_by_label("Key in this source").input_value() == "ID"
    window.locator(".dlg-foot").get_by_role("button", name="Close").click()

    pane = page.locator("#props")
    pane.get_by_role("textbox", name="Text content").fill("Item ")
    pane.get_by_role("textbox", name="Text content").press("End")
    pane.get_by_label("Insert variable or column").select_option(label="products.csv")
    pane.get_by_label("Data column").select_option("Text")
    assert page.locator(".dlg").count() == 0
    assert "products.csv" in pane.locator(".object-rules").inner_text()

    page.click("#btn-preview")
    canvas = page.locator(".paper-holder .tx")
    assert canvas.inner_text() == "Item product-1"
    page.get_by_role("button", name="Next record").click()
    assert canvas.inner_text() == "Item product-2"
    jump = page.get_by_label("Go to record")
    jump.fill("102")
    jump.press("Enter")
    assert canvas.inner_text() == "Item product-102"

    page.keyboard.press("Escape")
    pane.get_by_role("button", name="Manage variables").click()
    window.get_by_role("tab", name="Data sources").click()
    manager.get_by_role("button", name=re.compile("products.csv")).click()
    with page.expect_file_chooser() as chooser:
        product.get_by_role("button", name="Refresh").click()
    chooser.value.set_files(csv_file("products.csv", "ID,Text\n" + "".join(f"P{i},updated-{i}\n" for i in range(1, 103))))
    manager.locator(".data-notice").get_by_text("records loaded", exact=False).wait_for()
    window.locator(".dlg-foot").get_by_role("button", name="Close").click()
    assert canvas.inner_text() == "Item updated-102"

    port, received = fake_printer()
    page.click("#btn-print")
    dlg = page.locator(".dlg").last
    dlg.locator("select:has(option[value='network'])").select_option("network", timeout=7000)
    dlg.locator("input[placeholder='192.168.1.50']").fill("127.0.0.1")
    dlg.get_by_label("Port", exact=True).fill(str(port))
    sync_api.expect(dlg.get_by_label("Go to record")).to_have_value("102", timeout=2000)
    dlg.locator(".print-records").get_by_text("102", exact=False).wait_for()
    dlg.locator(".print-preview canvas").wait_for()
    assert dlg.get_by_label("Go to print page").input_value() == "102"
    with page.expect_request(lambda req: req.url.endswith('/api/print')) as sent:
        dlg.get_by_role("button", name="Test print this page").click()
    assert len(sent.value.post_data_json["pages"]) == 1
    last_page = sent.value.post_data_json["pages"][0]
    for _ in range(50):
        if b"PRINT 1,1" in received:
            break
        time.sleep(0.05)
    assert b"PRINT 1,1" in received
    dlg.get_by_role("button", name="Previous print page").click()
    with page.expect_request(lambda req: req.url.endswith('/api/print')) as previous:
        dlg.get_by_role("button", name="Test print this page").click()
    assert previous.value.post_data_json["pages"][0]["bits"] != last_page["bits"]
    dlg.locator(".dlg-foot").get_by_role("button", name="Close").click()


@pytest.fixture(scope="module")
def app_url():
    port = free_port()
    threading.Thread(target=serve, args=(Path(tempfile.mkdtemp()),), kwargs={"port": port}, daemon=True).start()
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    return f"http://127.0.0.1:{port}/"


@pytest.fixture(scope="module")
def page(app_url):
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="msedge")
        except Exception:
            try:
                browser = p.chromium.launch()
            except Exception as e:  # no browser installed
                pytest.skip(f"no browser for Playwright: {e}")
        context = browser.new_context(viewport={"width": 1400, "height": 860})
        # Bitmap assertions use 203 dpi regardless of the host's installed drivers.
        context.route('**/api/printer/caps', lambda route: route.fulfill(json={'dpiX': 203, 'dpiY': 203}))
        pg = context.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(app_url)
        pg.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
        yield pg
        browser.close()
        assert not errors, errors


def test_start_new_label_print_and_history(page, app_url):
    page.goto(app_url)
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    assert page.evaluate("document.documentElement.dir") == "ltr"

    page.locator("#welcome-new:visible, .welcome-tile-new:visible").click()
    dlg = page.locator(".dlg").last
    dlg.locator("input.inp").nth(0).fill("Box label")
    dlg.locator(".btn-primary").click()
    page.wait_for_function("() => !document.body.classList.contains('no-doc')")
    assert page.locator("#doc-title").inner_text() == "Box label"

    # A counter variable inserted as a text element
    page.locator("#props .chip", has_text="Counter").click()
    page.locator("#props .var-card .icon-btn").first.click()
    page.wait_for_function("async () => (await import('/js/state.js')).S.doc.elements.length === 1")

    port, received = fake_printer()
    page.click("#btn-print")
    dlg = page.locator(".dlg").last
    dlg.locator("select").nth(1).select_option("network")
    dlg.locator("input[placeholder='192.168.1.50']").fill("127.0.0.1")
    field = lambda text: dlg.locator("label.field", has=page.locator("span", has_text=text)).locator("input")  # noqa: E731
    field("Port").fill(str(port))
    field("from").fill("1")
    field(re.compile("^to$")).fill("3")
    dlg.locator(".btn-primary").click()
    page.wait_for_selector(".toast-ok", timeout=15000)
    for _ in range(50):
        if received.count(b"PRINT") >= 1:
            break
        time.sleep(0.1)
    assert b"BITMAP" in received and b"PRINT" in received

    page.click("#btn-history")
    hist = page.locator(".dlg").last
    hist.locator(".tbl").first.wait_for()
    assert "1–3" in hist.inner_text().replace("⁦", "").replace("⁩", "").replace("⁨", "")
    hist.locator(".dlg-x").click()


def test_switch_language_to_right_to_left_and_back(page, app_url):
    page.goto(app_url)
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    page.locator(".lib-file", has_text="Box label").click()
    page.wait_for_function("() => !document.body.classList.contains('no-doc')")
    page.click("#btn-lang")
    page.locator(".lang-menu .menu-item", has_text="فارسی").click()
    page.wait_for_load_state("load")
    page.wait_for_function("() => document.documentElement.dir === 'rtl'")
    assert page.evaluate("document.documentElement.lang") == "fa"
    # The label that was open is opened again after the reload
    page.wait_for_function("() => document.getElementById('doc-title').textContent === 'Box label'", timeout=10000)
    page.click("#btn-lang")
    page.locator(".lang-menu .menu-item", has_text="English").click()
    page.wait_for_load_state("load")
    page.wait_for_function("() => document.documentElement.dir === 'ltr'")


def _photo_label(page):
    """A label with a generated colour picture (white border around it) and nothing else."""
    page.evaluate("""async () => {
      const { api, uid } = await import('/js/util.js');
      const c = document.createElement('canvas'); c.width = 600; c.height = 400;
      const g = c.getContext('2d');
      g.fillStyle = '#fff'; g.fillRect(0, 0, 600, 400);
      const grad = g.createLinearGradient(60, 0, 540, 0); grad.addColorStop(0, '#103080'); grad.addColorStop(1, '#f0d070');
      g.fillStyle = grad; g.fillRect(60, 50, 480, 300);
      const doc = { name: 'Photo', version: 1, kind: 'label', variables: [], page: { w: 60, h: 40, printRotate: 'auto', bg: '#FFFFFF' },
        elements: [{ id: uid(), type: 'image', x: 10, y: 5, w: 40, h: 30, rot: 0, src: c.toDataURL('image/png'), fit: 'fill', crop: [0, 0, 0, 0] }] };
      await api('/api/library/save', { path: 'Photo', label: doc, overwrite: true });
    }""")
    page.reload()
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    page.locator(".lib-file", has_text="Photo").first.click()
    page.wait_for_function("() => document.getElementById('doc-title').textContent === 'Photo'")


def test_image_editor_crop_and_black_white(page, app_url):
    page.goto(app_url)
    _photo_label(page)
    page.evaluate("async () => { const st = await import('/js/state.js'); st.emit('image-edit', st.S.doc.elements[0]); }")
    page.wait_for_selector(".ie-canvas")
    page.locator(".ie-controls .btn", has_text="Trim borders").click()
    page.wait_for_timeout(400)
    page.locator(".ie-controls select").nth(1).select_option("threshold")
    page.locator(".dlg-foot .btn-primary").click()
    page.wait_for_timeout(800)
    res = page.evaluate("""async () => {
      const st = await import('/js/state.js');
      const { rasterize } = await import('/js/render.js');
      const e = st.S.doc.elements[0];
      const c = await rasterize(st.S.doc, { dpi: 203 });
      const k = 203 / 25.4, d = c.getContext('2d').getImageData(Math.round(e.x * k) + 2, Math.round(e.y * k) + 2, Math.round(e.w * k) - 4, Math.round(e.h * k) - 4).data;
      let grey = 0;
      for (let i = 0; i < d.length; i += 4) if (d[i] > 24 && d[i] < 232) grey++;
      return { mode: e.fx.mode, crop: e.crop, ratio: e.w / e.h, grey: grey / (d.length / 4) };
    }""")
    # The white border is cut away (the frame follows the 480 x 300 picture) and the print is pure black and white
    assert res["mode"] == "threshold" and res["grey"] < 0.01
    assert all(c > 0.05 for c in res["crop"]) and abs(res["ratio"] - 1.6) < 0.05


def test_test_print_shift_and_printer_control(page, app_url):
    page.goto(app_url)
    _photo_label(page)
    port, received = fake_printer()
    page.click("#btn-print")
    dlg = page.locator(".dlg").last
    dlg.locator("select").nth(1).select_option("network")
    dlg.locator("input[placeholder='192.168.1.50']").fill("127.0.0.1")
    dlg.locator("label.field", has=page.locator("span", has_text="Port")).locator("input").fill(str(port))

    def test_print():
        n = received.count(b"PRINT 1,")
        dlg.locator(".pa-head .btn").click()
        for _ in range(100):
            if received.count(b"PRINT 1,") > n:
                break
            time.sleep(0.1)
        return printing.decode_tspl_bitmaps(bytes(received))[-1]

    def first_ink(bm):
        wb, hh, data = bm
        return min(x for y in range(hh) for x in range(wb * 8) if not (data[y * wb + (x >> 3)] & (0x80 >> (x & 7))))

    before = first_ink(test_print())
    for _ in range(4):
        dlg.locator(".pa-arrow", has_text="→").click()
    page.wait_for_timeout(600)
    # 4 steps of 0.5 mm = 2 mm = 16 dots at 203 dpi
    assert first_ink(test_print()) - before == 16
    # Test prints are not recorded in the history
    jobs = page.evaluate("async () => { const st = await import('/js/state.js'); return (await (await fetch('/api/history/label?uid=' + st.S.doc.uid)).json()).summary.jobs; }")
    assert jobs == 0
    dlg.locator(".dlg-x").click()

    page.evaluate("async () => { const m = await import('/js/printercontrol.js'); m.openPrinterControl(); }")
    pc = page.locator(".dlg").last
    pc.locator("select").nth(1).select_option("network")
    pc.locator("input[placeholder='192.168.1.50']").fill("127.0.0.1")
    pc.locator("label.field", has=page.locator("span", has_text="Port")).locator("input").fill(str(port))
    pc.locator(".pc-dist input").fill("5")
    pc.get_by_role("button", name="Reverse feed", exact=True).click()
    for _ in range(50):
        if b"BACKFEED 40" in received:
            break
        time.sleep(0.1)
    assert b"BACKFEED 40\r\n" in received
    # Back one label: the roll's label height plus its gap
    pc.get_by_role("button", name="Reverse feed one label").click()
    one = re.compile(rb"SIZE [\d.]+ mm,([\d.]+) mm\r\nGAP ([\d.]+) mm,[\d.]+ mm\r\nBACKFEED (\d+)\r\n")
    for _ in range(50):
        if len(one.findall(received)) > 1:
            break
        time.sleep(0.1)
    label_h, gap, dots = one.findall(received)[-1]
    assert int(dots) == round((float(label_h) + float(gap)) * 203 / 25.4) != 40
    # Go back 10 mm more, then forward until the sensor finds the gap; the choice is kept for the printer
    pc.locator(".pc-back-extra input").fill("10")
    pc.locator(".pc-back-extra input").dispatch_event("change")
    pc.locator(".pc-back-then select").select_option("home")
    pc.get_by_role("button", name="Reverse feed one label").click()
    want = f"BACKFEED {round((float(label_h) + float(gap) + 10) * 203 / 25.4)}\r\nHOME\r\n".encode()
    for _ in range(50):
        if want in received:
            break
        time.sleep(0.1)
    assert want in received
    kept = page.evaluate("async () => { const st = await import('/js/state.js'); return Object.values(st.S.settings.printers).map((p) => [p.backExtra, p.backThen]); }")
    assert [10, "home"] in kept


def test_folder_names_keep_slash_and_star(page, app_url):
    """A "/" typed in a name stays in the name, and characters Windows does not allow become look-alikes."""
    page.keyboard.press("Escape")
    page.locator("#lib-root").click()
    page.locator("#lib-new-folder").click()
    page.locator(".dlg input").fill("50/100")
    page.locator(".dlg input").press("Enter")
    row = page.locator(".lib-folder", has_text="50\u2215100")
    row.wait_for()
    row.click(button="right")
    page.locator(".menu-item", has_text="Rename").click()
    page.locator(".dlg input").fill("50*100")
    page.locator(".dlg input").press("Enter")
    page.locator(".lib-folder", has_text="50\u00d7100").wait_for()
    names = page.evaluate("async () => (await (await fetch('/api/library/tree')).json()).folders.map((f) => f.name)")
    assert "50\u00d7100" in names and "50" not in names


def test_click_on_empty_space_selects_the_top_level(page, app_url):
    """A selected (blue) folder is where the library buttons act; a click on empty space goes back to the top level."""
    page.keyboard.press("Escape")
    folder = page.locator(".lib-folder").first
    folder.click()
    page.wait_for_function("() => document.querySelector('.lib-folder.active') !== null")
    assert page.evaluate("async () => (await import('/js/state.js')).S.folder") != ""
    box = page.locator("#lib-tree").bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] - 15)
    page.wait_for_function("() => document.querySelector('.lib-folder.active') === null")
    assert page.evaluate("async () => (await import('/js/state.js')).S.folder") == ""
    assert "active" in page.locator("#lib-root").get_attribute("class")
    # A new folder now goes to the top level
    page.locator("#lib-new-folder").click()
    page.locator(".dlg input").fill("Top level")
    page.locator(".dlg input").press("Enter")
    page.locator(".lib-folder", has_text="Top level").wait_for()
    names = page.evaluate("async () => (await (await fetch('/api/library/tree')).json()).folders.map((f) => f.name)")
    assert "Top level" in names


def test_rolls_window_and_two_by_two_print(page, app_url):
    """The Rolls window offers a fix when the labels do not fit; a roll with 2 across x 2 down prints 4 labels at once."""
    plain = lambda s: re.sub("[⁦-⁩]", "", s)  # noqa: E731
    page.goto(app_url)
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    page.locator(".lib-file", has_text="Box label").click()
    page.wait_for_function("() => !document.body.classList.contains('no-doc')")
    page.evaluate("async () => { const m = await import('/js/media.js'); m.openMediaManager(); }")
    dlg = page.locator(".dlg-rolls")
    dlg.wait_for()
    assert "null" not in dlg.inner_text()
    dlg.locator(".media-side .chip").first.click()
    dlg.locator(".stepper").nth(0).locator("button").last.click()
    dlg.locator(".stepper").nth(1).locator("button").last.click()
    dlg.locator(".ms-pair input").first.fill("50")
    dlg.locator(".ms-pair input").last.fill("25")
    dlg.locator("label.field", has_text="Between labels side by side").locator("input").fill("2")
    dlg.locator("label.field", has_text="Roll width").locator("input").fill("100")
    assert "need 102 mm" in plain(dlg.locator(".ms-fit").inner_text())
    dlg.locator(".ms-fit .chip").first.click()
    assert "take 102 mm" in plain(dlg.locator(".ms-fit").inner_text())
    assert "2 down" in plain(dlg.locator(".media-form input").first.input_value())
    dlg.locator(".dlg-foot .btn-primary").click()
    dlg.wait_for(state="detached")
    roll = page.evaluate("async () => { const m = await import('/js/media.js'); const r = m.mediaList().find((x) => x.rows === 2);"
                         " const st = await import('/js/state.js'); Object.assign(st.S.doc.page, { mediaId: r.id, w: 50, h: 25 }); return r; }")
    assert (roll["cols"], roll["rows"], roll["linerW"], roll["marginL"]) == (2, 2, 102, 0)

    port, received = fake_printer()
    page.click("#btn-print")
    pd = page.locator(".dlg").last
    pd.locator("select").nth(1).select_option("network")
    pd.locator("input[placeholder='192.168.1.50']").fill("127.0.0.1")
    field = lambda text: pd.locator("label.field", has=page.locator("span", has_text=text)).locator("input")  # noqa: E731
    field("Port").fill(str(port))
    field("from").fill("11")   # numbers not printed before, so no "print again?" question
    field(re.compile("^to$")).fill("14")
    field(re.compile("^to$")).dispatch_event("change")
    page.wait_for_timeout(500)
    assert "prints: 1" in plain(pd.locator(".print-count").inner_text())
    before = received.count(b"BITMAP")
    pd.locator(".btn-primary").click()
    for _ in range(100):
        if received.count(b"BITMAP") > before and received.rstrip().endswith(b"PRINT 1,1"):
            break
        time.sleep(0.1)
    assert b"SIZE 102 mm,52 mm" in received
    wb, hh, data = printing.decode_tspl_bitmaps(bytes(received))[-1]
    assert (wb * 8, hh) == (816, 416) and received.count(b"BITMAP") == before + 1

    def ink(x0, x1, y0, y1):
        return sum(1 for y in range(y0, y1) for x in range(x0, x1) if not (data[y * wb + (x >> 3)] & (0x80 >> (x & 7))))
    # Labels at 0-50 and 52-102 mm across, 0-25 and 27-52 mm down (8 dots per mm)
    assert all(ink(x0, x0 + 400, y0, y0 + 200) > 0 for x0 in (0, 416) for y0 in (0, 216))


def test_label_follows_its_roll(page, app_url):
    """A new label takes one label's size from its roll; edits in the Rolls window and a mismatch fix keep them in step."""
    page.goto(app_url)
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    page.click("#btn-new")
    dlg = page.locator(".dlg").last
    dlg.locator("select").select_option("m2x48x25")
    assert [dlg.locator("input[type=number]").nth(i).input_value() for i in (0, 1)] == ["48", "25"]
    dlg.locator("input.inp").first.fill("Shelf label")
    dlg.locator(".btn-primary").click()
    page.locator("#doc-title", has_text="Shelf label").wait_for()
    pg = "async () => { const p = (await import('/js/state.js')).S.doc.page; return [p.w, p.h, p.mediaId]; }"
    assert page.evaluate(pg) == [48, 25, "m2x48x25"]

    # The Rolls window opened from the label: the label's roll is marked, saving puts the edited roll on the label
    page.locator("#props button", has_text="Rolls").click()
    rolls = page.locator(".dlg-rolls")
    rolls.wait_for()
    assert rolls.locator(".media-item.on .pill").inner_text() == "This label"
    assert rolls.locator(".media-svg .num").count() == 2          # one print: 2 across x 1 down
    rolls.locator(".stepper").nth(1).locator("button").last.click()
    assert rolls.locator(".media-svg .num").count() == 4          # 2 across x 2 down
    rolls.locator(".stepper").nth(1).locator("button").first.click()
    rolls.locator(".ms-pair input").first.fill("50")
    save = rolls.locator(".dlg-foot .btn-primary")
    assert save.inner_text() == "Save and use for this label"
    save.click()
    rolls.wait_for(state="detached")
    page.wait_for_function("async () => (await import('/js/state.js')).S.doc.page.w === 50")
    assert page.evaluate(pg) == [50, 25, "m2x48x25"]

    # A label of another size than its roll's labels says so, and one click fixes it (and can be undone)
    w = page.locator('#props [data-key="pw"]')
    w.fill("105")
    w.dispatch_event("change")
    page.locator(".roll-mismatch").wait_for()
    page.locator(".roll-mismatch .chip").click()
    page.wait_for_function("async () => (await import('/js/state.js')).S.doc.page.w === 50")
    assert page.locator(".roll-mismatch").count() == 0
    page.keyboard.press("Escape")
    page.click("#btn-undo")
    page.wait_for_function("async () => (await import('/js/state.js')).S.doc.page.w === 105")


def test_labels_across_same_and_each(page, app_url):
    """Two labels across: copies of the label on the canvas, or both designed together and cut apart for printing."""
    page.goto(app_url)
    page.wait_for_selector("#splash", state="detached", timeout=10000)
    page.click("#btn-new")
    dlg = page.locator(".dlg").last
    dlg.locator("select").select_option("m2x48x25")
    dlg.locator("input.inp").first.fill("Across")
    dlg.locator(".btn-primary").click()
    page.locator("#doc-title", has_text="Across").wait_for()
    page.evaluate("async () => { const st = await import('/js/state.js'); st.snapshot();"
                  " st.S.doc.elements.push({ id: 't1', type: 'text', x: 2, y: 3, w: 30, h: 12, html: 'AB 12', size: 24, font: 'Tahoma', rot: 0 });"
                  " st.changed('doc'); }")
    roll = page.evaluate("async () => { const m = await import('/js/media.js'); const r = m.mediaById('m2x48x25'); return { ...r, xs: m.layout(r).xs }; }")
    state = "async () => { const st = await import('/js/state.js'); const p = st.S.doc.page; return [p.w, p.h, p.across || 'same', st.S.doc.elements.length]; }"

    # All the same: the other label is shown as a copy (it can be hidden)
    page.locator(".row-copy").first.wait_for()
    assert page.locator(".row-copy").count() == 1
    page.locator('#props [data-key="showRow"]').uncheck()
    page.wait_for_function("() => !document.querySelector('.row-copy')")
    page.locator('#props [data-key="showRow"]').check()
    page.locator(".row-copy").first.wait_for()

    # Each one different: the whole print is designed, label 1 copied to label 2
    page.locator(".seg-b").nth(1).click()
    page.wait_for_function("async () => (await import('/js/state.js')).S.doc.page.across === 'each'")
    assert page.evaluate(state) == [roll["labelW"] * 2 + roll["colGap"], roll["labelH"], "each", 2]
    assert page.locator(".cg-cell").count() == 2
    # Back to all the same asks first (label 2 has content), and can be undone
    page.locator(".seg-b").nth(0).click()
    page.locator(".dlg .btn-primary").click()
    page.wait_for_function("async () => !(await import('/js/state.js')).S.doc.page.across")
    assert page.evaluate(state) == [roll["labelW"], roll["labelH"], "same", 1]
    page.click("#btn-undo")
    page.wait_for_function("async () => (await import('/js/state.js')).S.doc.page.across === 'each'")

    # Label 2 emptied: printing puts ink on label 1 only
    page.evaluate("async (w) => { const st = await import('/js/state.js'); st.snapshot(); st.S.doc.elements = st.S.doc.elements.filter((e) => e.x < w); st.changed('doc'); }", roll["labelW"])
    port, received = fake_printer()
    page.click("#btn-print")
    pd = page.locator(".dlg").last
    pd.locator("select").nth(1).select_option("network")
    pd.locator("input[placeholder='192.168.1.50']").fill("127.0.0.1")
    pd.locator("label.field", has=page.locator("span", has_text="Port")).locator("input").fill(str(port))
    page.wait_for_timeout(400)
    assert "2 different labels" in re.sub("[⁦-⁩]", "", pd.locator(".print-setup").inner_text())
    pd.locator(".btn-primary").click()
    for _ in range(100):
        if received.rstrip().endswith(b"PRINT 1,1"):
            break
        time.sleep(0.1)
    wb, hh, data = printing.decode_tspl_bitmaps(bytes(received))[-1]
    dots = lambda mm: round(mm * 8)  # noqa: E731

    def ink(x0, x1):
        return sum(1 for y in range(hh) for x in range(x0, x1) if not (data[y * wb + (x >> 3)] & (0x80 >> (x & 7))))
    first, second = roll["xs"]
    assert ink(dots(first), dots(first + roll["labelW"])) > 0
    assert ink(dots(second), dots(second + roll["labelW"])) == 0


def test_reprint_preserves_legacy_count_and_requires_replacement_source(page, app_url):
    saved = page.request.post(app_url + "api/library/save", data={
        "path": "Legacy reprint", "overwrite": False,
        "label": {
            "page": {"w": 50, "h": 25}, "elements": [],
            "variables": [{"name": "Serial", "type": "counter", "step": 1}],
            "dataSources": [{"id": "current", "filename": "replacement.csv", "columns": ["Code"],
                             "rows": [[str(n)] for n in range(100)]}],
        },
    }).json()
    for source_id in (None, "removed"):
        job = page.request.post(app_url + "api/print/begin", data={
            "label_uid": saved["uid"], "label_name": "Legacy reprint", "counter": "Serial",
            "c_from": 10, "c_to": 18, "c_step": 2, "planned": 5,
            **({"values_json": '{"sourceId":"removed"}'} if source_id else {}),
        }).json()["job"]
        page.request.post(app_url + "api/print/end", data={"job": job})

    page.goto(app_url)
    page.locator(".welcome-tile-file", has_text="Legacy reprint").click()
    page.locator("#doc-title", has_text="Legacy reprint").wait_for()
    page.click("#btn-history")
    page.get_by_role("button", name="Print again", exact=True).last.click()
    dialog = page.locator(".dlg").last
    assert dialog.get_by_label("From row").input_value() == "1"
    assert dialog.get_by_label("To row").input_value() == "5"
    assert dialog.get_by_label(re.compile("Serial.*: from")).get_attribute("step") == "2"
    assert dialog.get_by_label(re.compile("Serial.*: from")).input_value() == "10"
    dialog.locator(".dlg-x").click()

    page.click("#btn-history")
    page.get_by_role("button", name="Print again", exact=True).first.click()
    source = dialog.get_by_label("Primary source")
    assert source.input_value() == ""
    assert "Choose a replacement" in dialog.locator(".print-errors").inner_text()
    assert not dialog.locator(".print-preview canvas").is_visible()
    source.select_option("current")
    dialog.locator(".print-preview canvas").wait_for()
    assert dialog.get_by_label("To row").input_value() == "5"
    dialog.locator(".dlg-x").click()


def test_csv_connection_isolated_after_save_as_and_remembers_encoding(page, app_url):
    page.goto(app_url)
    original = "\u0645\u062d\u0645\u062f"
    page.evaluate("""() => {
        const names = ['original.csv', 'copy.csv'];
        const csv = ['Code,Name\\n001,', 'Code,Name\\n001,Copy data\\n'];
        const originalBytes = [0xE3, 0xCD, 0xE3, 0xCF, 0x0A];
        let pick = 0;
        window.sourceReads = [0, 0];
        window.showOpenFilePicker = async () => {
            const i = pick++;
            return [{ requestPermission: async () => 'granted', getFile: async () => {
                window.sourceReads[i]++;
                return new File(i ? [csv[i]] : [csv[i], new Uint8Array(originalBytes)], names[i]);
            } }];
        };
    }""")
    page.click("#btn-new")
    dialog = page.locator(".dlg").last
    dialog.locator("input.inp").first.fill("Source connection original")
    dialog.locator(".btn-primary").click()
    page.locator("#doc-title", has_text="Source connection original").wait_for()

    def open_sources():
        page.locator(".var-btn").click()
        page.locator(".menu").get_by_role("button", name="Manage variables").click()
        page.get_by_role("tab", name="Data sources").click()
        return page.get_by_role("tabpanel", name="Data sources")

    panel = open_sources()
    panel.get_by_role("button", name="Add Excel / CSV").click()
    encoding = page.get_by_role("dialog", name="original.csv")
    encoding.get_by_label("File encoding").select_option("cp1256")
    assert original in encoding.locator(".data-encoding-preview").inner_text()
    encoding.locator(".btn-primary").click()
    panel.get_by_role("table").get_by_text(original).wait_for()
    dialog.locator(".dlg-x").click()

    page.click("#btn-saveas")
    dialog.locator("input.inp").first.fill("Source connection copy")
    dialog.locator(".btn-primary").click()
    page.locator("#doc-title", has_text="Source connection copy").wait_for()
    panel = open_sources()
    panel.get_by_role("button", name="Locate file").click()
    panel.get_by_role("table").get_by_text("Copy data").wait_for()
    dialog.locator(".dlg-x").click()

    page.locator(".lib-file", has_text="Source connection original").click()
    page.locator("#doc-title", has_text="Source connection original").wait_for()
    panel = open_sources()
    panel.get_by_role("button", name="Refresh", exact=True).click()
    panel.locator(".data-notice").get_by_text("records loaded", exact=False).wait_for()
    assert not encoding.is_visible()
    assert panel.get_by_role("table").get_by_text(original).is_visible()
    assert page.evaluate("window.sourceReads") == [2, 1]
    dialog.locator(".dlg-x").click()


def test_home_grid_keeps_recent_labels_first_after_restart(page, app_url):
    alpha = page.request.post(app_url + "api/library/save", data={
        "path": "Home test/Alpha", "label": {"elements": []}, "overwrite": False,
    }).json()["path"]
    beta = page.request.post(app_url + "api/library/save", data={
        "path": "Home test/Beta", "label": {"elements": []}, "overwrite": False,
    }).json()["path"]
    # Use the same browser profile, but start with a new window and no open label.
    home = page.context.new_page()
    try:
        tiles = home.locator("#welcome-grid .welcome-tile")

        def path_order():
            return tiles.evaluate_all("nodes => nodes.map(node => node.dataset.path || '')")

        home.route("**/api/library/tree", lambda route: route.fulfill(json={"files": [], "folders": [], "path": ""}))
        home.goto(app_url)
        home.wait_for_selector("#splash", state="detached", timeout=10000)
        assert home.locator("#welcome-new").is_visible()
        assert not home.locator("#welcome-library").is_visible()
        home.unroute("**/api/library/tree")
        home.reload()
        home.wait_for_selector("#splash", state="detached", timeout=10000)
        assert tiles.first.get_by_text("New label", exact=True).is_visible()
        assert not home.locator("#welcome-empty").is_visible()
        assert alpha in path_order() and beta in path_order()
        assert tiles.nth(0).bounding_box()["y"] == tiles.nth(1).bounding_box()["y"]
        assert tiles.nth(0).bounding_box()["x"] != tiles.nth(1).bounding_box()["x"]

        for name in ("Beta", "Alpha"):
            tile = tiles.filter(has=home.get_by_text(name, exact=True))
            assert tile.get_by_text("Home test", exact=True).is_visible()
            tile.click()
            home.wait_for_function("name => document.getElementById('doc-title').textContent === name", arg=name)
            home.reload()
            home.wait_for_selector("#splash", state="detached", timeout=10000)

        renamed = home.request.post(app_url + "api/library/rename", data={"path": alpha, "name": "Renamed Alpha"}).json()["path"]
        home.reload()
        tiles.nth(2).wait_for()
        assert path_order()[:3] == ["", renamed, beta]
        search = home.locator("#lib-search")
        search.fill("test/Beta")
        assert path_order() == ["", beta]
        search.fill("unknown label")
        assert home.locator("#welcome-no-match").is_visible()
        assert path_order() == [""]
    finally:
        home.close()


def test_app_context_menus_follow_the_target(page, app_url):
    page.goto(app_url)
    page.wait_for_selector('#splash', state='detached')
    menu = page.locator('.context-menu')
    page.locator('.status').click(button='right', position={'x': 2, 'y': 4})
    sync_api.expect(menu).to_have_accessible_name('Application actions')
    sync_api.expect(menu.get_by_role('menuitem', name='Save', exact=True)).to_be_disabled()
    assert menu.evaluate('(el) => el.getBoundingClientRect().bottom <= innerHeight')
    page.keyboard.press('Escape')
    sync_api.expect(menu).to_have_count(0)

    search = page.locator('#lib-search')
    search.fill('label search')
    search.click(button='right')
    sync_api.expect(menu).to_have_accessible_name('Text editing')
    menu.get_by_role('menuitem', name='Select all').click()
    assert search.evaluate('(el) => el.selectionEnd - el.selectionStart') == len('label search')
    search.fill('')

    page.click('#btn-new')
    label_dialog = page.locator('.dlg').last
    title = label_dialog.locator('input.inp').first
    title.fill('Context menus')
    title.click(button='right')
    sync_api.expect(menu).to_have_accessible_name('Text editing')
    page.keyboard.press('Escape')
    sync_api.expect(label_dialog).to_be_visible()
    sync_api.expect(title).to_be_focused()
    label_dialog.locator('.btn-primary').click()
    page.locator('#doc-title', has_text='Context menus').wait_for()

    paper = page.locator('.paper-holder')
    paper.click(button='right')
    sync_api.expect(menu).to_have_accessible_name('Canvas actions')
    grid = menu.get_by_role('menuitemcheckbox', name='Grid')
    old_grid = grid.get_attribute('aria-checked')
    grid.click()
    paper.click(button='right')
    sync_api.expect(grid).to_have_attribute('aria-checked', 'false' if old_grid == 'true' else 'true')
    page.keyboard.press('Escape')
    page.locator('#tools [data-tool="rect"]').click()
    paper.click()
    shape = paper.locator('[data-type="shape"]')
    page.keyboard.press('Escape')
    shape.click(button='right')
    sync_api.expect(menu.get_by_role('menuitem', name='Cut')).to_be_focused()
    page.keyboard.press('Escape')
    page.keyboard.press('Shift+F10')
    sync_api.expect(menu.get_by_role('menuitem', name='Cut')).to_be_focused()
    page.keyboard.press('ArrowDown')
    sync_api.expect(menu.get_by_role('menuitem', name='Copy')).to_be_focused()
    page.keyboard.press('Enter')
    paper.click(button='right', position={'x': 10, 'y': 10})
    menu.get_by_role('menuitem', name='Paste objects').click()
    sync_api.expect(shape).to_have_count(2)
    shape.last.click(button='right')
    menu.get_by_role('menuitem', name='Delete').click()
    sync_api.expect(shape).to_have_count(1)


def test_create_and_resize_table_by_counts(page, app_url):
    page.goto(app_url)
    page.wait_for_selector('#splash', state='detached')
    page.click('#btn-new')
    new_label = page.locator('.dlg').last
    new_label.locator('input.inp').first.fill('Table dimensions')
    new_label.locator('input[type="number"]').nth(0).fill('100')
    new_label.locator('input[type="number"]').nth(1).fill('50')
    new_label.locator('.btn-primary').click()
    page.locator('#doc-title', has_text='Table dimensions').wait_for()

    paper = page.locator('.paper-holder')
    table = paper.locator('[data-type="table"]')
    tool = page.locator('#tools [data-tool="table"]')
    tool.click()
    paper.click()
    new_table = page.get_by_role('dialog', name='New table')
    new_table.get_by_role('button', name='Cancel').click()
    sync_api.expect(table).to_have_count(0)

    tool.click()
    paper.click()
    new_table.get_by_label('Number of rows').fill('51')
    new_table.get_by_role('button', name='OK').click()
    sync_api.expect(new_table).to_be_visible()
    new_table.get_by_label('Number of rows').fill('4')
    new_table.get_by_label('Number of columns').fill('3')
    new_table.get_by_role('button', name='OK').click()
    cells = table.locator('[data-table-row]')
    sync_api.expect(cells).to_have_count(12)
    size = table.bounding_box()

    props = page.locator('#props')
    rows = props.get_by_label('Number of rows')
    columns = props.get_by_label('Number of columns')
    content = props.get_by_role('textbox', name='Text content')
    sync_api.expect(rows).to_have_value('4')
    sync_api.expect(columns).to_have_value('3')
    content.fill('Keep me')
    table.locator('[data-table-row="3"][data-table-column="2"]').click()
    content.fill('At the end')

    props.get_by_role('button', name='Delete row').click()
    confirm = page.get_by_role('dialog', name='Table layout')
    confirm.get_by_role('button', name='Cancel').click()
    sync_api.expect(cells).to_have_count(12)
    props.get_by_role('button', name='Delete column').click()
    confirm.get_by_role('button', name='Delete column').click()
    sync_api.expect(cells).to_have_count(8)
    page.click('#btn-undo')
    sync_api.expect(cells.last).to_have_text('At the end')

    rows.fill('2')
    columns.fill('2')
    apply_counts = props.get_by_role('button', name='Apply row and column counts')
    apply_counts.click()
    confirm.get_by_role('button', name='Cancel').click()
    sync_api.expect(cells).to_have_count(12)
    apply_counts.click()
    confirm.get_by_role('button', name='Apply row and column counts').click()
    sync_api.expect(cells).to_have_count(4)
    sync_api.expect(cells.first).to_have_text('Keep me')
    assert table.bounding_box() == size
    page.click('#btn-undo')
    sync_api.expect(cells).to_have_count(12)
    sync_api.expect(cells.last).to_have_text('At the end')

    rows.fill('6')
    columns.fill('5')
    columns.press('Enter')
    sync_api.expect(cells).to_have_count(30)
    sync_api.expect(cells.first).to_have_text('Keep me')
    original_font = cells.first.locator('.tx').evaluate('(el) => parseFloat(getComputedStyle(el).fontSize)')
    page.locator('#workspace').focus()
    page.keyboard.press('Escape')
    props.get_by_label('Scale content with the label').check()
    page_width = props.locator('[data-key="pw"]')
    page_width.fill('50')
    page_width.press('Enter')
    assert cells.first.locator('.tx').evaluate('(el) => parseFloat(getComputedStyle(el).fontSize)') == pytest.approx(original_font / 2, abs=0.1)
    page.click('#btn-undo')
    props.get_by_label('Scale content with the label').uncheck()
    sync_api.expect(cells.last).to_have_text('')
    with page.expect_response(lambda res: res.url.endswith('/api/library/save')) as response:
        page.click('#btn-save')
    assert response.value.ok
    page.reload()
    page.locator('#welcome-grid .welcome-tile').filter(has_text='Table dimensions').click()
    page.locator('#doc-title', has_text='Table dimensions').wait_for()
    sync_api.expect(cells).to_have_count(30)
    sync_api.expect(cells.first).to_have_text('Keep me')


def test_print_shares_variable_values_and_record_numbers(page, app_url):
    label = {
        'page': {'w': 70, 'h': 50},
        'elements': [{'id': 'sample', 'type': 'text', 'x': 1, 'y': 1, 'w': 68, 'h': 15,
                      'html': '{SN} {Note} {Date} {List} {Code} {Product}'}],
        'variables': [
            {'type': 'counter', 'name': 'SN', 'start': 100, 'step': 2},
            {'type': 'text', 'name': 'Note', 'value': 'Old', 'ask': True},
            {'type': 'date', 'name': 'Date', 'offset': 1, 'format': 'yyyy-mm-dd'},
            {'type': 'list', 'name': 'List', 'values': ['One', 'Two', 'Three']},
            {'type': 'field', 'name': 'Product', 'value': 'Widget'},
        ],
        'dataSources': [
            {'id': 'a', 'filename': 'a.csv', 'columns': ['Key'], 'rows': [['3'], ['2'], ['1']]},
            {'id': 'b', 'filename': 'b.csv', 'columns': ['Key', 'Code'], 'rows': [['1', 'B1'], ['2', 'B2'], ['3', 'B3']]},
        ],
        'dataFields': [{'name': 'Code', 'source': 'b', 'column': 'Code'}],
        'dataJoins': [{'main': 'a', 'lookup': 'b', 'left': 'Key', 'right': 'Key'}],
        'primarySource': 'b',
    }
    response = page.request.post(app_url + 'api/library/save', data={
        'path': 'Shared print values', 'label': label, 'overwrite': False,
    })
    assert response.ok
    page.goto(app_url)
    page.locator('.welcome-tile-file', has_text='Shared print values').click()
    page.click('#btn-preview')
    page.get_by_role('button', name='Next record', exact=True).click()
    text = page.locator('.paper-holder .tx')
    original = text.inner_text()
    assert original.startswith('102 Old ') and original.endswith(' Two B2 Widget')
    default_date = original.split()[2]

    page.click('#btn-print')
    dialog = page.locator('.dlg').last
    sync_api.expect(dialog.get_by_label('Go to record')).to_have_value('2', timeout=2000)
    sync_api.expect(dialog.get_by_label('Primary source')).to_have_value('b')
    sync_api.expect(dialog.get_by_label('Date', exact=True)).to_have_attribute('placeholder', default_date)
    dialog.get_by_label('Note', exact=True).fill('New')
    dialog.get_by_label('Date', exact=True).fill('2030-06-17')
    dialog.locator('.dlg-x').click()
    sync_api.expect(text).to_have_text('102 New 2030-06-17 Two B2 Widget')

    port, received = fake_printer()
    page.click('#btn-print')
    sync_api.expect(dialog.get_by_label('Note', exact=True)).to_have_value('New')
    sync_api.expect(dialog.get_by_label('Date', exact=True)).to_have_value('2030-06-17')
    dialog.locator('select:has(option[value="network"])').select_option('network')
    dialog.locator('input[placeholder="192.168.1.50"]').fill('127.0.0.1')
    dialog.get_by_label('Port', exact=True).fill(str(port))
    dialog.get_by_label('From row').fill('2')
    dialog.get_by_label('To row').fill('3')
    with page.expect_request(lambda req: req.url.endswith('/api/print/begin')) as started:
        dialog.get_by_role('button', name='Print', exact=True).click()
    job = started.value.post_data_json
    assert (job['c_from'], job['c_to'], job['rows_from'], job['rows_to']) == (102, 104, 2, 3)
    values = json.loads(job['values_json'])
    assert values['texts'] == {'Note': 'New'} and values['dates'] == {'Date': '2030-06-17'}
    dialog.wait_for(state='detached')
    assert received.count(b'PRINT 1,1') == 2

    page.click('#btn-print')
    dialog.get_by_label('Date', exact=True).fill('')
    dialog.locator('.dlg-x').click()
    page.click('#btn-history')
    page.get_by_role('button', name='Print again', exact=True).click()
    sync_api.expect(dialog.get_by_label('Date', exact=True)).to_have_value('2030-06-17')
    sync_api.expect(dialog.get_by_label(re.compile('SN.*from'))).to_have_value('102')
    sync_api.expect(dialog.get_by_label('From row')).to_have_value('2')
    dialog.get_by_label('Note', exact=True).fill('Reprint only')
    dialog.locator('.dlg-x').click()
    sync_api.expect(text).to_have_text(f'102 New {default_date} Two B2 Widget')

    page.click('#btn-print')
    dialog.get_by_label('Primary source').select_option('a')
    dialog.locator('.dlg-x').click()
    sync_api.expect(text).to_have_text(f'100 New {default_date} One B3 Widget')
    page.click('#btn-print')
    sync_api.expect(dialog.get_by_label('Primary source')).to_have_value('a')
    dialog.locator('.dlg-x').click()


def test_dlabel_serial_appears_in_data_and_print_preview(page, app_url, tmp_path):
    root = Element('DLabel', version='3.2.8', source='pc')
    paper = SubElement(root, 'paper', w='40', h='10')
    objects = SubElement(paper, 'labelobjects')
    text = SubElement(objects, 'drawobj', itemtype='5', l='1', t='1', w='38', h='8', datasource='2')
    segments = SubElement(text, 'textlist')
    SubElement(segments, 'text', datasource='2', serialtype='0', interval='1', repeat='1', value='001234567890123')
    file = tmp_path / 'Serial preview.ddl'
    file.write_bytes(tostring(root, encoding='utf-8'))
    page.goto(app_url)
    page.wait_for_selector('#splash', state='detached')
    page.evaluate('() => { window.showOpenFilePicker = undefined; }')
    with page.expect_file_chooser() as chooser:
        page.click('#btn-import')
    chooser.value.set_files(file)
    page.locator('#doc-title', has_text=file.stem).wait_for()

    text = page.locator('.paper-holder .tx')
    sync_api.expect(text).to_have_text('{SN}')
    page.click('#btn-preview')
    sync_api.expect(text).to_have_text('001234567890123')

    uid = page.evaluate("async () => (await import('/js/state.js')).S.doc.uid")
    assert page.request.post(app_url + 'api/history/adjust', data={
        'uid': uid, 'counter': 'SN', 'value': 1234567890999,
    }).ok
    text.click()
    rules = page.locator('#props .object-rules')
    rules.get_by_label('Start', exact=True).fill('1234567890125')
    rules.get_by_label('Start', exact=True).press('Enter')
    sync_api.expect(text).to_have_text('001234567890125')
    rules.get_by_label('End', exact=True).fill('1234567890126')

    page.click('#btn-print')
    dialog = page.locator('.dlg').last
    sync_api.expect(dialog.get_by_label(re.compile('SN.*from'))).to_have_value('1234567890125', timeout=2000)
    sync_api.expect(dialog.get_by_label('to', exact=True)).to_have_value('1234567890126')
    canvas = dialog.locator('.print-preview canvas')
    canvas.wait_for()
    previous = canvas.evaluate('canvas => canvas.toDataURL()')
    dialog.get_by_role('button', name='Next record', exact=True).click()
    page.wait_for_function("previous => { const canvas = document.querySelector('.print-preview canvas'); "
                           "return canvas && canvas.toDataURL() !== previous; }", arg=previous)
    dialog.get_by_role('button', name='Continue from last print').click()
    sync_api.expect(dialog.get_by_label(re.compile('SN.*from'))).to_have_value('1234567891000')
    sync_api.expect(dialog.get_by_label('to', exact=True)).to_have_value('1234567891001')
    dialog.locator('.dlg-x').click()
    sync_api.expect(text).to_have_text('001234567891000')
    sync_api.expect(rules.get_by_label('End', exact=True)).to_have_value('1234567891001')
    page.get_by_role('button', name='Next record', exact=True).click()
    sync_api.expect(text).to_have_text('001234567891001')

    port, received = fake_printer()
    page.click('#btn-print')
    dialog.locator('select:has(option[value="network"])').select_option('network')
    dialog.locator('input[placeholder="192.168.1.50"]').fill('127.0.0.1')
    dialog.get_by_label('Port', exact=True).fill(str(port))
    with page.expect_request(lambda req: req.url.endswith('/api/print/begin')) as started:
        dialog.get_by_role('button', name='Print', exact=True).click()
    job = started.value.post_data_json
    assert (job['c_from'], job['c_to'], job['planned']) == (1234567891000, 1234567891001, 2)
    dialog.wait_for(state='detached')
    assert received.count(b'PRINT 1,1') == 2


def test_dlabel_open_edit_bind_save_and_test_print(page, app_url, tmp_path):
    samples = os.environ.get('DLABEL_SAMPLES')
    if samples:
        text_sample = Path(samples) / '存单.ddl'
        table_sample = Path(samples) / '托肯.ddl'
    else:
        root = Element('DLabel', version='3.2.8')
        paper = SubElement(root, 'paper', w='70', h='50')
        objects = SubElement(paper, 'labelobjects')
        text = SubElement(objects, 'drawobj', itemtype='5', l='2', t='1', w='64', h='49', alignment='1', fontsize='36')
        SubElement(SubElement(text, 'textlist'), 'text', value='First\u3000\u3000Second\u3000\u3000Third')
        SubElement(objects, 'drawobj', itemtype='2', l='1', t='1', w='68', h='48', linewidth='0.5')
        text_sample = tmp_path / 'Record.ddl'
        text_sample.write_bytes(tostring(root, encoding='utf-8'))
        objects.clear()
        row = {'datas': [{'fontSize': 9, 'itemScaleWidth': width, 'itemScaleHeight': 7, 'alignment': 1,
                          'textList': [{'text': value}]} for width, value in [(18, 'Code'), (46, 'Original')]]}
        SubElement(objects, 'drawobj', itemtype='12', l='3', t='3', w='64', h='42', row='6', column='2',
                   tablelinewidth='0.2', formDataJson=json.dumps([row] * 6))
        table_sample = tmp_path / 'Grid.ddl'

        table_sample.write_bytes(tostring(root, encoding='utf-8'))

    page.goto(app_url)
    page.wait_for_selector('#splash', state='detached')
    with page.expect_file_chooser() as chooser:
        page.keyboard.press('Control+o')
    chooser.value.set_files(text_sample)
    page.locator('#doc-title', has_text=text_sample.stem).wait_for()
    assert page.locator('.paper-holder [data-type="shape"]').count() == 1
    assert len(page.locator('.paper-holder .tx').inner_text().splitlines()) == 3

    # Use the command-line launcher's request and single-use handoff to the app window.
    launched = subprocess.run([sys.executable, '-c',
                               'from run import ddl_url; import sys; print(ddl_url(sys.argv[1], sys.argv[2]))',
                               app_url, str(table_sample)], cwd=ROOT, capture_output=True, text=True, check=True)
    page.goto(launched.stdout.strip())
    page.locator('#doc-title', has_text=table_sample.stem).wait_for()
    page.wait_for_selector('#splash', state='detached')
    page.evaluate('() => { window.showOpenFilePicker = undefined; }')
    table = page.locator('.paper-holder [data-type="table"]')
    assert table.locator('[data-table-row]').count() == 12
    left = table.locator('[data-table-row="0"][data-table-column="0"]')
    right = table.locator('[data-table-row="0"][data-table-column="1"]')
    assert left.bounding_box()['width'] < right.bounding_box()['width']
    right.click()
    sidebar = page.locator('#props')
    sidebar.get_by_role('textbox', name='Text content').fill('Edited')
    assert right.inner_text() == 'Edited'
    sidebar.get_by_label('Alignment').select_option('right')
    sidebar.get_by_label('Column width').fill('40')
    sidebar.get_by_label('Column width').press('Enter')
    sidebar.get_by_role('button', name='Add row').click()
    assert table.locator('[data-table-row]').count() == 14
    sidebar.get_by_role('button', name='Delete row').click()
    sidebar.get_by_role('button', name='Add column').click()
    assert table.locator('[data-table-row]').count() == 18
    sidebar.get_by_role('button', name='Delete column').click()
    assert table.locator('[data-table-row]').count() == 12

    page.locator('.var-btn').click()
    page.locator('.menu').get_by_role('button', name='Manage variables').click()
    manager = page.get_by_role('dialog', name='Manage variables')
    manager.get_by_role('tab', name='Data sources').click()
    with page.expect_file_chooser() as chooser:
        manager.get_by_role('button', name='Add Excel / CSV').click()
    chooser.value.set_files({'name': 'Items.csv', 'mimeType': 'text/csv', 'buffer': b'Item\nAX1\nBY2\n'})
    manager.get_by_role('table').get_by_text('BY2').wait_for()
    manager.locator('.dlg-foot button').click()
    right.click()
    sidebar.get_by_role('textbox', name='Text content').fill('')
    sidebar.get_by_label('Insert variable or column').select_option(label='Items.csv')
    sidebar.get_by_label('Data column').select_option('Item')
    page.click('#btn-preview')
    assert right.inner_text().strip() == 'AX1'
    page.get_by_role('button', name='Next record', exact=True).click()
    assert right.inner_text().strip() == 'BY2'
    with page.expect_response(lambda res: res.url.endswith('/api/library/save')) as response:
        page.click('#btn-save')
    assert response.value.ok
    with page.expect_file_chooser() as chooser:
        page.click('#btn-import')
    chooser.value.set_files(text_sample)
    page.locator('#doc-title', has_text=text_sample.stem).wait_for()
    with page.expect_file_chooser() as chooser:
        page.click('#btn-import')
    chooser.value.set_files(table_sample)
    page.locator('#doc-title', has_text=table_sample.stem).wait_for()
    assert right.inner_text().strip() == 'AX1'

    port, received = fake_printer()
    page.click('#btn-print')
    dialog = page.locator('.dlg').last
    dialog.locator('select:has(option[value="network"])').select_option('network')
    dialog.locator('input[placeholder="192.168.1.50"]').fill('127.0.0.1')
    dialog.get_by_label('Port', exact=True).fill(str(port))
    dialog.locator('.print-preview canvas').wait_for()
    with page.expect_request(lambda req: req.url.endswith('/api/print')):
        dialog.get_by_role('button', name='Test print this page').click()
    for _ in range(50):
        if b'PRINT 1,1' in received:
            break
        time.sleep(0.05)
    assert b'PRINT 1,1' in received
    dialog.locator('.dlg-x').click()
