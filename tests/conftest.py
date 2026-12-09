from pathlib import Path

import pytest
from rdflib import Graph

from shacl2md import ShaclMarkdownGenerator

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def make_generator(tmp_path):
    def make(renderer="mermaid", version=True, command=None, unusual=False):
        people = Graph().parse(EXAMPLES / "models/people.ttl")
        if unusual:
            from rdflib import Literal, Namespace
            from rdflib.namespace import RDFS
            ex = Namespace("https://example.org/")
            label = 'Same "label" <tag> [brackets] {braces} | & `ticks` () \\ slash\n%%{init: evil}%%'
            for cls in (ex.Person, ex.Agent):
                people.set((cls, RDFS.label, Literal(label, lang="en")))
            people.add((ex.name, RDFS.label, Literal(label, lang="en")))
        generator = ShaclMarkdownGenerator(
            ["en", "nl"], str(tmp_path / "docs/reference"),
            version_directory=version, crosslink_between_graphs=True,
            ontology_graphs=[str(EXAMPLES / "models/vocabulary.ttl")],
            diagram_renderer=renderer, plantuml_command=command,
        )
        generator.generate(people=[people], organizations=str(EXAMPLES / "models/organizations.ttl"))
        return generator
    return make
