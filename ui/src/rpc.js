// WebSocket JSON-RPC клиент для ядра RoboCAD (robocad/server/app.py).
// Бинарный кадр сетки приходит ПЕРЕД текстовым ответом scene.mesh.

export class RpcError extends Error {
  constructor(err) {
    super(err.message || 'Ошибка');
    this.rpcCode = err.code;
    this.data = err.data || {};
    this.code = (err.data && err.data.code) || null; // E_*
    this.header = err._hdr || null;
  }
}

export class Rpc {
  constructor({ onNotify, onStatus, onHeader }) {
    this.onNotify = onNotify;
    this.onStatus = onStatus;
    this.onHeader = onHeader;
    this.id = 0;
    this.pending = new Map();
    this.frame = null;
    this.ws = null;
    this.closedByUs = false;
    const q = new URLSearchParams(location.search).get('token');
    if (q) sessionStorage.setItem('rc_token', q);
    this.token = q || sessionStorage.getItem('rc_token') || '';
  }

  get wsUrl() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${proto}//${location.host}/rpc?token=${encodeURIComponent(this.token)}`;
  }

  connect() {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(this.wsUrl);
      ws.binaryType = 'arraybuffer';
      let opened = false;
      ws.onopen = () => {
        opened = true;
        this.ws = ws;
        this.onStatus('online');
        resolve();
      };
      ws.onmessage = (ev) => this._message(ev);
      ws.onclose = (ev) => {
        for (const p of this.pending.values()) p.reject(new Error('Соединение с ядром потеряно'));
        this.pending.clear();
        this.onStatus(ev.code === 4401 ? 'badtoken' : 'offline');
        if (!opened) reject(new Error(ev.code === 4401 ? 'Неверный токен' : 'Не удалось подключиться'));
        if (ev.code !== 4401) setTimeout(() => this.connect().then(() => this.onStatus('reconnected')).catch(() => {}), 2000);
      };
      ws.onerror = () => {};
    });
  }

  _message(ev) {
    if (ev.data instanceof ArrayBuffer) {
      this.frame = ev.data;
      return;
    }
    const msg = JSON.parse(ev.data);
    if (msg.method) {
      if (msg.params && msg.params.header) this.onHeader(msg.params.header);
      this.onNotify(msg.method, msg.params || {});
      return;
    }
    const pending = this.pending.get(msg.id);
    if (!pending) return;
    this.pending.delete(msg.id);
    if (msg.error) {
      if (msg.error._hdr) this.onHeader(msg.error._hdr);
      pending.reject(new RpcError(msg.error));
      return;
    }
    const result = msg.result || {};
    if (result._hdr) this.onHeader(result._hdr);
    const frame = this.frame;
    this.frame = null;
    pending.resolve({ text: result.text || '', data: result.data, frame });
  }

  /** call('feature.extrude', {...}) -> {text, data, frame}; бросает RpcError. */
  call(method, params = {}) {
    return new Promise((resolve, reject) => {
      if (!this.ws || this.ws.readyState !== 1) {
        reject(new Error('Нет соединения с ядром RoboCAD'));
        return;
      }
      const id = ++this.id;
      this.pending.set(id, { resolve, reject, method });
      this.ws.send(JSON.stringify({ jsonrpc: '2.0', id, method, params: { ...params, _meta: { actor: 'human' } } }));
    });
  }
}
