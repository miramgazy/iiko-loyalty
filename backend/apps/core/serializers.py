from rest_framework import serializers
from django.contrib.auth import get_user_model
from django.utils.crypto import get_random_string
from apps.core.models import Organization, PosTerminal
from apps.accounts.models import UserOrganization

User = get_user_model()

class PosTerminalSerializer(serializers.ModelSerializer):
    plugin_status = serializers.CharField(read_only=True)

    class Meta:
        model = PosTerminal
        fields = [
            'id', 'terminal_id', 'name', 'group_name', 'ip_address',
            'plugin_version', 'iiko_version', 'is_active', 'last_seen_at',
            'plugin_status', 'created_at'
        ]
        read_only_fields = ['id', 'plugin_status', 'created_at']

class SuperAdminOrganizationSerializer(serializers.ModelSerializer):
    owner_email = serializers.EmailField(write_only=True, required=True)
    temp_password = serializers.CharField(read_only=True)
    active_terminals_count = serializers.SerializerMethodField()
    total_terminals_count = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = [
            'id', 'name', 'slug', 'is_active', 'created_at', 
            'owner_email', 'temp_password',
            'is_loyalty_enabled', 'is_analytics_enabled', 'is_ai_agent_enabled', 'is_invoices_enabled',
            'is_bonus_confirmation_enabled', 'terminal_secret', 'target_payment_type_name',
            'active_terminals_count', 'total_terminals_count'
        ]
        read_only_fields = ['id', 'created_at', 'temp_password', 'active_terminals_count', 'total_terminals_count']

    def get_active_terminals_count(self, obj):
        return obj.terminals.filter(is_active=True).count()

    def get_total_terminals_count(self, obj):
        return obj.terminals.count()

    def create(self, validated_data):
        owner_email = validated_data.pop('owner_email')
        
        # Create organization
        organization = Organization.objects.create(**validated_data)
        
        # Find or create owner user
        user, created = User.objects.get_or_create(
            email=owner_email,
            defaults={
                'username': owner_email,
                'is_staff': True
            }
        )
        
        temp_password = None
        if created:
            temp_password = get_random_string(length=12)
            user.set_password(temp_password)
            user.save()
        else:
            if not user.is_staff:
                user.is_staff = True
                user.save()
                
        # Link user to organization as OrgManager
        UserOrganization.objects.get_or_create(
            user=user,
            organization=organization,
            defaults={'role': UserOrganization.ROLE_ORG_MANAGER}
        )
        
        if temp_password:
            organization.temp_password = temp_password
            
        return organization

class OrganizationSettingsSerializer(serializers.ModelSerializer):
    is_waba_configured = serializers.BooleanField(read_only=True)
    is_smsc_configured = serializers.BooleanField(read_only=True)
    is_custom_otp_configured = serializers.BooleanField(read_only=True)
    has_custom_otp_credentials = serializers.BooleanField(read_only=True)
    is_tg_bot_configured = serializers.BooleanField(read_only=True)
    brand_color = serializers.CharField(read_only=True)

    class Meta:
        model = Organization
        fields = [
            'id', 'name', 'slug', 'address',
            'tg_bot_token', 'tg_bot_username', 'tma_name', 'tma_direct_link',
            'is_tg_bot_configured',
            'is_waba_enabled', 'waba_access_token', 'waba_business_account_id', 'waba_phone_number_id',
            'is_waba_configured',
            'is_smsc_enabled', 'smsc_login', 'smsc_password', 'smsc_sender', 'is_smsc_configured',
            'is_custom_otp_enabled', 'custom_otp_channel_name', 'custom_otp_webhook_url',
            'custom_otp_token', 'custom_otp_timeout_seconds', 'custom_otp_extra_headers',
            'is_custom_otp_configured', 'has_custom_otp_credentials',
            'iiko_integration_type', 'iiko_api_base_url', 'iiko_api_login', 'iiko_app_id', 'iiko_client_secret', 'iiko_organization_id', 'iiko_loyalty_program_id',
            'is_iiko_webhook_password_enabled', 'iiko_webhook_password',
            'iiko_server_url', 'iiko_server_login', 'iiko_server_password',
            'is_google_wallet_enabled', 'google_issuer_id', 'google_loyalty_class_id', 'google_wallet_settings',
            'is_apple_wallet_enabled', 'apple_pass_type_id', 'apple_team_id', 'apple_wallet_settings',
            'is_web_onboarding_enabled', 'web_onboarding_settings',
            'is_client_classification_enabled', 'client_classification_settings', 'brand_color',
            'branding', 'instagram_link', 'whatsapp_link',
            'is_loyalty_enabled', 'is_analytics_enabled', 'is_ai_agent_enabled', 'is_invoices_enabled',
            'default_store_id', 'default_store_name',
            'llm_provider', 'llm_model_name', 'llm_api_key', 'llm_system_prompt',
            'vision_llm_provider', 'vision_llm_model', 'vision_llm_api_key', 'vision_llm_base_url'
        ]
        read_only_fields = [
            'id', 'slug', 'is_waba_configured', 'is_tg_bot_configured', 'is_smsc_configured',
            'is_custom_otp_configured', 'has_custom_otp_credentials',
            'brand_color', 'is_loyalty_enabled', 'is_analytics_enabled',
            'is_ai_agent_enabled', 'is_invoices_enabled'
        ]

    def validate(self, attrs):
        is_onboarding = attrs.get('is_web_onboarding_enabled')
        if is_onboarding is None and self.instance:
            is_onboarding = self.instance.is_web_onboarding_enabled

        if is_onboarding:
            is_waba_enabled = attrs.get('is_waba_enabled') if 'is_waba_enabled' in attrs else (self.instance.is_waba_enabled if self.instance else False)
            waba_token = attrs.get('waba_access_token') if 'waba_access_token' in attrs else (self.instance.waba_access_token if self.instance else None)
            waba_phone_id = attrs.get('waba_phone_number_id') if 'waba_phone_number_id' in attrs else (self.instance.waba_phone_number_id if self.instance else None)

            if waba_token == '••••••••' and self.instance and self.instance.waba_access_token:
                waba_token = self.instance.waba_access_token

            tg_bot_token = attrs.get('tg_bot_token') if 'tg_bot_token' in attrs else (self.instance.tg_bot_token if self.instance else None)
            tg_bot_username = attrs.get('tg_bot_username') if 'tg_bot_username' in attrs else (self.instance.tg_bot_username if self.instance else None)
            if tg_bot_token == '••••••••' and self.instance and self.instance.tg_bot_token:
                tg_bot_token = self.instance.tg_bot_token

            onboarding_settings = attrs.get('web_onboarding_settings')
            if onboarding_settings is None and self.instance:
                onboarding_settings = self.instance.web_onboarding_settings or {}
            onboarding_settings = onboarding_settings or {}

            waba_ready = bool(is_waba_enabled and waba_token and waba_phone_id and onboarding_settings.get('allow_whatsapp_auth', True))
            tg_ready = bool(tg_bot_token and tg_bot_username and onboarding_settings.get('allow_telegram_auth', True))

            if not (waba_ready or tg_ready):
                raise serializers.ValidationError({
                    'is_web_onboarding_enabled': 'Для включения страницы онбординга необходимо настроить и включить хотя бы один канал авторизации: WhatsApp (WABA) или Telegram-бот.'
                })

        # Validate custom OTP webhook settings
        timeout_val = attrs.get('custom_otp_timeout_seconds')
        if timeout_val is not None and not (2 <= int(timeout_val) <= 9):
            raise serializers.ValidationError({
                'custom_otp_timeout_seconds': 'Таймаут должен быть от 2 до 9 секунд (чтобы укладываться в таймаут кассового плагина).'
            })

        webhook_url = attrs.get('custom_otp_webhook_url')
        if webhook_url:
            from apps.core.services.custom_otp_service import validate_webhook_url
            url_err = validate_webhook_url(webhook_url)
            if url_err:
                raise serializers.ValidationError({'custom_otp_webhook_url': url_err})

        extra_headers = attrs.get('custom_otp_extra_headers')
        if extra_headers is not None and not isinstance(extra_headers, dict):
            raise serializers.ValidationError({
                'custom_otp_extra_headers': 'Дополнительные заголовки должны быть JSON-объектом (ключ: значение).'
            })

        return super().validate(attrs)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Mask sensitive keys
        for field in ['waba_access_token', 'smsc_password', 'custom_otp_token', 'llm_api_key', 'vision_llm_api_key', 'iiko_api_login', 'iiko_app_id', 'iiko_client_secret', 'iiko_webhook_password', 'iiko_server_password']:
            if getattr(instance, field, None):
                data[field] = '••••••••'
            else:
                data[field] = ''
        return data

    def update(self, instance, validated_data):
        # Prevent overwriting with masked placeholders
        for field in ['waba_access_token', 'smsc_password', 'custom_otp_token', 'llm_api_key', 'vision_llm_api_key', 'iiko_api_login', 'iiko_app_id', 'iiko_client_secret', 'iiko_webhook_password', 'iiko_server_password']:
            if field in validated_data:
                val = validated_data[field]
                if val == '••••••••':
                    validated_data.pop(field)

        # Synchronize brand_color into web onboarding and wallet settings, leaving TMA branding independent
        if 'client_classification_settings' in validated_data:
            c_settings = validated_data['client_classification_settings'] or {}
            brand_color = c_settings.get('brand_color')
            if brand_color:
                # Sync into web_onboarding_settings
                onboarding = validated_data.get('web_onboarding_settings', instance.web_onboarding_settings or {})
                if isinstance(onboarding, dict):
                    onboarding = dict(onboarding)
                    onboarding['accent_color'] = brand_color
                    validated_data['web_onboarding_settings'] = onboarding

                # Sync into google_wallet_settings
                gw_settings = validated_data.get('google_wallet_settings', instance.google_wallet_settings or {})
                if isinstance(gw_settings, dict):
                    gw_settings = dict(gw_settings)
                    gw_settings['hex_background_color'] = brand_color
                    validated_data['google_wallet_settings'] = gw_settings

                # Sync into apple_wallet_settings
                aw_settings = validated_data.get('apple_wallet_settings', instance.apple_wallet_settings or {})
                if isinstance(aw_settings, dict):
                    aw_settings = dict(aw_settings)
                    aw_settings['background_color'] = brand_color
                    validated_data['apple_wallet_settings'] = aw_settings

        return super().update(instance, validated_data)


from apps.core.models import WabaTriggerRule, WabaMessageLog

class WabaTriggerRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = WabaTriggerRule
        fields = [
            'id', 'name', 'event_type', 'is_enabled',
            'template_name', 'template_language', 'parameter_mappings',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class WabaMessageLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = WabaMessageLog
        fields = [
            'id', 'phone', 'message_type', 'template_name', 'language',
            'parameters', 'rendered_text', 'waba_message_id', 'status',
            'error_message', 'created_at'
        ]
        read_only_fields = ['id', 'created_at']

from apps.core.models import Employee

class TmaEmployeeSerializer(serializers.ModelSerializer):
    is_active = serializers.BooleanField(default=True, required=False)
    can_upload_invoices = serializers.BooleanField(default=False, required=False)

    class Meta:
        model = Employee
        fields = ['id', 'first_name', 'last_name', 'telegram_id', 'role', 'can_upload_invoices', 'is_active']
        read_only_fields = ['id']
