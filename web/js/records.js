// Saved file sources and field bindings. One source provides the records;
// other sources can supply values by looking up an explicitly matched key.
export const LEGACY_SOURCE = 'legacy';

export function sourcesOf(label) {
  if (label.dataSources) return label.dataSources;
  return label.data ? [{ id: LEGACY_SOURCE, ...label.data }] : [];
}

export function migrateSources(label) {
  if (!label.data) return;
  label.dataSources = sourcesOf(label);
  delete label.data;
}

export function primarySource(label, id = label.primarySource) {
  const sources = sourcesOf(label);
  return sources.find((s) => s.id === id) || sources[0];
}

export function joinFor(label, main, lookup) {
  return (label.dataJoins || []).find((join) => join.main === main && join.lookup === lookup);
}

export function dataBindings(label) {
  const legacy = sourcesOf(label).find((s) => s.id === LEGACY_SOURCE);
  const reserved = new Set((label.variables || []).map((v) => v.name));
  const explicit = label.dataFields || [];
  for (const field of explicit) reserved.add(field.name);
  return [...explicit, ...(legacy?.columns || []).filter((name) => !reserved.has(name))
    .map((name) => ({ name, source: LEGACY_SOURCE, column: name, implicit: true }))];
}

export function sourceName(source) {
  return source?.filename ? source.filename + (source.sheet ? ' / ' + source.sheet : '') : '';
}

export function dataRecordReader(label, main, usedNames) {
  const sources = sourcesOf(label);
  const lookups = new Map();
  const fields = dataBindings(label).filter((field) => usedNames.has(field.name)).map((field) => {
    const source = sources.find((s) => s.id === field.source);
    const col = source?.columns.indexOf(field.column) ?? -1;
    if (col >= 0 && source.id !== main?.id && !lookups.has(source.id)) {
      const join = joinFor(label, main?.id, source.id);
      const left = main?.columns.indexOf(join?.left) ?? -1;
      const right = source.columns.indexOf(join?.right);
      const index = new Map();
      if (left >= 0 && right >= 0) {
        for (const row of source.rows) {
          const key = row[right];
          if (key) index.set(key, index.has(key) ? null : row);
        }
      }
      lookups.set(source.id, { left, right, index });
    }
    return { ...field, source, col };
  });

  const read = (rowIndex, values, issues) => {
    const row = main?.rows[rowIndex];
    const matches = new Map();
    for (const [id, { left, right, index }] of lookups) {
      const key = row?.[left];
      const match = index.get(key);
      const issue = left < 0 || right < 0 ? 'noJoin' : match === null ? 'duplicate' : !match ? 'noMatch' : null;
      matches.set(id, { key, match, issue });
    }
    for (const { name, source, column, col } of fields) {
      const lookup = matches.get(source?.id);
      values[name] = (source?.id === main?.id ? row : lookup?.match)?.[col] ?? '';
      const issue = col < 0 ? 'missingColumn' : lookup?.issue;
      if (issue && issues) issues.push({ issue, name, source: sourceName(source), column, key: lookup?.key ?? '' });
    }
  };
  return { read, hasFields: !!fields.length };
}
