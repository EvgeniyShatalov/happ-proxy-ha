# Happ Proxy для Home Assistant

Управление локальным прокси Happ (iMP_VPN) на VM Proxmox из Home Assistant.

## Что внутри

- **Интеграция** (`happ_proxy`) — панель в сайдбаре, сенсоры, бинарные сенсоры.
- **Скрипт установки монитора на VM** (`scripts/install-monitor.sh`).

## Установка

### 1. Установите монитор на VM Proxmox

Зайдите на VM по SSH и выполните (замените `YOUR_USER/YOUR_REPO` на ваш GitHub-путь, а `192.168.1.222` на IP вашего Home Assistant):

```bash
curl -fsSL https://raw.githubusercontent.com/YOUR_USER/YOUR_REPO/main/scripts/install-monitor.sh | sudo bash -s -- --allowed-clients "192.168.1.222,127.0.0.1,::1"