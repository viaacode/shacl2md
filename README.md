# shacl2mkdocs

Generate multilingual SHACL reference pages for an ordinary MkDocs project, with ontology enrichment, class/property tables, crosslinks, and PlantUML or Mermaid diagrams.

## Install and generate

Requires Python 3.12 or newer. Set up the project with uv:

```sh
uv sync
uv run shacl2md generate people:examples/models/people.ttl organizations:examples/models/organizations.ttl \
  -l en -l nl -o examples/docs/reference \
  --ontology_file examples/models/vocabulary.ttl \
  --crosslink --version_directory --diagram-renderer mermaid
uv run mkdocs build --strict -f examples/mkdocs.yml
```

Run these commands from the repository root to build the included example. Run `uv run mkdocs serve -f examples/mkdocs.yml` to preview it. Regenerate the reference pages after changing the RDF inputs; `mkdocs serve` does not run shacl2md automatically.

For your own project, choose an output directory **inside** MkDocs' `docs_dir` and add the following to `mkdocs.yml`. The hook path is relative to `mkdocs.yml`; JavaScript and CSS paths are relative to `docs_dir`. This example uses the default `docs_dir: docs`:

```yaml
site_name: My SHACL reference
hooks:
  - docs/reference/assets/shacl2md/hook.py
markdown_extensions:
  - fenced_code
  - tables
  - footnotes
extra_javascript:
  - reference/assets/shacl2md/diagrams.js
extra_css:
  - reference/assets/shacl2md/diagrams.css
```

The generator copies its packaged browser assets and MkDocs hook to `<output_dir>/assets/shacl2md/`. Register them once in the site configuration, for either renderer. Generate the reference pages before building or serving the site so the hook file exists. 

The `on_page_content` hook can add something like the namespace table's `preview-table` wrapper after Markdown renders to HTML. 

```python
# hook.py
import re

def on_page_content(html, **kwargs):
    return re.sub(
        r"<!-- shacl2md-namespaces -->\s*(<table>.*?</table>)",
        r'<div class="preview-table">\1</div>',
        html,
        flags=re.DOTALL,
    )
```


No Jekyll includes or other diagram plugins are needed. Mermaid source uses standard fenced `mermaid` code blocks; separate JSON metadata supplies the documentation links. Enable `fenced_code` so MkDocs preserves these blocks for the initializer. The initializer handles normal page loads and content inserted during client-side navigation, and only touches shacl2md diagrams.

Pages use `<output_dir>/<graph>/<language>/index.md`. With `--version_directory`, a graph with version metadata uses `<output_dir>/<version>/<graph>/<language>/index.md`; a graph without it keeps the unversioned path. A missing title falls back to the graph name, and missing metadata is omitted. Both values of MkDocs' `use_directory_urls` are supported. Class anchors use stable identifiers derived from IRIs, independently of labels and languages.

Class documentation is grouped by connected `rdfs:subClassOf` hierarchies. Each hierarchy keeps its own Mermaid or PlantUML diagram above the class sections; unrelated classes appear under **Other classes**. The complete model diagram remains at the top of every page.

MkDocs discovers generated pages automatically. If you configure `nav` explicitly, reference the **Markdown** paths:

```yaml
nav:
  - Home: index.md
  - People: reference/1.0/people/en/index.md
  - Organizations: reference/organizations/en/index.md
```

## Ontology imports

Ontologies referenced by `owl:imports` in the SHACL shapes are loaded automatically, including their own imports. Each successfully imported ontology is loaded once per generator instance, and circular imports are supported. Imported triples enrich all named SHACL graphs.

If an ontology cannot be retrieved or parsed, the generator logs a warning containing its URI and the error, then continues with the remaining imports and documentation generation.

Pass `--no-imports` to disable automatic imports:

```sh
uv run shacl2md generate people:examples/models/people.ttl -l en -o examples/docs/reference \
  --diagram-renderer mermaid --no-imports
```

Explicit ontology inputs supplied with `--ontology_file` or the Python API's `ontology_graphs` are still included when automatic imports are disabled.

## Renderers

`--diagram-renderer plantuml` is the default. Install a PlantUML executable and its rendering prerequisites (normally Java and Graphviz), or supply a command as repeated arguments:

```sh
uv run shacl2md generate people:examples/models/people.ttl -l en -o examples/docs/reference \
  --plantuml-command java --plantuml-command=-jar --plantuml-command tools/plantuml.jar
```

The command runs without a shell from the **current working directory**. Relative executable/jar paths are resolved there, not relative to the output directory or `mkdocs.yml`. Rendering errors stop generation with a diagnostic. Nothing is downloaded at import time. The existing explicit `download-plantuml-jar` command remains available; pass its resulting jar path explicitly to use it.

PlantUML pages contain clickable inline SVG and downloads for Turtle, `.puml`, and SVG. Both renderers load svg-pan-zoom 3.5.0 from jsDelivr for pan/zoom controls, so interactive controls require browser CDN access. PlantUML's inline diagram remains visible if that library cannot load. A site's Content Security Policy must allow scripts from `https://cdn.jsdelivr.net`.

`--diagram-renderer mermaid` writes `.mmd` source and Turtle without running PlantUML, Java, Graphviz, Node.js, or a browser. The browser loads the exact [Mermaid 12.4.1 ESM distribution](https://github.com/mermaid-js/mermaid/releases/tag/mermaid%4012.4.1) from jsDelivr. Visitors need CDN access and a modern browser supporting that release. A site's Content Security Policy must allow its modules from `https://cdn.jsdelivr.net`.

`--diagram-renderer rendered-mermaid` uses the Mermaid CLI (`mmdc`) during generation and embeds the resulting SVG, while also writing the `.mmd` source and SVG downloads. The command can be overridden with repeated `--mermaid-command` arguments, for example `--mermaid-command npx --mermaid-command --yes --mermaid-command @mermaid-js/mermaid-cli`. Mermaid CLI needs Node.js and a Puppeteer-compatible browser; generation fails with a diagnostic if it is unavailable.

Browser-rendered Mermaid uses strict security mode. The initializer attaches validated internal documentation links after rendering and adds pan/zoom controls. If loading or rendering fails, the page displays an error and keeps the readable source. In this mode, SVG exists only in the browser; it is not a Mermaid build artifact.

## Python API

```python
from shacl2md import ShaclMarkdownGenerator

reference = ShaclMarkdownGenerator(
    languages=["en", "nl"],
    output_dir="examples/docs/reference",
    version_directory=True,
    crosslink_between_graphs=True,
    ontology_graphs=["examples/models/vocabulary.ttl"],
    no_imports=False,  # Set True to skip automatic owl:imports loading.
    diagram_renderer="mermaid",  # or "plantuml" (the default)
    # plantuml_command=["java", "-jar", "tools/plantuml.jar"],
)
reference.generate(
    people=["examples/models/people.ttl"],
    organizations="examples/models/organizations.ttl",
)
```

Each named graph accepts one input or a list of inputs, including `rdflib.Graph` objects. For the CLI, combine multiple files for one graph with commas: `people:models/a.ttl,models/b.ttl`. Local paths use the current working directory. RDFS inputs enrich SHACL documentation; they do not produce standalone RDFS pages.

CLI file paths support shell-style wildcards. Quote patterns so the CLI receives the wildcard, for example `--ontology_file 'models/*.ttl'` or `people:'models/*.ttl'`.

Property paths are shown as readable expressions, including sequences, alternatives, inverse paths, and repetition. Their anchors remain stable across languages, namespace prefixes, and repeated builds. Malformed paths fail with an error. Turtle snippets require simple property IRIs and reject complex paths.

Options for languages, ontology inputs, validation, version directories, crosslinking, and excluded graphs are available. `ShaclSnippetGenerator` is available from `shacl2md.generator` and `shacl2md`. Both generators accept `no_imports=True` to disable automatic ontology imports.

> [!NOTE]
> The library used to work for Jekyll, hence options `jekyll_parent_page`, `jekyll_layout`, and `jekyll_nav_order` remain accepted for compatibility but no longer add Jekyll front matter to generated pages. 

Run `shacl2md generate --help` for all CLI options.

## Docker

The included image packages the Python environment, Mermaid CLI with Chromium, PlantUML with Java, and Graphviz. Build it from the repository root:

```sh
docker build -t shacl2md .
```

Run generation against files in the current directory by mounting the repository at `/workspace`:

```sh
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/workspace" -w /workspace shacl2md \
  generate people:examples/models/people.ttl \
  -l en -o examples/docs/reference \
  --diagram-renderer rendered-mermaid
```

The same image supports the default PlantUML renderer; use `--diagram-renderer plantuml` when generating those SVGs. The container uses the Debian Chromium executable for Mermaid CLI and passes the flags required to run it in a container.

## Verification

```sh
uv sync
uv run pytest -q
uv build --wheel
```

The normal suite builds strict MkDocs sites for both URL modes and versioned/unversioned output, tests CLI/API generation without PlantUML, and checks metadata, multilingual content, enrichment, internal links, and failure diagnostics.

To include real PlantUML and browser smoke tests, set these environment variables before running pytest:

```sh
export PLANTUML_TEST_COMMAND='["java", "-jar", "/absolute/path/to/plantuml.jar"]'
export SHACL2MD_BROWSER='/absolute/path/to/chromium-or-chrome'
uv run pytest -q
```

Browser tests use Playwright with the specified executable and require access to jsDelivr. Test tooling is optional and is not required for Mermaid generation or MkDocs builds. No GitHub Actions workflows are installed.
