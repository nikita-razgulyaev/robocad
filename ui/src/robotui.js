// Лента инструментов (как в Fusion), таймлайн, вкладки «Робот» и «Каталог».
import { esc, fmt, FEATURE_ICONS, FEATURE_TYPES, JOINT_TYPES, toIdent, normExpr } from './util.js';

// ---- лента ---------------------------------------------------------------------------
export const RIBBON = {
  solid: {
    title: 'Конструкция',
    groups: [
      ['Создать', [['sketch', '✏️', 'Эскиз'], ['extrude', '🧱', 'Выдавить'], ['pushpull', '↕️', 'Push/Pull'], ['revolve', '🌀', 'Вращение'], ['hole', '⭕', 'Отверстие'], ['part', '📦', 'Деталь']]],
      ['Изменить', [['fillet', '🔘', 'Скругление'], ['chamfer', '◣', 'Фаска'], ['shell', '🫙', 'Оболочка'], ['boolean', '➕', 'Объединить']]],
      ['Копировать', [['pattern', '▦', 'Массив'], ['mirror', '🪞', 'Зеркало']]],
      ['Конструкция', [['plane', '▱', 'Плоскость']]],
    ],
  },
  sketch: {
    title: 'Эскиз',
    groups: [
      ['Фигуры', [['shapes', '▭', 'Прямоугольник', { kind: 'rect' }], ['shapes', '▢', 'Скруглённый', { kind: 'rrect' }], ['shapes', '◯', 'Окружность', { kind: 'circle' }], ['shapes', '⬭', 'Паз', { kind: 'slot' }], ['shapes', '⬡', 'Многоугольник', { kind: 'polygon' }]]],
      ['Эскиз', [['sketch', '✏️', 'Новый эскиз']]],
    ],
  },
  robot: {
    title: 'Робот',
    groups: [
      ['Звенья и шарниры', [['link', '🦴', 'Звено'], ['joint', '🔩', 'Шарнир']]],
      ['Движение', [['@tab:robot', '🎚', 'Поза / ползунки'], ['@joints', '🧭', 'Показать оси']]],
      ['Каталог', [['@tab:catalog', '📚', 'Сервы, моторы, крепёж']]],
      ['Экспорт', [['urdf', '📤', 'URDF']]],
    ],
  },
  inspect: {
    title: 'Инспектор',
    groups: [
      ['Измерить', [['@measure', '📏', 'Расстояние / угол'], ['@tab:props', '⚖', 'Масса и габариты']]],
      ['Эталон', [['@reference', '👻', 'Эталон STL / сравнить'], ['@recipe', '🧬', 'Рецепт воссоздания'], ['@importstep', '📥', 'Импорт STEP']]],
      ['История', [['@cleanup', '🧹', 'Очистка таймлайна']]],
      ['Вид', [['@ortho', '🧊', 'Проекция'], ['@opacity', '🔍', 'Прозрачность'], ['@grid', '▦', 'Сетка'], ['@shot', '📷', 'Снимок']]],
    ],
  },
};

export function renderRibbon(state) {
  const tabs = Object.entries(RIBBON).map(([k, r]) => `<button class="rtab ${state.ribbon === k ? 'on' : ''}" data-act="ribbon" data-k="${k}">${r.title}</button>`).join('');
  const cur = RIBBON[state.ribbon];
  const groups = cur.groups.map(([title, items]) => `<div class="rgroup"><div class="ritems">${items.map(([tool, icon, label, preset]) => {
    const on = state.tool?.id === tool || (tool === '@joints' && state.showJoints) || (tool === '@ortho' && state.ortho) || (tool === '@opacity' && state.opacity) || (tool === '@grid' && state.grid);
    const act = tool.startsWith('@') ? (tool.startsWith('@tab:') ? 'tab' : 'ribbon-cmd') : 'tool-open';
    const attrs = tool.startsWith('@tab:') ? `data-tab="${tool.slice(5)}"` : tool.startsWith('@') ? `data-cmd="${tool.slice(1)}"` : `data-tool="${tool}" ${preset ? `data-preset='${JSON.stringify(preset)}'` : ''}`;
    return `<button class="rbtn ${on ? 'on' : ''}" data-act="${act}" ${attrs} title="${esc(label)}"><span class="ri">${icon}</span><span class="rl">${esc(label)}</span></button>`;
  }).join('')}</div><div class="rgt">${title}</div></div>`).join('');
  return `<div class="rtabs">${tabs}</div><div class="rbody">${groups}</div>`;
}

// ---- таймлайн --------------------------------------------------------------------------------
export function renderTimeline(state) {
  const parts = state.tree?.parts || [];
  const total = state.tree?.total_steps || 0;
  const marker = state.tree?.marker;
  const at = marker ?? total;
  const chips = [];
  for (const p of parts) {
    for (const f of p.features) {
      const sel = state.sel?.type === 'feature' && state.sel.id === f.id;
      const rolled = f.state === 'rolledback';
      chips.push(`<button class="tl ${sel ? 'sel' : ''} st-${f.state} ${f.suppressed ? 'supp' : ''} ${rolled ? 'rolled' : ''}" data-act="sel-feature" data-dbl="marker-to" data-id="${f.id}" title="${esc(`${FEATURE_TYPES[f.type] || f.type}: ${f.name}${f.state === 'error' ? ' — ' + (f.error?.detail || f.state) : ''}. Двойной клик — показать модель на этом шаге`)}">${FEATURE_ICONS[f.type] || '▫️'}<small>${esc(f.name)}</small></button>`);
    }
  }
  const ctl = total
    ? `<span class="tlctl"><button class="icon" data-act="marker-step" data-d="-1" title="Шаг назад" ${at <= 0 ? 'disabled' : ''}>⏪</button><button class="icon" data-act="marker-step" data-d="1" title="Шаг вперёд" ${marker == null ? 'disabled' : ''}>⏩</button><button class="icon" data-act="marker-end" title="В конец (включить правку)" ${marker == null ? 'disabled' : ''}>⏭</button></span>`
    : '';
  const note = marker != null ? `<span class="tlnote">Показан шаг ${marker} из ${total} — правка отключена</span>` : '';
  return chips.length ? ctl + note + chips.join('<i class="tl-sep">›</i>') : '<span class="muted">Таймлайн: здесь появятся шаги построения</span>';
}

// ---- вкладка «Робот» -----------------------------------------------------------------------------
export function tabRobot(state) {
  const a = state.asm;
  if (!a || (!a.links.length && !a.joints.length)) {
    return `<div class="card"><h4>🦾 Робот</h4>
      <p class="muted">Здесь вы собираете кинематику: <b>звенья</b> (детали) соединяются <b>шарнирами</b>. Затем можно двигать шарниры ползунками, смотреть массу и центр масс и выгрузить URDF для ROS/симуляторов.</p>
      <ol class="steps-list"><li>Сделайте детали (или вставьте из «Каталога»).</li><li>Кнопка <b>«Звено»</b> — превратите деталь в звено.</li><li>Кнопка <b>«Шарнир»</b> — кликните по отверстию под ось.</li><li>Двигайте ползунок, проверьте пределы хода.</li><li><b>URDF</b> — экспорт.</li></ol>
      <div class="row gap"><button class="btn primary" data-act="tool-open" data-tool="link">🦴 Звено</button><button class="btn" data-act="tab" data-tab="catalog">📚 Каталог</button></div></div>`;
  }
  let html = `<div class="card"><h4>🦾 Робот</h4>
    <p>Масса: <b>${fmt(a.total_mass_g, 1)} г</b>${a.com_mm ? ` · центр масс: <b>${a.com_mm.map((v) => fmt(v, 1)).join(', ')}</b> мм` : ''}</p>
    <div class="row gap"><button class="btn sm" data-act="tool-open" data-tool="link">🦴 Звено</button><button class="btn sm" data-act="tool-open" data-tool="joint">🔩 Шарнир</button>
    <button class="btn sm ${state.showJoints ? 'on' : ''}" data-act="ribbon-cmd" data-cmd="joints">🧭 Оси</button>
    <button class="btn sm" data-act="pose-reset">↺ Нулевая поза</button><button class="btn sm primary" data-act="tool-open" data-tool="urdf">📤 URDF</button></div></div>`;
  html += `<div class="card"><h4>Шарниры</h4>`;
  if (!a.joints.length) html += '<p class="muted">Шарниров пока нет. Нажмите «Шарнир».</p>';
  for (const j of a.joints) {
    const unit = j.type === 'prismatic' ? 'мм' : '°';
    const sel = state.sel?.type === 'joint' && state.sel.id === j.name;
    html += `<div class="joint ${sel ? 'sel' : ''}"><div class="jh" data-act="sel-joint" data-id="${esc(j.name)}"><b>${esc(j.name)}</b> <small>${esc(JOINT_TYPES[j.type] || j.type)} · ${esc(j.parent)} → ${esc(j.child)}</small></div>`;
    if (j.type !== 'fixed') {
      const lo = j.type === 'continuous' ? -360 : j.lower_v;
      const hi = j.type === 'continuous' ? 360 : j.upper_v;
      html += `<div class="slider"><input type="range" min="${lo}" max="${hi}" step="${j.type === 'prismatic' ? 0.5 : 1}" value="${j.value}" data-joint="${esc(j.name)}" data-live="1">
        <input class="jval" type="number" value="${j.value}" min="${lo}" max="${hi}" data-joint="${esc(j.name)}"><span class="unit">${unit}</span></div>`;
    }
    html += '</div>';
  }
  html += '</div>';
  html += `<div class="card"><h4>Звенья</h4><table class="params">`;
  for (const l of a.links) {
    const sel = state.sel?.type === 'link' && state.sel.id === l.name;
    html += `<tr class="${sel ? 'sel' : ''}"><td class="pn" data-act="sel-link" data-id="${esc(l.name)}" style="cursor:pointer">🦴 ${esc(l.name)}</td><td class="muted">${esc(l.part_name)}</td><td class="pv">${fmt(l.mass_g, 1)} г</td>
      <td><button class="icon sm" data-act="asm-del" data-name="${esc(l.name)}" title="Удалить звено и его шарниры">🗑</button></td></tr>`;
  }
  html += '</table></div>';
  return html;
}

// ---- вкладка «Каталог» ------------------------------------------------------------------------------
export function tabCatalog(state) {
  const cat = state.catalog;
  if (!cat) return '<div class="card"><p class="muted">Загрузка каталога…</p></div>';
  const q = (state.catQuery || '').toLowerCase();
  const sel = cat.find((i) => i.id === state.catSel);
  let html = `<div class="card"><h4>📚 Каталог компонентов</h4>
    <p class="muted">Готовые параметрические модели: вставляются как деталь и сразу становятся звеном с правильной массой. Размеры типовые — сверяйте с вашим экземпляром.</p>
    <input id="cat-q" placeholder="Поиск: серво, NEMA, подшипник, винт…" value="${esc(state.catQuery || '')}" data-act="cat-search"></div>`;
  const cats = {};
  for (const i of cat) {
    if (q && !(i.title.toLowerCase().includes(q) || i.id.includes(q) || i.category.toLowerCase().includes(q))) continue;
    (cats[i.category] ||= []).push(i);
  }
  for (const [name, items] of Object.entries(cats)) {
    html += `<div class="card"><h4>${esc(name)}</h4>${items.map((i) => `<button class="catitem ${state.catSel === i.id ? 'on' : ''}" data-act="cat-select" data-id="${i.id}"><b>${esc(i.title)}</b><small>${esc(i.description)}</small></button>`).join('')}</div>`;
  }
  if (sel) {
    const v = state.catVals;
    html += `<div class="card insert"><h4>Вставить: ${esc(sel.title)}</h4>${sel.note ? `<p class="warnp">⚠ ${esc(sel.note)}</p>` : ''}
      <label>Имя детали<input data-cf="name" value="${esc(v.name)}"></label>
      ${sel.options.map((o) => o.choices ? `<label>${esc(o.label)}<select data-cf="opt_${o.key}">${o.choices.map((c) => `<option ${String(v['opt_' + o.key]) === String(c) ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label>`
        : `<label>${esc(o.label)}${o.unit ? `, ${o.unit}` : ''}<input data-cf="opt_${o.key}" value="${esc(v['opt_' + o.key])}"></label>`).join('')}
      <div class="three"><label>X, мм<input data-cf="x" value="${esc(v.x)}"></label><label>Y, мм<input data-cf="y" value="${esc(v.y)}"></label><label>Z, мм<input data-cf="z" value="${esc(v.z)}"></label></div>
      <label>Направление высоты<select data-cf="ori"><option value="z" ${v.ori === 'z' ? 'selected' : ''}>Вверх (ось Z)</option><option value="x" ${v.ori === 'x' ? 'selected' : ''}>Вдоль оси X</option><option value="y" ${v.ori === 'y' ? 'selected' : ''}>Вдоль оси Y (в −Y)</option></select></label>
      <label class="row"><input type="checkbox" data-cf="link" ${v.link ? 'checked' : ''}> Сразу сделать звеном робота</label>
      <button class="btn primary" data-act="cat-insert">Вставить в проект</button></div>`;
  }
  return html;
}

export function catalogDefaults(item, nextName) {
  const v = { name: nextName(item.id.replace(/[^a-z0-9]/gi, '_')), x: '0', y: '0', z: '0', ori: 'z', link: true };
  for (const o of item.options) v['opt_' + o.key] = o.default;
  return v;
}

export function catalogParams(item, v) {
  const options = {};
  for (const o of item.options) options[o.key] = o.choices ? v['opt_' + o.key] : parseFloat(String(v['opt_' + o.key]).replace(',', '.'));
  return {
    item: item.id, name: toIdent(v.name), at: [v.x, v.y, v.z].map((n) => parseFloat(String(n).replace(',', '.')) || 0),
    orientation: v.ori, options, link: !!v.link,
  };
}

export { normExpr };
