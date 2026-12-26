# Happ Proxy для Home Assistant

Управление локальным прокси Happ (iMP_VPN) на VM Proxmox из Home Assistant.

## Что внутри

- **Интеграция** (`happ_proxy`) — панель в сайдбаре, сенсоры, бинарные сенсоры, сервисы.
- **Скрипт установки монитора на VM** (`scripts/install-monitor.sh`).

## Установка

### 1. Установите монитор на VM Proxmox

Зайдите на VM по SSH и выполните (замените `***.***.**.***` на IP вашего Home Assistant):

```bash
curl -fsSL https://raw.githubusercontent.com/EvgeniyShatalov/happ-proxy-ha/main/scripts/install-monitor.sh | sudo bash -s -- --allowed-clients "***.***.**.***,127.0.0.1,::1"
```

Или с доступом из всей локальной подсети:

```bash
curl -fsSL https://raw.githubusercontent.com/EvgeniyShatalov/happ-proxy-ha/main/scripts/install-monitor.sh | sudo bash -s -- --allowed-clients "***.***.**.0/24,127.0.0.1,::1"
```

Скрипт установит `/opt/proxy-monitor/monitor.py`, создаст systemd-сервис `proxy-monitor`, сгенерирует токен и запустит монитор на порту `18080`. В конце выведет `Token` — сохраните его.

### 2. Установите интеграцию через HACS

1. HACS → **Интеграции** → три точки → **Custom repositories**.
2. Вставьте URL: `https://github.com/EvgeniyShatalov/happ-proxy-ha`.
3. Category: **Integration** → **Add**.
4. Найдите в HACS «Happ Proxy» → **Download**.
5. Перезапустите Home Assistant.

### 3. Добавьте интеграцию

1. **Настройки → Устройства и службы → Добавить интеграцию** → **Happ Proxy**.
2. Введите URL монитора: `http://<IP_VM>:18080`.
3. Нажмите **Отправить**. Интеграция проверит `/health` и создаст запись.
4. В меню слева появится пункт **Happ Proxy**.

### 4. Настройки доступа (опционально)

**Настройки → Устройства и службы → Happ Proxy → Настроить**:

- `panel_admin_only` — панель только администраторам (по умолчанию да).
- `api_admin_only` — API только администраторам (по умолчанию да).
- `allowed_ips` — список разрешённых IP/CIDR (пусто = без ограничения).
- `allowed_users` — список пользователей HA, которым разрешён доступ (пусто = по ролям).

### 5. Сенсоры

Интеграция создаёт автоматически:

- `sensor.happ_proxy_vpn_latency` — задержка через VPN (мс).
- `sensor.happ_proxy_direct_latency` — задержка напрямую (мс).
- `sensor.happ_proxy_exit_ip` — Exit IP через VPN.
- `sensor.happ_proxy_direct_ip` — прямой IP VM.
- `sensor.happ_proxy_active_connections` — активные соединения.
- `sensor.happ_proxy_servers_count` — количество допустимых серверов.
- `sensor.happ_proxy_excluded_servers_count` — количество исключённых серверов.
- `sensor.happ_proxy_active_server_index` — индекс активного сервера.
- `sensor.happ_proxy_active_server_address` — адрес активного сервера.
- `sensor.happ_proxy_active_server_tag` — тег активного сервера.
- `sensor.happ_proxy_active_server_protocol` — протокол активного сервера.
- `sensor.happ_proxy_cpu_usage` — CPU VM (%).
- `sensor.happ_proxy_ram_usage` — RAM VM (%).
- `sensor.happ_proxy_disk_usage` — диск VM (%).
- `sensor.happ_proxy_load_1m` — load average 1m.
- `sensor.happ_proxy_net_rx_rate` — входящий сетевой трафик (B/s).
- `sensor.happ_proxy_net_tx_rate` — исходящий сетевой трафик (B/s).
- `sensor.happ_proxy_uptime` — uptime VM (s).
- `sensor.happ_proxy_last_errors_count` — количество WARN/ERROR за 10 мин (с атрибутами `happ_errors`, `telemt_errors`).
- `binary_sensor.happ_proxy_vpn_active` — VPN активен.
- `binary_sensor.happ_proxy_happ_service` — сервис `happ-proxy` активен.

> Если в реестре HA сущности получили префикс (например, `servernaia_happ_proxy_*`), используйте фактические `entity_id` — их можно переименовать в *Настройки → Устройства и службы → Сущности*.

### 6. Сервисы интеграции

- `happ_proxy.restart_service` — перезапуск `happ-proxy`, `happ-lan-socks`, `happ-lan-http`, `mtproxyl-telemt` или `all` (поле `service`).
- `happ_proxy.update_subscription` — обновить подписку (поле `name`, по умолчанию `imp`).
- `happ_proxy.switch_server` — переключить сервер по индексу (поле `index`).
- `happ_proxy.switch_best` — пропинговать допустимые серверы и переключиться на лучший (поле `force_ping`).
- `happ_proxy.next_valid` — перейти на следующий допустимый сервер.
- `happ_proxy.refresh` — принудительно обновить данные координатора.

Примеры:

```yaml
action: happ_proxy.restart_service
data:
  service: happ-proxy
```

```yaml
action: happ_proxy.switch_best
data:
  force_ping: true
```

### 7. Панель «Happ Proxy»

В сайдбаре Home Assistant появляется пункт **Happ Proxy** (только администраторам, если `panel_admin_only: true`). В панели:

- поиск и фильтры по протоколу и локации;
- колонка Ping (TCP-задержка до сервера);
- выбор сервера, перезапуск Happ, обновление подписки;
- кнопка «Проверить пинг»;
- баннер и кнопка «Выбрать первый допустимый», если активный сервер исключён/недопустим.

Исключённые серверы (тег `Осталось`) скрыты из списка и не могут быть выбраны через API.

## Удаление

1. HACS → Интеграции → Happ Proxy → **Remove**.
2. На VM:

```bash
sudo systemctl disable --now proxy-monitor
sudo rm -f /etc/systemd/system/proxy-monitor.service
sudo rm -rf /opt/proxy-monitor /etc/proxy-monitor.env
sudo systemctl daemon-reload
```
