import subprocess
import json
import os
import hashlib
import html
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlsplit
from logging import Logger, getLogger, StreamHandler, INFO
from typing import List, Union
import sys

from jinja2 import Environment, PackageLoader, select_autoescape
from lxml import etree
from pyshacl import validate
from pyshacl.errors import ValidationFailure
from rdflib.graph import Graph
from rdflib.namespace import Namespace, DCTERMS, OWL, RDF
from rdflib.term import Literal, URIRef

from shacl2md.utilities.lang_labels import get_lang_labels
from shacl2md.sparql import GET_AUTHORS, GET_CLASSES
from shacl2md.utilities.rdf import RDFClass, to_shortname

SHACL = Namespace("http://www.w3.org/ns/shacl#")


def identifier(iri):
    return "c" + hashlib.sha256(str(iri).encode("utf-8")).hexdigest()[:16]


def markdown_text(value):
    # Keep metadata inside its Markdown table cell or link label.
    value = html.escape(str(value if value is not None else ""), quote=False)
    return (
        re.sub(r"([\\\[\]`*_{}|])", r"\\\1", value)
        .replace("\n", "<br>")
        .replace("\r", "")
    )


def mermaid_text(value):
    # Entity codes keep labels from becoming Mermaid syntax or directives.
    return "".join(c if c.isalnum() or c == " " else f"#{ord(c)};" for c in str(value))


def plantuml_text(value):
    return "".join(
        c if c.isalnum() or c in " .,:_-" else f"<U+{ord(c):04X}>" for c in str(value)
    )


def uri(value):
    value = str(value)
    if urlsplit(value).scheme.lower() not in {"http", "https", "urn", "mailto"}:
        return "#"
    return quote(value, safe=":/#?&=@%+")


def path_component(value):
    value = str(value)
    if not value or value in {".", ".."} or any(c in value for c in "/\\\x00"):
        raise ValueError(f"Invalid output path component: {value!r}")
    return value


class Generator:
    def __init__(
        self,
        languages: List[str],
        output_dir: str = "./",
        shacl_shacl_validation: bool = False,
        ontology_graphs: List[Union[str, Graph]] = None,
        logger: Logger = None,
        no_imports: bool = False,
    ):
        self.output_dir: str = output_dir
        self.shacl_shacl_validation: bool = shacl_shacl_validation
        self.graphs: dict = {}
        self.document_subjects = {}
        self.no_imports = no_imports
        self._imported_ontologies = set()
        self.ontology_graph: Graph = Graph(
            identifier="ontology_graph", bind_namespaces="none"
        )
        if ontology_graphs is None:
            ontology_graphs = []
        for ontology_graph in ontology_graphs:
            self.add_ontology_graph(ontology_graph)
        self.languages: List[str] = languages
        if not languages:
            raise ValueError("At least one language is required")
        for language in languages:
            path_component(language)
        if logger is None:
            self.logger: Logger = getLogger(__name__)
            # also log to stdout using StreamHandler
            self.logger.setLevel(INFO)
            if not self.logger.handlers:
                self.logger.addHandler(StreamHandler(sys.stdout))
        else:
            self.logger: Logger = logger

    def add_ontology_graph(self, ontology_graph: Union[str, Graph]):
        """
        Add an ontology graph.

        Args:
            ontology_graph (str | Graph): Ontology graph to add.
        """
        if isinstance(ontology_graph, str):
            self.ontology_graph.parse(ontology_graph)
        elif isinstance(ontology_graph, Graph):
            self.ontology_graph += ontology_graph
            for name, uri in ontology_graph.namespaces():
                self.ontology_graph.bind(name, uri)

    def get_graph(self, graph_name: str):
        """
        Get a graph by name.

        Args:
            graph_name (str): Name of the graph to get.
        """
        return self.graphs[graph_name]

    def add_shacl_graphs(self, **shacls):
        """
        Add SHACL graphs.

        Args:
            **shacls: Dictionary of SHACL files or Graphs to generate documentation for. The key is the name of the SHACL graph, the value is the filename of the SHACL file.
        """
        shacl_graphs: List[ShaclGraph] = []
        # parse shacl files to graphs
        for shacl, shacl_filename_or_graphs in shacls.items():
            g = Graph(identifier=shacl, bind_namespaces="none")

            if not isinstance(shacl_filename_or_graphs, list):
                shacl_filename_or_graphs = [shacl_filename_or_graphs]

            for shacl_filename_or_graph in shacl_filename_or_graphs:
                if isinstance(shacl_filename_or_graph, str):
                    g.parse(shacl_filename_or_graph)
                elif isinstance(shacl_filename_or_graph, Graph):
                    g += shacl_filename_or_graph
                    for name, uri in shacl_filename_or_graph.namespaces():
                        g.bind(name, uri)
            if self.shacl_shacl_validation and not self.validate(g):
                raise ValidationFailure(f"SHACL validation failed for graph {shacl!r}")
            self.graphs[shacl] = g
            self.document_subjects[shacl] = next(
                g.subjects(RDF.type, OWL.Ontology), None
            )
            if not self.no_imports:
                pending = set(g.objects(None, OWL.imports))
                while pending:
                    ontology = pending.pop()
                    if ontology in self._imported_ontologies:
                        continue
                    try:
                        imported = Graph(bind_namespaces="none").parse(str(ontology))
                    except Exception as error:
                        self.logger.warning(
                            "Could not import ontology %s: %s", ontology, error
                        )
                        continue
                    self.add_ontology_graph(imported)
                    self._imported_ontologies.add(ontology)
                    pending.update(imported.objects(None, OWL.imports))

        for graph in self.graphs.values():
            graph += self.ontology_graph
        for shacl in self.graphs.keys():
            for lang in self.languages:
                shacl_graph = ShaclGraph(shacl, lang, self)
                shacl_graphs.append(shacl_graph)

        return shacl_graphs

    def validate(self, graph: Graph):
        """Check a graph against SHACL before creating documentation files."""
        conforms, _, results_text = validate(
            graph,
            shacl_graph="http://www.w3.org/ns/shacl-shacl",
            abort_on_first=True,
            allow_infos=True,
            allow_warnings=True,
        )
        self.logger.info(f"* {results_text}")
        return conforms


class ShaclMarkdownGenerator(Generator):
    def __init__(
        self,
        languages: List[str],
        output_dir: str = "./",
        shacl_shacl_validation: bool = False,
        version_directory: bool = False,
        crosslink_between_graphs: bool = False,
        jekyll_parent_page: str = "index",
        jekyll_layout: str = "default",
        jekyll_nav_order: int = 1,
        ontology_graphs: List[Union[str, Graph]] = None,
        logger: Logger = None,
        diagram_renderer: str = "plantuml",
        plantuml_command: List[str] = None,
        mermaid_command: List[str] = None,
        no_imports: bool = False,
    ):
        """
        A shacl markdown generator object.

        Args:
            languages (List[str]): List of languages to generate documentation for.
            output_dir (str, optional): Output directory. Defaults to "./".
            shacl_shacl_validation (bool, optional): Validate the SHACL files against the SHACL specification. Defaults to False.
            version_directory (bool, optional): Create a version directory. Defaults to False.
            crosslink_between_graphs (bool, optional): Crosslink between graphs. Defaults to True.
            jekyll_parent_page (str, optional): Jekyll parent page. Defaults to "index".
            jekyll_layout (str, optional): Jekyll layout. Defaults to "default".
            jekyll_nav_order (int, optional): Jekyll nav order. Defaults to 1.
            ontology_graphs (List[str | Graph], optional): List of ontology files or Graphs, to include with the SHACL shapes, e.g., class definitions or reasoning. Defaults to [].
            logger (Logger, optional): logging.Logger. Defaults to None.
            diagram_renderer (str, optional): "plantuml" (default), "mermaid", or
                "rendered-mermaid".
            plantuml_command (List[str], optional): Command arguments, resolved from the working directory.
            mermaid_command (List[str], optional): Mermaid CLI command arguments,
                resolved from the working directory. Defaults to ["mmdc"].
            no_imports (bool, optional): Disable loading owl:imports. Defaults to False.
        """
        super().__init__(
            languages,
            output_dir,
            shacl_shacl_validation,
            ontology_graphs,
            logger,
            no_imports=no_imports,
        )
        self.version_directory: bool = version_directory
        self.crosslink_between_graphs: bool = crosslink_between_graphs
        self.jekyll_parent_page: str = jekyll_parent_page
        self.jekyll_layout: str = jekyll_layout
        self.jekyll_nav_order: int = jekyll_nav_order
        if diagram_renderer not in {"plantuml", "mermaid", "rendered-mermaid"}:
            raise ValueError(
                "diagram_renderer must be 'plantuml', 'mermaid', or 'rendered-mermaid'"
            )
        self.diagram_renderer = diagram_renderer
        self.plantuml_command = (
            ["plantuml"] if plantuml_command is None else plantuml_command
        )
        if (
            not isinstance(self.plantuml_command, (list, tuple))
            or not self.plantuml_command
            or not all(isinstance(arg, str) and arg for arg in self.plantuml_command)
        ):
            raise ValueError(
                "plantuml_command must be a nonempty list of command arguments"
            )
        self.mermaid_command = ["mmdc"] if mermaid_command is None else mermaid_command
        if (
            not isinstance(self.mermaid_command, (list, tuple))
            or not self.mermaid_command
            or not all(isinstance(arg, str) and arg for arg in self.mermaid_command)
        ):
            raise ValueError(
                "mermaid_command must be a nonempty list of command arguments"
            )

        self.env = Environment(
            loader=PackageLoader("shacl2md"),
            autoescape=select_autoescape(),
            trim_blocks=True,
        )
        self.env.filters.update(
            md=markdown_text, mermaid=mermaid_text, puml=plantuml_text, uri=uri
        )
        self.template = self.env.get_template("template.md.jinja")
        self.puml_template = self.env.get_template("diagram.puml.jinja")
        self.mermaid_template = self.env.get_template("mermaid.jinja")

    def filter_language(self, lang: str):
        """
        Get all other languages.

        Args:
            lang (str): language to filter
        """
        return list(filter(lambda l: l != lang, self.languages))

    def filter_graph(self, graph_name: str):
        """
        Get all other graphs.

        Args:
            graph_name (str): Name of the graph to filter.
        """
        return [g for n, g in self.graphs.items() if n != graph_name]

    def generate(self, exclude: list = None, **shacls) -> None:
        """
        Generate markdown documentation from SHACL files.

        Args:
            exclude: list of graph names for which docs should not be generated
            **shacls: Dictionary of SHACL files or Graphs to generate documentation for. The key is the name of the SHACL graph, the value is the filename of the SHACL file.

        Raises:
            ValidationFailure (pyshacl.errors.ValidationFailure): Raised when the SHACL files do not validate against the SHACL specification.

        Examples:
            >>> from shacl2md import ShaclMarkdownGenerator
            >>> sh_md = ShaclMarkdownGenerator(
            ...     ["nl", "en", "fr"],
            ...     "./output",
            ...     shacl_shacl_validation=True,
            ...     version_directory=True,
            ...     crosslink_between_graphs=True,
            ...     ontology_graphs=[
            ...         "/path_to_ontology/rdfs.ttl",
            ...     ]
            ... )
            >>> sh_md.generate(
            ...     organizations="/path_to_shacl/organizations.shacl.ttl",
            ...     description="/path_to_shacl/description.shacl.ttl",
            ... )
        """
        if not exclude:
            exclude = []
        for name in shacls:
            path_component(name)
        shacl_graphs: List[ShaclGraph] = self.add_shacl_graphs(**shacls)
        self.pages = {
            (page.name, page.lang): page
            for page in shacl_graphs
            if page.name not in exclude and page.name != "exclude"
        }
        assets = Path(self.output_dir) / "assets" / "shacl2md"
        assets.mkdir(parents=True, exist_ok=True)
        for asset in (Path(__file__).parent / "assets").iterdir():
            if asset.suffix in {".js", ".css"} or asset.name == "tables.py":
                shutil.copyfile(asset, assets / asset.name)
        for shacl_graph in self.pages.values():
            shacl_graph.generate_md()


class ShaclSnippetGenerator(Generator):
    def __init__(
        self,
        languages: List[str] = ["en"],
        output_dir: str = "./",
        shacl_shacl_validation: bool = False,
        ontology_graphs: List[Union[str, Graph]] = None,
        logger: Logger = None,
        no_imports: bool = False,
    ):
        """
        A shacl snippet generator object.

        Args:
            languages (List[str], optional): List of languages to generate snippets for. Defaults to ["en"].
            output_dir (str, optional): Output directory. Defaults to "./".
            shacl_shacl_validation (bool, optional): Validate the SHACL files against the SHACL specification. Defaults to False.
            ontology_graphs (List[str | Graph], optional): List of ontology files or Graphs, to include with the SHACL shapes, e.g., class definitions or reasoning. Defaults to [].
            logger (Logger, optional): logging.Logger. Defaults to None.
            no_imports (bool, optional): Disable loading owl:imports. Defaults to False.
        """
        super().__init__(
            languages,
            output_dir,
            shacl_shacl_validation,
            ontology_graphs,
            logger,
            no_imports=no_imports,
        )

    def generate(self, **shacls):
        """
        Generate snippets from SHACL files. Place the snippets in the `.vscode` directory.

        Args:
            **shacls: Dictionary of SHACL files or Graphs to generate snippets for. The key is the name of the SHACL graph, the value is the filename of the SHACL file.

        Raises:
            ValidationFailure (pyshacl.errors.ValidationFailure): Raised when the SHACL files do not validate against the SHACL specification.

        Examples:
            >>> from shacl2md import ShaclSnippetGenerator
            >>> sh_snippet = ShaclSnippetGenerator()
            >>> sh_snippet.generate(
            ...     organizations="/path_to_shacl/organizations.shacl.ttl",
            ...     description="/path_to_shacl/description.shacl.ttl",
            ... )
        """
        shacl_graphs: List[ShaclGraph] = self.add_shacl_graphs(**shacls)
        for shacl_graph in shacl_graphs:
            shacl_graph.generate_vscode_snippet()


class ShaclGraph:
    def __init__(
        self,
        name: str,
        lang: str,
        generator: Union[ShaclMarkdownGenerator, ShaclSnippetGenerator],
    ):
        """
        A shacl graph object.

        Args:
            graph (Graph): The SHACL graph.
            name (str): The name of the SHACL graph.
            lang (str): The language of the SHACL graph.
            base_output_dir (str): The base output directory.
            version_directory (bool): Create a version directory.
            crosslink_graphs (List[Graph], optional): List of graphs to crosslink to. Defaults to [].
        """
        self.name = name
        self.lang = lang
        self.generator = generator
        self.graph: Graph = generator.get_graph(name)
        self.doc = self._get_doc()
        self.output_dir, self.output_dir_length = self._generate_output_dir()
        self.namespaces = list(self.graph.namespace_manager.namespaces())
        self.classes = list(self._get_classes())

    def _model(self):
        classes = {str(c.iri): c.to_dict() for c in self.classes}
        for item in list(classes.values()):
            for related in item["superclasses"] + item["subclasses"]:
                classes.setdefault(related["iri"], related)

        def decorate(item):
            if item.get("type") != "class":
                return
            item["id"] = identifier(item["iri"])
            target = self
            if self.generator.crosslink_between_graphs:
                for page in self.generator.pages.values():
                    if page.lang == self.lang and any(
                        page.graph.subjects(SHACL.targetClass, URIRef(item["iri"]))
                    ):
                        target = page
                        if page.name == self.name:
                            break
            item["crosslink"] = target is not self
            relative = os.path.relpath(target.output_dir, self.output_dir).replace(
                os.sep, "/"
            )
            prefix = "" if target is self else quote(relative, safe="/.") + "/index.md"
            item["href"] = prefix + "#" + item["id"]
            # Every generated page is index.md, which becomes index.html in both MkDocs URL modes.
            item["svg_href"] = (
                (
                    "index.html"
                    if target is self
                    else prefix.replace("/index.md", "/index.html")
                )
                + "#"
                + item["id"]
            )
            for prop in item.get("properties", []):
                prop["uniqueLang"] = prop["uniqueLang"] in (True, "true")
                prop["id"] = identifier(item["iri"] + " " + prop["path"])
                prop["href"] = prefix + "#" + prop["id"]
                for datatype in prop["datatypes"]:
                    decorate(datatype)
            for related in item.get("superclasses", []) + item.get("subclasses", []):
                decorate(related)

        for item in classes.values():
            decorate(item)
        nodes = dict(classes)
        for item in classes.values():
            for prop in item["properties"]:
                for datatype in prop["datatypes"]:
                    if datatype["type"] == "class":
                        nodes.setdefault(datatype["iri"], datatype)
        return list(classes.values()), list(nodes.values())

    @staticmethod
    def _class_sort_key(item):
        return (
            str(item.get("label") or item.get("shortname") or "").casefold(),
            str(item["iri"]),
        )

    def _groups(self, classes):
        """Split documented classes into deterministic inheritance components."""
        all_classes = {item["iri"]: item for item in classes}
        shacl_iris = {str(item.iri) for item in self.classes}
        local = {
            iri: item
            for iri, item in all_classes.items()
            if not item.get("crosslink")
        }
        adjacent = {iri: set() for iri in all_classes}
        for item in all_classes.values():
            for parent in item.get("superclasses", []):
                if parent["iri"] in all_classes:
                    adjacent[item["iri"]].add(parent["iri"])
                    adjacent[parent["iri"]].add(item["iri"])

        components = []
        unseen = set(all_classes)
        while unseen:
            start = min(
                unseen, key=lambda iri: self._class_sort_key(all_classes[iri])
            )
            component = set()
            pending = [start]
            while pending:
                iri = pending.pop()
                if iri not in unseen:
                    continue
                unseen.remove(iri)
                component.add(iri)
                pending.extend(adjacent[iri] & unseen)
            components.append(component)

        groups, other = [], []
        for component in components:
            documented = [local[iri] for iri in component if iri in local]
            if not documented:
                continue
            has_inheritance = any(adjacent[iri] for iri in component)
            if not has_inheritance:
                other.extend(documented)
                continue

            members = {iri: all_classes[iri] for iri in component}
            root_candidates = [
                item for item in members.values() if item["iri"] in shacl_iris
            ]
            root_candidate_iris = {item["iri"] for item in root_candidates}
            roots = [
                item
                for item in root_candidates
                if not any(
                    parent["iri"] in root_candidate_iris
                    for parent in item.get("superclasses", [])
                )
            ]
            roots.sort(key=self._class_sort_key)
            if not roots:  # A cyclic hierarchy has no root.
                roots = [min(root_candidates, key=self._class_sort_key)]

            # Stable Kahn ordering puts ancestors first and falls back to label/IRI
            # order for cycles.
            remaining = set(members)
            ordered = []
            while remaining:
                ready = [
                    iri
                    for iri in remaining
                    if not any(
                        parent["iri"] in remaining
                        for parent in members[iri].get("superclasses", [])
                    )
                ]
                if not ready:
                    ready = list(remaining)
                for iri in sorted(ready, key=lambda value: self._class_sort_key(members[value])):
                    remaining.remove(iri)
                    if iri in local:
                        ordered.append(members[iri])

            groups.append(
                {
                    "title": ", ".join(
                        str(root.get("label") or root.get("shortname") or root["iri"])
                        for root in roots
                    ),
                    "classes": ordered,
                }
            )

        groups.sort(
            key=lambda group: tuple(
                self._class_sort_key(item) for item in group["classes"]
            )
        )
        other.sort(key=self._class_sort_key)
        return groups, other

    def _group_diagram_basename(self, classes):
        members = "\n".join(sorted(str(item["iri"]) for item in classes))
        digest = hashlib.sha256(members.encode("utf-8")).hexdigest()[:16]
        return f"{self.name}-group-{digest}-diagram"

    def _group_model(self, members, classes):
        all_classes = {item["iri"]: item for item in classes}
        nodes = {item["iri"]: item for item in members}
        for item in members:
            for related in item.get("superclasses", []) + item.get("subclasses", []):
                if related["iri"] in all_classes:
                    nodes.setdefault(related["iri"], related)
            for prop in item.get("properties", []):
                for datatype in prop.get("datatypes", []):
                    if datatype.get("type") == "class":
                        nodes.setdefault(datatype["iri"], datatype)
        return members, list(nodes.values())

    def generate_puml(self, classes=None, nodes=None, output_basename=None):
        """Render PlantUML with an explicit command; never download or invoke a shell."""
        if classes is None:
            classes, nodes = self._model()
        output_basename = output_basename or f"{self.name}-diagram"
        path_component(output_basename)
        code = self.generator.puml_template.render(classes=classes, nodes=nodes)
        directory = Path(self.output_dir)
        (directory / f"{output_basename}.puml").write_text(code, encoding="utf-8")
        command = list(self.generator.plantuml_command) + [
            "-tsvg",
            "-pipe",
            "-charset",
            "UTF-8",
        ]
        try:
            result = subprocess.run(
                command, input=code.encode("utf-8"), capture_output=True, check=True
            )
            parser = etree.XMLParser(
                ns_clean=True,
                remove_comments=True,
                resolve_entities=False,
                no_network=True,
            )
            svg = etree.fromstring(result.stdout, parser)
            if svg.tag != "{http://www.w3.org/2000/svg}svg":
                raise ValueError("command did not produce an SVG diagram")
        except (
            OSError,
            subprocess.CalledProcessError,
            ValueError,
            etree.XMLSyntaxError,
        ) as error:
            detail = (
                error.stderr.decode("utf-8", errors="replace")
                if isinstance(error, subprocess.CalledProcessError)
                else str(error)
            )
            raise RuntimeError(
                f"PlantUML rendering failed for {self.name!r}. "
                f"Check plantuml_command {self.generator.plantuml_command!r}: {detail}"
            ) from error
        svg.attrib.pop("style", None)
        svg.attrib.pop("width", None)
        svg.attrib.pop("height", None)
        svg_text = etree.tostring(svg, encoding="unicode")
        (directory / f"{output_basename}.svg").write_text(svg_text, encoding="utf-8")
        return svg_text

    def generate_mermaid(self, source, nodes, output_basename):
        """Render Mermaid source to SVG through the Mermaid CLI."""
        path_component(output_basename)
        directory = Path(self.output_dir)
        (directory / f"{output_basename}.mmd").write_text(source, encoding="utf-8")
        command = list(self.generator.mermaid_command) + [
            "-i",
            "-",
            "-o",
            "-",
            "--outputFormat",
            "svg",
            "--quiet",
        ]
        try:
            result = subprocess.run(
                command,
                input=source.encode("utf-8"),
                capture_output=True,
                check=True,
            )
            parser = etree.XMLParser(
                ns_clean=True,
                remove_comments=True,
                resolve_entities=False,
                no_network=True,
            )
            svg = etree.fromstring(result.stdout, parser)
            if svg.tag != "{http://www.w3.org/2000/svg}svg":
                raise ValueError("command did not produce an SVG diagram")
        except (
            OSError,
            subprocess.CalledProcessError,
            ValueError,
            etree.XMLSyntaxError,
        ) as error:
            detail = (
                error.stderr.decode("utf-8", errors="replace")
                if isinstance(error, subprocess.CalledProcessError)
                else str(error)
            )
            raise RuntimeError(
                f"Mermaid rendering failed for {self.name!r}. "
                f"Check mermaid_command {self.generator.mermaid_command!r}: {detail}"
            ) from error

        svg.attrib.pop("style", None)
        svg.attrib.pop("width", None)
        svg.attrib.pop("height", None)
        self._link_mermaid_nodes(svg, nodes)
        svg_text = etree.tostring(svg, encoding="unicode")
        (directory / f"{output_basename}.svg").write_text(svg_text, encoding="utf-8")
        return svg_text

    @staticmethod
    def _link_mermaid_nodes(svg, nodes):
        """Add the same internal documentation links as the browser Mermaid mode."""
        xlink = "http://www.w3.org/1999/xlink"
        for node in nodes:
            node_id = node["id"]
            matches = svg.xpath(
                "//*[contains(concat(' ', normalize-space(@class), ' '), ' node ') "
                "and starts-with(@id, $prefix)]",
                prefix=f"classId-{node_id}-",
            )
            if not matches:
                # Mermaid CLI versions differ in whether the generated SVG id is
                # included before the class node id.
                matches = svg.xpath(
                    "//*[contains(concat(' ', normalize-space(@class), ' '), ' node ') "
                    "and contains(@id, $prefix)]",
                    prefix=f"-classId-{node_id}-",
                )
            for match in matches[:1]:
                parent = match.getparent()
                if parent is None:
                    continue
                anchor = etree.Element("{http://www.w3.org/2000/svg}a")
                anchor.set("href", node["svg_href"])
                anchor.set(f"{{{xlink}}}href", node["svg_href"])
                anchor.set("target", "_top")
                anchor.set("aria-label", f"Documentation for {node['label']}")
                index = parent.index(match)
                parent.remove(match)
                anchor.append(match)
                parent.insert(index, anchor)

    def _render_diagram(self, classes, nodes, basename):
        source = self.generator.mermaid_template.render(classes=classes, nodes=nodes)
        if self.generator.diagram_renderer == "plantuml":
            svg_text = self.generate_puml(classes, nodes, basename)
        elif self.generator.diagram_renderer == "rendered-mermaid":
            svg_text = self.generate_mermaid(source, nodes, basename)
        else:
            svg_text = ""
        if self.generator.diagram_renderer == "mermaid":
            (Path(self.output_dir) / f"{basename}.mmd").write_text(
                source, encoding="utf-8"
            )
        return {
            "diagramText": svg_text,
            "diagram_source": source,
            "diagram_links": {node["id"]: node["svg_href"] for node in nodes},
            "diagram_filename": quote(basename),
        }

    def generate_md(self):
        """Write MkDocs-compatible Markdown and downloadable diagram/RDF assets."""
        classes, nodes = self._model()
        directory = Path(self.output_dir)
        renderer = self.generator.diagram_renderer
        overview = self._render_diagram(classes, nodes, f"{self.name}-diagram")
        groups, other_classes = self._groups(classes)
        for group in groups:
            group_classes, group_nodes = self._group_model(group["classes"], classes)
            group.update(
                self._render_diagram(
                    group_classes,
                    group_nodes,
                    self._group_diagram_basename(group_classes),
                )
            )
        rdf_filename = f"{self.name}.shacl.ttl"
        self.graph.serialize(directory / rdf_filename, format="turtle")
        text = self.generator.template.render(
            doc=self.doc,
            namespaces=list(self.namespaces),
            classes=classes,
            groups=groups,
            other_classes=other_classes,
            renderer=renderer,
            diagramText=overview["diagramText"],
            diagram_source=overview["diagram_source"],
            diagram_links=overview["diagram_links"],
            rdf_filename=quote(rdf_filename),
            diagram_filename=overview["diagram_filename"],
            languages=[
                (
                    lang,
                    quote(
                        os.path.relpath(
                            Path(self.generator.pages[self.name, lang].output_dir)
                            / "index.md",
                            directory,
                        ),
                        safe="/.",
                    ),
                )
                for lang in self.generator.filter_language(self.lang)
            ],
            labels=get_lang_labels(self.lang),
            unique_lang=any(
                prop["uniqueLang"]
                for item in classes
                if not item["crosslink"]
                for prop in item["properties"]
            ),
        )
        (directory / "index.md").write_text(text, encoding="utf-8")
        self.generator.logger.info(f"* File '{directory}/index.md' created")

    def generate_vscode_snippet(self):
        """
        Generate Snippets for triples in VSCODE
        """
        snippet_json = {}
        for rdf_class in self.classes:
            if any(prop.is_complex_path for prop in rdf_class.properties):
                raise ValueError(
                    f"Turtle snippets do not support complex SHACL property paths "
                    f"in {rdf_class.shortname}"
                )
            if not rdf_class.properties:
                continue
            snippet_json[f"({self.name}){rdf_class.shortname}"] = {
                "prefix": rdf_class.shortname,
                "body": [],
                "description": rdf_class.label,
            }
            snippet_json[f"({self.name}){rdf_class.shortname}"]["body"].append(
                f"${{1:URI}} a {rdf_class.shortname} ;"
            )
            i = 2
            for prop in rdf_class.properties:
                if prop.description:
                    snippet_prop = f"\t{prop.shortname} ${{{i}:{prop.description} ({', '.join([p_dt.shortname for p_dt in prop.datatypes])})}} ;"
                elif prop.label:
                    snippet_prop = f"\t{prop.shortname} ${{{i}:{prop.label} ({', '.join([p_dt.shortname for p_dt in prop.datatypes])})}} ;"
                else:
                    snippet_prop = f"\t{prop.shortname} ${{{i}:({', '.join([p_dt.shortname for p_dt in prop.datatypes])})}} ;"
                snippet_json[f"({self.name}){rdf_class.shortname}"]["body"].append(
                    snippet_prop
                )
                i += 1
            if snippet_json[f"({self.name}){rdf_class.shortname}"]["body"]:
                snippet_json[f"({self.name}){rdf_class.shortname}"]["body"][-1] = (
                    snippet_json[f"({self.name}){rdf_class.shortname}"]["body"][-1][:-1]
                    + "."
                )
        with open(
            Path(self.output_dir) / f"{self.name}.code-snippets", "w", encoding="utf8"
        ) as json_file:
            json.dump(snippet_json, json_file)
            self.generator.logger.info(f"Generated snippet for {self.name}")

    def _get_classes(self):
        crosslink_graphs = []
        try:
            if self.generator.crosslink_between_graphs:
                crosslink_graphs = self.generator.filter_graph(self.name)
        except AttributeError:
            pass
        for c in self.graph.query(
            GET_CLASSES, initBindings={"lang": Literal(self.lang)}
        ):
            if c.label is None:
                self.generator.logger.warning("Class %s is missing a label", c.iri)
            if c.description is None:
                self.generator.logger.warning(
                    "Class %s is missing a definition", c.iri
                )
            c = RDFClass(
                self.lang,
                c.iri,
                to_shortname(self.graph, c.iri),
                c.label,
                c.description,
            )
            c.check_crosslink(self.graph, crosslink_graphs)
            c.get_properties(self.graph, crosslink_graphs)
            c.get_subclasses(self.graph)
            c.get_superclasses(self.graph)
            for prop in c.properties:
                if prop.label is None:
                    self.generator.logger.warning(
                        "Property %s of class %s is missing a label",
                        prop.shortname,
                        c.shortname,
                    )
                if prop.description is None:
                    self.generator.logger.warning(
                        "Property %s of class %s is missing a definition",
                        prop.shortname,
                        c.shortname,
                    )
                if not prop.datatypes:
                    self.generator.logger.warning(
                        "Property %s of class %s is missing a datatype",
                        prop.shortname,
                        c.shortname,
                    )
            yield c

    def _generate_output_dir(self):
        output_dir = Path(self.generator.output_dir)
        depth = 1
        if hasattr(self.generator, "version_directory"):
            if self.generator.version_directory and self.doc.version is not None:
                output_dir /= path_component(self.doc.version)
                depth += 1
            output_dir /= Path(path_component(self.name)) / path_component(self.lang)
        output_dir.mkdir(parents=True, exist_ok=True)
        return str(output_dir), depth

    def _get_doc(self):
        ontology = self.generator.document_subjects[self.name]

        def value(predicate):
            if ontology is None:
                return None
            values = list(self.graph.objects(ontology, predicate))
            return next(
                (v for v in values if getattr(v, "language", None) == self.lang),
                next((v for v in values if not getattr(v, "language", None)), None),
            )

        return SimpleNamespace(
            title=value(DCTERMS.title) or self.name,
            description=value(DCTERMS.description),
            created=value(DCTERMS.created),
            modified=value(DCTERMS.modified),
            version=value(Namespace("http://purl.org/pav/").version),
            prior_version=value(OWL.priorVersion),
            authors=list(self.graph.query(GET_AUTHORS, initBindings={"doc": ontology}))
            if ontology
            else [],
        )

    def validate(self):
        """
        Validate the SHACL graph against the SHACL specification.
        """
        return self.generator.validate(self.graph)
