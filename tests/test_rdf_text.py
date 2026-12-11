import pytest
from rdflib import Graph, Namespace

from shacl2md import ShaclMarkdownGenerator

EX = Namespace("https://example.org/")


@pytest.mark.parametrize("language, prefix", [("en", "English"), ("nl", "Default")])
def test_text_prefers_translation_then_untagged_values(tmp_path, language, prefix):
    graph = Graph().parse(
        data="""
        @prefix ex: <https://example.org/> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
        ex:Shape a sh:NodeShape; sh:targetClass ex:Person;
            sh:property ex:NameShape, ex:OrganizationShape .
        ex:Person a rdfs:Class; rdfs:subClassOf ex:Parent;
            rdfs:label "Default class", "English class"@en, "Autre"@fr;
            rdfs:comment "Lower priority comment";
            skos:definition "Default definition", "English definition"@en .
        ex:Parent a rdfs:Class;
            rdfs:label "Default parent", "English parent"@en;
            rdfs:comment "Default parent description", "English parent description"@en .
        ex:Child a rdfs:Class; rdfs:subClassOf ex:Person;
            rdfs:label "Default child", "English child"@en;
            rdfs:comment "Default child description", "English child description"@en .
        ex:NameShape sh:path ex:name; sh:datatype ex:Text; sh:in (ex:Value);
            sh:name "Default name", "English name"@en;
            sh:description "Default description", "English description"@en .
        ex:name rdfs:label "Lower priority name";
            skos:definition "Lower priority description" .
        ex:Text rdfs:label "Default datatype", "English datatype"@en .
        ex:Value rdfs:label "Default value", "English value"@en .
        ex:OrganizationShape sh:path ex:organization; sh:class ex:Organization .
        ex:organization rdfs:label "Default property", "English property"@en;
            skos:definition "Default property definition", "English property definition"@en .
    """,
        format="turtle",
    )
    other = Graph().parse(
        data="""
        @prefix ex: <https://example.org/> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ex:Shape a sh:NodeShape; sh:targetClass ex:Organization .
        ex:Organization rdfs:label "Default organization", "English organization"@en;
            rdfs:comment "Default organization description", "English organization description"@en .
    """,
        format="turtle",
    )
    generator = ShaclMarkdownGenerator(
        [language],
        str(tmp_path),
        diagram_renderer="mermaid",
        crosslink_between_graphs=True,
    )
    generator.generate(people=graph, organizations=other)
    classes = {item.iri: item for item in generator.pages["people", language].classes}
    person = classes[EX.Person]
    assert str(person.label) == f"{prefix} class"
    assert str(person.description) == f"{prefix} definition"
    assert str(person.superclasses[0].label) == f"{prefix} parent"
    assert str(person.superclasses[0].description) == f"{prefix} parent description"
    assert str(person.subclasses[0].label) == f"{prefix} child"
    assert str(person.subclasses[0].description) == f"{prefix} child description"
    assert len(person.properties) == 2
    properties = {item.iri: item for item in person.properties}
    name = properties[EX.name]
    assert str(name.label) == f"{prefix} name"
    assert str(name.description) == f"{prefix} description"
    assert str(name.datatypes[0].label) == f"{prefix} datatype"
    assert str(name.value_list[0].label) == f"{prefix} value"
    organization = properties[EX.organization]
    assert str(organization.label) == f"{prefix} property"
    assert str(organization.description) == f"{prefix} property definition"
    assert str(organization.datatypes[0].label) == f"{prefix} organization"
    assert (
        str(classes[EX.Organization].description)
        == f"{prefix} organization description"
    )
    page = (tmp_path / "people" / language / "index.md").read_text()
    assert f"{prefix} definition" in page
    assert f"{prefix} name" in page
    assert "Lower priority" not in page
