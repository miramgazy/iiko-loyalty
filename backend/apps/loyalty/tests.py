from django.test import TestCase
from rest_framework.test import APIClient, APITestCase
from rest_framework import status
from apps.core.models import Organization
from apps.loyalty.models import Customer
from apps.loyalty.views_utils import validate_tg_init_data
from unittest.mock import patch
import urllib.parse
import hmac
import hashlib
import json
import time
import datetime
from django.utils import timezone

from django.test import override_settings

@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
@patch('apps.loyalty.tasks.requests.post')
class LoyaltyTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        from django.core.cache import cache
        try:
            cache.clear()
        except Exception:
            pass
        self.organization = Organization.objects.create(
            name="Pizza Place",
            slug="pizza-place",
            tg_bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            tg_bot_username="pizza_bot",
            tma_name="loyalty"
        )

    def test_tg_init_data_validation(self, mock_post):
        bot_token = self.organization.tg_bot_token
        user_dict = {
            "id": 55555,
            "first_name": "Bob",
            "last_name": "Smith",
            "username": "bobsmith"
        }
        auth_date = int(time.time())
        
        params = {
            "auth_date": str(auth_date),
            "query_id": "AAH55555AAAAA",
            "user": json.dumps(user_dict)
        }
        
        sorted_params = sorted(params.items())
        data_check_string = "\n".join([f"{k}={v}" for k, v in sorted_params])
        
        secret_key = hmac.new(b"WebAppData", bot_token.encode('utf-8'), hashlib.sha256).digest()
        calculated_hash = hmac.new(secret_key, data_check_string.encode('utf-8'), hashlib.sha256).hexdigest()
        
        params["hash"] = calculated_hash
        init_data = urllib.parse.urlencode(params)
        
        extracted_user = validate_tg_init_data(init_data, bot_token)
        self.assertEqual(extracted_user["id"], 55555)
        self.assertEqual(extracted_user["first_name"], "Bob")

        res = self.client.post('/api/loyalty/tma/auth/', {
            'initData': init_data,
            'bot_username': 'pizza_bot'
        })
        self.assertEqual(res.status_code, 200)
        self.assertIn('access', res.data)
        self.assertEqual(res.data['customer']['phone'], None)
        self.assertEqual(res.data['customer']['is_onboarded'], False)

        customer = Customer.objects.get(telegram_id=55555)
        self.assertEqual(customer.first_name, "Bob")
        self.assertEqual(customer.last_name, "Smith")

    def test_iiko_webhook_deduplication(self, mock_post):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"ok": True}

        # Set organization iiko ID
        self.organization.iiko_organization_id = '03bf0000-6bec-ac1f-afb6-08deb71576ad'
        self.organization.save()

        # Pre-create customer to trigger telegram push sending
        Customer.objects.create(
            organization=self.organization,
            iiko_customer_id='03bf0000-6bec-ac1f-4a7b-08deb71de88a',
            telegram_id=99999,
            is_bot_subscribed=True
        )

        from apps.loyalty.models import IikoWebhookLog
        from apps.loyalty.tasks import process_iiko_webhook

        # Create two webhook logs with the same transactionId
        payload = {
            'transactionId': 'test-tx-123',
            'customerId': '03bf0000-6bec-ac1f-4a7b-08deb71de88a',
            'uocId': '03bf0000-6bec-ac1f-afb6-08deb71576ad',
            'balance': 100,
            'sum': 10
        }
        
        log1 = IikoWebhookLog.objects.create(
            organization_id=payload['uocId'],
            event_type='RefillWallet',
            payload=payload,
            status='PENDING'
        )
        
        log2 = IikoWebhookLog.objects.create(
            organization_id=payload['uocId'],
            event_type='RefillWallet',
            payload=payload,
            status='PENDING'
        )

        # Process first webhook
        mock_post.reset_mock()
        process_iiko_webhook(log1.id)
        log1.refresh_from_db()
        self.assertEqual(log1.status, 'SUCCESS')
        
        # Verify first one sent a message (mock_post called)
        mock_post.assert_called_once()
        
        # Reset mock
        mock_post.reset_mock()

        # Process second webhook (should be deduplicated)
        process_iiko_webhook(log2.id)
        log2.refresh_from_db()
        
        # Should be set to SUCCESS but deduplicated (no requests.post call)
        self.assertEqual(log2.status, 'SUCCESS')
        self.assertIn("Deduplicated", log2.error_message)
        mock_post.assert_not_called()

    @patch('apps.loyalty.tasks.sync_customer_to_iiko.delay')
    def test_iiko_non_wallet_webhooks(self, mock_sync_delay, mock_post):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"ok": True}

        # Set organization iiko ID
        self.organization.iiko_organization_id = '03bf0000-6bec-ac1f-afb6-08deb71576ad'
        self.organization.save()

        # Pre-create customer to trigger telegram push sending
        customer = Customer.objects.create(
            organization=self.organization,
            iiko_customer_id='03bf0000-6bec-ac1f-4a7b-08deb71de88a',
            telegram_id=99999,
            is_bot_subscribed=True,
            loyalty_balance=150
        )

        from apps.loyalty.models import IikoWebhookLog
        from apps.loyalty.tasks import process_iiko_webhook

        # 1. Test InclusionInProgram
        log_inclusion = IikoWebhookLog.objects.create(
            organization_id='03bf0000-6bec-ac1f-afb6-08deb71576ad',
            event_type='InclusionInProgram',
            payload={
                'customerId': '03bf0000-6bec-ac1f-4a7b-08deb71de88a',
                'uocId': '03bf0000-6bec-ac1f-afb6-08deb71576ad',
                'notificationType': 4
            },
            status='PENDING'
        )

        # Reset mocks right before calling webhook
        mock_post.reset_mock()
        mock_sync_delay.reset_mock()
        process_iiko_webhook(log_inclusion.id)
        
        # Verify balance remains unchanged (not set to 0)
        customer.refresh_from_db()
        self.assertEqual(customer.loyalty_balance, 150)
        # Verify sync was triggered
        mock_sync_delay.assert_called_once_with(customer.id, push=False)
        # Verify custom Telegram welcome message was sent
        mock_post.assert_called_once()
        self.assertIn("Добро пожаловать", mock_post.call_args[1]['json']['text'])

        # 2. Test MagnetCardChanged
        log_card = IikoWebhookLog.objects.create(
            organization_id='03bf0000-6bec-ac1f-afb6-08deb71576ad',
            event_type='MagnetCardChanged',
            payload={
                'customerId': '03bf0000-6bec-ac1f-4a7b-08deb71de88a',
                'uocId': '03bf0000-6bec-ac1f-afb6-08deb71576ad',
                'notificationType': 3,
                'number': '999888777'
            },
            status='PENDING'
        )

        # Reset mocks right before calling webhook
        mock_post.reset_mock()
        mock_sync_delay.reset_mock()
        process_iiko_webhook(log_card.id)
        
        customer.refresh_from_db()
        # Verify card number was updated in DB
        self.assertEqual(customer.iiko_card_number, '999888777')
        # Verify balance remains unchanged (not set to 0)
        self.assertEqual(customer.loyalty_balance, 150)
        # Verify sync was triggered
        mock_sync_delay.assert_called_once_with(customer.id, push=False)
        # Verify Telegram card issue message was sent
        mock_post.assert_called_once()
        self.assertIn("выпущена виртуальная карта лояльности", mock_post.call_args[1]['json']['text'])

        # 3. Test SimplePush
        log_push = IikoWebhookLog.objects.create(
            organization_id='03bf0000-6bec-ac1f-afb6-08deb71576ad',
            event_type='SimplePush',
            payload={
                'customerId': '03bf0000-6bec-ac1f-4a7b-08deb71de88a',
                'uocId': '03bf0000-6bec-ac1f-afb6-08deb71576ad',
                'notificationType': 5,
                'text': 'Hello from iiko push!'
            },
            status='PENDING'
        )

        # Reset mocks right before calling webhook
        mock_post.reset_mock()
        mock_sync_delay.reset_mock()
        process_iiko_webhook(log_push.id)

        customer.refresh_from_db()
        self.assertEqual(customer.loyalty_balance, 150)
        mock_sync_delay.assert_called_once_with(customer.id, push=False)
        # Verify exact SimplePush text was forwarded
        mock_post.assert_called_once()
        self.assertEqual(mock_post.call_args[1]['json']['text'], 'Hello from iiko push!')

    @patch('apps.loyalty.tasks.IikoLoyaltyService')
    def test_customer_wallets_sync_and_webhook(self, mock_service_class, mock_post):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {"ok": True}

        # Set organization iiko ID
        self.organization.iiko_organization_id = '03bf0000-6bec-ac1f-afb6-08deb71576ad'
        self.organization.save()

        # Create customer
        customer = Customer.objects.create(
            organization=self.organization,
            iiko_customer_id='03bf0000-6bec-ac1f-4a7b-08deb71de88a',
            telegram_id=99999,
            is_bot_subscribed=True,
            phone='+77779285899',
            loyalty_balance=0
        )

        # Mock the iiko service responses
        mock_service = mock_service_class.return_value
        mock_service.get_customer_info_by_id.return_value = {
            "id": str(customer.iiko_customer_id),
            "name": "Bob",
            "walletBalances": [
                {
                    "id": "11111111-2222-3333-4444-555555555555",
                    "name": "Накопительный",
                    "type": 1,
                    "balance": 120.0
                },
                {
                    "id": "66666666-7777-8888-9999-000000000000",
                    "name": "Подарочный",
                    "type": 1,
                    "balance": 50.0
                },
                {
                    "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "name": "Депозит",
                    "type": 2,
                    "balance": 1000.0
                }
            ]
        }

        # Call sync
        from apps.loyalty.tasks import sync_customer_to_iiko
        sync_customer_to_iiko(customer.id)

        customer.refresh_from_db()
        # Verify overall active balance is sum of type 1 wallets: 120 + 50 = 170
        self.assertEqual(customer.loyalty_balance, 170)

        # Verify all wallets created in DB
        from apps.loyalty.models import CustomerWallet
        self.assertEqual(CustomerWallet.objects.filter(customer=customer).count(), 3)
        
        w1 = CustomerWallet.objects.get(customer=customer, wallet_id="11111111-2222-3333-4444-555555555555")
        self.assertEqual(w1.name, "Накопительный")
        self.assertEqual(w1.balance, 120.0)

        w2 = CustomerWallet.objects.get(customer=customer, wallet_id="66666666-7777-8888-9999-000000000000")
        self.assertEqual(w2.name, "Подарочный")
        self.assertEqual(w2.balance, 50.0)

        # Test webhook updating a specific wallet
        from apps.loyalty.models import IikoWebhookLog
        from apps.loyalty.tasks import process_iiko_webhook

        log_refill = IikoWebhookLog.objects.create(
            organization_id='03bf0000-6bec-ac1f-afb6-08deb71576ad',
            event_type='RefillWallet',
            payload={
                'customerId': str(customer.iiko_customer_id),
                'uocId': '03bf0000-6bec-ac1f-afb6-08deb71576ad',
                'walletId': "11111111-2222-3333-4444-555555555555",
                'balance': 200.0, # changed from 120 to 200
                'sum': 80.0,
                'notificationType': 1
            },
            status='PENDING'
        )

        mock_post.reset_mock()
        process_iiko_webhook(log_refill.id)

        # Verify wallet 1 balance is updated
        w1.refresh_from_db()
        self.assertEqual(w1.balance, 200.0)

        # Verify overall customer balance is updated (200 + 50 = 250)
        customer.refresh_from_db()
        self.assertEqual(customer.loyalty_balance, 250)

        # Verify Telegram message was sent
        mock_post.assert_called_once()
        self.assertIn("Вам начислено 80.0", mock_post.call_args[1]['json']['text'])

from django.test import override_settings
from apps.loyalty.services import IikoAuthService
from unittest.mock import MagicMock

@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class IikoAuthServiceTests(TestCase):
    @patch('apps.loyalty.services.httpx.Client')
    def test_get_access_token_payload(self, mock_httpx_client):
        org = Organization.objects.create(
            name="Auth Test Org",
            slug="auth-test-org",
            iiko_api_login="test_api_key_123",
            iiko_app_id="test_app_id_456",
            iiko_client_secret="test_secret_789"
        )
        
        mock_response = MagicMock()
        mock_response.json.return_value = {"token": "fake_access_token_abc"}
        mock_response.raise_for_status = MagicMock()
        
        mock_client_instance = MagicMock()
        mock_client_instance.post.return_value = mock_response
        mock_httpx_client.return_value.__enter__.return_value = mock_client_instance

        auth_service = IikoAuthService(org)
        token = auth_service.get_access_token()
        
        self.assertEqual(token, "fake_access_token_abc")
        mock_client_instance.post.assert_called_once()
        call_args = mock_client_instance.post.call_args
        payload = call_args[1]['json']
        
        self.assertEqual(payload.get('apiLogin'), "test_api_key_123")
        self.assertEqual(payload.get('apiKey'), "test_api_key_123")
        self.assertEqual(payload.get('appId'), "test_app_id_456")
        self.assertEqual(payload.get('clientSecret'), "test_secret_789")

@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class IikoServerAuthServiceTests(TestCase):
    @patch('apps.loyalty.services.httpx.Client')
    def test_get_server_access_token_and_logout(self, mock_httpx_client):
        from apps.loyalty.services import IikoServerAuthService
        import hashlib
        
        org = Organization.objects.create(
            name="Server Auth Test Org",
            slug="server-auth-test-org",
            iiko_server_url="https://test-server.iiko.ru:443",
            iiko_server_login="admin",
            iiko_server_password="password123"
        )
        
        # Mock auth response
        mock_auth_response = MagicMock()
        mock_auth_response.status_code = 200
        mock_auth_response.text = "test_server_token_xyz\n"
        
        # Mock logout response
        mock_logout_response = MagicMock()
        mock_logout_response.status_code = 200
        mock_logout_response.text = "test_server_token_xyz"
        
        mock_client_instance = MagicMock()
        mock_client_instance.post.return_value = mock_auth_response
        mock_client_instance.get.return_value = mock_logout_response
        mock_httpx_client.return_value.__enter__.return_value = mock_client_instance

        auth_service = IikoServerAuthService(org)
        token = auth_service.get_access_token()
        
        self.assertEqual(token, "test_server_token_xyz")
        mock_client_instance.post.assert_called_once()
        
        # Verify SHA-1 hash is computed and sent in pass
        call_args = mock_client_instance.post.call_args
        params = call_args[1]['data']
        self.assertEqual(params.get('login'), "admin")
        self.assertEqual(params.get('pass'), hashlib.sha1(b"password123").hexdigest())

        # Test logout
        auth_service.logout()
        mock_client_instance.get.assert_called_once()
        logout_call_args = mock_client_instance.get.call_args
        logout_params = logout_call_args[1]['params']
        self.assertEqual(logout_params.get('key'), "test_server_token_xyz")

@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class OwnerDashboardTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.organization = Organization.objects.create(
            name="Owner Org",
            slug="owner-org",
            tg_bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            tg_bot_username="owner_bot"
        )

    def test_owner_dashboard_employee_owner(self):
        from apps.core.models import Employee
        from apps.loyalty.views_utils import get_tokens_for_customer
        
        customer = Customer.objects.create(
            organization=self.organization,
            telegram_id=88888,
            first_name="Owner",
            loyalty_balance=150.00
        )
        Employee.objects.create(
            organization=self.organization,
            first_name="Owner",
            telegram_id=88888,
            role='owner',
            is_active=True
        )
        tokens = get_tokens_for_customer(customer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        
        res = self.client.get('/api/loyalty/owner/dashboard/')
        self.assertEqual(res.status_code, 200)
        self.assertIn('used_today', res.data)
        self.assertIn('accumulated_points', res.data)
        self.assertEqual(res.data['total_users'], 1)
        self.assertIn('web_onboarding_users', res.data)
        self.assertIn('google_wallet_users', res.data)
        self.assertIn('apple_wallet_users', res.data)

    def test_owner_dashboard_user_org_manager(self):
        from apps.accounts.models import User, UserOrganization
        from apps.loyalty.views_utils import get_tokens_for_customer
        
        user = User.objects.create_user(username='orgmanager', email='org@example.com', telegram_id=77777)
        UserOrganization.objects.create(user=user, organization=self.organization, role=UserOrganization.ROLE_ORG_MANAGER)
        
        customer = Customer.objects.create(
            organization=self.organization,
            telegram_id=77777,
            first_name="ManagerCustomer"
        )
        tokens = get_tokens_for_customer(customer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        
        res = self.client.get('/api/loyalty/owner/dashboard/')
        self.assertEqual(res.status_code, 200)

    def test_owner_dashboard_regular_customer_denied(self):
        from apps.loyalty.views_utils import get_tokens_for_customer
        
        customer = Customer.objects.create(
            organization=self.organization,
            telegram_id=66666,
            first_name="Regular"
        )
        tokens = get_tokens_for_customer(customer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        
        res = self.client.get('/api/loyalty/owner/dashboard/')
        self.assertEqual(res.status_code, 403)


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class WabaWebhookIntegrationTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        try:
            cache.clear()
        except Exception:
            pass
        self.organization = Organization.objects.create(
            name="Pizza Place WABA",
            slug="pizza-place-waba",
            is_waba_enabled=True,
            waba_access_token="EAABtest_token_123",
            waba_business_account_id="waba_acc_111",
            waba_phone_number_id="phone_id_222",
            iiko_organization_id="03bf0000-6bec-ac1f-afb6-08deb71576ad"
        )

    @patch('apps.loyalty.tasks.sync_customer_to_iiko.delay')
    @patch('apps.core.services.waba_service.requests.post')
    def test_waba_webhook_dispatch_integration(self, mock_waba_post, mock_sync_delay):
        from apps.core.models import WabaTriggerRule, WabaMessageLog
        from apps.loyalty.models import IikoWebhookLog
        from apps.loyalty.tasks import process_iiko_webhook
        from unittest.mock import MagicMock

        # Mock WABA Meta API response
        mock_meta_res = MagicMock()
        mock_meta_res.status_code = 200
        mock_meta_res.json.return_value = {"messages": [{"id": "wamid.webhook_test_msg_123"}]}
        mock_waba_post.return_value = mock_meta_res

        # 1. Setup rules for auth_code and balance
        rule_auth = WabaTriggerRule.objects.create(
            organization=self.organization,
            name="Код авторизации",
            event_type="auth_code",
            is_enabled=True,
            template_name="verification_code",
            template_language="ru",
            parameter_mappings={
                "body": [{"param": "1", "source": "auth_code"}],
                "buttons": [{"index": "0", "source": "auth_code"}]
            }
        )

        rule_bal = WabaTriggerRule.objects.create(
            organization=self.organization,
            name="Изменение баланса",
            event_type="balance",
            is_enabled=True,
            template_name="balance_notice",
            template_language="ru",
            parameter_mappings={
                "header": [{"param": "1", "source": "restaurant_name"}],
                "body": [{"param": "1", "source": "balance_text_smart"}]
            }
        )

        # 2. Create customer
        customer = Customer.objects.create(
            organization=self.organization,
            iiko_customer_id="11111111-1111-1111-1111-111111111111",
            phone="+77071234567"
        )

        # 3. Trigger Auth Code webhook
        log_auth = IikoWebhookLog.objects.create(
            organization_id=self.organization.iiko_organization_id,
            event_type='SimplePush',
            payload={
                "uocId": self.organization.iiko_organization_id,
                "customerId": "11111111-1111-1111-1111-111111111111",
                "notificationType": 5,
                "text": "Код подтверждения: 852963"
            },
            status='PENDING'
        )

        process_iiko_webhook(log_auth.id)
        log_auth.refresh_from_db()
        self.assertEqual(log_auth.status, 'SUCCESS')

        # Check WabaMessageLog created for auth_code
        waba_auth_log = WabaMessageLog.objects.filter(rule=rule_auth).first()
        self.assertIsNotNone(waba_auth_log)
        self.assertEqual(waba_auth_log.status, WabaMessageLog.STATUS_SENT)
        self.assertEqual(waba_auth_log.phone, "+77071234567")
        self.assertEqual(waba_auth_log.waba_message_id, "wamid.webhook_test_msg_123")
        self.assertIn("852963", waba_auth_log.rendered_text)

        # 4. Trigger Balance update webhook
        log_bal = IikoWebhookLog.objects.create(
            organization_id=self.organization.iiko_organization_id,
            event_type='RefillWallet',
            payload={
                "uocId": self.organization.iiko_organization_id,
                "customerId": "11111111-1111-1111-1111-111111111111",
                "notificationType": 1,
                "sum": 300.0,
                "balance": 1800.0
            },
            status='PENDING'
        )

        process_iiko_webhook(log_bal.id)
        log_bal.refresh_from_db()
        self.assertEqual(log_bal.status, 'SUCCESS')

        # Check WabaMessageLog created for balance
        waba_bal_log = WabaMessageLog.objects.filter(rule=rule_bal).first()
        self.assertIsNotNone(waba_bal_log)
        self.assertEqual(waba_bal_log.status, WabaMessageLog.STATUS_SENT)
        self.assertEqual(waba_bal_log.phone, "+77071234567")
        self.assertIn("пополнен на: 300.0", waba_bal_log.rendered_text)

    @patch('apps.loyalty.tasks.process_iiko_webhook.delay')
    def test_iikocard_webhook_matches_uoc_id(self, mock_task_delay):
        """
        Verify that incoming webhook from iikoCard matches organization by uocId,
        even when organizationId has a different value (terminal/POS id).
        """
        webhook_data = [{
            "headers": {},
            "body": {
                "organizationId": "03650000-6bec-ac1f-ae4c-08db0063cbee",
                "uocId": str(self.organization.iiko_organization_id),
                "notificationType": 5,
                "customerId": "f8990000-6beb-ac1f-23ea-08ddaa9558ce",
                "phone": "+77759041722",
                "transactionType": "SimplePush",
                "text": "Тестовое push сообщение для клиента",
                "subscriptionPassword": None
            }
        }]

        url = "/api/v1/integrations/iiko/webhook/"
        import json
        response = self.client.post(url, data=json.dumps(webhook_data), content_type='application/json')
        self.assertEqual(response.status_code, 200)

        from apps.loyalty.models import IikoWebhookLog
        log = IikoWebhookLog.objects.filter(organization_id=self.organization.iiko_organization_id).order_by('-id').first()
        self.assertIsNotNone(log)
        self.assertEqual(log.status, 'PENDING')
        self.assertIsNone(log.error_message)
        mock_task_delay.assert_called_once_with(log.id)


class WebOnboardingTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name="Del Mar Resto",
            slug="del-mar",
            is_active=True,
            is_loyalty_enabled=True,
            is_web_onboarding_enabled=False,
            is_google_wallet_enabled=True,
            is_apple_wallet_enabled=True,
            tg_bot_username="delmar_bot",
            tma_name="app",
            branding={"design_color": "#4f46e5", "logo_url": "/media/logos/delmar.png"},
            web_onboarding_settings={
                "title_kz": "Del Mar картасы",
                "title_ru": "Карта Del Mar",
                "welcome_bonus_kz": "500 бонус",
                "welcome_bonus_ru": "500 бонусов"
            }
        )

    def test_waba_validation_onboarding_toggle(self):
        from apps.core.serializers import OrganizationSettingsSerializer
        from rest_framework.exceptions import ValidationError

        # 1. Organization without WABA configured
        serializer = OrganizationSettingsSerializer(
            instance=self.organization,
            data={"is_web_onboarding_enabled": True},
            partial=True
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("is_web_onboarding_enabled", serializer.errors)

        # 2. Configure WABA credentials
        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "EAAB_test_token"
        self.organization.waba_phone_number_id = "1029384756"
        self.organization.save()

        serializer = OrganizationSettingsSerializer(
            instance=self.organization,
            data={"is_web_onboarding_enabled": True},
            partial=True
        )
        self.assertTrue(serializer.is_valid())
        updated = serializer.save()
        self.assertTrue(updated.is_web_onboarding_enabled)

    def test_onboarding_info_endpoint(self):
        # When disabled -> 403
        res = self.client.get(f"/api/loyalty/public/onboarding/{self.organization.slug}/info/")
        self.assertEqual(res.status_code, 403)

        # Enable onboarding
        self.organization.is_web_onboarding_enabled = True
        self.organization.save()

        res = self.client.get(f"/api/loyalty/public/onboarding/{self.organization.slug}/info/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['organization_name'], "Del Mar Resto")
        self.assertEqual(res.data['settings']['title_kz'], "Del Mar картасы")

    def test_onboarding_check_phone_existing_skips_otp(self):
        self.organization.is_web_onboarding_enabled = True
        self.organization.save()

        customer = Customer.objects.create(
            organization=self.organization,
            phone="+77071112233",
            first_name="Марат",
            last_name="Алиев",
            loyalty_balance=1500.00,
            iiko_card_number="7788990011"
        )

        # 1. Existing customer on UNTRUSTED device: returns exists=True, is_trusted_device=False, masked_phone
        res = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/check-phone/",
            data={"phone": "+7 (707) 111-22-33"},
            content_type="application/json"
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data['exists'])
        self.assertFalse(res.data['is_trusted_device'])
        self.assertIn('masked_phone', res.data)
        self.assertNotIn('customer', res.data)

        # 2. Existing customer with TRUSTED device: returns is_trusted_device=True and customer details
        from apps.loyalty.models import CustomerTrustedDevice
        trusted_dev = CustomerTrustedDevice.objects.create(
            customer=customer,
            token="test_device_token_marat_12345",
            expires_at=timezone.now() + datetime.timedelta(days=180)
        )
        res_trusted = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/check-phone/",
            data={"phone": "+7 (707) 111-22-33", "device_token": trusted_dev.token},
            content_type="application/json"
        )
        self.assertEqual(res_trusted.status_code, 200)
        self.assertTrue(res_trusted.data['exists'])
        self.assertTrue(res_trusted.data['is_trusted_device'])
        self.assertEqual(res_trusted.data['customer']['first_name'], "Марат")
        self.assertEqual(res_trusted.data['customer']['balance'], 1500.00)

        # 3. Session endpoint test
        res_session = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/session/",
            data={"device_token": trusted_dev.token},
            content_type="application/json"
        )
        self.assertEqual(res_session.status_code, 200)
        self.assertTrue(res_session.data['authenticated'])
        self.assertEqual(res_session.data['customer']['first_name'], "Марат")

        # 4. Non-existing phone
        res_new = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/check-phone/",
            data={"phone": "87079998877"},
            content_type="application/json"
        )
        self.assertEqual(res_new.status_code, 200)
        self.assertFalse(res_new.data['exists'])

    @patch('apps.core.services.waba_service.dispatch_waba_notification')
    def test_onboarding_send_otp_and_verify(self, mock_dispatch):
        self.organization.is_web_onboarding_enabled = True
        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "EAAB_test_token"
        self.organization.waba_phone_number_id = "1029384756"
        self.organization.save()

        phone = "+77075554433"

        # 1. Send OTP
        res_otp = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/send-otp/",
            data={"phone": phone},
            content_type="application/json"
        )
        self.assertEqual(res_otp.status_code, 200)
        self.assertEqual(res_otp.data['status'], "sent")

        from apps.loyalty.models import OnboardingVerificationCode
        code_obj = OnboardingVerificationCode.objects.filter(organization=self.organization, phone=phone).first()
        self.assertIsNotNone(code_obj)
        self.assertFalse(code_obj.is_used)

        # 2. Rate limit test (resending immediately should return 429)
        res_limit = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/send-otp/",
            data={"phone": phone},
            content_type="application/json"
        )
        self.assertEqual(res_limit.status_code, 429)

        # 3. Verify OTP with invalid code -> 400
        res_bad = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/verify/",
            data={"phone": phone, "code": "0000", "first_name": "Данияр"},
            content_type="application/json"
        )
        self.assertEqual(res_bad.status_code, 400)

        # 4. Verify OTP with valid code -> creates customer with onboarding_source='web'
        res_ok = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/verify/",
            data={
                "phone": phone,
                "code": code_obj.code,
                "first_name": "Данияр",
                "last_name": "Қайратов",
                "language": "kz"
            },
            content_type="application/json"
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.data['status'], "success")

        code_obj.refresh_from_db()
        self.assertTrue(code_obj.is_used)

        customer = Customer.objects.get(organization=self.organization, phone=phone)
        self.assertEqual(customer.first_name, "Данияр")
        self.assertEqual(customer.last_name, "Қайратов")
        self.assertEqual(customer.onboarding_source, 'web')
        self.assertIsNotNone(customer.iiko_card_number)

    @patch('apps.loyalty.google_wallet_service.GoogleWalletService')
    def test_onboarding_wallet_actions(self, mock_wallet_cls):
        mock_service = MagicMock()
        mock_service.generate_google_wallet_link.return_value = "https://pay.google.com/gp/v/save/test_jwt_link"
        mock_wallet_cls.return_value = mock_service

        self.organization.is_web_onboarding_enabled = True
        self.organization.save()

        customer = Customer.objects.create(
            organization=self.organization,
            phone="+77073332211",
            first_name="Ерлан",
            onboarding_source='web'
        )

        # 1. Unauthenticated attempt without device_token -> 403 Forbidden
        res_unauth = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/wallet/",
            data={
                "customer_id": customer.id,
                "phone": customer.phone,
                "wallet_type": "google"
            },
            content_type="application/json"
        )
        self.assertEqual(res_unauth.status_code, 403)

        # Create trusted device for customer
        from apps.loyalty.models import CustomerTrustedDevice
        dev = CustomerTrustedDevice.objects.create(
            customer=customer,
            token="test_trusted_wallet_token_xyz999",
            expires_at=timezone.now() + datetime.timedelta(days=180)
        )

        # 2. Multi-tenant isolation test: another organization cannot use this device_token
        other_org = Organization.objects.create(
            name="Other Cafe",
            slug="other-cafe",
            is_web_onboarding_enabled=True,
            is_google_wallet_enabled=True
        )
        res_cross_org = self.client.post(
            f"/api/loyalty/public/onboarding/{other_org.slug}/wallet/",
            data={
                "device_token": dev.token,
                "wallet_type": "google"
            },
            content_type="application/json"
        )
        self.assertEqual(res_cross_org.status_code, 403)

        # 3. Google Wallet with valid device_token in correct organization -> 200
        res_g = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/wallet/",
            data={
                "device_token": dev.token,
                "wallet_type": "google"
            },
            content_type="application/json"
        )
        self.assertEqual(res_g.status_code, 200)
        self.assertIn("https://pay.google.com", res_g.data['url'])
        customer.refresh_from_db()
        self.assertEqual(customer.wallet_type, 'google')

        # 4. Apple Wallet with valid device_token in correct organization -> 200
        res_a = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/wallet/",
            data={
                "device_token": dev.token,
                "wallet_type": "apple"
            },
            content_type="application/json"
        )
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual(res_a.data['status'], "success")
        customer.refresh_from_db()
        self.assertEqual(customer.wallet_type, 'apple')

    @patch('apps.core.services.waba_service.dispatch_waba_notification')
    def test_onboarding_send_otp_no_whatsapp_error(self, mock_dispatch):
        """
        Verify that when Meta/WABA returns a not_on_whatsapp error (or subcode 131026),
        the endpoint returns 400 with error_code='NO_WHATSAPP' and deletes the generated code.
        """
        self.organization.is_web_onboarding_enabled = True
        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "EAAB_test_token"
        self.organization.waba_phone_number_id = "1029384756"
        self.organization.save()

        # Mock Meta returning error #131026
        mock_dispatch.return_value = [{
            "success": False,
            "not_on_whatsapp": True,
            "error_subcode": 131026,
            "error": "Номер не зарегистрирован в WhatsApp (Meta #131026)"
        }]

        phone = "+77019990011"
        res = self.client.post(
            f"/api/loyalty/public/onboarding/{self.organization.slug}/send-otp/",
            data={"phone": phone},
            content_type="application/json"
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data.get('error_code'), 'NO_WHATSAPP')
        self.assertIn("не зарегистрирован в WhatsApp", res.data.get('error'))

        # Verification code should be cleaned up
        from apps.loyalty.models import OnboardingVerificationCode
        self.assertFalse(OnboardingVerificationCode.objects.filter(phone=phone).exists())


class AppleWalletTests(TestCase):
    """
    Tests for Apple Wallet multi-tenant pass generation and unified card numbering.
    """
    def setUp(self):
        self.organization = Organization.objects.create(
            name="Del Mar Seafood",
            slug="del-mar-apple",
            is_active=True,
            is_apple_wallet_enabled=True,
            apple_pass_type_id="pass.kz.loyalty.test",
            apple_team_id="ABCDE12345",
            apple_wallet_settings={
                "background_color": "#0f172a",
                "foreground_color": "#ffffff",
                "label_color": "#94a3b8"
            }
        )
        self.customer = Customer.objects.create(
            organization=self.organization,
            first_name="Алихан",
            last_name="Нурланов",
            phone="+77015554433",
            loyalty_balance=1500.00,
            iiko_card_number="9988776655"
        )
        self.client = APIClient()

    def test_build_pass_json_multitenant_and_card_number(self):
        from apps.loyalty.apple_wallet_service import AppleWalletService
        service = AppleWalletService()

        pass_json = service.build_pass_json(self.customer)

        # 1. Multi-tenant checks
        self.assertEqual(pass_json['organizationName'], "Del Mar Seafood")
        self.assertEqual(pass_json['description'], "Карта лояльности Del Mar Seafood")
        self.assertEqual(pass_json['serialNumber'], f"del-mar-apple_{self.customer.id}")
        self.assertEqual(pass_json['passTypeIdentifier'], "pass.kz.loyalty.test")
        self.assertEqual(pass_json['teamIdentifier'], "ABCDE12345")
        self.assertEqual(pass_json['backgroundColor'], "rgb(15, 23, 42)")

        # 2. Unified card number check (default is Code128 barcode)
        self.assertEqual(pass_json['barcode']['format'], "PKBarcodeFormatCode128")
        self.assertEqual(pass_json['barcode']['message'], "9988776655")
        self.assertEqual(pass_json['barcode']['altText'], "9988776655")
        self.assertEqual(pass_json['barcodes'][0]['format'], "PKBarcodeFormatCode128")
        self.assertEqual(pass_json['barcodes'][0]['message'], "9988776655")
        self.assertEqual(pass_json['barcodes'][1]['format'], "PKBarcodeFormatQR")
        self.assertEqual(pass_json['barcodes'][1]['message'], "9988776655")

        # 2b. Test QR code mode
        self.organization.apple_wallet_settings['barcode_type'] = 'qr'
        self.organization.save(update_fields=['apple_wallet_settings'])
        pass_qr_json = service.build_pass_json(self.customer)
        self.assertEqual(pass_qr_json['barcode']['format'], "PKBarcodeFormatQR")
        self.assertEqual(pass_qr_json['barcodes'][0]['format'], "PKBarcodeFormatQR")
        self.assertEqual(pass_qr_json['barcodes'][1]['format'], "PKBarcodeFormatCode128")

        # 3. Field values check
        store_card = pass_json['storeCard']
        self.assertEqual(store_card['headerFields'][0]['value'], "1500")
        self.assertEqual(store_card['primaryFields'][0]['value'], "Алихан Нурланов")
        self.assertEqual(store_card['auxiliaryFields'][0]['value'], "9988776655")

    def test_create_pkpass_archive(self):
        import zipfile
        import json
        from apps.loyalty.apple_wallet_service import AppleWalletService
        service = AppleWalletService()

        pkpass_io = service.create_pkpass(self.customer)
        self.assertIsNotNone(pkpass_io)

        # Verify it is a valid zip archive
        with zipfile.ZipFile(pkpass_io, 'r') as zf:
            file_names = zf.namelist()
            self.assertIn("pass.json", file_names)
            self.assertIn("manifest.json", file_names)
            self.assertIn("signature", file_names)
            self.assertIn("icon.png", file_names)
            self.assertIn("logo.png", file_names)

            # Check manifest contents
            manifest_data = json.loads(zf.read("manifest.json").decode('utf-8'))
            self.assertIn("pass.json", manifest_data)
            self.assertIn("icon.png", manifest_data)

    def test_customer_wallet_apple_endpoint_tma(self):
        self.client.force_authenticate(user=self.customer)
        res = self.client.get('/api/loyalty/customer/wallet/apple/')

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['status'], "success")
        self.assertEqual(res.data['wallet_type'], "apple")
        self.assertEqual(res.data['card_number'], "9988776655")
        self.assertIn('/api/loyalty/public/passes/', res.data['url'])

        # Verify downloading the generated pass URL
        from urllib.parse import urlparse
        path = urlparse(res.data['url']).path or res.data['url']
        download_res = self.client.get(path)
        self.assertEqual(download_res.status_code, 200)
        self.assertEqual(download_res['Content-Type'], "application/vnd.apple.pkpass")
        self.assertIn("card_9988776655.pkpass", download_res['Content-Disposition'])

    def test_passkit_web_service_protocol(self):
        from apps.loyalty.apple_wallet_service import AppleWalletService
        from apps.loyalty.models import AppleWalletDeviceRegistration
        service = AppleWalletService()

        serial_number = f"del-mar-apple_{self.customer.id}"
        pass_type_id = "pass.kz.loyalty.test"
        device_id = "device_test_lib_id_123"
        auth_token = service.get_auth_token(self.customer)
        auth_header = f"ApplePass {auth_token}"

        reg_url = f"/api/loyalty/apple-wallet/v1/devices/{device_id}/registrations/{pass_type_id}/{serial_number}"

        # 1. Missing Authorization -> 401
        res = self.client.post(reg_url, data={"pushToken": "token123"}, format="json")
        self.assertEqual(res.status_code, 401)

        # 2. Invalid Authorization -> 401
        res = self.client.post(reg_url, data={"pushToken": "token123"}, format="json", HTTP_AUTHORIZATION="ApplePass wrong_token")
        self.assertEqual(res.status_code, 401)

        # 3. Valid Registration -> 201 Created
        res = self.client.post(reg_url, data={"pushToken": "push_token_abc"}, format="json", HTTP_AUTHORIZATION=auth_header)
        self.assertEqual(res.status_code, 201)
        self.assertTrue(AppleWalletDeviceRegistration.objects.filter(device_library_identifier=device_id).exists())

        # 4. Duplicate Registration -> 200 OK
        res = self.client.post(reg_url, data={"pushToken": "push_token_abc"}, format="json", HTTP_AUTHORIZATION=auth_header)
        self.assertEqual(res.status_code, 200)

        # 5. Query passes for device -> 200 OK
        passes_url = f"/api/loyalty/apple-wallet/v1/devices/{device_id}/passes/{pass_type_id}"
        res = self.client.get(passes_url)
        self.assertEqual(res.status_code, 200)
        self.assertIn(serial_number, res.data['serialNumbers'])

        # 6. Fetch pass detail -> 200 OK (.pkpass)
        detail_url = f"/api/loyalty/apple-wallet/v1/passes/{pass_type_id}/{serial_number}"
        res = self.client.get(detail_url, HTTP_AUTHORIZATION=auth_header)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], "application/vnd.apple.pkpass")

        # 7. Unregister device -> 200 OK
        res = self.client.delete(reg_url, HTTP_AUTHORIZATION=auth_header)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(AppleWalletDeviceRegistration.objects.filter(device_library_identifier=device_id).exists())

        # 8. Device log -> 200 OK
        log_url = "/api/loyalty/apple-wallet/v1/log"
        res = self.client.post(log_url, data={"logs": ["Test log message"]}, format="json")
        self.assertEqual(res.status_code, 200)


class TerminalPaymentOtpTests(APITestCase):
    def setUp(self):
        import uuid
        from django.contrib.auth import get_user_model
        User = get_user_model()
        self.superadmin = User.objects.create_user(
            username="admin_otp@test.com", email="admin_otp@test.com", password="password", is_staff=True
        )
        self.organization = Organization.objects.create(
            name="Burger Bar OTP",
            slug="burger-bar-otp",
            is_active=True,
            is_bonus_confirmation_enabled=True,
            terminal_secret="test_secret_123",
            tg_bot_token="bot123:token"
        )
        from apps.accounts.models import UserOrganization
        UserOrganization.objects.create(
            user=self.superadmin,
            organization=self.organization,
            role=UserOrganization.ROLE_SUPERADMIN
        )
        from apps.core.models import PosTerminal
        self.terminal = PosTerminal.objects.create(
            organization=self.organization,
            terminal_id=uuid.uuid4(),
            name="Касса 1",
            is_active=True
        )
        self.customer = Customer.objects.create(
            organization=self.organization,
            phone="+77011112233",
            first_name="Алексей",
            telegram_id=987654321,
            loyalty_balance=1000.0
        )

    def test_terminal_ping(self):
        url = "/api/loyalty/terminal/ping/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "terminal_name": "Касса 1 Обновленная",
            "plugin_version": "1.0.0",
            "iiko_version": "9.4.7",
            "ip_address": "192.168.1.10"
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data["is_active"])

        self.terminal.refresh_from_db()
        self.assertEqual(self.terminal.plugin_version, "1.0.0")
        self.assertEqual(self.terminal.plugin_status, "online")

    @patch("apps.loyalty.terminal_views.send_telegram_message")
    def test_request_code_and_verify_success(self, mock_tg):
        # 1. Request code
        url = "/api/loyalty/terminal/request-code/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "phone": "+77011112233",
            "amount": 500,
            "order_id": "order-123"
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["channel"], "telegram")
        session_id = res.data["session_id"]
        mock_tg.assert_called_once()

        # Find code in DB
        from apps.loyalty.models import TerminalPaymentOtp
        otp = TerminalPaymentOtp.objects.get(session_id=session_id)
        self.assertEqual(len(otp.code), 4)

        # 2. Verify wrong code
        v_url = "/api/loyalty/terminal/verify-code/"
        v_res_bad = self.client.post(v_url, {"session_id": session_id, "code": "0000"}, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(v_res_bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(v_res_bad.data["remaining_attempts"], 2)

        # 3. Verify correct code
        v_res = self.client.post(v_url, {"session_id": session_id, "code": otp.code}, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(v_res.status_code, status.HTTP_200_OK)
        self.assertTrue(v_res.data["verified"])

        otp.refresh_from_db()
        self.assertTrue(otp.is_verified)

    def test_blocked_when_terminal_deactivated(self):
        self.terminal.is_active = False
        self.terminal.save()

        url = "/api/loyalty/terminal/request-code/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "phone": "+77011112233",
            "amount": 500
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res.data["error_code"], "TERMINAL_NOT_ACTIVATED")

    def test_blocked_when_module_disabled(self):
        self.organization.is_bonus_confirmation_enabled = False
        self.organization.save()

        url = "/api/loyalty/terminal/request-code/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "phone": "+77011112233",
            "amount": 500
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res.data["error_code"], "MODULE_DISABLED")

    def test_superadmin_terminal_management(self):
        self.client.force_authenticate(user=self.superadmin)
        
        # 1. List terminals
        list_url = f"/api/core/superadmin/organizations/{self.organization.id}/terminals/"
        res = self.client.get(list_url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["summary"]["total"], 1)

        # 2. Toggle single terminal
        toggle_url = f"/api/core/superadmin/terminals/{self.terminal.id}/toggle/"
        t_res = self.client.patch(toggle_url)
        self.assertEqual(t_res.status_code, status.HTTP_200_OK)
        self.assertFalse(t_res.data["is_active"])

        # 3. Bulk toggle
        bulk_url = "/api/core/superadmin/terminals/bulk-toggle/"
        b_res = self.client.post(bulk_url, {"terminal_ids": [self.terminal.id], "is_active": True}, format='json')
        self.assertEqual(b_res.status_code, status.HTTP_200_OK)
        self.assertEqual(b_res.data["updated_count"], 1)

        self.terminal.refresh_from_db()
        self.assertTrue(self.terminal.is_active)

    @patch("apps.loyalty.services.IikoCloudIntegrationService.get_customer_info_by_phone")
    @patch("apps.core.services.waba_service.dispatch_waba_notification")
    def test_auto_import_customer_from_iikocard(self, mock_waba, mock_iiko):
        mock_iiko.return_value = {
            "id": "c1f7a6b2-3841-4c91-9e28-112233445566",
            "name": "Дамир",
            "surname": "Касымов",
            "phone": "+77099998877",
            "cards": [{"number": "10005555"}],
            "walletBalances": [{"id": "w1", "name": "Бонусы", "type": 1, "balance": 1200.0}]
        }
        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "token"
        self.organization.waba_phone_number_id = "phone_id"
        self.organization.save()
        mock_waba.return_value = [{"success": True, "message_id": "wamid123"}]

        url = "/api/loyalty/terminal/request-code/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "phone": "+77099998877",
            "amount": 300
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["channel"], "whatsapp")

        # Verify customer was created
        cust = Customer.objects.filter(organization=self.organization, phone="+77099998877").first()
        self.assertIsNotNone(cust)
        self.assertEqual(cust.first_name, "Дамир")
        self.assertEqual(cust.last_name, "Касымов")
        self.assertEqual(cust.iiko_card_number, "10005555")
        self.assertEqual(cust.loyalty_balance, 1200.0)

    @patch("apps.core.services.waba_service.dispatch_waba_notification")
    @patch("apps.core.services.sms_service.send_sms_otp")
    def test_cascade_to_smsc_when_not_on_whatsapp(self, mock_sms, mock_waba):
        mock_waba.return_value = [{"success": False, "is_not_on_whatsapp": True, "error": "Not on WhatsApp"}]
        mock_sms.return_value = {"success": True, "message_id": 999888}

        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "token"
        self.organization.waba_phone_number_id = "phone_id"
        self.organization.is_smsc_enabled = True
        self.organization.smsc_login = "test_login"
        self.organization.smsc_password = "test_password"
        self.organization.save()

        # Customer without telegram
        guest = Customer.objects.create(
            organization=self.organization,
            phone="+77022223344",
            first_name="Ернар",
            loyalty_balance=1000.0
        )

        url = "/api/loyalty/terminal/request-code/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "phone": "+77022223344",
            "amount": 200
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["channel"], "sms")
        mock_sms.assert_called_once()

    @patch("apps.core.services.waba_service.dispatch_waba_notification")
    def test_returns_no_whatsapp_error_when_smsc_disabled(self, mock_waba):
        mock_waba.return_value = [{"success": False, "is_not_on_whatsapp": True, "error": "User is not on WhatsApp"}]

        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "token"
        self.organization.waba_phone_number_id = "phone_id"
        self.organization.is_smsc_enabled = False
        self.organization.save()

        Customer.objects.create(
            organization=self.organization,
            phone="+77055554433",
            first_name="Мадина",
            loyalty_balance=1000.0
        )

        url = "/api/loyalty/terminal/request-code/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "phone": "+77055554433",
            "amount": 400
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data["error_code"], "NO_WHATSAPP")
        self.assertIn("нет WhatsApp", res.data["message"])

    def test_insufficient_balance_rejection(self):
        Customer.objects.create(
            organization=self.organization,
            phone="+77071112233",
            first_name="Асет",
            loyalty_balance=150.0
        )
        url = "/api/loyalty/terminal/request-code/"
        payload = {
            "terminal_id": str(self.terminal.terminal_id),
            "phone": "+77071112233",
            "amount": 500
        }
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data["error_code"], "INSUFFICIENT_BALANCE")
        self.assertEqual(res.data["balance"], 150.0)

    def test_terminal_customer_info_endpoint(self):
        Customer.objects.create(
            organization=self.organization,
            phone="+77077778899",
            first_name="Айбек",
            last_name="Нурланов",
            loyalty_balance=3500.0,
            iiko_card_number="888001"
        )
        url = "/api/loyalty/terminal/customer-info/"
        payload = {"phone": "+77077778899"}
        res = self.client.post(url, payload, HTTP_X_TERMINAL_SECRET="test_secret_123")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data["found"])
        self.assertEqual(res.data["name"], "Айбек Нурланов")
        self.assertEqual(res.data["balance"], 3500.0)
        self.assertEqual(res.data["card_number"], "888001")

    @patch("apps.loyalty.services.IikoCloudIntegrationService.add_virtual_card")
    def test_ensure_customer_card_generation_and_upload(self, mock_add_card):
        from apps.loyalty.utils import ensure_customer_card_in_iiko
        cust = Customer.objects.create(
            organization=self.organization,
            phone="+77088889900",
            first_name="Бауржан",
            iiko_customer_id="b7a6b2c1-3841-4c91-9e28-112233445566",
            iiko_card_number=None
        )
        card = ensure_customer_card_in_iiko(cust, guest_info={"cards": []})
        self.assertIsNotNone(card)
        self.assertTrue(len(card) >= 8)
        cust.refresh_from_db()
        self.assertEqual(cust.iiko_card_number, card)
        mock_add_card.assert_called_once_with(str(cust.iiko_customer_id), card)

    @patch("apps.core.services.custom_otp_service.requests.post")
    @patch("apps.loyalty.terminal_views.send_telegram_message")
    @patch("apps.core.services.waba_service.dispatch_waba_notification")
    @patch("apps.core.services.sms_service.send_sms_otp")
    def test_custom_otp_priority_channel_skips_other_channels_and_signs_payload(
        self, mock_sms, mock_waba, mock_tg, mock_post
    ):
        import hashlib
        import hmac
        import json as _json
        from unittest.mock import MagicMock

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = '{"success": true}'
        mock_resp.json.return_value = {"success": True}
        mock_post.return_value = mock_resp

        # Enable ALL channels including priority custom OTP
        self.organization.tg_bot_token = "tg_token_123"
        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "waba_tok"
        self.organization.waba_phone_number_id = "waba_phone"
        self.organization.is_smsc_enabled = True
        self.organization.smsc_login = "smsc_u"
        self.organization.smsc_password = "smsc_p"
        self.organization.is_custom_otp_enabled = True
        self.organization.custom_otp_channel_name = "Мобильное приложение"
        self.organization.custom_otp_webhook_url = "https://partner-app.example.com/api/otp"
        self.organization.custom_otp_token = "otp_super_secret_token"
        self.organization.custom_otp_extra_headers = {"X-App-Id": "mobile-v2"}
        self.organization.save()
        mock_post.reset_mock()

        Customer.objects.create(
            organization=self.organization,
            phone="+77019998877",
            telegram_id=123456789,
            first_name="Дамир",
            last_name="Алиев",
            iiko_card_number="CARD-7788",
            loyalty_balance=2500.0,
        )

        res = self.client.post(
            "/api/loyalty/terminal/request-code/",
            {
                "terminal_id": str(self.terminal.terminal_id),
                "phone": "+77019998877",
                "amount": 750,
                "order_id": "order-uuid-001",
            },
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["channel"], "custom")
        self.assertEqual(res.data["channel_label"], "Мобильное приложение")
        self.assertTrue(res.data["whatsapp_fallback_available"])

        # Other channels MUST NOT be invoked
        mock_tg.assert_not_called()
        mock_waba.assert_not_called()
        mock_sms.assert_not_called()
        mock_post.assert_called_once()

        # Verify outgoing payload and security headers
        call_args = mock_post.call_args
        self.assertEqual(call_args.args[0], "https://partner-app.example.com/api/otp")
        sent_headers = call_args.kwargs["headers"]
        raw_body = call_args.kwargs["data"]
        body = _json.loads(raw_body.decode("utf-8"))

        self.assertEqual(sent_headers["Authorization"], "Bearer otp_super_secret_token")
        self.assertEqual(sent_headers["X-OTP-Token"], "otp_super_secret_token")
        self.assertEqual(sent_headers["X-App-Id"], "mobile-v2")

        ts = sent_headers["X-OTP-Timestamp"]
        expected_sig = "sha256=" + hmac.new(
            b"otp_super_secret_token",
            f"{ts}.".encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(sent_headers["X-OTP-Signature"], expected_sig)

        self.assertEqual(body["event"], "bonus_payment_otp")
        self.assertFalse(body["is_test"])
        self.assertEqual(body["phone"], "+77019998877")
        self.assertEqual(body["card_number"], "CARD-7788")
        self.assertEqual(body["customer_name"], "Дамир Алиев")
        self.assertEqual(body["terminal_id"], str(self.terminal.terminal_id))
        self.assertEqual(body["amount"], 750.0)
        self.assertEqual(body["order_id"], "order-uuid-001")
        self.assertEqual(body["session_id"], res.data["session_id"])
        self.assertEqual(len(body["code"]), 4)
        self.assertIn("timestamp", body)

    @patch("apps.core.services.custom_otp_service.requests.post")
    @patch("apps.core.services.waba_service.dispatch_waba_notification")
    def test_custom_otp_failure_auto_fallbacks_to_whatsapp_when_waba_configured(self, mock_waba, mock_post):
        from unittest.mock import MagicMock

        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.text = '{"success": false, "error": "Нет push-токена клиента"}'
        mock_resp.json.return_value = {"success": False, "error": "Нет push-токена клиента"}
        mock_post.return_value = mock_resp
        mock_waba.return_value = [{"success": True}]

        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "waba_tok"
        self.organization.waba_phone_number_id = "waba_phone"
        self.organization.is_custom_otp_enabled = True
        self.organization.custom_otp_channel_name = "Мобильное приложение"
        self.organization.custom_otp_webhook_url = "https://partner-app.example.com/api/otp"
        self.organization.custom_otp_token = "otp_secret"
        self.organization.save()

        Customer.objects.create(
            organization=self.organization,
            phone="+77018887766",
            first_name="Алия",
            loyalty_balance=1000.0,
        )

        res = self.client.post(
            "/api/loyalty/terminal/request-code/",
            {"terminal_id": str(self.terminal.terminal_id), "phone": "+77018887766", "amount": 200},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["status"], "success")
        self.assertEqual(res.data["channel"], "whatsapp")
        self.assertEqual(res.data["channel_label"], "WhatsApp")
        self.assertFalse(res.data["whatsapp_fallback_available"])
        self.assertTrue(res.data["fallback_triggered"])
        self.assertIn("Нет push-токена клиента", res.data["fallback_reason"])
        mock_waba.assert_called_once()

        # Verify code sent to WABA actually verifies the OTP session
        sent_code = mock_waba.call_args.kwargs["actual_payload"]["auth_code"]
        res_verify = self.client.post(
            "/api/loyalty/terminal/verify-code/",
            {"session_id": res.data["session_id"], "code": sent_code},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res_verify.status_code, status.HTTP_200_OK)
        self.assertTrue(res_verify.data["verified"])

    @patch("apps.core.services.custom_otp_service.requests.post")
    def test_custom_otp_failure_returns_error_when_waba_not_configured(self, mock_post):
        from unittest.mock import MagicMock

        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.text = '{"success": false, "error": "Нет push-токена клиента"}'
        mock_resp.json.return_value = {"success": False, "error": "Нет push-токена клиента"}
        mock_post.return_value = mock_resp

        self.organization.is_waba_enabled = False
        self.organization.waba_access_token = ""
        self.organization.waba_phone_number_id = ""
        self.organization.is_custom_otp_enabled = True
        self.organization.custom_otp_webhook_url = "https://partner-app.example.com/api/otp"
        self.organization.custom_otp_token = "otp_secret"
        self.organization.save()

        Customer.objects.create(
            organization=self.organization,
            phone="+77018887765",
            first_name="Алия",
            loyalty_balance=1000.0,
        )

        res = self.client.post(
            "/api/loyalty/terminal/request-code/",
            {"terminal_id": str(self.terminal.terminal_id), "phone": "+77018887765", "amount": 200},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Нет push-токена клиента", res.data["message"])

    @patch("apps.core.services.custom_otp_service.requests.post")
    @patch("apps.core.services.waba_service.dispatch_waba_notification")
    def test_custom_otp_failure_and_waba_no_whatsapp_returns_combined_error(self, mock_waba, mock_post):
        from unittest.mock import MagicMock

        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = 'Internal Server Error'
        mock_resp.json.side_effect = ValueError("not json")
        mock_post.return_value = mock_resp
        mock_waba.return_value = [{"success": False, "is_not_on_whatsapp": True, "error": "not on whatsapp"}]

        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "waba_tok"
        self.organization.waba_phone_number_id = "waba_phone"
        self.organization.is_custom_otp_enabled = True
        self.organization.custom_otp_channel_name = "Push App"
        self.organization.custom_otp_webhook_url = "https://partner-app.example.com/api/otp"
        self.organization.custom_otp_token = "otp_secret"
        self.organization.save()

        Customer.objects.create(
            organization=self.organization,
            phone="+77018887764",
            first_name="Алия",
            loyalty_balance=1000.0,
        )

        res = self.client.post(
            "/api/loyalty/terminal/request-code/",
            {"terminal_id": str(self.terminal.terminal_id), "phone": "+77018887764", "amount": 200},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data["error_code"], "NO_WHATSAPP")
        self.assertIn("Push App", res.data["message"])
        self.assertIn("нет WhatsApp", res.data["message"])

    @patch("apps.core.services.waba_service.dispatch_waba_notification")
    def test_terminal_resend_whatsapp_fallback_sends_same_code_after_delay(self, mock_waba):
        from datetime import timedelta
        from django.utils import timezone
        from apps.loyalty.models import TerminalPaymentOtp

        mock_waba.return_value = [{"success": True}]

        self.organization.is_waba_enabled = True
        self.organization.waba_access_token = "waba_tok"
        self.organization.waba_phone_number_id = "waba_phone"
        self.organization.save()

        otp = TerminalPaymentOtp.objects.create(
            organization=self.organization,
            terminal=self.terminal,
            phone="+77013334455",
            code="5678",
            amount=300.0,
            channel="custom",
            expires_at=timezone.now() + timedelta(seconds=180),
        )

        # Immediately (<10s) -> TOO_EARLY
        res_early = self.client.post(
            "/api/loyalty/terminal/resend-whatsapp/",
            {"session_id": str(otp.session_id)},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res_early.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(res_early.data["error_code"], "TOO_EARLY")

        # Simulate 16 seconds elapsed
        TerminalPaymentOtp.objects.filter(pk=otp.pk).update(
            created_at=timezone.now() - timedelta(seconds=16)
        )

        res_ok = self.client.post(
            "/api/loyalty/terminal/resend-whatsapp/",
            {"session_id": str(otp.session_id)},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(res_ok.data["channel"], "whatsapp")
        mock_waba.assert_called_once()
        self.assertEqual(mock_waba.call_args.kwargs["actual_payload"]["auth_code"], "5678")

        # Second attempt -> ALREADY_RESENT
        res_dup = self.client.post(
            "/api/loyalty/terminal/resend-whatsapp/",
            {"session_id": str(otp.session_id)},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res_dup.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(res_dup.data["error_code"], "ALREADY_RESENT")

        # Original 4-digit code still verifies cleanly
        res_verify = self.client.post(
            "/api/loyalty/terminal/verify-code/",
            {"session_id": str(otp.session_id), "code": "5678"},
            HTTP_X_TERMINAL_SECRET="test_secret_123",
        )
        self.assertEqual(res_verify.status_code, status.HTTP_200_OK)
        self.assertTrue(res_verify.data["verified"])

    @patch("apps.core.services.custom_otp_service.requests.post")
    def test_custom_otp_admin_generate_token_test_and_doc_download(self, mock_post):
        from unittest.mock import MagicMock
        from django.contrib.auth import get_user_model
        from apps.accounts.models import UserOrganization

        User = get_user_model()
        manager = User.objects.create_user(username="otp_mgr", password="password123")
        UserOrganization.objects.create(
            user=manager,
            organization=self.organization,
            role=UserOrganization.ROLE_ORG_MANAGER,
        )
        self.client.force_authenticate(user=manager)

        # Doc download blocked before URL & token saved
        res_doc_fail = self.client.get(f"/api/core/organizations/{self.organization.id}/custom-otp/integration-doc/")
        self.assertEqual(res_doc_fail.status_code, status.HTTP_400_BAD_REQUEST)

        # Generate token
        res_tok = self.client.post(f"/api/core/organizations/{self.organization.id}/custom-otp/generate-token/")
        self.assertEqual(res_tok.status_code, status.HTTP_200_OK)
        generated_token = res_tok.data["token"]
        self.assertTrue(generated_token.startswith("otp_"))

        # Save webhook URL via settings PATCH
        res_patch = self.client.patch(
            f"/api/core/organizations/{self.organization.id}/settings/",
            {
                "is_custom_otp_enabled": True,
                "custom_otp_channel_name": "Push Приложение",
                "custom_otp_webhook_url": "https://partner.example.com/hooks/otp",
                "custom_otp_timeout_seconds": 6,
            },
            format="json",
        )
        self.assertEqual(res_patch.status_code, status.HTTP_200_OK)
        self.assertTrue(res_patch.data["has_custom_otp_credentials"])
        self.assertTrue(res_patch.data["is_custom_otp_configured"])
        self.assertEqual(res_patch.data["custom_otp_token"], "••••••••")

        # Download HTML & Markdown integration guides
        res_html = self.client.get(f"/api/core/organizations/{self.organization.id}/custom-otp/integration-doc/?doc_format=html")
        self.assertEqual(res_html.status_code, status.HTTP_200_OK)
        html_text = res_html.content.decode("utf-8")
        self.assertIn("https://partner.example.com/hooks/otp", html_text)
        self.assertIn(generated_token, html_text)
        self.assertIn("Push Приложение", html_text)

        res_md = self.client.get(f"/api/core/organizations/{self.organization.id}/custom-otp/integration-doc/?doc_format=md")
        self.assertEqual(res_md.status_code, status.HTTP_200_OK)
        md_text = res_md.content.decode("utf-8")
        self.assertIn(generated_token, md_text)
        self.assertIn("bonus_payment_otp", md_text)

        # Send test webhook
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = '{"success": true}'
        mock_resp.json.return_value = {"success": True}
        mock_post.return_value = mock_resp

        res_test = self.client.post(
            f"/api/core/organizations/{self.organization.id}/custom-otp/send-test/",
            {"phone": "+77012223344", "customer_name": "Тест", "card_number": "999111"},
            format="json",
        )
        self.assertEqual(res_test.status_code, status.HTTP_200_OK)
        self.assertEqual(res_test.data["status_code"], 200)
        self.assertTrue(res_test.data["sent_payload"]["is_test"])
        self.assertEqual(res_test.data["sent_payload"]["event"], "bonus_payment_otp_test")


class WebOnboardingTelegramAuthTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(
            name="Samal Cafe",
            slug="samal-cafe",
            tg_bot_token="987654:TEST_BOT_TOKEN",
            tg_bot_username="samal_loyalty_bot",
            is_web_onboarding_enabled=True,
            is_waba_enabled=False,
        )

    def test_info_returns_telegram_auth_enabled_by_default_when_bot_configured(self):
        res = self.client.get(f"/api/loyalty/public/onboarding/{self.org.slug}/info/")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["is_telegram_auth_enabled"])
        self.assertFalse(res.data["is_whatsapp_auth_enabled"])
        self.assertEqual(res.data["tg_bot_username"], "samal_loyalty_bot")

    def test_serializer_allows_web_onboarding_with_tg_bot_only(self):
        from apps.core.serializers import OrganizationSettingsSerializer
        org_no_waba = Organization.objects.create(
            name="TG Only Cafe",
            slug="tg-only-cafe",
            tg_bot_token="111222:TG_ONLY_TOKEN",
            tg_bot_username="tg_only_bot",
            is_waba_enabled=False,
            is_web_onboarding_enabled=False,
        )
        ser = OrganizationSettingsSerializer(
            instance=org_no_waba,
            data={"is_web_onboarding_enabled": True},
            partial=True,
        )
        self.assertTrue(ser.is_valid(), ser.errors)

        # If both channels are disabled, validation must fail
        ser_bad = OrganizationSettingsSerializer(
            instance=org_no_waba,
            data={
                "is_web_onboarding_enabled": True,
                "web_onboarding_settings": {"allow_telegram_auth": False, "allow_whatsapp_auth": False},
            },
            partial=True,
        )
        self.assertFalse(ser_bad.is_valid())
        self.assertIn("is_web_onboarding_enabled", ser_bad.errors)

    @patch('apps.loyalty.tasks.sync_customer_to_iiko.delay')
    @patch('apps.loyalty.views.send_telegram_message')
    def test_new_guest_full_telegram_web_onboarding_flow(self, mock_send_tg, mock_sync):
        from apps.loyalty.models import WebTelegramAuthSession

        # 1. Init session from web
        res_init = self.client.post(
            f"/api/loyalty/public/onboarding/{self.org.slug}/telegram/init/",
            {"language": "ru"},
            format="json",
        )
        self.assertEqual(res_init.status_code, 200)
        session_id = res_init.data["session_id"]
        deep_link = res_init.data["deep_link"]
        self.assertIn("https://t.me/samal_loyalty_bot?start=webauth_", deep_link)

        session = WebTelegramAuthSession.objects.get(session_id=session_id)
        self.assertEqual(session.status, WebTelegramAuthSession.STATUS_PENDING)

        webhook_url = f"/api/loyalty/webhook/{self.org.id}/{self.org.tg_bot_token}/"

        # 2. Bot receives /start webauth_<start_token>
        res_start = self.client.post(
            webhook_url,
            {
                "message": {
                    "chat": {"id": 555001},
                    "from": {"id": 555001, "first_name": "Айгерим", "last_name": "Ильясова"},
                    "text": f"/start webauth_{session.start_token}",
                }
            },
            format="json",
        )
        self.assertEqual(res_start.status_code, 200)
        session.refresh_from_db()
        self.assertEqual(session.status, WebTelegramAuthSession.STATUS_AWAITING_CONTACT)
        self.assertEqual(session.telegram_id, 555001)
        # Verify request_contact keyboard was sent
        _, kwargs = mock_send_tg.call_args
        self.assertTrue(kwargs["reply_markup"]["keyboard"][0][0]["request_contact"])

        # 3. Spoofed foreign contact (user_id != from.id) must be rejected
        res_spoof = self.client.post(
            webhook_url,
            {
                "message": {
                    "chat": {"id": 555001},
                    "from": {"id": 555001, "first_name": "Айгерим"},
                    "contact": {"user_id": 999999, "phone_number": "+77019999999"},
                }
            },
            format="json",
        )
        self.assertEqual(res_spoof.status_code, 200)
        self.assertEqual(res_spoof.data["status"], "invalid_contact_owner")
        session.refresh_from_db()
        self.assertEqual(session.status, WebTelegramAuthSession.STATUS_AWAITING_CONTACT)

        # 4. Valid own contact shared
        res_contact = self.client.post(
            webhook_url,
            {
                "message": {
                    "chat": {"id": 555001},
                    "from": {"id": 555001, "first_name": "Айгерим", "last_name": "Ильясова"},
                    "contact": {
                        "user_id": 555001,
                        "phone_number": "77771858667",
                        "first_name": "Айгерим",
                        "last_name": "Ильясова",
                    },
                }
            },
            format="json",
        )
        self.assertEqual(res_contact.status_code, 200)
        session.refresh_from_db()
        self.assertEqual(session.status, WebTelegramAuthSession.STATUS_NEEDS_DETAILS)
        self.assertEqual(session.phone, "+77771858667")

        # Phone & telegram_id are already persisted on Customer with onboarding_source='web_telegram'
        cust = Customer.objects.get(organization=self.org, phone="+77771858667")
        self.assertEqual(cust.telegram_id, 555001)
        self.assertEqual(cust.onboarding_source, "web_telegram")

        # 5. Web polls status -> receives needs_details with prefill
        res_status = self.client.get(
            f"/api/loyalty/public/onboarding/{self.org.slug}/telegram/status/{session_id}/"
        )
        self.assertEqual(res_status.status_code, 200)
        self.assertEqual(res_status.data["status"], "needs_details")
        self.assertEqual(res_status.data["prefill"]["phone"], "+77771858667")
        self.assertEqual(res_status.data["prefill"]["first_name"], "Айгерим")

        # 6. Complete without personal data consent -> 400
        res_no_consent = self.client.post(
            f"/api/loyalty/public/onboarding/{self.org.slug}/telegram/complete/",
            {
                "session_id": session_id,
                "first_name": "Айгерим",
                "birthday": "1996-05-15",
                "consent_accepted": False,
            },
            format="json",
        )
        self.assertEqual(res_no_consent.status_code, 400)

        # 7. Complete with consent -> issues card, 180-day device_token, syncs to iiko
        res_complete = self.client.post(
            f"/api/loyalty/public/onboarding/{self.org.slug}/telegram/complete/",
            {
                "session_id": session_id,
                "first_name": "Айгерим",
                "last_name": "Ильясова",
                "birthday": "1996-05-15",
                "language": "ru",
                "consent_accepted": True,
            },
            format="json",
        )
        self.assertEqual(res_complete.status_code, 200)
        self.assertEqual(res_complete.data["status"], "success")
        self.assertTrue(res_complete.data["device_token"])
        self.assertEqual(res_complete.data["customer"]["phone"], "+77771858667")
        self.assertTrue(res_complete.data["customer"]["card_number"])
        mock_sync.assert_called_once()

        cust.refresh_from_db()
        self.assertEqual(cust.onboarding_source, "web_telegram")
        self.assertEqual(str(cust.birthday), "1996-05-15")

    @patch('apps.loyalty.tasks.sync_customer_to_iiko.delay')
    @patch('apps.loyalty.views.answer_callback_query')
    @patch('apps.loyalty.views.send_telegram_message')
    def test_existing_guest_repeat_telegram_login_with_confirm_and_exchange(self, mock_send_tg, mock_answer_cb, mock_sync):
        from apps.loyalty.models import WebTelegramAuthSession

        existing = Customer.objects.create(
            organization=self.org,
            telegram_id=777002,
            phone="+77012223344",
            first_name="Марат",
            iiko_card_number="8844221100",
            onboarding_source="web_telegram",
        )

        res_init = self.client.post(
            f"/api/loyalty/public/onboarding/{self.org.slug}/telegram/init/",
            {"language": "ru"},
            format="json",
        )
        session = WebTelegramAuthSession.objects.get(session_id=res_init.data["session_id"])
        webhook_url = f"/api/loyalty/webhook/{self.org.id}/{self.org.tg_bot_token}/"

        # 1. /start -> awaiting_confirm with "✅ Войти" button
        res_start = self.client.post(
            webhook_url,
            {
                "message": {
                    "chat": {"id": 777002},
                    "from": {"id": 777002, "first_name": "Марат"},
                    "text": f"/start webauth_{session.start_token}",
                }
            },
            format="json",
        )
        self.assertEqual(res_start.status_code, 200)
        self.assertEqual(res_start.data["status"], "awaiting_confirm")

        # 2. User clicks "✅ Войти" callback
        res_cb = self.client.post(
            webhook_url,
            {
                "callback_query": {
                    "id": "cb_123",
                    "from": {"id": 777002, "first_name": "Марат"},
                    "data": f"webauth_confirm_{session.start_token}",
                }
            },
            format="json",
        )
        self.assertEqual(res_cb.status_code, 200)
        session.refresh_from_db()
        self.assertEqual(session.status, WebTelegramAuthSession.STATUS_COMPLETED)
        self.assertTrue(session.exchange_code)

        # 3. Exchange one-time code -> completed + device_token
        res_ex = self.client.post(
            f"/api/loyalty/public/onboarding/{self.org.slug}/telegram/exchange/",
            {"exchange_code": session.exchange_code},
            format="json",
        )
        self.assertEqual(res_ex.status_code, 200)
        self.assertEqual(res_ex.data["status"], "completed")
        self.assertTrue(res_ex.data["device_token"])
        self.assertEqual(res_ex.data["customer"]["id"], existing.id)

        # 4. Reusing the same exchange_code must fail
        res_ex2 = self.client.post(
            f"/api/loyalty/public/onboarding/{self.org.slug}/telegram/exchange/",
            {"exchange_code": session.exchange_code},
            format="json",
        )
        self.assertEqual(res_ex2.status_code, 400)










