// Run the shipped app.js with a minimal DOM and controllable requests.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');

const app = readFileSync(process.argv[2], 'utf8');
const testCase = process.argv[3];
const makeElement = () => ({
    value: '',
    dataset: {},
    listeners: {},
    classList: { add() {}, remove() {}, toggle() {} },
    addEventListener(type, listener) { this.listeners[type] = listener; },
    setAttribute() {},
    focus() {},
    showModal() {},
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

if (testCase === 'submitted-text-identity') {
    sandbox.fetch = () => new Promise(resolve => {
        sandbox.completeAnalysis = data => resolve({ ok: true, json: async () => ({ success: true, data }) });
    });
}

if (testCase === 'declared-conditions') {
    const bundle = request => ({
        input: { word_count: 2 },
        input_conditions: { declared: { values: request.declared_conditions || {} } },
        consensus: { verdict: 'abstain' },
        trust_map: { overall: 'insufficient' },
    });
    sandbox.fetch = async (_, options) => {
        sandbox.batch = JSON.parse(options.body);
        return { ok: true, json: async () => ({ success: true, data: bundle(sandbox.batch) }) };
    };
    sandbox.window.location = { protocol: 'http:', host: 'localhost' };
    sandbox.WebSocket = class {
        static CLOSING = 2;
        constructor() { queueMicrotask(() => this.onopen()); }
        send(raw) {
            sandbox.stream = JSON.parse(raw);
            this.onmessage({ data: JSON.stringify({ type: 'complete', data: bundle(sandbox.stream) }) });
        }
        close() {}
    };
}

const cases = {
    'declared-conditions': `
    initialize();
    elements.textInput.value = 'Deux mots.';
    conditionFields.language.value = ' FR-ca ';
    conditionFields.domain_genre.value = 'academic';
    conditionFields.editing_regime.value = 'human_only';
    conditionFields.generator.value = ' Example Model ';
    conditionFields.human_population.value = 'Adult writers';
    const expected = { language: 'fr-ca', domain_genre: 'academic', editing_regime: 'human_only',
        generator: 'Example Model', human_population: 'Adult writers' };
    const submitted = handleAnalyze();
    conditionFields.generator.value = 'Later draft';
    conditionFields.generator.listeners.input();
    assert.match(elements.draftStatus.textContent, /running analysis/);
    await submitted;
    assert.equal(JSON.stringify(batch.declared_conditions), JSON.stringify(expected));
    assert.match(elements.declaredValues.innerHTML, /Example Model/);
    assert.match(elements.draftStatus.textContent, /different draft/);

    loadHistoryItem('1');
    assert.equal(conditionFields.generator.value, 'Example Model');
    assert.equal(elements.draftStatus.textContent, '');
    elements.streamToggle.checked = true;
    await handleAnalyze();
    assert.equal(stream.type, 'analyze');
    assert.equal(JSON.stringify(stream.declared_conditions), JSON.stringify(expected));
    showAnalysis(state.history[0].data);
    assert.match(elements.draftStatus.textContent, /server history/);

    handleClear();
    assert.ok(Object.values(conditionFields).every(f => f.value === ''));
    elements.textInput.value = 'New text.';
    await handleAnalyze();
    assert.ok(!Object.hasOwn(stream, 'declared_conditions'));
    elements.streamToggle.checked = false;
    await handleAnalyze();
    assert.ok(!Object.hasOwn(batch, 'declared_conditions'));
    conditionFields.language.value = 'invalid tag';
    conditionFields.language.validity = { patternMismatch: true };
    const runs = state.history.length;
    await handleAnalyze();
    assert.equal(state.history.length, runs);
    assert.equal(elements.conditionOptions.open, true);
    assert.match(elements.analysisStatus.textContent, /language tag/);
    assert.equal(conditionFields.language.ariaInvalid, 'true');
    conditionFields.language.value = 'fr';
    conditionFields.language.validity = { patternMismatch: false };
    conditionFields.language.listeners.input();
    assert.equal(conditionFields.language.ariaInvalid, null);
    assert.equal(elements.analysisStatus.textContent, '');
`,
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
    addToHistory(bundle, text, null, 'third');
    state.serverHistory.unshift(stored('third'));
    state.currentAnalysis = bundle;
    openComparePicker();
    const optionLabels = () => [...elements.compareSelect.innerHTML.matchAll(/<option[^>]+>(.*?)<\\/option>/g)].map(match => match[1]);
    assert.deepEqual(optionLabels().map(label => label.split(' · ')[0]), ['Saved run second', 'Saved run first']);
    renderServerHistory();
    assert.match(elements.historyList.innerHTML, /Saved run second/);

    state.selectedHistory = { serverId: 'first' };
    showTabHistory();
    assert.deepEqual(comparisonChoices().map(item => item.id), ['3', '2']);
    assert.match(elements.historyList.innerHTML, /data-id="1" aria-current="true"/);
    assert.match(elements.historyList.innerHTML, /Tab run 3/);
    openComparePicker();
    assert.deepEqual(optionLabels().map(label => label.split(' · ')[0]), ['Tab run 3', 'Tab run 2']);

    addToHistory(bundle, text);
    addToHistory(bundle, text);
    assert.deepEqual(comparisonChoices().map(item => item.id), ['4', '3', '2', '1']);
`,
    'submitted-text-identity': `
    initialize();
    const submitted = 'Three submitted words';
    const bundle = {
        input: { word_count: 3 },
        content_sha256: '0123456789ab'.repeat(6).slice(0, 64),
        generated_at_utc: '2026-12-01T10:00:00Z',
        consensus: { verdict: 'abstain' },
        trust_map: { overall: 'partial' },
    };
    elements.textInput.value = submitted;
    const running = handleAnalyze();
    elements.textInput.value = 'Edited draft';
    elements.textInput.listeners.input();
    assert.match(elements.draftStatus.textContent, /running analysis uses the submitted text/);
    completeAnalysis(bundle);
    await running;

    assert.equal(state.currentAnalysis, bundle);
    assert.match(elements.resultIdentity.textContent, /Submitted text · 3 words · .*SHA-256 0123456789ab/);
    assert.match(elements.draftStatus.textContent, /result and downloads describe the submitted text/);
    elements.textInput.value = submitted;
    elements.textInput.listeners.input();
    assert.equal(elements.draftStatus.textContent, '');
    elements.textInput.value += ' again';
    elements.textInput.listeners.input();
    assert.match(elements.draftStatus.textContent, /result and downloads describe the submitted text/);

    showAnalysis(bundle);
    assert.match(elements.draftStatus.textContent, /opened from server history/);
    loadHistoryItem('1');
    assert.equal(elements.textInput.value, submitted);
    assert.equal(elements.draftStatus.textContent, '');
    handleClear();
    assert.equal(elements.draftStatus.textContent, '');
`,
};

assert.ok(Object.hasOwn(cases, testCase), 'Choose a browser interaction case');
const checks = vm.runInNewContext(app + '\n(async () => {\n' + cases[testCase] + '\n})()', sandbox);

checks.then(() => {
    process.stdout.write('Browser interaction checks passed.\n');
}).catch(error => {
    console.error(error);
    process.exitCode = 1;
});
