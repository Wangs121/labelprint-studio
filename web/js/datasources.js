import { S, changed, snapshot } from './state.js';
import { api, confirmBox, dialog, fileToBase64, formatDateTime, h, pickFiles, toast, uid, usedVariableNames } from './util.js';
import { dataBindings, joinFor, LEGACY_SOURCE, primarySource, sourceName, sourcesOf } from './records.js';
import { t } from './i18n.js';

const accept = '.xlsx,.csv,.txt';
const handles = new Map();

async function handleStore(mode, run) {
  const db = await new Promise((resolve, reject) => {
    const req = indexedDB.open('ls-source-files', 1);
    req.onupgradeneeded = () => req.result.createObjectStore('files');
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('files', mode);
      const req = run(tx.objectStore('files'));
      tx.oncomplete = () => resolve(req.result);
      tx.onabort = () => reject(tx.error);
      tx.onerror = () => reject(tx.error);
    });
  } finally { db.close(); }
}

export async function readTable(file, { sheet, encoding, withSheets = false, isCurrent = () => true } = {}) {
  const data = await fileToBase64(file);
  const load = (encoding) => api('/api/table', { filename: file.name, data, sheet, withSheets, encoding });
  const result = await load();
  if (!result.encodingChoices?.length) return result;
  if (!isCurrent()) return null;
  if (result.encodingChoices.some((choice) => choice.encoding === encoding)) return load(encoding);

  let selected = '';
  const sample = h('pre', { class: 'data-encoding-preview', dir: 'auto', hidden: true });
  const select = selectField(t('data.encoding'), [['', t('data.chooseEncoding')],
    ...result.encodingChoices.map((choice) => [choice.encoding, choice.encoding === 'cp1256' ? 'Windows-1256' : choice.encoding.toUpperCase()])],
  '', (value) => {
    selected = value;
    sample.textContent = result.encodingChoices.find((choice) => choice.encoding === value)?.sample || '';
    sample.hidden = !selected;
  });
  const choice = await dialog({ title: file.name, body: h('div', {}, h('p', {}, t('data.encodingPreview')), select, sample),
    buttons: [{ label: t('common.ok'), value: () => selected, primary: true, validate: () => !!selected },
      { label: t('common.cancel'), value: null }],
  });
  return choice && isCurrent() ? load(choice) : null;
}

async function chooseFiles(multiple) {
  if (window.showOpenFilePicker) {
    try {
      const picked = await window.showOpenFilePicker({ multiple, types: [
        { description: 'Excel', accept: { 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'] } },
        { description: 'CSV / TSV', accept: { 'text/csv': ['.csv'], 'text/plain': ['.txt'] } },
      ] });
      return await Promise.all(picked.map(async (handle) => ({ file: await handle.getFile(), handle })));
    } catch (err) {
      if (err.name === 'AbortError') return [];
      if (err.name !== 'SecurityError' && err.name !== 'NotAllowedError') throw err;
    }
  }
  return (await pickFiles({ accept, multiple })).map((file) => ({ file }));
}

export const displaySource = (source) => sourceName(source) || (source?.id === LEGACY_SOURCE ? t('data.legacy') : t('data.missingSource'));

export function selectField(label, values, current, onChange) {
  const input = h('select', { class: 'inp', onchange: (event) => onChange(event.target.value) },
    ...values.map(([value, title]) => h('option', { value, selected: value === current }, title)));
  return h('label', { class: 'field' }, h('span', {}, label), input);
}

const button = (label, onclick, css = '', disabled = false) => h('button', { type: 'button', class: 'btn ' + css, onclick, disabled }, label);

export function issueText(issue) {
  const keys = { missingColumn: 'data.missingColumn', noJoin: 'data.noJoin', noMatch: 'data.noMatch', duplicate: 'data.duplicate' };
  return t(keys[issue.issue], { ...issue, source: issue.source || t('data.missingSource'), key: issue.key || '—' });
}

export function createDataSourcesPanel(doc) {
  const body = h('div', { class: 'data-manager' });
  let busy = false;
  let notice = '';
  let active = true;
  let selectedId = primarySource(doc)?.id;
  const isCurrent = () => active && S.doc === doc;
  // Read stored handles before the Refresh click so permission can be requested within its user gesture.
  const labelKey = doc.uid || S.path;
  // Unscoped handles may already have been replaced by another label. Reconnect them explicitly.
  const handleKey = (id) => labelKey + ':' + id;
  for (const source of sourcesOf(doc)) {
    const key = handleKey(source.id);
    if (!handles.has(key)) handleStore('readonly', (store) => store.get(key)).then((handle) => {
      if (handle && !handles.has(key)) handles.set(key, handle);
    }).catch(() => {});
  }

  function update(fn) {
    if (!isCurrent()) return false;
    snapshot();
    fn();
    changed('sources');
    return true;
  }

  async function commit(file, handle, source, sheet, allowChoose = false, encoding = undefined) {
    if (!isCurrent()) return;
    let result = await readTable(file, { sheet, encoding, withSheets: true, isCurrent });
    if (!result || !isCurrent()) return;
    if (result.sheets?.length > 1 && (allowChoose || !result.sheet)) {
      let selected = result.sheet || result.sheets[0];
      const pick = await dialog({ title: file.name,
        body: selectField(t('data.sheet'), result.sheets.map((name) => [name, name]), selected, (value) => { selected = value; }),
        buttons: [{ label: t('common.ok'), value: true, primary: true }, { label: t('common.cancel'), value: null }],
      });
      if (!pick || !isCurrent()) return;
      if (selected !== result.sheet) {
        result = await readTable(file, { sheet: selected, withSheets: true, isCurrent });
        if (!result || !isCurrent()) return;
      }
    }
    if (result.sheets?.length && !result.sheet) throw new Error(t('data.reconnect'));
    if (!result.columns.length && !source) throw new Error(t('vars.tableEmpty'));
    const next = { id: source?.id || uid(), filename: file.name, sheet: result.sheet, sheets: result.sheets, encoding: result.encoding,
      columns: result.columns, rows: result.rows, refreshed: new Date().toISOString() };
    if (!update(() => {
      // Turn old column placeholders into explicit bindings before changing legacy headers.
      if (source?.id === LEGACY_SOURCE) {
        const names = usedVariableNames(doc, true);
        doc.dataFields = [...(doc.dataFields || []), ...dataBindings(doc).filter((f) => f.implicit && names.has(f.name))
          .map(({ name, source: id, column }) => ({ name, source: id, column }))];
      }
      doc.dataSources = source ? sourcesOf(doc).map((s) => s.id === source.id ? next : s) : [...sourcesOf(doc), next];
      delete doc.data;
      doc.primarySource ||= next.id;
    })) return;
    selectedId = next.id;
    if (handle) {
      const key = handleKey(next.id);
      handles.set(key, handle);
      handleStore('readwrite', (store) => store.put(handle, key)).catch(() => {});
    } else {
      const key = handleKey(next.id);
      handles.delete(key);
      handleStore('readwrite', (store) => store.delete(key)).catch(() => {});
    }
    notice = t('data.loaded', { name: displaySource(next), n: next.rows.length });
    if (source) {
      const missing = source.columns.filter((column) => !next.columns.includes(column));
      if (missing.length) notice += ' ' + t('data.columnsRemoved', { columns: missing.join(t('common.listSep')) });
    }
  }

  async function run(fn) {
    if (busy) return;
    busy = true;
    // Start the picker or permission request before drawing the busy state.
    try { const work = fn(); draw(); await work; }
    catch (err) { if (isCurrent()) { notice = err.message; toast(err.message, 'error'); } }
    finally { busy = false; if (isCurrent()) draw(); }
  }

  const locate = (source) => run(async () => {
    const [selection] = await chooseFiles(false);
    if (selection) await commit(selection.file, selection.handle, source, source.sheet, selection.file.name !== source.filename || !source.sheet);
  });

  const refresh = (source, sheet = source.sheet) => run(async () => {
    const handle = handles.get(handleKey(source.id));
    if (handle) {
      let file;
      try {
        if ((await handle.requestPermission({ mode: 'read' })) === 'granted') file = await handle.getFile();
      } catch { /* The original file or its permission is no longer available. */ }
      if (file) { await commit(file, handle, source, sheet, false, source.encoding); return; }
      notice = t('data.reconnect');
      return;
    }
    const [selection] = await chooseFiles(false);
    if (selection) {
      const encoding = selection.file.name === source.filename ? source.encoding : undefined;
      await commit(selection.file, selection.handle, source, sheet, false, encoding);
    }
  });

  function configureJoin(main, source, key, value) {
    const join = { ...joinFor(doc, main.id, source.id), main: main.id, lookup: source.id, [key]: value };
    update(() => { doc.dataJoins = [...(doc.dataJoins || []).filter((j) => j.main !== main.id || j.lookup !== source.id), join]; });
    draw();
  }

  function joinFields(main, source) {
    if (!main || main.id === source.id) return null;
    const join = joinFor(doc, main.id, source.id);
    const selector = (table, key) => {
      const current = join?.[key] || '';
      const options = [['', t('data.chooseColumn')], ...table.columns.map((name) => [name, name])];
      if (current && !table.columns.includes(current)) options.push([current, current + ' ⚠']);
      return selectField(t(key === 'left' ? 'data.mainKey' : 'data.lookupKey'), options, current,
        (value) => configureJoin(main, source, key, value));
    };
    return h('div', { class: 'prow data-match' }, selector(main, 'left'), selector(source, 'right'));
  }

  async function remove(source) {
    if (!(await confirmBox(t('data.remove'), t('data.removePrompt', { name: displaySource(source) }), t('data.remove'), true))) return;
    update(() => {
      if (source.id === LEGACY_SOURCE) {
        doc.dataFields = [...(doc.dataFields || []), ...dataBindings(doc).filter((f) => f.implicit)
          .map(({ name, source: id, column }) => ({ name, source: id, column }))];
      }
      doc.dataSources = sourcesOf(doc).filter((s) => s.id !== source.id);
      doc.dataJoins = (doc.dataJoins || []).filter((j) => j.main !== source.id && j.lookup !== source.id);
      doc.primarySource = primarySource(doc)?.id;
    });
    draw();
  }

  function draw() {
    const main = primarySource(doc);
    const sources = sourcesOf(doc);
    const source = sources.find((item) => item.id === selectedId) || main;
    selectedId = source?.id;
    const add = () => run(async () => {
      for (const { file, handle } of await chooseFiles(true)) {
        if (!isCurrent()) break;
        try { await commit(file, handle, null, null, true); }
        catch (err) { if (isCurrent()) toast(t('data.loadFailed', { name: file.name, error: err.message }), 'error'); }
      }
    });
    const list = h('div', { class: 'data-source-list' }, ...sources.map((item) => h('button', {
      type: 'button', class: 'data-list-item', 'aria-pressed': String(item === source), disabled: busy,
      onclick: () => { selectedId = item.id; draw(); body.querySelector('.data-list-item[aria-pressed="true"]')?.focus(); },
    }, h('strong', { dir: 'auto' }, item.filename || displaySource(item)),
    h('span', { class: 'muted' }, item === main ? t('data.primary') : t('data.rowCount', { n: item.rows.length })))));
    const controls = source ? h('div', { class: 'data-source-settings' },
      source.sheets?.length > 1 ? selectField(t('data.sheet'), source.sheets.map((name) => [name, name]), source.sheet,
        (sheet) => refresh(source, sheet)) : null,
      joinFields(main, source)) : null;
    const preview = source ? h('div', { class: 'data-preview' },
      h('table', { class: 'tbl', 'aria-label': t('data.preview') },
        h('thead', {}, h('tr', {}, ...source.columns.map((column) => h('th', { scope: 'col', dir: 'auto' }, column)))),
        h('tbody', {}, ...source.rows.slice(0, 5).map((row) => h('tr', {},
          ...source.columns.map((_, index) => h('td', { dir: 'auto' }, row[index] ?? ''))))))) : null;

    body.replaceChildren(
      h('div', { class: 'data-notice muted', role: 'status' }, busy ? t('data.loading') : notice),
      h('div', { class: 'data-manager-grid' },
        h('div', { class: 'data-source-nav' }, button(t('data.add'), add, 'btn-primary', busy), list),
        source ? h('section', { class: 'data-source-detail', 'aria-label': displaySource(source) },
          h('div', { class: 'data-source-head' }, h('h3', { dir: 'auto' }, displaySource(source)),
            h('span', { class: 'data-count' }, t('data.rowCount', { n: source.rows.length }))),
          h('div', { class: 'muted' }, t('data.refreshed', { when: source.refreshed ? formatDateTime(source.refreshed) : '—' })),
          h('div', { class: 'btn-row wrap data-source-actions' },
            button(t('data.refresh'), () => refresh(source), '', busy),
            button(t('data.locate'), () => locate(source), 'btn-ghost', busy),
            source !== main ? button(t('data.makePrimary'), () => {
              update(() => { doc.primarySource = source.id; }); draw();
            }, 'btn-ghost', busy) : null,
            button(t('data.remove'), () => remove(source), 'btn-ghost danger', busy)),
          controls, preview,
          !source.rows.length ? h('p', { class: 'muted' }, t('vars.tableEmpty')) : null,
          source.rows.length > 5 ? h('div', { class: 'muted' }, t('data.previewRows', { n: 5 })) : null)
          : h('p', { class: 'data-source-empty muted' }, t('data.empty'))));
    if (busy) body.querySelectorAll('select').forEach((select) => { select.disabled = true; });
  }

  draw();
  return { body, dispose() { active = false; } };
}
