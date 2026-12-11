import sys

import pytest
from rdflib import Graph, Namespace

from shacl2md import ShaclMarkdownGenerator, ShaclSnippetGenerator
from shacl2md.generator import identifier
from shacl2md.utilities.rdf import property_path


def shapes(path, prefix="ex", triples=""):
    return Graph().parse(
        data=f"""
        @prefix {prefix}: <https://example.org/> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
        @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
        <urn:Shape> a sh:NodeShape; sh:targetClass <urn:Class>;
            sh:property [sh:path {path}; sh:datatype xsd:string; sh:minCount 1].
        {triples}
    """,
        format="turtle",
    )


@pytest.mark.parametrize(
    "path, expected",
    [
        ("ex:first", "ex:first"),
        ("(ex:first ex:second)", "(ex:first / ex:second)"),
        ("[sh:alternativePath (ex:first ex:second)]", "(ex:first | ex:second)"),
        ("[sh:inversePath ex:first]", "^(ex:first)"),
        ("[sh:zeroOrMorePath ex:first]", "(ex:first)*"),
        ("[sh:oneOrMorePath ex:first]", "(ex:first)+"),
        ("[sh:zeroOrOnePath ex:first]", "(ex:first)?"),
        (
            "(ex:first [sh:inversePath [sh:alternativePath (ex:second ex:third)]])",
            "(ex:first / ^((ex:second | ex:third)))",
        ),
    ],
)
def test_readable_property_paths(path, expected):
    graph = shapes(path)
    sh = Namespace("http://www.w3.org/ns/shacl#")
    identity, display = property_path(graph, next(graph.objects(None, sh.path)))
    assert display == expected
    canonical = expected
    for name in ("first", "second", "third"):
        canonical = canonical.replace(f"ex:{name}", f"<https://example.org/{name}>")
    assert identity == canonical


@pytest.mark.parametrize(
    "path",
    [
        "[]",
        '"not a path"',
        "(ex:first)",
        "[sh:alternativePath (ex:first)]",
        "[sh:inversePath ex:first; sh:zeroOrMorePath ex:second]",
        "[<urn:unknown> ex:first]",
    ],
)
def test_invalid_paths_fail_explicitly(path):
    graph = shapes(path)
    sh = Namespace("http://www.w3.org/ns/shacl#")
    with pytest.raises(ValueError, match="SHACL"):
        property_path(graph, next(graph.objects(None, sh.path)))


@pytest.mark.parametrize(
    "triples",
    [
        "_:path sh:inversePath _:path .",
        "_:path rdf:first ex:first; rdf:rest _:path .",
        "_:path rdf:first ex:first .",
    ],
)
def test_cyclic_and_incomplete_paths_fail_explicitly(triples):
    graph = shapes("_:path", triples=triples)
    sh = Namespace("http://www.w3.org/ns/shacl#")
    path = next(graph.objects(None, sh.path))
    with pytest.raises(ValueError, match="SHACL|recursive"):
        property_path(graph, path)


@pytest.mark.parametrize("renderer", ["mermaid", "plantuml"])
def test_complex_path_anchors_survive_reparse_and_prefix_changes(tmp_path, renderer):
    command = [
        sys.executable,
        "-c",
        "print('<svg xmlns=\"http://www.w3.org/2000/svg\"/>')",
    ]
    anchors = []
    for prefix in ["ex", "other"]:
        output = tmp_path / prefix
        generator = ShaclMarkdownGenerator(
            ["en", "nl"],
            str(output),
            diagram_renderer=renderer,
            plantuml_command=command,
        )
        generator.generate(model=shapes(f"({prefix}:first {prefix}:second)", prefix))
        for language in ["en", "nl"]:
            page = generator.pages["model", language]
            classes, _ = page._model()
            prop = classes[0]["properties"][0]
            anchors.append(prop["id"])
            source = (output / "model" / language / "index.md").read_text()
            assert f"({prefix}:first / {prefix}:second)" in source
            assert "_:" not in source
            assert f"({prefix}:first / {prefix}:second)](#)" not in source
            diagram = (
                output
                / "model"
                / language
                / f"model-diagram.{'mmd' if renderer == 'mermaid' else 'puml'}"
            ).read_text()
            assert "first" in diagram and "second" in diagram
    assert len(set(anchors)) == 1
    assert anchors[0] != identifier("urn:Class https://example.org/first/second")


def test_simple_property_anchors_stay_compatible(tmp_path):
    generator = ShaclMarkdownGenerator(
        ["en"], str(tmp_path), diagram_renderer="mermaid"
    )
    generator.generate(model=shapes("ex:first"))
    classes, _ = generator.pages["model", "en"]._model()
    assert classes[0]["properties"][0]["id"] == identifier(
        "urn:Class https://example.org/first"
    )


def test_snippets_reject_complex_predicates(tmp_path):
    generator = ShaclSnippetGenerator(["en"], str(tmp_path))
    with pytest.raises(
        ValueError, match="Turtle snippets do not support complex SHACL"
    ):
        generator.generate(model=shapes("(ex:first ex:second)"))
    assert not list(tmp_path.glob("*.code-snippets"))
