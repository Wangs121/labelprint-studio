import { h } from './util.js';
import { isRTL } from './i18n.js';

let dismiss;

export function showMenu(items, { label, anchor, point, focusFrom = document.activeElement, context = false } = {}) {
  dismiss?.();
  const menu = h('div', { class: 'menu app-menu' + (context ? ' context-menu' : ''), role: 'menu', 'aria-label': label });
  const listeners = new AbortController();
  const capture = { capture: true, signal: listeners.signal };
  const restore = () => { if (focusFrom?.isConnected) focusFrom.focus({ preventScroll: true }); };
  const close = (returnFocus = false) => {
    listeners.abort();
    menu.remove();
    dismiss = null;
    if (returnFocus) restore();
  };
  dismiss = close;
  for (const item of items) {
    if (item === '-') {
      menu.append(h('div', { class: 'menu-sep', role: 'separator' }));
      continue;
    }
    menu.append(h('button', {
      type: 'button', role: item.checked === undefined ? 'menuitem' : 'menuitemcheckbox', tabindex: -1,
      'aria-checked': item.checked === undefined ? null : String(item.checked), disabled: item.disabled,
      class: 'menu-item' + (item.danger ? ' danger' : ''),
      onmousedown: (event) => event.preventDefault(),
      onclick: () => { close(true); item.fn(); },
    }, item.checked === undefined ? null : h('span', { class: 'menu-check', 'aria-hidden': 'true' }, item.checked ? '✓' : ''),
    h('span', { class: 'menu-label', dir: 'auto' }, item.label),
    item.shortcut ? h('kbd', { dir: 'ltr', 'aria-hidden': 'true' }, item.shortcut) : null));
  }
  document.body.append(menu);
  menu.tabIndex = -1;
  const rect = anchor?.getBoundingClientRect();
  const { width, height } = menu.getBoundingClientRect();
  const x = point ? point.x : isRTL() ? rect.left : rect.right - width;
  const y = point ? point.y : rect.bottom + 4;
  menu.style.left = Math.max(4, Math.min(x, innerWidth - width - 4)) + 'px';
  menu.style.top = Math.max(4, Math.min(y, innerHeight - height - 4)) + 'px';
  const enabled = [...menu.querySelectorAll('button:enabled')];
  (enabled[0] || menu).focus({ preventScroll: true });

  const outside = (event) => { if (!menu.contains(event.target)) close(); };
  document.addEventListener('pointerdown', outside, capture);
  document.addEventListener('focusin', outside, capture);
  window.addEventListener('resize', () => close(true), capture);
  menu.addEventListener('keydown', (event) => {
    event.stopPropagation();
    if (event.key === 'Escape' || event.key === 'Tab') {
      if (event.key === 'Escape') event.preventDefault();
      close(true);
      return;
    }
    const current = enabled.indexOf(document.activeElement);
    const positions = { ArrowDown: (current + 1) % enabled.length,
      ArrowUp: (current - 1 + enabled.length) % enabled.length, Home: 0, End: enabled.length - 1 };
    if (!Object.hasOwn(positions, event.key)) return;
    event.preventDefault();
    enabled[positions[event.key]]?.focus();
  });
}

export function contextPosition(event, target) {
  if (event.button === 2 || event.clientX || event.clientY) return { x: event.clientX, y: event.clientY };
  const rect = target.getBoundingClientRect();
  return { x: isRTL() ? rect.right : rect.left, y: rect.bottom };
}
