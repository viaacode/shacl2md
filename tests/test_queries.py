import pytest
from rdflib import Graph, Literal, Namespace

from shacl2md import sparql as queries

EX = Namespace("https://example.org/")
QUERIES = [
    ("GET_AUTHORS", {"doc": EX.ontology}),
    ("GET_CLASS", {"iri": EX.Person}),
    ("GET_CLASSES", {}),
    ("GET_SUBCLASSES", {"parent": EX.Parent}),
    ("GET_SUPERCLASSES", {"child": EX.Person}),
    ("GET_PROPERTIES", {"targetClass": EX.Person}),
    ("GET_DATATYPES", {"shape": EX.Property}),
    ("GET_VALUES", {"shape": EX.Property}),
    ("CLASS_EXISTS_CHECK", {"iri": EX.Person}),
]


@pytest.fixture
def query_graph():
    return Graph().parse(
        data="""
        @prefix ex: <https://example.org/> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
        @prefix dct: <http://purl.org/dc/terms/> .
        @prefix schema: <https://schema.org/> .
        ex:ontology dct:author [schema:name "Author"; schema:email "author@example.org"] .
        ex:Shape a sh:NodeShape; sh:targetClass ex:Person; sh:property ex:Property .
        ex:Person a rdfs:Class; rdfs:subClassOf ex:Parent;
            rdfs:label "Person"; skos:definition "Person definition" .
        ex:Parent a rdfs:Class; rdfs:label "Parent"; rdfs:comment "Parent comment" .
        ex:Property sh:path ex:name; sh:datatype ex:Text; sh:in (ex:Value);
            sh:name "Name"; sh:description "Name description" .
        ex:Text rdfs:label "Text" .
        ex:Value rdfs:label "Value" .
    """,
        format="turtle",
    )


@pytest.mark.parametrize("name, bindings", QUERIES)
@pytest.mark.parametrize("rebound", [False, True])
def test_queries_are_independent_of_input_prefixes(
    query_graph, name, bindings, rebound
):
    graph = Graph(bind_namespaces="none")
    graph += query_graph
    if rebound:
        for prefix in ("rdf", "rdfs", "skos", "sh", "schema", "dct"):
            graph.bind(
                prefix, Namespace(f"https://wrong.example/{prefix}/"), replace=True
            )
    options = {"initBindings": {"lang": Literal("en"), **bindings}}
    query = getattr(queries, name)
    expected = query_graph.query(query, **options)
    result = graph.query(query, **options)
    if name == "CLASS_EXISTS_CHECK":
        assert expected.askAnswer is True
        assert result.askAnswer is True
    else:
        expected = list(expected)
        assert expected
        assert list(result) == expected


def test_repeated_query_execution_does_not_parse_again(query_graph, monkeypatch):
    import rdflib.plugins.sparql.processor as processor

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Static queries must not be reparsed during execution")

    monkeypatch.setattr(processor, "parseQuery", unexpected_parse)
    for name, bindings in QUERIES:
        for _ in range(2):
            result = query_graph.query(
                getattr(queries, name),
                initBindings={"lang": Literal("en"), **bindings},
            )
            if name == "CLASS_EXISTS_CHECK":
                assert result.askAnswer is True
            else:
                assert list(result)
