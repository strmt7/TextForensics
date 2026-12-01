// Run the shipped app.js with a minimal DOM and controllable requests.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');

const app = readFileSync(process.argv[2], 'utf8');
const makeElement = () => ({
    value: '',
    dataset: {},
    classList: { add() {}, remove() {}, toggle() {} },
    setAttribute() {},
    focus() {},
});

const sandbox = {
    AbortController,
    assert,
    performance,
    document: {
        getElementById: makeElement,
        querySelector: makeElement,
        createElement() {
            return {
                set textContent(value) {
                    this.innerHTML = String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
                },
            };
        },
        addEventListener() {},
    },
    window: { addEventListener() {} },
    async fetch(url, { signal }) {
        if (url === '/api/history/evicted') {
            return { ok: false, status: 404, json: async () => ({ error: 'Analysis not found' }) };
        }
        return new Promise((_, reject) => {
            signal.addEventListener('abort', () => reject(signal.reason), { once: true });
        });
    },
};

const cases = {
    'history-cancellation': `
    const listing = loadServerHistory();
    assert.equal(elements.historyStatus.textContent, 'Loading server history…');
    handleClear();
    await listing;
    assert.equal(elements.historyStatus.textContent, '');

    const opening = loadHistoryItemById('waiting');
    assert.equal(elements.historyStatus.textContent, 'Opening analysis…');
    handleClear();
    await opening;
    assert.equal(elements.historyStatus.textContent, '');

    const retry = loadServerHistory();
    elements.textInput.value = 'Draft text';
    const analysis = handleAnalyze();
    await retry;
    assert.equal(elements.historyStatus.textContent, '');
    assert.equal(elements.pendingTitle.textContent, 'Analyzing text');
    assert.equal(elements.analyzeBtn.disabled, true);

    await loadHistoryItemById('evicted');
    await analysis;
    assert.equal(elements.historyStatus.textContent, 'Analysis not found');
    assert.equal(elements.pendingTitle.textContent, 'Ready to analyze');
    assert.equal(elements.analyzeBtn.disabled, false);
    assert.equal(elements.textInput.value, 'Draft text');
`,
    'comparison-selection': `
    const text = 'Repeat the same text';
    const bundle = { input: { word_count: 4 }, consensus: { verdict: 'abstain' } };
    const stored = id => ({ id, word_count: 4, verdict: 'abstain', content_sha256: 'same content hash' });
    addToHistory(bundle, text, null, 'first');
    state.historySource = 'server';
    state.serverHistory = [stored('first')];
    assert.deepEqual(comparisonChoices(), []);
    renderServerHistory();
    assert.match(elements.historyList.innerHTML, /data-id="first" aria-current="true"/);

    addToHistory(bundle, text, null, 'second');
    state.serverHistory.unshift(stored('second'));
    assert.deepEqual(comparisonChoices().map(item => item.id), ['first']);

    state.selectedHistory = { serverId: 'first' };
    showTabHistory();
    assert.deepEqual(comparisonChoices().map(item => item.id), ['2']);
    assert.match(elements.historyList.innerHTML, /data-id="1" aria-current="true"/);

    addToHistory(bundle, text);
    addToHistory(bundle, text);
    assert.deepEqual(comparisonChoices().map(item => item.id), ['3', '2', '1']);
`,
};

const testCase = process.argv[3];
assert.ok(Object.hasOwn(cases, testCase), 'Choose a browser interaction case');
const checks = vm.runInNewContext(app + '\n(async () => {\n' + cases[testCase] + '\n})()', sandbox);

checks.then(() => {
    process.stdout.write('Browser interaction checks passed.\n');
}).catch(error => {
    console.error(error);
    process.exitCode = 1;
});
