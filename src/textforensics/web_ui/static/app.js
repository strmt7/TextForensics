/* TextForensics local analysis workspace */

const MAX_TAB_HISTORY = 20;
const SERVER_HISTORY_PAGE_SIZE = 50;
const PRIMARY_TRUST_DIMENSIONS = 4;
const state = {
    currentAnalysis: null,
    submission: null,
    selectedHistory: null,
    history: [],
    nextHistoryId: 1,
    historySource: 'tab',
    serverHistory: [],
    serverHistoryTotal: 0,
    analysisRequest: null,
    historyRequest: null,
    comparisonRequest: null,
    charts: { gauge: null, detector: null },
};

const elements = {
    textInput: document.getElementById('textInput'),
    conditionOptions: document.getElementById('conditionOptions'),
    submittedConditions: document.getElementById('submittedConditions'),
    declaredValues: document.getElementById('declaredValues'),
    wordCount: document.getElementById('wordCount'),
    charCount: document.getElementById('charCount'),
    analyzeBtn: document.getElementById('analyzeBtn'),
    clearBtn: document.getElementById('clearBtn'),
    streamToggle: document.getElementById('streamToggle'),
    btnText: document.querySelector('.btn-text'),
    btnLoader: document.querySelector('.btn-loader'),
    analysisStatus: document.getElementById('analysisStatus'),
    draftStatus: document.getElementById('draftStatus'),
    resultsPanel: document.getElementById('resultsPanel'),
    resultsPlaceholder: document.getElementById('resultsPlaceholder'),
    pendingTitle: document.getElementById('pendingTitle'),
    pendingMessage: document.getElementById('pendingMessage'),
    streamDetectors: document.getElementById('streamDetectors'),
    analysisResult: document.getElementById('analysisResult'),
    trustCoverage: document.getElementById('trustCoverage'),
    resultIdentity: document.getElementById('resultIdentity'),
    trustDetails: document.getElementById('trustDetails'),
    trustMap: document.getElementById('trustMap'),
    consensusVerdict: document.getElementById('consensusVerdict'),
    consensusConfidence: document.getElementById('consensusConfidence'),
    familyCount: document.getElementById('familyCount'),
    familyDetails: document.getElementById('familyDetails'),
    analysisTime: document.getElementById('analysisTime'),
    detectorList: document.getElementById('detectorList'),
    familyChartPanel: document.getElementById('familyChartPanel'),
    detectorChart: document.getElementById('detectorChart'),
    calibrationPanel: document.getElementById('calibrationPanel'),
    gaugeChart: document.getElementById('gaugeChart'),
    verdictDisplay: document.getElementById('verdictDisplay'),
    warningsList: document.getElementById('warningsList'),
    rawData: document.getElementById('rawData'),
    historyList: document.getElementById('historyList'),
    localHistoryBtn: document.getElementById('localHistoryBtn'),
    loadHistoryBtn: document.getElementById('loadHistoryBtn'),
    historyMoreBtn: document.getElementById('historyMoreBtn'),
    historyStatus: document.getElementById('historyStatus'),
    exportJsonBtn: document.getElementById('exportJsonBtn'),
    exportCsvBtn: document.getElementById('exportCsvBtn'),
    exportHtmlBtn: document.getElementById('exportHtmlBtn'),
    reportStatus: document.getElementById('reportStatus'),
    compareBtn: document.getElementById('compareBtn'),
    comparePicker: document.getElementById('comparePicker'),
    compareForm: document.getElementById('compareForm'),
    compareSelect: document.getElementById('compareSelect'),
    compareStatus: document.getElementById('compareStatus'),
    submitCompareBtn: document.getElementById('submitCompareBtn'),
    cancelCompareBtn: document.getElementById('cancelCompareBtn'),
    closeCompareBtn: document.getElementById('closeCompareBtn'),
    compareView: document.getElementById('compareView'),
    compareTitle: document.getElementById('compareTitle'),
    compareASummary: document.getElementById('compareASummary'),
    compareBSummary: document.getElementById('compareBSummary'),
    compareDetectors: document.getElementById('compareDetectors'),
    compareTrustMap: document.getElementById('compareTrustMap'),
    compareVerdict: document.getElementById('compareVerdict'),
};

const conditionFields = {
    language: document.getElementById('conditionLanguage'),
    domain_genre: document.getElementById('conditionDomain'),
    editing_regime: document.getElementById('conditionEditing'),
    generator: document.getElementById('conditionGenerator'),
    human_population: document.getElementById('conditionPopulation'),
};

const VERDICT_LABELS = {
    ai_like: 'AI-like', human_like: 'Human-like', abstain: 'Abstain',
    insufficient_evidence: 'Insufficient evidence', mixed: 'Mixed', error: 'Error', unknown: 'Unknown',
};
const TRUST_LABELS = {
    strong: 'Strong', supported: 'Supported', partial: 'Partial', mixed: 'Mixed',
    insufficient: 'Insufficient', unknown: 'Unknown', out_of_scope: 'Out of scope', stale: 'Stale',
};
const DIMENSION_LABELS = {
    language: 'Language', text_length: 'Text length', domain_genre: 'Domain or genre',
    editing_revision: 'Editing and revision', generator_scope: 'Generator scope',
    human_population: 'Human population', human_false_positive_evidence: 'Human false positives',
    temporal_version_stability: 'Version stability', detector_diversity: 'Detector diversity',
    benign_stability: 'Formatting stability',
};

function initialize() {
    for (const field of Object.values(conditionFields)) {
        field.addEventListener('input', () => {
            if (field.ariaInvalid === 'true' && !field.validity?.patternMismatch) {
                field.ariaInvalid = null;
                setStatus(elements.analysisStatus);
            }
            updateDraftStatus();
        });
    }
    elements.textInput.addEventListener('input', () => {
        updateInputStats();
        updateDraftStatus();
    });
    elements.textInput.addEventListener('keydown', event => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            void handleAnalyze();
        }
    });
    elements.analyzeBtn.addEventListener('click', handleAnalyze);
    elements.clearBtn.addEventListener('click', handleClear);
    elements.localHistoryBtn.addEventListener('click', showTabHistory);
    elements.loadHistoryBtn.addEventListener('click', () => loadServerHistory());
    elements.historyMoreBtn.addEventListener('click', () => loadServerHistory(true));
    elements.historyList.addEventListener('click', event => {
        const row = event.target.closest('button[data-id]');
        if (!row) return;
        if (state.historySource === 'tab') loadHistoryItem(row.dataset.id);
        else void loadHistoryItemById(row.dataset.id);
    });
    elements.exportJsonBtn.addEventListener('click', () => exportAnalysis('json'));
    elements.exportCsvBtn.addEventListener('click', () => exportAnalysis('csv'));
    elements.exportHtmlBtn.addEventListener('click', () => exportAnalysis('html'));
    elements.compareBtn.addEventListener('click', openComparePicker);
    elements.compareForm.addEventListener('submit', compareSelectedAnalysis);
    elements.cancelCompareBtn.addEventListener('click', () => elements.comparePicker.close());
    elements.closeCompareBtn.addEventListener('click', () => {
        closeCompareView();
        elements.compareBtn.focus();
    });
    elements.comparePicker.addEventListener('close', () => state.comparisonRequest?.abort());
    updateInputStats();
    updateCompareButton();
}

document.addEventListener('DOMContentLoaded', initialize);
window.addEventListener('pagehide', () => {
    state.analysisRequest?.abort();
    state.historyRequest?.abort();
    state.comparisonRequest?.abort();
});

function setStatus(element, message = '', isError = false) {
    element.dataset.state = isError ? 'error' : 'info';
    element.textContent = message;
}

function countLabel(count, singular, plural = `${singular}s`) {
    return `${count} ${count === 1 ? singular : plural}`;
}

function updateInputStats() {
    const text = elements.textInput.value;
    const trimmed = text.trim();
    const words = trimmed ? trimmed.split(/\s+/).length : 0;
    let characters = 0;
    for (const _character of text) characters += 1;
    elements.wordCount.textContent = countLabel(words, 'word');
    elements.charCount.textContent = countLabel(characters, 'character');
}

function updateDraftStatus() {
    let message = '';
    if (state.submission === null && state.currentAnalysis) {
        message = 'This result was opened from server history. Use Analyze text to run the editor draft.';
    } else if (state.submission) {
        const draft = readDeclaredConditions();
        const saved = state.submission.declared_conditions || {};
        if (elements.textInput.value !== state.submission.text ||
            Object.keys(conditionFields).some(key => draft[key] !== saved[key])) {
            message = state.currentAnalysis
                ? 'The result and downloads describe the submitted text and conditions. The editor contains a different draft.'
                : 'The running analysis uses the submitted text and conditions. The editor has newer changes.';
        }
    }
    if (elements.draftStatus.textContent !== message) setStatus(elements.draftStatus, message);
}

function readDeclaredConditions() {
    const declared = {};
    for (const [key, field] of Object.entries(conditionFields)) {
        const value = field.value.trim();
        if (value) declared[key] = key === 'language' ? value.toLowerCase() : value;
    }
    return declared;
}

function restoreDeclaredConditions(values = {}) {
    for (const [key, field] of Object.entries(conditionFields)) field.value = values[key] || '';
    conditionFields.language.ariaInvalid = null;
}

async function requestJson(url, options) {
    const response = await fetch(url, options);
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        const detail = data.detail || data.error;
        throw new Error(typeof detail === 'string' ? detail : `Request failed (${response.status}).`);
    }
    return response.json();
}

function postJson(data, signal) {
    return {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
        signal,
    };
}

function setAnalyzing(analyzing) {
    elements.analyzeBtn.disabled = analyzing;
    elements.streamToggle.disabled = analyzing;
    elements.btnText.classList.toggle('hidden', analyzing);
    elements.btnLoader.classList.toggle('hidden', !analyzing);
    elements.resultsPanel.setAttribute('aria-busy', String(analyzing));
}

function cancelAnalysis() {
    if (!state.analysisRequest) return;
    state.analysisRequest.abort();
    state.analysisRequest = null;
    setAnalyzing(false);
}

function clearResults(analyzing = false) {
    state.currentAnalysis = null;
    state.submission = null;
    state.selectedHistory = null;
    elements.analysisResult.classList.add('hidden');
    elements.resultsPlaceholder.classList.remove('hidden');
    elements.pendingTitle.textContent = analyzing ? 'Analyzing text' : 'Ready to analyze';
    elements.pendingMessage.textContent = analyzing
        ? 'Collecting detector observations and validation coverage.'
        : 'Submit text to see its validation coverage and detector observations.';
    elements.streamDetectors.textContent = '';
    closeCompareView();
    destroyCharts();
    setStatus(elements.reportStatus);
    updateDraftStatus();
    updateCompareButton();
}

async function handleAnalyze() {
    if (state.analysisRequest) return;
    const text = elements.textInput.value;
    if (!text.trim()) {
        setStatus(elements.analysisStatus, 'Enter text to analyze.', true);
        elements.textInput.focus();
        return;
    }
    const language = conditionFields.language;
    language.value = language.value.trim();
    if (language.validity?.patternMismatch) {
        elements.conditionOptions.open = true;
        language.ariaInvalid = 'true';
        setStatus(elements.analysisStatus, 'Use a language tag such as en or fr-CA.', true);
        language.focus();
        return;
    }
    language.ariaInvalid = null;
    const declared = readDeclaredConditions();
    const submission = Object.keys(declared).length ? { text, declared_conditions: declared } : { text };

    cancelHistoryRequest();
    const request = new AbortController();
    state.analysisRequest = request;
    const started = performance.now();
    setStatus(elements.analysisStatus);
    clearResults(true);
    state.submission = submission;
    setAnalyzing(true);
    try {
        const { data, analysis_id: serverId } = elements.streamToggle.checked
            ? await analyzeWithWebSocket(submission, request.signal)
            : await analyzeWithREST(submission, request.signal);
        if (!request.signal.aborted) {
            handleCompleteAnalysis(data, Math.round(performance.now() - started), text, serverId);
            setStatus(elements.analysisStatus, 'Analysis complete.');
            elements.trustCoverage.focus();
        }
    } catch (error) {
        if (!request.signal.aborted) {
            clearResults();
            setStatus(elements.analysisStatus, error.message, true);
        }
    } finally {
        if (state.analysisRequest === request) {
            state.analysisRequest = null;
            setAnalyzing(false);
        }
    }
}

function handleClear() {
    cancelAnalysis();
    cancelHistoryRequest();
    elements.textInput.value = '';
    restoreDeclaredConditions();
    setStatus(elements.analysisStatus);
    updateInputStats();
    clearResults();
    renderCurrentHistory();
    elements.textInput.focus();
}

function webSocketUrl(location) {
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${scheme}//${location.host}/ws/analyze`;
}

function analyzeWithWebSocket(submission, signal) {
    return new Promise((resolve, reject) => {
        const socket = new WebSocket(webSocketUrl(window.location));
        const observations = [];
        const disconnected = 'The analysis connection closed. Turn off streaming and retry.';
        function finish(error, result) {
            signal.removeEventListener('abort', abort);
            socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null;
            if (socket.readyState < WebSocket.CLOSING) socket.close();
            if (error) reject(error);
            else resolve(result);
        }
        function abort() {
            finish(signal.reason);
        }
        signal.addEventListener('abort', abort, { once: true });
        if (signal.aborted) {
            abort();
            return;
        }
        socket.onopen = () => {
            try {
                socket.send(JSON.stringify({ type: 'analyze', ...submission }));
            } catch {
                finish(new Error(disconnected));
            }
        };
        socket.onmessage = event => {
            try {
                const message = JSON.parse(event.data);
                switch (message.type) {
                    case 'detector_result':
                        observations.push(message.data);
                        updateStreamingDetectorList(observations);
                        break;
                    case 'complete':
                        finish(null, message);
                        break;
                    case 'error':
                        finish(new Error(message.message || 'Analysis failed.'));
                        break;
                }
            } catch (error) {
                finish(error);
            }
        };
        socket.onerror = socket.onclose = () => finish(new Error(disconnected));
    });
}

async function analyzeWithREST(submission, signal) {
    const response = await requestJson('/api/analyze', postJson(submission, signal));
    if (!response.success) throw new Error(response.error || 'Analysis failed.');
    return response;
}

function updateStreamingDetectorList(results) {
    renderDetectorList(results, elements.streamDetectors);
}

function detectorRows(analysis) {
    const observations = analysis.detector_results || [];
    const failures = (analysis.detector_failures || []).map(failure => ({ ...failure, failed: true }));
    return [...observations, ...failures];
}

function handleCompleteAnalysis(data, elapsedMs, text = elements.textInput.value, serverId = null) {
    showAnalysis(data, elapsedMs, text);
    addToHistory(data, text, elapsedMs, serverId);
    showTabHistory();
}

function showAnalysis(data, elapsedMs = null, text = null) {
    if (!data?.consensus || !data?.input || !data?.trust_map) {
        throw new Error('The server did not return a forensic bundle.');
    }
    state.currentAnalysis = data;
    const declared = data.input_conditions?.declared?.values || {};
    state.submission = text === null ? null : { text, declared_conditions: declared };
    const entries = Object.entries(declared);
    elements.declaredValues.innerHTML = entries.map(([key, value]) => {
        const label = DIMENSION_LABELS[key] || humanize(key);
        const display = key === 'editing_regime' || key === 'domain_genre' ? humanize(value) : value;
        return `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(display)}</dd></div>`;
    }).join('');
    elements.submittedConditions.classList.toggle('hidden', !entries.length);
    closeCompareView();
    setStatus(elements.reportStatus);
    elements.resultsPlaceholder.classList.add('hidden');
    elements.analysisResult.classList.remove('hidden');
    elements.resultIdentity.textContent = `Submitted text · ${bundleIdentity(data)}`;
    updateDraftStatus();
    updateMetrics(data, elapsedMs);
    renderGaugeChart(data);
    renderDetectorChart(data.consensus);
    renderDetectorList(detectorRows(data));
    renderTrustMap(data.trust_map);
    renderVerdictDisplay(data);
    renderWarnings(data);
    elements.rawData.textContent = JSON.stringify(data, null, 2);
    updateCompareButton();
}

// Scores remain distinct from calibrated probabilities in every view.
function validProbability(value) {
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1;
}

function calibratedEnsembleProbability(consensus) {
    const value = consensus?.calibrated_ai_probability;
    const calibrationId = consensus?.ensemble_calibration_id;
    if (!validProbability(value) || typeof calibrationId !== 'string' || !calibrationId) return null;
    return { value, calibrationId };
}

function probabilityLabel(value) {
    return validProbability(value) ? `${(value * 100).toFixed(1)}%` : null;
}

function detectorEvidence(observation) {
    if (observation?.failed) {
        return { verdict: 'error', failure: observation.error_type || 'Detector failed' };
    }
    const score = observation?.score;
    const calibrationId = observation?.calibration_id;
    const probability = typeof calibrationId === 'string' && calibrationId
        ? probabilityLabel(observation.calibrated_ai_probability) : null;
    return {
        verdict: observation?.verdict || null,
        nativeScore: Number.isFinite(score) ? `native ${score.toFixed(3)}` : null,
        calibration: probability ? `${probability} calibrated · ${calibrationId}` : null,
    };
}

function formatCalibratedProbability(consensus) {
    const calibrated = calibratedEnsembleProbability(consensus);
    return calibrated ? `${probabilityLabel(calibrated.value)} (calibration: ${calibrated.calibrationId})` : null;
}

function formatVerdict(value) {
    return Object.hasOwn(VERDICT_LABELS, value) ? VERDICT_LABELS[value] : humanize(value);
}

function formatTrustState(value) {
    return Object.hasOwn(TRUST_LABELS, value) ? TRUST_LABELS[value] : humanize(value);
}

function dimensionLabel(value) {
    return Object.hasOwn(DIMENSION_LABELS, value) ? DIMENSION_LABELS[value] : humanize(value);
}

function humanize(value) {
    return String(value ?? 'Unavailable').replace(/[_-]/g, ' ');
}

function updateMetrics(data, elapsedMs) {
    const consensus = data.consensus;
    const dimensions = data.trust_map.dimensions || [];
    elements.trustCoverage.textContent = `${formatTrustState(data.trust_map.overall)} coverage`;
    elements.consensusVerdict.textContent = formatVerdict(consensus.verdict);
    const observations = countLabel(data.detector_results?.length ?? 0, 'detector observation');
    const failures = data.detector_failures?.length ?? 0;
    elements.familyDetails.textContent = failures ? `${observations} · ${countLabel(failures, 'failure')}` : observations;
    elements.trustDetails.textContent = `${dimensions.filter(d => d.state === 'supported').length} of ${dimensions.length} supported`;
    elements.familyCount.textContent = consensus.independent_families ?? 0;
    elements.analysisTime.textContent = elapsedMs === null ? 'Unavailable' : `${elapsedMs} ms`;
    const calibrated = formatCalibratedProbability(consensus);
    elements.consensusConfidence.textContent = calibrated ? `Calibrated ensemble estimate ${calibrated}` : '';
}

function getThemeColor(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function destroyChart(key) {
    state.charts[key]?.destroy();
    state.charts[key] = null;
}

function destroyCharts() {
    destroyChart('gauge');
    destroyChart('detector');
}

function renderGaugeChart(data) {
    destroyChart('gauge');
    const calibrated = calibratedEnsembleProbability(data.consensus);
    const show = calibrated !== null && typeof Chart === 'function';
    elements.calibrationPanel.classList.toggle('hidden', !show);
    if (!show) return;

    const percentage = calibrated.value * 100;
    elements.gaugeChart.setAttribute('aria-label', `Calibrated ensemble estimate ${formatCalibratedProbability(data.consensus)}`);
    state.charts.gauge = new Chart(elements.gaugeChart.getContext('2d'), {
        type: 'doughnut',
        data: { datasets: [{
            data: [percentage, 100 - percentage],
            backgroundColor: [getThemeColor('--accent'), getThemeColor('--line')],
            borderWidth: 0,
        }] },
        options: { cutout: '74%', plugins: { legend: { display: false }, tooltip: { enabled: false } } },
    });
    const draw = state.charts.gauge.draw;
    state.charts.gauge.draw = function (...args) {
        draw.apply(this, args);
        const { left, right, top, bottom } = this.chartArea;
        const ctx = this.ctx;
        ctx.save();
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.font = '650 28px system-ui';
        ctx.fillStyle = getThemeColor('--text');
        ctx.fillText(probabilityLabel(calibrated.value), (left + right) / 2, (top + bottom) / 2);
        ctx.restore();
    };
    state.charts.gauge.update();
}

function renderDetectorChart(consensus) {
    destroyChart('detector');
    const votes = consensus.family_votes || [];
    const scores = votes.map(vote => {
        const value = vote.calibrated_ai_probability;
        return validProbability(value) ? value * 100 : null;
    });
    const show = scores.some(score => score !== null) && typeof Chart === 'function';
    elements.familyChartPanel.classList.toggle('hidden', !show);
    if (!show) return;
    state.charts.detector = new Chart(elements.detectorChart.getContext('2d'), {
        type: 'bar',
        data: {
            labels: votes.map(vote => humanize(vote.family)),
            datasets: [{ label: 'Calibrated probability (%)', data: scores, backgroundColor: getThemeColor('--accent') }],
        },
        options: {
            indexAxis: 'y',
            plugins: { legend: { display: false } },
            scales: { x: { min: 0, max: 100 }, y: { grid: { display: false } } },
        },
    });
}

function escapeHtml(value) {
    const element = document.createElement('span');
    element.textContent = String(value ?? '');
    return element.innerHTML;
}

function escapeAttr(value) {
    return escapeHtml(value).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function badge(value, labels, formatter) {
    const className = Object.hasOwn(labels, value) ? value : 'unknown';
    return `<span class="${labels === VERDICT_LABELS ? 'verdict-badge' : 'trust-badge'} ${className} badge">${escapeHtml(formatter(value))}</span>`;
}

function verdictBadge(value) {
    return badge(value, VERDICT_LABELS, formatVerdict);
}

function trustBadge(value) {
    return badge(value, TRUST_LABELS, formatTrustState);
}

function renderDetectorList(results, container = elements.detectorList) {
    if (!results?.length) {
        container.innerHTML = '<p class="detector-empty">No detector observations.</p>';
        return;
    }
    container.innerHTML = results.map(result => {
        const { verdict, nativeScore, calibration, failure } = detectorEvidence(result);
        const description = failure || nativeScore || 'Unavailable';
        const execution = result.execution ? ` · ${result.execution}` : '';
        return `<div class="detector-item">
            <div>
                <div class="detector-name">${escapeHtml(result.detector_id)}</div>
                <div class="detector-meta">${escapeHtml(`v${result.detector_version ?? 'unknown'} · ${humanize(result.detector_family)}${execution}`)}</div>
            </div>
            <div class="detector-score">
                ${verdictBadge(verdict || 'unknown')}
                <div class="score-value">${escapeHtml(description)}</div>
                ${calibration ? `<div class="score-value">${escapeHtml(calibration)}</div>` : ''}
            </div>
            ${result.score_semantics ? `<p class="detector-semantics">${escapeHtml(result.score_semantics.replaceAll('_', ' '))}</p>` : ''}
        </div>`;
    }).join('');
}

function trustNotes(name, evidenceRefs, limitations) {
    const notes = [
        ['Evidence references', evidenceRefs, true],
        ['Limitations', limitations, false],
    ].map(([label, values, showAsCode]) => {
        if (!Array.isArray(values)) return '';
        const items = values.filter(value => typeof value === 'string' && value).map(value => {
            const text = escapeHtml(value);
            return `<li>${showAsCode ? `<code>${text}</code>` : text}</li>`;
        }).join('');
        return items ? `<dt>${label}</dt><dd><ul>${items}</ul></dd>` : '';
    }).join('');
    return notes ? `<details class="dimension-notes">
        <summary aria-label="Evidence and limitations for ${escapeAttr(name)}">Evidence and limitations</summary>
        <dl>${notes}</dl>
    </details>` : '';
}

function renderTrustMap(trustMap) {
    const dimensions = trustMap?.dimensions || [];
    if (!dimensions.length) {
        elements.trustMap.innerHTML = '<p class="trust-empty">No coverage dimensions available.</p>';
        return;
    }
    const row = dimension => {
        const name = dimensionLabel(dimension.dimension);
        return `<div class="trust-dimension">
            <span class="dimension-name">${escapeHtml(name)}</span>
            ${trustBadge(dimension.state)}
            <div class="dimension-reason">${escapeHtml(dimension.reason)}
                ${trustNotes(name, dimension.evidence_refs, dimension.limitations)}
            </div>
        </div>`;
    };
    const primary = dimensions.slice(0, PRIMARY_TRUST_DIMENSIONS).map(row).join('');
    const rest = dimensions.slice(PRIMARY_TRUST_DIMENSIONS);
    elements.trustMap.innerHTML = primary + (rest.length ? `<details class="trust-more">
        <summary>Remaining dimensions (${rest.length})</summary>
        ${rest.map(row).join('')}
    </details>` : '');
}

function renderVerdictDisplay(data) {
    const { consensus, input } = data;
    const agreement = probabilityLabel(consensus.family_agreement) ?? 'Unavailable';
    const facts = [
        ['Word count', input.word_count ?? 'Unavailable'],
        ['Sentence count', input.sentence_count ?? 'Unavailable'],
        ['Paragraph count', input.paragraph_count ?? 'Unavailable'],
        ['Content hash', data.content_sha256 || 'Unavailable'],
        ['Generated', formatTime(data.generated_at_utc)],
        ['Family agreement', agreement],
        ['Calibrated families', consensus.calibrated_families ?? 0],
        ['AI Probability', formatCalibratedProbability(consensus) ?? 'Not calibrated'],
    ];
    const votes = consensus.family_votes || [];
    const voteRows = votes.map(vote => `<div class="verdict-row">
        <dt class="verdict-key">${escapeHtml(humanize(vote.family))}</dt>
        <dd class="verdict-value">${escapeHtml(probabilityLabel(vote.calibrated_ai_probability) ?? 'Uncalibrated')} ${verdictBadge(vote.verdict)}</dd>
    </div>`).join('');
    elements.verdictDisplay.innerHTML = `<section class="verdict-card">
        <h4>Document and consensus</h4>
        <dl>${facts.map(([key, value]) => `<div class="verdict-row"><dt class="verdict-key">${key}</dt><dd class="verdict-value">${escapeHtml(value)}</dd></div>`).join('')}</dl>
    </section>${votes.length ? `<section class="verdict-card"><h4>Family votes</h4><dl>${voteRows}</dl></section>` : ''}`;
}

function renderWarnings(data) {
    const warnings = new Set([
        ...(data.consensus.warnings || []),
        ...(data.detector_results || []).flatMap(detector => detector.warnings || []),
        ...(data.limitations || []),
    ]);
    elements.warningsList.innerHTML = warnings.size
        ? [...warnings].map(warning => `<li class="warning-item">${escapeHtml(warning)}</li>`).join('')
        : '<li>No additional warnings or limitations.</li>';
}

function formatTime(stamp) {
    if (!stamp) return 'Unavailable';
    const date = new Date(stamp);
    return Number.isNaN(date.getTime()) ? 'Unavailable' : date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'medium' });
}

function bundleIdentity(data) {
    const words = data.input?.word_count;
    const hash = data.content_sha256?.slice(0, 12);
    return [
        Number.isInteger(words) ? countLabel(words, 'word') : 'Word count unavailable',
        formatTime(data.generated_at_utc),
        hash && `SHA-256 ${hash}…`,
    ].filter(Boolean).join(' · ');
}

function historyRunLabel(id, source) {
    return source === 'tab' ? `Tab run ${id}` : `Saved run ${id.slice(0, 12)}`;
}

function addToHistory(data, text = elements.textInput.value, elapsedMs = null, serverId = null) {
    const id = String(state.nextHistoryId++);
    state.history.unshift({ id, serverId, text, data, elapsedMs });
    if (state.history.length > MAX_TAB_HISTORY) state.history.pop();
    state.selectedHistory = { tabId: id, serverId };
    renderHistory();
}

function isCurrentHistoryItem(id, source, serverId = null) {
    const current = state.selectedHistory;
    if (!current) return false;
    if (source === 'server') return current.serverId === id;
    return current.tabId === id || (serverId !== null && current.serverId === serverId);
}

function historyRow(id, label, words, timestamp, consensus, source, serverId = null) {
    const current = isCurrentHistoryItem(id, source, serverId);
    const calibrated = formatCalibratedProbability(consensus);
    return `<button type="button" class="history-item" data-id="${escapeAttr(id)}" aria-current="${current}">
        <span class="history-preview">
            <span class="history-text">${escapeHtml(label)}</span>
            <span class="history-meta"><span>${escapeHtml(historyRunLabel(id, source))}</span><span>${escapeHtml(countLabel(words ?? 0, 'word'))}</span><span>${escapeHtml(formatTime(timestamp))}</span></span>
        </span>
        <span class="history-verdict">
            ${verdictBadge(consensus.verdict)}
            ${calibrated ? `<span class="history-calibration">${escapeHtml(calibrated)}</span>` : ''}
        </span>
    </button>`;
}

function renderHistory() {
    elements.historyList.innerHTML = state.history.length ? state.history.map(({ id, serverId, text, data }) =>
        historyRow(id, text.trimStart().slice(0, 120) || 'Text analysis', data.input.word_count, data.generated_at_utc, data.consensus, 'tab', serverId),
    ).join('') : '<p class="history-empty">Analyses from this tab will appear here.</p>';
}

function renderServerHistory() {
    elements.historyList.innerHTML = state.serverHistory.length ? state.serverHistory.map(item =>
        historyRow(item.id, item.content_sha256, item.word_count, item.stored_at, item, 'server'),
    ).join('') : '<p class="history-empty">No analyses are saved on this server.</p>';
}

function renderCurrentHistory() {
    const isServerHistory = state.historySource === 'server';
    if (isServerHistory) renderServerHistory();
    else renderHistory();
    elements.localHistoryBtn.setAttribute('aria-pressed', String(!isServerHistory));
    elements.loadHistoryBtn.setAttribute('aria-pressed', String(isServerHistory));
    elements.historyMoreBtn.classList.toggle('hidden', !isServerHistory || state.serverHistory.length >= state.serverHistoryTotal);
    updateCompareButton();
}

function cancelHistoryRequest() {
    state.historyRequest?.abort();
    state.historyRequest = null;
    setStatus(elements.historyStatus);
}

function showTabHistory() {
    cancelHistoryRequest();
    state.historySource = 'tab';
    renderCurrentHistory();
}

function loadHistoryItem(id) {
    const item = state.history.find(entry => entry.id === id);
    if (!item) return;
    cancelAnalysis();
    elements.textInput.value = item.text;
    restoreDeclaredConditions(item.data.input_conditions?.declared?.values);
    updateInputStats();
    setStatus(elements.analysisStatus);
    state.selectedHistory = { tabId: id, serverId: item.serverId };
    showAnalysis(item.data, item.elapsedMs, item.text);
    renderCurrentHistory();
    elements.trustCoverage.focus();
}

function startHistoryRequest() {
    state.historyRequest?.abort();
    const request = new AbortController();
    state.historyRequest = request;
    return request;
}

async function loadServerHistory(more = false) {
    if (more && state.historyRequest) return;
    state.historySource = 'server';
    renderCurrentHistory();
    setStatus(elements.historyStatus, 'Loading server history…');
    const request = startHistoryRequest();
    const previousCount = state.serverHistory.length;
    const limit = SERVER_HISTORY_PAGE_SIZE + (more ? previousCount : 0);
    try {
        const data = await requestJson(`/api/history?limit=${limit}`, { signal: request.signal });
        if (request.signal.aborted) return;
        state.serverHistory = data.entries || [];
        state.serverHistoryTotal = data.total;
        renderCurrentHistory();
        setStatus(elements.historyStatus, data.total > state.serverHistory.length
            ? `Showing ${state.serverHistory.length} of ${data.total} saved analyses.` : '');
        if (more && document.activeElement === elements.historyMoreBtn) {
            (elements.historyList.children[previousCount] ?? elements.loadHistoryBtn).focus();
        }
    } catch (error) {
        if (!request.signal.aborted) setStatus(elements.historyStatus, error.message, true);
    } finally {
        if (state.historyRequest === request) state.historyRequest = null;
    }
}

async function fetchHistoryBundle(id, signal) {
    const response = await requestJson(`/api/history/${encodeURIComponent(id)}`, { signal });
    return response.data;
}

async function loadHistoryItemById(id) {
    if (state.analysisRequest) {
        cancelAnalysis();
        clearResults();
    }
    const request = startHistoryRequest();
    setStatus(elements.historyStatus, 'Opening analysis…');
    try {
        const data = await fetchHistoryBundle(id, request.signal);
        if (request.signal.aborted) return;
        const fromTab = state.history.find(item => item.serverId === id);
        state.selectedHistory = { tabId: fromTab?.id, serverId: id };
        showAnalysis(data, null, fromTab?.text ?? null);
        renderCurrentHistory();
        setStatus(elements.analysisStatus);
        setStatus(elements.historyStatus, 'Opened a saved result. The editor still contains its draft.');
        elements.trustCoverage.focus();
    } catch (error) {
        if (!request.signal.aborted) setStatus(elements.historyStatus, error.message, true);
    } finally {
        if (state.historyRequest === request) state.historyRequest = null;
    }
}

async function exportAnalysis(format) {
    const data = state.currentAnalysis;
    if (!data) return;
    setStatus(elements.reportStatus);
    try {
        const response = await fetch('/api/export', postJson({ data, format }));
        if (!response.ok) throw new Error(`Download failed (${response.status}).`);
        const blob = await response.blob();
        const filename = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '')?.[1]
            ?? `textforensics-report-${Date.now()}.${format}`;
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        link.click();
        URL.revokeObjectURL(url);
    } catch (error) {
        setStatus(elements.reportStatus, error.message, true);
    }
}

function comparisonChoices() {
    const entries = state.historySource === 'tab' ? state.history : state.serverHistory;
    return entries.filter(item => !isCurrentHistoryItem(item.id, state.historySource, item.serverId));
}

function updateCompareButton() {
    elements.compareBtn.disabled = !state.currentAnalysis || !comparisonChoices().length;
    elements.compareBtn.title = elements.compareBtn.disabled ? 'Choose another analysis from history to compare' : '';
}

function openComparePicker() {
    const choices = comparisonChoices();
    if (!state.currentAnalysis || !choices.length) return;
    elements.compareSelect.innerHTML = choices.map(item => {
        const words = item.data?.input.word_count ?? item.word_count ?? 0;
        const stamp = item.data?.generated_at_utc ?? item.stored_at;
        const name = item.text?.trimStart().slice(0, 52) || item.content_sha256 || countLabel(words, 'word');
        const label = `${historyRunLabel(item.id, state.historySource)} · ${name} · ${formatTime(stamp)}`;
        return `<option value="${escapeAttr(item.id)}">${escapeHtml(label)}</option>`;
    }).join('');
    setStatus(elements.compareStatus);
    elements.comparePicker.showModal();
}

async function compareSelectedAnalysis(event) {
    event.preventDefault();
    const current = state.currentAnalysis;
    const id = elements.compareSelect.value;
    if (!current || !id || state.comparisonRequest) return;
    const source = state.historySource;
    const currentLabel = selectedRunLabel();
    const request = new AbortController();
    state.comparisonRequest = request;
    elements.submitCompareBtn.disabled = true;
    setStatus(elements.compareStatus, 'Comparing analyses…');
    try {
        const earlier = source === 'tab'
            ? state.history.find(item => item.id === id)?.data
            : await fetchHistoryBundle(id, request.signal);
        if (!earlier) throw new Error('That analysis is no longer available.');
        const comparison = await requestJson('/api/compare', postJson({ a: current, b: earlier }, request.signal));
        if (request.signal.aborted || state.currentAnalysis !== current) return;
        renderCompareView(comparison, current, earlier, currentLabel, historyRunLabel(id, source));
        elements.comparePicker.close();
        elements.compareTitle.focus();
    } catch (error) {
        if (!request.signal.aborted) setStatus(elements.compareStatus, error.message, true);
    } finally {
        state.comparisonRequest = null;
        elements.submitCompareBtn.disabled = false;
    }
}

function selectedRunLabel() {
    const { tabId, serverId } = state.selectedHistory ?? {};
    if (state.historySource === 'server' && serverId) return historyRunLabel(serverId, 'server');
    if (tabId) return historyRunLabel(tabId, 'tab');
    return serverId ? historyRunLabel(serverId, 'server') : '';
}

function renderCompareView(comparison, current, earlier, currentLabel = '', earlierLabel = '') {
    const summary = (analysis, label) => `<dl>
        ${label ? `<div class="compare-metric"><dt>Run</dt><dd>${escapeHtml(label)}</dd></div>` : ''}
        <div class="compare-metric"><dt>Submitted text</dt><dd>${escapeHtml(bundleIdentity(analysis))}</dd></div>
        <div class="compare-metric"><dt>Consensus</dt><dd>${escapeHtml(formatVerdict(analysis.consensus?.verdict))}</dd></div>
        <div class="compare-metric"><dt>Coverage</dt><dd>${escapeHtml(formatTrustState(analysis.trust_map?.overall))}</dd></div>
        <div class="compare-metric"><dt>Calibrated ensemble estimate</dt><dd>${escapeHtml(formatCalibratedProbability(analysis.consensus) ?? 'Not calibrated')}</dd></div>
    </dl>`;
    elements.compareASummary.innerHTML = summary(current, currentLabel);
    elements.compareBSummary.innerHTML = summary(earlier, earlierLabel);
    const indexDetectors = analysis => new Map(detectorRows(analysis).map(row => [row.detector_id, row]));
    const currentDetectors = indexDetectors(current);
    const earlierDetectors = indexDetectors(earlier);
    const scoreDeltas = new Map(comparison.detector_comparison.map(row => [row.detector_id, row.score_diff]));
    const detectorIds = [...new Set([...currentDetectors.keys(), ...earlierDetectors.keys()])].sort();
    const side = (label, evidence) => {
        const detail = [evidence.failure, evidence.nativeScore, evidence.calibration].filter(Boolean).join(' · ');
        return `<p>${label} ${verdictBadge(evidence.verdict)} ${escapeHtml(detail)}</p>`;
    };
    elements.compareDetectors.innerHTML = detectorIds.map(detectorId => {
        const currentEvidence = detectorEvidence(currentDetectors.get(detectorId));
        const earlierEvidence = detectorEvidence(earlierDetectors.get(detectorId));
        const scoreDiff = scoreDeltas.get(detectorId);
        const delta = currentEvidence.calibration && earlierEvidence.calibration && Number.isFinite(scoreDiff)
            ? `<p class="detector-meta">Other minus current ${scoreDiff > 0 ? '+' : ''}${(100 * scoreDiff).toFixed(1)} percentage points</p>`
            : '';
        const changed = currentEvidence.verdict !== earlierEvidence.verdict;
        return `<div class="compare-detector-item ${changed ? 'changed' : ''}">
            <div class="detector-name">${escapeHtml(detectorId)}</div>
            ${side('Current', currentEvidence)}
            ${side('Other', earlierEvidence)}
            ${delta}
        </div>`;
    }).join('') || '<p class="detector-empty">No detector observations to compare.</p>';
    elements.compareTrustMap.innerHTML = comparison.trust_map_comparison.map(row => {
        const name = dimensionLabel(row.dimension);
        const side = (label, key) => {
            const state = row[`state_${key}`];
            const reason = row[`reason_${key}`];
            return `<p>${label} ${state == null ? 'Not recorded' : trustBadge(state)}</p>
                ${reason ? `<p>${escapeHtml(reason)}</p>` : ''}
                ${trustNotes(`${label} ${name}`, row[`evidence_refs_${key}`], row[`limitations_${key}`])}`;
        };
        const changed = row.state_changed || row.context_changed;
        return `<div class="compare-trust-item ${changed ? 'changed' : ''}">
            <div class="detector-name">${escapeHtml(name)}</div>
            ${row.context_changed ? '<p class="detector-meta">Context changed</p>' : ''}
            ${side('Current', 'a')}
            ${side('Other', 'b')}
        </div>`;
    }).join('') || '<p class="trust-empty">No coverage dimensions to compare.</p>';
    const verdictChanged = comparison.summary.verdict_changed;
    const familiesChanged = comparison.summary.families_a !== comparison.summary.families_b;
    elements.compareVerdict.innerHTML = `<div class="compare-verdict-diff">
        <div class="verdict-item"><span>Consensus verdict</span><strong>${verdictChanged ? 'Changed' : 'Matched'}</strong></div>
        <div class="verdict-item"><span>Independent family count</span><strong>${familiesChanged ? 'Changed' : 'Matched'}</strong></div>
    </div>`;
    elements.compareView.classList.remove('hidden');
}

function closeCompareView() {
    elements.compareView.classList.add('hidden');
}
