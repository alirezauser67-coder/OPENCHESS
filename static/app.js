'use strict';

/* ==========================================================================
   OpenChess frontend
   ========================================================================== */

const FILES = 'abcdefgh';
const FILLED_GLYPHS = { K: '♚', Q: '♛', R: '♜', B: '♝', N: '♞', P: '♟' };
const WHITE_GLYPHS = { K: '♔', Q: '♕', R: '♖', B: '♗', N: '♘', P: '♙' };
const BLACK_GLYPHS = { K: '♚', Q: '♛', R: '♜', B: '♝', N: '♞', P: '♟' };
const PIECE_NAMES = { K: 'king', Q: 'queen', R: 'rook', B: 'bishop', N: 'knight', P: 'pawn' };
const PROMOTION_ORDER = ['q', 'r', 'b', 'n'];
const PROMOTION_NAMES = { q: 'Queen', r: 'Rook', b: 'Bishop', n: 'Knight' };
const MODE_ORDER = ['visionless', 'vision'];
const ERROR_TITLES = {
  vision_unsupported: 'Vision encoder unavailable',
  ai_unreachable: 'Local AI unreachable',
  ai_timeout: 'Local AI timed out',
  invalid_move: 'No legal move returned',
  ai_auth: 'AI authentication failed',
  ai_endpoint: 'AI endpoint not found',
  mode_disabled: 'Mode is turned off',
  stream_ended: 'AI stream ended early',
};
const REASON_LABELS = {
  checkmate: 'Checkmate',
  stalemate: 'Stalemate',
  'insufficient material': 'Insufficient material',
  '75-move rule': '75-move rule',
  'fivefold repetition': 'Fivefold repetition',
};

const el = {};
const state = {
  config: null,
  status: null,
  statusLoaded: false,
  statusLoading: false,
  statusError: null,
  statusCheckedAt: 0,
  statusPromise: null,
  game: null,
  draft: { mode: 'visionless', player_color: 'white', level: 'club' },
  orientation: 'white',
  selected: null,
  targets: new Map(),
  aiThinking: false,
  movePending: false,
  animatePly: null,
  resultDismissed: false,
  reviewPly: null,
  inspectPly: null,
  live: null,
  aiAbort: null,
  aiRunId: 0,
  timerId: null,
  pendingPromotion: null,
  startingGame: false,
  settingsOpen: false,
  settingsDraft: null,
  settingsSaving: false,
  historyOpen: false,
  historyLoading: false,
  historyEntries: [],
  historyTotal: 0,
  historyError: null,
  historyFilter: 'all',
  historyRequestId: 0,
  chatBusy: false,
  chatPending: null,
  endMessagePending: null,
  endMessageFailedFor: null,
  endMessageRetries: null,
  chatLanguage: (() => {
    try {
      return window.localStorage.getItem('openchess.chatLang') === 'fa' ? 'fa' : 'en';
    } catch (err) {
      return 'en';
    }
  })(),
};

/* ---------- Small helpers ---------- */

function cacheEls() {
  const ids = [
    'brandName', 'brandTag', 'chipMode', 'chipModeText', 'chipSideText', 'chipLevelText',
    'aiStatusBtn', 'aiStatusDot', 'aiStatusLabel', 'aiStatusModel', 'historyBtn', 'settingsBtn', 'newGameBtn',
    'aiStrip', 'aiName', 'aiThinkingBadge', 'aiCheckBadge', 'aiSub', 'aiCaptured', 'aiMaterial',
    'youStrip', 'youTurnBadge', 'youCheckBadge', 'youSub', 'youCaptured', 'youMaterial',
    'boardShell', 'board', 'boardThinking', 'boardThinkingText',
    'gameoverOverlay', 'gameoverEmblem', 'gameoverEyebrow', 'gameoverTitle', 'gameoverSub',
    'gameoverAi', 'gameoverAiText', 'gameoverAiMeta',
    'gameoverNewBtn', 'gameoverReviewBtn',
    'undoBtn', 'forceUndoBtn', 'flipBtn', 'copyFenBtn', 'turnNote', 'rematchBtn',
    'thinkingPanel', 'thinkingLive', 'returnLiveBtn', 'thinkingModeBadge', 'thinkingModel',
    'thinkingTimer', 'thinkingEmpty', 'thinkingStream', 'thinkingText', 'answerDraft',
    'answerDraftText', 'thinkingPlaceholder', 'stageTitle', 'stageSub', 'stageTrack',
    'thinkingError', 'errorTitle', 'errorCode', 'errorMessage', 'errorHint', 'errorDetailWrap',
    'errorDetail', 'retryAiBtn', 'errorSetupBtn', 'thinkingFoot', 'decisionKicker',
    'decisionMove', 'decisionComment', 'thinkingStats',
    'moveCount', 'copyPgnBtn', 'movesScroll', 'movesEmpty', 'movesList', 'fenMini',
    'moveInspector', 'closeMoveInspectorBtn', 'moveInspectorKicker', 'moveInspectorPiece',
    'moveInspectorTitle', 'moveInspectorDetail', 'moveInspectorSan', 'moveInspectorNote', 'moveInspectorMeta',
    'chatPanel', 'chatModeBadge', 'chatSub', 'chatScroll', 'chatEmpty', 'chatMessages', 'chatQuick',
    'chatForm', 'chatInput', 'chatSendBtn', 'chatHint', 'chatLangBtn',
    'newGameModal', 'closeModalBtn', 'modeGrid', 'colorSegment', 'levelSegment',
    'refreshStatusBtn', 'connectionList', 'modalConnDot', 'modalConnText', 'startGameBtn',
    'historyModal', 'closeHistoryBtn', 'closeHistoryFootBtn', 'historySummary', 'historyFilter',
    'historyRefreshBtn', 'historyClearBtn', 'historyList', 'historyEmpty',
    'settingsModal', 'closeSettingsBtn', 'cancelSettingsBtn', 'saveSettingsBtn', 'settingsModeWarning',
    'promotionModal', 'promotionOptions', 'cancelPromotionBtn', 'toasts',
  ];
  for (const id of ids) el[id] = document.getElementById(id);
}

function h(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function capitalize(value) {
  return value ? value[0].toUpperCase() + value.slice(1) : '';
}

function prettyReason(reason) {
  return REASON_LABELS[reason] || (reason ? capitalize(reason) : 'Game over');
}

function boardFromFen(fen) {
  const map = {};
  let rank = 7;
  let file = 0;
  const placement = fen.split(' ')[0];
  for (const ch of placement) {
    if (ch === '/') {
      rank -= 1;
      file = 0;
    } else if (ch >= '1' && ch <= '8') {
      file += Number(ch);
    } else {
      if (rank >= 0 && file >= 0 && file < 8) map[FILES[file] + (rank + 1)] = ch;
      file += 1;
    }
  }
  return map;
}

function isWhitePiece(symbol) {
  return symbol === symbol.toUpperCase();
}

function pieceColorName(symbol) {
  return isWhitePiece(symbol) ? 'white' : 'black';
}

function displayColRow(square, orientation) {
  const file = FILES.indexOf(square[0]);
  const rank = Number(square[1]) - 1;
  return orientation === 'black' ? [7 - file, rank] : [file, 7 - rank];
}

function formatDuration(ms) {
  const safe = Math.max(0, Number(ms) || 0);
  const totalSeconds = safe / 1000;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = Math.floor(totalSeconds % 60);
  const tenths = Math.floor(safe % 1000 / 100);
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}.${tenths}`;
}

function formatElapsedShort(ms) {
  const safe = Math.max(0, Number(ms) || 0);
  if (safe < 60000) return `${(safe / 1000).toFixed(1)}s`;
  const minutes = Math.floor(safe / 60000);
  const seconds = Math.round(safe % 60000 / 1000);
  return `${minutes}m ${seconds}s`;
}

function makeApiError(code, message, hint) {
  const err = new Error(message || 'Request failed.');
  err.code = code || 'error';
  err.hint = hint || '';
  return err;
}

async function apiFetch(url, options = {}) {
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    });
  } catch (err) {
    throw makeApiError('network_error', 'Cannot reach the OpenChess server. Is app.py still running?');
  }
  const contentType = response.headers.get('content-type') || '';
  let payload = null;
  if (contentType.includes('application/json')) {
    payload = await response.json().catch(() => null);
  }
  if (!response.ok) {
    const detail = payload && (payload.error || payload.detail);
    let code = `http_${response.status}`;
    let message = `Request failed (${response.status}).`;
    let hint = '';
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      code = detail.code || code;
      message = detail.message || message;
      hint = detail.hint || '';
    } else if (typeof detail === 'string') {
      message = detail;
    }
    throw makeApiError(code, message, hint);
  }
  return payload;
}

/* ---------- Toasts & sounds ---------- */

function toast(message, type = 'info', duration = 3800) {
  const icons = { info: 'i', success: '✓', error: '!' };
  const node = h('div', `toast ${type}`);
  node.appendChild(h('span', 'toast-icon', icons[type] || 'i'));
  node.appendChild(h('span', 'toast-text', message));
  el.toasts.appendChild(node);
  window.setTimeout(() => {
    node.classList.add('is-leaving');
    window.setTimeout(() => node.remove(), 230);
  }, duration);
}

let audioCtx = null;

function getAudioContext() {
  if (!state.config || !state.config.ui.sound) return null;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    if (!audioCtx) audioCtx = new AC();
    if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
    return audioCtx;
  } catch (err) {
    return null;
  }
}

function playTone(ctx, frequency, startAt, duration, type = 'sine', volume = 0.04, slideTo = null) {
  try {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(frequency, startAt);
    if (slideTo) osc.frequency.exponentialRampToValueAtTime(slideTo, startAt + duration);
    gain.gain.setValueAtTime(0.0001, startAt);
    gain.gain.exponentialRampToValueAtTime(volume, startAt + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, startAt + duration);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(startAt);
    osc.stop(startAt + duration + 0.03);
  } catch (err) {
    /* Audio is a nicety; ignore blocked or failed contexts. */
  }
}

function playMoveSound(kind = 'move') {
  const ctx = getAudioContext();
  if (!ctx) return;
  const t = ctx.currentTime + 0.004;
  if (kind === 'capture') {
    playTone(ctx, 190, t, 0.14, 'triangle', 0.075, 88);
    playTone(ctx, 640, t, 0.05, 'sine', 0.025, 280);
  } else {
    playTone(ctx, 360, t, 0.075, 'triangle', 0.05, 220);
    playTone(ctx, 920, t + 0.004, 0.035, 'sine', 0.02, 600);
  }
}

function playEndSound(status, playerColor) {
  const ctx = getAudioContext();
  if (!ctx) return;
  const t = ctx.currentTime + 0.03;
  if (!status.winner) {
    [392, 466.16, 392].forEach((freq, index) => playTone(ctx, freq, t + index * 0.11, 0.26, 'sine', 0.034));
  } else if (status.winner === playerColor) {
    [523.25, 659.25, 783.99, 1046.5].forEach((freq, index) => playTone(ctx, freq, t + index * 0.095, 0.32, 'sine', 0.044));
  } else {
    [392, 329.63, 261.63].forEach((freq, index) => playTone(ctx, freq, t + index * 0.13, 0.34, 'sine', 0.038));
  }
}

/* ---------- Configuration & AI status ---------- */

function modeMeta(key) {
  return (state.config && state.config.modes && state.config.modes[key]) || {
    key, label: key, description: '', enabled: true, model: '',
  };
}

function statusEntry(key) {
  return state.status && state.status.modes ? state.status.modes[key] : null;
}

function modeState(key) {
  const meta = modeMeta(key);
  const entry = statusEntry(key);
  if (meta.enabled === false) {
    return {
      selectable: false, dot: 'is-offline', state: 'Off', tone: 'off',
      note: `Turned off in config.json (modes.${key}.enabled = false).`,
    };
  }
  if (!state.status) {
    if (state.statusError) {
      return {
        selectable: false, dot: 'is-offline', state: 'Offline', tone: 'bad',
        note: 'Cannot reach the OpenChess server to check availability.',
      };
    }
    return {
      selectable: true, dot: 'is-loading', state: 'Checking', tone: 'check',
      note: 'Checking the local AI server…',
    };
  }
  if (!entry) {
    return {
      selectable: false, dot: 'is-offline', state: 'Offline', tone: 'bad',
      note: 'No status information was returned for this harness.',
    };
  }
  if (!entry.enabled) {
    return {
      selectable: false, dot: 'is-offline', state: 'Off', tone: 'off',
      note: entry.reason || `Turned off in config.json (modes.${key}.enabled = false).`,
    };
  }
  if (!entry.reachable) {
    return {
      selectable: false, dot: 'is-offline', state: 'Offline', tone: 'bad',
      note: entry.reason || 'The local AI server is not reachable.',
    };
  }
  if (entry.available === false) {
    return {
      selectable: false, dot: 'is-warn', state: 'Unavailable', tone: 'warn',
      note: entry.reason || entry.note || 'This harness is not available with the current model.',
    };
  }
  const note = entry.note || (entry.base_url ? `Endpoint ${entry.base_url}` : '');
  return { selectable: true, dot: 'is-online', state: 'Ready', tone: 'ok', note };
}

function applyConfig(cfg, opts = {}) {
  state.config = cfg;
  const defaults = cfg.defaults || {};
  if (opts.resetDraft || !state.draft) {
    state.draft = {
      mode: defaults.mode || 'visionless',
      player_color: defaults.player_color || 'white',
      level: defaults.level || 'club',
    };
  } else {
    if (!MODE_ORDER.includes(state.draft.mode)) state.draft.mode = defaults.mode || 'visionless';
    if (!(cfg.levels || []).some((lv) => lv.id === state.draft.level)) state.draft.level = defaults.level || 'club';
    if (state.draft.player_color !== 'white' && state.draft.player_color !== 'black') state.draft.player_color = 'white';
  }
  el.brandName.textContent = cfg.app.name || 'OpenChess';
  el.brandTag.textContent = cfg.app.tagline || '';
  document.title = `${cfg.app.name || 'OpenChess'} · ${cfg.app.tagline || 'Local AI Chess'}`;
  document.body.classList.toggle('no-anim', cfg.ui.animations === false);
  ensureDraftModeAvailable();
  renderPanelVisibility();
  if (state.modalOpen) renderModal();
  if (state.settingsOpen) renderSettings();
  if (state.game) renderAll();
  renderStatusPill();
}

async function loadConfig() {
  const cfg = await apiFetch('/api/config');
  applyConfig(cfg, { resetDraft: true });
}

async function refreshStatus() {
  if (state.statusPromise) return state.statusPromise;
  state.statusLoading = true;
  state.statusError = null;
  renderStatus();
  if (state.modalOpen) renderModal();
  const task = (async () => {
    try {
      state.status = await apiFetch('/api/status');
      state.statusError = null;
      state.statusCheckedAt = Date.now();
    } catch (err) {
      state.statusError = err;
      if (!state.status) state.status = null;
    } finally {
      state.statusLoading = false;
      state.statusPromise = null;
      renderStatus();
      if (state.modalOpen) {
        ensureDraftModeAvailable();
        renderModal();
      }
    }
    return state.status;
  })();
  state.statusPromise = task;
  return task;
}

function renderStatus() {
  renderStatusPill();
  if (state.modalOpen) renderModalConnection();
  updateStartButton();
}

function renderStatusPill() {
  const dot = el.aiStatusDot;
  dot.className = 'status-dot';
  if (!state.config) {
    dot.classList.add('is-loading');
    el.aiStatusLabel.textContent = 'Loading';
    el.aiStatusModel.textContent = 'Reading config…';
    return;
  }
  if (!state.status) {
    if (state.statusError) {
      dot.classList.add('is-offline');
      el.aiStatusLabel.textContent = 'Local AI offline';
      el.aiStatusModel.textContent = state.statusError.message || 'Cannot reach server';
    } else {
      dot.classList.add('is-loading');
      el.aiStatusLabel.textContent = 'Checking local AI';
      el.aiStatusModel.textContent = 'connecting…';
    }
    return;
  }
  const modeKey = (state.game && state.game.mode) || state.config.defaults.mode;
  const meta = modeMeta(modeKey);
  const entry = statusEntry(modeKey);
  if (entry && (!entry.enabled || entry.available === false) && entry.reachable !== false) {
    dot.classList.add('is-warn');
    el.aiStatusLabel.textContent = `${meta.label} unavailable`;
    el.aiStatusModel.textContent = entry.reason || 'Not available';
  } else if (entry && entry.reachable === false) {
    dot.classList.add('is-offline');
    el.aiStatusLabel.textContent = 'Local AI offline';
    el.aiStatusModel.textContent = entry.reason || state.status.base_url || 'Unreachable';
  } else {
    dot.classList.add('is-online');
    el.aiStatusLabel.textContent = 'Local AI online';
    const latency = typeof state.status.latency_ms === 'number' ? ` · ${state.status.latency_ms} ms` : '';
    el.aiStatusModel.textContent = `${(entry && entry.model) || state.status.model || 'local model'}${latency}`;
  }
}

function ensureDraftModeAvailable() {
  if (!state.config) return;
  if (modeState(state.draft.mode).selectable) return;
  const fallback = MODE_ORDER.find((key) => modeState(key).selectable);
  if (fallback) state.draft.mode = fallback;
}

/* ---------- New game modal ---------- */

function openNewGameModal() {
  if (!state.config) return;
  if (state.game && state.config) {
    state.draft.mode = state.game.mode;
    state.draft.player_color = state.game.player_color;
    state.draft.level = state.game.level.id;
  }
  state.modalOpen = true;
  ensureDraftModeAvailable();
  el.newGameModal.hidden = false;
  renderModal();
  refreshStatus();
  window.setTimeout(() => el.closeModalBtn.focus(), 30);
}

function closeNewGameModal() {
  el.newGameModal.hidden = true;
  state.modalOpen = false;
}

function renderModal() {
  if (!state.config) return;
  renderModeCards();
  renderColorSegment();
  renderLevelSegment();
  renderModalConnection();
  syncModalSelection();
  updateStartButton();
}

function renderModeCards() {
  const fragment = document.createDocumentFragment();
  for (const key of MODE_ORDER) {
    const meta = modeMeta(key);
    const avail = modeState(key);
    const card = h('button', 'mode-card');
    card.type = 'button';
    card.dataset.mode = key;
    card.disabled = !avail.selectable;
    card.setAttribute('aria-pressed', state.draft.mode === key ? 'true' : 'false');
    if (avail.note) card.title = avail.note;

    card.appendChild(h('span', 'mode-glyph', key === 'vision' ? 'IMG' : 'TXT'));

    const copy = h('span', 'mode-card-copy');
    const title = h('span', 'mode-card-title');
    title.appendChild(h('span', null, meta.label));
    title.appendChild(h('span', 'mode-radio'));
    copy.appendChild(title);
    copy.appendChild(h('span', 'mode-desc', meta.description || ''));

    const status = h('span', `mode-status ${avail.tone === 'ok' ? 'is-ok' : avail.tone === 'check' ? '' : avail.tone === 'off' ? '' : avail.tone === 'warn' ? 'is-warn' : 'is-bad'}`);
    const sdot = h('span', `status-dot ${avail.dot}`);
    status.appendChild(sdot);
    status.appendChild(h('span', null, avail.note || `${avail.state}`));
    copy.appendChild(status);

    card.appendChild(copy);
    card.addEventListener('click', () => {
      if (!modeState(key).selectable) return;
      state.draft.mode = key;
      syncModalSelection();
      updateStartButton();
    });
    fragment.appendChild(card);
  }
  el.modeGrid.replaceChildren(fragment);
}

function renderColorSegment() {
  for (const btn of el.colorSegment.querySelectorAll('button[data-color]')) {
    btn.classList.toggle('is-selected', btn.dataset.color === state.draft.player_color);
    btn.setAttribute('aria-pressed', btn.dataset.color === state.draft.player_color ? 'true' : 'false');
  }
}

function renderLevelSegment() {
  const fragment = document.createDocumentFragment();
  const levels = state.config.levels || [];
  for (const lv of levels) {
    const btn = h('button', 'level-btn');
    btn.type = 'button';
    btn.dataset.level = lv.id;
    btn.appendChild(h('span', null, lv.label));
    btn.appendChild(h('small', null, lv.rating || ''));
    btn.addEventListener('click', () => {
      state.draft.level = lv.id;
      syncModalSelection();
    });
    fragment.appendChild(btn);
  }
  el.levelSegment.replaceChildren(fragment);
}

function syncModalSelection() {
  for (const card of el.modeGrid.querySelectorAll('.mode-card')) {
    const on = card.dataset.mode === state.draft.mode;
    card.classList.toggle('is-selected', on);
    card.setAttribute('aria-pressed', on ? 'true' : 'false');
  }
  renderColorSegment();
  for (const btn of el.levelSegment.querySelectorAll('button[data-level]')) {
    const on = btn.dataset.level === state.draft.level;
    btn.classList.toggle('is-selected', on);
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  }
}

function renderModalConnection() {
  if (!state.config) return;
  let pillText = 'Checking…';
  let pillDot = 'status-dot is-loading';
  if (state.status) {
    if (state.status.online) {
      pillText = `Connected${state.statusError ? ' (last check failed)' : ''}`;
      pillDot = 'status-dot is-online';
    } else {
      pillText = 'Offline';
      pillDot = 'status-dot is-offline';
    }
  } else if (state.statusError) {
    pillText = 'Offline';
    pillDot = 'status-dot is-offline';
  }
  el.modalConnDot.className = pillDot;
  el.modalConnText.textContent = pillText;

  const fragment = document.createDocumentFragment();
  for (const key of MODE_ORDER) {
    const meta = modeMeta(key);
    const entry = statusEntry(key);
    const avail = modeState(key);
    const row = h('div', 'conn-row');
    row.appendChild(h('span', `status-dot ${avail.dot}`));

    const label = h('span', 'conn-label', meta.label);
    row.appendChild(label);

    const badge = h('span', `conn-state ${avail.tone === 'ok' ? 'is-ready' : avail.tone === 'warn' || avail.tone === 'check' ? 'is-warn' : avail.tone === 'off' ? 'is-off' : 'is-bad'}`, avail.state);
    row.appendChild(badge);

    const modelLine = h('span', 'conn-model', '');
    const modelBits = [];
    if (meta.enabled === false) modelBits.push('disabled in config.json');
    else {
      if ((entry && entry.model) || meta.model) modelBits.push((entry && entry.model) || meta.model);
      const url = (entry && entry.base_url) || meta.base_url;
      if (url) modelBits.push(url.replace(/^https?:\/\//, ''));
    }
    modelLine.textContent = modelBits.join(' · ') || 'No model configured';
    modelLine.title = modelLine.textContent;
    row.appendChild(modelLine);

    const note = avail.note || '';
    if (note) {
      const noteNode = h('span', `conn-note ${avail.tone === 'bad' ? 'is-bad' : avail.tone === 'warn' ? 'is-warn' : ''}`, note);
      row.appendChild(noteNode);
    }
    fragment.appendChild(row);
  }
  el.connectionList.replaceChildren(fragment);
}

function updateStartButton() {
  if (!state.config) return;
  const avail = modeState(state.draft.mode);
  const waitingForStatus = !state.status && state.statusLoading;
  const disabled = state.startingGame || !avail.selectable || waitingForStatus;
  el.startGameBtn.disabled = disabled;
  el.startGameBtn.title = disabled && !state.startingGame
    ? (avail.selectable ? 'Checking the local AI server…' : avail.note || 'This harness is not available.')
    : '';
  const label = state.startingGame ? 'Starting…' : waitingForStatus ? 'Checking AI…' : 'Start game ';
  if (el.startGameBtn.firstChild && el.startGameBtn.firstChild.nodeType === Node.TEXT_NODE) {
    el.startGameBtn.firstChild.nodeValue = label;
  }
}

function cancelActiveAiRun() {
  state.aiRunId += 1;
  if (state.aiAbort) {
    try { state.aiAbort.abort(); } catch (err) { /* ignore */ }
    state.aiAbort = null;
  }
  stopThinkingTimer();
  state.aiThinking = false;
}

function adoptNewGame(game) {
  cancelActiveAiRun();
  state.live = null;
  state.reviewPly = null;
  state.inspectPly = null;
  state.selected = null;
  state.targets.clear();
  state.animatePly = null;
  state.resultDismissed = false;
  state.pendingPromotion = null;
  state.movePending = false;
  state.aiThinking = false;
  state.chatBusy = false;
  state.chatPending = null;
  state.endMessagePending = null;
  state.endMessageFailedFor = null;
  state.endMessageRetries = null;
  state.orientation = (state.config && state.config.ui.auto_orient_board) ? game.player_color : 'white';
  state.game = game;
  closePromotionModal();
  renderAll();
  if (game.turn === game.ai_color && !game.status.over) {
    const gameId = game.id;
    window.setTimeout(() => {
      if (state.game && state.game.id === gameId) runAiMove();
    }, 420);
  }
}

async function startNewGame(payload) {
  if (state.startingGame) return;
  state.startingGame = true;
  updateStartButton();
  try {
    const data = await apiFetch('/api/game', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    state.startingGame = false;
    closeNewGameModal();
    adoptNewGame(data.game);
  } catch (err) {
    state.startingGame = false;
    updateStartButton();
    toast(err.message || 'Could not start the game.', 'error', 5000);
  }
}

function startGameFromModal() {
  if (state.startingGame || !state.config) return;
  const avail = modeState(state.draft.mode);
  if (!avail.selectable) {
    toast(avail.note || 'Choose an available AI harness first.', 'error');
    return;
  }
  startNewGame({ ...state.draft });
}

function rematch() {
  const game = state.game;
  if (!game) return;
  if (!modeState(game.mode).selectable) {
    openNewGameModal();
    toast('That harness is not available right now. Pick another one.', 'info');
    return;
  }
  startNewGame({ mode: game.mode, player_color: game.player_color, level: game.level.id });
}

/* ---------- Settings ---------- */

function readSettingPath(obj, path) {
  return path.split('.').reduce((node, key) => (node && typeof node === 'object' ? node[key] : undefined), obj);
}

function writeSettingPath(target, path, value) {
  const keys = path.split('.');
  let node = target;
  for (let i = 0; i < keys.length - 1; i += 1) {
    if (!node[keys[i]] || typeof node[keys[i]] !== 'object') node[keys[i]] = {};
    node = node[keys[i]];
  }
  node[keys[keys.length - 1]] = value;
}

function settingsDraftFromConfig(cfg) {
  const memory = (cfg && cfg.memory) || {};
  const ui = (cfg && cfg.ui) || {};
  const modes = (cfg && cfg.modes) || {};
  const ai = (cfg && cfg.ai) || {};
  const boolOr = (value, fallback) => (typeof value === 'boolean' ? value : fallback);
  const numOr = (value, fallback) => (Number.isFinite(Number(value)) ? Number(value) : fallback);
  return {
    ai: {
      max_tokens: Math.max(16, Math.min(131072, Math.round(numOr(ai.max_tokens, 4096)))),
    },
    memory: {
      remember_plan: boolOr(memory.remember_plan, true),
      memory_turns: numOr(memory.memory_turns, 3),
      memory_chars: numOr(memory.memory_chars, 1000),
      full_context: boolOr(memory.full_context, true),
      plan_handoff: boolOr(memory.plan_handoff, true),
      ai_can_ask_undo: boolOr(memory.ai_can_ask_undo, true),
      force_undo_enabled: boolOr(memory.force_undo_enabled, false),
    },
    modes: {
      vision: { enabled: boolOr(modes.vision && modes.vision.enabled, true) },
      visionless: { enabled: boolOr(modes.visionless && modes.visionless.enabled, true) },
    },
    ui: {
      show_thinking: boolOr(ui.show_thinking, true),
      autoscroll_thinking: boolOr(ui.autoscroll_thinking, true),
      auto_orient_board: boolOr(ui.auto_orient_board, true),
      sound: boolOr(ui.sound, true),
      animations: boolOr(ui.animations, true),
    },
  };
}

function renderPanelVisibility() {
  if (!state.config || !el.thinkingPanel) return;
  el.thinkingPanel.hidden = state.config.ui.show_thinking === false;
}

function openSettingsModal() {
  if (!state.config) return;
  state.settingsDraft = settingsDraftFromConfig(state.config);
  state.settingsSaving = false;
  state.settingsOpen = true;
  el.settingsModal.hidden = false;
  renderSettings();
  window.setTimeout(() => el.closeSettingsBtn.focus(), 30);
}

function closeSettingsModal() {
  if (state.settingsSaving) return;
  el.settingsModal.hidden = true;
  state.settingsOpen = false;
  state.settingsDraft = null;
}

function updateSettingOutputs() {
  const draft = state.settingsDraft;
  if (!draft) return;
  const modal = el.settingsModal;
  const remember = draft.memory.remember_plan;
  const fullContext = !!draft.memory.full_context;
  const turns = Math.max(0, Number(draft.memory.memory_turns) || 0);
  const chars = Math.max(0, Number(draft.memory.memory_chars) || 0);
  const turnsInput = modal.querySelector('input[data-setting="memory.memory_turns"]');
  const charsInput = modal.querySelector('input[data-setting="memory.memory_chars"]');
  const turnsRow = modal.querySelector('[data-memory-row="turns"]');
  const charsRow = modal.querySelector('[data-memory-row="chars"]');
  const rememberRow = modal.querySelector('[data-memory-row="remember"]');
  if (turnsInput) {
    turnsInput.value = String(turns);
    turnsInput.disabled = state.settingsSaving || !remember || fullContext;
  }
  if (charsInput) {
    charsInput.value = String(chars);
    charsInput.disabled = state.settingsSaving || !remember || turns === 0 || fullContext;
  }
  if (turnsRow) turnsRow.classList.toggle('is-disabled', !remember || fullContext);
  if (charsRow) charsRow.classList.toggle('is-disabled', !remember || turns === 0 || fullContext);
  if (rememberRow) rememberRow.classList.toggle('is-disabled', fullContext);
  const turnsOut = modal.querySelector('[data-output-for="memory.memory_turns"]');
  if (turnsOut) turnsOut.textContent = fullContext ? 'Full context' : (!remember || turns === 0 ? 'Off' : `${turns} ${turns === 1 ? 'move' : 'moves'}`);
  const charsOut = modal.querySelector('[data-output-for="memory.memory_chars"]');
  if (charsOut) charsOut.textContent = fullContext ? 'Full context' : `${chars} chars`;
  const maxTokensInput = el.maxTokensInput || modal.querySelector('[data-setting="ai.max_tokens"]');
  if (maxTokensInput) {
    const maxTokens = Math.round(Number(draft.ai.max_tokens) || 0);
    if (document.activeElement !== maxTokensInput) maxTokensInput.value = String(maxTokens);
    const validTokens = maxTokens >= 16 && maxTokens <= 131072;
    maxTokensInput.disabled = state.settingsSaving;
    maxTokensInput.classList.toggle('is-invalid', !validTokens);
  }
  for (const preset of modal.querySelectorAll('[data-max-tokens]')) {
    preset.disabled = state.settingsSaving;
    preset.classList.toggle('is-active', Number(preset.dataset.maxTokens) === Number(draft.ai.max_tokens));
  }
}

function renderSettings() {
  const draft = state.settingsDraft;
  if (!draft || !el.settingsModal) return;
  for (const input of el.settingsModal.querySelectorAll('input[type="checkbox"][data-setting]')) {
    input.checked = !!readSettingPath(draft, input.dataset.setting);
    input.disabled = state.settingsSaving;
  }
  updateSettingOutputs();
  const keepHarness = draft.modes.vision.enabled || draft.modes.visionless.enabled;
  el.settingsModeWarning.hidden = keepHarness;
  const validTokens = Number(draft.ai.max_tokens) >= 16 && Number(draft.ai.max_tokens) <= 131072;
  el.saveSettingsBtn.disabled = state.settingsSaving || !keepHarness || !validTokens;
  el.saveSettingsBtn.textContent = state.settingsSaving ? 'Saving…' : 'Save settings';
  el.cancelSettingsBtn.disabled = state.settingsSaving;
  el.closeSettingsBtn.disabled = state.settingsSaving;
}

function onSettingControl(input) {
  if (!state.settingsDraft || !input || !input.dataset.setting) return;
  let value;
  if (input.type === 'checkbox') value = input.checked;
  else {
    if (input.value === '' || input.value == null) value = NaN;
    else value = Number(input.value);
    if (!Number.isFinite(value)) {
      if (input.type === 'number') {
        state.settingsDraft.ai.max_tokens = NaN;
        renderSettings();
      }
      return;
    }
  }
  writeSettingPath(state.settingsDraft, input.dataset.setting, value);
  if (input.type === 'checkbox') renderSettings();
  else if (input.type === 'number') renderSettings();
  else updateSettingOutputs();
}

function setMaxTokensPreset(value) {
  if (!state.settingsDraft || state.settingsSaving) return;
  state.settingsDraft.ai.max_tokens = value;
  if (el.maxTokensInput) el.maxTokensInput.value = String(value);
  renderSettings();
}

async function saveSettings() {
  if (state.settingsSaving || !state.settingsDraft) return;
  const draft = state.settingsDraft;
  if (!draft.modes.vision.enabled && !draft.modes.visionless.enabled) {
    toast('Keep at least one harness enabled.', 'error');
    return;
  }
  const maxTokens = Number(draft.ai && draft.ai.max_tokens);
  if (!Number.isFinite(maxTokens) || maxTokens < 16 || maxTokens > 131072) {
    toast('Max tokens per move must be a whole number between 16 and 131072.', 'error', 5200);
    renderSettings();
    return;
  }
  draft.ai.max_tokens = Math.round(maxTokens);
  state.settingsSaving = true;
  renderSettings();
  try {
    const data = await apiFetch('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(draft),
    });
    state.settingsSaving = false;
    closeSettingsModal();
    const previousMode = state.game ? state.game.mode : null;
    applyConfig(data);
    toast('Settings saved to config.json.', 'success');
    refreshStatus();
    if (previousMode && !modeMeta(previousMode).enabled && state.game && state.game.mode === previousMode) {
      toast(`${modeMeta(previousMode).label} is now off. Turn it back on or start a new game to keep playing.`, 'info', 6000);
    }
  } catch (err) {
    state.settingsSaving = false;
    renderSettings();
    toast(err.message || 'Could not save settings.', 'error', 5200);
  }
}

/* ---------- AI chat history ---------- */

function formatHistoryTime(ts) {
  const date = new Date((Number(ts) || 0) * 1000);
  if (Number.isNaN(date.getTime()) || !ts) return '';
  return date.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function openHistoryModal() {
  if (!state.config) return;
  state.historyOpen = true;
  state.historyError = null;
  el.historyFilter.value = state.historyFilter;
  el.historyModal.hidden = false;
  renderHistory();
  fetchHistory();
  window.setTimeout(() => el.closeHistoryBtn.focus(), 30);
}

function closeHistoryModal() {
  state.historyOpen = false;
  state.historyRequestId += 1;
  state.historyLoading = false;
  el.historyModal.hidden = true;
}

async function fetchHistory() {
  if (!state.historyOpen) return;
  const requestId = ++state.historyRequestId;
  state.historyLoading = true;
  state.historyError = null;
  renderHistory();
  try {
    const filter = state.historyFilter && state.historyFilter !== 'all'
      ? `&mode=${encodeURIComponent(state.historyFilter)}`
      : '';
    const data = await apiFetch(`/api/history?limit=150${filter}`);
    if (requestId !== state.historyRequestId) return;
    state.historyEntries = Array.isArray(data.entries) ? data.entries : [];
    state.historyTotal = Number(data.total) || state.historyEntries.length;
    state.historyLoading = false;
    renderHistory();
  } catch (err) {
    if (requestId !== state.historyRequestId) return;
    state.historyLoading = false;
    state.historyError = err;
    renderHistory();
  }
}

function buildHistoryChat(entry, open) {
  const details = h('details', 'history-chat');
  if (open) details.open = true;
  const summary = h('summary');
  const moveNo = entry.move_number != null ? entry.move_number : '?';
  summary.appendChild(h('span', 'history-move-chip', `Move ${moveNo} · ${entry.san || entry.uci || '?'}`));
  summary.appendChild(h('span', 'history-comment', entry.comment || 'No coaching note.'));
  const metaBits = [];
  if (entry.attempts) metaBits.push(`attempt ${entry.attempts}`);
  if (entry.elapsed_ms != null) metaBits.push(formatElapsedShort(entry.elapsed_ms));
  if (metaBits.length) summary.appendChild(h('span', 'history-chat-meta', metaBits.join(' · ')));
  summary.appendChild(h('span', 'history-chevron', '▸'));
  details.appendChild(summary);

  const body = h('div', 'history-chat-body');
  const addBlock = (label, text, tagName) => {
    if (!text) return;
    const block = h('div', 'history-block');
    const head = h('div', 'history-block-head');
    head.appendChild(h('span', null, label));
    block.appendChild(head);
    block.appendChild(h(tagName, null, text));
    body.appendChild(block);
  };
  const thinking = String(entry.thinking || '').trim();
  addBlock('Reasoning', thinking || 'No reasoning trace was returned for this move.', 'pre');
  addBlock('Final answer', String(entry.answer || '').trim(), 'pre');
  addBlock('Coaching note', String(entry.comment || '').trim(), 'p');
  addBlock('Plan handed to next move', String(entry.plan || '').trim(), 'p');

  const statBits = [];
  if (entry.mode) statBits.push(modeMeta(entry.mode).label || entry.mode);
  if (entry.model) statBits.push(entry.model);
  if (entry.attempts) statBits.push(`attempt ${entry.attempts}`);
  if (entry.elapsed_ms != null) statBits.push(formatElapsedShort(entry.elapsed_ms));
  if (entry.usage && typeof entry.usage.total_tokens === 'number') statBits.push(`${entry.usage.total_tokens} tokens`);
  if (statBits.length) {
    const stats = h('div', 'history-stats');
    for (const bit of statBits) stats.appendChild(h('span', null, bit));
    body.appendChild(stats);
  }
  details.appendChild(body);
  return details;
}

function buildHistoryGroup(group, openFirst) {
  const first = group.entries[0];
  const card = h('article', 'history-game');
  const head = h('header', 'history-game-head');
  const copy = h('div');
  const title = h('div', 'history-game-title');
  const meta = modeMeta(first.mode);
  title.appendChild(h('span', `mode-badge${first.mode === 'vision' ? ' vision' : ''}`, String(meta.label || first.mode || 'AI').toUpperCase()));
  const isCurrent = !!(state.game && state.game.id === group.game_id);
  title.appendChild(h('strong', null, isCurrent ? 'Current game' : 'Previous game'));
  copy.appendChild(title);
  const level = first.level || {};
  const metaBits = [`You played ${capitalize(first.player_color || '?')}`];
  if (level.label) metaBits.push(`${level.label}${level.rating ? ` ${level.rating}` : ''}`);
  if (first.model) metaBits.push(first.model);
  metaBits.push(`${group.entries.length} AI ${group.entries.length === 1 ? 'reply' : 'replies'}`);
  copy.appendChild(h('div', 'history-game-meta', metaBits.join(' · ')));
  head.appendChild(copy);
  head.appendChild(h('time', 'history-game-time', formatHistoryTime(first.created_at)));
  card.appendChild(head);

  group.entries.forEach((entry, index) => {
    card.appendChild(buildHistoryChat(entry, openFirst && index === 0));
  });
  return card;
}

function renderHistory() {
  if (!state.historyOpen) return;
  const list = el.historyList;
  const empty = el.historyEmpty;
  list.replaceChildren();
  empty.hidden = true;

  if (state.historyLoading) {
    el.historySummary.textContent = 'Loading saved AI chats…';
    el.historyClearBtn.disabled = true;
    list.appendChild(h('div', 'history-loading', 'Reading history.json…'));
    return;
  }
  if (state.historyError) {
    el.historySummary.textContent = 'History unavailable';
    el.historyClearBtn.disabled = true;
    list.appendChild(h('div', 'history-error', state.historyError.message || 'Could not load AI chat history.'));
    return;
  }

  const entries = state.historyEntries || [];
  el.historyClearBtn.disabled = entries.length === 0;
  const total = state.historyTotal || entries.length;
  const filterLabel = state.historyFilter && state.historyFilter !== 'all'
    ? ` ${modeMeta(state.historyFilter).label || state.historyFilter}`
    : '';
  if (!entries.length) {
    el.historySummary.textContent = 'No saved AI chats yet';
    empty.hidden = false;
    return;
  }
  el.historySummary.textContent = `${total} saved${filterLabel} AI chat${total === 1 ? '' : 's'} · newest first`;

  const groups = [];
  const byGame = new Map();
  for (const entry of entries) {
    const key = entry.game_id || 'unknown';
    let group = byGame.get(key);
    if (!group) {
      group = { game_id: key, entries: [] };
      byGame.set(key, group);
      groups.push(group);
    }
    group.entries.push(entry);
  }
  groups.forEach((group, index) => list.appendChild(buildHistoryGroup(group, index === 0)));
}

async function clearHistory() {
  if (!state.historyEntries || !state.historyEntries.length) return;
  if (!window.confirm('Clear all saved AI chat history? This cannot be undone.')) return;
  el.historyClearBtn.disabled = true;
  try {
    await apiFetch('/api/history', { method: 'DELETE' });
    state.historyEntries = [];
    state.historyTotal = 0;
    state.historyError = null;
    state.historyLoading = false;
    renderHistory();
    toast('AI chat history cleared.', 'info');
  } catch (err) {
    renderHistory();
    toast(err.message || 'Could not clear AI chat history.', 'error');
  }
}

/* ---------- Table talk (chat with the AI opponent) ---------- */

function formatChatTime(ts) {
  const date = new Date((Number(ts) || 0) * 1000);
  if (!ts || Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function buildChatBubble(entry) {
  const isUser = entry.role === 'user';
  const wrap = h('div', `chat-msg ${isUser ? 'user' : 'ai'}`);
  wrap.appendChild(h('span', 'chat-avatar', isUser ? '♟' : '♞'));
  const content = h('div', 'chat-msg-wrap');
  const bubble = h('div', 'chat-bubble', String(entry.text || ''));
  bubble.setAttribute('dir', 'auto');
  content.appendChild(bubble);
  const metaBits = [isUser ? 'You' : 'OpenChess AI'];
  const at = formatChatTime(entry.at);
  if (at) metaBits.push(at);
  if (!isUser && entry.elapsed_ms != null) metaBits.push(formatElapsedShort(entry.elapsed_ms));
  if (!isUser && entry.language === 'fa') metaBits.push('فارسی');
  content.appendChild(h('div', 'chat-msg-meta', metaBits.join(' · ')));
  const actions = (!isUser && entry.actions && typeof entry.actions === 'object') ? entry.actions : {};
  const chips = [];
  if (actions.undo === 'accepted') chips.push(['Takeback accepted', 'is-good']);
  else if (actions.undo === 'refused') chips.push(['Takeback declined', 'is-warn']);
  if (actions.plan === 'dropped') chips.push(['Old plan dropped', 'is-good']);
  else if (actions.plan === 'kept') chips.push(['Plan kept', 'is-warn']);
  if (actions.ask_undo === 'requested') chips.push(['Asked to take back its move', 'is-warn']);
  else if (actions.ask_undo === 'accepted') chips.push(['Takeback granted', 'is-good']);
  else if (actions.ask_undo === 'declined') chips.push(['Takeback refused', 'is-warn']);
  if (chips.length) {
    const row = h('div', 'chat-action-chips');
    for (const [label, cls] of chips) row.appendChild(h('span', `chat-action-chip ${cls}`, label));
    content.appendChild(row);
  }
  wrap.appendChild(content);
  return wrap;
}

function buildAiUndoRequest(request) {
  const wrap = h('div', 'chat-undo-request');
  wrap.appendChild(h('div', 'chat-undo-title', 'AI wants to take back its move'));
  const reason = h('div', 'chat-undo-reason', String(request.reason || 'I think that last move was a mistake.'));
  reason.setAttribute('dir', 'auto');
  wrap.appendChild(reason);
  const row = h('div', 'chat-undo-actions');
  const accept = h('button', 'btn btn-primary btn-sm', 'Yes, let it rethink');
  accept.type = 'button';
  accept.addEventListener('click', () => decideAiUndo(true));
  const refuse = h('button', 'btn btn-ghost btn-sm', 'No, keep the move');
  refuse.type = 'button';
  refuse.addEventListener('click', () => decideAiUndo(false));
  row.appendChild(accept);
  row.appendChild(refuse);
  wrap.appendChild(row);
  return wrap;
}

async function decideAiUndo(accept) {
  const game = state.game;
  if (!game || state.chatBusy || state.aiThinking || state.movePending) return;
  state.chatBusy = true;
  renderChat();
  try {
    const data = await apiFetch(`/api/game/${encodeURIComponent(game.id)}/undo-request`, {
      method: 'POST',
      body: JSON.stringify({ accept }),
    });
    if (!state.game || state.game.id !== game.id) return;
    applyGameState(data.game);
    toast(accept ? 'The AI is taking its move back.' : 'You told the AI to keep its move.', 'success');
    if (data.ai_should_move) window.setTimeout(() => runAiMove(), 120);
  } catch (err) {
    toast(err.message || 'Could not answer the AI request.', 'error', 5200);
    await syncGame();
  } finally {
    state.chatBusy = false;
    renderAll();
  }
}

function buildChatTypingBubble(pendingText) {
  const fragment = document.createDocumentFragment();
  if (pendingText) {
    const userWrap = h('div', 'chat-msg user');
    userWrap.appendChild(h('span', 'chat-avatar', '♟'));
    const content = h('div', 'chat-msg-wrap');
    content.appendChild(h('div', 'chat-bubble', pendingText));
    content.appendChild(h('div', 'chat-msg-meta', 'You · sending…'));
    userWrap.appendChild(content);
    fragment.appendChild(userWrap);
  }
  const wrap = h('div', 'chat-msg ai');
  wrap.appendChild(h('span', 'chat-avatar', '♞'));
  const content = h('div', 'chat-msg-wrap');
  const typing = h('div', 'chat-typing');
  typing.setAttribute('aria-label', 'OpenChess AI is typing');
  typing.appendChild(h('i'));
  typing.appendChild(h('i'));
  typing.appendChild(h('i'));
  content.appendChild(typing);
  content.appendChild(h('div', 'chat-msg-meta', 'OpenChess AI · thinking of a reply…'));
  wrap.appendChild(content);
  fragment.appendChild(wrap);
  return fragment;
}

function renderChat() {
  if (!el.chatPanel) return;
  const game = state.game;
  const chat = (game && Array.isArray(game.chat)) ? game.chat : [];
  const busy = state.chatBusy;
  const thinking = state.aiThinking || state.movePending;
  const pendingText = busy && state.chatPending ? state.chatPending.text : '';
  const blocked = !game || busy || thinking;

  if (game) {
    const meta = modeMeta(game.mode);
    el.chatModeBadge.textContent = String(meta.label || game.mode || '').toUpperCase();
    el.chatModeBadge.classList.toggle('vision', game.mode === 'vision');
    const langNote = state.chatLanguage === 'fa' ? ' · Replies in Persian (فارسی)' : '';
    el.chatSub.textContent = `The same ${meta.label || 'AI'} opponent (${game.level.label} ${game.level.rating}) answers in character${langNote}.`;
  }

  if (el.chatLangBtn) {
    const fa = state.chatLanguage === 'fa';
    el.chatLangBtn.classList.toggle('is-active', fa);
    el.chatLangBtn.setAttribute('aria-pressed', fa ? 'true' : 'false');
    el.chatLangBtn.title = fa
      ? 'Persian replies are on — click for English'
      : 'Make the AI reply in Persian (Farsi)';
    el.chatLangBtn.disabled = busy;
  }

  el.chatEmpty.hidden = chat.length > 0 || !!pendingText || !!(game && game.ai_undo_request);
  const fragment = document.createDocumentFragment();
  for (const entry of chat) fragment.appendChild(buildChatBubble(entry));
  if (game && game.ai_undo_request && !busy) fragment.appendChild(buildAiUndoRequest(game.ai_undo_request));
  if (busy) fragment.appendChild(buildChatTypingBubble(pendingText));
  el.chatMessages.replaceChildren(fragment);

  if (el.chatInput) {
    const idlePlaceholder = state.chatLanguage === 'fa' ? 'پیام خود را به حریف بنویسید…' : 'Message your opponent…';
    el.chatInput.disabled = blocked;
    el.chatInput.placeholder = thinking && !busy
      ? 'Wait for the AI move to finish…'
      : busy ? 'Waiting for the AI reply…' : idlePlaceholder;
  }
  if (el.chatSendBtn) el.chatSendBtn.disabled = blocked || !el.chatInput.value.trim();
  el.chatHint.textContent = busy
    ? 'OpenChess is thinking of a reply…'
    : thinking
      ? 'AI is busy with its move — chat again in a moment.'
      : state.chatLanguage === 'fa'
        ? 'فارسی روشن · Enter to send'
        : 'Enter to send · Shift+Enter new line';
  for (const btn of el.chatQuick.querySelectorAll('button')) btn.disabled = blocked;
  el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
}

async function sendChatMessage(rawText) {
  const game = state.game;
  const message = String(rawText || '').trim();
  if (!game || state.chatBusy) return;
  if (state.aiThinking || state.movePending) {
    toast('Wait for the AI to finish its move before messaging it.', 'info');
    return;
  }
  if (!message) {
    el.chatInput.focus();
    return;
  }
  if (message.length > 600) {
    toast('Keep chat messages under 600 characters.', 'info');
    return;
  }
  const gameId = game.id;
  state.chatBusy = true;
  state.chatPending = { text: message };
  el.chatInput.value = '';
  renderChat();
  try {
    const data = await apiFetch(`/api/game/${encodeURIComponent(gameId)}/chat`, {
      method: 'POST',
      body: JSON.stringify({ message, language: state.chatLanguage }),
    });
    if (!state.game || state.game.id !== gameId) return;
    const actions = (data.reply && data.reply.actions) || {};
    state.chatBusy = false;
    state.chatPending = null;
    if (actions.undo === 'accepted') {
      state.reviewPly = null;
      state.inspectPly = null;
    }
    applyGameState(data.game, {});
    if (actions.undo === 'accepted') toast('The AI accepted your takeback.', 'success');
    else if (actions.undo === 'refused') toast('The AI declined the takeback.', 'info');
    if (actions.plan === 'dropped') toast('The AI dropped its old plan.', 'info');
    if (!el.chatInput.disabled) el.chatInput.focus();
  } catch (err) {
    if (!state.game || state.game.id !== gameId) return;
    const pendingText = state.chatPending ? state.chatPending.text : message;
    state.chatBusy = false;
    state.chatPending = null;
    if (el.chatInput && !el.chatInput.value) el.chatInput.value = pendingText;
    renderChat();
    toast(err.message || 'The AI could not reply right now.', 'error', 4800);
  }
}

/* ---------- Game helpers ---------- */

function isPlayerTurn() {
  const game = state.game;
  return !!game && !game.status.over && game.turn === game.player_color;
}

function clearSelection() {
  state.selected = null;
  state.targets.clear();
}

function displayPos(square) {
  const file = FILES.indexOf(square[0]);
  const rank = Number(square[1]) - 1;
  const col = state.orientation === 'black' ? 7 - file : file;
  const row = state.orientation === 'black' ? rank : 7 - rank;
  return { col, row };
}

function latestThoughtPly() {
  const moves = (state.game && state.game.moves) || [];
  for (let i = moves.length - 1; i >= 0; i -= 1) {
    const entry = moves[i];
    if (entry.by === 'ai' && (entry.thinking || entry.answer || entry.comment || entry.plan)) return entry.ply;
  }
  return null;
}

function thoughtEntry(ply) {
  if (ply == null || !state.game) return null;
  return state.game.moves.find((entry) => entry.ply === ply) || null;
}

function applyGameState(game, opts = {}) {
  const prevOver = !!(state.game && state.game.id === game.id && state.game.status.over);
  state.game = game;
  clearSelection();
  const lastEntry = game.moves.length ? game.moves[game.moves.length - 1] : null;
  state.animatePly = opts.animate && lastEntry ? lastEntry.ply : null;
  if (game.status.over && !prevOver) state.resultDismissed = false;
  renderAll();
}

function announceMove(entry) {
  const game = state.game;
  if (!game || !entry) return;
  const sound = !state.config || state.config.ui.sound !== false;
  if (sound) playMoveSound(String(entry.san || '').includes('x') ? 'capture' : 'move');
  if (game.status.over && sound) {
    window.setTimeout(() => {
      if (state.game && state.game.id === game.id) playEndSound(game.status, game.player_color);
    }, 140);
  }
}

async function syncGame() {
  const game = state.game;
  if (!game) return;
  try {
    const data = await apiFetch(`/api/game/${encodeURIComponent(game.id)}`);
    if (state.game && state.game.id === game.id) applyGameState(data.game, {});
  } catch (err) { /* stale game; ignore */ }
}

/* ---------- Rendering: shell ---------- */

function renderAll() {
  if (!state.game || !state.config) return;
  const game = state.game;
  renderPanelVisibility();
  renderTopChips();
  renderBoard();
  renderPlayers();
  renderControls();
  renderMoves();
  renderThinking();
  renderChat();
  renderGameOver();
  el.fenMini.textContent = `FEN ${game.fen}`;
  el.fenMini.title = game.fen;
}

function renderTopChips() {
  const game = state.game;
  const meta = modeMeta(game.mode);
  const dot = el.chipMode.querySelector('.chip-dot');
  if (dot) dot.className = `chip-dot ${game.mode}`;
  el.chipModeText.textContent = `${meta.label} harness`;
  el.chipSideText.textContent = `You: ${capitalize(game.player_color)}`;
  el.chipLevelText.textContent = `${game.level.label} ${game.level.rating}`;
}

function renderControls() {
  const game = state.game;
  el.undoBtn.disabled = !game.can_undo || state.aiThinking || state.movePending;
  const forceEnabled = !!(state.config && state.config.memory && state.config.memory.force_undo_enabled);
  el.forceUndoBtn.hidden = !forceEnabled;
  el.forceUndoBtn.disabled = !forceEnabled || !game.moves.length || state.aiThinking || state.movePending || state.chatBusy;
  el.rematchBtn.hidden = !game.status.over;
  let text = '';
  let cls = 'turn-note';
  if (game.status.over) {
    text = `Game over · ${game.status.result || ''}`;
  } else if (state.aiThinking) {
    text = 'AI is thinking…';
    cls += ' is-thinking';
  } else if (state.movePending) {
    text = 'Sending move…';
  } else if (game.turn === game.player_color) {
    text = 'Your move';
    cls += ' is-your-turn';
  } else {
    text = 'AI to move';
    cls += ' is-thinking';
  }
  el.turnNote.className = cls;
  el.turnNote.textContent = text;
}

/* ---------- Rendering: board ---------- */

function renderBoard() {
  const game = state.game;
  const pieces = boardFromFen(game.fen);
  const canAct = isPlayerTurn() && !state.aiThinking && !state.movePending && !state.pendingPromotion;
  const last = game.last_move;
  const inspected = state.inspectPly != null ? thoughtEntry(state.inspectPly) : null;
  const fragment = document.createDocumentFragment();
  let animateSq = null;
  let animateDx = 0;
  let animateDy = 0;
  if (state.animatePly && last) {
    animateSq = last.to;
    const from = displayPos(last.from);
    const to = displayPos(last.to);
    animateDx = from.col - to.col;
    animateDy = from.row - to.row;
  }

  for (let row = 0; row < 8; row += 1) {
    for (let col = 0; col < 8; col += 1) {
      const fileIndex = state.orientation === 'black' ? 7 - col : col;
      const rankIndex = state.orientation === 'black' ? row : 7 - row;
      const square = FILES[fileIndex] + String(rankIndex + 1);
      const isLight = (fileIndex + rankIndex) % 2 === 1;
      const symbol = pieces[square];
      const ownPiece = !!symbol && pieceColorName(symbol) === game.player_color;
      const targetMoves = state.targets.get(square) || null;
      const isTarget = ownPiece && !targetMoves ? false : !!targetMoves;
      const isCaptureTarget = !!targetMoves && targetMoves.some((move) => move.capture);

      const classes = ['sq', isLight ? 'light' : 'dark'];
      if (last && (square === last.from || square === last.to)) classes.push('last');
      if (inspected && square === inspected.from) classes.push('inspect-from');
      if (inspected && square === inspected.to) classes.push('inspect-to');
      if (state.selected === square) classes.push('selected');
      if (game.check_square === square) classes.push('check');
      if (isTarget) {
        classes.push('target');
        if (isCaptureTarget) classes.push('capture-target');
      }
      if (canAct && (ownPiece || isTarget)) classes.push('interactive');

      const button = h('button', classes.join(' '));
      button.type = 'button';
      button.dataset.square = square;
      button.setAttribute('aria-label', square + (symbol ? `, ${pieceColorName(symbol)} ${PIECE_NAMES[symbol.toUpperCase()] || 'piece'}` : ', empty'));
      if (canAct && ownPiece) button.setAttribute('aria-pressed', state.selected === square ? 'true' : 'false');

      if (symbol) {
        const piece = h('span', `piece ${pieceColorName(symbol)}`, FILLED_GLYPHS[symbol.toUpperCase()] || '?');
        if (square === animateSq && (animateDx !== 0 || animateDy !== 0)) {
          piece.classList.add('arrived');
          piece.style.setProperty('--dx', String(animateDx));
          piece.style.setProperty('--dy', String(animateDy));
        }
        button.appendChild(piece);
      }
      if (row === 7) button.appendChild(h('span', 'coord coord-file', square[0]));
      if (col === 0) button.appendChild(h('span', 'coord coord-rank', square[1]));
      fragment.appendChild(button);
    }
  }
  el.board.replaceChildren(fragment);
  el.board.dataset.orientation = state.orientation;
}

function onBoardClick(square) {
  const game = state.game;
  if (!game || !square || state.pendingPromotion) return;
  if (!isPlayerTurn() || state.aiThinking || state.movePending) return;

  if (state.selected && state.targets.has(square)) {
    const from = state.selected;
    const options = state.targets.get(square);
    if (options.length > 1) {
      openPromotionModal(from, square, options);
      return;
    }
    clearSelection();
    submitHumanMove({ from, to: square, promotion: options[0].promotion || undefined });
    return;
  }

  const pieces = boardFromFen(game.fen);
  const symbol = pieces[square];
  if (symbol && pieceColorName(symbol) === game.player_color) {
    if (state.selected === square) {
      clearSelection();
      renderBoard();
    } else {
      selectSquare(square);
    }
  } else if (state.selected) {
    clearSelection();
    renderBoard();
  }
}

function selectSquare(square) {
  const game = state.game;
  clearSelection();
  state.selected = square;
  for (const move of game.legal_moves) {
    if (move.from !== square) continue;
    if (!state.targets.has(move.to)) state.targets.set(move.to, []);
    state.targets.get(move.to).push(move);
  }
  renderBoard();
}

/* ---------- Promotion ---------- */

function openPromotionModal(from, to, options) {
  state.pendingPromotion = { from, to, options };
  const fragment = document.createDocumentFragment();
  const black = state.game.player_color === 'black';
  for (const key of PROMOTION_ORDER) {
    const move = options.find((item) => item.promotion === key);
    if (!move) continue;
    const btn = h('button', 'promotion-option');
    btn.type = 'button';
    btn.dataset.promotion = key;
    btn.appendChild(h('span', `promo-piece${black ? ' black' : ''}`, FILLED_GLYPHS[key.toUpperCase()]));
    btn.appendChild(h('small', null, PROMOTION_NAMES[key]));
    btn.addEventListener('click', () => choosePromotion(key));
    fragment.appendChild(btn);
  }
  el.promotionOptions.replaceChildren(fragment);
  el.promotionModal.hidden = false;
  renderBoard();
  const first = el.promotionOptions.querySelector('button');
  if (first) first.focus();
}

function closePromotionModal() {
  state.pendingPromotion = null;
  el.promotionModal.hidden = true;
  el.promotionOptions.replaceChildren();
}

function choosePromotion(key) {
  const pending = state.pendingPromotion;
  if (!pending) return;
  closePromotionModal();
  clearSelection();
  submitHumanMove({ from: pending.from, to: pending.to, promotion: key });
}

/* ---------- Rendering: players ---------- */

function renderPlayers() {
  const game = state.game;
  const ui = state.config.ui;
  const stage = el.boardShell.closest('.board-stage');
  const flipped = state.orientation !== game.player_color;
  if (stage) stage.classList.toggle('is-flipped', flipped);

  el.aiName.textContent = 'OpenChess AI';
  const modelLabel = (state.status && statusEntry(game.mode) && statusEntry(game.mode).model) || modeMeta(game.mode).model || '';
  el.aiSub.textContent = `${capitalize(game.ai_color)} · ${modeMeta(game.mode).label} harness · ${game.level.label} ${game.level.rating}`;
  el.aiSub.title = modelLabel;
  el.youSub.textContent = `${capitalize(game.player_color)} · Human`;

  el.aiThinkingBadge.hidden = !state.aiThinking;
  const yourTurn = isPlayerTurn() && !state.aiThinking && !state.movePending;
  el.youTurnBadge.hidden = !yourTurn;
  el.youTurnBadge.textContent = yourTurn ? 'Your move' : '';
  el.youTurnBadge.classList.toggle('thinking-badge', true);
  el.youTurnBadge.style.display = yourTurn ? '' : 'none';
  el.youTurnBadge.hidden = !yourTurn;

  const aiChecked = !!(game.in_check && game.turn === game.ai_color);
  const youChecked = !!(game.in_check && game.turn === game.player_color);
  el.aiCheckBadge.hidden = !aiChecked;
  el.youCheckBadge.hidden = !youChecked;

  el.aiStrip.classList.toggle('is-active', !game.status.over && (state.aiThinking || game.turn === game.ai_color));
  el.youStrip.classList.toggle('is-active', yourTurn);

  renderCaptured(el.aiCaptured, game.captured[game.ai_color] || []);
  renderCaptured(el.youCaptured, game.captured[game.player_color] || []);

  const aiDiff = (game.material[game.ai_color] || 0) - (game.material[game.player_color] || 0);
  const youDiff = -aiDiff;
  el.aiMaterial.textContent = aiDiff > 0 ? `+${aiDiff}` : '';
  el.youMaterial.textContent = youDiff > 0 ? `+${youDiff}` : '';
  el.youMaterial.style.color = '';
  el.aiMaterial.style.color = '';

  el.boardThinking.hidden = !state.aiThinking;
  el.boardThinkingText.textContent = (state.live && state.live.stageMessage) || 'AI is thinking';

  if (ui.auto_orient_board && !state.orientationLocked) {
    // Orientation is chosen on game adoption; Flip only changes state.orientation.
  }
}

function renderCaptured(container, symbols) {
  const order = { q: 9, r: 5, b: 3, n: 3, p: 1 };
  const sorted = [...symbols].sort((a, b) => (order[b.toLowerCase()] || 0) - (order[a.toLowerCase()] || 0));
  const fragment = document.createDocumentFragment();
  for (const symbol of sorted) {
    fragment.appendChild(h('span', `cap ${pieceColorName(symbol)}`, FILLED_GLYPHS[symbol.toUpperCase()] || '?'));
  }
  container.replaceChildren(fragment);
}

/* ---------- Rendering: moves ---------- */

function renderMoves() {
  const game = state.game;
  const moves = game.moves;
  el.moveCount.textContent = String(Math.ceil(moves.length / 2));
  el.movesEmpty.hidden = moves.length > 0;

  const highlighted = state.reviewPly != null
    ? state.reviewPly
    : (state.aiThinking || state.inspectPly != null ? null : latestThoughtPly());
  const fragment = document.createDocumentFragment();

  for (let i = 0; i < moves.length; i += 2) {
    const row = h('div', 'move-row');
    row.appendChild(h('span', 'move-no', `${i / 2 + 1}.`));
    row.appendChild(buildMoveCell(moves[i], highlighted));
    row.appendChild(buildMoveCell(moves[i + 1] || null, highlighted));
    fragment.appendChild(row);
  }

  if (game.status.over) {
    const result = h('div', 'result-row');
    let label = 'Draw';
    if (game.status.winner) label = game.status.winner === game.player_color ? 'You win' : 'AI wins';
    result.appendChild(h('span', null, `${label} · ${prettyReason(game.status.reason)}`));
    result.appendChild(h('span', 'result-score', game.status.result || ''));
    fragment.appendChild(result);
  }
  el.movesList.replaceChildren(fragment);
  renderMoveInspector();
  el.movesScroll.scrollTop = el.movesScroll.scrollHeight;
}

function buildMoveCell(entry, highlightedPly) {
  if (!entry) {
    const empty = h('span', 'move-cell is-empty', '…');
    empty.setAttribute('aria-hidden', 'true');
    return empty;
  }
  const classes = ['move-cell'];
  if (entry.by === 'ai') classes.push('ai');
  if (highlightedPly === entry.ply) classes.push('is-review');
  if (state.inspectPly === entry.ply) classes.push('is-inspected');
  const cell = h('button', classes.join(' '));
  cell.type = 'button';
  cell.appendChild(h('span', null, entry.san || entry.uci));
  if (entry.by === 'ai') {
    const star = h('span', 'ai-star', '✦');
    star.setAttribute('aria-hidden', 'true');
    cell.appendChild(star);
  }
  const actor = entry.by === 'ai' ? 'AI' : 'You';
  const label = entry.san || entry.uci;
  cell.title = `Show what happened: ${label} (${actor})`;
  cell.setAttribute('aria-label', `Move ${Math.ceil(entry.ply / 2)}, ${actor} played ${label}. Show move details.`);
  cell.setAttribute('aria-pressed', state.inspectPly === entry.ply ? 'true' : 'false');
  cell.addEventListener('click', () => inspectMove(entry));
  return cell;
}

function inspectMove(entry) {
  const same = state.inspectPly === entry.ply;
  state.inspectPly = same ? null : entry.ply;
  const hasThought = entry.by === 'ai' && !!(entry.thinking || entry.answer || entry.comment || entry.plan);
  if (hasThought) {
    if (same) state.reviewPly = null;
    else state.reviewPly = entry.ply === latestThoughtPly() ? null : entry.ply;
  } else if (!same && state.reviewPly != null && state.reviewPly !== latestThoughtPly()) {
    state.reviewPly = null;
  }
  renderThinking();
  renderMoves();
  renderBoard();
}

function pieceKindFromMove(entry) {
  const san = String(entry.san || '');
  if (san.startsWith('O-O')) return 'K';
  const first = san[0];
  if (first && 'KQRBN'.includes(first)) return first;
  return 'P';
}

function describeMove(entry) {
  const kind = pieceKindFromMove(entry);
  const pieceName = PIECE_NAMES[kind] || 'piece';
  const side = entry.color === 'white' ? 'White' : 'Black';
  const from = entry.from || '?';
  const to = entry.to || '?';
  const san = String(entry.san || entry.uci || '');
  const bits = [];
  if (san.startsWith('O-O-O')) bits.push(`${side} castles queenside (${from} → ${to})`);
  else if (san.startsWith('O-O')) bits.push(`${side} castles kingside (${from} → ${to})`);
  else bits.push(`${side} ${pieceName} ${from} → ${to}`);
  if (entry.captured) {
    const capturedKind = String(entry.captured).toUpperCase();
    const capturedColor = String(entry.captured) === capturedKind ? 'white' : 'black';
    const enPassant = kind === 'P' && ((from[1] === '5' && to[1] === '6') || (from[1] === '4' && to[1] === '3'));
    bits.push(`captures ${capturedColor} ${PIECE_NAMES[capturedKind] || 'piece'}${enPassant ? ' en passant' : ''}`);
  }
  if (entry.promotion) bits.push(`promotes to ${PIECE_NAMES[String(entry.promotion).toUpperCase()] || entry.promotion}`);
  if (san.includes('#')) bits.push('checkmate');
  else if (san.includes('+') || entry.check) bits.push('check');
  return { kind, title: `${from} → ${to}`, detail: bits.join(' · ') };
}

function renderMoveInspector() {
  if (!el.moveInspector) return;
  const entry = state.inspectPly != null ? thoughtEntry(state.inspectPly) : null;
  if (!entry) {
    el.moveInspector.hidden = true;
    return;
  }
  const info = describeMove(entry);
  const actor = entry.by === 'ai' ? 'AI' : 'You';
  el.moveInspector.hidden = false;
  el.moveInspectorKicker.textContent = `Move ${Math.ceil(entry.ply / 2)} · ${capitalize(entry.color)} · ${actor}`;
  el.moveInspectorPiece.textContent = FILLED_GLYPHS[info.kind] || FILLED_GLYPHS.P;
  el.moveInspectorPiece.className = `move-inspector-piece ${entry.color === 'white' ? 'white' : 'black'}`;
  el.moveInspectorTitle.textContent = info.title;
  el.moveInspectorDetail.textContent = info.detail;
  el.moveInspectorSan.textContent = entry.san || entry.uci || '';
  const note = entry.by === 'ai' ? String(entry.comment || '').trim() : '';
  const plan = entry.by === 'ai' ? String(entry.plan || '').trim() : '';
  const noteText = [note && `AI note: ${note}`, plan && `Next plan: ${plan}`].filter(Boolean).join('\n');
  el.moveInspectorNote.hidden = !noteText;
  el.moveInspectorNote.textContent = noteText;

  const chips = [entry.by === 'ai' ? 'AI move' : 'Your move'];
  if (entry.uci) chips.push(`UCI ${entry.uci}`);
  if (entry.by === 'ai') {
    if (entry.mode) chips.push(`${modeMeta(entry.mode).label || entry.mode} harness`);
    if (entry.attempts) chips.push(`attempt ${entry.attempts}`);
    if (entry.elapsed_ms != null) chips.push(formatElapsedShort(entry.elapsed_ms));
    if (entry.usage && typeof entry.usage.total_tokens === 'number') chips.push(`${entry.usage.total_tokens} tokens`);
    if (entry.model) chips.push(entry.model);
    if (entry.thinking || entry.answer || entry.comment || entry.plan) chips.push('reasoning shown in AI Thinking');
  }
  const fragment = document.createDocumentFragment();
  for (const chip of chips) fragment.appendChild(h('span', null, chip));
  el.moveInspectorMeta.replaceChildren(fragment);
}

function closeMoveInspector() {
  if (state.inspectPly == null) return;
  state.inspectPly = null;
  renderMoves();
  renderBoard();
}

/* ---------- Rendering: game over ---------- */

async function ensureEndMessage() {
  const game = state && state.game;
  if (!game || !game.status.over || game.end_message) return;
  const key = `${game.id}:${game.fen}:${game.moves.length}`;
  if (state.endMessagePending === key || state.endMessageFailedFor === key) return;
  state.endMessagePending = key;
  renderGameOver();
  try {
    const data = await apiFetch(`/api/game/${encodeURIComponent(game.id)}/end-message`, {
      method: 'POST',
      body: JSON.stringify({ language: state.chatLanguage }),
    });
    if (state.endMessagePending === key) state.endMessagePending = null;
    if (!state.game || state.game.id !== game.id) return;
    if (state.game.status.over && state.game.fen === data.game.fen && data.message) {
      state.endMessageRetries = null;
      state.game.end_message = data.message;
      renderGameOver();
    }
  } catch (err) {
    if (state.endMessagePending === key) state.endMessagePending = null;
    if (!state.game || state.game.id !== game.id) return;
    // The AI move stream may still be releasing the game lock for a moment.
    if (err.code === 'ai_thinking') {
      const tries = state.endMessageRetries && state.endMessageRetries.key === key ? state.endMessageRetries.count : 0;
      if (tries < 6) {
        state.endMessageRetries = { key, count: tries + 1 };
        state.endMessagePending = key;
        renderGameOver();
        window.setTimeout(() => {
          if (state.endMessagePending === key) state.endMessagePending = null;
          if (state.game && state.game.id === game.id) ensureEndMessage();
        }, 500);
        return;
      }
    }
    state.endMessageFailedFor = key;
    renderGameOver();
  }
}

function renderGameOver() {
  const game = state.game;
  const over = game.status.over;
  const show = over && !state.resultDismissed;
  el.gameoverOverlay.hidden = !show;
  el.rematchBtn.hidden = !over;
  if (!over || !show) return;
  const card = el.gameoverOverlay.querySelector('.gameover-card');
  const status = game.status;
  card.classList.remove('is-loss', 'is-draw');
  if (!status.winner) {
    card.classList.add('is-draw');
    el.gameoverEmblem.textContent = '½';
    el.gameoverTitle.textContent = 'Draw';
    el.gameoverSub.textContent = `${status.result || '1/2-1/2'} · ${prettyReason(status.reason)}`;
  } else if (status.winner === game.player_color) {
    el.gameoverEmblem.textContent = '♛';
    el.gameoverTitle.textContent = 'You win!';
    el.gameoverSub.textContent = `${status.result || ''} · ${prettyReason(status.reason)}`;
  } else {
    card.classList.add('is-loss');
    el.gameoverEmblem.textContent = '♚';
    el.gameoverTitle.textContent = 'The AI wins';
    el.gameoverSub.textContent = `${status.result || ''} · ${prettyReason(status.reason)}`;
  }
  el.gameoverEyebrow.textContent = prettyReason(status.reason);

  const endKey = `${game.id}:${game.fen}:${game.moves.length}`;
  const endMsg = game.end_message;
  if (endMsg && endMsg.text) {
    el.gameoverAi.hidden = false;
    el.gameoverAi.classList.remove('is-typing');
    el.gameoverAiText.textContent = endMsg.text;
    el.gameoverAiText.setAttribute('dir', 'auto');
    const bits = ['OpenChess AI'];
    if (endMsg.mode) bits.push(modeMeta(endMsg.mode).label || endMsg.mode);
    if (endMsg.language === 'fa') bits.push('فارسی');
    el.gameoverAiMeta.textContent = bits.join(' · ');
  } else if (state.endMessagePending === endKey) {
    el.gameoverAi.hidden = false;
    el.gameoverAi.classList.add('is-typing');
    el.gameoverAiText.textContent = 'OpenChess is typing its verdict';
    el.gameoverAiText.removeAttribute('dir');
    el.gameoverAiMeta.textContent = 'OpenChess AI';
  } else {
    el.gameoverAi.hidden = true;
    el.gameoverAi.classList.remove('is-typing');
    if (state.endMessageFailedFor !== endKey) window.setTimeout(ensureEndMessage, 0);
  }
}

/* ---------- Human moves & controls ---------- */

async function submitHumanMove(payload) {
  const game = state.game;
  if (!game || state.movePending || state.aiThinking) return;
  state.movePending = true;
  clearSelection();
  renderBoard();
  renderControls();
  try {
    const data = await apiFetch(`/api/game/${encodeURIComponent(game.id)}/move`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    if (!state.game || state.game.id !== game.id) return;
    state.movePending = false;
    const newMoves = data.game.moves;
    const entry = newMoves.length ? newMoves[newMoves.length - 1] : null;
    applyGameState(data.game, { animate: true });
    if (entry) announceMove(entry);
    if (data.game.turn === data.game.ai_color && !data.game.status.over) {
      runAiMove();
    }
  } catch (err) {
    if (!state.game || state.game.id !== game.id) return;
    state.movePending = false;
    renderAll();
    toast(err.message || 'That move could not be played.', 'error', 4600);
    if (err.code === 'ai_thinking' || err.code === 'game_over' || err.code === 'not_your_turn') syncGame();
  }
}

function undoMove() {
  const game = state.game;
  if (!game || state.aiThinking || state.movePending || state.chatBusy) return;
  const message = state.chatLanguage === 'fa'
    ? 'آیا میتونم حرکت آخرم رو پس بگیرم؟'
    : 'Can I take back my last move?';
  sendChatMessage(message);
}

async function forceUndo() {
  const game = state.game;
  if (!game || state.aiThinking || state.movePending || state.chatBusy) return;
  state.movePending = true;
  renderControls();
  try {
    const data = await apiFetch(`/api/game/${encodeURIComponent(game.id)}/force-undo`, {
      method: 'POST',
      body: '{}',
    });
    if (!state.game || state.game.id !== game.id) return;
    state.movePending = false;
    state.live = null;
    state.reviewPly = null;
    state.inspectPly = null;
    applyGameState(data.game, {});
    toast('Move taken back without asking the AI.', 'info', 2600);
  } catch (err) {
    if (!state.game || state.game.id !== game.id) return;
    state.movePending = false;
    renderAll();
    toast(err.message || 'Nothing to force undo.', 'error', 3400);
  }
}

function flipBoard() {
  if (!state.game) return;
  state.orientation = state.orientation === 'white' ? 'black' : 'white';
  renderBoard();
  renderPlayers();
}

async function copyText(text, okMessage) {
  if (!text) return;
  let copied = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      copied = true;
    }
  } catch (err) { copied = false; }
  if (!copied) {
    try {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      copied = document.execCommand('copy');
      area.remove();
    } catch (err) { copied = false; }
  }
  toast(copied ? okMessage : 'Copy failed — select the text and copy it manually.', copied ? 'success' : 'error', 2600);
}

/* ---------- Thinking panel ---------- */

function appendTextNode(container, text) {
  if (!text) return;
  const last = container.lastChild;
  if (last && last.nodeType === Node.TEXT_NODE) {
    last.appendData(text);
  } else {
    container.appendChild(document.createTextNode(text));
  }
}

function scrollThinkingBottom() {
  el.thinkingStream.scrollTop = el.thinkingStream.scrollHeight;
}

function setPanelView(view) {
  el.thinkingEmpty.hidden = view !== 'empty';
  el.thinkingStream.hidden = view !== 'stream';
  el.thinkingPlaceholder.hidden = view !== 'placeholder';
  el.thinkingError.hidden = view !== 'error';
}

function applyThinkingMeta(modeKey, model, timerText) {
  const mode = modeKey || (state.game && state.game.mode) || 'visionless';
  const label = modeMeta(mode).label || mode;
  el.thinkingModeBadge.textContent = String(label).toUpperCase();
  el.thinkingModeBadge.classList.toggle('vision', mode === 'vision');
  const modelText = model || modeMeta(mode).model || (state.game && statusEntry(state.game.mode) && statusEntry(state.game.mode).model) || '—';
  el.thinkingModel.textContent = modelText;
  el.thinkingModel.title = modelText;
  el.thinkingTimer.textContent = timerText;
}

function startThinkingTimer() {
  stopThinkingTimer();
  state.timerId = window.setInterval(() => {
    const live = state.live;
    if (!state.aiThinking || !live || live.phase !== 'active') return;
    if (state.reviewPly != null) return;
    el.thinkingTimer.textContent = formatDuration(performance.now() - live.startedAt);
  }, 100);
}

function stopThinkingTimer() {
  if (state.timerId != null) {
    window.clearInterval(state.timerId);
    state.timerId = null;
  }
}

function renderThinking() {
  if (!state.game || !state.config) return;
  const live = state.live;
  const thinking = state.aiThinking;
  const reviewing = state.reviewPly != null;
  el.thinkingFoot.hidden = true;
  el.thinkingLive.hidden = !thinking;
  el.returnLiveBtn.hidden = !(thinking && reviewing);

  if (thinking && reviewing) {
    const entry = thoughtEntry(state.reviewPly);
    if (entry) {
      renderThoughtEntry(entry, true);
      return;
    }
  }
  if (thinking) {
    renderLiveActive(live);
    return;
  }

  const errorVisible = !reviewing && live && live.phase === 'error';
  if (!errorVisible) {
    const ply = reviewing ? state.reviewPly : latestThoughtPly();
    const entry = ply != null ? thoughtEntry(ply) : null;
    if (entry) {
      renderThoughtEntry(entry, false);
      return;
    }
  }
  if (errorVisible) {
    renderLiveError(live);
    return;
  }
  renderThinkingEmpty();
}

function renderThinkingEmpty() {
  const game = state.game;
  applyThinkingMeta(game.mode, '', '00:00.0');
  setPanelView('empty');
  el.thinkingText.textContent = '';
  el.thinkingText.classList.remove('is-live', 'is-empty', 'is-placeholder-note');
  el.answerDraft.hidden = true;
  el.answerDraftText.textContent = '';
  el.thinkingFoot.hidden = true;
  el.returnLiveBtn.hidden = true;
}

function renderThoughtEntry(entry, liveElsewhere) {
  applyThinkingMeta(entry.mode, entry.model, formatDuration(entry.elapsed_ms));
  setPanelView('stream');
  const thinkingText = (entry.thinking || '').trim();
  const hasThinking = !!thinkingText;
  el.thinkingText.textContent = hasThinking ? thinkingText : 'No reasoning trace was returned for this move.';
  el.thinkingText.classList.remove('is-live');
  el.thinkingText.classList.toggle('is-empty', false);
  el.thinkingText.classList.toggle('is-placeholder-note', !hasThinking);
  const answer = (entry.answer || '').trim();
  el.answerDraft.hidden = !answer;
  el.answerDraftText.textContent = answer;
  el.thinkingStream.scrollTop = 0;
  fillDecision(entry);
  if (liveElsewhere) el.thinkingFoot.hidden = false;
}

function fillDecision(entry) {
  el.thinkingFoot.hidden = false;
  el.decisionKicker.textContent = `AI played · move ${entry.ply} · ${capitalize(entry.color)}`;
  el.decisionMove.textContent = entry.san || entry.uci || '—';
  el.decisionMove.title = entry.uci || '';
  const comment = String(entry.comment || '').trim();
  const plan = String(entry.plan || '').trim();
  el.decisionComment.textContent = plan ? `${comment ? comment + ' ' : ''}(Next plan: ${plan})` : comment;
  const stats = [];
  if (entry.attempts) stats.push(`attempt ${entry.attempts}`);
  if (entry.elapsed_ms != null) stats.push(formatElapsedShort(entry.elapsed_ms));
  if (entry.mode) stats.push(modeMeta(entry.mode).label || entry.mode);
  if (entry.model) stats.push(entry.model);
  if (entry.usage && typeof entry.usage.total_tokens === 'number') stats.push(`${entry.usage.total_tokens} tokens`);
  const fragment = document.createDocumentFragment();
  for (const item of stats) fragment.appendChild(h('span', null, item));
  el.thinkingStats.replaceChildren(fragment);
}

function renderLiveActive(live) {
  if (!live) return;
  const elapsed = live.phase === 'active' ? performance.now() - live.startedAt : 0;
  applyThinkingMeta(live.mode, live.model, formatDuration(elapsed));
  const hasThinking = !!live.thinking;
  const hasAnswer = !!live.answer;
  if (!hasThinking && !hasAnswer) {
    setPanelView('placeholder');
    updatePlaceholder(live);
    return;
  }
  setPanelView('stream');
  el.thinkingText.textContent = live.thinking;
  el.thinkingText.classList.remove('is-placeholder-note');
  el.thinkingText.classList.toggle('is-empty', !hasThinking);
  el.thinkingText.classList.toggle('is-live', true);
  el.answerDraft.hidden = !hasAnswer;
  el.answerDraftText.textContent = live.answer;
  if (state.config.ui.autoscroll_thinking !== false) scrollThinkingBottom();
}

const STAGE_TITLES = {
  preparing: 'Reading the position',
  rendering: 'Rendering the board image',
  requesting: 'Waiting for the local model',
  retrying: 'Asking for a correction',
  thinking: 'Model is thinking',
};
const STAGE_ACTIVE = {
  preparing: 'preparing',
  rendering: 'rendering',
  requesting: 'requesting',
  retrying: 'requesting',
  thinking: 'thinking',
};

function updatePlaceholder(live) {
  el.stageTitle.textContent = STAGE_TITLES[live.stage] || 'Asking the local model';
  const attempt = live.maxAttempts > 1 ? `Attempt ${Math.min(live.attempt || 1, live.maxAttempts)} of ${live.maxAttempts} · ` : '';
  el.stageSub.textContent = `${attempt}${live.stageMessage || 'Preparing the request…'}`;
  const allSteps = ['preparing', 'rendering', 'requesting', 'thinking'];
  const list = allSteps.filter((step) => step !== 'rendering' || live.mode === 'vision');
  const active = STAGE_ACTIVE[live.stage] || 'requesting';
  const activeIndex = Math.max(0, list.indexOf(active));
  for (const node of el.stageTrack.querySelectorAll('.stage-step')) {
    const key = node.dataset.step;
    const idx = list.indexOf(key);
    node.classList.toggle('is-skipped', idx === -1);
    node.classList.toggle('is-done', idx !== -1 && idx < activeIndex);
    node.classList.toggle('is-active', idx !== -1 && idx === activeIndex);
  }
}

function renderLiveError(live) {
  const info = live.error || {};
  applyThinkingMeta(live.mode, live.model, '—');
  setPanelView('error');
  el.errorTitle.textContent = ERROR_TITLES[info.code] || 'The AI could not move';
  el.errorCode.textContent = info.code || 'error';
  el.errorMessage.textContent = info.message || 'Something went wrong while asking the local AI.';
  el.errorHint.textContent = info.hint || '';
  const detail = info.detail || '';
  el.errorDetailWrap.hidden = !detail;
  if (detail) el.errorDetailWrap.open = false;
  el.errorDetail.textContent = detail;
  const game = state.game;
  const canRetry = !!game && !game.status.over && game.turn === game.ai_color && !state.movePending && !state.startingGame;
  el.retryAiBtn.disabled = !canRetry;
  el.retryAiBtn.hidden = !!(game && game.turn !== game.ai_color);
  el.errorSetupBtn.textContent = info.code === 'vision_unsupported' ? 'Choose another harness' : 'Change setup';
}

/* ---------- AI streaming ---------- */

function failAiRun(runId, info) {
  if (runId !== state.aiRunId) return;
  stopThinkingTimer();
  state.aiThinking = false;
  state.movePending = false;
  state.aiAbort = null;
  const error = {
    code: info.code || 'error',
    message: info.message || 'The AI could not move.',
    hint: info.hint || '',
    detail: info.detail || '',
  };
  if (state.live) {
    state.live.phase = 'error';
    state.live.error = error;
  } else {
    state.live = { phase: 'error', startedAt: performance.now(), thinking: '', answer: '', mode: state.game ? state.game.mode : 'visionless', model: '', error };
  }
  if (state.reviewPly == null) renderAll();
  else renderThinking();
}

function handleAiEvent(runId, ev) {
  if (runId !== state.aiRunId || !ev || typeof ev !== 'object') return;
  const live = state.live;
  switch (ev.type) {
    case 'status': {
      if (!live) return;
      live.stage = ev.stage || live.stage;
      live.stageMessage = ev.message || '';
      if (ev.attempt) live.attempt = ev.attempt;
      if (state.aiThinking) {
        if (state.reviewPly == null) renderThinking();
        el.boardThinkingText.textContent = live.stageMessage || 'AI is thinking';
      }
      break;
    }
    case 'meta': {
      if (!live) return;
      live.mode = ev.mode || live.mode;
      live.model = ev.model || live.model;
      live.maxAttempts = ev.max_attempts || live.maxAttempts;
      live.startedAt = performance.now();
      if (state.reviewPly == null && state.aiThinking) renderThinking();
      break;
    }
    case 'attempt': {
      if (!live) return;
      live.attempt = ev.attempt || live.attempt + 1;
      live.maxAttempts = ev.max_attempts || live.maxAttempts;
      live.answer = '';
      const divider = `\n\n────────  attempt ${live.attempt} of ${live.maxAttempts}  ────────\n`;
      live.thinking += divider;
      if (state.aiThinking && state.reviewPly == null) {
        if (el.thinkingStream.hidden) {
          renderThinking();
        } else {
          el.thinkingText.classList.remove('is-empty');
          el.thinkingText.classList.toggle('is-live', true);
          appendTextNode(el.thinkingText, divider);
          el.answerDraft.hidden = true;
          el.answerDraftText.textContent = '';
          if (state.config.ui.autoscroll_thinking !== false) scrollThinkingBottom();
        }
      }
      break;
    }
    case 'thinking': {
      if (!live) return;
      const delta = ev.delta || '';
      live.thinking += delta;
      if (state.aiThinking && state.reviewPly == null && delta) {
        if (el.thinkingStream.hidden) {
          renderThinking();
        } else {
          el.thinkingText.classList.remove('is-empty', 'is-placeholder-note');
          el.thinkingText.classList.toggle('is-live', true);
          appendTextNode(el.thinkingText, delta);
          if (state.config.ui.autoscroll_thinking !== false) scrollThinkingBottom();
        }
      }
      break;
    }
    case 'answer': {
      if (!live) return;
      const delta = ev.delta || '';
      live.answer += delta;
      if (state.aiThinking && state.reviewPly == null && delta) {
        if (el.thinkingStream.hidden) {
          renderThinking();
        } else {
          if (el.answerDraft.hidden) {
            el.answerDraft.hidden = false;
            el.answerDraftText.textContent = '';
          }
          appendTextNode(el.answerDraftText, delta);
          if (state.config.ui.autoscroll_thinking !== false) scrollThinkingBottom();
        }
      }
      break;
    }
    case 'move': {
      if (!ev.state) return;
      stopThinkingTimer();
      state.aiThinking = false;
      state.live = null;
      state.reviewPly = null;
      state.inspectPly = null;
      state.movePending = false;
      const stateGame = ev.state;
      applyGameState(stateGame, { animate: true });
      const entry = stateGame.moves && stateGame.moves.length ? stateGame.moves[stateGame.moves.length - 1] : null;
      if (entry) announceMove(entry);
      if (state.historyOpen) fetchHistory();
      break;
    }
    case 'error': {
      failAiRun(runId, {
        code: ev.code,
        message: ev.message,
        hint: ev.hint,
        detail: ev.detail,
      });
      break;
    }
    default:
      break;
  }
}

async function runAiMove() {
  const game = state.game;
  if (!game || state.aiThinking || state.movePending) return;
  if (game.status.over || game.turn !== game.ai_color) return;

  const runId = ++state.aiRunId;
  state.aiThinking = true;
  state.reviewPly = null;
  state.inspectPly = null;
  clearSelection();
  state.live = {
    phase: 'active',
    startedAt: performance.now(),
    thinking: '',
    answer: '',
    stage: 'preparing',
    stageMessage: 'Sending the position to the harness',
    mode: game.mode,
    model: '',
    attempt: 1,
    maxAttempts: 1,
    error: null,
  };
  state.aiAbort = new AbortController();
  renderAll();
  startThinkingTimer();

  let terminal = false;
  try {
    let response;
    try {
      response = await fetch(`/api/game/${encodeURIComponent(game.id)}/ai-move`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
        signal: state.aiAbort.signal,
      });
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      failAiRun(runId, {
        code: 'ai_unreachable',
        message: 'Cannot reach the OpenChess server for the AI move.',
        hint: 'Make sure app.py is still running, then press Retry AI move.',
      });
      return;
    }
    if (runId !== state.aiRunId) return;

    if (!response.ok) {
      const info = { code: `http_${response.status}`, message: `The AI move request failed (${response.status}).`, hint: '' };
      try {
        const payload = await response.json();
        const detail = payload && (payload.error || payload.detail);
        if (detail && typeof detail === 'object') {
          info.code = detail.code || info.code;
          info.message = detail.message || info.message;
          info.hint = detail.hint || '';
          info.detail = detail.detail || '';
        } else if (typeof detail === 'string') {
          info.message = detail;
        }
      } catch (err) { /* keep generic message */ }
      terminal = true;
      failAiRun(runId, info);
      return;
    }

    if (!response.body) {
      terminal = true;
      failAiRun(runId, {
        code: 'stream_failed',
        message: 'This browser cannot read streamed responses.',
        hint: 'Try a current version of Chrome, Edge, Firefox or Safari.',
      });
      return;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    const dispatchFrame = (frame) => {
      const dataLines = [];
      for (const rawLine of frame.split(/\r?\n/)) {
        if (rawLine.startsWith('data:')) dataLines.push(rawLine.slice(5).replace(/^ /, ''));
      }
      if (!dataLines.length) return;
      let event;
      try {
        event = JSON.parse(dataLines.join('\n'));
      } catch (err) {
        return;
      }
      if (event.type === 'move' || event.type === 'error') terminal = true;
      handleAiEvent(runId, event);
    };

    while (true) {
      const { value, done } = await reader.read();
      if (runId !== state.aiRunId) {
        try { await reader.cancel(); } catch (err) { /* ignore */ }
        return;
      }
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let match = /\r?\n\r?\n/.exec(buffer);
      while (match) {
        const frame = buffer.slice(0, match.index);
        buffer = buffer.slice(match.index + match[0].length);
        dispatchFrame(frame);
        if (terminal) break;
        match = /\r?\n\r?\n/.exec(buffer);
      }
      if (terminal) {
        try { await reader.cancel(); } catch (err) { /* ignore */ }
        break;
      }
    }
    buffer += decoder.decode();
    if (!terminal && buffer.trim()) dispatchFrame(buffer);
    if (runId !== state.aiRunId) return;
    if (!terminal) {
      failAiRun(runId, {
        code: 'stream_ended',
        message: 'The AI stream ended before a move was returned.',
        hint: 'Press Retry AI move to ask again.',
      });
    }
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    if (runId === state.aiRunId) {
      failAiRun(runId, {
        code: 'stream_failed',
        message: err && err.message ? err.message : 'The connection to the AI stream was interrupted.',
        hint: 'Press Retry AI move to try again.',
      });
    }
  } finally {
    if (runId === state.aiRunId) {
      state.aiAbort = null;
      if (state.aiThinking) {
        state.aiThinking = false;
        stopThinkingTimer();
        renderAll();
      }
    }
  }
}

/* ---------- Events & boot ---------- */

function openModalFromError() {
  openNewGameModal();
}

function closeAnyOverlay() {
  if (!el.promotionModal.hidden) {
    closePromotionModal();
    renderBoard();
    return true;
  }
  if (state.historyOpen) {
    closeHistoryModal();
    return true;
  }
  if (state.settingsOpen) {
    closeSettingsModal();
    return true;
  }
  if (state.modalOpen) {
    closeNewGameModal();
    return true;
  }
  return false;
}

function bindEvents() {
  el.newGameBtn.addEventListener('click', openNewGameModal);
  el.aiStatusBtn.addEventListener('click', openNewGameModal);
  el.historyBtn.addEventListener('click', openHistoryModal);
  el.closeHistoryBtn.addEventListener('click', closeHistoryModal);
  el.closeHistoryFootBtn.addEventListener('click', closeHistoryModal);
  el.historyModal.addEventListener('click', (e) => {
    if (e.target === el.historyModal) closeHistoryModal();
  });
  el.historyRefreshBtn.addEventListener('click', () => { fetchHistory(); });
  el.historyFilter.addEventListener('change', () => {
    state.historyFilter = el.historyFilter.value || 'all';
    fetchHistory();
  });
  el.chatForm.addEventListener('submit', (e) => {
    e.preventDefault();
    sendChatMessage(el.chatInput.value);
  });
  el.chatInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendChatMessage(el.chatInput.value);
    }
  });
  el.chatLangBtn.addEventListener('click', () => {
    state.chatLanguage = state.chatLanguage === 'fa' ? 'en' : 'fa';
    try {
      window.localStorage.setItem('openchess.chatLang', state.chatLanguage);
    } catch (err) {
      /* private mode: keep the toggle for this session only */
    }
    renderChat();
    if (el.chatInput && !el.chatInput.disabled) el.chatInput.focus();
  });
  el.chatInput.addEventListener('input', () => {
    if (!el.chatSendBtn) return;
    el.chatSendBtn.disabled = state.chatBusy || state.aiThinking || state.movePending || !state.game || !el.chatInput.value.trim();
  });
  for (const btn of el.chatQuick.querySelectorAll('button[data-chat-prompt]')) {
    btn.addEventListener('click', () => sendChatMessage(btn.dataset.chatPrompt || btn.textContent));
  }
  el.historyClearBtn.addEventListener('click', clearHistory);
  el.settingsBtn.addEventListener('click', openSettingsModal);
  el.closeSettingsBtn.addEventListener('click', closeSettingsModal);
  el.cancelSettingsBtn.addEventListener('click', closeSettingsModal);
  el.saveSettingsBtn.addEventListener('click', saveSettings);
  el.settingsModal.addEventListener('click', (e) => {
    if (e.target === el.settingsModal) closeSettingsModal();
  });
  el.settingsModal.addEventListener('input', (e) => {
    const input = e.target && e.target.closest ? e.target.closest('input[data-setting]') : null;
    if (input && input.type !== 'checkbox') onSettingControl(input);
  });
  el.settingsModal.addEventListener('change', (e) => {
    const input = e.target && e.target.closest ? e.target.closest('input[data-setting]') : null;
    if (input && input.type === 'checkbox') onSettingControl(input);
  });
  el.settingsModal.addEventListener('click', (e) => {
    const preset = e.target && e.target.closest ? e.target.closest('[data-max-tokens]') : null;
    if (preset) setMaxTokensPreset(Number(preset.dataset.maxTokens));
  });
  el.closeMoveInspectorBtn.addEventListener('click', closeMoveInspector);
  el.closeModalBtn.addEventListener('click', closeNewGameModal);
  el.newGameModal.addEventListener('click', (e) => {
    if (e.target === el.newGameModal) closeNewGameModal();
  });
  el.startGameBtn.addEventListener('click', startGameFromModal);
  el.refreshStatusBtn.addEventListener('click', () => { refreshStatus(); });
  for (const btn of el.colorSegment.querySelectorAll('button[data-color]')) {
    btn.addEventListener('click', () => {
      state.draft.player_color = btn.dataset.color;
      syncModalSelection();
    });
  }

  el.board.addEventListener('click', (e) => {
    const sq = e.target.closest('.sq');
    if (sq && el.board.contains(sq)) onBoardClick(sq.dataset.square);
  });

  el.cancelPromotionBtn.addEventListener('click', () => {
    closePromotionModal();
    renderBoard();
  });
  el.promotionModal.addEventListener('click', (e) => {
    if (e.target === el.promotionModal) {
      closePromotionModal();
      renderBoard();
    }
  });

  el.undoBtn.addEventListener('click', undoMove);
  el.forceUndoBtn.addEventListener('click', forceUndo);
  el.flipBtn.addEventListener('click', flipBoard);
  el.copyFenBtn.addEventListener('click', () => {
    if (state.game) copyText(state.game.fen, 'FEN copied to clipboard.');
  });
  el.copyPgnBtn.addEventListener('click', () => {
    if (state.game) copyText(state.game.pgn, 'PGN copied to clipboard.');
  });
  el.rematchBtn.addEventListener('click', rematch);
  el.gameoverNewBtn.addEventListener('click', openNewGameModal);
  el.gameoverReviewBtn.addEventListener('click', () => {
    state.resultDismissed = true;
    renderGameOver();
  });
  el.retryAiBtn.addEventListener('click', () => {
    if (state.game && !state.game.status.over && state.game.turn === state.game.ai_color && !state.aiThinking) {
      runAiMove();
    }
  });
  el.errorSetupBtn.addEventListener('click', openModalFromError);
  el.returnLiveBtn.addEventListener('click', () => {
    state.reviewPly = null;
    renderThinking();
    renderMoves();
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (closeAnyOverlay()) e.preventDefault();
      return;
    }
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (e.target && e.target.isContentEditable)) return;
    if (state.modalOpen || state.settingsOpen || state.historyOpen) return;
    const key = e.key.toLowerCase();
    if (key === 'n') {
      e.preventDefault();
      openNewGameModal();
    } else if (key === 'f') {
      e.preventDefault();
      flipBoard();
    } else if (key === 'h') {
      e.preventDefault();
      openHistoryModal();
    } else if (key === 'u') {
      e.preventDefault();
      if (!el.undoBtn.disabled) undoMove();
    }
  });
}

async function init() {
  cacheEls();
  bindEvents();
  try {
    await loadConfig();
  } catch (err) {
    el.aiStatusLabel.textContent = 'App failed to load';
    el.aiStatusModel.textContent = err.message || 'Check the server console';
    toast(err.message || 'Could not load the app configuration.', 'error', 7000);
    return;
  }
  renderStatus();
  refreshStatus();
  try {
    const data = await apiFetch('/api/game', {
      method: 'POST',
      body: JSON.stringify({
        mode: state.draft.mode,
        player_color: state.draft.player_color,
        level: state.draft.level,
      }),
    });
    adoptNewGame(data.game);
  } catch (err) {
    toast(err.message || 'Could not start a new game.', 'error', 6000);
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
