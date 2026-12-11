"""Opt-in real-browser checks: set SHACL2MD_BROWSER to a Chromium executable."""

import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import expect, sync_playwright

from test_generation import build_site

pytestmark = pytest.mark.skipif(
    not os.environ.get("SHACL2MD_BROWSER"),
    reason="Set SHACL2MD_BROWSER to run browser smoke tests",
)


def wait_for_reset(page, transform):
    # svg-pan-zoom updates asynchronously and rounds its SVG matrix.
    values = [
        float(value)
        for value in transform.removeprefix("matrix(").removesuffix(")").split(",")
    ]
    page.wait_for_function(
        """expected => {
      const matrix = document.querySelector('.svg-pan-zoom_viewport').transform.baseVal.consolidate().matrix;
      return ['a', 'b', 'c', 'd', 'e', 'f'].every((key, index) => Math.abs(matrix[key] - expected[index]) < 0.0001);
    }""",
        arg=values,
    )


@pytest.fixture
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.environ["SHACL2MD_BROWSER"], headless=True
        )
        yield browser
        browser.close()


@pytest.fixture
def serve():
    servers = []

    def start(site):
        handler = functools.partial(SimpleHTTPRequestHandler, directory=str(site))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server, thread in servers:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize("renderer", ["mermaid", "plantuml"])
def test_rendering_links_navigation_zoom(
    tmp_path, make_generator, browser, serve, renderer
):
    if renderer == "plantuml" and not os.environ.get("PLANTUML_TEST_COMMAND"):
        pytest.skip("Set PLANTUML_TEST_COMMAND to render PlantUML")
    command = (
        json.loads(os.environ["PLANTUML_TEST_COMMAND"])
        if renderer == "plantuml"
        else ["missing"]
    )
    make_generator(renderer=renderer, command=command, unusual=True)
    site = build_site(tmp_path)
    url = serve(site)
    page = browser.new_page()
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.goto(url + "/reference/1.0/people/en/")
    page.wait_for_selector("#svg-pan-zoom-controls", timeout=60000)
    assert page.locator(".shacl2md-error").count() == 0
    diagrams = page.locator(".shacl2md-diagram")
    assert diagrams.count() >= 2
    assert page.locator(".shacl2md-canvas svg").count() == diagrams.count()
    for index in range(diagrams.count()):
        diagram = diagrams.nth(index)
        assert diagram.locator(".shacl2md-canvas svg").count() == 1
        assert diagram.get_by_role("button", name="Zoom in", exact=True).count() == 1
    assert page.locator(".shacl2md-canvas svg a").count() >= 3
    diagram_text = "\n".join(
        page.locator(".shacl2md-canvas svg").all_text_contents()
    )
    assert diagram_text.count("Same") >= 2
    assert "ex:member" in diagram_text
    if renderer == "mermaid":
        assert "<tag>" in diagram_text
        assert "&#60;literal&#62;" in diagram_text
    assert page.locator(".shacl2md-canvas tag").count() == 0
    diagram = diagrams.first
    viewport = diagram.locator(".svg-pan-zoom_viewport")
    before = viewport.get_attribute("transform")
    diagram.get_by_role("button", name="Zoom in", exact=True).click()
    expect(viewport).not_to_have_attribute("transform", before)
    diagram.get_by_role("button", name="Reset", exact=True).click()
    wait_for_reset(page, before)
    diagram.get_by_role("button", name="Zoom in", exact=True).focus()
    page.keyboard.press("Enter")
    expect(viewport).not_to_have_attribute("transform", before)
    diagram.get_by_role("button", name="Reset", exact=True).focus()
    page.keyboard.press("Space")
    wait_for_reset(page, before)
    before_url = page.url
    bounds = diagram.locator(".shacl2md-canvas svg").bounding_box()
    page.mouse.move(
        bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2
    )
    page.mouse.down()
    page.mouse.move(
        bounds["x"] + bounds["width"] / 2 + 40,
        bounds["y"] + bounds["height"] / 2 + 20,
        steps=5,
    )
    page.mouse.up()
    expect(viewport).not_to_have_attribute("transform", before)
    assert page.url == before_url
    diagram.get_by_role("button", name="Reset", exact=True).click()
    wait_for_reset(page, before)
    assert sum("svg-pan-zoom@3.5.0" in request for request in requests) == 1
    if renderer == "mermaid":
        assert any("mermaid@12.4.1" in request for request in requests)
        assert all(
            page.locator(".shacl2md-source").nth(index).is_hidden()
            for index in range(page.locator(".shacl2md-source").count())
        )
        page.evaluate("""() => {
          window.savedDiagram = document.querySelector('.shacl2md-diagram').cloneNode(true);
          window.savedDiagram.querySelector('.shacl2md-canvas').innerHTML = '';
          const unrelated = document.createElement('pre');
          const code = document.createElement('code');
          code.className = 'language-mermaid'; code.textContent = 'leave me alone';
          unrelated.append(code);
          document.body.append(unrelated);
          document.querySelector('.shacl2md-diagram').replaceWith(window.savedDiagram);
        }""")
        page.wait_for_selector("#svg-pan-zoom-controls")
        page.evaluate("window.shacl2mdDiagrams(); window.shacl2mdDiagrams()")
        assert page.locator(".shacl2md-diagram").first.locator(
            ".shacl2md-canvas svg"
        ).count() == 1
        assert page.locator(".shacl2md-diagram").first.locator(
            "#svg-pan-zoom-controls"
        ).count() == 1
        assert (
            page.locator("pre > code.language-mermaid").last.inner_text()
            == "leave me alone"
        )
    else:
        assert not any("mermaid@" in request for request in requests)
    link = page.locator('.shacl2md-canvas svg a[href*="organizations/"]').first
    link.click()
    page.wait_for_url("**/organizations/en/index.html#*")
    assert page.locator("h1").inner_text() == "organizations"
    page.close()


@pytest.mark.parametrize("failure", ["load", "render", "panzoom"])
def test_mermaid_errors_retain_source(
    tmp_path, make_generator, browser, serve, failure
):
    make_generator()
    site = build_site(tmp_path)
    url = serve(site)
    page = browser.new_page()
    if failure == "load":
        page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort())
    elif failure == "panzoom":
        page.route(
            "https://cdn.jsdelivr.net/npm/svg-pan-zoom@*/**",
            lambda route: route.abort(),
        )
    else:
        page.add_init_script("""document.addEventListener('DOMContentLoaded', () => {
          document.querySelector('code.language-mermaid').textContent = 'classDiagram\\ninvalid ???';
        });""")
    page.goto(url + "/reference/1.0/people/en/")
    page.wait_for_selector(".shacl2md-error", timeout=60000)
    assert page.locator(".shacl2md-source").is_visible()
    assert "classDiagram" in page.locator(".shacl2md-source").inner_text()
    page.close()
