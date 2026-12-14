import pytest
from pyshacl.errors import ValidationFailure
from rdflib import Graph
from typer.testing import CliRunner

from shacl2md import ShaclMarkdownGenerator, ShaclSnippetGenerator
from shacl2md.cli import app
import shacl2md.generator as generator_module


def shapes(min_count):
    return Graph().parse(
        data=f"""@prefix sh: <http://www.w3.org/ns/shacl#> .
        <urn:Shape> a sh:NodeShape; sh:targetClass <urn:Class>;
            sh:property [sh:path <urn:name>; sh:minCount {min_count}].""",
        format="turtle",
    )


@pytest.mark.parametrize(
    "generator_class", [ShaclMarkdownGenerator, ShaclSnippetGenerator]
)
def test_invalid_shapes_stop_before_any_output(tmp_path, generator_class, caplog):
    output = tmp_path / "output"
    generator = generator_class(["en", "nl"], str(output), shacl_shacl_validation=True)
    with pytest.raises(ValidationFailure, match="graph 'invalid'"):
        generator.generate(valid=shapes(1), invalid=shapes('"many"'))
    assert not output.exists()
    assert "Conforms: False" in caplog.text
    assert "sh:minCount" in caplog.text


def test_validation_runs_once_per_graph_before_enrichment(tmp_path, monkeypatch):
    calls = []
    validate = generator_module.validate

    def track(graph, **options):
        calls.append(graph.identifier)
        return validate(graph, **options)

    monkeypatch.setattr(generator_module, "validate", track)
    # Enrichment can contain ordinary RDF that is not itself a SHACL schema.
    generator = ShaclMarkdownGenerator(
        ["en", "nl"],
        str(tmp_path),
        shacl_shacl_validation=True,
        diagram_renderer="mermaid",
        ontology_graphs=[shapes('"not a count"')],
    )
    generator.generate(first=shapes(1), second=shapes(2))
    assert list(map(str, calls)) == ["first", "second"]
    assert len(list(tmp_path.rglob("index.md"))) == 4
    generator.generate(third=shapes(3))
    assert list(map(str, calls)) == ["first", "second", "third"]
    assert len(list(tmp_path.rglob("index.md"))) == 6
    assert generator.pages["first", "en"].validate() is False


def test_cli_validation_failure_exits_without_writing(tmp_path):
    source = tmp_path / "invalid.ttl"
    shapes('"many"').serialize(source, format="turtle")
    output = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        [
            "generate",
            f"invalid:{source}",
            "-l",
            "en",
            "-o",
            str(output),
            "--diagram-renderer",
            "mermaid",
            "--shacl_shacl_validation",
        ],
    )
    assert result.exit_code != 0
    assert isinstance(result.exception, ValidationFailure)
    assert not output.exists()
