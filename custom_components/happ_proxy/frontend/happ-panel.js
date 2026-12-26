class HappProxyPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this.servers = [];
    this.activeIndex = null;
    this.busy = false;
    this.loaded = false;
    this.pings = {};
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first && !this.loaded) this._init();
  }

  async _fetch(url, opts = {}) {
    if (this._hass.fetchWithAuth) return this._hass.fetchWithAuth(url, opts);
    const token = this._hass.auth?.data?.access_token || '';
    return fetch(url, {
      ...opts,
      headers: { ...(opts.headers || {}), Authorization: 'Bearer ' + token },
    });
  }

  _init() {
    this.loaded = true;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block; padding:16px; font-family: system-ui, sans-serif; background: var(--primary-background-color); color: var(--primary-text-color); }
        .top { position: sticky; top: 0; background: var(--primary-background-color); z-index: 5; padding-bottom: 8px; }
        .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
        input, select, button { font-size:14px; padding:8px 10px; border-radius:8px; border:1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
        input { flex: 1 1 220px; min-width: 180px; }
        button { cursor: pointer; }
        button.primary { background:#1f6feb; border-color:#1f6feb; color:#fff; }
        button:disabled { opacity:.5; cursor:not-allowed; }
        .badge { display:inline-block; padding:2px 7px; border-radius:999px; font-size:12px; background:#223042; color:#e6edf3; }
        .proto-vless { background:#1e3a5f; }
        .proto-hysteria2 { background:#4a235a; }
        .country { display:inline-block; padding:2px 6px; border-radius:6px; background: var(--secondary-background-color); font-size:12px; margin-right:6px; min-width:26px; text-align:center; }
        .meta { color: var(--secondary-text-color); font-size:13px; }
        table { width:100%; border-collapse:collapse; margin-top:8px; }
        th, td { padding:7px 6px; border-bottom:1px solid var(--divider-color); text-align:left; vertical-align:middle; font-size:14px; }
        th { color: var(--secondary-text-color); font-weight:600; position: sticky; top: 128px; background: var(--primary-background-color); z-index:2; }
        tr:hover { background: var(--secondary-background-color); }
        tr.active { background: rgba(63,185,80,0.12); box-shadow: inset 3px 0 0 #3fb950; }
        tr.active td { font-weight:600; }
        .addr { word-break: break-all; }
        .tag { color: var(--secondary-text-color); font-size:12px; }
        .status { font-size:13px; color: var(--secondary-text-color); margin:8px 0; min-height:20px; }
        .status.ok { color:#3fb950; }
        .status.err { color:#f85149; }
        .ping-good { color:#3fb950; }
        .ping-mid  { color:#d29922; }
        .ping-bad  { color:#f85149; }
        .banner { display:none; margin:8px 0; padding:8px 10px; border-radius:8px; background: rgba(248,81,73,0.15); border:1px solid rgba(248,81,73,0.4); }
        .banner button { margin-left:8px; }
        @media (max-width:640px) {
          th:nth-child(4), td:nth-child(4),
          th:nth-child(5), td:nth-child(5) { display:none; }
          th { top: 160px; }
        }
      </style>
      <div class="top">
        <div class="row">
          <strong>Серверы Happ</strong>
          <span id="summary" class="meta"></span>
        </div>
        <div class="row" style="margin-top:8px">
          <input id="q" type="search" placeholder="Поиск: номер, адрес, протокол...">
          <select id="proto">
            <option value="">Все протоколы</option>
            <option value="vless">VLESS</option>
            <option value="hysteria2">Hysteria2</option>
          </select>
          <select id="country"><option value="">Все локации</option></select>
          <button class="primary" id="btn-refresh">Обновить</button>
        </div>
        <div class="row" style="margin-top:8px">
          <button id="btn-ping">Проверить пинг</button>
          <button id="btn-restart">Перезапустить Happ</button>
          <button id="btn-sub">Обновить подписку</button>
          <span id="status" class="status"></span>
        </div>
        <div id="invalid-banner" class="banner">
          Активный сервер исключён или недоступен.
          <button id="btn-fix-selector">Выбрать первый допустимый</button>
        </div>
      </div>
      <table>
        <thead><tr>
          <th style="width:64px">#</th>
          <th style="width:110px">Протокол</th>
          <th>Адрес</th>
          <th>Тег</th>
          <th style="width:90px">Ping</th>
          <th style="width:110px"></th>
        </tr></thead>
        <tbody id="tb"></tbody>
      </table>
    `;
    this.$ = (id) => this.shadowRoot.getElementById(id);
    this.$('q').addEventListener('input', () => this._render());
    this.$('proto').addEventListener('change', () => this._render());
    this.$('country').addEventListener('change', () => this._render());
    this.$('btn-refresh').addEventListener('click', () => this._load(true));
    this.$('btn-ping').addEventListener('click', () => this._pingVisible());
    this.$('btn-restart').addEventListener('click', () => this._restart());
    this.$('btn-sub').addEventListener('click', () => this._updateSub());
    this.$('btn-fix-selector').addEventListener('click', () => this._fixSelector());
    this._load(true);
  }

  _status(text, kind = '') {
    const el = this.$('status');
    if (!el) return;
    el.textContent = text || '';
    el.className = 'status ' + kind;
  }

  _guessCountry(address) {
    if (!address) return '';
    const first = address.split('.')[0].toLowerCase();
    const map = {
      'nl':'NL','de':'DE','se':'SE','ru':'RU','lt':'LT','nor':'NO','good':'EU','view':'EU',
      'portal':'EU','go':'EU','wordy':'EU','game':'EU'
    };
    if (map[first]) return map[first];
    if (/^[a-z]{2}$/.test(first)) return first.toUpperCase();
    if (address.includes('ru-media') || address.includes('ru.')) return 'RU';
    return '??';
  }

  _fillCountries() {
    const sel = this.$('country');
    const cur = sel.value;
    const set = new Set(this.servers.map(s => this._guessCountry(s.address)));
    sel.innerHTML = '<option value="">Все локации</option>';
    [...set].sort().forEach(c => {
      const o = document.createElement('option');
      o.value = c;
      o.textContent = c;
      sel.appendChild(o);
    });
    if ([...set].includes(cur)) sel.value = cur;
  }

  _filtered() {
    const q = this.$('q').value.trim().toLowerCase();
    const proto = this.$('proto').value;
    const country = this.$('country').value;
    return this.servers.filter(s => {
      if (proto && s.protocol !== proto) return false;
      if (country && this._guessCountry(s.address) !== country) return false;
      if (!q) return true;
      return String(s.index).includes(q) ||
        s.address.toLowerCase().includes(q) ||
        s.protocol.toLowerCase().includes(q) ||
        (s.tag || '').toLowerCase().includes(q);
    });
  }

  _render() {
    const filtered = this._filtered();
    this.$('summary').textContent = `Показано: ${filtered.length} из ${this.servers.length}. Активный: #${this.activeIndex ?? '?'}`;
    const tb = this.$('tb');
    tb.innerHTML = '';
    const frag = document.createDocumentFragment();
    for (const s of filtered) {
      const tr = document.createElement('tr');
      const isActive = String(s.index) === String(this.activeIndex);
      if (isActive) tr.className = 'active';
      const countryCode = this._guessCountry(s.address);
      const tagText = (s.tag && !s.tag.includes('Выберите страну') && !s.tag.includes('автоматически')) ? s.tag : '';
      const tdIdx = document.createElement('td');
      tdIdx.textContent = s.index;
      const tdProto = document.createElement('td');
      const badge = document.createElement('span');
      badge.className = 'badge proto-' + s.protocol;
      badge.textContent = s.protocol;
      tdProto.appendChild(badge);
      const tdAddr = document.createElement('td');
      tdAddr.className = 'addr';
      const cSpan = document.createElement('span');
      cSpan.className = 'country';
      cSpan.textContent = countryCode;
      tdAddr.appendChild(cSpan);
      tdAddr.appendChild(document.createTextNode(s.address));
      const tdTag = document.createElement('td');
      tdTag.className = 'tag';
      tdTag.textContent = tagText;
      const tdPing = document.createElement('td');
      const ms = this.pings[s.index];
      tdPing.textContent = (ms === null || ms === undefined) ? '—' : (ms + ' мс');
      if (ms !== null && ms !== undefined) {
        tdPing.className = ms < 80 ? 'ping-good' : (ms < 200 ? 'ping-mid' : 'ping-bad');
      }
      const tdAct = document.createElement('td');
      const btn = document.createElement('button');
      btn.className = isActive ? '' : 'primary';
      btn.textContent = isActive ? 'Активен' : 'Выбрать';
      btn.disabled = isActive || this.busy;
      btn.onclick = () => this._switch(s.index);
      tdAct.appendChild(btn);
      tr.append(tdIdx, tdProto, tdAddr, tdTag, tdPing, tdAct);
      frag.appendChild(tr);
    }
    tb.appendChild(frag);
  }

  _showInvalidBanner(show) {
    const el = this.$('invalid-banner');
    if (el) el.style.display = show ? 'block' : 'none';
  }

  async _load(force = false) {
    try {
      const res = await this._fetch('/api/happ_proxy/servers' + (force ? '?force=1' : ''));
      const j = await res.json();
      this.servers = j.servers || [];
      this.activeIndex = j.current;
      this._fillCountries();
      this._render();
      const invalid = this.activeIndex === null || !this.servers.some(s => String(s.index) === String(this.activeIndex));
      this._showInvalidBanner(invalid);
      if (invalid) {
        this._status('Активный сервер исключён/недопустим. Нажмите «Выбрать первый допустимый».', 'err');
      } else if (force) {
        this._status('Список обновлён', 'ok');
      }
    } catch (e) {
      this._status('Ошибка загрузки: ' + e.message, 'err');
    }
  }

  async _fixSelector() {
    if (!this.servers.length) {
      this._status('Нет допустимых серверов', 'err');
      return;
    }
    await this._switch(this.servers[0].index);
  }

  async _switch(index) {
    if (this.busy) return;
    if (!this.servers.some(s => String(s.index) === String(index))) {
      this._status('Этот сервер исключён и не может быть выбран', 'err');
      return;
    }
    this.busy = true;
    this._render();
    this._status(`Переключаю на #${index}...`);
    try {
      const res = await this._fetch('/api/happ_proxy/switch?index=' + encodeURIComponent(index), { method: 'POST' });
      const j = await res.json();
      if (!j.ok) throw new Error(j.error || 'switch failed');
      this._status(`Готово: активен #${j.index} (${j.active_server?.address || 'ok'})`, 'ok');
      await this._load(false);
    } catch (e) {
      this._status('Ошибка переключения: ' + e.message, 'err');
    } finally {
      this.busy = false;
      this._render();
    }
  }

  async _pingVisible() {
    if (this.busy) return;
    const filtered = this._filtered();
    if (!filtered.length) {
      this._status('Нет серверов для пинга', 'err');
      return;
    }
    const indices = filtered.map(s => s.index).join(',');
    this.busy = true;
    this._render();
    this._status(`Пингую ${filtered.length} серверов...`);
    try {
      const res = await this._fetch('/api/happ_proxy/ping?indices=' + encodeURIComponent(indices));
      const j = await res.json();
      this.pings = Object.assign({}, this.pings, j.results || {});
      this._status(`Пинг завершён (${j.count} серверов)`, 'ok');
    } catch (e) {
      this._status('Ошибка пинга: ' + e.message, 'err');
    } finally {
      this.busy = false;
      this._render();
    }
  }

  async _restart() {
    if (this.busy) return;
    this.busy = true;
    this._render();
    this._status('Перезапуск Happ...');
    try {
      const res = await this._fetch('/api/happ_proxy/restart', { method: 'POST' });
      const j = await res.json();
      if (!j.ok) throw new Error(j.error || 'restart failed');
      this._status('Happ перезапущен', 'ok');
      await this._load(false);
    } catch (e) {
      this._status('Ошибка перезапуска: ' + e.message, 'err');
    } finally {
      this.busy = false;
      this._render();
    }
  }

  async _updateSub() {
    if (this.busy) return;
    this.busy = true;
    this._render();
    this._status('Обновление подписки...');
    try {
      const res = await this._fetch('/api/happ_proxy/update-sub', { method: 'POST' });
      const j = await res.json();
      if (!j.ok) throw new Error(j.error || 'update failed');
      this._status('Подписка обновлена', 'ok');
      await this._load(true);
    } catch (e) {
      this._status('Ошибка обновления: ' + e.message, 'err');
    } finally {
      this.busy = false;
      this._render();
    }
  }
}
customElements.define('happ-proxy-panel', HappProxyPanel);