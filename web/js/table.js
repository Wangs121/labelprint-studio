import { h } from './util.js';

export const MAX_TRACKS = 50;

export function tableCountInput(value) {
  return h('input', { class: 'inp', type: 'number', min: 1, max: MAX_TRACKS, step: 1, required: true, value });
}

// Tracks hold relative sizes, so resizing the table scales all its tracks.
export function trackSizes(tracks, total) {
  const sum = tracks.reduce((amount, track) => amount + track, 0);
  return tracks.map((track) => total * track / sum);
}

export function newCell(id, font) {
  return { id, type: 'text', html: '', font: font || 'Tahoma', size: 10, color: '#000000',
    align: 'center', valign: 'middle', dir: 'auto', pad: [0, 0.35, 0, 0.35], wrap: true };
}

export function getTableCell(table, selection) {
  if (selection?.tableId !== table.id) return null;
  return table.cells[selection.row]?.[selection.column] || null;
}

// Keep the footprint and the relative sizes of the surviving tracks.
export function resizeTable(table, rowCount, columnCount, makeCell) {
  const resizeTracks = (tracks, count) => Array.from({ length: count }, (_, index) => tracks[index] ?? tracks.at(-1));
  table.rows = resizeTracks(table.rows, rowCount);
  table.columns = resizeTracks(table.columns, columnCount);
  table.cells = Array.from({ length: rowCount }, (_, row) =>
    Array.from({ length: columnCount }, (_, column) => table.cells[row]?.[column] ?? makeCell()));
}
