// Test helper (5.16.0): the card receives its model catalog from the
// integration. Tests that render known models load the same catalog the
// integration serves, built by scripts/generate_frontend_catalog.py --json.
const {execFileSync} = require('child_process');
const path = require('path');
let cached = null;
function catalog() {
  if (!cached) {
    const root = path.resolve(__dirname, '..');
    const python = process.env.VWM_PYTHON || 'python3';
    cached = JSON.parse(execFileSync(python, ['-B', path.join(root, 'scripts/generate_frontend_catalog.py'), '--json'], {cwd: root, maxBuffer: 1 << 26}).toString());
  }
  return cached;
}
// Accepts a jsdom window, a customElements registry, or the card class.
module.exports = function preload(target) {
  const Card = typeof target === 'function' ? target
    : (target?.customElements || target)?.get?.('ha-vacuum-water-monitor');
  if (!Card || typeof Card.loadCatalog !== 'function') throw new Error('card class with loadCatalog not found');
  Card.loadCatalog(catalog());
  return Card;
};
module.exports.catalog = catalog;
