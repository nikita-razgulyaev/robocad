// Декларативные диалоги инструментов (эскиз, выдавливание, скругление, шарнир и т.д.).
// Каждый инструмент описан полями; общий код рисует форму, принимает клики по 3D и запускает команду.
import { toIdent, normExpr, esc, fmt, MATERIALS, MODES, PLANES } from './util.js';

const HOLE_PRESETS = [
  ['3.4', 'M3 — сквозное под винт, Ø3,4'],
  ['2.9', 'M3 — под резьбу/самонарез в пластике, Ø2,9'],
  ['2.2', 'M2 — сквозное, Ø2,2'],
  ['2.7', 'M2.5 — сквозное, Ø2,7'],
  ['4.5', 'M4 — сквозное, Ø4,5'],
  ['5.5', 'M5 — сквозное, Ø5,5'],
  ['22', 'Посадка подшипника 608, Ø22'],
  ['custom', 'Свой диаметр…'],
];
const AXES = [['1,0,0', 'X'], ['0,1,0', 'Y'], ['0,0,1', 'Z'], ['custom', 'Своя (из цилиндра / вручную)']];
const WORLD_AXES = [['X', 'X'], ['Y', 'Y'], ['Z', 'Z'], ['-X', '−X'], ['-Y', '−Y'], ['-Z', '−Z']];

const f = (k, label, def = '', extra = {}) => ({ k, label, type: 'expr', def, ...extra });

export const TOOLS = {
  sketch: {
    title: 'Эскиз', icon: '✏️', hint: 'Выберите плоскость или кликните по плоской грани детали — эскиз встанет на неё.',
    fields: [
      { k: 'name', label: 'Название', type: 'ident', def: (c) => c.nextName('sketch') },
      { k: 'plane', label: 'Плоскость', type: 'select', def: 'XY', opts: (c) => [...Object.entries(PLANES), ...c.planes().map((p) => [p, `Плоскость ${p}`]), ['__face', 'Грань детали (выбрать в 3D)']] },
      { k: 'face', label: 'Грань', type: 'face', show: (v) => v.plane === '__face', planarOnly: true },
      { k: 'part', label: 'В какую деталь', type: 'select', def: '', opts: (c) => [['', 'Последняя / по умолчанию'], ...c.parts().map((p) => [p.name, p.name])] },
    ],
    async run(c, v) {
      const plane = v.plane === '__face' ? v.face?.ref : v.plane;
      if (!plane) return c.fail('Выберите грань кликом в 3D-окне.');
      const name = c.ident(v.name, 'Эскиз');
      const params = { name, plane };
      if (v.part) params.part = v.part;
      const r = await c.run(`Эскиз «${name}» создан — добавьте фигуры`, 'sketch.create', params);
      if (r) c.open('shapes', { sketch: name });
      return !!r;
    },
  },
  shapes: {
    title: 'Фигуры эскиза', icon: '▭', hint: 'Добавьте фигуру в эскиз. Размеры — числа или выражения (w/2). Окно остаётся открытым, чтобы добавить ещё.', keepOpen: true,
    fields: [
      { k: 'sketch', label: 'Эскиз', type: 'select', def: (c) => c.lastSketch(), opts: (c) => c.sketches().map((s) => [s.name, s.name]) },
      { k: 'kind', label: 'Фигура', type: 'select', def: 'rect', opts: () => [['rect', 'Прямоугольник'], ['rrect', 'Прямоугольник со скруглёнными углами'], ['circle', 'Окружность'], ['slot', 'Паз (овальный)'], ['polygon', 'Многоугольник']] },
      f('x', 'X (угол/центр)', '0', { show: (v) => true }), f('y', 'Y (угол/центр)', '0'),
      f('w', 'Ширина', '40 mm', { show: (v) => v.kind === 'rect' || v.kind === 'rrect' }),
      f('h', 'Высота', '30 mm', { show: (v) => v.kind === 'rect' || v.kind === 'rrect' }),
      f('r', 'Радиус скругления', '4 mm', { show: (v) => v.kind === 'rrect' }),
      f('d', 'Диаметр', '10 mm', { show: (v) => v.kind === 'circle' || v.kind === 'polygon' }),
      f('n', 'Число сторон', '6', { show: (v) => v.kind === 'polygon' }),
      f('length', 'Полная длина паза', '20 mm', { show: (v) => v.kind === 'slot' }),
      f('width', 'Ширина паза', '6 mm', { show: (v) => v.kind === 'slot' }),
      f('angle', 'Поворот, °', '0', { show: (v) => v.kind === 'slot' || v.kind === 'polygon' }),
      { k: 'fix', label: 'Закрепить в точке', type: 'check', def: true, show: (v) => v.kind === 'rect' || v.kind === 'circle' },
    ],
    async run(c, v) {
      const n = normExpr;
      const m = {
        rect: { t: 'rect', origin: [n(v.x), n(v.y)], w: n(v.w), h: n(v.h), fix_origin: !!v.fix },
        rrect: { t: 'rrect', origin: [n(v.x), n(v.y)], w: n(v.w), h: n(v.h), r: n(v.r) },
        circle: { t: 'circle', c: [n(v.x), n(v.y)], d: n(v.d), fix_center: !!v.fix },
        slot: { t: 'slot', c: [n(v.x), n(v.y)], length: n(v.length), width: n(v.width), angle: n(v.angle) },
        polygon: { t: 'polygon', c: [n(v.x), n(v.y)], d: n(v.d), n: n(v.n), angle: n(v.angle) },
      }[v.kind];
      c.setLastSketch(v.sketch);
      const r = await c.run('Фигура добавлена', 'sketch.add', { sketch: v.sketch, entities: [m] });
      return !!r;
    },
  },
  extrude: {
    title: 'Выдавливание', icon: '🧱', hint: 'Превращает эскиз в объём. «Насквозь» и «До грани» не требуют числа; вырез можно сделать сразу в нескольких телах. Для эскиза на грани: «Вырезать» + «Внутрь» (или «Насквозь» с направлением «авто»).',
    fields: [
      { k: 'sketch', label: 'Эскиз', type: 'select', def: (c) => c.lastSketch(), opts: (c) => c.sketches().map((s) => [s.name, s.name]) },
      { k: 'mode', label: 'Операция', type: 'select', def: 'new', opts: () => Object.entries(MODES) },
      { k: 'extent', label: 'Граница', type: 'select', def: 'distance', opts: (c) => [['distance', 'Расстояние'], ['through_all', 'Насквозь (через всё)'], ['to_face', 'До грани']] },
      f('distance', 'Расстояние', '5 mm', { show: (v) => v.extent === 'distance' }),
      { k: 'to_face', label: 'Грань, до которой тянуть', type: 'face', planarOnly: true, show: (v) => v.extent === 'to_face' },
      { k: 'direction', label: 'Направление', type: 'select', def: 'auto', opts: () => [['auto', 'Авто (куда есть материал)'], ['forward', 'По нормали эскиза'], ['backward', 'Против нормали'], ['both', 'В обе стороны']], show: (v) => v.extent === 'through_all' },
      { k: 'flip', label: 'Внутрь (против нормали эскиза)', type: 'check', def: false, show: (v) => v.extent === 'distance' },
      { k: 'sym', label: 'В обе стороны', type: 'check', def: false, show: (v) => v.extent === 'distance' },
      f('pick', 'Какие контуры (необязательно): точки «x,y; x,y» в координатах эскиза', ''),
      { k: 'name', label: 'Название тела', type: 'ident', def: (c) => c.nextName('Body'), show: (v) => v.mode === 'new' },
      { k: 'targets', label: 'Тела (можно несколько)', type: 'multi', opts: (c) => c.bodies().map((b) => [b.name, b.name]), show: (v) => v.mode !== 'new' },
    ],
    async run(c, v) {
      const p = { profile: v.sketch, mode: v.mode, extent: v.extent };
      if (v.extent === 'distance') {
        let dist = normExpr(v.distance);
        if (v.flip) dist = `-(${dist})`;
        p.distance = dist; p.symmetric = !!v.sym;
      } else if (v.extent === 'through_all') p.direction = v.direction;
      else {
        if (!v.to_face?.ref) return c.fail('Выберите грань кликом в 3D-окне.');
        p.to_face = v.to_face.ref;
      }
      if (String(v.pick || '').trim()) {
        p.pick = String(v.pick).split(';').map((t) => t.split(',').map((x) => normExpr(x))).filter((a) => a.length === 2);
        if (!p.pick.length) return c.fail('Точки задаются как «x,y; x,y».');
      }
      if (v.mode === 'new') p.name = c.ident(v.name, 'Тело');
      else {
        if (!v.targets?.length) return c.fail('Отметьте хотя бы одно тело.');
        p.targets = v.targets;
      }
      return !!(await c.run('Выдавливание выполнено', 'feature.extrude', p));
    },
  },
  pushpull: {
    title: 'Push/Pull грани', icon: '↕️', hint: 'Без эскиза: кликните по плоской грани и введите расстояние. Плюс — тянуть наружу (наращивание), минус — вдавить (вырез). «Насквозь» режет через всё тело; можно включить ещё тела.',
    fields: [
      { k: 'face', label: 'Грань', type: 'face', planarOnly: true },
      { k: 'extent', label: 'Граница', type: 'select', def: 'distance', opts: () => [['distance', 'Расстояние'], ['through_all', 'Вырез насквозь']] },
      f('distance', 'Расстояние (+ наружу, − внутрь)', '1 mm', { show: (v) => v.extent === 'distance' }),
      { k: 'targets', label: 'Дополнительно резать тела (необязательно)', type: 'multi', opts: (c) => c.bodies().map((b) => [b.name, b.name]) },
    ],
    async run(c, v) {
      if (!v.face?.ref) return c.fail('Выберите грань кликом в 3D-окне.');
      const p = { face: v.face.ref, extent: v.extent };
      if (v.extent === 'distance') p.distance = normExpr(v.distance);
      const extra = (v.targets || []).filter((t) => t !== v.face.body);
      if (extra.length) p.targets = [v.face.body, ...extra];
      return !!(await c.run('Push/Pull выполнен', 'feature.pushpull', p));
    },
  },
  revolve: {
    title: 'Вращение', icon: '🌀', hint: 'Вращает профиль вокруг оси X или Y эскиза: валы, колёса, втулки. Профиль должен лежать по одну сторону оси.',
    fields: [
      { k: 'sketch', label: 'Эскиз', type: 'select', def: (c) => c.lastSketch(), opts: (c) => c.sketches().map((s) => [s.name, s.name]) },
      { k: 'axis', label: 'Ось вращения', type: 'select', def: 'X', opts: () => [['X', 'Ось X эскиза'], ['Y', 'Ось Y эскиза']] },
      f('angle', 'Угол, °', '360'),
      { k: 'mode', label: 'Операция', type: 'select', def: 'new', opts: () => Object.entries(MODES) },
      { k: 'name', label: 'Название тела', type: 'ident', def: (c) => c.nextName('Body'), show: (v) => v.mode === 'new' },
      { k: 'target', label: 'Тело', type: 'select', def: (c) => c.bodies().at(-1)?.name, opts: (c) => c.bodies().map((b) => [b.name, b.name]), show: (v) => v.mode !== 'new' },
    ],
    async run(c, v) {
      const p = { profile: v.sketch, axis: v.axis, angle: normExpr(v.angle), mode: v.mode };
      if (v.mode === 'new') p.name = c.ident(v.name, 'Тело'); else p.target = v.target;
      return !!(await c.run('Вращение выполнено', 'feature.revolve', p));
    },
  },
  hole: {
    title: 'Отверстие', icon: '⭕', hint: 'Кликните по плоской грани: точка клика станет центром отверстия. Красная окружность — предпросмотр.',
    fields: [
      { k: 'face', label: 'Грань', type: 'face', planarOnly: true, anchorUV: true },
      { k: 'u', label: 'Позиция X на грани', type: 'expr', def: '' },
      { k: 'v', label: 'Позиция Y на грани', type: 'expr', def: '' },
      { k: 'preset', label: 'Размер', type: 'select', def: '3.4', opts: () => HOLE_PRESETS },
      f('diameter', 'Диаметр', '3.4 mm', { show: (v) => v.preset === 'custom' }),
      { k: 'through', label: 'Насквозь', type: 'check', def: true },
      f('depth', 'Глубина', '3 mm', { show: (v) => !v.through }),
    ],
    async run(c, v) {
      if (!v.face?.ref) return c.fail('Выберите грань кликом в 3D-окне.');
      const d = v.preset === 'custom' ? normExpr(v.diameter) : `${v.preset} mm`;
      const p = { face: v.face.ref, at: [normExpr(v.u || '0'), normExpr(v.v || '0')], diameter: d, depth: v.through ? 'through' : normExpr(v.depth) };
      return !!(await c.run('Отверстие сделано', 'feature.hole', p));
    },
    markerDiameter: (v) => (v.preset === 'custom' ? parseFloat(String(v.diameter).replace(',', '.')) : parseFloat(v.preset)),
  },
  fillet: {
    title: 'Скругление', icon: '🔘', hint: 'Кликайте по рёбрам (повторный клик снимает выбор) или возьмите все рёбра грани.',
    fields: [
      { k: 'how', label: 'Что скруглить', type: 'select', def: 'pick', opts: () => [['pick', 'Выбранные рёбра'], ['face', 'Все рёбра грани'], ['vertical', 'Все вертикальные рёбра тела']] },
      { k: 'edges', label: 'Рёбра', type: 'edges', show: (v) => v.how === 'pick' },
      { k: 'face', label: 'Грань', type: 'face', show: (v) => v.how === 'face' },
      { k: 'body', label: 'Тело', type: 'select', def: (c) => c.bodies().at(-1)?.name, opts: (c) => c.bodies().map((b) => [b.name, b.name]), show: (v) => v.how === 'vertical' },
      f('radius', 'Радиус', '2 mm'),
    ],
    async run(c, v) { return c.edgeOp('feature.fillet', 'radius', v); },
  },
  chamfer: {
    title: 'Фаска', icon: '◣', hint: 'Срезает кромку. Выбор рёбер — как в скруглении.',
    fields: [
      { k: 'how', label: 'Что обработать', type: 'select', def: 'pick', opts: () => [['pick', 'Выбранные рёбра'], ['face', 'Все рёбра грани'], ['vertical', 'Все вертикальные рёбра тела']] },
      { k: 'edges', label: 'Рёбра', type: 'edges', show: (v) => v.how === 'pick' },
      { k: 'face', label: 'Грань', type: 'face', show: (v) => v.how === 'face' },
      { k: 'body', label: 'Тело', type: 'select', def: (c) => c.bodies().at(-1)?.name, opts: (c) => c.bodies().map((b) => [b.name, b.name]), show: (v) => v.how === 'vertical' },
      f('length', 'Размер фаски', '1 mm'),
    ],
    async run(c, v) { return c.edgeOp('feature.chamfer', 'length', v); },
  },
  shell: {
    title: 'Оболочка', icon: '🫙', hint: 'Делает деталь полой. Кликните по граням, которые должны остаться открытыми (например, верх корпуса).',
    fields: [
      { k: 'faces', label: 'Открытые грани', type: 'faces' },
      f('thickness', 'Толщина стенки', '1.6 mm'),
    ],
    async run(c, v) {
      if (!v.faces?.length) return c.fail('Выберите хотя бы одну грань.');
      return !!(await c.run('Оболочка создана', 'feature.shell', { faces: v.faces.map((x) => x.ref), thickness: normExpr(v.thickness) }));
    },
  },
  pattern: {
    title: 'Массив', icon: '▦', hint: 'Повторяет отверстие, вырез или наращивание (или целое тело) вдоль оси или по кругу.',
    fields: [
      { k: 'source', label: 'Что повторять', type: 'select', def: (c) => c.patternSources().at(-1)?.[0], opts: (c) => c.patternSources() },
      { k: 'kind', label: 'Вид', type: 'select', def: 'linear', opts: () => [['linear', 'Линейный'], ['circular', 'Круговой']] },
      f('count', 'Количество (с оригиналом)', '3'),
      f('spacing', 'Шаг', '15 mm', { show: (v) => v.kind === 'linear' }),
      { k: 'direction', label: 'Направление', type: 'select', def: 'X', opts: () => WORLD_AXES, show: (v) => v.kind === 'linear' },
      f('angle', 'Полный угол, °', '360', { show: (v) => v.kind === 'circular' }),
      { k: 'axis', label: 'Ось вращения', type: 'select', def: 'Z', opts: () => WORLD_AXES, show: (v) => v.kind === 'circular' },
      f('cx', 'Точка на оси: X', '0', { show: (v) => v.kind === 'circular' }),
      f('cy', 'Точка на оси: Y', '0', { show: (v) => v.kind === 'circular' }),
      f('cz', 'Точка на оси: Z', '0', { show: (v) => v.kind === 'circular' }),
    ],
    async run(c, v) {
      const p = { source: v.source, kind: v.kind, count: normExpr(v.count), spacing: normExpr(v.spacing), direction: v.direction, angle: normExpr(v.angle), axis: v.axis, center: [normExpr(v.cx), normExpr(v.cy), normExpr(v.cz)] };
      return !!(await c.run('Массив создан', 'feature.pattern', p));
    },
  },
  mirror: {
    title: 'Зеркало', icon: '🪞', hint: 'Отражает элемент или тело относительно плоскости XY, XZ или YZ (со смещением).',
    fields: [
      { k: 'source', label: 'Что отразить', type: 'select', def: (c) => c.patternSources().at(-1)?.[0], opts: (c) => c.patternSources() },
      { k: 'plane', label: 'Плоскость симметрии', type: 'select', def: 'YZ', opts: () => [['YZ', 'YZ (отражение по X)'], ['XZ', 'XZ (отражение по Y)'], ['XY', 'XY (отражение по Z)']] },
      f('offset', 'Смещение плоскости', '0 mm'),
    ],
    async run(c, v) { return !!(await c.run('Зеркальное отражение создано', 'feature.mirror', { source: v.source, plane: v.plane, offset: normExpr(v.offset) })); },
  },
  boolean: {
    title: 'Объединение тел', icon: '➕', hint: 'Булева операция между двумя телами. Инструментальное тело поглощается (если не оставить).',
    fields: [
      { k: 'target', label: 'Основное тело', type: 'select', def: (c) => c.bodies().at(-2)?.name || c.bodies()[0]?.name, opts: (c) => c.bodies().map((b) => [b.name, b.name]) },
      { k: 'tool', label: 'Инструментальное тело', type: 'select', def: (c) => c.bodies().at(-1)?.name, opts: (c) => c.bodies().map((b) => [b.name, b.name]) },
      { k: 'op', label: 'Операция', type: 'select', def: 'join', opts: () => [['join', 'Объединить'], ['cut', 'Вычесть'], ['common', 'Пересечение']] },
      { k: 'keep', label: 'Оставить инструментальное тело', type: 'check', def: false },
    ],
    async run(c, v) { return !!(await c.run('Булева операция выполнена', 'feature.boolean', { target: v.target, tool: v.tool, op: v.op, keep_tool: !!v.keep })); },
  },
  plane: {
    title: 'Плоскость', icon: '▱', hint: 'Рабочая плоскость со смещением от XY/XZ/YZ — на ней можно рисовать эскиз.',
    fields: [
      { k: 'name', label: 'Название', type: 'ident', def: (c) => c.nextName('plane') },
      { k: 'base', label: 'От плоскости', type: 'select', def: 'XY', opts: (c) => [...Object.entries(PLANES), ...c.planes().map((p) => [p, p])] },
      f('offset', 'Смещение', '10 mm'),
      { k: 'part', label: 'В какую деталь', type: 'select', def: '', opts: (c) => [['', 'Последняя / по умолчанию'], ...c.parts().map((p) => [p.name, p.name])] },
    ],
    async run(c, v) {
      const p = { name: c.ident(v.name, 'Плоскость'), base: v.base, offset: normExpr(v.offset) };
      if (v.part) p.part = v.part;
      return !!(await c.run('Плоскость создана', 'feature.plane', p));
    },
  },
  part: {
    title: 'Новая деталь', icon: '📦', hint: 'Пустая деталь — будущее звено робота. Следующие эскизы можно создавать в ней.',
    fields: [{ k: 'name', label: 'Название', type: 'ident', def: (c) => c.nextName('part') }],
    async run(c, v) { return !!(await c.run('Деталь создана', 'part.create', { name: c.ident(v.name, 'Деталь') })); },
  },
  link: {
    title: 'Звено робота', icon: '🦴', hint: 'Делает деталь звеном: масса считается по материалу (или вводится вручную для готовых узлов).',
    fields: [
      { k: 'part', label: 'Деталь', type: 'select', def: (c) => c.freeParts().at(-1)?.name, opts: (c) => c.freeParts().map((p) => [p.name, p.name]) },
      { k: 'name', label: 'Название звена', type: 'ident', def: (c) => c.freeParts().at(-1)?.name || 'link' },
      { k: 'material', label: 'Материал', type: 'select', def: '1.27', opts: () => [...MATERIALS.map(([n, d]) => [String(d), `${n} — ${d} г/см³`]), ['mass', 'Известная масса (готовый узел)']] },
      f('mass', 'Масса, г', '50', { show: (v) => v.material === 'mass' }),
    ],
    async run(c, v) {
      const p = { name: c.ident(v.name, 'Звено'), part: v.part };
      if (v.material === 'mass') p.mass_g = parseFloat(String(v.mass).replace(',', '.')); else p.density_g_cm3 = parseFloat(v.material);
      return !!(await c.run('Звено создано', 'asm.link.create', p));
    },
  },
  joint: {
    title: 'Шарнир', icon: '🔩', hint: 'Кликните по цилиндрической грани отверстия под ось (или по любой грани): шарнир встанет на её ось. Затем выберите родителя и ребёнка.',
    fields: [
      { k: 'name', label: 'Название', type: 'ident', def: (c) => c.nextName('joint') },
      { k: 'type', label: 'Тип', type: 'select', def: 'revolute', opts: () => [['revolute', 'Вращательный с пределами'], ['continuous', 'Вращательный без пределов (колесо)'], ['prismatic', 'Поступательный (ползун)'], ['fixed', 'Жёсткое соединение']] },
      { k: 'parent', label: 'Родительское звено', type: 'select', def: 'world', opts: (c) => [['world', 'Мир (неподвижная база)'], ...c.links().map((l) => [l.name, l.name])] },
      { k: 'child', label: 'Дочернее звено', type: 'select', def: (c) => c.links().at(-1)?.name, opts: (c) => c.links().map((l) => [l.name, l.name]) },
      { k: 'anchor', label: 'Положение и ось', type: 'anchor' },
      f('ox', 'Точка X, мм', '0'), f('oy', 'Точка Y, мм', '0'), f('oz', 'Точка Z, мм', '0'),
      { k: 'axisSel', label: 'Ось', type: 'select', def: '0,0,1', opts: () => AXES },
      f('ax', 'Ось X', '0', { show: (v) => v.axisSel === 'custom' }), f('ay', 'Ось Y', '0', { show: (v) => v.axisSel === 'custom' }), f('az', 'Ось Z', '1', { show: (v) => v.axisSel === 'custom' }),
      f('lower', 'Минимум (° или мм)', '-90', { show: (v) => v.type === 'revolute' || v.type === 'prismatic' }),
      f('upper', 'Максимум (° или мм)', '90', { show: (v) => v.type === 'revolute' || v.type === 'prismatic' }),
    ],
    async run(c, v) {
      if (!v.child) return c.fail('Сначала сделайте деталь звеном (кнопка «Звено»).');
      const axis = v.axisSel === 'custom' ? [v.ax, v.ay, v.az] : v.axisSel.split(',');
      const p = {
        name: c.ident(v.name, 'Шарнир'), type: v.type, parent: v.parent === 'world' ? null : v.parent, child: v.child,
        origin: [normExpr(v.ox), normExpr(v.oy), normExpr(v.oz)], axis: axis.map(normExpr),
        lower: normExpr(v.lower), upper: normExpr(v.upper),
      };
      return !!(await c.run('Шарнир создан — двигайте его ползунком во вкладке «Робот»', 'asm.joint.create', p));
    },
  },
  urdf: {
    title: 'Экспорт URDF', icon: '📤', hint: 'Файл URDF и STL-меши (метры, кг) для ROS, Gazebo, PyBullet, MuJoCo. Папка по умолчанию — «urdf» внутри проекта.',
    fields: [
      { k: 'name', label: 'Имя робота', type: 'ident', def: (c) => c.state.tree?.name || 'robot' },
      { k: 'path', label: 'Папка (пусто = внутри проекта)', type: 'path', def: '' },
    ],
    async run(c, v) {
      const p = {};
      if (v.name) p.robot_name = v.name;
      if (v.path?.trim()) p.path = v.path.trim();
      const r = await c.run('', 'export.urdf', p);
      if (r) { c.state.toolResult = r.text; c.toast('ok', 'URDF экспортирован'); c.renderRight(); }
      return false; // окно остаётся открытым, чтобы показать файлы
    },
  },
};

// ---- форма ------------------------------------------------------------------------
function dflt(def, c) { return typeof def === 'function' ? def(c) : def; }

export function openTool(c, id, preset = {}) {
  const tool = TOOLS[id];
  const vals = {};
  for (const fld of tool.fields) vals[fld.k] = dflt(fld.def, c) ?? (fld.type === 'faces' || fld.type === 'edges' || fld.type === 'multi' ? [] : '');
  for (const fld of tool.fields) if (fld.type === 'faces' || fld.type === 'edges') vals[fld.k] = [];
  Object.assign(vals, preset);
  c.state.tool = { id, vals, pick: null };
  c.state.toolResult = '';
  c.state.tab = 'tool';
  syncPickMode(c);
  c.renderAll();
}

export function closeTool(c) {
  c.state.tool = null;
  c.vp.pickMode = 'face';
  c.vp.setSelected([]);
  c.vp.setHoleMarker(null);
  c.state.tab = 'tool';
  c.renderAll();
}

export function syncPickMode(c) {
  const t = c.state.tool;
  const fld = t && TOOLS[t.id].fields.find((x) => x.k === t.pick);
  c.vp.pickMode = fld && fld.type === 'edges' ? 'edge' : 'face';
}

function pickWidget(fld, v, t) {
  const val = v[fld.k];
  const active = t.pick === fld.k;
  const list = Array.isArray(val) ? val : val ? [val] : [];
  const chips = list.map((x, i) => `<span class="chip">${esc(x.label || x.ref || x)}<button data-act="pick-remove" data-k="${fld.k}" data-i="${i}" title="Убрать">✕</button></span>`).join('');
  const verb = fld.type === 'edges' ? 'рёбра' : fld.type === 'faces' ? 'грани' : fld.type === 'anchor' ? 'цилиндр / грань' : 'грань';
  return `<div class="pickbox ${active ? 'on' : ''}"><div class="chips">${chips || '<span class="muted">не выбрано</span>'}</div>
    <button class="btn sm ${active ? 'primary' : ''}" data-act="pick-start" data-k="${fld.k}">${active ? '🖱 Кликайте в 3D…' : `🖱 Выбрать ${verb}`}</button></div>`;
}

export function renderToolForm(c) {
  const t = c.state.tool;
  const tool = TOOLS[t.id];
  const v = t.vals;
  let html = `<div class="card"><h4>${tool.icon} ${esc(tool.title)}</h4><p class="muted">${esc(tool.hint)}</p>`;
  for (const fld of tool.fields) {
    if (fld.show && !fld.show(v)) continue;
    if (fld.type === 'select') {
      const o = fld.opts(c);
      html += `<label>${esc(fld.label)}<select data-tf="${fld.k}" data-rerender="1">${o.map(([val, lab]) => `<option value="${esc(val)}" ${String(v[fld.k]) === String(val) ? 'selected' : ''}>${esc(lab)}</option>`).join('')}</select></label>`;
    } else if (fld.type === 'check') {
      html += `<label class="row"><input type="checkbox" data-tf="${fld.k}" data-rerender="1" ${v[fld.k] ? 'checked' : ''}> ${esc(fld.label)}</label>`;
    } else if (fld.type === 'multi') {
      const sel = v[fld.k] || [];
      html += `<label>${esc(fld.label)}</label><div class="multi">${fld.opts(c).map(([val, lab]) => `<label class="row"><input type="checkbox" data-tm="${fld.k}" data-val="${esc(val)}" ${sel.includes(val) ? 'checked' : ''}> ${esc(lab)}</label>`).join('') || '<span class="muted">нет тел</span>'}</div>`;
    } else if (['face', 'faces', 'edges', 'anchor'].includes(fld.type)) {
      html += `<label>${esc(fld.label)}</label>${pickWidget(fld, v, t)}`;
    } else {
      html += `<label>${esc(fld.label)}<input data-tf="${fld.k}" value="${esc(v[fld.k] ?? '')}" ${fld.type === 'path' ? 'placeholder="C:\\\\robot\\\\urdf"' : ''}></label>`;
    }
  }
  html += `<div class="row gap"><button class="btn primary" data-act="tool-ok">${tool.keepOpen ? 'Добавить' : 'OK'}</button><button class="btn" data-act="tool-cancel">${tool.keepOpen ? 'Готово' : 'Отмена'}</button></div></div>`;
  if (c.state.toolResult) html += `<pre class="console">${esc(c.state.toolResult)}</pre>`;
  return html;
}

export function setField(c, k, value, rerender) {
  const t = c.state.tool;
  if (!t) return;
  t.vals[k] = value;
  if (rerender) c.renderRight();
  updateMarker(c);
}

export function updateMarker(c) {
  const t = c.state.tool;
  if (!t || t.id !== 'hole') { return; }
  const fi = t.vals.face;
  if (!fi || !fi.point) { c.vp.setHoleMarker(null); return; }
  c.vp.setHoleMarker(fi.point, fi.normal, TOOLS.hole.markerDiameter(t.vals));
}

/** Обработка клика по 3D, если у активного инструмента включён выбор. Возвращает true, если клик поглощён. */
export async function toolPick(c, hit, ev) {
  const t = c.state.tool;
  if (!t || !t.pick) return false;
  const tool = TOOLS[t.id];
  const fld = tool.fields.find((x) => x.k === t.pick);
  if (!hit) return true;
  if (fld.type === 'edges') {
    if (hit.type !== 'edge') { c.toast('info', 'Кликните точно по ребру (линии).'); return true; }
    const list = t.vals[fld.k];
    const i = list.findIndex((e) => e.body === hit.body && e.edge === hit.edge);
    if (i >= 0) list.splice(i, 1);
    else list.push({ body: hit.body, edge: hit.edge, mid: hit.mid, label: `${hit.body} · ребро ${hit.edge} (${fmt(hit.length, 1)} мм)` });
    c.vp.setSelected([], list);
    c.renderRight();
    return true;
  }
  if (hit.type !== 'face') return true;
  const info = await c.faceInfo(hit);
  if (fld.planarOnly && !info.planar) { c.toast('info', 'Нужна плоская грань.'); return true; }
  const entry = { ref: info.ref, body: hit.body, face: hit.face, label: info.descRu, point: hit.point, normal: hit.normal };
  if (fld.type === 'faces') {
    const list = t.vals[fld.k];
    const i = list.findIndex((e) => e.body === hit.body && e.face === hit.face);
    if (i >= 0) list.splice(i, 1); else list.push(entry);
    c.vp.setSelected(list);
  } else if (fld.type === 'anchor') {
    const cyl = info.kind === 'cylinder' && info.axis && info.centroid;
    const origin = cyl ? info.centroid : hit.point;
    const axis = cyl ? info.axis : hit.normal;
    t.vals.ox = fmt(origin[0], 3).replace(',', '.'); t.vals.oy = fmt(origin[1], 3).replace(',', '.'); t.vals.oz = fmt(origin[2], 3).replace(',', '.');
    const r = (n) => String(Math.round(n * 1e6) / 1e6 || 0);
    t.vals.ax = r(axis[0]); t.vals.ay = r(axis[1]); t.vals.az = r(axis[2]); t.vals.axisSel = 'custom';
    t.vals.anchor = [{ label: cyl ? `ось цилиндра Ø${fmt(info.radius * 2, 2)} мм` : 'точка на грани' }];
    c.vp.setSelected([entry]);
    t.pick = null;
  } else {
    t.vals[fld.k] = entry;
    if (fld.anchorUV) {
      const uv = c.faceUV(hit);
      t.vals.u = fmt(uv.u, 3).replace(',', '.'); t.vals.v = fmt(uv.v, 3).replace(',', '.');
    }
    c.vp.setSelected([entry]);
    if (!fld.anchorUV) t.pick = null;
  }
  syncPickMode(c);
  c.renderRight();
  updateMarker(c);
  return true;
}

export const toolActions = {
  'tool-open': (c, el) => openTool(c, el.dataset.tool, el.dataset.preset ? JSON.parse(el.dataset.preset) : {}),
  'tool-cancel': (c) => closeTool(c),
  'tool-ok': async (c) => {
    const t = c.state.tool;
    if (!t) return;
    const tool = TOOLS[t.id];
    const ok = await tool.run(c, t.vals);
    if (ok && !tool.keepOpen && c.state.tool && c.state.tool.id === t.id) closeTool(c);
  },
  'pick-start': (c, el) => {
    const t = c.state.tool;
    t.pick = t.pick === el.dataset.k ? null : el.dataset.k;
    syncPickMode(c);
    c.renderRight();
  },
  'pick-remove': (c, el) => {
    const t = c.state.tool;
    const val = t.vals[el.dataset.k];
    if (Array.isArray(val)) val.splice(+el.dataset.i, 1); else t.vals[el.dataset.k] = '';
    c.vp.setSelected(Array.isArray(val) && val[0]?.face !== undefined ? val : [], Array.isArray(val) && val[0]?.edge !== undefined ? val : []);
    c.renderRight();
  },
};
