DOMAIN = "happ_proxy"

CONF_VM_URL = "vm_url"
CONF_PANEL_ADMIN_ONLY = "panel_admin_only"
CONF_API_ADMIN_ONLY = "api_admin_only"
CONF_ALLOWED_IPS = "allowed_ips"
CONF_ALLOWED_USERS = "allowed_users"

DEFAULT_VM_URL = "http://192.168.1.10:18080"
DEFAULT_PANEL_ADMIN_ONLY = True
DEFAULT_API_ADMIN_ONLY = True

PANEL_URL_PATH = "happ-proxy"
STATIC_URL_PATH = "/happ_proxy_static"

API_MAP = {
    "servers": "/servers",
    "status": "/status",
    "logs": "/logs",
    "ping": "/ping",
    "switch": "/ui/api/switch",
    "restart": "/ui/api/restart",
    "restart-service": "/ui/api/restart-service",
    "next-valid": "/ui/api/next-valid",
    "update-sub": "/ui/api/update-sub",
}