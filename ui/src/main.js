import { Rpc } from './rpc.js';
import { Viewport } from './viewport.js';
import { toFaceUV } from './geom.js';
import {
  ERR_TITLES, ERR_HINTS, FEATURE_TYPES, FEATURE_ICONS, MODES, PLANES, STATES, SKETCH_STATES,
  COMMAND_TITLES, MATERIALS, JOINT_TYPES, toIdent, normExpr, esc, fmt, describeFaceRu,
} from './util.js';
import { HELP_HTML } from './help.js';
import { TOOLS, openTool, closeTool, renderToolForm, toolPick, toolActions, setField, updateMarker, syncPickMode } from './tools.js';
import { TermPanel } from './terminal.js';
import { renderRibbon, renderTimeline, tabRobot, tabCatalog, catalogDefaults, catalogParams } from './robotui.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const val = (id) => ($('#' + id) ? $('#' + id).value : '');
const chk = (id) => !!($('#' + id) && $('#' + id).checked);

const state = {
  tree: null, asm: null, hdr: { rev: 0, stop: false, msgs: 0, warn: 0, dec: 0, pose: 0 }, hist: [], decisions: [],
  project: { folder: null }, sel: null, face: null, face2: null, measure: '', measureMode: null, tab: 'tool', ribbon: 'solid',
  status: 'connecting', consoleLog: [], exportResult: '', mass: '', sketchStatus: {}, tool: null, toolResult: '',
  refs: [], catalog: null, catQuery: '', catSel: null, catVals: {}, showJoints: false, ortho: false, opacity: false, grid: true, lastSketch: null,
};
let vp;
let rpc;
let term;
const faceInfoCache = new Map();

// ---------- уведомления и диалоги ----------
function toast(kind, text, detail = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.innerHTML = `<div>${esc(text)}</div>${detail ? `<small>${esc(detail)}</small>` : ''}`;
  $('#toasts').appendChild(el);
  setTimeout(() => el.classList.add('out'), kind === 'err' ? 8000 : 3200);
  setTimeout(() => el.remove(), kind === 'err' ? 8500 : 3600);
}

function showError(e) {
  if (/timeline marker/i.test(e.data?.detail || e.message || '')) {
    toast('err', 'Маркер таймлайна не в конце — правка отключена', 'Нажмите ⏭ в таймлайне (или Esc не нужен): вернитесь в конец истории и повторите.');
    return;
  }
  const code = e.code;
  const title = ERR_TITLES[code] || 'Ошибка';
  let detail = e.data?.detail || e.message || '';
  if (e.data?.candidates?.length) detail += '\nВарианты: ' + e.data.candidates.map((c) => `${c.h} (${c.desc})`).join('; ');
  const hint = ERR_HINTS[code] || '';
  toast('err', title, [detail, hint].filter(Boolean).join('\n'));
}

function openModal(title, body, wide = false) {
  closeModal();
  const m = document.createElement('div');
  m.id = 'modal';
  m.innerHTML = `<div class="modal-bg" data-act="close-modal"></div><div class="modal-box ${wide ? 'wide' : ''}">
    <div class="modal-head"><b>${esc(title)}</b><button class="icon" data-act="close-modal" title="Закрыть">✕</button></div>
    <div class="modal-body">${body}</div></div>`;
  document.body.appendChild(m);
}
function closeModal() { $('#modal')?.remove(); }


// ---------- обращение к ядру ----------
async function run(okText, method, params = {}, opts = {}) {
  try {
    const r = await rpc.call(method, params);
    if (okText) toast('ok', okText);
    return r;
  } catch (e) {
    if (!opts.silent) showError(e);
    return null;
  }
}

let refreshTimer = 0;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, 25);
}

const bodies = () => (state.tree ? state.tree.parts.flatMap((p) => p.bodies).filter((b) => !b.consumed) : []);
const allFeatures = () => (state.tree ? state.tree.parts.flatMap((p) => p.features) : []);
const sketches = () => allFeatures().filter((f) => f.type === 'sketch');
const planes = () => allFeatures().filter((f) => f.type === 'plane').map((f) => f.name);
const links = () => state.asm?.links || [];
const nextName = (base) => {
  const used = new Set([...allFeatures().map((f) => f.name), ...bodies().map((b) => b.name), ...(state.tree?.parts || []).map((p) => p.name), ...(state.tree?.params || []).map((p) => p.name), ...links().map((l) => l.name), ...(state.asm?.joints || []).map((j) => j.name)]);
  let i = 1;
  while (used.has(base + i)) i++;
  return base + i;
};

async function refresh() {
  try {
    const t = await rpc.call('scene.tree', { data: true });
    state.tree = t.data;
    const info = await rpc.call('project.info', { data: true });
    state.project.folder = info.data.folder === '(unsaved)' ? null : info.data.folder;
    state.face = null; state.face2 = null; state.measure = '';
    faceInfoCache.clear();
    vp.setSelected([]);
    const names = bodies().filter((b) => b.valid).map((b) => b.name);
    vp.removeMissing(names);
    for (const b of bodies()) {
      if (!b.valid || vp.hasBody(b.name, b.key)) continue;
      const m = await rpc.call('scene.mesh', { body: b.name, encoding: 'binary' });
      if (m.frame) vp.setBody(b.name, b.key, m.frame);
    }
    const box = vp.bounds();
    const radius = box ? box.getSize(new (box.min.constructor)()).length() : 0;
    const first = !vp._fitted && names.length;
    const grew = vp._fitRadius && (radius > vp._fitRadius * 1.6 || radius < vp._fitRadius / 2.5);
    vp.updateScale();
    if (first || grew) { vp._fitted = true; vp._fitRadius = radius; vp.setView('iso'); }
    if (!names.length) vp._fitted = false;
    if (state.sel?.type === 'body') vp.selectBody(state.sel.id); else vp.selectBody(null);
    await loadSketchStatuses();
    await loadAsm();
    await loadRefs();
    await loadHistory();
    await loadDecisions();
    if (!state.catalog) loadCatalog();
  } catch (e) { showError(e); }
  renderAll();
}

async function loadAsm() {
  try { state.asm = (await rpc.call('asm.tree', { data: true })).data; } catch { state.asm = null; }
  applyPose();
}

function applyPose() {
  const a = state.asm;
  if (!a) { vp.setJoints([], false); return; }
  const mats = {};
  for (const l of a.links) for (const b of l.bodies) vp.setMatrix(b, l.matrix);
  for (const l of a.links) mats[l.name] = l.matrix;
  vp.setJoints(a.joints.map((j) => ({ origin: j.origin_mm, axis: j.axis_v, type: j.type, matrix: j.parent === 'world' ? null : mats[j.parent] })), state.showJoints);
}

async function loadRefs() {
  try { state.refs = (await rpc.call('reference.list', { data: true })).data.references; } catch { state.refs = []; }
  const names = state.refs.map((r) => r.name);
  for (const n of [...vp.refs.keys()]) if (!names.includes(n)) vp.removeReference(n);
  for (const r of state.refs) {
    if (vp.refs.has(r.name)) continue;
    try {
      const m = await rpc.call('reference.mesh', { name: r.name });
      if (m.frame) vp.setReference(r.name, m.frame, true);
    } catch { /* ignore */ }
  }
}

async function loadCatalog() {
  try { state.catalog = (await rpc.call('lib.search', { data: true })).data.items; } catch { state.catalog = []; }
  if (state.tab === 'catalog') renderRight();
}
async function loadSketchStatuses() {
  state.sketchStatus = {};
  for (const f of sketches()) {
    try { state.sketchStatus[f.id] = (await rpc.call('sketch.status', { sketch: f.id })).text; } catch { /* ignore */ }
  }
}
async function loadHistory() {
  try { state.hist = (await rpc.call('changes.since', { rev: 0, limit: 500, data: true })).data.entries || []; } catch { /* ignore */ }
}
async function loadDecisions() {
  try { state.decisions = (await rpc.call('decision.list', { status: 'all', data: true })).data.items || []; } catch { state.decisions = []; }
}

function ident(raw, what) {
  const out = toIdent(raw);
  if (String(raw).trim() && out !== String(raw).trim()) toast('info', `${what}: имя записано латиницей — «${out}»`);
  return out;
}

function nextHint() {
  if (!state.tree) return 'Подключаюсь к ядру…';
  const sk = sketches();
  if (!sk.length && bodies().length) return 'Деталь импортирована. Кликните по её грани — можно сделать отверстие или эскиз на грани и вырезать/наростить; рёбра — скруглить.';
  if (!sk.length) return 'Начните с эскиза: кнопка «Эскиз» на ленте.';
  const empty = sk.find((s) => /empty|no closed|0 shapes/.test(state.sketchStatus[s.id] || '') || (s.props?.entities || []).length === 0);
  if (empty) return `Добавьте фигуру в эскиз «${empty.name}» (лента «Эскиз» или «Фигуры»).`;
  if (!bodies().length) return 'Выдавите эскиз: кнопка «Выдавить» — получится первое 3D-тело.';
  if (!(state.asm?.links || []).length) return 'Деталь готова. Добавляйте отверстия, скругления, массивы — или сделайте её звеном робота (вкладка «Робот»).';
  return 'Двигайте шарниры ползунками во вкладке «Робот» или экспортируйте URDF.';
}

// ---------- помощники для инструментов ----------
function faceUV(hit) { const r = toFaceUV(hit.point, hit.normal); return { u: r.u, v: r.v }; }

async function faceInfo(hit) {
  const key = `${hit.body}:${hit.face}`;
  if (faceInfoCache.has(key)) return faceInfoCache.get(key);
  const c = hit.centroid.map((v) => v.toFixed(6)).join(',');
  const selector = `${hit.body}.face(near=(${c}))`;
  let out = { ref: selector, descRu: hit.body, planar: false, kind: 'other' };
  try {
    const q = await rpc.call('scene.query', { selector, limit: 2, data: true });
    const m = q.data.matches[0];
    const line = m.desc;
    const d = describeFaceRu(line);
    out = { ref: d.roles[0] || selector, descRu: `${hit.body}: ${d.text}`, planar: /planar/.test(line), ...m.info };
  } catch { /* оставим запасной вариант */ }
  faceInfoCache.set(key, out);
  return out;
}

async function edgeOp(method, sizeKey, v) {
  let selector;
  if (v.how === 'pick') {
    if (!v.edges.length) return fail('Кликните по ребру (рёбрам) в 3D-окне.');
    const body = v.edges[0].body;
    if (v.edges.some((e) => e.body !== body)) return fail('Все рёбра должны быть одного тела.');
    selector = `${body}.edges(pick=(${v.edges.map((e) => `(${e.mid.map((x) => x.toFixed(6)).join(',')})`).join(',')}))`;
  } else if (v.how === 'face') {
    if (!v.face?.ref) return fail('Кликните по грани в 3D-окне.');
    selector = `${v.face.body}.edges(of=${v.face.ref})`;
  } else {
    selector = `${v.body}.edges(parallel=Z)`;
  }
  const r = await run(method.endsWith('fillet') ? 'Скругление выполнено' : 'Фаска выполнена', method, { edges: selector, [sizeKey]: normExpr(v[sizeKey]) });
  return !!r;
}
function fail(text) { toast('err', text); return false; }

function patternSources() {
  const out = [];
  for (const f of allFeatures()) {
    const cut = (f.type === 'extrude' || f.type === 'revolve') && f.props?.mode !== 'new';
    if (f.type === 'hole' || cut || f.type === 'boolean') out.push([f.id, `${FEATURE_ICONS[f.type]} ${f.name} (${FEATURE_TYPES[f.type]})`]);
  }
  for (const b of bodies()) out.push([b.name, `🧊 тело ${b.name}`]);
  return out;
}

const ctx = {
  state, get vp() { return vp; }, sketches, bodies, planes, links, nextName, ident, faceInfo, faceUV, edgeOp, fail, patternSources,
  parts: () => state.tree?.parts || [],
  freeParts: () => (state.tree?.parts || []).filter((p) => !links().some((l) => l.part === p.id)),
  lastSketch: () => (state.lastSketch && sketches().some((s) => s.name === state.lastSketch) ? state.lastSketch : sketches().at(-1)?.name),
  setLastSketch: (n) => { state.lastSketch = n; },
  run, toast, call: (m, p) => rpc.call(m, p), open: (id, preset) => openTool(ctx, id, preset),
  renderAll: () => renderAll(), renderRight: () => renderRight(),
};

// ---------- отрисовка ----------
function renderAll() {
  renderRibbonBar(); renderTop(); renderLeft(); renderRight(); renderStatus();
  $('#timeline').innerHTML = renderTimeline(state);
  $('#empty-hint').style.display = bodies().length ? 'none' : 'flex';
}
function renderRibbonBar() { $('#ribbon').innerHTML = renderRibbon(state); }

function renderTop() {
  const name = state.tree?.name || 'Без проекта';
  $('#tb-project').innerHTML = `<b>${esc(name)}</b><small>${state.project.folder ? esc(state.project.folder) : 'не сохранён — «Файл → Новый проект»'}</small>`;
  const h = state.hdr;
  $('#tb-badges').innerHTML = `
    <span class="pill" title="Номер версии модели (растёт с каждым изменением)">версия ${h.rev}</span>
    ${(() => {
      const fs = allFeatures();
      const real = fs.filter((f) => f.error).length + fs.reduce((n, f) => n + (f.warnings || []).filter((w) => !w.startsWith('W_ROLE_LOST')).length, 0) + (state.tree?.param_error ? 1 : 0);
      const info = h.warn - real;
      return `<button class="pill ${real ? 'warn' : ''}" data-act="problems" title="${real ? 'Ошибки и предупреждения модели' : 'Ошибок нет'}${info > 0 ? `. Ещё ${info} информационных: потеряны имена граней (на форму не влияет)` : ''}">${real ? '⚠' : '✓'} ${real}${info > 0 ? ` <small>+${info} ⓘ</small>` : ''}</button>`;
    })()}
    <button class="pill ${h.dec ? 'ask' : ''}" data-act="tab" data-tab="ai" title="Вопросы от ИИ, ждущие вашего ответа">❓ ${h.dec}</button>
    <button class="pill ${h.msgs ? 'ask' : ''}" data-act="tab" data-tab="ai" title="Сообщения для ИИ, которые он ещё не прочитал">✉ ${h.msgs}</button>
    <button class="btn ${h.stop ? 'go' : 'stop'}" data-act="${h.stop ? 'ai-resume' : 'ai-stop'}">${h.stop ? '▶ Разрешить ИИ работу' : '⏹ Остановить ИИ'}</button>`;
  const dot = { online: ['ok', 'ядро подключено'], offline: ['bad', 'нет связи с ядром…'], badtoken: ['bad', 'неверный токен — запустите через start_robocad.bat'], connecting: ['wait', 'подключение…'], reconnected: ['ok', 'ядро подключено'] }[state.status] || ['wait', ''];
  $('#tb-conn').className = 'conn ' + dot[0];
  $('#tb-conn').textContent = '● ' + dot[1];
}

function renderLeft() {
  const t = state.tree;
  let html = `<section><h3>Параметры <button class="icon" data-act="param-form" title="Добавить параметр">＋</button>
    <span class="help" title="Параметр — именованный размер. Задайте w = 40 мм, а в размерах пишите просто w. Измените параметр — вся деталь перестроится.">?</span></h3>`;
  if (!t || !t.params.length) html += '<p class="muted">Параметров нет. Параметры делают модель гибкой: меняете одно число — меняется вся деталь.</p>';
  else {
    html += '<table class="params">';
    for (const p of t.params) {
      html += `<tr><td class="pn" title="${esc(p.comment)}">${p.locked ? '🔒 ' : ''}${esc(p.name)}</td>
        <td><input class="pe" data-param="${esc(p.name)}" value="${esc(p.expr)}" title="Нажмите Enter, чтобы применить"></td>
        <td class="pv">${fmt(p.value)}</td><td><button class="icon sm" data-act="param-del" data-name="${esc(p.name)}" title="Удалить параметр">✕</button></td></tr>`;
    }
    html += '</table>';
  }
  if (t?.param_error) html += `<p class="err">⚠ ${esc(t.param_error)}</p>`;
  html += '<div id="param-form"></div></section>';

  html += '<section><h3>Браузер <span class="help" title="Детали, их шаги построения и тела. Клик — выбрать; значки справа: подавить, заблокировать от ИИ, удалить.">?</span></h3>';
  if (!t || !t.parts.length) html += '<p class="muted">Пока пусто. Нажмите «Эскиз» на ленте, возьмите готовую деталь в «Каталоге» или нажмите «🚀 Пример».</p>';
  else for (const part of t.parts) {
    const linked = links().find((l) => l.part === part.id);
    html += `<div class="part">📦 ${esc(part.name)}${linked ? ' <span class="tag">🦴 звено</span>' : ''}</div><ul class="tree">`;
    for (const f of part.features) {
      const sel = state.sel?.type === 'feature' && state.sel.id === f.id;
      html += `<li class="${sel ? 'sel' : ''} st-${f.state} ${f.suppressed ? 'supp' : ''}" data-act="sel-feature" data-id="${f.id}">
        <span class="ico">${FEATURE_ICONS[f.type] || '▫️'}</span>
        <span class="nm"><b>${esc(f.name)}</b><small>${FEATURE_TYPES[f.type] || f.type}${f.state !== 'ok' ? ' · ' + STATES[f.state] : ''}${f.warnings?.length ? ' · ⚠' : ''}</small></span>
        <span class="acts">
          <button class="icon sm" data-act="suppress" data-id="${f.id}" data-on="${f.suppressed ? 0 : 1}" title="${f.suppressed ? 'Вернуть в расчёт' : 'Подавить (временно выключить)'}">${f.suppressed ? '👁' : '🚫'}</button>
          <button class="icon sm" data-act="lock" data-id="${f.id}" data-on="${f.locked ? 0 : 1}" title="${f.locked ? 'Снять блокировку' : 'Заблокировать от изменений ИИ'}">${f.locked ? '🔒' : '🔓'}</button>
          <button class="icon sm" data-act="del-feature" data-id="${f.id}" title="Удалить элемент">🗑</button></span></li>`;
    }
    html += '</ul>';
    const bs = part.bodies.filter((b) => !b.consumed);
    if (bs.length) {
      html += '<div class="sub">Тела</div><ul class="tree">';
      for (const b of bs) {
        const sel = state.sel?.type === 'body' && state.sel.id === b.name;
        const sz = b.bbox[0].map((lo, i) => b.bbox[1][i] - lo);
        html += `<li class="${sel ? 'sel' : ''} ${b.valid ? '' : 'st-error'}" data-act="sel-body" data-id="${esc(b.name)}"><span class="ico">🧊</span>
          <span class="nm"><b>${esc(b.name)}</b><small>${sz.map((v) => fmt(v, 1)).join(' × ')} мм · ${fmt(b.volume, 0)} мм³</small></span></li>`;
      }
      html += '</ul>';
    }
  }
  html += '</section>';
  $('#left-body').innerHTML = html;
}

const TABS = [['tool', '🛠 Инструмент'], ['props', '🔧 Свойства'], ['robot', '🦾 Робот'], ['catalog', '📚 Каталог'], ['ai', '🤖 ИИ'], ['hist', '🕘 История'], ['console', '{ } RPC']];

function renderRight() {
  $('#right-tabs').innerHTML = TABS.map(([k, n]) => `<button class="tab ${state.tab === k ? 'on' : ''}" data-act="tab" data-tab="${k}" title="${esc(n)}">${n}${k === 'ai' && state.hdr.dec ? ` <i>${state.hdr.dec}</i>` : ''}</button>`).join('');
  const body = $('#right-body');
  const scroll = body.scrollTop;
  body.innerHTML = { tool: tabTool, props: tabProps, robot: () => tabRobot(state), catalog: () => tabCatalog(state), ai: tabAi, hist: tabHist, console: tabConsole }[state.tab]();
  body.scrollTop = scroll;
  if (state.tab === 'tool' && state.tool) updateMarker(ctx); else vp.setHoleMarker(null);
}

const opts = (items, cur) => items.map(([v, l]) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`).join('');

function tabTool() {
  if (state.tool) return renderToolForm(ctx);
  const quick = [['sketch', '✏️', 'Эскиз'], ['extrude', '🧱', 'Выдавить'], ['hole', '⭕', 'Отверстие'], ['fillet', '🔘', 'Скругление'], ['pattern', '▦', 'Массив'], ['joint', '🔩', 'Шарнир']];
  return `<div class="coach">💡 ${esc(nextHint())}</div>
    <div class="card"><h4>Что хотите сделать?</h4><div class="quick">${quick.map(([t, i, l]) => `<button class="btn" data-act="tool-open" data-tool="${t}"><span class="qi">${i}</span>${l}</button>`).join('')}</div>
    <p class="muted">Все инструменты — на ленте сверху, вкладки «Конструкция», «Эскиз», «Робот», «Инспектор». Нажмите на деталь в 3D, чтобы выбрать грань.</p></div>
    <div class="card"><h4>С чего начать</h4><div class="menu"><button class="btn big primary" data-act="demo">🚀 Пример: пластина с отверстиями</button>
    <button class="btn big" data-act="demo-arm">🦾 Пример: рука-манипулятор с шарнирами</button>
    <button class="btn big" data-act="tab" data-tab="catalog">📚 Каталог: сервоприводы, NEMA 17, подшипники…</button></div></div>`;
}

const EDIT = {
  extrude: [['distance', 'Расстояние'], ['symmetric', 'В обе стороны', 'check']],
  hole: [['at', 'Позиция X, Y', 'pair'], ['diameter', 'Диаметр'], ['depth', 'Глубина (through = насквозь)']],
  revolve: [['angle', 'Угол, °'], ['axis', 'Ось (X или Y)']],
  pushpull: [['distance', 'Расстояние (+ наружу, − внутрь)']],
  fillet: [['radius', 'Радиус']], chamfer: [['length', 'Размер фаски']], shell: [['thickness', 'Толщина стенки']],
  pattern: [['count', 'Количество'], ['spacing', 'Шаг'], ['angle', 'Угол (круговой)']],
  mirror: [['offset', 'Смещение плоскости']], plane: [['offset', 'Смещение']], boolean: [['keep_tool', 'Оставить инструментальное тело', 'check']],
};
const ENTITY_FIELDS = {
  rect: [['w', 'Ширина'], ['h', 'Высота']], circle: [['d', 'Диаметр']], rrect: [['w', 'Ширина'], ['h', 'Высота'], ['r', 'Радиус']],
  slot: [['length', 'Длина'], ['width', 'Ширина'], ['angle', 'Поворот °']], polygon: [['d', 'Диаметр'], ['n', 'Сторон'], ['angle', 'Поворот °']],
};
const ENTITY_NAMES = { rect: 'Прямоугольник', circle: 'Окружность', rrect: 'Скруглённый прямоугольник', slot: 'Паз', polygon: 'Многоугольник' };

function tabProps() {
  const s = state.sel;
  const f = state.face;
  let html = '';
  if (f) {
    html += `<div class="card"><h4>Выбранная грань</h4><p>${esc(f.descRu || '…')}</p>
      <p class="muted">Ссылка для команд: <code>${esc(f.ref || '')}</code></p>
      <div class="row gap"><button class="btn sm" data-act="fab-hole">⭕ Отверстие</button><button class="btn sm" data-act="fab-sketch">✏️ Эскиз на грани</button><button class="btn sm" data-act="name-face">🏷 Имя</button></div>
      <p class="muted">Shift+клик по второй грани — расстояние и угол.</p>${state.measure ? `<p><b>${esc(state.measure)}</b></p>` : ''}</div>`;
  }
  if (!s) return html + `<div class="card"><h4>Свойства</h4><p class="muted">Выберите шаг в браузере или таймлайне, тело, звено или шарнир — здесь появятся их настройки.</p></div>`;
  if (s.type === 'body') {
    const b = bodies().find((x) => x.name === s.id);
    if (!b) return html;
    const sz = b.bbox[0].map((lo, i) => b.bbox[1][i] - lo);
    return html + `<div class="card"><h4>🧊 Тело «${esc(b.name)}»</h4>
      <p>Габариты: <b>${sz.map((v) => fmt(v, 2)).join(' × ')} мм</b><br>Объём: <b>${fmt(b.volume, 1)} мм³</b> (${fmt(b.volume / 1000, 2)} см³)</p>
      <label>Материал (для массы)<select id="mass-mat">${opts(MATERIALS.map(([n, d]) => [String(d), `${n} — ${d} г/см³`]), '1.24')}</select></label>
      <button class="btn" data-act="mass" data-id="${esc(b.name)}">⚖ Посчитать массу и центр масс</button>
      ${state.mass ? `<p><b>${state.mass.split('\n').map(esc).join('<br>')}</b></p>` : ''}
      <p class="muted">Масса — для сплошной детали; при печати зависит от заполнения.</p>
      <button class="btn" data-act="lock" data-id="${esc(b.name)}" data-on="${b.locked ? 0 : 1}">${b.locked ? '🔒 Снять блокировку от ИИ' : '🔓 Заблокировать от ИИ'}</button></div>`;
  }
  if (s.type === 'link') {
    const l = links().find((x) => x.name === s.id);
    if (!l) return html;
    return html + `<div class="card"><h4>🦴 Звено «${esc(l.name)}»</h4><p>Деталь: <b>${esc(l.part_name)}</b> · тел: ${l.bodies.length}<br>Масса: <b>${fmt(l.mass_g, 2)} г</b></p>
      <label>Плотность, г/см³<input id="lk-density" value="${l.density}"></label>
      <label>Известная масса, г (пусто = по плотности)<input id="lk-mass" value="${l.mass_override ?? ''}"></label>
      <button class="btn primary" data-act="edit-link" data-id="${esc(l.name)}">Применить</button>
      <button class="btn danger" data-act="asm-del" data-name="${esc(l.name)}">Удалить звено</button></div>`;
  }
  if (s.type === 'joint') {
    const j = state.asm?.joints.find((x) => x.name === s.id);
    if (!j) return html;
    return html + `<div class="card"><h4>🔩 Шарнир «${esc(j.name)}»</h4><p class="muted">${esc(j.parent)} → ${esc(j.child)}. Координаты — мировые, в нулевой позе.</p>
      <label>Тип<select id="jt-type">${opts(Object.entries(JOINT_TYPES), j.type)}</select></label>
      <div class="three"><label>Точка X<input id="jt-ox" value="${esc(j.origin[0])}"></label><label>Y<input id="jt-oy" value="${esc(j.origin[1])}"></label><label>Z<input id="jt-oz" value="${esc(j.origin[2])}"></label></div>
      <div class="three"><label>Ось X<input id="jt-ax" value="${esc(j.axis[0])}"></label><label>Y<input id="jt-ay" value="${esc(j.axis[1])}"></label><label>Z<input id="jt-az" value="${esc(j.axis[2])}"></label></div>
      <div class="two"><label>Минимум<input id="jt-lo" value="${esc(j.lower)}"></label><label>Максимум<input id="jt-hi" value="${esc(j.upper)}"></label></div>
      <div class="two"><label>Момент/сила (Н·м, Н)<input id="jt-ef" value="${j.effort}"></label><label>Скорость (рад/с, м/с)<input id="jt-ve" value="${j.velocity}"></label></div>
      <button class="btn primary" data-act="edit-joint" data-id="${esc(j.name)}">Применить</button>
      <button class="btn danger" data-act="asm-del" data-name="${esc(j.name)}">Удалить шарнир</button></div>`;
  }
  const feat = allFeatures().find((x) => x.id === s.id);
  if (!feat) return html;
  const p = feat.props || {};
  html += `<div class="card"><h4>${FEATURE_ICONS[feat.type] || ''} ${FEATURE_TYPES[feat.type] || feat.type} «${esc(feat.name)}»</h4>
    <p class="muted">Состояние: ${STATES[feat.state] || feat.state}${feat.suppressed ? ' · подавлен' : ''}${feat.locked ? ' · 🔒 заблокирован от ИИ' : ''}</p>`;
  if (feat.error) html += `<p class="err">⚠ ${esc(ERR_TITLES[feat.error.code] || feat.error.code)}<br><small>${esc(feat.error.detail)}</small></p>`;
  for (const w of feat.warnings || []) html += `<p class="warnp">⚠ ${esc(w)}</p>`;
  if (feat.type === 'sketch') {
    const st = state.sketchStatus[feat.id] || '';
    const stRu = Object.entries(SKETCH_STATES).find(([k]) => st.includes(k));
    html += `<p>Плоскость: <b>${esc(p.plane === 'FACE' ? 'грань ' + (p.plane_ref || '') : PLANES[p.plane] || p.plane)}</b><br>Статус: <b>${stRu ? stRu[1] : esc(st)}</b></p>`;
    for (const e of p.entities || []) {
      const fields = ENTITY_FIELDS[e.t] || [];
      html += `<div class="ent"><b>${e.id} ${ENTITY_NAMES[e.t] || e.t}</b> <button class="icon sm" data-act="ent-del" data-sk="${esc(feat.name)}" data-id="${e.id}" title="Удалить фигуру">🗑</button>
        <div class="two">${fields.map(([k, l]) => `<label>${l}<input data-dim="${e.id}.${k}" data-sk="${esc(feat.name)}" value="${esc(e[k])}"></label>`).join('')}</div></div>`;
    }
    html += '<p class="muted">Измените размер и нажмите Enter — модель перестроится.</p><button class="btn sm" data-act="tool-open" data-tool="shapes" data-preset=\'' + JSON.stringify({ sketch: feat.name }) + '\'>＋ Добавить фигуру</button>';
  } else if (EDIT[feat.type]) {
    html += EDIT[feat.type].map(([k, l, kind]) => {
      if (kind === 'check') return `<label class="row"><input type="checkbox" id="pe-${k}" ${p[k] ? 'checked' : ''}> ${l}</label>`;
      if (kind === 'pair') return `<div class="two"><label>${l.split(',')[0]}<input id="pe-${k}0" value="${esc(p[k]?.[0])}"></label><label>Y<input id="pe-${k}1" value="${esc(p[k]?.[1])}"></label></div>`;
      return `<label>${l}<input id="pe-${k}" value="${esc(p[k])}"></label>`;
    }).join('') + `<button class="btn primary" data-act="edit-feature" data-id="${feat.id}" data-type="${feat.type}">Применить</button>`;
    if (feat.type === 'fillet' || feat.type === 'chamfer') html += `<p class="muted">Рёбра: <code>${esc(p.edges)}</code></p>`;
    if (feat.type === 'hole') html += `<p class="muted">Грань: <code>${esc(p.face)}</code></p>`;
  }
  html += `<div class="row gap"><button class="btn" data-act="suppress" data-id="${feat.id}" data-on="${feat.suppressed ? 0 : 1}">${feat.suppressed ? 'Вернуть в расчёт' : 'Подавить'}</button>
    <button class="btn" data-act="lock" data-id="${feat.id}" data-on="${feat.locked ? 0 : 1}">${feat.locked ? 'Снять блокировку' : 'Заблокировать от ИИ'}</button>
    <button class="btn danger" data-act="del-feature" data-id="${feat.id}">Удалить</button></div></div>`;
  return html;
}

function tabAi() {
  const h = state.hdr;
  const pend = state.decisions.filter((d) => d.status === 'pending');
  const done = state.decisions.filter((d) => d.status !== 'pending');
  const url = `ws://${location.host}/rpc?token=${rpc.token}`;
  let html = `<div class="card"><h4>Управление ИИ</h4>
    <p class="muted">ИИ-агент подключается к тому же ядру, что и этот интерфейс, и видит те же правки. Вы — владелец: можете остановить его в любой момент.</p>
    <p>Статус: <b class="${h.stop ? 'bad' : 'good'}">${h.stop ? '⏹ остановлен' : '● может работать'}</b></p>
    <button class="btn ${h.stop ? 'go' : 'stop'}" data-act="${h.stop ? 'ai-resume' : 'ai-stop'}">${h.stop ? '▶ Разрешить ИИ работу' : '⏹ Остановить ИИ'}</button></div>
  <div class="card"><h4>Сообщение для ИИ</h4>
    <textarea id="ai-say" rows="3" placeholder="Например: сделай стенки толще, а отверстия — под винт M3"></textarea>
    <button class="btn primary" data-act="ai-say">Отправить</button>
    <p class="muted">Непрочитанных ИИ сообщений: ${h.msgs}</p></div>
  <div class="card"><h4>Вопросы от ИИ ${pend.length ? `<i class="cnt">${pend.length}</i>` : ''}</h4>`;
  if (!pend.length) html += '<p class="muted">Сейчас вопросов нет. Когда ИИ не уверен, он задаёт вопрос и продолжает работу с вариантом по умолчанию.</p>';
  for (const d of pend) {
    html += `<div class="dec"><b>${esc(d.topic)}</b>${(d.context || []).map((c) => `<p class="muted">${esc(c)}</p>`).join('')}`;
    for (const o of d.options) {
      html += `<div class="opt"><div><b>${esc(o.label)}</b> ${o.recommended ? '<span class="tag">рекомендует ИИ</span>' : ''} ${d.default === o.id ? '<span class="tag">по умолчанию</span>' : ''}
        ${o.pros ? `<p class="pros">＋ ${esc(o.pros)}</p>` : ''}${o.cons ? `<p class="cons">− ${esc(o.cons)}</p>` : ''}</div>
        <button class="btn" data-act="decide" data-id="${d.id}" data-opt="${esc(o.id)}">Выбрать</button></div>`;
    }
    html += `<label>Запомнить выбор<select id="rem-${d.id}">${opts([['none', 'Нет, только сейчас'], ['project', 'Для этого проекта'], ['global', 'Для всех проектов']], 'none')}</select></label></div>`;
  }
  html += '</div>';
  if (done.length) html += `<div class="card"><h4>Принятые решения</h4>${done.map((d) => `<p>${esc(d.topic)} → <b>${esc(d.answer)}</b></p>`).join('')}</div>`;
  html += `<div class="card"><h4>Как подключить ИИ-агента</h4>
    <p class="muted">Агент говорит по JSON-RPC 2.0 (WebSocket). Укажите в запросах <code>"_meta":{"actor":"ai:имя"}</code>, чтобы его правки помечались в истории как ИИ.</p>
    <label>Адрес для агента<input readonly value="${esc(url)}" onclick="this.select()"></label>
    <p class="muted">Токен меняется при каждом запуске. Первым запросом агент вызывает <code>api.describe</code> — это список всех команд.</p></div>`;
  return html;
}


function tabHist() {
  if (!state.hist.length) return '<div class="card"><h4>История</h4><p class="muted">Изменений пока нет. Здесь будут все шаги — ваши и ИИ.</p></div>';
  const rows = [...state.hist].reverse().map((e) => `<div class="he"><div class="hh"><span class="who ${e.actor.startsWith('ai') ? 'ai' : 'me'}">${e.actor.startsWith('ai') ? '🤖 ' + esc(e.actor.replace(/^ai:?/, '') || 'ИИ') : '👤 Вы'}</span>
    <b>${esc(COMMAND_TITLES[e.command] || e.command)}</b><small>v${e.rev}${e.step ? ' · шаг «' + esc(e.step) + '»' : ''}</small></div>
    ${e.changes.map((c) => `<code>${esc(c)}</code>`).join('')}</div>`).join('');
  return `<div class="card"><h4>История изменений</h4><button class="btn" data-act="undo">↶ Отменить последний шаг</button></div>${rows}`;
}


function tabConsole() {
  return `<div class="card"><h4>RPC-консоль: команды ядра</h4>
    <p class="muted">Для опытных: любая команда ядра напрямую (JSON). Тот же язык, на котором работает ИИ. Обычный терминал (git и другие команды) — кнопка «⌨ Терминал» вверху или Ctrl+\`.</p>
    <div class="row"><button class="btn" data-act="con-quick" data-m="api.describe" data-p="{}">Список команд</button>
    <button class="btn" data-act="con-quick" data-m="scene.outline" data-p="{}">Обзор сцены</button>
    <button class="btn" data-act="con-quick" data-m="param.list" data-p="{}">Параметры</button></div>
    <label>Команда<input id="con-m" placeholder="например feature.extrude"></label>
    <label>Параметры (JSON)<textarea id="con-p" rows="4" placeholder='{"profile":"sketch1","distance":"5 mm"}'>{}</textarea></label>
    <button class="btn primary" data-act="con-run">Выполнить</button></div>
    <pre class="console">${state.consoleLog.map(esc).join('\n\n') || 'Ответы появятся здесь.'}</pre>`;
}



function renderStatus() {
  const f = state.face;
  const mode = state.measureMode ? `<span class="meas">📏 Режим измерения: кликните ${state.measureMode.length ? 'вторую' : 'первую'} грань</span>` : '';
  if (state.tree?.marker != null) { $('#statusbar').innerHTML = `<span class="meas">⏪ Показан шаг ${state.tree.marker} из ${state.tree.total_steps} — правка отключена. Вернитесь в конец кнопкой ⏭ в таймлайне.</span>`; return; }
  if (state.progress) { $('#statusbar').innerHTML = `<span class="meas">⏳ ${esc(state.progress.title)}: шаг ${state.progress.done} из ${state.progress.total}…</span>`; return; }
  $('#statusbar').innerHTML = mode || (f
    ? `<span>🟧 ${esc(f.descRu || 'Грань…')}</span><span class="muted">${f.ref ? 'ссылка: ' + esc(f.ref) : ''}</span>${state.measure ? `<span class="meas">📏 ${esc(state.measure)}</span>` : ''}`
    : `<span class="muted">ЛКМ — выбрать · ЛКМ-перетаскивание — вращать · ПКМ/Shift — сдвиг · колесо — масштаб · двойной клик — общий вид</span>`);
  const fab = $('#fab');
  if (f && f.ref && !state.tool) {
    fab.style.display = 'flex';
    fab.innerHTML = `<button class="btn primary" data-act="fab-hole">⭕ Отверстие</button><button class="btn" data-act="fab-pushpull">↕️ Push/Pull</button><button class="btn" data-act="fab-sketch">✏️ Эскиз на грани</button><button class="btn" data-act="name-face">🏷 Имя</button><button class="icon" data-act="clear-face" title="Снять выбор">✕</button>`;
  } else fab.style.display = 'none';
}

// ---------- выбор в 3D ----------
function faceEntry(f) { return { ref: f.ref, body: f.body, face: f.face, label: f.descRu, point: f.point, normal: f.normal }; }

async function onPick(hit, ev) {
  if (await toolPick(ctx, hit, ev)) return;
  if (state.measureMode) {
    if (!hit || hit.type !== 'face') return;
    const info = await faceInfo(hit);
    state.measureMode.push({ ...hit, ...info });
    if (state.measureMode.length === 2) {
      const [a, b] = state.measureMode;
      vp.setSelected([a, b]);
      try { state.measure = formatMeasure((await rpc.call('scene.measure', { a: a.ref, b: b.ref })).text); } catch (e) { showError(e); }
      state.measureMode = null; state.face = a; state.tab = 'props';
    } else vp.setSelected([hit]);
    renderAll();
    return;
  }
  if (!hit || hit.type !== 'face') { state.face = null; state.face2 = null; state.measure = ''; vp.setSelected([]); renderAll(); return; }
  const info = await faceInfo(hit);
  const mine = { ...hit, ...info };
  if (ev.shiftKey && state.face) {
    state.face2 = mine;
    vp.setSelected([state.face, mine]);
    try { state.measure = formatMeasure((await rpc.call('scene.measure', { a: state.face.ref, b: mine.ref })).text); } catch (e) { showError(e); }
  } else {
    state.face = mine; state.face2 = null; state.measure = '';
    vp.setSelected([mine]);
    state.holeUV = info.planar ? faceUV(hit) : null;
    state.sel = null;
    if (!state.tool) state.tab = state.tab === 'robot' || state.tab === 'catalog' ? state.tab : 'props';
  }
  renderAll();
}
function formatMeasure(t) {
  return t.replace('centroid_dist=', 'расстояние между центрами ').replace('angle=', ' · угол ').replace('plane_gap=', ' · зазор между плоскостями ').trim() + ' (мм / градусы)';
}

// ---------- файловые операции ----------
async function pickPath(kind, title) {
  const api = window.pywebview?.api;
  if (api) {
    const fn = { folder: 'pick_folder', open: 'pick_open', save: 'pick_save', stl: 'pick_stl', step: 'pick_step' }[kind];
    try { return (await api[fn](title)) || null; } catch { /* упадём в prompt */ }
  }
  return window.prompt(`${title}\nВведите полный путь (например C:\\RoboCAD\\moy_proekt):`) || null;
}

async function newProject() {
  const path = await pickPath('folder', 'Выберите (или создайте) пустую папку для нового проекта');
  if (!path) return;
  const name = toIdent(path.split(/[\\/]/).filter(Boolean).pop() || 'project') || 'project';
  const r = await run('Проект создан', 'project.new', { path, name: path.split(/[\\/]/).filter(Boolean).pop() || name });
  if (r) closeModal();
}
async function openProject(kind) {
  const path = await pickPath(kind === 'rcad' ? 'open' : 'folder', kind === 'rcad' ? 'Выберите файл проекта .rcad' : 'Выберите папку проекта (где лежит project.json)');
  if (!path) return;
  if (await run('Проект открыт', 'project.open', { path })) closeModal();
}
async function saveProject(as) {
  if (as === 'rcad') {
    const path = await pickPath('save', 'Сохранить как единый файл .rcad');
    if (path) await run('Сохранено в файл .rcad', 'project.save', { format: 'rcad', path: path.endsWith('.rcad') ? path : path + '.rcad' });
  } else if (as === 'folder') {
    const path = await pickPath('folder', 'Сохранить проект в папку');
    if (path) await run('Сохранено в папку', 'project.save', { format: 'folder', path });
  } else if (!state.project.folder) {
    const path = await pickPath('folder', 'Проект ещё не сохранён. Выберите папку для него');
    if (path) await run('Сохранено', 'project.save', { format: 'folder', path });
  } else await run('Сохранено', 'project.save', { format: 'folder' });
}

function fileMenu() {
  openModal('Файл', `<div class="menu">
    <button class="btn big" data-act="file-new">📁 Новый проект…<small>создаст папку проекта; дальше всё сохраняется автоматически</small></button>
    <button class="btn big" data-act="file-open">📂 Открыть проект (папку)…</button>
    <button class="btn big" data-act="file-open-rcad">📦 Открыть файл .rcad…</button>
    <button class="btn big" data-act="file-save">💾 Сохранить<small>Ctrl+S</small></button>
    <button class="btn big" data-act="file-save-folder">📁 Сохранить в другую папку…</button>
    <button class="btn big" data-act="file-save-rcad">📦 Сохранить одним файлом .rcad…<small>удобно отправить или заархивировать</small></button>
    <button class="btn big" data-act="recipe">🧬 Выполнить рецепт воссоздания (.json)…<small>результат tools/rc_reconstruct.py</small></button>
    <button class="btn big" data-act="importstep">📥 Импорт STEP…<small>ваши готовые детали с точной геометрией — потом правятся обычными операциями</small></button>
    <button class="btn big" data-act="cleanup">🧹 Очистка таймлайна…<small>найти лишние шаги: неиспользуемые эскизы, шаги без эффекта</small></button>
    <button class="btn big" data-act="reference">👻 Эталонный STL / сравнение…<small>показать вашу модель «призраком» и сравнить с воссозданной</small></button></div>`);
}


function exportDialog() {
  const bd = bodies();
  if (!bd.length) { toast('info', 'Экспортировать пока нечего — сначала создайте тело.'); return; }
  openModal('Экспорт для 3D-печати и других программ', `
    <label>Формат<select id="ex-fmt"><option value="stl">STL — для слайсера (Cura, PrusaSlicer, Bambu Studio)</option><option value="step">STEP — для других CAD (Fusion, SolidWorks, FreeCAD)</option></select></label>
    <label>Что экспортировать<select id="ex-scope">${opts([['all', 'Всё'], ...bd.map((b) => [b.name, 'Только тело ' + b.name])], 'all')}</select></label>
    <label class="row"><input type="checkbox" id="ex-per" checked> Каждое тело — отдельным файлом</label>
    <label>Папка (пусто = папка «exports» внутри проекта)<input id="ex-path" placeholder="${state.project.folder ? '' : 'проект не сохранён — укажите папку'}"></label>
    <button class="btn" data-act="ex-browse">Выбрать папку…</button>
    <button class="btn primary" data-act="ex-run">Экспортировать</button>
    <pre class="console" id="ex-out">${esc(state.exportResult)}</pre>
    <p class="muted">Размеры в миллиметрах. Предупреждение W_MESH_OPEN означает, что сетка не герметична — проверьте модель.</p>`);
}


function problemsDialog() {
  const t = state.tree;
  const rows = [];
  if (t?.param_error) rows.push(['Параметры', t.param_error]);
  for (const f of allFeatures()) {
    if (f.error) rows.push([`${f.name}: ${ERR_TITLES[f.error.code] || f.error.code}`, f.error.detail]);
    for (const w of f.warnings || []) rows.push([`${f.name}: предупреждение`, w]);
  }
  for (const w of t?.warnings || []) rows.push(['Предупреждение', String(w)]);
  openModal('Проблемы модели', rows.length ? rows.map(([a, b]) => `<div class="prob"><b>${esc(a)}</b><br><small>${esc(b)}</small></div>`).join('') : '<p>Проблем нет — модель строится без ошибок ✅</p>');
}



function welcome() {
  openModal('Добро пожаловать в RoboCAD', `
    <p>Параметрический CAD для деталей роботов: эскиз → 3D → отверстия, скругления, массивы → звенья и шарниры → экспорт STL и URDF. ИИ работает в том же проекте.</p>
    <div class="steps"><div><span class="num">1</span> Деталь<small>эскиз, объём, отверстия</small></div><div><span class="num">2</span> Каталог<small>серво, NEMA, подшипники</small></div>
    <div><span class="num">3</span> Робот<small>звенья и шарниры</small></div><div><span class="num">4</span> Экспорт<small>STL, URDF</small></div></div>
    <div class="menu"><button class="btn big primary" data-act="demo-arm">🦾 Рука-манипулятор за один клик<small>три звена, два шарнира — подвигайте ползунками во вкладке «Робот»</small></button>
    <button class="btn big" data-act="demo">🚀 Пластина с отверстиями<small>самый простой пример параметрической детали</small></button>
    <button class="btn big" data-act="file-new">📁 Начать свой проект</button>
    <button class="btn big" data-act="file-open">📂 Открыть существующий проект</button>
    <button class="btn big" data-act="help">📖 Подробная справка</button></div>
    <label class="row"><input type="checkbox" id="no-welcome"> Больше не показывать при запуске</label>`);
}

async function runSteps(title, steps) {
  closeModal();
  const all = [['session.begin_step', { title }], ...steps, ['session.end_step', {}]];
  let done = 0;
  for (const [m, p] of all) {
    state.progress = steps.length > 8 ? { title, done, total: all.length } : null;
    if (state.progress) renderStatus();
    done += 1;
    try { await rpc.call(m, p); } catch (e) {
      state.progress = null;
      showError(e);
      if (m !== 'session.end_step') { try { await rpc.call('session.end_step', {}); } catch { /* ignore */ } }
      toast('info', 'Пример не собран. Если в проекте уже есть элементы с такими именами — создайте новый проект («Файл → Новый проект»).');
      return false;
    }
  }
  state.progress = null;
  renderStatus();
  return true;
}

async function demo() {
  const ok = await runSteps('Пример: пластина с отверстиями', [
    ['param.create', { name: 'w', expr: '40 mm', comment: 'ширина' }],
    ['param.create', { name: 'h', expr: '30 mm', comment: 'длина' }],
    ['param.create', { name: 't', expr: '5 mm', comment: 'толщина' }],
    ['sketch.create', { name: 'base_sketch', plane: 'XY' }],
    ['sketch.add', { sketch: 'base_sketch', entities: [{ t: 'rect', origin: [0, 0], w: 'w', h: 'h', fix_origin: true }] }],
    ['feature.extrude', { profile: 'base_sketch', distance: 't', mode: 'new', name: 'Base' }],
    ['feature.hole', { face: 'Base.face(top)', at: ['6 mm', '6 mm'], diameter: '3.2 mm', depth: 'through' }],
    ['feature.hole', { face: 'Base.face(top)', at: ['w-6', 'h-6'], diameter: '3.2 mm', depth: 'through' }],
  ]);
  if (ok) toast('ok', 'Пример собран. Измените параметр w слева (например на 60 мм) — деталь перестроится.');
}

async function demoArm() {
  const ok = await runSteps('Пример: рука-манипулятор', [
    ['part.create', { name: 'base' }], ['part.create', { name: 'arm' }], ['part.create', { name: 'forearm' }],
    ['sketch.create', { name: 'base_s', plane: 'XY', part: 'base' }],
    ['sketch.add', { sketch: 'base_s', entities: [{ t: 'rrect', origin: [-30, -30], w: 60, h: 60, r: 6 }] }],
    ['feature.extrude', { profile: 'base_s', distance: '10 mm', name: 'Base' }],
    ['feature.hole', { face: 'Base.face(top)', at: ['0 mm', '0 mm'], diameter: '6 mm' }],
    ['feature.plane', { name: 'z10', base: 'XY', offset: '10 mm', part: 'arm' }],
    ['sketch.create', { name: 'arm_s', plane: 'z10', part: 'arm' }],
    ['sketch.add', { sketch: 'arm_s', entities: [{ t: 'slot', c: [32, 0], length: 80, width: 16 }] }],
    ['feature.extrude', { profile: 'arm_s', distance: '10 mm', name: 'Arm' }],
    ['feature.hole', { face: 'Arm.face(top)', at: ['0 mm', '0 mm'], diameter: '6 mm' }],
    ['feature.hole', { face: 'Arm.face(top)', at: ['64 mm', '0 mm'], diameter: '6 mm' }],
    ['feature.plane', { name: 'z20', base: 'XY', offset: '20 mm', part: 'forearm' }],
    ['sketch.create', { name: 'fore_s', plane: 'z20', part: 'forearm' }],
    ['sketch.add', { sketch: 'fore_s', entities: [{ t: 'slot', c: [96, 0], length: 80, width: 14 }] }],
    ['feature.extrude', { profile: 'fore_s', distance: '8 mm', name: 'Forearm' }],
    ['feature.hole', { face: 'Forearm.face(top)', at: ['64 mm', '0 mm'], diameter: '6 mm' }],
    ['asm.link.create', { name: 'base_link', part: 'base', density_g_cm3: 1.27 }],
    ['asm.link.create', { name: 'arm_link', part: 'arm', density_g_cm3: 1.27 }],
    ['asm.link.create', { name: 'forearm_link', part: 'forearm', density_g_cm3: 1.27 }],
    ['asm.joint.create', { name: 'shoulder', parent: 'base_link', child: 'arm_link', origin: [0, 0, 10], axis: [0, 0, 1], lower: -150, upper: 150 }],
    ['asm.joint.create', { name: 'elbow', parent: 'arm_link', child: 'forearm_link', origin: [64, 0, 20], axis: [0, 0, 1], lower: -140, upper: 140 }],
  ]);
  if (ok) {
    await rpc.call('asm.pose.set', { values: { shoulder: 35, elbow: -50 } });
    state.tab = 'robot'; state.ribbon = 'robot'; state.showJoints = true;
    toast('ok', 'Рука собрана. Двигайте шарниры ползунками во вкладке «Робот».');
    await loadAsm(); renderAll();
  }
}

// ---------- поза (ползунки) ----------
let poseBusy = false;
let posePending = null;
async function setPose(joint, value) {
  posePending = { joint, value };
  if (poseBusy) return;
  poseBusy = true;
  while (posePending) {
    const p = posePending; posePending = null;
    try { await rpc.call('asm.pose.set', { joint: p.joint, value: p.value }); await loadAsm(); } catch (e) { showError(e); }
    for (const inp of $$(`input.jval[data-joint="${CSS.escape(p.joint)}"]`)) inp.value = p.value;
  }
  poseBusy = false;
  const mass = state.asm; void mass;
}

function referenceDialog() {
  const bd = bodies();
  const rows = state.refs.map((r) => {
    const size = r.bbox[0].map((lo, i) => fmt(r.bbox[1][i] - lo, 2)).join(' × ');
    const on = vp.refs.get(r.name)?.visible !== false;
    return `<div class="he"><div class="hh"><b>👻 ${esc(r.name)}</b><small>${r.triangles} треуг. · ${size} мм · ${fmt(r.volume, 0)} мм³</small></div>
      <div class="row gap"><button class="btn sm ${on ? 'on' : ''}" data-act="ref-toggle" data-name="${esc(r.name)}">${on ? 'Показан' : 'Скрыт'}</button>
      <button class="btn sm danger" data-act="ref-remove" data-name="${esc(r.name)}">Убрать</button></div></div>`;
  }).join('');
  openModal('Эталонные STL и сравнение', `<div id="ref-box">
    <p class="muted">Эталон — ваш STL, показанный оранжевым «призраком» рядом с моделью. Он не входит в проект. Загрузите его и сравните с воссозданным телом.</p>
    <label>Путь к STL<input id="ref-path" placeholder="C:\\models\\body.stl"></label>
    <div class="row gap"><button class="btn" data-act="ref-browse">Выбрать файл…</button><button class="btn primary" data-act="ref-load">Загрузить эталон</button></div>
    ${rows || '<p class="muted">Эталонов пока нет.</p>'}
    <h4>Сравнить тело с эталоном</h4>
    ${state.refs.length && bd.length ? `<div class="two"><label>Эталон<select id="cmp-ref">${opts(state.refs.map((r) => [r.name, r.name]))}</select></label>
      <label>Тело<select id="cmp-body">${opts(bd.map((b) => [b.name, b.name]))}</select></label></div>
      <button class="btn primary" data-act="ref-compare">Сравнить</button>` : '<p class="muted">Нужны эталон и тело.</p>'}
    <pre class="console" id="cmp-out">${esc(state.cmpResult || '')}</pre>
    <p class="muted">IoU — доля общего объёма (1,0 — совпадение). Расстояние — между поверхностями; «макс» — худшее локальное отклонение.</p></div>`, true);
}

function importStepDialog() {
  openModal('Импорт STEP', `<p class="muted">Деталь появится с точной геометрией (мм). Дальше её можно править: вырезы, отверстия, скругления, массивы. В STEP из Fusion часто лежат сразу все тела — включите разделение и перечислите имена от большего тела к меньшему.</p>
    <label>Путь к файлу STEP<input id="st-path" placeholder="C:\\models\\tail_box.step"></label>
    <div class="row gap"><button class="btn" data-act="st-browse">Выбрать файл…</button></div>
    <label>Имя (латиницей)<input id="st-name" value="part"></label>
    <label class="row"><input type="checkbox" id="st-split" checked> Разделить на отдельные тела</label>
    <label>Имена тел (через запятую, от большего объёма к меньшему)<input id="st-names" placeholder="body, head"></label>
    <button class="btn primary" data-act="st-run">Импортировать</button>`);
}

async function cleanupDialog() {
  const r = await run('', 'timeline.analyze', { data: true });
  if (!r) return;
  const c = r.data.candidates;
  state.cleanup = c;
  const body = c.length ? `<p class="muted">Всего шагов: ${r.data.steps}. Отметьте, что удалить. Предварительно отмечены безопасные: неиспользуемое и бесполезное. Шаг, от которого зависят другие, программа не удалит.</p>
    ${c.map((x) => `<label class="row"><input type="checkbox" class="cl" data-id="${esc(x.id)}" ${x.safe ? 'checked' : ''}> <span>${FEATURE_ICONS[x.type] || ''} <b>${esc(x.name || x.id)}</b> <small class="muted">(${esc(FEATURE_TYPES[x.type] || x.type)}, деталь ${esc(x.part)})</small><br><small>${esc(x.text)}</small></span></label>`).join('')}
    <div class="row gap"><button class="btn primary" data-act="cl-run">Удалить выбранные</button><button class="btn" data-act="close-modal">Закрыть</button></div>
    <p class="muted">После удаления программа покажет, изменились ли объёмы тел. Не понравилось — «↶ Отменить» вернёт всё.</p>`
    : '<p>Лишних шагов не найдено ✅</p><p class="muted">Проверяются: неиспользуемые эскизы и плоскости, шаги без эффекта, подавленные и сломанные шаги, шаги с очень малым вкладом.</p>';
  openModal('Очистка таймлайна', body, true);
}

function importRecipe() {
  const inp = document.createElement('input');
  inp.type = 'file';
  inp.accept = '.json,application/json';
  inp.onchange = async () => {
    const file = inp.files[0];
    if (!file) return;
    let recipe;
    try { recipe = JSON.parse(await file.text()); } catch { return toast('err', 'Файл не похож на рецепт', 'Нужен .json из tools/rc_reconstruct.py'); }
    if (!Array.isArray(recipe.commands)) return toast('err', 'В файле нет списка команд (commands)');
    toast('info', `Выполняю рецепт «${recipe.name || file.name}»: ${recipe.commands.length} команд…`);
    const ok = await runSteps(`Рецепт: ${recipe.name || file.name}`, recipe.commands.map((c) => [c.method, c.params]));
    if (ok) toast('ok', `Тело «${recipe.name}» воссоздано (${recipe.commands.length} команд). Сравните с эталоном: «Инспектор → Эталон STL».`);
  };
  inp.click();
}

const selectIn = (type, id) => { state.sel = { type, id }; state.face = null; vp.setSelected([]); vp.selectBody(type === 'body' ? id : null); state.tab = 'props'; renderAll(); };
const pf = (id) => normExpr(val(id));

const A = {
  ...Object.fromEntries(Object.entries(toolActions).map(([k, fn]) => [k, (el) => fn(ctx, el)])),
  'close-modal': () => closeModal(),
  tab: (el) => { state.tab = el.dataset.tab; closeModal(); if (state.tab === 'catalog' && !state.catalog) loadCatalog(); renderRight(); renderRibbonBar(); },
  ribbon: (el) => { state.ribbon = el.dataset.k; renderRibbonBar(); },
  'ribbon-cmd': (el) => {
    const c = el.dataset.cmd;
    if (c === 'joints') { state.showJoints = !state.showJoints; applyPose(); }
    else if (c === 'ortho') { state.ortho = !state.ortho; vp.setOrtho(state.ortho); }
    else if (c === 'opacity') { state.opacity = !state.opacity; vp.setOpacity(state.opacity); }
    else if (c === 'grid') { state.grid = !state.grid; vp.setGrid(state.grid); }
    else if (c === 'shot') A.shot();
    else if (c === 'reference') A.reference();
    else if (c === 'recipe') A.recipe();
    else if (c === 'importstep') A.importstep();
    else if (c === 'cleanup') A.cleanup();
    else if (c === 'measure') { state.measureMode = []; state.face = null; vp.setSelected([]); toast('info', 'Кликните первую, затем вторую грань.'); }
    renderAll();
  },
  reference: () => referenceDialog(),
  importstep: () => importStepDialog(),
  cleanup: () => cleanupDialog(),
  'st-browse': async () => { const p = await pickPath('step', 'Выберите STEP'); if (p) $('#st-path').value = p; },
  'st-run': async () => {
    const path = val('st-path').trim();
    if (!path) return toast('err', 'Укажите путь к STEP');
    const names = val('st-names').split(',').map((x) => toIdent(x.trim())).filter(Boolean);
    const params = { path, name: ident(val('st-name') || 'part', 'Имя'), split: chk('st-split'), data: true };
    if (names.length) params.names = names;
    const r = await run('', 'import.step', params);
    if (r) { closeModal(); toast('ok', `Импортировано: ${r.data.bodies.join(', ')}`); vp._fitted = false; }
  },
  'cl-run': async () => {
    const ids = $$('.cl:checked').map((x) => x.dataset.id);
    if (!ids.length) return toast('info', 'Ничего не отмечено');
    const r = await run('', 'timeline.cleanup', { ids, data: true });
    if (!r) return;
    closeModal();
    const d = r.data;
    toast(d.volume_changes.length ? 'err' : 'ok', `Удалено шагов: ${d.removed.length}${d.skipped.length ? `, оставлено: ${d.skipped.length}` : ''}`, d.volume_changes.length ? `Объёмы изменились: ${d.volume_changes.join('; ')}. «↶ Отменить» вернёт всё.` : 'Объёмы тел не изменились.');
  },
  recipe: () => { closeModal(); importRecipe(); },
  'ref-browse': async () => { const p = await pickPath('stl', 'Выберите STL'); if (p) $('#ref-path').value = p; },
  'ref-load': async () => {
    const path = val('ref-path').trim();
    if (!path) return toast('err', 'Укажите путь к STL');
    const r = await run('', 'reference.load', { path, data: true });
    if (r) { toast('ok', r.text); await loadRefs(); referenceDialog(); }
  },
  'ref-toggle': (el) => { const m = vp.refs.get(el.dataset.name); if (m) { vp.setReferenceVisible(el.dataset.name, !m.visible); referenceDialog(); } },
  'ref-remove': async (el) => { await run('', 'reference.remove', { name: el.dataset.name }); await loadRefs(); referenceDialog(); },
  'ref-compare': async () => {
    const r = await run('', 'reference.compare', { reference: val('cmp-ref'), body: val('cmp-body'), data: true });
    if (!r) return;
    const m = r.data;
    state.cmpResult = `Объём: ${fmt(m.volume_b, 1)} мм³ (эталон ${fmt(m.volume_a, 1)}, разница ${fmt(m.volume_diff_pct, 2)}%)\nГабариты: ${m.size_b.map((v) => fmt(v, 2)).join(' × ')} (эталон ${m.size_a.map((v) => fmt(v, 2)).join(' × ')})\nIoU (совпадение объёма): ${fmt(m.iou, 3)}\nРасстояние между поверхностями: среднее ${fmt(m.mean_dist, 3)}, 95% точек ≤ ${fmt(m.p95_dist, 3)}, максимум ${fmt(m.max_dist, 2)} мм`;
    const o = $('#cmp-out'); if (o) o.textContent = state.cmpResult;
  },
  'term-toggle': () => term.toggle(),
  'term-restart': () => term.restart(),
  'term-clear': () => term.clear(),
  help: () => openModal('Справка RoboCAD', HELP_HTML, true),
  welcome: () => welcome(),
  demo: () => demo(),
  'demo-arm': () => demoArm(),
  file: () => fileMenu(),
  'file-new': () => newProject(),
  'file-open': () => openProject('folder'),
  'file-open-rcad': () => openProject('rcad'),
  'file-save': () => { closeModal(); saveProject(); },
  'file-save-folder': () => { closeModal(); saveProject('folder'); },
  'file-save-rcad': () => { closeModal(); saveProject('rcad'); },
  undo: () => run('Шаг отменён', 'session.undo_step'),
  export: () => exportDialog(),
  'ex-browse': async () => { const p = await pickPath('folder', 'Папка для экспорта'); if (p) $('#ex-path').value = p; },
  'ex-run': async () => {
    const fmtName = val('ex-fmt');
    const params = { scope: val('ex-scope'), per_body: chk('ex-per'), data: true };
    if (val('ex-path').trim()) params.path = val('ex-path').trim();
    const r = await run('', fmtName === 'stl' ? 'export.stl' : 'export.step', params);
    if (r) { state.exportResult = r.text; const o = $('#ex-out'); if (o) o.textContent = r.text; toast('ok', 'Экспорт выполнен'); }
  },
  problems: () => problemsDialog(),
  view: (el) => vp.setView(el.dataset.v),
  edges: (el) => { vp.setEdges(!vp.showEdges); el.classList.toggle('on', vp.showEdges); },
  theme: () => {
    const dark = document.documentElement.dataset.theme !== 'dark';
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    localStorage.setItem('rc_theme', dark ? 'dark' : 'light');
    vp.setTheme(dark);
    term?.setTheme(dark);
  },
  shot: () => { const a = document.createElement('a'); a.href = vp.screenshotPng(); a.download = 'robocad.png'; a.click(); },

  'param-form': () => {
    $('#param-form').innerHTML = `<div class="inline"><input id="np-name" placeholder="имя (латиницей), напр. wall"><input id="np-expr" placeholder="значение, напр. 1.6 мм">
      <button class="btn primary" data-act="param-add">Добавить</button></div>`;
    $('#np-name').focus();
  },
  'param-add': async () => {
    const name = ident(val('np-name'), 'Параметр');
    if (!name) return toast('err', 'Введите имя параметра', 'Только латинские буквы, цифры и _ (русские буквы переведутся автоматически).');
    await run(`Параметр ${name} создан`, 'param.create', { name, expr: normExpr(val('np-expr') || '0') });
  },
  'param-del': (el) => run('Параметр удалён', 'param.delete', { name: el.dataset.name }),

  'sel-feature': (el) => selectIn('feature', el.dataset.id),
  'marker-to': (el) => run('', 'timeline.marker', { feature: el.dataset.id }),
  'marker-step': (el) => {
    const total = state.tree.total_steps;
    const cur = state.tree.marker ?? total;
    return run('', 'timeline.marker', { position: Math.max(0, Math.min(total, cur + Number(el.dataset.d))) });
  },
  'marker-end': () => run('', 'timeline.marker', { position: null }),
  'sel-body': (el) => { state.mass = ''; selectIn('body', el.dataset.id); },
  'sel-link': (el) => selectIn('link', el.dataset.id),
  'sel-joint': (el) => selectIn('joint', el.dataset.id),
  suppress: (el) => run('', 'feature.suppress', { feature: el.dataset.id, suppressed: el.dataset.on === '1' }),
  lock: (el) => run(el.dataset.on === '1' ? 'Заблокировано от ИИ' : 'Блокировка снята', el.dataset.on === '1' ? 'session.lock' : 'session.unlock', { id: el.dataset.id }),
  'del-feature': (el) => run('Элемент удалён', 'feature.delete', { feature: el.dataset.id }),
  mass: async (el) => {
    const r = await run('', 'scene.mass', { id: el.dataset.id, density_g_cm3: parseFloat(val('mass-mat')), data: true });
    if (r) {
      const d = r.data;
      state.mass = `Масса: ${fmt(d.mass_g, 2)} г\nЦентр масс: ${d.com.map((v) => fmt(v, 1)).join(', ')} мм\nИнерция (Ixx, Iyy, Izz): ${[0, 1, 2].map((i) => fmt(d.inertia_g_mm2[i][i], 0)).join(', ')} г·мм²`;
      renderRight();
    }
  },
  'edit-feature': async (el) => {
    const type = el.dataset.type;
    const set = {};
    for (const [k, , kind] of EDIT[type]) {
      if (kind === 'check') set[k] = chk('pe-' + k);
      else if (kind === 'pair') set[k] = [pf(`pe-${k}0`), pf(`pe-${k}1`)];
      else set[k] = (k === 'axis' || k === 'direction') ? val('pe-' + k) : pf('pe-' + k);
    }
    await run('Изменено', 'feature.edit', { feature: el.dataset.id, set });
  },
  'ent-del': (el) => run('Фигура удалена', 'sketch.delete_entity', { sketch: el.dataset.sk, entity: el.dataset.id }),
  'edit-link': (el) => {
    const set = { density_g_cm3: parseFloat(val('lk-density').replace(',', '.')) };
    const m = val('lk-mass').trim();
    set.mass_g = m ? parseFloat(m.replace(',', '.')) : null;
    return run('Звено изменено', 'asm.link.edit', { link: el.dataset.id, set });
  },
  'edit-joint': (el) => run('Шарнир изменён', 'asm.joint.edit', { joint: el.dataset.id, set: {
    type: val('jt-type'), origin: ['ox', 'oy', 'oz'].map((k) => pf('jt-' + k)), axis: ['ax', 'ay', 'az'].map((k) => pf('jt-' + k)),
    lower: pf('jt-lo'), upper: pf('jt-hi'), effort: parseFloat(val('jt-ef')) || 1, velocity: parseFloat(val('jt-ve')) || 1,
  } }),
  'asm-del': (el) => { state.sel = null; return run('Удалено', 'asm.delete', { name: el.dataset.name }); },
  'pose-reset': async () => { await run('', 'asm.pose.reset'.replace('.reset', '.set'), { reset: true }); await loadAsm(); renderRight(); },

  'fab-hole': () => { openTool(ctx, 'hole', { face: faceEntry(state.face), u: fmt(state.holeUV?.u ?? 0, 3).replace(',', '.'), v: fmt(state.holeUV?.v ?? 0, 3).replace(',', '.') }); vp.setSelected([state.face]); },
  'fab-pushpull': () => { openTool(ctx, 'pushpull', { face: faceEntry(state.face) }); vp.setSelected([state.face]); },
  'fab-sketch': () => { openTool(ctx, 'sketch', { plane: '__face', face: faceEntry(state.face) }); vp.setSelected([state.face]); },
  'name-face': async () => {
    if (!state.face) return;
    const raw = window.prompt('Имя для грани (латиницей), например mount_face. Имя сохранится, даже если модель изменится:');
    if (!raw) return;
    const name = toIdent(raw);
    await run(`Грань названа ${state.face.body}.${name}`, 'feature.name_ref', { selector: state.face.ref, name });
  },
  'clear-face': () => { state.face = null; vp.setSelected([]); renderAll(); },

  'cat-select': (el) => {
    state.catSel = el.dataset.id;
    const item = state.catalog.find((i) => i.id === state.catSel);
    state.catVals = catalogDefaults(item, nextName);
    renderRight();
  },
  'cat-search': () => {},
  'cat-insert': async () => {
    const item = state.catalog.find((i) => i.id === state.catSel);
    const p = catalogParams(item, state.catVals);
    if (!p.name) return toast('err', 'Введите имя детали (латиницей)');
    const r = await run(`${item.title}: вставлено`, 'lib.insert', p);
    if (r) { state.catSel = null; if (item.note) toast('info', item.note); }
  },

  'ai-stop': () => run('ИИ остановлен', 'session.stop'),
  'ai-resume': () => run('ИИ может продолжать', 'session.resume'),
  'ai-say': async () => { const t = val('ai-say').trim(); if (t && await run('Сообщение поставлено в очередь', 'session.say', { text: t })) $('#ai-say').value = ''; },
  decide: (el) => run('Решение принято', 'decision.answer', { id: el.dataset.id, option: el.dataset.opt, remember: val('rem-' + el.dataset.id) || 'none' }),
  'con-quick': (el) => consoleRun(el.dataset.m, JSON.parse(el.dataset.p)),
  'con-run': () => {
    let p = {};
    try { p = JSON.parse(val('con-p') || '{}'); } catch { return toast('err', 'Параметры — не корректный JSON'); }
    consoleRun(val('con-m').trim(), p);
  },
};

async function consoleRun(method, params) {
  if (!method) return toast('err', 'Укажите имя команды');
  let out;
  try { out = (await rpc.call(method, params)).text; } catch (e) { out = `ОШИБКА ${e.code || ''}: ${e.data?.detail || e.message}${e.data?.hint ? '\nПодсказка: ' + e.data.hint : ''}`; }
  state.consoleLog.unshift(`> ${method} ${JSON.stringify(params)}\n${out}`);
  state.consoleLog = state.consoleLog.slice(0, 20);
  renderRight();
}



// ---------- события ----------
document.addEventListener('click', (e) => {
  const el = e.target.closest('[data-act]');
  if (!el) return;
  if (el.tagName === 'INPUT' || el.tagName === 'SELECT') return;
  const fn = A[el.dataset.act];
  if (el.dataset.dbl) {
    // двойной клик считаем сами: после первого клика панель перерисовывается, и браузер dblclick не пошлёт
    const now = Date.now();
    const last = state.lastClick;
    state.lastClick = { id: el.dataset.id, t: now };
    if (last && last.id === el.dataset.id && now - last.t < 450 && A[el.dataset.dbl]) { e.stopPropagation(); state.lastClick = null; A[el.dataset.dbl](el); return; }
  }
  if (fn) { e.stopPropagation(); fn(el); }
});
document.addEventListener('change', (e) => {
  const el = e.target;
  const d = el.dataset || {};
  if (d.tm) { const t = state.tool; const arr = new Set(t.vals[d.tm] || []); if (el.checked) arr.add(d.val); else arr.delete(d.val); t.vals[d.tm] = [...arr]; return; }
  if (d.tf) setField(ctx, d.tf, el.type === 'checkbox' ? el.checked : el.value, el.tagName === 'SELECT' || el.type === 'checkbox');
  else if (d.cf) { state.catVals[d.cf] = el.type === 'checkbox' ? el.checked : el.value; }
  else if (d.joint && !d.live) setPose(d.joint, parseFloat(el.value) || 0);
  else if (d.param) run('Параметр изменён', 'param.set', { name: d.param, expr: normExpr(el.value) });
  else if (d.dim) run('Размер изменён', 'sketch.dimension', { sketch: d.sk, target: d.dim, expr: normExpr(el.value) });
  else if (d.act && A[d.act] && (el.tagName === 'INPUT' || el.tagName === 'SELECT')) A[d.act](el);
  if (el.id === 'no-welcome') localStorage.setItem('rc_no_welcome', el.checked ? '1' : '');
});
document.addEventListener('input', (e) => {
  const el = e.target;
  const d = el.dataset || {};
  if (d.tf && el.type !== 'checkbox' && el.tagName !== 'SELECT') setField(ctx, d.tf, el.value, false);
  else if (d.cf && el.type !== 'checkbox' && el.tagName !== 'SELECT') state.catVals[d.cf] = el.value;
  else if (d.joint && d.live) setPose(d.joint, parseFloat(el.value));
  else if (d.act === 'cat-search') { state.catQuery = el.value; renderRight(); const q = $('#cat-q'); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
});
document.addEventListener('keydown', (e) => {
  if (e.ctrlKey && e.code === 'Backquote') { e.preventDefault(); e.stopPropagation(); term?.toggle(); }
}, true);
document.addEventListener('keydown', (e) => {
  if (e.target.closest?.('#termpanel')) return;  // в терминале Ctrl+S, Esc, цифры и т.д. принадлежат оболочке
  const typing = /INPUT|TEXTAREA|SELECT/.test(e.target.tagName);
  if (e.key === 'Enter' && e.target.matches('[data-param],[data-dim]')) e.target.blur();
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !typing) { e.preventDefault(); A.undo(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); saveProject(); }
  if (e.key === 'Escape') {
    closeModal();
    if (state.measureMode) { state.measureMode = null; renderAll(); }
    else if (state.tool) closeTool(ctx);
    else if (state.face) A['clear-face']();
  }
  if (!typing && !e.ctrlKey && !e.metaKey) {
    const v = { 1: 'iso', 2: 'top', 3: 'front', 4: 'right', 5: 'left', 6: 'back', 7: 'bottom' }[e.key];
    if (v) vp.setView(v);
    if (e.key.toLowerCase() === 'f') vp.setView('iso');
  }
});

// ---------- запуск ----------
async function main() {
  const theme = localStorage.getItem('rc_theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  document.documentElement.dataset.theme = theme;
  vp = new Viewport($('#viewport'), {
    onPick: (hit, ev) => onPick(hit, ev),
    onHover: (hit) => { vp.setHover(hit); $('#viewport').style.cursor = hit ? 'pointer' : 'default'; },
  });
  vp.setTheme(theme === 'dark');
  window.rcDebug = { vp, state };
  term = new TermPanel({ panel: $('#termpanel'), host: $('#term-host'), titleEl: $('#term-title'), getToken: () => rpc.token });
  term.setTheme(theme === 'dark');
  const savedH = parseInt(localStorage.getItem('rc_term_h') || '0', 10);
  if (savedH >= 110) $('#termpanel').style.height = savedH + 'px';
  $('#term-resize').addEventListener('pointerdown', (e) => {
    e.preventDefault();
    const startY = e.clientY;
    const startH = $('#termpanel').getBoundingClientRect().height;
    const move = (ev) => { $('#termpanel').style.height = Math.max(110, startH + (startY - ev.clientY)) + 'px'; };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      localStorage.setItem('rc_term_h', String(Math.round($('#termpanel').getBoundingClientRect().height)));
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  });
  rpc = new Rpc({
    onNotify: (m) => { if (m === 'event.changed' || m === 'event.reset') scheduleRefresh(); else if (m === 'event.header') loadDecisions().then(renderTop); },
    onStatus: (s) => { state.status = s; renderTop(); if (s === 'reconnected') scheduleRefresh(); },
    onHeader: (h) => {
      const decChanged = h.dec !== state.hdr.dec;
      const poseChanged = h.pose !== state.hdr.pose;
      const refChanged = h.ref !== state.hdr.ref;
      const markerChanged = h.marker !== state.hdr.marker;
      state.hdr = h; renderTop();
      if (decChanged) loadDecisions().then(renderRight);
      if (markerChanged && state.tree) scheduleRefresh();
      if (refChanged && state.tree) loadRefs().then(() => { if ($('#modal #ref-box')) referenceDialog(); });
      if (poseChanged && !poseBusy && state.tree) loadAsm().then(() => { if (state.tab === 'robot') renderRight(); });
    },
  });
  renderAll();
  try {
    await rpc.connect();
  } catch (e) {
    $('#viewport').insertAdjacentHTML('beforeend', `<div class="fatal"><h2>Нет связи с ядром</h2><p>${esc(e.message)}.</p><p>Запустите программу через <code>start_robocad.bat</code> — он сам создаёт безопасный токен и открывает окно.</p></div>`);
    return;
  }
  await refresh();
  if (!localStorage.getItem('rc_no_welcome') && !bodies().length) welcome();
}
main();
