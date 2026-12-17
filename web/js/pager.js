import { h } from './util.js';
import { t } from './i18n.js';

export function pager(keys, navigate) {
  let current = 1, total = 0;
  const go = (value) => {
    const requested = Math.trunc(Number(value));
    navigate(Math.max(1, Math.min(total, requested || current)));
  };
  const previous = h('button', { type: 'button', class: 'btn pager-arrow', title: t(keys.prev),
    'aria-label': t(keys.prev), onclick: () => go(current - 1) }, '‹');
  const next = h('button', { type: 'button', class: 'btn pager-arrow', title: t(keys.next),
    'aria-label': t(keys.next), onclick: () => go(current + 1) }, '›');
  const input = h('input', { type: 'number', class: 'inp pager-number no-enter', min: 1, step: 1,
    'aria-label': t(keys.jump), title: t(keys.jump), onchange: () => go(input.value), oninput: (event) => event.stopPropagation(),
    onkeydown: (event) => { if (event.key === 'Enter') { event.preventDefault(); input.blur(); } } });
  input.addEventListener('change', (event) => event.stopPropagation());
  const count = h('span', { class: 'pager-total' });
  const node = h('div', { class: 'pager', hidden: true }, previous, input, count, next);
  return { node, update(value, length) {
    current = value;
    total = length;
    node.hidden = !length;
    input.max = length;
    if (document.activeElement !== input || Number(input.value) < 1 || Number(input.value) > length) input.value = value;
    count.textContent = '/ ' + length;
    previous.disabled = value <= 1;
    next.disabled = value >= length;
  } };
}
