// Русские подписи, перевод имён и выражений, мелкие утилиты.

export const ERR_TITLES = {
  E_INVALID_PARAM: 'Неверное значение',
  E_UNKNOWN_ID: 'Элемент не найден',
  E_REF_UNRESOLVED: 'Грань не найдена',
  E_REF_AMBIGUOUS: 'Подходит несколько граней',
  E_SKETCH_OVER: 'В эскизе лишние размеры',
  E_SKETCH_FAILED: 'Эскиз не решается',
  E_RECOMPUTE_FAILED: 'Не удалось перестроить модель',
  E_PARAM_CYCLE: 'Параметры ссылаются друг на друга по кругу',
  E_LOCKED: 'Элемент заблокирован владельцем',
  E_STOPPED: 'ИИ остановлен владельцем',
  E_STALE: 'Модель уже изменилась',
  E_MECH_UNSOLVABLE: 'Механизм не решается',
  E_LIMIT_EXCEEDED: 'Превышен лимит',
  E_NOT_SUPPORTED: 'Пока не поддерживается',
};

export const ERR_HINTS = {
  E_INVALID_PARAM: 'Проверьте поля формы: имена — латиницей, размеры — числа или выражения (например 40 мм или w/2).',
  E_REF_AMBIGUOUS: 'Кликните по нужной грани в 3D — интерфейс подставит точную ссылку.',
  E_REF_UNRESOLVED: 'Выберите грань кликом в 3D-окне.',
  E_NOT_SUPPORTED: 'Эта функция запланирована на следующие фазы разработки.',
  E_LOCKED: 'Снимите блокировку во вкладке «Свойства», если хотите изменить этот элемент.',
};

export const FEATURE_TYPES = {
  sketch: 'Эскиз', extrude: 'Выдавливание', hole: 'Отверстие', revolve: 'Вращение', fillet: 'Скругление',
  chamfer: 'Фаска', shell: 'Оболочка', pattern: 'Массив', mirror: 'Зеркало', boolean: 'Булева операция', plane: 'Плоскость', import: 'Импорт STEP', pushpull: 'Push/Pull',
};
export const FEATURE_ICONS = {
  sketch: '✏️', extrude: '🧱', hole: '⭕', revolve: '🌀', fillet: '🔘', chamfer: '◣', shell: '🫙',
  pattern: '▦', mirror: '🪞', boolean: '➕', plane: '▱', import: '📥', pushpull: '↕️',
};
export const JOINT_TYPES = { revolute: 'Вращательный', continuous: 'Вращательный без пределов', prismatic: 'Поступательный', fixed: 'Жёсткий' };
export const MODES = { new: 'Новое тело', join: 'Добавить к телу', cut: 'Вырезать из тела' };
export const PLANES = {
  XY: 'Сверху (плоскость XY)',
  XZ: 'Спереди (плоскость XZ)',
  YZ: 'Сбоку (плоскость YZ)',
};
export const STATES = {
  ok: 'в порядке',
  error: 'ошибка',
  suspended: 'приостановлено',
  unbuilt: 'не построено',
  rolledback: 'после маркера таймлайна',
};
export const SKETCH_STATES = {
  'fully-constrained': 'полностью определён',
  'under-constrained': 'не полностью определён',
  'over-constrained': 'слишком много размеров',
  failed: 'не решился',
  unsolved: 'не решён',
};
export const COMMAND_TITLES = {
  'param.create': 'Создан параметр',
  'param.set': 'Изменён параметр',
  'param.delete': 'Удалён параметр',
  'sketch.create': 'Создан эскиз',
  'sketch.add': 'Добавлена фигура в эскиз',
  'sketch.dimension': 'Изменён размер эскиза',
  'sketch.delete_entity': 'Удалена фигура из эскиза',
  'feature.extrude': 'Выдавливание',
  'feature.hole': 'Отверстие',
  'feature.edit': 'Правка элемента',
  'feature.suppress': 'Подавление элемента',
  'feature.delete': 'Удалён элемент',
  'feature.name_ref': 'Имя для грани',
  'session.lock': 'Блокировка для ИИ',
  'session.unlock': 'Снятие блокировки',
  'session.undo_step': 'Отмена шага',
  'decision.answer': 'Ответ на вопрос ИИ',
  'project.new': 'Новый проект',
  'project.open': 'Открыт проект',
  'project.save': 'Сохранение',
  'part.create': 'Создана деталь',
  'part.rename': 'Деталь переименована',
  'part.delete': 'Деталь удалена',
  'feature.plane': 'Создана плоскость',
  'feature.revolve': 'Вращение',
  'feature.fillet': 'Скругление',
  'feature.chamfer': 'Фаска',
  'feature.shell': 'Оболочка',
  'feature.pattern': 'Массив',
  'feature.mirror': 'Зеркало',
  'feature.boolean': 'Булева операция',
  'asm.link.create': 'Создано звено',
  'asm.link.edit': 'Изменено звено',
  'asm.joint.create': 'Создан шарнир',
  'asm.joint.edit': 'Изменён шарнир',
  'asm.delete': 'Удалено звено/шарнир',
  'lib.insert': 'Вставлен компонент',
  'import.step': 'Импорт STEP',
  'feature.pushpull': 'Push/Pull грани',
  'timeline.marker': 'Маркер таймлайна',
  'timeline.cleanup': 'Очистка таймлайна',
};
export const MATERIALS = [
  ['PLA', 1.24],
  ['PETG', 1.27],
  ['ABS', 1.04],
  ['Нейлон (PA)', 1.14],
  ['Алюминий', 2.7],
  ['Сталь', 7.85],
];

const TRANSLIT = {
  а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ё: 'e', ж: 'zh', з: 'z', и: 'i', й: 'y', к: 'k',
  л: 'l', м: 'm', н: 'n', о: 'o', п: 'p', р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'h', ц: 'ts',
  ч: 'ch', ш: 'sh', щ: 'sch', ъ: '', ы: 'y', ь: '', э: 'e', ю: 'yu', я: 'ya',
};

/** Имена в ядре — только латиница/цифры/_. Русский ввод переводим автоматически. */
export function toIdent(text) {
  let out = '';
  for (const ch of String(text).trim()) {
    const low = ch.toLowerCase();
    if (low in TRANSLIT) {
      const t = TRANSLIT[low];
      out += ch !== low ? t.charAt(0).toUpperCase() + t.slice(1) : t;
    } else if (/[A-Za-z0-9_]/.test(ch)) out += ch;
    else if (/[\s\-.]/.test(ch)) out += '_';
  }
  out = out.replace(/_+/g, '_').replace(/^_+(?=[A-Za-z])/, '');
  if (out && /^[0-9]/.test(out)) out = 'n_' + out;
  return out;
}

/** Размеры: «40 мм», «2,5», «w/2» -> то, что понимает парсер выражений ядра. */
export function normExpr(text) {
  let s = String(text).trim();
  const unit = (ru, en) => {
    s = s.replace(new RegExp(`(?<![\\p{L}\\d_])${ru}(?![\\p{L}\\d_])`, 'gu'), en);
  };
  unit('мм', 'mm');
  unit('см', 'cm');
  unit('дюйм', 'in');
  unit('град', 'deg');
  unit('рад', 'rad');
  s = s.replace(/(\d),(\d)/g, '$1.$2');
  return s;
}

export const esc = (v) =>
  String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export function fmt(n, digits = 2) {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  const r = Math.round(n * 10 ** digits) / 10 ** digits;
  return String(r).replace('.', ',');
}

/** Перевод компактного описания грани из ядра ("planar z=5 area=1200 (f2:top)"). */
export function describeFaceRu(text) {
  let roles = [];
  const m = text.match(/\(([^()]*)\)\s*$/);
  let body = text;
  if (m && /f\d+:/.test(m[1])) {
    roles = m[1].split(',').map((s) => s.trim());
    body = text.slice(0, m.index).trim();
  }
  const area = (body.match(/area=([\d.]+)/) || [])[1];
  let kind = 'Грань';
  let extra = '';
  if (body.startsWith('planar')) {
    kind = 'Плоская грань';
    const pos = body.match(/planar ([xyz])=(-?[\d.]+)/);
    if (pos) extra = `${pos[1].toUpperCase()} = ${fmt(parseFloat(pos[2]))} мм`;
    else extra = 'наклонная';
  } else if (body.startsWith('cyl')) {
    kind = 'Цилиндрическая грань';
    const r = body.match(/r=([\d.]+)/);
    if (r) extra = `Ø${fmt(parseFloat(r[1]) * 2)} мм`;
  }
  const parts = [kind, extra, area ? `площадь ${fmt(parseFloat(area))} мм²` : ''].filter(Boolean);
  return { text: parts.join(' · '), roles };
}

export function download(name, text) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
