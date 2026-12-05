// Run the same product interactions as pytest, with optional Node coverage.
const test = require('node:test');
const path = require('node:path');
const { runInteractionCase, interactionCases } = require('./web_ui_interactions_harness.js');

const app = path.resolve(__dirname, '../src/textforensics/web_ui/static/app.js');
for (const name of interactionCases) {
    test(name, () => runInteractionCase(app, name));
}
