// Ask before any button with data-confirm submits; works with or without htmx.
// Loaded once from <head>, so htmx page swaps don't register it again.
document.addEventListener('click', function (e) {
  var btn = e.target.closest('[data-confirm]');
  if (btn && !window.confirm(btn.dataset.confirm)) { e.preventDefault(); e.stopImmediatePropagation(); }
}, true);
