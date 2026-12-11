/* Shared by standalone MkDocs output and the future shacl2md plugin. */
(() => {
  if (window.shacl2mdDiagrams) {
    window.shacl2mdDiagrams();
    return;
  }
  const initialized = new WeakSet();
  const namespace = 'http://www.w3.org/2000/svg';
  let mermaid;
  let panZoomLibrary;
  let sequence = 0;

  function loadPanZoom() {
    panZoomLibrary ??= new Promise((resolve, reject) => {
      if (window.svgPanZoom) return resolve();
      const script = document.createElement('script');
      script.src = 'https://cdn.jsdelivr.net/npm/svg-pan-zoom@3.5.0/dist/svg-pan-zoom.min.js';
      script.onload = resolve;
      script.onerror = () => reject(new Error('Could not load svg-pan-zoom'));
      document.head.append(script);
    });
    return panZoomLibrary;
  }

  function loadMermaid() {
    mermaid ??= import('https://cdn.jsdelivr.net/npm/mermaid@12.4.1/dist/mermaid.esm.min.mjs')
      .then(({ default: api }) => {
        api.initialize({ startOnLoad: false, securityLevel: 'strict', htmlLabels: false,
          suppressErrorRendering: true });
        return api;
      });
    return mermaid;
  }

  function waitForLayout(element) {
    const hasLayout = () => {
      const { width, height } = element.getBoundingClientRect();
      return width > 0 && height > 0;
    };
    if (hasLayout()) return Promise.resolve();
    return new Promise((resolve) => {
      const observer = new ResizeObserver(() => {
        if (!hasLayout()) return;
        observer.disconnect();
        resolve();
      });
      observer.observe(element);
    });
  }

  function linkNodes(svg, links) {
    for (const [id, href] of Object.entries(links)) {
      // Only generated page paths and anchors may be attached to a node.
      if (!/^(?:#c[0-9a-f]{16}|(?:[\w.%~-]+\/)*index\.html#c[0-9a-f]{16})$/.test(href)) continue;
      const target = new URL(href, window.location.href);
      if (target.origin !== window.location.origin) continue;
      const node = svg.querySelector(`.node[id^="${svg.id}-classId-${id}-"]`);
      if (!node) continue;
      const anchor = document.createElementNS(namespace, 'a');
      anchor.setAttribute('href', href);
      anchor.setAttribute('aria-label', `Documentation for ${node.textContent.trim()}`);
      node.replaceWith(anchor);
      anchor.append(node);
    }
  }

  function decodeMermaidLabels(svg) {
    // Mermaid 12 leaves entity codes in SVG text; decode once without parsing HTML.
    for (const label of svg.querySelectorAll('text')) {
      const walker = document.createTreeWalker(label, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        node.nodeValue = node.nodeValue.replace(/&#(\d{1,7});/g, (entity, value) =>
          Number(value) <= 0x10ffff ? String.fromCodePoint(Number(value)) : entity);
      }
    }
  }

  function panZoom(svg) {
    let panned = false;
    const instance = window.svgPanZoom(svg, {
      controlIconsEnabled: true, onPan: () => { panned = true; },
    });
    svg.addEventListener('pointerdown', () => { panned = false; });
    svg.addEventListener('keydown', () => { panned = false; }, true);
    svg.addEventListener('click', (event) => {
      if (panned) event.preventDefault();
    }, true);
    const controls = [
      ['zoom-in', 'Zoom in', () => instance.zoomIn()],
      ['zoom-out', 'Zoom out', () => instance.zoomOut()],
      ['reset-pan-zoom', 'Reset', () => instance.reset()],
    ];
    for (const [id, label, action] of controls) {
      const control = svg.querySelector(`#svg-pan-zoom-${id}`);
      control.setAttribute('role', 'button');
      control.setAttribute('aria-label', label);
      control.setAttribute('tabindex', '0');
      control.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          action();
        }
      });
    }
  }

  async function render(container) {
    try {
      const canvas = container.querySelector('.shacl2md-canvas');
      const source = container.querySelector('.shacl2md-source');
      if (container.dataset.renderer === 'mermaid') {
        const api = await loadMermaid();
        const { svg } = await api.render(`shacl2md-${++sequence}`, source.textContent);
        canvas.innerHTML = svg;
        decodeMermaidLabels(canvas.querySelector('svg'));
        linkNodes(canvas.querySelector('svg'), JSON.parse(container.dataset.links));
        source.hidden = true;
      }
      await loadPanZoom();
      // svg-pan-zoom cannot recover if initialized while the page is hidden
      // during client-side navigation. Wait for the rendered canvas to lay out.
      await waitForLayout(canvas);
      panZoom(canvas.querySelector('svg'));
    } catch (error) {
      const message = document.createElement('p');
      message.className = 'shacl2md-error';
      message.setAttribute('role', 'alert');
      message.textContent = `Diagram could not be loaded or rendered: ${error.message || error}. Source is available below.`;
      container.prepend(message);
      const source = container.querySelector('.shacl2md-source');
      if (source) source.hidden = false;
    }
  }

  function initialize() {
    for (const metadata of document.querySelectorAll('script.shacl2md-links')) {
      const source = metadata.nextElementSibling;
      if (!source?.matches('pre') || !source.querySelector('code.language-mermaid')) continue;
      const container = document.createElement('div');
      container.className = 'shacl2md-diagram';
      container.dataset.renderer = 'mermaid';
      container.dataset.links = metadata.textContent;
      const canvas = document.createElement('div');
      canvas.className = 'shacl2md-canvas';
      source.classList.add('shacl2md-source');
      metadata.replaceWith(container);
      container.append(canvas, source);
    }
    for (const container of document.querySelectorAll('.shacl2md-diagram')) {
      if (initialized.has(container)) continue;
      initialized.add(container);
      render(container);
    }
  }
  window.shacl2mdDiagrams = initialize;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initialize);
  else initialize();
  new MutationObserver(initialize).observe(document.documentElement, { childList: true, subtree: true });
})();
