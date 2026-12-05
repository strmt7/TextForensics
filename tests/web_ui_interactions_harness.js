// Run the shipped app.js with a minimal DOM and controllable requests.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');

// Cases execute in the same VM context as the shipped browser script.
// They use normal async functions so fixture assertions need no template escaping.
const cases = {
    'report-rendering': async () => {
        initialize();
        const bundle = {
            input: { word_count: 12, sentence_count: 2, paragraph_count: 1 },
            content_sha256: 'a'.repeat(64),
            generated_at_utc: '2026-12-01T10:00:00Z',
            consensus: {
                verdict: 'ai_like', independent_families: 2, family_agreement: 0.75,
                calibrated_ai_probability: 0.72, ensemble_calibration_id: 'ensemble-fixture',
                family_votes: [
                    { family: 'classifier', verdict: 'ai_like', calibrated_ai_probability: 0.8 },
                    { family: 'stylometry', verdict: 'human_like' },
                ],
                warnings: ['Review required.'],
            },
            trust_map: { overall: 'partial', dimensions: [
                { dimension: 'language', state: 'supported', reason: 'Validated language.',
                  evidence_refs: ['run-1'], limitations: ['Articles only.'] },
                { dimension: 'text_length', state: 'partial', reason: 'Short text.' },
                { dimension: 'domain_genre', state: 'unknown', reason: 'No matching domain.' },
                { dimension: 'editing_revision', state: 'unknown', reason: 'No history.' },
                { dimension: 'generator_scope', state: 'out_of_scope', reason: 'Unqualified generator.' },
            ] },
            detector_results: [
                { detector_id: 'fixture/calibrated', detector_version: '1', detector_family: 'classifier',
                  execution: 'local', verdict: 'ai_like', score: 0.9, score_semantics: 'native_pattern',
                  calibrated_ai_probability: 0.8, calibration_id: 'cal-fixture', warnings: ['Review required.'] },
                { detector_id: 'fixture/native', detector_family: 'stylometry', verdict: 'human_like', score: 0.2 },
            ],
            detector_failures: [
                { detector_id: 'fixture/failed', detector_version: '1', detector_family: 'classifier',
                  error_type: 'UnavailableDetector' },
            ],
            limitations: ['No authorship proof.'],
        };
        showAnalysis(bundle, 123, 'Fixture document');
        assert.match(elements.consensusConfidence.textContent, /72.0%.*ensemble-fixture/);
        assert.equal(elements.trustDetails.textContent, '1 of 5 supported');
        assert.equal(elements.familyDetails.textContent, '2 detector observations · 1 failure');
        assert.match(elements.detectorList.innerHTML, /native 0.900/);
        assert.match(elements.detectorList.innerHTML, /80.0% calibrated · cal-fixture/);
        assert.match(elements.detectorList.innerHTML, /UnavailableDetector/);
        assert.match(elements.trustMap.innerHTML, /run-1/);
        assert.match(elements.trustMap.innerHTML, /Articles only/);
        assert.ok(elements.trustMap.innerHTML.includes("Remaining dimensions (1)"));
        assert.match(elements.verdictDisplay.innerHTML, /Not calibrated|Uncalibrated/);
        assert.equal((elements.warningsList.innerHTML.match(/Review required/g) || []).length, 1);
        assert.match(elements.warningsList.innerHTML, /No authorship proof/);
        assert.equal(state.charts.gauge.config.type, 'doughnut');
        assert.equal(state.charts.gauge.config.data.datasets[0].data[0], 72);
        assert.equal(state.charts.detector.config.data.datasets[0].data[1], null);
        assert.equal(state.charts.gauge.lastDrawnText, '72.0%');
        const gauge = state.charts.gauge;
        const detector = state.charts.detector;
        showAnalysis({...bundle, consensus: { verdict: 'abstain', calibrated_ai_probability: 0.72 }});
        assert.equal(gauge.destroyed, true);
        assert.equal(detector.destroyed, true);
        assert.equal(state.charts.gauge, null);
        assert.equal(state.charts.detector, null);
        assert.equal(elements.consensusConfidence.textContent, '');
        assert.match(elements.verdictDisplay.innerHTML, /Not calibrated/);
        const retained = state.currentAnalysis;
        assert.throws(() => showAnalysis({input: {}, trust_map: {}}), /forensic bundle/);
        assert.equal(state.currentAnalysis, retained);
    },
    'comparison-and-export': async () => {
        initialize();
        await exportAnalysis('json');
        openComparePicker();
        assert.equal(downloads.length, 0);
        assert.notEqual(elements.comparePicker.open, true);

        const prior = {
            input: { word_count: 3 }, consensus: { verdict: 'human_like', independent_families: 1 },
            trust_map: { overall: 'partial' },
            detector_results: [{ detector_id: 'fixture', verdict: 'human_like', score: 0.3,
              calibrated_ai_probability: 0.2, calibration_id: 'cal' }],
        };
        const current = {
            input: { word_count: 5 },
            consensus: { verdict: 'ai_like', independent_families: 2 },
            trust_map: { overall: 'insufficient' },
            detector_results: [{ detector_id: 'fixture', verdict: 'ai_like', score: 0.8,
              calibrated_ai_probability: 0.7, calibration_id: 'cal' }],
            detector_failures: [{ detector_id: 'missing', error_type: 'UnavailableDetector' }],
        };
        handleCompleteAnalysis(prior, 10, 'Prior document');
        handleCompleteAnalysis(current, 12, 'Current document');
        openComparePicker();
        elements.compareSelect.value = '1';
        let prevented = false;
        await compareSelectedAnalysis({ preventDefault() { prevented = true; } });
        assert.ok(prevented);
        assert.equal(comparisonRequest.a.input.word_count, 5);
        assert.equal(comparisonRequest.b.input.word_count, 3);
        assert.match(elements.compareASummary.innerHTML, /Tab run 2/);
        assert.match(elements.compareBSummary.innerHTML, /Tab run 1/);
        assert.match(elements.compareDetectors.innerHTML, /Other minus current -50.0 percentage points/);
        assert.match(elements.compareDetectors.innerHTML, /UnavailableDetector/);
        assert.match(elements.compareTrustMap.innerHTML, /Context changed/);
        assert.match(elements.compareTrustMap.innerHTML, /run-1/);
        assert.match(elements.compareVerdict.innerHTML, /Changed/);
        elements.closeCompareBtn.listeners.click();
        assert.ok(elements.compareView.classList.contains('hidden'));
        assert.equal(document.activeElement, elements.compareBtn);

        for (const [format, button] of [
            ['json', elements.exportJsonBtn], ['csv', elements.exportCsvBtn], ['html', elements.exportHtmlBtn],
        ]) {
            await button.listeners.click();
            assert.equal(exportRequest.format, format);
            assert.equal(exportRequest.data.input.word_count, 5);
            assert.equal(downloads.at(-1), 'fixture.' + format);
        }
        assert.equal(revoked.length, 3);
        exportFailure = true;
        await exportAnalysis('json');
        assert.ok(elements.reportStatus.textContent.includes("Download failed (503)"));
        assert.equal(downloads.length, 3);
        exportFailure = false;
        exportNoFilename = true;
        await exportAnalysis('csv');
        assert.ok(downloads.at(-1).startsWith('textforensics-report-') && downloads.at(-1).endsWith('.csv'));
        openComparePicker();
        elements.cancelCompareBtn.listeners.click();
        assert.equal(elements.comparePicker.open, false);
        elements.compareSelect.value = '';
        await compareSelectedAnalysis({ preventDefault() {} });
        assert.equal(state.comparisonRequest, null);
        elements.compareSelect.value = 'not-in-history';
        await compareSelectedAnalysis({ preventDefault() {} });
        assert.match(elements.compareStatus.textContent, /no longer available/);
        assert.equal(elements.submitCompareBtn.disabled, false);

        openComparePicker();
        elements.compareSelect.value = '1';
        deferComparison = true;
        const pending = compareSelectedAnalysis({ preventDefault() {} });
        const earlierSummary = elements.compareASummary.innerHTML;
        showAnalysis(prior, 10, 'Prior document');
        finishComparison();
        await pending;
        assert.ok(elements.compareView.classList.contains('hidden'));
        assert.equal(elements.compareASummary.innerHTML, earlierSummary);
        assert.equal(state.comparisonRequest, null);

        const empty = {input: {}, consensus: {}, trust_map: {}};
        renderCompareView({
            detector_comparison: [], trust_map_comparison: [],
            summary: {verdict_changed: false, families_a: 0, families_b: 0},
        }, empty, empty);
        assert.match(elements.compareDetectors.innerHTML, /No detector observations/);
        assert.match(elements.compareTrustMap.innerHTML, /No coverage dimensions/);
        assert.match(elements.compareVerdict.innerHTML, /Matched/);
    },
    'server-comparison': async () => {
        initialize();
        await loadServerHistory();
        await loadHistoryItemById('saved-current');
        assert.equal(state.selectedHistory.serverId, 'saved-current');
        openComparePicker();
        assert.match(elements.compareSelect.innerHTML, /Saved run saved-other/);
        elements.compareSelect.value = 'saved-other';
        await compareSelectedAnalysis({ preventDefault() {} });
        assert.match(elements.compareASummary.innerHTML, /Saved run saved-curren/);
        assert.match(elements.compareBSummary.innerHTML, /Saved run saved-other/);
        assert.ok(elements.compareDetectors.innerHTML.includes('+25.0 percentage points'));
        assert.match(elements.compareTrustMap.innerHTML, /Not recorded/);
        assert.match(elements.compareTrustMap.innerHTML, /Only articles/);

        historyFailure = true;
        await loadServerHistory();
        assert.match(elements.historyStatus.textContent, /History unavailable/);
        assert.equal(state.serverHistory.length, 2);
        historyFailure = false;

        closeCompareView();
        const retained = elements.compareASummary.innerHTML;
        openComparePicker();
        elements.compareSelect.value = 'saved-other';
        deferServerComparison = true;
        const pending = compareSelectedAnalysis({ preventDefault() {} });
        for (let i = 0; !finishServerComparison && i < 10; i++) await Promise.resolve();
        assert.equal(typeof finishServerComparison, 'function');
        elements.cancelCompareBtn.listeners.click();
        finishServerComparison();
        await pending;
        assert.ok(elements.compareView.classList.contains('hidden'));
        assert.equal(elements.compareASummary.innerHTML, retained);
        assert.equal(elements.submitCompareBtn.disabled, false);
    },
    'analysis-errors': async () => {
        initialize();
        let prevented = false;
        elements.textInput.listeners.keydown({key: 'Enter', preventDefault(){prevented = true;}});
        assert.equal(prevented, false);
        assert.equal(state.analysisRequest, null);
        elements.textInput.listeners.keydown({key: 'Enter', ctrlKey: true, preventDefault(){prevented = true;}});
        assert.ok(prevented);
        assert.match(elements.analysisStatus.textContent, /Enter text/);
        elements.textInput.value = 'Analysis fixture.';
        await handleAnalyze();
        assert.match(elements.analysisStatus.textContent, /Fixture service unavailable/);
        assert.equal(elements.analysisStatus.dataset.state, 'error');
        assert.equal(elements.analyzeBtn.disabled, false);
        restMode = 'invalid_json';
        await handleAnalyze();
        assert.ok(elements.analysisStatus.textContent.includes('Request failed (502)'));
        restMode = 'unsuccessful';
        await handleAnalyze();
        assert.match(elements.analysisStatus.textContent, /Analysis failed/);
        assert.equal(webSocketUrl({protocol: 'https:', host: 'fixture.test'}), 'wss://fixture.test/ws/analyze');
        elements.streamToggle.checked = true;

        for (const [mode, message] of [
            ['send_error', /connection closed/],
            ['server_error', /Synthetic detector failure/],
            ['empty_error', /Analysis failed/],
            ['disconnect', /connection closed/],
            ['invalid_message', /JSON|Unexpected/],
        ]) {
            streamMode = mode;
            await handleAnalyze();
            assert.match(elements.analysisStatus.textContent, message);
            assert.equal(elements.analysisStatus.dataset.state, 'error');
            assert.equal(state.analysisRequest, null);
        }
        streamMode = 'success';
        await handleAnalyze();
        assert.match(elements.analysisStatus.textContent, /Analysis complete/);
        assert.ok(elements.streamDetectors.innerHTML.includes("fixture/stream"));
        assert.equal(state.history.length, 1);

        const controller = new AbortController();
        controller.abort(new Error('Cancelled fixture'));
        await assert.rejects(analyzeWithWebSocket({text: 'Fixture'}, controller.signal), /Cancelled fixture/);
    },
    'history-page-and-open': async () => {
        initialize();
        await elements.loadHistoryBtn.listeners.click();
        assert.equal(state.historySource, 'server');
        assert.equal(state.serverHistory.length, 1);
        assert.match(elements.historyStatus.textContent, /Showing 1 of 2/);
        assert.equal(elements.historyMoreBtn.classList.contains("hidden"), false);
        elements.historyMoreBtn.focus();
        const next = { focus(){ focusedNext = true; } };
        elements.historyList.children = [{}, next];
        await elements.historyMoreBtn.listeners.click();
        assert.equal(requestedHistoryLimit, 51);
        assert.equal(state.serverHistory.length, 2);
        assert.ok(focusedNext);
        elements.textInput.value = 'Unsaved draft';
        await loadHistoryItemById('saved-2');
        assert.equal(elements.textInput.value, 'Unsaved draft');
        assert.match(elements.historyStatus.textContent, /editor still contains its draft/);
        assert.equal(state.selectedHistory.serverId, 'saved-2');
        assert.equal(state.currentAnalysis.input.word_count, 5);
        elements.historyList.listeners.click({ target: { closest(){return null;} } });
        elements.historyList.listeners.click({ target: { closest(){return {dataset: {id: 'saved-2'}};} } });
        for (let i = 0; state.historyRequest && i < 10; i++) await Promise.resolve();
        assert.equal(state.historyRequest, null);
        assert.equal(state.selectedHistory.serverId, 'saved-2');

        showTabHistory();
        assert.equal(state.historySource, 'tab');
        const bundle = state.currentAnalysis;
        addToHistory(bundle, 'Tab draft', null, 'saved-2');
        await loadHistoryItemById('saved-2');
        assert.equal(state.submission.text, 'Tab draft');
        showTabHistory();
        elements.historyList.listeners.click({ target: { closest(){return {dataset: {id: '1'}};} } });
        assert.equal(elements.textInput.value, 'Tab draft');
        for (let i=0;i<21;i++) addToHistory(bundle, 'Draft ' + i);
        assert.equal(state.history.length, 20);
        assert.ok(!state.history.some(item => item.id === '1'));
        assert.equal(bundleIdentity({input: {}, generated_at_utc: 'not-date'}), 'Word count unavailable · Unavailable');

        const analysis = new AbortController();
        const history = new AbortController();
        const comparison = new AbortController();
        state.analysisRequest = analysis;
        state.historyRequest = history;
        state.comparisonRequest = comparison;
        window.listeners.pagehide();
        assert.ok(analysis.signal.aborted && history.signal.aborted && comparison.signal.aborted);
    },
    'declared-conditions': async () => {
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
    },
    'history-cancellation': async () => {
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
    },
    'comparison-selection': async () => {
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
        const optionLabels = () => [...elements.compareSelect.innerHTML.matchAll(/<option[^>]+>(.*?)<\/option>/g)].map(match => match[1]);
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
    },
    'submitted-text-identity': async () => {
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
        const originalRequest = state.analysisRequest;
        await handleAnalyze();
        assert.equal(state.analysisRequest, originalRequest);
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
    },
};

/** Execute one browser interaction using the exact named application script. */
async function runInteractionCase(appPath, testCase) {
    const app = readFileSync(appPath, 'utf8');
    const makeElement = () => ({
        value: '',
        dataset: {},
        listeners: {},
        children: [],
        attributes: {},
        classList: (() => {
            const values = new Set();
            return {
                add(...names) { names.forEach(name => values.add(name)); },
                remove(...names) { names.forEach(name => values.delete(name)); },
                contains(name) { return values.has(name); },
                toggle(name, force = !values.has(name)) {
                    if (force) values.add(name); else values.delete(name);
                    return force;
                },
            };
        })(),
        addEventListener(type, listener) { this.listeners[type] = listener; },
        setAttribute(name, value) { this.attributes[name] = value; },
        focus() { sandbox.document.activeElement = this; },
        showModal() { this.open = true; },
        close() { this.open = false; this.listeners.close?.(); },
        getContext() { return {}; },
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
        window: { listeners: {}, addEventListener(type, listener) { this.listeners[type] = listener; } },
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

    if (testCase === 'report-rendering') {
        sandbox.getComputedStyle = () => ({ getPropertyValue: name => name });
        sandbox.Chart = class {
            constructor(_, config) {
                this.config = config;
                this.chartArea = { left: 0, right: 10, top: 0, bottom: 10 };
                this.ctx = {
                    save() {}, restore() {},
                    fillText: text => { this.lastDrawnText = text; },
                };
            }
            draw() {}
            update() { this.draw(); }
            destroy() { this.destroyed = true; }
        };
    }

    if (testCase === 'comparison-and-export') {
        sandbox.downloads = [];
        sandbox.revoked = [];
        sandbox.exportFailure = false;
        sandbox.exportNoFilename = false;
        sandbox.deferComparison = false;
        sandbox.URL = {
            createObjectURL: () => 'blob:fixture',
            revokeObjectURL: url => sandbox.revoked.push(url),
        };
        const create = sandbox.document.createElement;
        sandbox.document.createElement = name => {
            if (name !== 'a') return create();
            return { click() { sandbox.downloads.push(this.download); } };
        };
        sandbox.fetch = async (url, options) => {
            if (url === '/api/compare') {
                sandbox.comparisonRequest = JSON.parse(options.body);
                const response = { ok: true, json: async () => ({
                    detector_comparison: [{ detector_id: 'fixture', score_diff: -0.5 }],
                    trust_map_comparison: [{
                        dimension: 'language', state_a: 'unknown', state_b: 'supported',
                        reason_b: 'Known language.', evidence_refs_b: ['run-1'], context_changed: true,
                    }],
                    summary: { verdict_changed: true, families_a: 2, families_b: 1 },
                }) };
                if (sandbox.deferComparison) {
                    return new Promise(resolve => { sandbox.finishComparison = () => resolve(response); });
                }
                return response;
            }
            assert.equal(url, '/api/export');
            sandbox.exportRequest = JSON.parse(options.body);
            if (sandbox.exportFailure) return { ok: false, status: 503 };
            return {
                ok: true,
                blob: async () => ({}),
                headers: { get: () => sandbox.exportNoFilename ? null : 'attachment; filename="fixture.' + sandbox.exportRequest.format + '"' },
            };
        };
    }

    if (testCase === 'server-comparison') {
        sandbox.historyFailure = false;
        sandbox.deferServerComparison = false;
        sandbox.finishServerComparison = null;
        const bundle = (score, verdict) => ({
            input: {word_count: 10},
            consensus: {verdict, independent_families: 1},
            trust_map: {overall: 'partial'},
            detector_results: [{
                detector_id: 'fixture', detector_family: 'classifier', verdict, score,
                calibration_id: 'cal', calibrated_ai_probability: score,
            }],
        });
        const stored = {
            'saved-current': bundle(0.4, 'human_like'),
            'saved-other': bundle(0.65, 'ai_like'),
        };
        sandbox.fetch = async (url, options) => {
            if (url.startsWith('/api/history?limit=')) {
                if (sandbox.historyFailure) {
                    return {ok: false, status: 503, json: async () => ({error: 'History unavailable'})};
                }
                return {ok: true, json: async () => ({
                    entries: Object.keys(stored).map(id => ({id, word_count: 10, verdict: stored[id].consensus.verdict})),
                    total: 2,
                })};
            }
            if (url.startsWith('/api/history/')) {
                return {ok: true, json: async () => ({data: stored[url.split('/').at(-1)]})};
            }
            assert.equal(url, '/api/compare');
            const payload = JSON.parse(options.body);
            assert.equal(payload.a.detector_results[0].score, 0.4);
            assert.equal(payload.b.detector_results[0].score, 0.65);
            const response = {ok: true, json: async () => ({
                detector_comparison: [{detector_id: 'fixture', score_diff: 0.25}],
                trust_map_comparison: [{
                    dimension: 'domain_genre', state_a: null, state_b: 'partial',
                    reason_b: 'Known domain.', limitations_b: ['Only articles'], state_changed: true,
                }],
                summary: {verdict_changed: true, families_a: 1, families_b: 1},
            })};
            if (sandbox.deferServerComparison) {
                return new Promise(resolve => { sandbox.finishServerComparison = () => resolve(response); });
            }
            return response;
        };
    }

    if (testCase === 'analysis-errors') {
        sandbox.streamMode = 'success';
        sandbox.restMode = 'http_error';
        sandbox.fetch = async () => {
            if (sandbox.restMode === 'invalid_json') {
                return { ok: false, status: 502, json: async () => { throw new Error('invalid JSON'); } };
            }
            if (sandbox.restMode === 'unsuccessful') {
                return { ok: true, json: async () => ({success: false}) };
            }
            return { ok: false, status: 503, json: async () => ({error: 'Fixture service unavailable'}) };
        };
        sandbox.window.location = { protocol: 'http:', host: 'localhost' };
        sandbox.WebSocket = class {
            static CLOSING = 2;
            constructor() { this.readyState = 1; queueMicrotask(() => this.onopen?.()); }
            send() {
                if (sandbox.streamMode === 'send_error') throw new Error('send failed');
                if (sandbox.streamMode === 'disconnect') { this.onclose(); return; }
                if (sandbox.streamMode === 'server_error' || sandbox.streamMode === 'empty_error') {
                    this.onmessage({data: JSON.stringify({type: 'error',
                        message: sandbox.streamMode === 'server_error' ? 'Synthetic detector failure' : null})});
                    return;
                }
                if (sandbox.streamMode === 'invalid_message') { this.onmessage({data: 'not JSON'}); return; }
                this.onmessage({data: JSON.stringify({type: 'detector_result', data: {
                    detector_id: 'fixture/stream', detector_family: 'classifier', verdict: 'abstain',
                }})});
                this.onmessage({data: JSON.stringify({type: 'complete', data: {
                    input: {word_count: 2}, consensus: {verdict: 'abstain'}, trust_map: {overall: 'insufficient'},
                }})});
            }
            close() { this.readyState = 3; }
        };
    }

    if (testCase === 'history-page-and-open') {
        sandbox.focusedNext = false;
        const entries = ['saved-1', 'saved-2'].map(id => ({ id, word_count: 5, verdict: 'abstain' }));
        sandbox.fetch = async url => {
            if (url.startsWith('/api/history?limit=')) {
                sandbox.requestedHistoryLimit = Number(url.split('=')[1]);
                return { ok: true, json: async () => ({
                    entries: sandbox.requestedHistoryLimit > 50 ? entries : entries.slice(0,1), total: 2,
                }) };
            }
            assert.equal(url, '/api/history/saved-2');
            return { ok: true, json: async () => ({data: {
                input: {word_count: 5}, consensus: {verdict: 'abstain'}, trust_map: {overall: 'insufficient'},
            }}) };
        };
    }



    assert.ok(Object.hasOwn(cases, testCase), 'Choose a browser interaction case');
    const context = vm.createContext(sandbox);
    vm.runInContext(app, context, { filename: appPath });
    await vm.runInContext('(' + cases[testCase].toString() + ')()', context, {
        filename: 'browser-interaction-case.js',
    });
}

module.exports = { runInteractionCase, interactionCases: Object.keys(cases) };
if (require.main === module) {
    runInteractionCase(process.argv[2], process.argv[3]).then(() => {
        process.stdout.write('Browser interaction checks passed.\n');
    }).catch(error => {
        console.error(error);
        process.exitCode = 1;
    });
}
