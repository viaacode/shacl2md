import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from lxml import html
from rdflib import Graph
from typer.testing import CliRunner

from shacl2md import ShaclMarkdownGenerator, ShaclSnippetGenerator
from shacl2md.cli import app
from shacl2md.cli import root as cli_root
from shacl2md.generator import identifier
from conftest import EXAMPLES


def build_site(root, directory_urls=True):
    config = (
        (EXAMPLES / "mkdocs.yml")
        .read_text()
        .replace(
            "use_directory_urls: true",
            f"use_directory_urls: {str(directory_urls).lower()}",
        )
    )
    (root / "mkdocs.yml").write_text(config)
    (root / "docs/index.md").write_text("# Home\n")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "mkdocs",
            "build",
            "--strict",
            "-f",
            str(root / "mkdocs.yml"),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return root / "site"


@pytest.mark.parametrize("directory_urls", [True, False])
@pytest.mark.parametrize("version", [True, False])
def test_mermaid_mkdocs_links_and_assets(
    tmp_path, make_generator, directory_urls, version, monkeypatch
):
    """Test that Mermaid output, MkDocs assets, and generated links work together."""

    monkeypatch.setenv("PATH", "/nonexistent")
    generator = make_generator(version=version, command=["missing-plantuml"])
    people_dir = (
        tmp_path / "docs/reference" / ("1.0/people/en" if version else "people/en")
    )
    source = (people_dir / "index.md").read_text()
    assert source.startswith("# People")
    assert "A person described by the shared vocabulary." in source
    assert "0..2" in source
    assert "None" not in source
    assert "layout:" not in source and "nav_order:" not in source
    assert "```mermaid\nclassDiagram\n" in source
    assert '<pre class="shacl2md-source">' not in source
    fenced_source = source.split("```mermaid\n", 1)[1].split("\n```", 1)[0]
    assert fenced_source == (people_dir / "people-diagram.mmd").read_text().rstrip("\n")
    assert len(list(people_dir.glob("people-group-*.mmd"))) == 1
    assert source.count("```mermaid\n") == 2
    assert not list(tmp_path.rglob("*.puml")) and not list(tmp_path.rglob("*.svg"))
    assert "--|>" in (people_dir / "people-diagram.mmd").read_text()
    assert (
        (tmp_path / "docs/reference/organizations/en/index.md")
        .read_text()
        .startswith("# organizations")
    )

    # Build the generated Markdown before checking links in the final HTML.
    site = build_site(tmp_path, directory_urls)
    page_path = (
        site
        / "reference"
        / ("1.0/people/en/index.html" if version else "people/en/index.html")
    )
    page = html.fromstring(page_path.read_text())
    for language in ("en", "nl"):
        localized_page = html.fromstring(
            page_path.parent.with_name(language).joinpath("index.html").read_text()
        )
        (namespace_table,) = localized_page.xpath(
            '//table[thead/tr/th[1][text()="Prefix"]]'
        )
        assert namespace_table.xpath(".//th/text()") == ["Prefix", "URI"]
        assert namespace_table.xpath('.//tr[td[1][text()="ex"]]/td[2]/a/@href') == [
            "https://example.org/"
        ]
    assert (
        page.xpath('//pre/code[@class="language-mermaid"]')[0].text.rstrip("\n")
        == fenced_source
    )
    hrefs = page.xpath("//a/@href")
    assert any(
        href.endswith(
            "/organizations/en/#" + identifier("https://example.org/Organization")
        )
        or href.endswith(
            "/organizations/en/index.html#"
            + identifier("https://example.org/Organization")
        )
        for href in hrefs
    )

    # Every relative link must resolve, including its optional fragment target.
    for link in hrefs:
        if link.startswith(("http:", "https:", "mailto:", "#")):
            continue
        target, _, fragment = link.partition("#")
        target_path = (page_path.parent / target).resolve()
        if target_path.is_dir():
            target_path /= "index.html"
        assert target_path.exists(), link
        if fragment and target_path.suffix == ".html":
            assert html.fromstring(target_path.read_text()).xpath(
                "//*[@id=$id]", id=fragment
            ), link
    for metadata in page.xpath('//script[@class="shacl2md-links"]/text()'):
        for link in json.loads(metadata).values():
            target, _, fragment = link.partition("#")
            destination = page_path.parent / target
            assert destination.exists()
            assert html.fromstring(destination.read_text()).xpath(
                "//*[@id=$id]", id=fragment
            )
    assert (site / "reference/assets/shacl2md/diagrams.js").exists()
    assert len(generator.pages) == 4


def test_rendered_mermaid_writes_inline_svg_and_source(tmp_path, monkeypatch):
    person_id = identifier("https://example.org/Person")

    def render(command, **kwargs):
        assert command == [
            "fake-mmdc",
            "-i",
            "-",
            "-o",
            "-",
            "--outputFormat",
            "svg",
            "--quiet",
        ]
        assert b"classDiagram" in kwargs["input"]
        return SimpleNamespace(
            stdout=(
                '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
                f'<g class="node default" id="classId-{person_id}-0"/>'
                "</svg>"
            ).encode(),
            stderr=b"",
        )

    monkeypatch.setattr("shacl2md.generator.subprocess.run", render)
    generator = ShaclMarkdownGenerator(
        ["en"],
        str(tmp_path),
        diagram_renderer="rendered-mermaid",
        mermaid_command=["fake-mmdc"],
    )
    generator.generate(people=str(EXAMPLES / "models/people.ttl"))

    page = tmp_path / "people/en/index.md"
    source = page.read_text()
    svg = page.with_name("people-diagram.svg").read_text()
    assert '<div class="shacl2md-diagram" data-renderer="rendered-mermaid"' in source
    assert "```mermaid" not in source
    assert '[rendered-mermaid source](people-diagram.mmd) · [SVG](people-diagram.svg)' in source
    assert '<div class="shacl2md-canvas"><svg' in source
    assert f'href="index.html#{person_id}"' in svg
    assert 'width="100"' not in svg and 'height="50"' not in svg
    assert page.with_name("people-diagram.mmd").exists()


def test_labels_ids_escaping_and_multiple_files(tmp_path, make_generator):
    generator = make_generator(unusual=True)
    page = tmp_path / "docs/reference/1.0/people/en/index.md"
    source = page.with_name("people-diagram.mmd").read_text()
    assert "#34;" in source and "#10;" in source and "#37;" in source
    assert "%%{init:" not in source
    en = [
        line.split('["')[0].strip()
        for line in source.splitlines()
        if line.strip().startswith("class ")
    ]
    nl = [
        line.split('["')[0].strip()
        for line in page.parent.parent.joinpath("nl/people-diagram.mmd")
        .read_text()
        .splitlines()
        if line.strip().startswith("class ")
    ]
    assert set(en) == set(nl) and len(en) == len(set(en))
    extra = Graph().parse(
        data="""@prefix ex: <https://example.org/> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        ex:ExtraShape a sh:NodeShape; sh:targetClass ex:Extra .""",
        format="turtle",
    )
    generator.generate(people=[str(EXAMPLES / "models/people.ttl"), extra])
    assert "Extra" in page.read_text()


def test_metadata_without_title_and_version_fallback(tmp_path):
    graph = Graph().parse(
        data="""@prefix ex: <https://example.org/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix pav: <http://purl.org/pav/> .
        ex:ontology a owl:Ontology; pav:version "2" .""",
        format="turtle",
    )
    generator = ShaclMarkdownGenerator(
        ["en"], str(tmp_path), version_directory=True, diagram_renderer="mermaid"
    )
    generator.generate(untitled=graph)
    assert (tmp_path / "2/untitled/en/index.md").read_text().startswith("# untitled")


def test_enrichment_metadata_does_not_replace_graph_metadata(tmp_path):
    ontology = Graph().parse(
        data="""@prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix dct: <http://purl.org/dc/terms/> .
        @prefix pav: <http://purl.org/pav/> .
        <https://example.org/vocabulary> a owl:Ontology;
            dct:title "Vocabulary"@en; pav:version "wrong" .""",
        format="turtle",
    )
    generator = ShaclMarkdownGenerator(
        ["en"],
        str(tmp_path),
        version_directory=True,
        ontology_graphs=[ontology],
        diagram_renderer="mermaid",
    )
    generator.generate(organizations=str(EXAMPLES / "models/organizations.ttl"))
    assert (
        (tmp_path / "organizations/en/index.md")
        .read_text()
        .startswith("# organizations")
    )


def test_invalid_options_and_paths(tmp_path):
    for options in (
        {"diagram_renderer": "bad"},
        {"plantuml_command": "java -jar x"},
        {"plantuml_command": []},
        {"languages": []},
    ):
        with pytest.raises(ValueError):
            ShaclMarkdownGenerator(**({"languages": ["en"]} | options))
    generator = ShaclMarkdownGenerator(
        ["en"], str(tmp_path), diagram_renderer="mermaid"
    )
    with pytest.raises(ValueError):
        generator.generate(**{"../escape": Graph()})


def test_plantuml_failures(tmp_path):
    generator = ShaclMarkdownGenerator(
        ["en"], str(tmp_path), plantuml_command=["/missing/plantuml"]
    )
    with pytest.raises(RuntimeError, match="PlantUML rendering failed"):
        generator.generate(people=str(EXAMPLES / "models/people.ttl"))
    generator.plantuml_command = [
        sys.executable,
        "-c",
        "import sys; sys.stderr.write('render failed'); sys.exit(1)",
    ]
    with pytest.raises(RuntimeError, match="render failed"):
        generator.generate(people=str(EXAMPLES / "models/people.ttl"))
    generator.plantuml_command = [sys.executable, "-c", "print('not SVG')"]
    with pytest.raises(RuntimeError, match="PlantUML rendering failed"):
        generator.generate(people=str(EXAMPLES / "models/people.ttl"))


def test_cli_and_snippets(tmp_path):
    result = CliRunner().invoke(
        app,
        [
            "generate",
            f"people:{EXAMPLES / 'models/people.ttl'}",
            "-l",
            "en",
            "-o",
            str(tmp_path / "docs"),
            "--diagram-renderer",
            "mermaid",
        ],
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "docs/people/en/people-diagram.mmd").exists()
    snippets = ShaclSnippetGenerator(["en"], str(tmp_path / "snippets"))
    snippets.generate(people=str(EXAMPLES / "models/people.ttl"))
    assert json.loads((tmp_path / "snippets/people.code-snippets").read_text())


def test_cli_expands_file_patterns(tmp_path, monkeypatch):
    for name in ("b.ttl", "a.ttl"):
        (tmp_path / name).write_text("")

    captured = {}

    class StubGenerator:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def generate(self, **kwargs):
            captured["shacl_files"] = kwargs

    monkeypatch.setattr(cli_root, "ShaclMarkdownGenerator", StubGenerator)
    result = CliRunner().invoke(
        app,
        [
            "generate",
            f"people:{tmp_path / '*.ttl'}",
            "-l",
            "en",
            "--ontology_file",
            str(tmp_path / "*.ttl"),
        ],
    )

    assert result.exit_code == 0, result.output
    expected = [str(tmp_path / "a.ttl"), str(tmp_path / "b.ttl")]
    assert captured["ontology_graphs"] == expected
    assert captured["shacl_files"] == {"people": expected}


@pytest.mark.parametrize(
    "generator_class", [ShaclMarkdownGenerator, ShaclSnippetGenerator]
)
@pytest.mark.parametrize("no_imports", [False, True])
def test_ontology_imports(tmp_path, monkeypatch, generator_class, no_imports):
    from rdflib import Literal, URIRef
    from rdflib.namespace import OWL, RDFS

    first, second = tmp_path / "first.ttl", tmp_path / "second.ttl"
    first.write_text(f"<urn:first> <{OWL.imports}> <{second.as_uri()}> .")
    second.write_text(
        f'<urn:second> <{OWL.imports}> <{first.as_uri()}>; <{RDFS.label}> "Imported" .'
    )
    shapes = Graph()
    shapes.add((URIRef("urn:shapes"), OWL.imports, URIRef(first.as_uri())))
    explicit = (URIRef("urn:explicit"), RDFS.label, Literal("Explicit"))
    calls = []
    parse = Graph.parse

    def track_parse(self, source, *args, **kwargs):
        calls.append(source)
        return parse(self, source, *args, **kwargs)

    monkeypatch.setattr(Graph, "parse", track_parse)
    generator = generator_class(
        ["en"], ontology_graphs=[Graph().add(explicit)], no_imports=no_imports
    )
    generator.add_shacl_graphs(first=shapes, second=shapes)
    generator.add_shacl_graphs(third=shapes)
    imported = (URIRef("urn:second"), RDFS.label, Literal("Imported"))
    for graph in generator.graphs.values():
        assert explicit in graph
        assert (imported in graph) == (not no_imports)
    assert sorted(calls) == (
        [] if no_imports else sorted([first.as_uri(), second.as_uri()])
    )


@pytest.mark.parametrize("contents", [None, "invalid Turtle"])
def test_ontology_import_failure_warns_and_continues(tmp_path, caplog, contents):
    from rdflib import Literal, URIRef
    from rdflib.namespace import OWL, RDFS

    failed = tmp_path / "failed.ttl"
    if contents is not None:
        failed.write_text(contents)
    valid = tmp_path / "valid.ttl"
    valid.write_text(f'<urn:valid> <{RDFS.label}> "Imported" .')
    shapes = Graph()
    for path in (failed, valid):
        shapes.add((URIRef("urn:shapes"), OWL.imports, URIRef(path.as_uri())))
    generator = ShaclMarkdownGenerator(["en"])
    generator.add_shacl_graphs(shapes=shapes)
    assert (
        URIRef("urn:valid"),
        RDFS.label,
        Literal("Imported"),
    ) in generator.get_graph("shapes")
    assert "Could not import ontology" in caplog.text
    assert failed.as_uri() in caplog.text


def test_cli_no_imports(tmp_path):
    shapes = tmp_path / "shapes.ttl"
    shapes.write_text(
        "<urn:shapes> <http://www.w3.org/2002/07/owl#imports> <missing.ttl> ."
    )
    result = CliRunner().invoke(
        app,
        [
            "generate",
            f"shapes:{shapes}",
            "-l",
            "en",
            "-o",
            str(tmp_path / "docs"),
            "--diagram-renderer",
            "mermaid",
            "--no-imports",
        ],
    )
    assert result.exit_code == 0, result.output


def test_import_does_not_download():
    script = """import requests, subprocess
requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))
subprocess.run = lambda *a, **k: (_ for _ in ()).throw(AssertionError('command'))
import shacl2md
"""
    subprocess.run([sys.executable, "-c", script], check=True)


@pytest.mark.skipif(
    not os.environ.get("PLANTUML_TEST_COMMAND"),
    reason="Set PLANTUML_TEST_COMMAND to a JSON command list",
)
@pytest.mark.parametrize("directory_urls", [True, False])
def test_real_plantuml(tmp_path, make_generator, directory_urls):
    make_generator(
        renderer="plantuml",
        command=json.loads(os.environ["PLANTUML_TEST_COMMAND"]),
        unusual=True,
    )
    svg = tmp_path / "docs/reference/1.0/people/en/people-diagram.svg"
    assert "<svg" in svg.read_text() and "index.html#" in svg.read_text()
    assert svg.with_suffix(".puml").exists()
    build_site(tmp_path, directory_urls)
