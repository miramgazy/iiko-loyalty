import uuid
from django.db import models
from apps.core.models import Organization, PosTerminal

class Customer(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='customers')
    telegram_id = models.BigIntegerField("Telegram ID", null=True, blank=True)
    is_bot_subscribed = models.BooleanField("Согласие на рассылку", null=True, blank=True, default=None)
    phone = models.CharField("Номер телефона", max_length=20, blank=True, null=True)
    iiko_customer_id = models.UUIDField("iiko Customer UUID", null=True, blank=True, db_index=True)
    iiko_card_number = models.CharField("Номер карты iiko", max_length=50, blank=True, null=True)
    iiko_card_id = models.UUIDField("iiko Card UUID", null=True, blank=True)
    iiko_categories = models.JSONField("Категории в iiko", default=list, blank=True)
    is_pushed_to_iiko = models.BooleanField("Выгружен в iiko", default=False, db_index=True)
    pushed_to_iiko_at = models.DateTimeField("Дата выгрузки в iiko", null=True, blank=True)
    
    # Личные данные
    first_name = models.CharField("Имя", max_length=150, blank=True)
    last_name = models.CharField("Фамилия", max_length=150, blank=True)
    email = models.EmailField("E-mail", blank=True, null=True)
    birthday = models.DateField("Дата рождения", null=True, blank=True)
    
    # Кэш баланса из iiko
    loyalty_balance = models.DecimalField("Баланс баллов", max_digits=10, decimal_places=2, default=0.00)
    
    # Wallet / Digital Cards
    google_wallet_object_id = models.CharField("Google Wallet Object ID", max_length=100, null=True, blank=True)
    wallet_barcode = models.CharField("Штрих-код", max_length=50, unique=True, blank=True, null=True)
    WALLET_TYPE_CHOICES = (
        ('google', 'Google Wallet'),
        ('apple', 'Apple Wallet'),
    )
    wallet_type = models.CharField("Тип карты кошелька", max_length=20, choices=WALLET_TYPE_CHOICES, null=True, blank=True)

    LANGUAGE_CHOICES = (
        ('ru', 'Русский'),
        ('kz', 'Қазақша'),
    )
    language = models.CharField("Язык", max_length=2, choices=LANGUAGE_CHOICES, default='ru')

    ONBOARDING_SOURCE_CHOICES = (
        ('telegram', 'Telegram'),
        ('web', 'Веб-сайт'),
        ('web_telegram', 'Веб-сайт (Telegram)'),
    )
    onboarding_source = models.CharField("Тип онбординга", max_length=20, choices=ONBOARDING_SOURCE_CHOICES, default='telegram')

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Клиент"
        verbose_name_plural = "Клиенты"
        unique_together = (
            ('organization', 'telegram_id'),
            ('organization', 'phone'),
        )

    def save(self, *args, **kwargs):
        if not self.wallet_barcode:
            import random
            import string
            self.wallet_barcode = ''.join(random.choices(string.digits, k=13))
        super().save(*args, **kwargs)

    @property
    def is_onboarded(self):
        return bool(self.phone)

    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.phone or 'Нет телефона'}) - {self.organization.name}"

class IikoWebhookLog(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Ожидает обработки'),
        ('SUCCESS', 'Успешно'),
        ('FAILED', 'Ошибка'),
    )
    organization_id = models.UUIDField("iiko Organization ID", null=True, blank=True)
    event_type = models.CharField("Тип события", max_length=100)
    payload = models.JSONField("Тело вебхука (JSON)")
    status = models.CharField("Статус", max_length=20, choices=STATUS_CHOICES, default='PENDING')
    error_message = models.TextField("Сообщение об ошибке", blank=True, null=True)
    created_at = models.DateTimeField("Дата получения", auto_now_add=True)

    class Meta:
        verbose_name = "Лог вебхука iiko"
        verbose_name_plural = "Логи вебхуков iiko"

    def __str__(self):
        return f"Webhook {self.event_type} - {self.status} ({self.created_at.strftime('%Y-%m-%d %H:%M')})"

class LoyaltyProgram(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='loyalty_programs')
    title = models.CharField("Заголовок программы лояльности (RU)", max_length=255)
    title_kz = models.CharField("Заголовок программы лояльности (KZ)", max_length=255, blank=True, null=True)
    description = models.TextField("Описание программы лояльности (RU)")
    description_kz = models.TextField("Описание программы лояльности (KZ)", blank=True, null=True)
    created_at = models.DateTimeField("Дата создания", auto_now_add=True)
    updated_at = models.DateTimeField("Дата обновления", auto_now=True)

    class Meta:
        verbose_name = "Программа лояльности"
        verbose_name_plural = "Программы лояльности"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.title} - {self.organization.name}"

class Visit(models.Model):
    STATUS_CHOICES = (
        ('confirmed', 'Подтвержден'),
        ('completed', 'Завершен'),
        ('cancelled', 'Отменен'),
    )
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='visits')
    status = models.CharField("Статус", max_length=20, choices=STATUS_CHOICES)
    created_at = models.DateTimeField("Дата визита", auto_now_add=True)

    class Meta:
        verbose_name = "Визит"
        verbose_name_plural = "Визиты"

    def __str__(self):
        return f"Visit of {self.customer.first_name} ({self.status}) - {self.created_at.strftime('%Y-%m-%d')}"

class CustomerWallet(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='wallets')
    wallet_id = models.UUIDField("iiko Wallet UUID", db_index=True)
    name = models.CharField("Название программы лояльности / кошелька", max_length=255)
    balance = models.DecimalField("Баланс баллов", max_digits=10, decimal_places=2, default=0.00)
    wallet_type = models.IntegerField("Тип кошелька", default=1)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Кошелек клиента"
        verbose_name_plural = "Кошельки клиентов"
        unique_together = ('customer', 'wallet_id')

    def __str__(self):
        return f"{self.name}: {self.balance} ({self.customer.first_name})"

class OnboardingVerificationCode(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='verification_codes')
    phone = models.CharField("Номер телефона", max_length=20, db_index=True)
    code = models.CharField("Код подтверждения", max_length=6)
    is_used = models.BooleanField("Использован", default=False)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Код подтверждения онбординга"
        verbose_name_plural = "Коды подтверждения онбординга"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.organization.name} - {self.phone}: {self.code} ({'Использован' if self.is_used else 'Активен'})"


class CustomerTrustedDevice(models.Model):
    """
    Trusted device token for web onboarding allowing zero-click access for 180 days.
    """
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='trusted_devices')
    token = models.CharField("Токен устройства", max_length=64, unique=True, db_index=True)
    device_info = models.CharField("Информация об устройстве", max_length=255, blank=True)
    ip_address = models.GenericIPAddressField("IP адрес", null=True, blank=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    last_used_at = models.DateTimeField("Последнее использование", auto_now=True)
    expires_at = models.DateTimeField("Истекает", db_index=True)

    class Meta:
        verbose_name = "Доверенное устройство клиента"
        verbose_name_plural = "Доверенные устройства клиентов"
        ordering = ['-last_used_at']

    def is_valid(self):
        from django.utils import timezone
        return self.expires_at > timezone.now()

    def extend_validity(self, days=180):
        from django.utils import timezone
        import datetime
        self.expires_at = timezone.now() + datetime.timedelta(days=days)
        self.save(update_fields=['expires_at', 'last_used_at'])

    def __str__(self):
        return f"{self.customer} - {self.device_info or 'Unknown'} (до {self.expires_at.strftime('%Y-%m-%d')})"


class AppleWalletDeviceRegistration(models.Model):
    """
    Device registrations for Apple Wallet dynamic pass updates (PassKit Web Service).
    When an iOS device adds a pass, it registers its deviceLibraryIdentifier and pushToken.
    """
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='apple_wallet_registrations')
    device_library_identifier = models.CharField("Device Library Identifier", max_length=255, db_index=True)
    push_token = models.CharField("APNs Push Token", max_length=255)
    pass_type_identifier = models.CharField("Pass Type ID", max_length=150, db_index=True)
    serial_number = models.CharField("Serial Number", max_length=150, db_index=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлен", auto_now=True)

    class Meta:
        verbose_name = "Регистрация устройства Apple Wallet"
        verbose_name_plural = "Регистрации устройств Apple Wallet"
        unique_together = ('device_library_identifier', 'pass_type_identifier', 'serial_number')
        indexes = [
            models.Index(fields=['pass_type_identifier', 'serial_number']),
            models.Index(fields=['device_library_identifier', 'pass_type_identifier']),
        ]

    def __str__(self):
        return f"{self.customer.organization.name} - {self.customer.first_name} ({self.device_library_identifier[:8]}...)"


class TerminalPaymentOtp(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='terminal_payment_otps')
    terminal = models.ForeignKey(PosTerminal, on_delete=models.SET_NULL, null=True, blank=True, related_name='payment_otps')
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name='terminal_otps')
    phone = models.CharField("Номер телефона гостя", max_length=20, db_index=True)
    code = models.CharField("4-значный код подтверждения", max_length=4)
    amount = models.DecimalField("Сумма к списанию", max_digits=10, decimal_places=2, default=0.00)
    order_id = models.CharField("ID заказа в iiko", max_length=100, blank=True, null=True)
    session_id = models.UUIDField("ID сессии проверки", default=uuid.uuid4, unique=True, db_index=True)
    channel = models.CharField("Канал первичной отправки", max_length=32, blank=True, default="")
    whatsapp_fallback_sent_at = models.DateTimeField("Время резервной отправки в WhatsApp", null=True, blank=True)
    is_verified = models.BooleanField("Подтвержден", default=False)
    attempts = models.PositiveIntegerField("Попыток ввода", default=0)
    expires_at = models.DateTimeField("Срок действия")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "OTP подтверждение оплаты бонусами"
        verbose_name_plural = "OTP подтверждения оплаты бонусами"
        ordering = ['-created_at']

    def __str__(self):
        return f"OTP {self.code} for {self.phone} ({self.organization.name}) - {'OK' if self.is_verified else 'Pending'}"


class WebTelegramAuthSession(models.Model):
    """
    Short-lived session for authenticating/onboarding a guest on /join/:slug
    via the organization's Telegram bot deep-link (?start=webauth_<token>) and request_contact.
    """
    STATUS_PENDING = 'pending'
    STATUS_AWAITING_CONTACT = 'awaiting_contact'
    STATUS_AWAITING_CONFIRM = 'awaiting_confirm'
    STATUS_NEEDS_DETAILS = 'needs_details'
    STATUS_COMPLETED = 'completed'
    STATUS_EXPIRED = 'expired'
    STATUS_CANCELLED = 'cancelled'

    STATUS_CHOICES = (
        (STATUS_PENDING, 'Ожидает запуска бота'),
        (STATUS_AWAITING_CONTACT, 'Ожидает номер телефона'),
        (STATUS_AWAITING_CONFIRM, 'Ожидает подтверждения входа'),
        (STATUS_NEEDS_DETAILS, 'Ожидает ввода данных'),
        (STATUS_COMPLETED, 'Завершена'),
        (STATUS_EXPIRED, 'Истекла'),
        (STATUS_CANCELLED, 'Отменена'),
    )

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='web_tg_auth_sessions')
    session_id = models.CharField("ID сессии (для браузера)", max_length=64, unique=True, db_index=True)
    start_token = models.CharField("Токен deep-link (/start)", max_length=32, unique=True, db_index=True)
    exchange_code = models.CharField("Одноразовый код возврата (?tg_auth=)", max_length=64, unique=True, null=True, blank=True, db_index=True)
    status = models.CharField("Статус", max_length=24, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    language = models.CharField("Язык", max_length=2, choices=Customer.LANGUAGE_CHOICES, default='kz')

    telegram_id = models.BigIntegerField("Telegram ID", null=True, blank=True, db_index=True)
    phone = models.CharField("Подтвержденный телефон", max_length=20, blank=True, null=True)
    tg_first_name = models.CharField("Имя из Telegram", max_length=150, blank=True, default='')
    tg_last_name = models.CharField("Фамилия из Telegram", max_length=150, blank=True, default='')
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name='web_tg_auth_sessions')
    is_existing_customer = models.BooleanField("Существующий клиент", default=False)
    is_consumed = models.BooleanField("Сессия использована", default=False)

    created_at = models.DateTimeField("Создана", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлена", auto_now=True)
    expires_at = models.DateTimeField("Истекает", db_index=True)

    class Meta:
        verbose_name = "Сессия веб-авторизации Telegram"
        verbose_name_plural = "Сессии веб-авторизации Telegram"
        ordering = ['-created_at']

    def is_expired(self):
        from django.utils import timezone
        return self.expires_at <= timezone.now()

    def __str__(self):
        return f"WebTgAuth {self.organization.slug} ({self.status}) - {self.phone or self.telegram_id or 'new'}"




