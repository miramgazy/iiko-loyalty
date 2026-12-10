from django.db import models
from apps.core.fields import EncryptedCharField

class Organization(models.Model):
    name = models.CharField("Название ресторана/сети", max_length=255)
    slug = models.SlugField("Уникальный Slug", max_length=100, unique=True)
    address = models.TextField("Фактический адрес", blank=True)
    
    # Telegram Bot интеграция
    tg_bot_token = EncryptedCharField("Токен Telegram-бота", max_length=255, unique=True, blank=True, null=True)
    tg_bot_username = models.CharField(
        "Username Telegram-бота (без @)", 
        max_length=100, 
        unique=True, 
        db_index=True,
        blank=True,
        null=True
    )
    tma_name = models.CharField("Короткое имя Mini App в BotFather", max_length=100, blank=True)
    INTEGRATION_TYPE_CHOICES = (
        ('iiko_transport', 'iiko Cloud API (Transport)'),
        ('iiko_card', 'iikoCard (Legacy)'),
    )
    
    # iiko Cloud API интеграция
    iiko_integration_type = models.CharField(
        "Тип интеграции с iiko",
        max_length=20,
        choices=INTEGRATION_TYPE_CHOICES,
        default='iiko_transport'
    )
    iiko_api_base_url = models.URLField(
        "iiko API Base URL", 
        default="https://api-ru.iiko.services/api/1"
    )
    iiko_api_login = EncryptedCharField("iiko API Login (API-ключ)", max_length=255, blank=True)
    iiko_app_id = EncryptedCharField("iiko App ID", max_length=255, blank=True)
    iiko_client_secret = EncryptedCharField("iiko Client Secret", max_length=255, blank=True)
    iiko_organization_id = models.UUIDField("iiko Organization ID", null=True, blank=True)
    iiko_loyalty_program_id = models.UUIDField("iiko Loyalty Program ID", null=True, blank=True)
    
    # iiko Server REST API (RMS / Chain)
    iiko_server_url = models.URLField("iiko Server URL", blank=True, null=True)
    iiko_server_login = EncryptedCharField("iiko Server Login", max_length=255, blank=True, null=True)
    iiko_server_password = EncryptedCharField("iiko Server Password", max_length=255, blank=True, null=True)
    
    # Настройки Webhook iiko
    is_iiko_webhook_password_enabled = models.BooleanField("Включить проверку пароля для Webhook", default=False)
    iiko_webhook_password = models.CharField("Пароль вебхука iiko (subscriptionPassword)", max_length=255, blank=True, null=True)
    
    # Кастомизация Mini App
    branding = models.JSONField(
        "Настройки брендинга (цвета, логотип, приветствие)",
        default=dict,
        blank=True,
        help_text="Пример: {'design_color': '#FF5733', 'greeting_text': 'Добро пожаловать в Бургерную!'}"
    )
    
    # Google Wallet интеграция
    is_google_wallet_enabled = models.BooleanField("Включена интеграция с Google Wallet", default=False)
    google_issuer_id = models.CharField("Google Issuer ID", max_length=50, null=True, blank=True)
    google_loyalty_class_id = models.CharField("Google Loyalty Class ID", max_length=100, null=True, blank=True)
    google_wallet_settings = models.JSONField("Настройки Google Wallet", default=dict, blank=True)

    # Apple Wallet интеграция
    is_apple_wallet_enabled = models.BooleanField("Включена интеграция с Apple Wallet", default=False)
    apple_pass_type_id = models.CharField("Apple Pass Type ID", max_length=100, null=True, blank=True)
    apple_team_id = models.CharField("Apple Team ID", max_length=50, null=True, blank=True)
    apple_wallet_settings = models.JSONField("Настройки Apple Wallet", default=dict, blank=True)

    # Социальные сети
    instagram_link = models.URLField("Ссылка на Instagram", blank=True, null=True)
    whatsapp_link = models.URLField("Ссылка на WhatsApp", blank=True, null=True)
    tma_direct_link = models.URLField("Прямая ссылка на TMA", blank=True, null=True)

    # WhatsApp Business API (WABA) интеграция
    is_waba_enabled = models.BooleanField("Включена отправка через WhatsApp (WABA)", default=False)
    waba_access_token = EncryptedCharField("WABA Access Token (System User)", max_length=1024, blank=True, null=True)
    waba_business_account_id = models.CharField("WABA Business Account ID", max_length=100, blank=True, null=True)
    waba_phone_number_id = models.CharField("WABA Phone Number ID", max_length=100, blank=True, null=True)

    # SMS-Центр (SMSC) интеграция
    is_smsc_enabled = models.BooleanField("Включена отправка через SMS-Центр (SMSC)", default=False)
    smsc_login = models.CharField("SMSC Логин", max_length=128, blank=True, default="")
    smsc_password = EncryptedCharField("SMSC Пароль / API Ключ", max_length=512, blank=True, null=True)
    smsc_sender = models.CharField("SMSC Имя отправителя (Sender)", max_length=64, blank=True, default="")

    # Внешний приоритетный канал OTP (Webhook / Push стороннего приложения)
    is_custom_otp_enabled = models.BooleanField(
        "Включен внешний приоритетный OTP-канал (Webhook)",
        default=False
    )
    custom_otp_channel_name = models.CharField(
        "Название внешнего OTP-канала (для кассира)",
        max_length=64,
        blank=True,
        default="Мобильное приложение"
    )
    custom_otp_webhook_url = models.URLField(
        "URL принимающего API (Webhook)",
        max_length=500,
        blank=True,
        default=""
    )
    custom_otp_token = EncryptedCharField(
        "Секретный токен внешнего OTP-канала",
        max_length=255,
        blank=True,
        null=True
    )
    custom_otp_timeout_seconds = models.PositiveSmallIntegerField(
        "Таймаут запроса к внешнему OTP API (сек)",
        default=7
    )
    custom_otp_extra_headers = models.JSONField(
        "Дополнительные HTTP-заголовки внешнего OTP API",
        default=dict,
        blank=True
    )

    # Модули (переключатели)
    is_loyalty_enabled = models.BooleanField("Включена система лояльности", default=True)
    is_analytics_enabled = models.BooleanField("Включена аналитика и закупки", default=False)
    is_ai_agent_enabled = models.BooleanField("Включен AI-агент", default=False)
    is_invoices_enabled = models.BooleanField("Включен модуль распознавания накладных", default=False)
    is_bonus_confirmation_enabled = models.BooleanField("Включено подтверждение списания бонусов (OTP)", default=False)

    # Склад по умолчанию для накладных iiko
    default_store_id = models.UUIDField("Склад по умолчанию iiko (UUID)", null=True, blank=True)
    default_store_name = models.CharField("Название склада по умолчанию", max_length=255, blank=True, default="")

    # Терминалы iikoFront
    terminal_secret = models.CharField("Секретный ключ для iikoFront терминалов", max_length=128, blank=True, null=True, unique=True)
    target_payment_type_name = models.CharField(
        "Название типа оплаты бонусами в iiko (TargetPaymentTypeName)",
        max_length=150,
        blank=True,
        default="Оплата Бонусами"
    )

    # Настройки LLM
    LLM_PROVIDER_CHOICES = (
        ('openai', 'OpenAI'),
        ('anthropic', 'Anthropic Claude'),
        ('gemini', 'Google Gemini'),
        ('deepseek', 'DeepSeek'),
    )
    llm_provider = models.CharField(
        "Провайдер LLM",
        max_length=20,
        choices=LLM_PROVIDER_CHOICES,
        default='openai'
    )
    llm_model_name = models.CharField(
        "Название модели",
        max_length=100,
        default='gpt-4o-mini',
        blank=True
    )
    llm_api_key = EncryptedCharField(
        "API ключ LLM",
        max_length=1024,
        blank=True,
        null=True
    )
    llm_system_prompt = models.TextField(
        "Системный промпт для AI-агента",
        blank=True,
        null=True,
        default="Вы — полезный AI-финансовый аналитик и закупщик для ресторана. Помогайте управлять заказами, анализировать фудкост, цены и упущенную выручку."
    )

    # Настройки Vision LLM (для распознавания накладных)
    VISION_LLM_PROVIDER_CHOICES = (
        ('gemini', 'Google Gemini'),
        ('openai', 'OpenAI'),
        ('anthropic', 'Anthropic Claude'),
        ('deepseek', 'DeepSeek'),
    )
    vision_llm_provider = models.CharField(
        "Провайдер Vision LLM",
        max_length=20,
        choices=VISION_LLM_PROVIDER_CHOICES,
        default='gemini'
    )
    vision_llm_model = models.CharField(
        "Название модели Vision LLM",
        max_length=100,
        default='gemini-2.5-flash',
        blank=True
    )
    vision_llm_api_key = EncryptedCharField(
        "API ключ Vision LLM",
        max_length=1024,
        blank=True,
        null=True
    )
    vision_llm_base_url = models.URLField(
        "Кастомный Base URL для Vision LLM",
        blank=True,
        null=True
    )

    # Веб-онбординг
    is_web_onboarding_enabled = models.BooleanField("Включена веб-страница онбординга", default=False)
    web_onboarding_settings = models.JSONField("Настройки веб-онбординга", default=dict, blank=True)

    # Классификация клиентов и ранги карт
    is_client_classification_enabled = models.BooleanField("Включена классификация клиентов и ранги карт", default=False)
    client_classification_settings = models.JSONField("Настройки классификации клиентов и рангов", default=dict, blank=True)

    is_active = models.BooleanField("Активен", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def brand_color(self):
        """
        Base brand & card color for loyalty cards.
        Priority: client_classification_settings.brand_color -> web_onboarding_settings.accent_color -> branding.design_color -> default '#6366f1'
        """
        classification = self.client_classification_settings or {}
        if classification.get('brand_color'):
            return classification.get('brand_color')
        onboarding = self.web_onboarding_settings or {}
        if onboarding.get('accent_color'):
            return onboarding.get('accent_color')
        branding = self.branding or {}
        if branding.get('design_color'):
            return branding.get('design_color')
        return '#6366f1'

    @property
    def is_waba_configured(self):
        return bool(self.is_waba_enabled and self.waba_access_token and self.waba_phone_number_id)

    @property
    def is_tg_bot_configured(self):
        return bool(self.tg_bot_token and self.tg_bot_username)

    @property
    def is_web_whatsapp_auth_enabled(self):
        settings = self.web_onboarding_settings or {}
        return bool(self.is_waba_configured and settings.get('allow_whatsapp_auth', True))

    @property
    def is_web_telegram_auth_enabled(self):
        settings = self.web_onboarding_settings or {}
        return bool(self.is_tg_bot_configured and settings.get('allow_telegram_auth', True))

    @property
    def is_smsc_configured(self):
        return bool(self.is_smsc_enabled and self.smsc_login and self.smsc_password)

    @property
    def is_custom_otp_configured(self):
        return bool(self.is_custom_otp_enabled and self.custom_otp_webhook_url and self.custom_otp_token)

    @property
    def has_custom_otp_credentials(self):
        return bool(self.custom_otp_webhook_url and self.custom_otp_token)

    def get_tma_link(self):
        if self.tma_direct_link:
            return self.tma_direct_link
        if self.tg_bot_username and self.tma_name:
            return f"https://t.me/{self.tg_bot_username}/{self.tma_name}"
        return ""

    def save(self, *args, **kwargs):
        if not self.terminal_secret:
            import secrets
            self.terminal_secret = secrets.token_hex(24)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

class PosTerminal(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='terminals')
    terminal_id = models.UUIDField("iiko Terminal UUID", db_index=True)
    name = models.CharField("Имя кассы / терминала", max_length=255)
    group_name = models.CharField("Терминальная группа / Зал", max_length=255, blank=True)
    ip_address = models.GenericIPAddressField("IP адрес кассы", null=True, blank=True)
    plugin_version = models.CharField("Версия плагина iikoFront", max_length=50, blank=True, null=True)
    iiko_version = models.CharField("Версия iiko", max_length=50, blank=True, null=True)
    
    is_active = models.BooleanField("Лицензия кассы активна", default=False)
    last_seen_at = models.DateTimeField("Последний онлайн", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Терминал iikoFront"
        verbose_name_plural = "Терминалы iikoFront"
        unique_together = ('organization', 'terminal_id')
        ordering = ['organization', 'name']

    @property
    def plugin_status(self):
        """
        'not_installed' - касса создана из iiko, но плагин еще ни разу не выходил на связь
        'online' - пинг был менее 5 минут назад
        'offline' - плагин выходил на связь, но пинга не было более 5 минут
        """
        if not self.last_seen_at:
            return 'not_installed'
        from django.utils import timezone
        import datetime
        if timezone.now() - self.last_seen_at <= datetime.timedelta(minutes=5):
            return 'online'
        return 'offline'

    def __str__(self):
        return f"{self.name} ({self.organization.name}) - {'Активен' if self.is_active else 'Отключен'}"


class Employee(models.Model):
    ROLE_CHOICES = (
        ('owner', 'Владелец'),
        ('manager', 'Менеджер'),
        ('cashier', 'Кассир'),
        ('chef', 'Шеф-повар'),
        ('barman', 'Бар-менеджер'),
        ('purchaser', 'Закупщик'),
        ('accountant', 'Бухгалтер'),
    )
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='employees')
    first_name = models.CharField("Имя", max_length=150)
    last_name = models.CharField("Фамилия", max_length=150, blank=True)
    telegram_id = models.BigIntegerField("Telegram ID", null=True, blank=True, db_index=True)
    role = models.CharField("Роль", max_length=20, choices=ROLE_CHOICES, default='owner')
    can_upload_invoices = models.BooleanField("Доступ к загрузке накладных в TMA", default=False)
    is_active = models.BooleanField("Активен", default=True)

    class Meta:
        verbose_name = "Сотрудник"
        verbose_name_plural = "Сотрудники"

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.get_role_display()}) - {self.organization.name}"


class AlertLog(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='alert_logs')
    alert_type = models.CharField("Тип оповещения", max_length=50)
    entity_id = models.UUIDField("ID сущности (например, товара)", null=True, blank=True)
    message = models.TextField("Текст оповещения")
    created_at = models.DateTimeField("Дата отправки", auto_now_add=True)

    class Meta:
        verbose_name = "Лог оповещения"
        verbose_name_plural = "Логи оповещений"
        ordering = ['-created_at']

class WabaTriggerRule(models.Model):
    EVENT_AUTH_CODE = 'auth_code'
    EVENT_BALANCE_CHANGE = 'balance'
    EVENT_SIMPLE_PUSH = 'push'
    EVENT_CUSTOM = 'custom'

    EVENT_CHOICES = (
        (EVENT_AUTH_CODE, 'Отправка кода авторизации'),
        (EVENT_BALANCE_CHANGE, 'Изменение баланса кошелька'),
        (EVENT_SIMPLE_PUSH, 'Информационное push-уведомление'),
        (EVENT_CUSTOM, 'Пользовательское событие'),
    )

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='waba_rules')
    name = models.CharField("Название правила", max_length=150)
    event_type = models.CharField("Тип события iiko", max_length=50, choices=EVENT_CHOICES, default=EVENT_AUTH_CODE)
    is_enabled = models.BooleanField("Включено", default=True)

    template_name = models.CharField("Имя шаблона Meta", max_length=150)
    template_language = models.CharField("Язык шаблона", max_length=10, default='ru')
    parameter_mappings = models.JSONField("Маппинг параметров", default=dict, blank=True)

    created_at = models.DateTimeField("Создано", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлено", auto_now=True)

    class Meta:
        verbose_name = "Правило отправки WABA"
        verbose_name_plural = "Правила отправки WABA"
        ordering = ['id']

    def __str__(self):
        return f"{self.name} ({self.get_event_type_display()}) - {self.organization.name}"


class WabaMessageLog(models.Model):
    STATUS_SENT = 'SENT'
    STATUS_FAILED = 'FAILED'
    STATUS_PENDING = 'PENDING'

    STATUS_CHOICES = (
        (STATUS_PENDING, 'В очереди / Отправляется'),
        (STATUS_SENT, 'Успешно отправлено'),
        (STATUS_FAILED, 'Ошибка отправки'),
    )

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='waba_message_logs')
    rule = models.ForeignKey(WabaTriggerRule, on_delete=models.SET_NULL, null=True, blank=True, related_name='logs')
    phone = models.CharField("Номер телефона", max_length=30, db_index=True)
    message_type = models.CharField("Тип сообщения", max_length=50, default='custom')
    template_name = models.CharField("Имя шаблона Meta", max_length=150)
    language = models.CharField("Язык", max_length=10, default='ru')
    parameters = models.JSONField("Переданные параметры", default=dict, blank=True)
    rendered_text = models.TextField("Сформированный текст сообщения", blank=True)
    waba_message_id = models.CharField("ID сообщения Meta", max_length=255, null=True, blank=True, db_index=True)
    status = models.CharField("Статус", max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error_message = models.TextField("Текст ошибки", null=True, blank=True)
    created_at = models.DateTimeField("Дата и время", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Лог отправки WABA"
        verbose_name_plural = "Логи отправки WABA"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.phone} - {self.template_name} ({self.status}) [{self.created_at.strftime('%Y-%m-%d %H:%M')}]"


from django.db.models.signals import post_save
from django.dispatch import receiver

@receiver(post_save, sender=Organization)
def on_organization_save(sender, instance, created, **kwargs):
    if instance.tg_bot_token:
        from apps.loyalty.tasks import register_tg_webhook
        import logging
        try:
            register_tg_webhook.delay(instance.id)
        except Exception as e:
            logging.error(f"Failed to queue register_tg_webhook: {e}")

