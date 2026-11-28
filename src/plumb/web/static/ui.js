// Page behaviour shared by every page. Loaded once from <head>, so htmx page swaps
// don't register these listeners again.

// After an action, move focus to its outcome (results, Undo notice) so screen readers read it.
function focusOutcome() {
  var el = document.querySelector('[data-focus-on-load]');
  if (el) el.focus();
}
document.addEventListener('DOMContentLoaded', focusOutcome);
document.addEventListener('htmx:afterSettle', function (e) {
  var instances = document.getElementById('instances');
  var status = document.getElementById('check-status');
  if (instances && status && e.detail.target.id === 'instances') {  // outerHTML: target is the old node
    // the Dashboard's Check swapped only the Instance cards: say how it ended, return focus
    var summary = instances.querySelector('[data-summary]');
    status.textContent = 'Check finished. ' + (summary ? summary.textContent : '');
    var btn = document.querySelector('.check-form button');
    if (btn) btn.focus();
    return;
  }
  focusOutcome();
});

// An Undo review closes with its Cancel button or Esc, and focus goes back to its Undo button.
function closeUndo(details) {
  details.open = false;
  details.querySelector('summary').focus();
}
document.addEventListener('click', function (e) {
  var cancel = e.target.closest('.undo .cancel, .manage .cancel');
  if (cancel) closeUndo(cancel.closest('details'));
});

// Esc closes an open review wherever focus is (Revert/Promote's Cancel returns focus to its opener).
document.addEventListener('keydown', function (e) {
  if (e.key !== 'Escape') return;
  var undo = document.querySelector('details.undo[open], details.manage[open]');
  if (undo) return closeUndo(undo);
  var box = document.querySelector('.drift-form .review:not([hidden])');
  if (box) box.querySelector('.cancel').click();
});

// Add and Edit on the Instance cards: a changed Instance must pass Test connection again before
// Save, and the name follows the URL until someone types one.
function instanceSaveState(form) {
  form.querySelector('[data-save]').disabled = !form.querySelector('[data-passed]');
}
document.addEventListener('input', function (e) {
  var form = e.target.closest('.instance-form');
  if (!form) return;
  form.querySelector('.setup-result').innerHTML = '';
  var name = form.querySelector('[name^="name-"]');
  if (e.target.name.indexOf('url-') === 0 && !name.dataset.edited) {
    try { name.value = new URL(e.target.value).host; } catch (err) { name.value = ''; }
  }
  if (e.target === name) name.dataset.edited = '1';
  instanceSaveState(form);
});
document.addEventListener('htmx:afterSwap', function (e) {
  var form = e.detail.target.closest && e.detail.target.closest('.instance-form');
  if (form) instanceSaveState(form);
});
