// Minimal offline renderer for the .dc.html mock templates (screenshot use only).
// Replaces support.js (which needs React from unpkg). Re-renders the whole tree on setState.
(function () {
  const P = new URLSearchParams(location.search);
  const cfg = JSON.parse(P.get('cfg') || '{}');
  if (cfg.noTimers !== false) { window.setInterval = () => 0; }
  window.React = { createRef: () => ({ current: null }) };
  let logic, tpl, root, pending = false;
  class DCLogic {
    constructor(props) { this.props = props || {}; this.state = {}; }
    setState(u, cb) { const p = typeof u === 'function' ? u(this.state) : u; this.state = { ...this.state, ...p }; schedule(); if (cb) setTimeout(cb); }
    forceUpdate() { schedule(); }
    componentDidMount() {} componentDidUpdate() {} componentWillUnmount() {}
    renderVals() { return {}; }
  }
  function schedule() { if (pending) return; pending = true; Promise.resolve().then(() => { pending = false; render(); }); }
  function get(scope, path) {
    path = path.trim();
    if (path === 'true') return true; if (path === 'false') return false;
    if (/^-?\d/.test(path)) return Number(path);
    let v = scope; for (const k of path.split('.')) { if (v == null) return undefined; v = v[k]; } return v;
  }
  const HOLE = /\{\{([^}]*)\}\}/g, ONE = /^\s*\{\{([^}]*)\}\}\s*$/;
  const interp = (s, scope) => s.replace(HOLE, (m, p) => { const v = get(scope, p); return v == null || v === false ? '' : String(v); });
  const EV = { onclick: 'click', ondoubleclick: 'dblclick', oncontextmenu: 'contextmenu', onmouseenter: 'mouseenter', onmouseleave: 'mouseleave',
    onchange: 'input', oninput: 'input', onfocus: 'focus', onblur: 'blur', ondragstart: 'dragstart', ondragover: 'dragover', ondrop: 'drop', ondragend: 'dragend', onmousedown: 'mousedown', onkeydown: 'keydown' };
  const pseudo = new Map(); let sheet;
  function pseudoClass(kind, css) {
    const key = kind + '|' + css; if (pseudo.has(key)) return pseudo.get(key);
    const cls = 'dcp' + pseudo.size; pseudo.set(key, cls);
    const decl = css.split(';').filter(x => x.trim()).map(x => x + ' !important').join(';');
    sheet.insertRule('.' + cls + ':' + kind + '{' + decl + '}', sheet.cssRules.length);
    return cls;
  }
  function renderNode(n, scope, out) {
    if (n.nodeType === 3) { out.push(document.createTextNode(interp(n.nodeValue, scope))); return; }
    if (n.nodeType !== 1) return;
    const tag = n.localName;
    if (tag === 'sc-if') { if (get(scope, n.getAttribute('value').match(ONE)[1])) for (const c of n.childNodes) renderNode(c, scope, out); return; }
    if (tag === 'sc-for') {
      const list = get(scope, n.getAttribute('list').match(ONE)[1]) || [], as = n.getAttribute('as');
      list.forEach(item => { const s2 = Object.create(scope); s2[as] = item; for (const c of n.childNodes) renderNode(c, s2, out); }); return;
    }
    if (tag === 'helmet' || tag === 'script') return;
    const el = n.namespaceURI === 'http://www.w3.org/1999/xhtml' ? document.createElement(tag) : document.createElementNS(n.namespaceURI, tag);
    let val = null; const classes = [];
    for (const a of n.attributes) {
      const name = a.name, raw = a.value;
      if (name.startsWith('hint-')) continue;
      if (EV[name]) { const m = raw.match(ONE); const fn = m && get(scope, m[1]); if (typeof fn === 'function') el.addEventListener(EV[name], fn); continue; }
      if (name === 'ref') { const m = raw.match(ONE); const r = m && get(scope, m[1]); if (r && typeof r === 'object') r.current = el; continue; }
      if (name === 'style-hover' || name === 'style-focus' || name === 'style-active') { classes.push(pseudoClass(name.slice(6), interp(raw, scope))); continue; }
      const m = raw.match(ONE);
      if (m) { const v = get(scope, m[1]); if (v === false || v == null) continue; if (v === true) { el.setAttribute(name, ''); continue; } }
      if (name === 'value') { val = interp(raw, scope); continue; }
      el.setAttribute(name, interp(raw, scope));
    }
    if (classes.length) el.setAttribute('class', ((el.getAttribute('class') || '') + ' ' + classes.join(' ')).trim());
    const kids = []; for (const c of n.childNodes) renderNode(c, scope, kids);
    for (const k of kids) el.appendChild(k);
    if (val !== null) el.value = val;
    out.push(el);
  }
  function render() {
    const vals = Object.assign({}, logic.props, logic.renderVals());
    const out = []; for (const c of tpl.childNodes) renderNode(c, vals, out);
    root.replaceChildren(...out);
  }
  document.addEventListener('DOMContentLoaded', () => {
    const st = document.createElement('style'); document.head.appendChild(st); sheet = st.sheet;
    const xdc = document.querySelector('x-dc');
    const helmet = xdc.querySelector('helmet');
    if (helmet) for (const s of helmet.querySelectorAll('style')) document.head.appendChild(s.cloneNode(true));
    tpl = xdc; xdc.remove();
    const sc = document.querySelector('script[data-dc-script]');
    const meta = JSON.parse(sc.getAttribute('data-props') || '{}'); const props = {};
    for (const k in meta) props[k] = meta[k].default;
    Object.assign(props, cfg.props || {});
    const Comp = new Function('DCLogic', 'StreamableLogic', 'React', sc.textContent + '\n;return Component;')(DCLogic, DCLogic, window.React);
    logic = new Comp(props);
    logic.state = { ...logic.state, ...(cfg.state || {}) };
    root = document.createElement('div'); document.body.appendChild(root);
    render();
    try { logic.componentDidMount(); } catch (e) { console.error(e); }
    if (cfg.eval) { try { new Function('L', cfg.eval)(logic); } catch (e) { console.error(e); document.title = 'ERR ' + e; } }
    render();
    document.title = (document.title.startsWith('ERR') ? document.title : 'READY');
  });
})();
