import hashlib
import hmac
import html
import ipaddress
import json
import logging
import re
import time
import uuid
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.utils import timezone

from apps.core.models import Organization

logger = logging.getLogger(__name__)

RESERVED_HEADERS = {
    'content-type',
    'authorization',
    'x-otp-token',
    'x-otp-timestamp',
    'x-otp-signature',
}


def normalize_phone_e164(raw_phone: str) -> str:
    """Normalizes phone string to E.164 format (+7XXXXXXXXXX)."""
    if not raw_phone:
        return ""
    digits = re.sub(r'\D', '', str(raw_phone))
    if digits.startswith('8') and len(digits) == 11:
        return '+7' + digits[1:]
    if len(digits) == 10:
        return '+7' + digits
    if len(digits) == 11 and digits.startswith('7'):
        return '+' + digits
    if digits:
        return '+' + digits
    return ""


def validate_webhook_url(url: str) -> Optional[str]:
    """
    Validates webhook URL. Returns an error message string if invalid, or None if valid.
    Blocks localhost / private IP literals when DEBUG is False (basic SSRF guard).
    """
    if not url or not isinstance(url, str):
        return "URL принимающего API не указан."

    parsed = urlparse(url.strip())
    if parsed.scheme not in ('http', 'https'):
        return "URL должен начинаться с https:// или http://."
    if not parsed.netloc or not parsed.hostname:
        return "Некорректный URL принимающего API."

    hostname = parsed.hostname.lower()
    if not getattr(settings, 'DEBUG', False):
        if hostname in ('localhost', '127.0.0.1', '::1', '0.0.0.0') or hostname.endswith('.local'):
            return "Запрещено использовать локальный адрес (localhost) в production."
        try:
            ip_obj = ipaddress.ip_address(hostname)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                return "Запрещено использовать внутренние/приватные IP-адреса в production."
        except ValueError:
            pass

    return None


class CustomOtpWebhookService:
    """
    Dispatches OTP confirmation codes to an organization's external HTTP webhook API
    (e.g. a third-party mobile app push notification server).
    """

    def __init__(self, organization: Organization):
        self.org = organization
        self.url = (organization.custom_otp_webhook_url or "").strip()
        self.token = (organization.custom_otp_token or "").strip()
        self.channel_name = (organization.custom_otp_channel_name or "").strip() or "Мобильное приложение"
        raw_timeout = organization.custom_otp_timeout_seconds or 7
        self.timeout = max(2, min(9, int(raw_timeout)))
        self.extra_headers = organization.custom_otp_extra_headers if isinstance(organization.custom_otp_extra_headers, dict) else {}

    def is_configured(self, require_enabled: bool = True) -> bool:
        if require_enabled and not self.org.is_custom_otp_enabled:
            return False
        return bool(self.url and self.token)

    def build_payload(
        self,
        *,
        phone: str,
        code: str,
        card_number: str = "",
        customer_name: str = "Гость",
        terminal_id: str = "",
        terminal_name: str = "",
        amount: float = 0.0,
        order_id: str = "",
        session_id: str = "",
        expires_in_seconds: int = 180,
        is_test: bool = False,
    ) -> Dict[str, Any]:
        now = timezone.localtime(timezone.now())
        unix_ts = int(now.timestamp())

        return {
            "event": "bonus_payment_otp_test" if is_test else "bonus_payment_otp",
            "is_test": bool(is_test),
            "session_id": str(session_id or uuid.uuid4()),
            "code": str(code),
            "phone": normalize_phone_e164(phone) or str(phone),
            "card_number": str(card_number or ""),
            "customer_name": str(customer_name or "Гость"),
            "terminal_id": str(terminal_id or ""),
            "terminal_name": str(terminal_name or ""),
            "amount": float(amount or 0.0),
            "order_id": str(order_id or ""),
            "organization": {
                "id": self.org.id,
                "slug": self.org.slug,
                "name": self.org.name,
            },
            "timestamp": now.isoformat(),
            "unix_timestamp": unix_ts,
            "expires_in_seconds": int(expires_in_seconds),
        }

    def build_headers(self, raw_body: bytes, unix_ts: int) -> Dict[str, str]:
        sig_input = f"{unix_ts}.".encode('utf-8') + raw_body
        signature = hmac.new(
            self.token.encode('utf-8'),
            sig_input,
            hashlib.sha256,
        ).hexdigest()

        headers: Dict[str, str] = {}
        for k, v in self.extra_headers.items():
            key_str = str(k).strip()
            if not key_str or key_str.lower() in RESERVED_HEADERS:
                continue
            headers[key_str] = str(v)

        headers.update({
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {self.token}",
            "X-OTP-Token": self.token,
            "X-OTP-Timestamp": str(unix_ts),
            "X-OTP-Signature": f"sha256={signature}",
        })
        return headers

    def _dispatch(self, payload: Dict[str, Any], require_enabled: bool = True) -> Dict[str, Any]:
        if not self.is_configured(require_enabled=require_enabled):
            return {
                "success": False,
                "error_code": "CUSTOM_OTP_NOT_CONFIGURED",
                "error": "Внешний канал OTP не настроен (укажите URL принимающего API и секретный токен).",
                "status_code": None,
                "latency_ms": 0,
                "response_body": "",
            }

        url_err = validate_webhook_url(self.url)
        if url_err:
            return {
                "success": False,
                "error_code": "INVALID_WEBHOOK_URL",
                "error": url_err,
                "status_code": None,
                "latency_ms": 0,
                "response_body": "",
            }

        raw_body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        headers = self.build_headers(raw_body, payload["unix_timestamp"])

        started = time.monotonic()
        try:
            response = requests.post(
                self.url,
                data=raw_body,
                headers=headers,
                timeout=self.timeout,
            )
            latency_ms = int((time.monotonic() - started) * 1000)
            body_preview = (response.text or "")[:1000]

            parsed_json = None
            try:
                parsed_json = response.json()
            except ValueError:
                parsed_json = None

            if response.status_code in (200, 201, 202):
                if isinstance(parsed_json, dict):
                    if parsed_json.get("success") is False or parsed_json.get("status") == "error":
                        err_msg = (
                            parsed_json.get("error")
                            or parsed_json.get("message")
                            or f"Внешний сервис «{self.channel_name}» отклонил отправку кода."
                        )
                        logger.warning(
                            f"[CustomOTP] Partner rejected OTP for org={self.org.slug} "
                            f"(HTTP {response.status_code}, {latency_ms}ms): {err_msg}"
                        )
                        return {
                            "success": False,
                            "error_code": parsed_json.get("error_code") or "CUSTOM_OTP_REJECTED",
                            "error": str(err_msg),
                            "status_code": response.status_code,
                            "latency_ms": latency_ms,
                            "response_body": body_preview,
                        }

                logger.info(
                    f"[CustomOTP] Delivered OTP (is_test={payload.get('is_test')}) for org={self.org.slug} "
                    f"via '{self.channel_name}' (HTTP {response.status_code}, {latency_ms}ms)"
                )
                return {
                    "success": True,
                    "channel": "custom",
                    "channel_label": self.channel_name,
                    "status_code": response.status_code,
                    "latency_ms": latency_ms,
                    "response_body": body_preview,
                }

            # Non-2xx response
            err_detail = None
            if isinstance(parsed_json, dict):
                err_detail = parsed_json.get("error") or parsed_json.get("message")
            err_msg = err_detail or f"Внешний сервис «{self.channel_name}» вернул ошибку HTTP {response.status_code}."
            logger.error(
                f"[CustomOTP] HTTP {response.status_code} from {self.url} for org={self.org.slug} "
                f"({latency_ms}ms): {body_preview}"
            )
            return {
                "success": False,
                "error_code": "CUSTOM_OTP_HTTP_ERROR",
                "error": str(err_msg),
                "status_code": response.status_code,
                "latency_ms": latency_ms,
                "response_body": body_preview,
            }

        except requests.Timeout:
            latency_ms = int((time.monotonic() - started) * 1000)
            logger.error(f"[CustomOTP] Timeout ({self.timeout}s) calling {self.url} for org={self.org.slug}")
            return {
                "success": False,
                "error_code": "CUSTOM_OTP_TIMEOUT",
                "error": f"Внешний сервис «{self.channel_name}» не ответил за {self.timeout} сек.",
                "status_code": None,
                "latency_ms": latency_ms,
                "response_body": "",
            }
        except requests.RequestException as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            logger.error(f"[CustomOTP] Network error calling {self.url} for org={self.org.slug}: {exc}")
            return {
                "success": False,
                "error_code": "CUSTOM_OTP_NETWORK_ERROR",
                "error": f"Не удалось подключиться к внешнему сервису «{self.channel_name}»: {exc}",
                "status_code": None,
                "latency_ms": latency_ms,
                "response_body": "",
            }

    def send_otp(
        self,
        *,
        phone: str,
        code: str,
        card_number: str = "",
        customer_name: str = "Гость",
        terminal_id: str = "",
        terminal_name: str = "",
        amount: float = 0.0,
        order_id: str = "",
        session_id: str = "",
        expires_in_seconds: int = 180,
    ) -> Dict[str, Any]:
        payload = self.build_payload(
            phone=phone,
            code=code,
            card_number=card_number,
            customer_name=customer_name,
            terminal_id=terminal_id,
            terminal_name=terminal_name,
            amount=amount,
            order_id=order_id,
            session_id=session_id,
            expires_in_seconds=expires_in_seconds,
            is_test=False,
        )
        return self._dispatch(payload, require_enabled=True)

    def send_test(
        self,
        *,
        phone: str,
        customer_name: str = "Тестовый Гость",
        card_number: str = "00001234",
        code: str = "1234",
        amount: float = 500.0,
    ) -> Dict[str, Any]:
        payload = self.build_payload(
            phone=phone,
            code=code,
            card_number=card_number,
            customer_name=customer_name,
            terminal_id="00000000-0000-0000-0000-000000000001",
            terminal_name="TEST-POS-1",
            amount=amount,
            order_id=str(uuid.uuid4()),
            session_id=str(uuid.uuid4()),
            expires_in_seconds=180,
            is_test=True,
        )
        res = self._dispatch(payload, require_enabled=False)
        res["sent_payload"] = payload
        return res


def render_custom_otp_integration_doc(organization: Organization, fmt: str = "html") -> str:
    """
    Generates a ready-to-share technical integration guide for a third-party service
    receiving OTP confirmation webhooks from this organization.
    Supports 'html' (default, printable/styled) and 'md' (Markdown).
    """
    channel_name = (organization.custom_otp_channel_name or "").strip() or "Мобильное приложение"
    webhook_url = (organization.custom_otp_webhook_url or "").strip() or "https://your-service.example.com/api/otp"
    token = (organization.custom_otp_token or "").strip() or "<СГЕНЕРИРУЙТЕ_ТОКЕН_В_АДМИНКЕ>"
    timeout_sec = max(2, min(9, int(organization.custom_otp_timeout_seconds or 7)))
    extra_headers = organization.custom_otp_extra_headers if isinstance(organization.custom_otp_extra_headers, dict) else {}
    now_iso = timezone.localtime(timezone.now()).isoformat()
    unix_ts = int(timezone.now().timestamp())

    sample_payload = {
        "event": "bonus_payment_otp",
        "is_test": False,
        "session_id": "df442ad8-63e8-48bb-9f33-50c8e7832505",
        "code": "4821",
        "phone": "+77011234567",
        "card_number": "00012345",
        "customer_name": "Иван Иванов",
        "terminal_id": "36ff34e5-1d53-3c0f-01a2-3b4c29f8f415",
        "terminal_name": "Kassa-1",
        "amount": 1240.0,
        "order_id": "8dde742b-4469-40d7-94d2-795673467db8",
        "organization": {
            "id": organization.id,
            "slug": organization.slug,
            "name": organization.name,
        },
        "timestamp": now_iso,
        "unix_timestamp": unix_ts,
        "expires_in_seconds": 180,
    }
    sample_json = json.dumps(sample_payload, ensure_ascii=False, indent=2)

    extra_headers_lines = ""
    if extra_headers:
        extra_headers_lines = "\n" + "\n".join(
            f"{k}: {v}" for k, v in extra_headers.items() if str(k).lower() not in RESERVED_HEADERS
        )

    if fmt == "md":
        return f"""# Техническая спецификация интеграции: Приём OTP-кодов подтверждения (Webhook)

**Организация:** {organization.name} (`{organization.slug}`)
**Название канала на кассе:** {channel_name}
**Дата формирования документа:** {now_iso}

---

## 1. Назначение

При выборе оплаты бонусами на кассовом терминале iikoFront наша система генерирует одноразовый 4-значный код подтверждения (OTP) и отправляет его HTTP `POST`-запросом на ваш сервер.
Ваш сервер должен проверить авторизацию запроса и доставить код клиенту (например, через Push-уведомление в мобильном приложении).

---

## 2. Параметры подключения

| Параметр | Значение |
|---|---|
| **HTTP Метод** | `POST` |
| **URL принимающего API** | `{webhook_url}` |
| **Формат тела** | `application/json; charset=utf-8` |
| **Секретный токен** | `{token}` |
| **Таймаут ожидания ответа** | `{timeout_sec} сек.` |

> **Важно:** храните секретный токен в защищённом хранилище (переменные окружения / secrets manager) и не публикуйте его в открытых репозиториях.

---

## 3. Авторизация и проверка подлинности запроса

Каждый запрос содержит следующие HTTP-заголовки:

```http
POST {webhook_url}
Content-Type: application/json; charset=utf-8
Authorization: Bearer {token}
X-OTP-Token: {token}
X-OTP-Timestamp: {unix_ts}
X-OTP-Signature: sha256=<HMAC_SHA256_HEX>{extra_headers_lines}
```

### Способ проверки (базовый — обязательный)
Сравните значение заголовка `Authorization` (`Bearer <token>`) или `X-OTP-Token` с вашим секретным токеном (используйте безопасное сравнение по времени `hmac.compare_digest` / `crypto.timingSafeEqual`).

### Способ проверки (расширенный — HMAC-SHA256 подпись)
Для проверки целостности тела и защиты от повторной отправки (replay-атак):
1. Проверьте, что `|now - int(X-OTP-Timestamp)| <= 300` секунд.
2. Вычислите: `HMAC_SHA256(secret=token, message=f"{{X-OTP-Timestamp}}.{{raw_request_body}}")` в hex нижнего регистра.
3. Сравните `sha256=<вычисленный_хеш>` с заголовком `X-OTP-Signature`.

---

## 4. Формат JSON-тела запроса

```json
{sample_json}
```

### Описание полей

| Поле | Тип | Описание |
|---|---|---|
| `event` | `string` | `"bonus_payment_otp"` — боевой запрос; `"bonus_payment_otp_test"` — тестовая отправка из админки |
| `is_test` | `boolean` | `true` для тестового запроса из панели настроек, `false` для реальной оплаты |
| `session_id` | `string (UUID)` | Уникальный ID сессии OTP (удобно для логов и идемпотентности) |
| `code` | `string` | 4-значный код подтверждения (например, `"4821"`) |
| `phone` | `string` | Номер телефона гостя в формате E.164 (например, `"+77011234567"`) |
| `card_number` | `string` | Номер карты лояльности гостя в iiko (может быть пустой строкой `""`) |
| `customer_name` | `string` | Имя клиента (если не найдено — `"Гость"`) |
| `terminal_id` | `string (UUID)` | Идентификатор кассового терминала iikoFront |
| `terminal_name` | `string` | Название кассы (например, `"Kassa-1"`) |
| `amount` | `number` | Сумма бонусов к списанию |
| `order_id` | `string (UUID)` | Идентификатор заказа в iiko |
| `organization` | `object` | Объект организации (`id`, `slug`, `name`) |
| `timestamp` | `string (ISO 8601)` | Время формирования запроса с часовым поясом |
| `unix_timestamp` | `integer` | Unix-время в секундах (совпадает с `X-OTP-Timestamp`) |
| `expires_in_seconds` | `integer` | Время жизни кода в секундах (по умолчанию `180`) |

---

## 5. Ожидаемый ответ вашего сервера

Ответ должен вернуться **не позднее {timeout_sec} секунд**, так как кассир на терминале iikoFront ожидает подтверждения отправки.

### Успешная отправка
HTTP статус `200 OK` (или `201`/`202`):
```json
{{
  "success": true
}}
```

### Управляемый отказ (автоматическое переключение на резервный WhatsApp)
HTTP статус `400` / `404` (или `200` с `"success": false`):
```json
{{
  "success": false,
  "error": "У клиента не установлено мобильное приложение"
}}
```

> **Резервная отправка по WhatsApp:**
> 1. Если ваш сервис вернул ошибку (`success: false`, HTTP 4xx/5xx) или не ответил за `{timeout_sec}` сек., наша система **автоматически** отправит тот же код гостю в **WhatsApp** (если в заведении настроен WABA). Если WhatsApp не настроен, текст `error` покажется кассиру на экране iikoFront.
> 2. Если ваш сервис ответил `200 OK`, но гость не получил Push-уведомление в течение **15 секунд**, у кассира на кассе появится резервная кнопка **«Отправить код по WhatsApp»**.

---

## 6. Примеры обработчика

### Python (FastAPI / Flask / Django)
```python
import hmac, hashlib, time

OTP_SECRET = "{token}"

def verify_request(headers, raw_body: bytes) -> bool:
    token = headers.get("X-OTP-Token") or ""
    if not hmac.compare_digest(token, OTP_SECRET):
        return False

    ts = headers.get("X-OTP-Timestamp", "")
    sig = headers.get("X-OTP-Signature", "")
    if ts and sig:
        if abs(time.time() - int(ts)) > 300:
            return False
        expected = "sha256=" + hmac.new(
            OTP_SECRET.encode("utf-8"),
            f"{{ts}}.".encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return False
    return True
```

### Node.js (Express)
```javascript
const crypto = require("crypto");
const OTP_SECRET = "{token}";

function verifyOtpRequest(req, rawBodyBuffer) {{
  const token = req.header("X-OTP-Token") || "";
  if (token.length !== OTP_SECRET.length ||
      !crypto.timingSafeEqual(Buffer.from(token), Buffer.from(OTP_SECRET))) {{
    return false;
  }}
  const ts = req.header("X-OTP-Timestamp");
  const sig = req.header("X-OTP-Signature");
  if (ts && sig) {{
    const expected = "sha256=" + crypto
      .createHmac("sha256", OTP_SECRET)
      .update(Buffer.concat([Buffer.from(`${{ts}}.`), rawBodyBuffer]))
      .digest("hex");
    if (sig.length !== expected.length ||
        !crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(expected))) {{
      return false;
    }}
  }}
  return true;
}}
```

### PHP
```php
<?php
$secret = '{token}';
$token = $_SERVER['HTTP_X_OTP_TOKEN'] ?? '';
if (!hash_equals($secret, $token)) {{
    http_response_code(401);
    echo json_encode(['success' => false, 'error' => 'Unauthorized']);
    exit;
}}
$rawBody = file_get_contents('php://input');
$ts = $_SERVER['HTTP_X_OTP_TIMESTAMP'] ?? '';
$sig = $_SERVER['HTTP_X_OTP_SIGNATURE'] ?? '';
if ($ts && $sig) {{
    $expected = 'sha256=' . hash_hmac('sha256', $ts . '.' . $rawBody, $secret);
    if (!hash_equals($expected, $sig)) {{
        http_response_code(401);
        echo json_encode(['success' => false, 'error' => 'Invalid signature']);
        exit;
    }}
}}
$data = json_decode($rawBody, true);
// Отправьте Push-уведомление клиенту с кодом $data['code']
header('Content-Type: application/json');
echo json_encode(['success' => true]);
```
"""

    # Self-contained printable HTML guide
    e = html.escape
    headers_block = (
        f"POST {webhook_url}\n"
        f"Content-Type: application/json; charset=utf-8\n"
        f"Authorization: Bearer {token}\n"
        f"X-OTP-Token: {token}\n"
        f"X-OTP-Timestamp: {unix_ts}\n"
        f"X-OTP-Signature: sha256=<HMAC_SHA256_HEX>{extra_headers_lines}"
    )

    python_snippet = f"""import hmac, hashlib, time

OTP_SECRET = "{token}"

def verify_request(headers, raw_body: bytes) -> bool:
    token = headers.get("X-OTP-Token") or ""
    if not hmac.compare_digest(token, OTP_SECRET):
        return False

    ts = headers.get("X-OTP-Timestamp", "")
    sig = headers.get("X-OTP-Signature", "")
    if ts and sig:
        if abs(time.time() - int(ts)) > 300:
            return False
        expected = "sha256=" + hmac.new(
            OTP_SECRET.encode("utf-8"),
            f"{{ts}}.".encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return False
    return True"""

    node_snippet = f"""const crypto = require("crypto");
const OTP_SECRET = "{token}";

function verifyOtpRequest(req, rawBodyBuffer) {{
  const token = req.header("X-OTP-Token") || "";
  if (token.length !== OTP_SECRET.length ||
      !crypto.timingSafeEqual(Buffer.from(token), Buffer.from(OTP_SECRET))) {{
    return false;
  }}
  const ts = req.header("X-OTP-Timestamp");
  const sig = req.header("X-OTP-Signature");
  if (ts && sig) {{
    const expected = "sha256=" + crypto
      .createHmac("sha256", OTP_SECRET)
      .update(Buffer.concat([Buffer.from(`${{ts}}.`), rawBodyBuffer]))
      .digest("hex");
    if (sig.length !== expected.length ||
        !crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(expected))) {{
      return false;
    }}
  }}
  return true;
}}"""

    php_snippet = f"""<?php
$secret = '{token}';
$token = $_SERVER['HTTP_X_OTP_TOKEN'] ?? '';
if (!hash_equals($secret, $token)) {{
    http_response_code(401);
    echo json_encode(['success' => false, 'error' => 'Unauthorized']);
    exit;
}}
$rawBody = file_get_contents('php://input');
$ts = $_SERVER['HTTP_X_OTP_TIMESTAMP'] ?? '';
$sig = $_SERVER['HTTP_X_OTP_SIGNATURE'] ?? '';
if ($ts && $sig) {{
    $expected = 'sha256=' . hash_hmac('sha256', $ts . '.' . $rawBody, $secret);
    if (!hash_equals($expected, $sig)) {{
        http_response_code(401);
        echo json_encode(['success' => false, 'error' => 'Invalid signature']);
        exit;
    }}
}}
$data = json_decode($rawBody, true);
// Отправьте Push-уведомление пользователю $data['phone'] с кодом $data['code']
header('Content-Type: application/json');
echo json_encode(['success' => true]);"""

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Интеграция OTP Webhook — {e(organization.name)}</title>
  <style>
    :root {{ --bg:#0f172a; --card:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; --accent:#6366f1; --ok:#10b981; --warn:#f59e0b; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background:var(--bg); color:var(--text); line-height:1.6; }}
    .wrap {{ max-width: 920px; margin: 0 auto; padding: 32px 20px 64px; }}
    header {{ display:flex; justify-content:space-between; align-items:flex-start; gap:16px; border-bottom:1px solid var(--border); padding-bottom:20px; margin-bottom:28px; }}
    h1 {{ margin:0 0 6px; font-size:24px; color:#fff; }}
    h2 {{ margin:32px 0 12px; font-size:18px; color:#fff; border-left:4px solid var(--accent); padding-left:10px; }}
    h3 {{ margin:20px 0 8px; font-size:15px; color:#cbd5e1; }}
    .meta {{ color:var(--muted); font-size:13px; }}
    .btn {{ background:var(--accent); color:#fff; border:none; border-radius:10px; padding:10px 16px; font-weight:600; font-size:13px; cursor:pointer; }}
    .btn:hover {{ opacity:.92; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:18px 20px; margin:14px 0; }}
    .warn {{ background:rgba(245,158,11,.1); border:1px solid rgba(245,158,11,.35); color:#fde68a; border-radius:12px; padding:12px 16px; font-size:13px; margin:14px 0; }}
    table {{ width:100%; border-collapse:collapse; margin:12px 0; font-size:13.5px; }}
    th, td {{ text-align:left; padding:10px 12px; border-bottom:1px solid var(--border); vertical-align:top; }}
    th {{ color:#94a3b8; font-weight:600; background:rgba(15,23,42,.5); }}
    code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size:12.5px; background:#020617; color:#93c5fd; padding:2px 6px; border-radius:6px; }}
    pre {{ background:#020617; border:1px solid var(--border); border-radius:12px; padding:14px 16px; overflow-x:auto; margin:10px 0; }}
    pre code {{ background:transparent; padding:0; color:#e2e8f0; }}
    .token-box {{ display:flex; align-items:center; justify-content:space-between; gap:12px; background:#020617; border:1px solid var(--border); border-radius:10px; padding:10px 14px; word-break:break-all; }}
    @media print {{
      body {{ background:#fff; color:#111; }}
      .card {{ background:#fff; border-color:#cbd5e1; }}
      pre, code, .token-box {{ background:#f8fafc; color:#0f172a; border-color:#cbd5e1; }}
      h1, h2, h3 {{ color:#0f172a; }}
      .no-print {{ display:none !important; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Спецификация интеграции: Внешний канал OTP (Webhook)</h1>
        <div class="meta">Организация: <b>{e(organization.name)}</b> (<code>{e(organization.slug)}</code>) &bull; Канал на кассе: <b>{e(channel_name)}</b> &bull; Сформировано: {e(now_iso)}</div>
      </div>
      <button class="btn no-print" onclick="window.print()">🖨 Сохранить в PDF / Печать</button>
    </header>

    <div class="card">
      <p style="margin:0;">При выборе оплаты бонусами на кассовом терминале <b>iikoFront</b> наша система генерирует одноразовый 4-значный код подтверждения (OTP) и отправляет его HTTP <code>POST</code>-запросом на ваш сервер. Ваш сервис должен проверить авторизацию и отправить код клиенту (например, через Push-уведомление в мобильном приложении).</p>
    </div>

    <h2>1. Параметры подключения</h2>
    <table>
      <tr><th style="width:240px;">Параметр</th><th>Значение</th></tr>
      <tr><td>HTTP Метод</td><td><code>POST</code></td></tr>
      <tr><td>URL принимающего API</td><td><code>{e(webhook_url)}</code></td></tr>
      <tr><td>Формат тела</td><td><code>application/json; charset=utf-8</code></td></tr>
      <tr><td>Таймаут ожидания ответа</td><td><code>{timeout_sec} сек.</code></td></tr>
      <tr><td>Секретный токен авторизации</td><td><div class="token-box"><code>{e(token)}</code></div></td></tr>
    </table>
    <div class="warn"><b>Безопасность:</b> храните секретный токен в защищённом хранилище (переменные окружения / secrets manager). При компрометации перегенерируйте токен в панели настроек организации.</div>

    <h2>2. HTTP-заголовки и проверка подлинности</h2>
    <pre><code>{e(headers_block)}</code></pre>
    <ul>
      <li><b>Обязательная проверка:</b> сравните заголовок <code>Authorization: Bearer &lt;token&gt;</code> или <code>X-OTP-Token</code> с выданным секретным токеном.</li>
      <li><b>Рекомендуемая проверка (HMAC-SHA256):</b> проверьте, что <code>|now - X-OTP-Timestamp| &lt;= 300</code> сек, и сверьте <code>X-OTP-Signature</code> с <code>sha256=HMAC_SHA256(token, X-OTP-Timestamp + "." + raw_body)</code>.</li>
    </ul>

    <h2>3. Формат JSON-тела запроса</h2>
    <pre><code>{e(sample_json)}</code></pre>
    <table>
      <tr><th>Поле</th><th>Тип</th><th>Описание</th></tr>
      <tr><td><code>event</code></td><td>string</td><td><code>"bonus_payment_otp"</code> (боевой) или <code>"bonus_payment_otp_test"</code> (тест)</td></tr>
      <tr><td><code>is_test</code></td><td>boolean</td><td><code>true</code> — тестовая отправка из админки; <code>false</code> — боевая оплата на кассе</td></tr>
      <tr><td><code>session_id</code></td><td>string (UUID)</td><td>Уникальный ID сессии OTP (для трассировки и идемпотентности)</td></tr>
      <tr><td><code>code</code></td><td>string</td><td>4-значный код подтверждения (например, <code>"4821"</code>)</td></tr>
      <tr><td><code>phone</code></td><td>string</td><td>Телефон гостя в формате E.164 (<code>+77011234567</code>)</td></tr>
      <tr><td><code>card_number</code></td><td>string</td><td>Номер карты гостя в iiko (может быть пустым <code>""</code>)</td></tr>
      <tr><td><code>customer_name</code></td><td>string</td><td>Имя гостя (если не указано — <code>"Гость"</code>)</td></tr>
      <tr><td><code>terminal_id</code></td><td>string (UUID)</td><td>UUID кассового терминала iikoFront</td></tr>
      <tr><td><code>terminal_name</code></td><td>string</td><td>Название кассы (например, <code>"Kassa-1"</code>)</td></tr>
      <tr><td><code>amount</code></td><td>number</td><td>Сумма списания бонусов</td></tr>
      <tr><td><code>order_id</code></td><td>string (UUID)</td><td>UUID заказа в iiko</td></tr>
      <tr><td><code>organization</code></td><td>object</td><td>Данные заведения (<code>id</code>, <code>slug</code>, <code>name</code>)</td></tr>
      <tr><td><code>timestamp</code></td><td>string</td><td>Дата и время формирования запроса в ISO 8601 с часовым поясом</td></tr>
      <tr><td><code>unix_timestamp</code></td><td>integer</td><td>Unix-время в секундах (совпадает с <code>X-OTP-Timestamp</code>)</td></tr>
      <tr><td><code>expires_in_seconds</code></td><td>integer</td><td>Срок действия кода в секундах (по умолчанию <code>180</code>)</td></tr>
    </table>

    <h2>4. Ожидаемый ответ вашего сервера</h2>
    <p>Сервер должен ответить в течение <b>{timeout_sec} секунд</b>.</p>
    <h3>Успешный приём (HTTP 200 / 201 / 202)</h3>
    <pre><code>{{
  "success": true
}}</code></pre>
    <h3>Управляемый отказ (автопереключение на резервный WhatsApp)</h3>
    <pre><code>{{
  "success": false,
  "error": "У клиента не установлено мобильное приложение"
}}</code></pre>
    <div class="warn"><b>Резервная доставка (WhatsApp):</b> если ваш сервер вернул ошибку (<code>success: false</code>, HTTP 4xx/5xx) или не ответил за {timeout_sec} сек., наша система <b>автоматически</b> отправит этот же код клиенту в WhatsApp (при настроенном WABA). Если сервер ответил <code>200 OK</code>, но гость не получил Push за 15 секунд — у кассира появится кнопка «Отправить код по WhatsApp».</div>

    <h2>5. Примеры проверки подписи и токена</h2>
    <h3>Python</h3>
    <pre><code>{e(python_snippet)}</code></pre>
    <h3>Node.js (Express)</h3>
    <pre><code>{e(node_snippet)}</code></pre>
    <h3>PHP</h3>
    <pre><code>{e(php_snippet)}</code></pre>
  </div>
</body>
</html>
"""
