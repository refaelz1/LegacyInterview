const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const read = (file) => fs.readFileSync(path.join(__dirname, file), 'utf8');

test('production launchers target the FastAPI application', () => {
  assert.match(read('app.py'), /^from backend\.app import app$/m);
  assert.match(read('app.py'), /uvicorn\.run\(app, host="0\.0\.0\.0", port=int\(os\.environ\.get\("PORT", "7860"\)\)\)/);
  for (const file of ['Procfile', 'start.sh', 'start_render.sh']) {
    assert.match(read(file), /uvicorn backend\.app:app --host 0\.0\.0\.0 --port/);
    assert.doesNotMatch(read(file), /python (?:app|main|student_interface)\.py/);
  }
});