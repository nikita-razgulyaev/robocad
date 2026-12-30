// Встроенный терминал (как в VS Code): Ctrl+` показывает/скрывает панель, оболочка живёт, пока открыта программа.
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';

const LIGHT = { background: '#ffffff', foreground: '#1d2330', cursor: '#2f6df0', selectionBackground: '#cfe0ff', black: '#1d2330', red: '#c0392b', green: '#1e8a4c', yellow: '#a06a00', blue: '#2f6df0', magenta: '#8e44ad', cyan: '#127c8a', white: '#d5dae2' };
const DARK = { background: '#16181d', foreground: '#e6e9f0', cursor: '#5b8cff', selectionBackground: '#33415f', black: '#2c313b', red: '#ff6b6b', green: '#3ccf82', yellow: '#f0b43c', blue: '#5b8cff', magenta: '#c792ea', cyan: '#56d4e6', white: '#e6e9f0' };

export class TermPanel {
  constructor({ panel, host, titleEl, getToken, onVisibility }) {
    this.panel = panel;
    this.host = host;
    this.titleEl = titleEl;
    this.getToken = getToken;
    this.onVisibility = onVisibility;
    this.visible = false;
    this.ws = null;
    this.mode = 'pty';
    this.line = '';
    this.exited = false;
    this.term = new Terminal({
      fontFamily: '"Cascadia Mono", Consolas, "DejaVu Sans Mono", monospace',
      fontSize: 13, cursorBlink: true, scrollback: 5000, allowProposedApi: true,
      theme: document.documentElement.dataset.theme === 'dark' ? DARK : LIGHT,
    });
    this.fit = new FitAddon();
    this.term.loadAddon(this.fit);
    this.term.open(host);
    // Ctrl+` оставляем приложению, Ctrl+Shift+C копирует, Ctrl+C уходит в оболочку как прерывание
    this.term.attachCustomKeyEventHandler((e) => {
      if (e.type !== 'keydown') return true;
      if (e.ctrlKey && e.code === 'Backquote') return false;
      if (e.ctrlKey && e.shiftKey && e.code === 'KeyC') {
        navigator.clipboard?.writeText(this.term.getSelection());
        return false;
      }
      return true;
    });
    this.term.onData((d) => this._input(d));
    new ResizeObserver(() => this.refit()).observe(host);
  }

  setTheme(dark) { this.term.options.theme = dark ? DARK : LIGHT; }

  refit() {
    if (!this.visible) return;
    try {
      this.fit.fit();
      this._send({ r: [this.term.cols, this.term.rows] });
    } catch { /* панель ещё без размеров */ }
  }

  toggle(force) {
    const show = force ?? !this.visible;
    this.visible = show;
    this.panel.style.display = show ? 'flex' : 'none';
    if (show) {
      requestAnimationFrame(() => {
        this.refit();
        if (!this.ws || this.ws.readyState > 1) this.connect();
        this.term.focus();
      });
    }
    this.onVisibility?.(show);
  }

  connect() {
    this.exited = false;
    this.line = '';
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    this.fit.fit();
    const url = `${proto}//${location.host}/term?token=${encodeURIComponent(this.getToken())}&cols=${this.term.cols}&rows=${this.term.rows}`;
    const ws = new WebSocket(url);
    ws.binaryType = 'arraybuffer';
    this.ws = ws;
    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) { this.term.write(new Uint8Array(ev.data)); return; }
      const m = JSON.parse(ev.data);
      if (m.mode) {
        this.mode = m.mode;
        this.titleEl.textContent = `${m.shell.split(/[\\/]/).pop()} — ${m.cwd}`;
        if (m.mode === 'pipe') this.term.writeln('\x1b[33m[упрощённый режим: установите pywinpty для полноценного терминала]\x1b[0m');
      }
      if ('exit' in m) {
        this.exited = true;
        this.term.writeln(`\r\n\x1b[90m[процесс завершён${m.exit != null ? `, код ${m.exit}` : ''}. Enter — запустить заново]\x1b[0m`);
      }
    };
    ws.onclose = (ev) => {
      if (ev.code === 4401) this.term.writeln('\x1b[31mТерминал: неверный токен — запустите программу через start_robocad.bat\x1b[0m');
      else if (ev.code === 4403) this.term.writeln('\x1b[31mТерминал отключён (ROBOCAD_DISABLE_TERMINAL) или открыт не с локального адреса\x1b[0m');
      this.exited = true;
    };
  }

  restart() {
    try { this.ws?.close(); } catch { /* ignore */ }
    this.term.reset();
    this.connect();
    this.term.focus();
  }

  clear() { this.term.clear(); }

  _send(obj) {
    if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(obj));
  }

  _input(d) {
    if (this.exited) {
      if (d === '\r') this.restart();
      return;
    }
    if (this.mode !== 'pipe') { this._send({ i: d }); return; }
    // упрощённый режим: эхо и редактирование строки делаем сами
    for (const ch of d) {
      if (ch === '\r') { this.term.write('\r\n'); this._send({ i: `${this.line}\r\n` }); this.line = ''; }
      else if (ch === '\x7f') { if (this.line) { this.line = this.line.slice(0, -1); this.term.write('\b \b'); } }
      else if (ch === '\x03') { this.term.write('^C\r\n'); this.line = ''; }
      else if (ch >= ' ') { this.line += ch; this.term.write(ch); }
    }
  }
}
