import json
import re
import requests
from django.shortcuts import get_object_or_404
from django.db.models import Q, Count
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions, viewsets
from rest_framework import pagination as rest_framework_pagination
from rest_framework.decorators import action
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.models import Organization
from apps.core.utils import normalize_phone
from apps.loyalty.models import Customer, IikoWebhookLog, LoyaltyProgram, OnboardingVerificationCode, CustomerWallet, WebTelegramAuthSession
from apps.loyalty.serializers import CustomerSerializer, LoyaltyProgramSerializer
from apps.loyalty.utils import resolve_customer_tier
from apps.loyalty.views_utils import validate_tg_init_data, get_tokens_for_customer
from apps.accounts.permissions import IsOrgEmployee
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

class TmaAuthView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []


    def post(self, request, *args, **kwargs):
        init_data = request.data.get('initData')
        bot_username = request.data.get('bot_username')

        if not init_data:
            return Response(
                {"error": "initData is required"}, 
                status=status.HTTP_400_BAD_REQUEST
            )

        org = None
        user_data = None
        
        # 1. Try finding org by bot_username if provided
        if bot_username:
            if bot_username.startswith('@'):
                bot_username = bot_username[1:]
            try:
                org = Organization.objects.get(tg_bot_username=bot_username, is_active=True)
                user_data = validate_tg_init_data(init_data, org.tg_bot_token)
            except (Organization.DoesNotExist, ValueError):
                org = None
                user_data = None

        # 2. Fallback: try all active organizations to find matching signature
        if not org or not user_data:
            for active_org in Organization.objects.filter(is_active=True):
                if active_org.tg_bot_token:
                    try:
                        user_data = validate_tg_init_data(init_data, active_org.tg_bot_token)
                        org = active_org
                        break
                    except ValueError:
                        continue

        if not org or not user_data:
            return Response(
                {"error": "Could not validate Telegram signature or find matching organization"}, 
                status=status.HTTP_401_UNAUTHORIZED
            )

        # 3. Find or create Customer
        telegram_id = user_data.get('id')
        first_name = user_data.get('first_name', '')
        last_name = user_data.get('last_name', '')

        customer, created = Customer.objects.get_or_create(
            organization=org,
            telegram_id=telegram_id,
            defaults={
                'first_name': first_name,
                'last_name': last_name,
            }
        )

        if not created and (customer.first_name != first_name or customer.last_name != last_name):
            if not customer.is_onboarded:
                customer.first_name = first_name
                customer.last_name = last_name
                customer.save()

        # 4. Generate JWT tokens
        tokens = get_tokens_for_customer(customer)

        from apps.core.models import Employee
        from apps.accounts.models import UserOrganization, User
        employee = Employee.objects.filter(telegram_id=telegram_id, organization=org, is_active=True).first()
        is_employee = bool(employee)
        can_upload_invoices = False

        if employee:
            role = employee.role
            can_upload_invoices = bool(employee.can_upload_invoices and org.is_invoices_enabled)
        else:
            is_org_manager = UserOrganization.objects.filter(
                user__telegram_id=telegram_id,
                organization=org,
                role__in=[UserOrganization.ROLE_ORG_MANAGER, UserOrganization.ROLE_SUPERUSER, UserOrganization.ROLE_SUPERADMIN]
            ).exists()
            is_super = User.objects.filter(telegram_id=telegram_id, is_superuser=True).exists()
            if is_org_manager or is_super:
                role = 'owner'
                is_employee = True
                can_upload_invoices = bool(org.is_invoices_enabled)
            else:
                role = 'customer'

        return Response({
            "access": tokens["access"],
            "refresh": tokens["refresh"],
            "role": role,
            "is_employee": is_employee,
            "can_upload_invoices": can_upload_invoices,
            "employee": {
                "id": employee.id,
                "first_name": employee.first_name,
                "last_name": employee.last_name,
                "role": employee.role,
                "role_display": employee.get_role_display(),
                "can_upload_invoices": bool(employee.can_upload_invoices and org.is_invoices_enabled)
            } if employee else None,
            "organization": {
                "id": org.id,
                "slug": org.slug,
                "name": org.name,
                "brand_color": org.brand_color,
                "branding": org.branding,
                "is_invoices_enabled": org.is_invoices_enabled,
                "default_store_id": str(org.default_store_id) if org.default_store_id else None,
                "default_store_name": org.default_store_name,
                "is_client_classification_enabled": org.is_client_classification_enabled,
                "client_classification_settings": org.client_classification_settings,
                "is_google_wallet_enabled": org.is_google_wallet_enabled,
                "is_apple_wallet_enabled": org.is_apple_wallet_enabled,
                "instagram_link": org.instagram_link,
                "whatsapp_link": org.whatsapp_link
            },
            "customer": CustomerSerializer(customer).data
        }, status=status.HTTP_200_OK)

class CustomerMeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        if not isinstance(request.user, Customer):
            return Response({"error": "Unauthorized, not a Customer"}, status=status.HTTP_403_FORBIDDEN)
        
        serializer = CustomerSerializer(request.user)
        return Response(serializer.data)

    def patch(self, request, *args, **kwargs):
        if not isinstance(request.user, Customer):
            return Response({"error": "Unauthorized, not a Customer"}, status=status.HTTP_403_FORBIDDEN)
        
        serializer = CustomerSerializer(request.user, data=request.data, partial=True)
        if serializer.is_valid():
            customer = serializer.save()
            if customer.phone and not customer.iiko_card_number:
                from apps.loyalty.utils import generate_unique_card_number
                customer.iiko_card_number = generate_unique_card_number(customer.organization)
                customer.save(update_fields=['iiko_card_number'])

            from apps.loyalty.tasks import sync_customer_to_iiko
            sync_customer_to_iiko.delay(customer.id, push=True)
            
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

def merge_customers(primary: Customer, secondary: Customer) -> Customer:
    """
    Safely merges `secondary` customer into `primary` customer.
    Preserves cards, wallets, device registrations, and profile info without data loss.
    """
    if not primary or not secondary or primary.id == secondary.id:
        return primary

    # Priority: if secondary has Apple Wallet registrations/pass and primary does not, swap so the pass owner is primary
    sec_has_apple = secondary.apple_wallet_registrations.exists() or secondary.wallet_type == 'apple'
    pri_has_apple = primary.apple_wallet_registrations.exists() or primary.wallet_type == 'apple'
    if sec_has_apple and not pri_has_apple:
        primary, secondary = secondary, primary

    # Also if secondary has platform card number and primary doesn't, swap
    if secondary.iiko_card_number and not primary.iiko_card_number:
        primary, secondary = secondary, primary

    # Scalar fields
    if not primary.telegram_id and secondary.telegram_id:
        primary.telegram_id = secondary.telegram_id
    if secondary.is_bot_subscribed:
        primary.is_bot_subscribed = True
    if not primary.phone and secondary.phone:
        primary.phone = secondary.phone
    if not primary.wallet_type and secondary.wallet_type:
        primary.wallet_type = secondary.wallet_type
    if not primary.google_wallet_object_id and secondary.google_wallet_object_id:
        primary.google_wallet_object_id = secondary.google_wallet_object_id
    if not primary.wallet_barcode and secondary.wallet_barcode:
        primary.wallet_barcode = secondary.wallet_barcode
    if not primary.iiko_customer_id and secondary.iiko_customer_id:
        primary.iiko_customer_id = secondary.iiko_customer_id
    if not primary.iiko_card_number and secondary.iiko_card_number:
        primary.iiko_card_number = secondary.iiko_card_number
    if not primary.iiko_card_id and secondary.iiko_card_id:
        primary.iiko_card_id = secondary.iiko_card_id
    if not primary.iiko_categories and secondary.iiko_categories:
        primary.iiko_categories = secondary.iiko_categories
    if secondary.is_pushed_to_iiko and not primary.is_pushed_to_iiko:
        primary.is_pushed_to_iiko = True
        if not primary.pushed_to_iiko_at and secondary.pushed_to_iiko_at:
            primary.pushed_to_iiko_at = secondary.pushed_to_iiko_at
    if not primary.first_name and secondary.first_name:
        primary.first_name = secondary.first_name
    if not primary.last_name and secondary.last_name:
        primary.last_name = secondary.last_name
    if not primary.email and secondary.email:
        primary.email = secondary.email
    if not primary.birthday and secondary.birthday:
        primary.birthday = secondary.birthday
    if not primary.onboarding_source and secondary.onboarding_source:
        primary.onboarding_source = secondary.onboarding_source
    if not primary.loyalty_balance and secondary.loyalty_balance:
        primary.loyalty_balance = secondary.loyalty_balance

    # Re-point related objects
    secondary.apple_wallet_registrations.all().update(customer=primary)
    if hasattr(secondary, 'google_wallet_passes'):
        secondary.google_wallet_passes.all().update(customer=primary)
    if hasattr(secondary, 'wallets'):
        secondary.wallets.all().update(customer=primary)
    if hasattr(secondary, 'visits'):
        secondary.visits.all().update(customer=primary)
    if hasattr(secondary, 'trusted_devices'):
        secondary.trusted_devices.all().update(customer=primary)

    if primary.apple_wallet_registrations.exists():
        primary.wallet_type = 'apple'

    try:
        secondary.delete()
    except Exception as e:
        logger.warning(f"Failed to delete merged secondary customer {secondary.id}: {e}")

    primary.save()
    return primary


class CustomerPhoneUpdateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        if not isinstance(request.user, Customer):
            return Response({"error": "Unauthorized, not a Customer"}, status=status.HTTP_403_FORBIDDEN)
            
        phone_number = request.data.get('phone')
        if not phone_number:
            return Response({"error": "Phone number is required"}, status=status.HTTP_400_BAD_REQUEST)
            
        normalized_phone = normalize_phone(phone_number)
        
        customer = request.user
        org = customer.organization
        customer.phone = normalized_phone
        customer.save(update_fields=['phone'])
        
        existing_iiko_customer = Customer.objects.filter(
            organization=org,
            phone=normalized_phone
        ).exclude(id=customer.id).first()

        if existing_iiko_customer:
            customer = merge_customers(primary=existing_iiko_customer, secondary=customer)
        
        from apps.loyalty.tasks import sync_customer_to_iiko
        sync_customer_to_iiko.delay(customer.id, push=True)
        
        serializer = CustomerSerializer(customer)
        return Response(serializer.data)

class CustomerSyncView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        if not isinstance(request.user, Customer):
            return Response({"error": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)
            
        from apps.loyalty.tasks import sync_customer_to_iiko
        try:
            # Вызываем функцию напрямую для синхронного выполнения
            sync_customer_to_iiko(request.user.id, push=False)
            # Обновляем объект из БД
            request.user.refresh_from_db()
            serializer = CustomerSerializer(request.user)
            return Response(serializer.data)
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

class TmaWebhookView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request, org_id, bot_token, *args, **kwargs):
        org = get_object_or_404(Organization, id=org_id, is_active=True)
        if org.tg_bot_token != bot_token:
            return Response({"error": "Invalid token"}, status=status.HTTP_403_FORBIDDEN)

        data = request.data

        # 1. Handle Callback Query (Consent collection)
        callback_query = data.get('callback_query')
        if callback_query:
            callback_data = callback_query.get('data', '')
            callback_id = callback_query.get('id')
            from_user = callback_query.get('from', {})
            chat_id = from_user.get('id')

            if callback_data.startswith('consent_') and chat_id:
                parts = callback_data.split('_')
                if len(parts) == 3:
                    action = parts[1]  # 'yes' or 'no'
                    user_id = parts[2]  # customer database ID

                    try:
                        customer = Customer.objects.get(id=user_id, organization=org)
                        if action == 'yes':
                            customer.is_bot_subscribed = True
                            reply_text = "Благодарим за доверие!"
                        else:
                            customer.is_bot_subscribed = False
                            reply_text = "Хорошо, мы не будем беспокоить вас рассылками."
                        customer.save(update_fields=['is_bot_subscribed'])

                        tma_link = org.get_tma_link()
                        inline_keyboard = [
                            [{"text": "Вернуться в приложение", "url": tma_link}]
                        ] if tma_link else None

                        send_telegram_message(org.tg_bot_token, chat_id, reply_text, inline_keyboard)
                        answer_callback_query(org.tg_bot_token, callback_id)
                        return Response({"status": "success"}, status=status.HTTP_200_OK)
                    except Customer.DoesNotExist:
                        answer_callback_query(org.tg_bot_token, callback_id, "Пользователь не найден")
                        return Response({"error": "Customer not found"}, status=status.HTTP_404_NOT_FOUND)

            elif callback_data.startswith('webauth_confirm_') and chat_id:
                start_token = callback_data[len('webauth_confirm_'):].strip()
                web_session = WebTelegramAuthSession.objects.filter(
                    organization=org,
                    start_token=start_token,
                    status=WebTelegramAuthSession.STATUS_AWAITING_CONFIRM,
                    expires_at__gt=timezone.now()
                ).first()
                if not web_session or (web_session.telegram_id and web_session.telegram_id != chat_id):
                    answer_callback_query(
                        org.tg_bot_token,
                        callback_id,
                        "Ссылка устарела. Запросите вход на сайте снова."
                    )
                    return Response({"status": "expired"}, status=status.HTTP_200_OK)

                tg_first = (from_user.get('first_name') or web_session.tg_first_name or '').strip()
                tg_last = (from_user.get('last_name') or web_session.tg_last_name or '').strip()
                _finalize_web_tg_auth_session(
                    session=web_session,
                    org=org,
                    tg_user_id=chat_id,
                    raw_phone=web_session.phone,
                    tg_first_name=tg_first,
                    tg_last_name=tg_last,
                )
                _send_web_tg_auth_done_message(org, chat_id, web_session, remove_keyboard=False)
                confirm_toast = "Кіру расталды!" if web_session.language == 'kz' else "Вход подтверждён!"
                answer_callback_query(org.tg_bot_token, callback_id, confirm_toast)
                return Response({"status": "success"}, status=status.HTTP_200_OK)

            elif callback_data.startswith('create_order_') and chat_id:
                product_uuid = callback_data.replace('create_order_', '')
                from apps.inventory.models import ProductInventoryRule, PurchaseOrder, PurchaseOrderItem
                try:
                    rule = ProductInventoryRule.objects.get(organization=org, product_id=product_uuid)
                    order = PurchaseOrder.objects.create(
                        organization=org,
                        status='DRAFT'
                    )
                    qty = rule.max_stock - rule.min_stock
                    if qty <= 0:
                        qty = rule.max_stock
                    PurchaseOrderItem.objects.create(
                        purchase_order=order,
                        product_id=rule.product_id,
                        product_name=rule.product_name,
                        quantity=qty,
                        price=rule.target_price
                    )
                    reply_text = f"✅ Черновик заказа #{order.id} на товар <b>{rule.product_name}</b> (кол-во: {qty} ед.) успешно создан!\n\nВы можете утвердить его в панели управления в разделе 'Закупки'."
                    send_telegram_message(org.tg_bot_token, chat_id, reply_text)
                    answer_callback_query(org.tg_bot_token, callback_id, "Заказ сформирован!")
                    return Response({"status": "success"}, status=status.HTTP_200_OK)
                except Exception as e:
                    logger.error(f"Failed to create order from callback {callback_data}: {e}", exc_info=True)
                    answer_callback_query(org.tg_bot_token, callback_id, "Ошибка создания заказа")
                    return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        # 2. Handle message
        message = data.get('message')
        if not message:
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        chat_id = message.get('chat', {}).get('id')
        text = message.get('text', '').strip()

        if text == '/getmyid' and chat_id:
            reply_text = f"Ваш Telegram ID: <code>{chat_id}</code>"
            send_telegram_message(org.tg_bot_token, chat_id, reply_text)
            return Response({"status": "success"}, status=status.HTTP_200_OK)

        # Web onboarding Telegram deep-link: /start webauth_<start_token>
        if text.startswith('/start webauth_') and chat_id:
            start_token = text[len('/start webauth_'):].strip().split()[0]
            web_session = WebTelegramAuthSession.objects.filter(
                organization=org,
                start_token=start_token,
                status__in=[
                    WebTelegramAuthSession.STATUS_PENDING,
                    WebTelegramAuthSession.STATUS_AWAITING_CONTACT,
                    WebTelegramAuthSession.STATUS_AWAITING_CONFIRM,
                ],
                expires_at__gt=timezone.now()
            ).first()

            if not web_session:
                send_telegram_message(
                    org.tg_bot_token,
                    chat_id,
                    "Ссылка для входа устарела. Вернитесь на сайт и нажмите «Войти через Telegram» ещё раз."
                )
                return Response({"status": "expired"}, status=status.HTTP_200_OK)

            from_user = message.get('from', {})
            tg_user_id = from_user.get('id') or chat_id
            tg_first_name = (from_user.get('first_name') or '').strip()
            tg_last_name = (from_user.get('last_name') or '').strip()

            existing_tg_customer = Customer.objects.filter(
                organization=org,
                telegram_id=tg_user_id
            ).exclude(phone__isnull=True).exclude(phone='').first()

            if existing_tg_customer:
                web_session.telegram_id = tg_user_id
                web_session.phone = existing_tg_customer.phone
                web_session.tg_first_name = tg_first_name
                web_session.tg_last_name = tg_last_name
                web_session.customer = existing_tg_customer
                web_session.status = WebTelegramAuthSession.STATUS_AWAITING_CONFIRM
                web_session.save(update_fields=[
                    'telegram_id', 'phone', 'tg_first_name', 'tg_last_name',
                    'customer', 'status', 'updated_at'
                ])

                if web_session.language == 'kz':
                    prompt_text = f"<b>{org.name}</b> жүйесіне кіруді растау үшін төмендегі батырманы басыңыз:"
                    btn_label = "✅ Кіру"
                else:
                    prompt_text = f"Чтобы войти в <b>{org.name}</b>, нажмите кнопку ниже:"
                    btn_label = "✅ Войти"

                send_telegram_message(
                    org.tg_bot_token,
                    chat_id,
                    prompt_text,
                    inline_keyboard=[[{"text": btn_label, "callback_data": f"webauth_confirm_{web_session.start_token}"}]]
                )
                return Response({"status": "awaiting_confirm"}, status=status.HTTP_200_OK)

            # New guest or guest without phone: request verified phone contact
            web_session.telegram_id = tg_user_id
            web_session.tg_first_name = tg_first_name
            web_session.tg_last_name = tg_last_name
            web_session.status = WebTelegramAuthSession.STATUS_AWAITING_CONTACT
            web_session.save(update_fields=[
                'telegram_id', 'tg_first_name', 'tg_last_name', 'status', 'updated_at'
            ])

            if web_session.language == 'kz':
                prompt_text = (
                    f"<b>{org.name}</b> жүйесіне кіру үшін мобильді нөміріңізбен бөлісіңіз: "
                    f"енгізу жолының астындағы «📱 Нөмірмен бөлісу» батырмасын басыңыз.\n\n"
                    f"Егер батырма көрінбесе, енгізу жолының оң жағындағы пернетақта ⌨️ белгішесін басыңыз."
                )
                btn_label = "📱 Нөмірмен бөлісу"
            else:
                prompt_text = (
                    f"Чтобы войти в <b>{org.name}</b>, поделитесь своим мобильным номером: "
                    f"нажмите кнопку «📱 Поделиться номером» под полем ввода.\n\n"
                    f"Если кнопки не видно, нажмите значок клавиатуры ⌨️ справа в поле ввода."
                )
                btn_label = "📱 Поделиться номером"

            send_telegram_message(
                org.tg_bot_token,
                chat_id,
                prompt_text,
                reply_markup={
                    "keyboard": [[{"text": btn_label, "request_contact": True}]],
                    "resize_keyboard": True,
                    "one_time_keyboard": True,
                }
            )
            return Response({"status": "awaiting_contact"}, status=status.HTTP_200_OK)

        contact = message.get('contact')
        if not contact:
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        # Check if this contact belongs to an active Web Onboarding Telegram auth session
        sender_id = message.get('from', {}).get('id')
        active_web_session = None
        if sender_id:
            active_web_session = WebTelegramAuthSession.objects.filter(
                organization=org,
                telegram_id=sender_id,
                status=WebTelegramAuthSession.STATUS_AWAITING_CONTACT,
                expires_at__gt=timezone.now()
            ).order_by('-created_at').first()

        if active_web_session:
            contact_user_id = contact.get('user_id')
            phone_number = contact.get('phone_number')
            if not phone_number or contact_user_id != sender_id:
                warn_text = (
                    "Өтінеміз, басқа контактіні жібермей, төмендегі «📱 Нөмірмен бөлісу» батырмасы арқылы өз нөміріңізді жіберіңіз."
                    if active_web_session.language == 'kz'
                    else "Пожалуйста, отправьте именно свой номер телефона, нажав кнопку «📱 Поделиться номером» под полем ввода."
                )
                send_telegram_message(org.tg_bot_token, chat_id, warn_text)
                return Response({"status": "invalid_contact_owner"}, status=status.HTTP_200_OK)

            from_user = message.get('from', {})
            tg_first = (contact.get('first_name') or from_user.get('first_name') or active_web_session.tg_first_name or '').strip()
            tg_last = (contact.get('last_name') or from_user.get('last_name') or active_web_session.tg_last_name or '').strip()

            _finalize_web_tg_auth_session(
                session=active_web_session,
                org=org,
                tg_user_id=sender_id,
                raw_phone=phone_number,
                tg_first_name=tg_first,
                tg_last_name=tg_last,
            )
            _send_web_tg_auth_done_message(org, chat_id, active_web_session, remove_keyboard=True)
            return Response({"status": "success"}, status=status.HTTP_200_OK)

        tg_user_id = contact.get('user_id') or message.get('from', {}).get('id')
        phone_number = contact.get('phone_number')

        if not tg_user_id or not phone_number:
            return Response({"error": "Invalid contact data"}, status=status.HTTP_400_BAD_REQUEST)

        normalized_phone = normalize_phone(phone_number)

        try:
            customer = Customer.objects.get(organization=org, telegram_id=tg_user_id)
        except Customer.DoesNotExist:
            customer = Customer.objects.create(
                organization=org,
                telegram_id=tg_user_id,
                phone=normalized_phone
            )

        existing_iiko_customer = Customer.objects.filter(
            organization=org,
            phone=normalized_phone
        ).exclude(id=customer.id).first()

        if existing_iiko_customer:
            customer = merge_customers(primary=existing_iiko_customer, secondary=customer)
        else:
            customer.phone = normalized_phone
            customer.save(update_fields=['phone'])

        from apps.loyalty.tasks import sync_customer_to_iiko
        sync_customer_to_iiko.delay(customer.id, push=False)

        try:
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
                f"user_{customer.id}",
                {
                    "type": "user_update",
                    "message": {
                        "event": "phone_updated",
                        "phone": normalized_phone
                    }
                }
            )
        except Exception:
            pass

        tma_link = org.get_tma_link()
        if customer.language == 'kz':
            text = "Рақмет! Телефон нөміріңіз сәтті расталды. Енді адалдық бағдарламасына орала аласыз."
            btn_text = "Mini App ашу"
        else:
            text = "Спасибо! Ваш номер телефона успешно подтвержден. Теперь вы можете вернуться в приложение лояльности."
            btn_text = "Открыть Mini App"

        inline_keyboard = [
            [{"text": btn_text, "url": tma_link}]
        ] if tma_link else None

        send_telegram_message(org.tg_bot_token, tg_user_id, text, inline_keyboard)

        return Response({"status": "success"}, status=status.HTTP_200_OK)

def answer_callback_query(bot_token, callback_query_id, text=None):
    url = f"https://api.telegram.org/bot{bot_token}/answerCallbackQuery"
    payload = {
        "callback_query_id": callback_query_id
    }
    if text:
        payload["text"] = text
    try:
        requests.post(url, json=payload, timeout=5)
    except Exception:
        pass

def send_telegram_message(bot_token, chat_id, text, inline_keyboard=None, reply_markup=None):
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    elif inline_keyboard:
        payload["reply_markup"] = {"inline_keyboard": inline_keyboard}
    try:
        res = requests.post(url, json=payload, timeout=5)
        res.raise_for_status()
    except Exception:
        pass

class CustomerPagination(rest_framework_pagination.PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 50

class OrgCustomerViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for OrgManager/OrgAdmin to view and search customers of their organization.
    """
    serializer_class = CustomerSerializer
    permission_classes = [permissions.IsAuthenticated, IsOrgEmployee]
    pagination_class = CustomerPagination

    def get_queryset(self):
        org_id = self.kwargs.get('organization_id')
        queryset = Customer.objects.filter(organization_id=org_id).order_by('-created_at')
        
        search = self.request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(phone__icontains=search)
            )
        wallet_type = self.request.query_params.get('wallet_type', '').strip()
        if wallet_type:
            if wallet_type == 'apple':
                queryset = queryset.filter(Q(wallet_type='apple') | Q(apple_wallet_registrations__isnull=False)).distinct()
            elif wallet_type == 'google':
                queryset = queryset.filter(Q(wallet_type='google') | Q(google_wallet_object_id__isnull=False)).distinct()
            elif wallet_type == 'none':
                queryset = queryset.filter(
                    (Q(wallet_type__isnull=True) | Q(wallet_type='')) &
                    Q(apple_wallet_registrations__isnull=True) &
                    (Q(google_wallet_object_id__isnull=True) | Q(google_wallet_object_id=''))
                ).distinct()
            else:
                queryset = queryset.filter(wallet_type=wallet_type)
        return queryset

    @action(detail=False, methods=['get'], url_path='stats')
    def stats(self, request, organization_id=None):
        """Return aggregated statistics for all customers of the organization."""
        qs = Customer.objects.filter(organization_id=organization_id)
        has_apple = Q(wallet_type='apple') | Q(apple_wallet_registrations__isnull=False)
        has_google = (Q(wallet_type='google') | Q(google_wallet_object_id__isnull=False)) & ~has_apple
        metrics = qs.aggregate(
            total_count=Count('id'),
            with_telegram=Count('id', filter=Q(telegram_id__isnull=False)),
            with_phone=Count('id', filter=Q(phone__isnull=False) & ~Q(phone='')),
            synced_iiko=Count('id', filter=Q(is_pushed_to_iiko=True)),
            bot_subscribed=Count('id', filter=Q(is_bot_subscribed=True)),
            google_wallet=Count('id', filter=has_google, distinct=True),
            apple_wallet=Count('id', filter=has_apple, distinct=True),
            no_wallet=Count('id', filter=~has_apple & ~has_google, distinct=True),
        )
        return Response(metrics)

    @action(detail=False, methods=['post'], url_path='sync-all')
    def sync_all(self, request, organization_id=None):
        """Bulk sync active customers missing a real name from iiko."""
        customers = Customer.objects.filter(
            organization_id=organization_id,
            is_active=True
        ).filter(
            Q(iiko_customer_id__isnull=False) | (~Q(phone__isnull=True) & ~Q(phone=''))
        ).filter(
            Q(first_name__isnull=True) |
            Q(first_name='') |
            Q(first_name__iexact='guest') |
            Q(first_name__iexact='гость') |
            Q(phone__isnull=True) |
            Q(phone='') |
            Q(iiko_card_number__isnull=True) |
            Q(iiko_card_number='')
        )
        
        count = customers.count()
        if count == 0:
            return Response({"message": "Нет клиентов без имени для обновления из iiko", "count": 0})

        from apps.loyalty.tasks import sync_customer_to_iiko
        for c in customers:
            sync_customer_to_iiko.delay(c.id, push=False)

        return Response({
            "message": f"Запущена синхронизация {count} клиентов без имени с iiko",
            "count": count
        })

    @action(detail=False, methods=['post'], url_path='push-all-iiko')
    def push_all_iiko(self, request, organization_id=None):
        """Bulk push active customers with phone numbers who have not yet been pushed to iiko."""
        customers = Customer.objects.filter(
            organization_id=organization_id,
            is_active=True,
            is_pushed_to_iiko=False,
        ).exclude(phone__isnull=True).exclude(phone='')
        
        count = customers.count()
        if count == 0:
            return Response({"message": "Нет неотправленных клиентов для выгрузки в iiko", "count": 0})

        from apps.loyalty.utils import generate_unique_card_number
        from apps.loyalty.tasks import sync_customer_to_iiko

        for c in customers:
            if not c.iiko_card_number:
                c.iiko_card_number = generate_unique_card_number(c.organization)
                c.save(update_fields=['iiko_card_number'])
            sync_customer_to_iiko.delay(c.id, push=True)

        return Response({
            "message": f"Запущена выгрузка {count} клиентов в iiko",
            "count": count
        })

    @action(detail=True, methods=['post'], url_path='sync')
    def sync(self, request, organization_id=None, pk=None):
        """Manually sync a single customer with iiko by their phone number (pull changes from iiko)."""
        customer = get_object_or_404(Customer, pk=pk, organization_id=organization_id)
        if not customer.phone:
            return Response(
                {"error": "У клиента нет номера телефона для синхронизации с iiko"},
                status=status.HTTP_400_BAD_REQUEST
            )
        try:
            from apps.loyalty.tasks import sync_customer_to_iiko
            sync_customer_to_iiko(customer.id, push=False)
            customer.refresh_from_db()
            serializer = CustomerSerializer(customer)
            return Response(serializer.data)
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'], url_path='push-iiko')
    def push_iiko(self, request, organization_id=None, pk=None):
        """Force push a customer's data to iiko, assigning a card number if they don't have one."""
        customer = get_object_or_404(Customer, pk=pk, organization_id=organization_id)
        if not customer.phone:
            return Response(
                {"error": "У клиента нет номера телефона для регистрации в iiko"},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        if not customer.iiko_card_number:
            from apps.loyalty.utils import generate_unique_card_number
            customer.iiko_card_number = generate_unique_card_number(customer.organization)
            customer.save(update_fields=['iiko_card_number'])

        try:
            from apps.loyalty.tasks import sync_customer_to_iiko
            # push=True ensures create_or_update_customer is called even if they have iiko_customer_id,
            # but usually it's used when iiko_customer_id is missing or we want to force push data.
            sync_customer_to_iiko(customer.id, push=True)
            customer.refresh_from_db()
            serializer = CustomerSerializer(customer)
            return Response(serializer.data)
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

from apps.loyalty.google_wallet_service import GoogleWalletService

class CustomerGoogleWalletLinkView(APIView):
    """
    View for generating Google Wallet Save URL for the current Customer.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        customer = request.user
        if not isinstance(customer, Customer):
            return Response({"error": "Unauthorized, not a Customer"}, status=status.HTTP_403_FORBIDDEN)
            
        if not customer.is_onboarded:
            return Response({"error": "Вам необходимо подтвердить номер телефона"}, status=status.HTTP_400_BAD_REQUEST)
            
        if not customer.organization.is_google_wallet_enabled:
            return Response({"error": "Интеграция с Google Wallet отключена для этого заведения"}, status=status.HTTP_400_BAD_REQUEST)

        from apps.loyalty.utils import is_valid_name
        if not is_valid_name(customer.first_name, required=True) or not is_valid_name(customer.last_name, required=False):
            return Response({
                "error": "Пожалуйста, укажите ваши настоящие имя и фамилию в профиле",
                "code": "INVALID_NAME"
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            service = GoogleWalletService()
            balance_str = str(int(customer.loyalty_balance)) if customer.loyalty_balance == int(customer.loyalty_balance) else str(customer.loyalty_balance)
            url = service.generate_google_wallet_link(customer, f"{balance_str} ₸")
            if customer.wallet_type != 'google':
                customer.wallet_type = 'google'
                customer.save(update_fields=['wallet_type'])
            customer.refresh_from_db()
            return Response({
                "url": url,
                "card_number": customer.iiko_card_number
            })
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

class CustomerAppleWalletLinkView(APIView):
    """
    View for registering or requesting Apple Wallet card for the current Customer.
    Records wallet_type='apple' in the database.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        customer = request.user
        if not isinstance(customer, Customer):
            return Response({"error": "Unauthorized, not a Customer"}, status=status.HTTP_403_FORBIDDEN)

        if not customer.is_onboarded:
            return Response({"error": "Вам необходимо подтвердить номер телефона"}, status=status.HTTP_400_BAD_REQUEST)

        if not customer.organization.is_apple_wallet_enabled:
            return Response({"error": "Интеграция с Apple Wallet отключена заведением"}, status=status.HTTP_400_BAD_REQUEST)

        from apps.loyalty.utils import is_valid_name
        if not is_valid_name(customer.first_name, required=True) or not is_valid_name(customer.last_name, required=False):
            return Response({
                "error": "Пожалуйста, укажите ваши настоящие имя и фамилию в профиле",
                "code": "INVALID_NAME"
            }, status=status.HTTP_400_BAD_REQUEST)

        # Ensure customer has an iiko_card_number
        if not customer.iiko_card_number:
            from apps.loyalty.utils import generate_unique_card_number
            customer.iiko_card_number = generate_unique_card_number(customer.organization)
            customer.save(update_fields=['iiko_card_number'])

        if customer.wallet_type != 'apple':
            customer.wallet_type = 'apple'
            customer.save(update_fields=['wallet_type'])

        from apps.loyalty.apple_wallet_service import AppleWalletService
        service = AppleWalletService()
        url = service.get_pass_download_url(customer)

        return Response({
            "status": "success",
            "wallet_type": "apple",
            "url": url,
            "card_number": customer.iiko_card_number,
            "message": "Apple Wallet выбран для программы лояльности"
        })

    def post(self, request, *args, **kwargs):
        return self.get(request, *args, **kwargs)

class IikoWebhookView(APIView):
    """
    Webhook receiver for iiko Cloud events.
    """
    permission_classes = [permissions.AllowAny]
    authentication_classes = []


    def post(self, request, *args, **kwargs):
        data = request.data
        if not data:
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        payloads = data if isinstance(data, list) else [data]

        for payload in payloads:
            actual_payload = payload.get('body', payload) if isinstance(payload, dict) else payload
            
            # Extract uoc ID
            uoc_id_str = None
            if isinstance(actual_payload, dict):
                uoc_id_str = actual_payload.get('uocId')

            # Create log right away to capture the request
            log = IikoWebhookLog.objects.create(
                organization_id=uoc_id_str or None,
                event_type=actual_payload.get('transactionType', 'Unknown') if isinstance(actual_payload, dict) else 'Unknown',
                payload=payload,
                status='FAILED'
            )

            if not isinstance(actual_payload, dict):
                log.error_message = "Payload body is not a JSON object"
                log.save()
                continue

            # Check execution mode (test events from iiko)
            execution_mode = None
            if isinstance(payload, dict):
                execution_mode = payload.get('executionMode')
            if not execution_mode and isinstance(actual_payload, dict):
                execution_mode = actual_payload.get('executionMode')

            if execution_mode == 'test':
                log.status = 'SUCCESS'
                log.error_message = "Test execution mode. Ignored."
                log.save()
                continue

            if not uoc_id_str:
                log.error_message = "Missing uocId in payload"
                log.save()
                continue

            # Lookup organization by uocId
            org = None
            try:
                org = Organization.objects.get(iiko_organization_id=uoc_id_str, is_active=True)
            except Exception:
                pass

            if not org:
                log.error_message = f"Organization not found for uocId: '{uoc_id_str}'"
                log.save()
                continue

            if org.is_iiko_webhook_password_enabled:
                expected_password = org.iiko_webhook_password or ""
                provided_password = actual_payload.get('subscriptionPassword', "")
                if provided_password != expected_password:
                    log.error_message = "Invalid subscription password"
                    log.save()
                    return Response({"error": "Invalid subscription password"}, status=status.HTTP_403_FORBIDDEN)
            
            # If all checks pass, set status to PENDING and process
            log.status = 'PENDING'
            log.error_message = None
            log.save()
            
            from apps.loyalty.tasks import process_iiko_webhook
            process_iiko_webhook.delay(log.id)

        return Response({"status": "ok"}, status=status.HTTP_200_OK)

class LoyaltyProgramViewSet(viewsets.ModelViewSet):
    serializer_class = LoyaltyProgramSerializer

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated()]
        return [permissions.IsAuthenticated(), IsOrgEmployee()]

    def get_queryset(self):
        org_id = self.kwargs.get('organization_id')
        return LoyaltyProgram.objects.filter(organization_id=org_id).order_by('-created_at')

    def perform_create(self, serializer):
        org_id = self.kwargs.get('organization_id')
        org = get_object_or_404(Organization, id=org_id)
        serializer.save(organization=org)

from apps.accounts.permissions import IsOwner
from django.utils import timezone
from django.db.models import Sum

class OwnerDashboardView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsOwner]

    def get(self, request, *args, **kwargs):
        from apps.core.models import Employee
        from apps.loyalty.models import Visit, CustomerWallet, Customer
        from apps.accounts.models import UserOrganization

        org = getattr(request.user, 'organization', None)

        if not org and getattr(request.user, 'telegram_id', None):
            emp = Employee.objects.filter(telegram_id=request.user.telegram_id, role='owner', is_active=True).first()
            if emp:
                org = emp.organization

        if not org:
            if hasattr(request.user, 'memberships'):
                user_org = request.user.memberships.first()
                if user_org:
                    org = user_org.organization
            elif getattr(request.user, 'telegram_id', None):
                user_org = UserOrganization.objects.filter(user__telegram_id=request.user.telegram_id).first()
                if user_org:
                    org = user_org.organization

        if not org:
            return Response({"error": "Organization not found for owner"}, status=status.HTTP_404_NOT_FOUND)
        
        today = timezone.localdate()
        
        # Unique customers visited today
        used_today = Visit.objects.filter(
            customer__organization=org,
            status__in=['completed', 'confirmed'],
            created_at__date=today
        ).values('customer').distinct().count()
        
        # Accumulated points
        accumulated_points = Customer.objects.filter(organization=org).aggregate(
            total=Sum('loyalty_balance')
        )['total'] or 0.00
        
        # Total users
        total_users = Customer.objects.filter(organization=org).count()
        
        # Telegram users
        telegram_users = Customer.objects.filter(organization=org, telegram_id__isnull=False).count()
        
        # New registrations today
        new_registrations_today = Customer.objects.filter(organization=org, created_at__date=today).count()
        
        # Web onboarding users (both WhatsApp and Telegram web flows)
        web_onboarding_users = Customer.objects.filter(
            organization=org,
            onboarding_source__in=['web', 'web_telegram']
        ).count()

        # Google Wallet users
        google_wallet_users = Customer.objects.filter(
            organization=org
        ).filter(Q(wallet_type='google') | Q(google_wallet_object_id__isnull=False)).count()

        # Apple Wallet users
        apple_wallet_users = Customer.objects.filter(
            organization=org,
            wallet_type='apple'
        ).count()

        return Response({
            "used_today": used_today,
            "accumulated_points": accumulated_points,
            "total_users": total_users,
            "telegram_users": telegram_users,
            "new_registrations_today": new_registrations_today,
            "web_onboarding_users": web_onboarding_users,
            "google_wallet_users": google_wallet_users,
            "apple_wallet_users": apple_wallet_users,
        })


import datetime
import logging
logger = logging.getLogger(__name__)

class WebOnboardingInfoView(APIView):
    """
    Public view providing branding and configuration for an organization's onboarding landing page.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org:
            return Response({"error": "Заведение не найдено"}, status=status.HTTP_404_NOT_FOUND)

        if not org.is_web_onboarding_enabled:
            return Response({
                "error": "Страница онбординга отключена",
                "is_web_onboarding_enabled": False
            }, status=status.HTTP_403_FORBIDDEN)

        branding = org.branding or {}
        onboarding_settings = org.web_onboarding_settings or {}
        programs = LoyaltyProgram.objects.filter(organization=org).values(
            'id', 'title', 'title_kz', 'description', 'description_kz'
        )

        branding = org.branding or {}
        onboarding_settings = org.web_onboarding_settings or {}
        brand_color = org.brand_color

        return Response({
            "organization_name": org.name,
            "slug": org.slug,
            "is_web_onboarding_enabled": org.is_web_onboarding_enabled,
            "is_waba_configured": org.is_waba_configured,
            "is_tg_bot_configured": org.is_tg_bot_configured,
            "is_whatsapp_auth_enabled": org.is_web_whatsapp_auth_enabled,
            "is_telegram_auth_enabled": org.is_web_telegram_auth_enabled,
            "tg_bot_username": org.tg_bot_username or "",
            "is_google_wallet_enabled": org.is_google_wallet_enabled,
            "is_apple_wallet_enabled": org.is_apple_wallet_enabled,
            "tma_link": org.get_tma_link(),
            "brand_color": brand_color,
            "is_client_classification_enabled": org.is_client_classification_enabled,
            "client_classification_settings": org.client_classification_settings,
            "branding": {
                "logo_url": branding.get('logo_url', ''),
                "design_color": branding.get('design_color') or brand_color,
            },
            "settings": {
                "banner_url": onboarding_settings.get('banner_url', ''),
                "accent_color": brand_color,
                "title_kz": onboarding_settings.get('title_kz', 'Лоялдық картасын алыңыз'),
                "title_ru": onboarding_settings.get('title_ru', 'Получите карту лояльности'),
                "subtitle_kz": onboarding_settings.get('subtitle_kz', 'Тіркеліп, әрбір тапсырыстан бонустар жинаңыз!'),
                "subtitle_ru": onboarding_settings.get('subtitle_ru', 'Зарегистрируйтесь и получайте бонусы с каждого заказа!'),
                "welcome_bonus_kz": onboarding_settings.get('welcome_bonus_kz', ''),
                "welcome_bonus_ru": onboarding_settings.get('welcome_bonus_ru', ''),
            },
            "loyalty_programs": list(programs),
        })


import secrets
from apps.loyalty.models import CustomerTrustedDevice

def create_trusted_device(customer, request=None, days=180):
    token = secrets.token_urlsafe(32)
    device_info = ''
    ip_address = None
    if request:
        device_info = str(request.META.get('HTTP_USER_AGENT', ''))[:250]
        ip_addr = request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR', ''))
        if ip_addr:
            ip_address = ip_addr.split(',')[0].strip()[:45]

    expires_at = timezone.now() + datetime.timedelta(days=days)
    trusted = CustomerTrustedDevice.objects.create(
        customer=customer,
        token=token,
        device_info=device_info,
        ip_address=ip_address or None,
        expires_at=expires_at
    )
    return trusted

def get_customer_from_device_token(org, token):
    if not token or not isinstance(token, str):
        return None
    device = CustomerTrustedDevice.objects.filter(
        token=token,
        customer__organization=org,
        expires_at__gt=timezone.now()
    ).select_related('customer').first()

    if device:
        device.last_used_at = timezone.now()
        device.save(update_fields=['last_used_at'])
        return device.customer
    return None

def mask_phone_number(phone):
    digits = re.sub(r'\D', '', str(phone or ''))
    if len(digits) == 11 and digits.startswith('7'):
        return f"+7 ({digits[1:4]}) •••-••-{digits[9:11]}"
    if len(digits) >= 10:
        return f"+{digits[:-4]}••-••-{digits[-2:]}"
    return phone

def serialize_onboarding_customer(customer, org):
    return {
        "id": customer.id,
        "first_name": customer.first_name,
        "last_name": customer.last_name,
        "phone": customer.phone,
        "balance": float(customer.loyalty_balance),
        "card_number": customer.iiko_card_number,
        "wallet_type": customer.wallet_type,
        "tier": resolve_customer_tier(customer, org),
    }


class WebOnboardingSessionView(APIView):
    """
    Public view to validate a stored device_token and return customer session
    without requiring re-entering phone number (Zero-Click Login for 180 days).
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Страница онбординга недоступна"}, status=status.HTTP_404_NOT_FOUND)

        token = request.data.get('device_token')
        customer = get_customer_from_device_token(org, token)
        if not customer:
            return Response({"authenticated": False})

        return Response({
            "authenticated": True,
            "customer": serialize_onboarding_customer(customer, org)
        })


class WebOnboardingCheckPhoneView(APIView):
    """
    Public view to check if a phone number is already registered in the loyalty database.
    - If customer exists and device_token is valid for this customer (Trusted Device):
      returns customer data skipping OTP.
    - If customer exists but device is new/untrusted: returns exists=True, is_trusted_device=False.
      Confidential card/balance/QR data is withheld until OTP verification.
    - If customer does not exist: returns exists=False.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Страница онбординга недоступна"}, status=status.HTTP_404_NOT_FOUND)

        raw_phone = request.data.get('phone', '')
        clean_phone = normalize_phone(raw_phone)
        digits = re.sub(r'\D', '', clean_phone)

        if not digits or len(digits) < 11:
            return Response({"error": "Введите корректный номер телефона"}, status=status.HTTP_400_BAD_REQUEST)

        device_token = request.data.get('device_token')
        customer = Customer.objects.filter(organization=org, phone=clean_phone).first()

        if customer:
            is_trusted = False
            if device_token:
                device = CustomerTrustedDevice.objects.filter(
                    token=device_token,
                    customer=customer,
                    expires_at__gt=timezone.now()
                ).first()
                if device:
                    is_trusted = True
                    device.last_used_at = timezone.now()
                    device.save(update_fields=['last_used_at'])

            if is_trusted:
                return Response({
                    "exists": True,
                    "is_trusted_device": True,
                    "customer": serialize_onboarding_customer(customer, org),
                    "message": "Устройство подтверждено"
                })
            else:
                return Response({
                    "exists": True,
                    "is_trusted_device": False,
                    "masked_phone": mask_phone_number(customer.phone),
                    "message": "Для входа с нового устройства требуется подтверждение через WhatsApp"
                })

        return Response({
            "exists": False
        })



class WebOnboardingSendOtpView(APIView):
    """
    Public view to send OTP via WhatsApp (WABA) for web onboarding.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Онбординг отключен заведением"}, status=status.HTTP_404_NOT_FOUND)

        if not org.is_waba_configured:
            return Response({
                "error": "WhatsApp интеграция заведения не настроена. Обратитесь к администратору."
            }, status=status.HTTP_400_BAD_REQUEST)

        raw_phone = request.data.get('phone', '')
        clean_phone = normalize_phone(raw_phone)
        digits = re.sub(r'\D', '', clean_phone)

        if not digits or len(digits) < 11:
            return Response({"error": "Введите корректный номер телефона"}, status=status.HTTP_400_BAD_REQUEST)

        # Rate limit: 60 seconds
        cutoff = timezone.now() - datetime.timedelta(seconds=60)
        recent_code = OnboardingVerificationCode.objects.filter(
            organization=org, phone=clean_phone, created_at__gte=cutoff
        ).first()

        if recent_code:
            return Response({
                "error": "Код уже отправлен. Подождите минуту перед повторным запросом.",
                "timeout": 60
            }, status=status.HTTP_429_TOO_MANY_REQUESTS)

        # Generate 4-digit code
        import random
        code = f"{random.randint(1000, 9999)}"

        verification_obj = OnboardingVerificationCode.objects.create(
            organization=org,
            phone=clean_phone,
            code=code
        )

        # Dispatch via WABA
        try:
            from apps.core.services.waba_service import dispatch_waba_notification
            results = dispatch_waba_notification(
                org=org,
                event_type='auth_code',
                actual_payload={'phone': clean_phone, 'text': code, 'auth_code': code},
                recipient_phone=clean_phone
            )
            # Inspect dispatch results for non-existent WhatsApp number
            for res in results:
                if (
                    res.get('not_on_whatsapp') or
                    res.get('error_subcode') in [131026, 131051, 131047] or
                    res.get('code') in [131026, 131051, 131047]
                ):
                    verification_obj.delete()
                    logger.warning(f"Onboarding OTP failed: {clean_phone} is not on WhatsApp for org {org.slug}")
                    return Response({
                        "error_code": "NO_WHATSAPP",
                        "error": "Введенный номер не зарегистрирован в WhatsApp. Пожалуйста, укажите номер с активным WhatsApp."
                    }, status=status.HTTP_400_BAD_REQUEST)

            logger.info(f"Onboarding OTP code sent to {clean_phone} for org {org.slug}")
        except Exception as e:
            logger.error(f"Error dispatching WABA OTP: {e}")

        return Response({
            "status": "sent",
            "message": "Код отправлен на ваш WhatsApp",
            "timeout": 60
        })


class WebOnboardingVerifyView(APIView):
    """
    Public view to verify OTP and complete registration for web onboarding.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Онбординг отключен заведением"}, status=status.HTTP_404_NOT_FOUND)

        raw_phone = request.data.get('phone', '')
        clean_phone = normalize_phone(raw_phone)
        code = str(request.data.get('code', '')).strip()

        if not clean_phone or not code:
            return Response({"error": "Номер телефона и код обязательны"}, status=status.HTTP_400_BAD_REQUEST)

        # Validate personal data consent if explicitly passed as False
        if request.data.get('consent_accepted') is False:
            return Response({
                "error": "Для завершения регистрации необходимо согласие на обработку персональных данных"
            }, status=status.HTTP_400_BAD_REQUEST)

        # Verify OTP
        ten_mins_ago = timezone.now() - datetime.timedelta(minutes=10)
        verification = OnboardingVerificationCode.objects.filter(
            organization=org,
            phone=clean_phone,
            code=code,
            is_used=False,
            created_at__gte=ten_mins_ago
        ).order_by('-created_at').first()

        if not verification:
            return Response({"error": "Неверный или просроченный код подтверждения"}, status=status.HTTP_400_BAD_REQUEST)

        # Mark code used
        verification.is_used = True
        verification.save(update_fields=['is_used'])

        # Validate name if provided
        first_name = str(request.data.get('first_name', '')).strip()
        last_name = str(request.data.get('last_name', '')).strip()
        birthday = request.data.get('birthday') or None

        from apps.loyalty.utils import is_valid_name, generate_unique_card_number

        if birthday:
            try:
                datetime.datetime.strptime(str(birthday)[:10], '%Y-%m-%d')
                birthday = str(birthday)[:10]
            except ValueError:
                birthday = None

        customer = Customer.objects.filter(organization=org, phone=clean_phone).first()
        if not customer:
            # New customer: first_name is required
            if not is_valid_name(first_name, required=True):
                return Response({
                    "error": "Имя не должно содержать цифр, точек, эмодзи или спецсимволов и должно состоять минимум из 2 букв."
                }, status=status.HTTP_400_BAD_REQUEST)

            if last_name and not is_valid_name(last_name, required=False):
                return Response({
                    "error": "Фамилия не должна содержать цифр, точек, эмодзи или спецсимволов."
                }, status=status.HTTP_400_BAD_REQUEST)

            customer = Customer.objects.create(
                organization=org,
                phone=clean_phone,
                first_name=first_name,
                last_name=last_name,
                birthday=birthday,
                language=request.data.get('language') or 'kz',
                onboarding_source='web',
                iiko_card_number=generate_unique_card_number(org),
            )
        else:
            # Existing customer confirming from a new device:
            updated_fields = []
            if first_name and not customer.first_name and is_valid_name(first_name, required=False):
                customer.first_name = first_name
                updated_fields.append('first_name')
            if last_name and not customer.last_name and is_valid_name(last_name, required=False):
                customer.last_name = last_name
                updated_fields.append('last_name')
            if birthday and not customer.birthday:
                customer.birthday = birthday
                updated_fields.append('birthday')
            if not customer.iiko_card_number:
                customer.iiko_card_number = generate_unique_card_number(org)
                updated_fields.append('iiko_card_number')
            if updated_fields:
                customer.save(update_fields=updated_fields)

        # Issue trusted device token for 180 days
        trusted_device = create_trusted_device(customer, request=request, days=180)

        # Trigger iiko sync
        try:
            from apps.loyalty.tasks import sync_customer_to_iiko
            sync_customer_to_iiko.delay(customer.id, push=True)
        except Exception as e:
            logger.warning(f"Could not delay sync_customer_to_iiko: {e}")

        return Response({
            "status": "success",
            "device_token": trusted_device.token,
            "customer": serialize_onboarding_customer(customer, org)
        })


class WebOnboardingWalletView(APIView):
    """
    Public view to generate wallet link (Google) or activate wallet (Apple) for an onboarded customer.
    Secured with device_token for trusted device verification.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Онбординг отключен"}, status=status.HTTP_404_NOT_FOUND)

        wallet_type = request.data.get('wallet_type')
        device_token = request.data.get('device_token')
        customer = None
        if device_token:
            customer = get_customer_from_device_token(org, device_token)

        if not customer:
            return Response({
                "error": "Сессия устройства не подтверждена. Пожалуйста, подтвердите вход по номеру телефона."
            }, status=status.HTTP_403_FORBIDDEN)


        if not customer.iiko_card_number:
            from apps.loyalty.utils import generate_unique_card_number
            customer.iiko_card_number = generate_unique_card_number(org)
            customer.save(update_fields=['iiko_card_number'])

        if wallet_type == 'google':
            if not org.is_google_wallet_enabled:
                return Response({"error": "Google Wallet отключен заведением"}, status=status.HTTP_400_BAD_REQUEST)

            # Record wallet_type='google'
            if customer.wallet_type != 'google':
                customer.wallet_type = 'google'
                customer.save(update_fields=['wallet_type'])

            url = None
            try:
                from apps.loyalty.google_wallet_service import GoogleWalletService
                service = GoogleWalletService()
                balance_str = str(int(customer.loyalty_balance)) if customer.loyalty_balance == int(customer.loyalty_balance) else str(customer.loyalty_balance)
                url = service.generate_google_wallet_link(customer, f"{balance_str} ₸")
            except Exception as e:
                logger.warning(f"Could not generate Google Wallet JWT link: {e}")

            return Response({
                "status": "success",
                "wallet_type": "google",
                "url": url,
                "card_number": customer.iiko_card_number,
                "message": "Google Wallet выбран для программы лояльности"
            })

        elif wallet_type == 'apple':
            if not org.is_apple_wallet_enabled:
                return Response({"error": "Apple Wallet отключен заведением"}, status=status.HTTP_400_BAD_REQUEST)

            if customer.wallet_type != 'apple':
                customer.wallet_type = 'apple'
                customer.save(update_fields=['wallet_type'])

            url = None
            try:
                from apps.loyalty.apple_wallet_service import AppleWalletService
                service = AppleWalletService()
                url = service.get_pass_download_url(customer)
            except Exception as e:
                logger.warning(f"Could not generate Apple Wallet pass link: {e}")

            return Response({
                "status": "success",
                "wallet_type": "apple",
                "url": url,
                "card_number": customer.iiko_card_number,
                "message": "Apple Wallet выбран для программы лояльности"
            })

        return Response({"error": "Неизвестный тип кошелька"}, status=status.HTTP_400_BAD_REQUEST)


def _build_web_onboarding_return_url(org, exchange_code):
    from django.conf import settings as django_settings
    domain = (getattr(django_settings, 'WEBHOOK_DOMAIN', '') or '').strip().rstrip('/')
    if not domain:
        return None
    if not domain.startswith('http://') and not domain.startswith('https://'):
        domain = f"https://{domain}"
    if not domain.startswith('https://') or 'localhost' in domain or '127.0.0.1' in domain:
        return None
    return f"{domain}/join/{org.slug}?tg_auth={exchange_code}"


def _send_web_tg_auth_done_message(org, chat_id, session, remove_keyboard=True):
    return_url = _build_web_onboarding_return_url(org, session.exchange_code) if session.exchange_code else None
    if session.language == 'kz':
        done_text = f"Дайын! <b>{org.name}</b> парақшасына оралып, тіркелуді жалғастырыңыз ✅"
        confirm_short = "✓ Нөмір расталды!"
        btn_text = "🌐 Браузерде ашу"
    else:
        done_text = f"Готово! Вернитесь в браузер, чтобы продолжить в <b>{org.name}</b> ✅"
        confirm_short = "✓ Номер подтверждён!"
        btn_text = "🌐 Открыть в браузере"

    if remove_keyboard and return_url:
        send_telegram_message(
            org.tg_bot_token,
            chat_id,
            confirm_short,
            reply_markup={"remove_keyboard": True}
        )
        send_telegram_message(
            org.tg_bot_token,
            chat_id,
            done_text,
            inline_keyboard=[[{"text": btn_text, "url": return_url}]]
        )
    elif remove_keyboard:
        send_telegram_message(
            org.tg_bot_token,
            chat_id,
            done_text,
            reply_markup={"remove_keyboard": True}
        )
    elif return_url:
        send_telegram_message(
            org.tg_bot_token,
            chat_id,
            done_text,
            inline_keyboard=[[{"text": btn_text, "url": return_url}]]
        )
    else:
        send_telegram_message(org.tg_bot_token, chat_id, done_text)


def _finalize_web_tg_auth_session(session, org, tg_user_id, raw_phone, tg_first_name='', tg_last_name=''):
    """
    Safely resolves/merges/creates Customer upon Telegram contact share or repeat login confirmation,
    preserving phone + telegram_id, and transitions WebTelegramAuthSession to either
    STATUS_COMPLETED (existing onboarded customer with valid name) or STATUS_NEEDS_DETAILS.
    """
    from django.db import transaction
    from apps.loyalty.utils import is_valid_name, generate_unique_card_number

    clean_phone = normalize_phone(raw_phone)
    with transaction.atomic():
        customer_by_phone = Customer.objects.filter(organization=org, phone=clean_phone).first() if clean_phone else None
        customer_by_tg = Customer.objects.filter(organization=org, telegram_id=tg_user_id).first() if tg_user_id else None

        is_existing = False
        customer = None

        if customer_by_phone and customer_by_tg and customer_by_phone.id != customer_by_tg.id:
            customer = merge_customers(primary=customer_by_phone, secondary=customer_by_tg)
            is_existing = True
        elif customer_by_phone:
            customer = customer_by_phone
            is_existing = True
            if tg_user_id and not customer.telegram_id:
                customer.telegram_id = tg_user_id
                customer.save(update_fields=['telegram_id'])
        elif customer_by_tg:
            customer = customer_by_tg
            is_existing = bool(customer.phone)
            if clean_phone and customer.phone != clean_phone:
                customer.phone = clean_phone
                customer.save(update_fields=['phone'])
        else:
            # Brand new guest: immediately persist phone + telegram_id so phone is never lost,
            # while leaving iiko_card_number empty until the guest confirms Name/Birthday/Consent.
            valid_first = tg_first_name if is_valid_name(tg_first_name, required=True) else ''
            valid_last = tg_last_name if is_valid_name(tg_last_name, required=False) else ''
            customer = Customer.objects.create(
                organization=org,
                telegram_id=tg_user_id,
                phone=clean_phone,
                first_name=valid_first,
                last_name=valid_last,
                language=session.language or 'kz',
                onboarding_source='web_telegram',
            )
            is_existing = False

        # Existing onboarded customer with card & valid name -> straight to card;
        # new guest or guest missing valid name/card -> open details form (name + birthday + consent).
        has_completed_profile = bool(
            is_existing
            and customer.phone
            and customer.iiko_card_number
            and is_valid_name(customer.first_name, required=True)
        )

        session.telegram_id = tg_user_id
        session.phone = customer.phone or clean_phone
        session.tg_first_name = tg_first_name
        session.tg_last_name = tg_last_name
        session.customer = customer
        session.is_existing_customer = is_existing
        if not session.exchange_code:
            session.exchange_code = secrets.token_urlsafe(24)

        if has_completed_profile:
            if not customer.iiko_card_number:
                customer.iiko_card_number = generate_unique_card_number(org)
                customer.save(update_fields=['iiko_card_number'])
            session.status = WebTelegramAuthSession.STATUS_COMPLETED
        else:
            session.status = WebTelegramAuthSession.STATUS_NEEDS_DETAILS

        session.save(update_fields=[
            'telegram_id', 'phone', 'tg_first_name', 'tg_last_name',
            'customer', 'is_existing_customer', 'exchange_code', 'status', 'updated_at'
        ])

    if has_completed_profile:
        try:
            from apps.loyalty.tasks import sync_customer_to_iiko
            sync_customer_to_iiko.delay(customer.id, push=False)
        except Exception as e:
            logger.warning(f"Could not delay sync_customer_to_iiko after Telegram web login: {e}")

    return session


def _build_telegram_session_prefill(session):
    from apps.loyalty.utils import is_valid_name
    cust = session.customer
    first_candidate = (cust.first_name if cust and cust.first_name else session.tg_first_name) or ''
    last_candidate = (cust.last_name if cust and cust.last_name else session.tg_last_name) or ''
    return {
        "phone": session.phone or (cust.phone if cust else ''),
        "masked_phone": mask_phone_number(session.phone or (cust.phone if cust else '')),
        "first_name": first_candidate if is_valid_name(first_candidate, required=True) else '',
        "last_name": last_candidate if is_valid_name(last_candidate, required=False) else '',
        "birthday": cust.birthday.strftime('%Y-%m-%d') if cust and cust.birthday else '',
    }


class WebOnboardingTelegramInitView(APIView):
    """
    Creates a short-lived Telegram deep-link auth session for /join/:slug.
    """
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Страница онбординга недоступна"}, status=status.HTTP_404_NOT_FOUND)

        if not org.is_web_telegram_auth_enabled:
            return Response(
                {"error": "Авторизация через Telegram не включена для этого заведения"},
                status=status.HTTP_400_BAD_REQUEST
            )

        lang = request.data.get('language') or 'kz'
        if lang not in ('kz', 'ru'):
            lang = 'kz'

        session_id = secrets.token_urlsafe(24)
        start_token = secrets.token_hex(12)  # 24 chars -> "webauth_" + 24 = 32 chars (Telegram max 64)
        ttl_seconds = 600
        expires_at = timezone.now() + datetime.timedelta(seconds=ttl_seconds)

        WebTelegramAuthSession.objects.create(
            organization=org,
            session_id=session_id,
            start_token=start_token,
            status=WebTelegramAuthSession.STATUS_PENDING,
            language=lang,
            expires_at=expires_at,
        )

        bot_username = org.tg_bot_username.lstrip('@')
        deep_link = f"https://t.me/{bot_username}?start=webauth_{start_token}"

        return Response({
            "session_id": session_id,
            "deep_link": deep_link,
            "bot_username": bot_username,
            "expires_in": ttl_seconds,
        })


class WebOnboardingTelegramStatusView(APIView):
    """
    Polled by WebOnboardingView while the user confirms phone/login in Telegram.
    """
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request, slug, session_id, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Страница онбординга недоступна"}, status=status.HTTP_404_NOT_FOUND)

        session = WebTelegramAuthSession.objects.filter(
            organization=org,
            session_id=session_id
        ).select_related('customer').first()

        if not session:
            return Response({"status": "not_found"}, status=status.HTTP_404_NOT_FOUND)

        if session.is_expired() and session.status in (
            WebTelegramAuthSession.STATUS_PENDING,
            WebTelegramAuthSession.STATUS_AWAITING_CONTACT,
            WebTelegramAuthSession.STATUS_AWAITING_CONFIRM,
        ):
            session.status = WebTelegramAuthSession.STATUS_EXPIRED
            session.save(update_fields=['status', 'updated_at'])
            return Response({"status": "expired"})

        if session.status in (
            WebTelegramAuthSession.STATUS_PENDING,
            WebTelegramAuthSession.STATUS_AWAITING_CONTACT,
            WebTelegramAuthSession.STATUS_AWAITING_CONFIRM,
            WebTelegramAuthSession.STATUS_EXPIRED,
            WebTelegramAuthSession.STATUS_CANCELLED,
        ):
            return Response({"status": session.status})

        if session.status == WebTelegramAuthSession.STATUS_NEEDS_DETAILS:
            return Response({
                "status": "needs_details",
                "session_id": session.session_id,
                "is_existing": session.is_existing_customer,
                "prefill": _build_telegram_session_prefill(session),
            })

        if session.status == WebTelegramAuthSession.STATUS_COMPLETED and session.customer:
            if session.is_consumed:
                return Response({"status": "expired"})

            from django.db import transaction
            with transaction.atomic():
                locked = WebTelegramAuthSession.objects.select_for_update().get(pk=session.pk)
                if locked.is_consumed:
                    return Response({"status": "expired"})
                locked.is_consumed = True
                locked.save(update_fields=['is_consumed', 'updated_at'])

            trusted_device = create_trusted_device(session.customer, request=request, days=180)
            return Response({
                "status": "completed",
                "is_existing": session.is_existing_customer,
                "device_token": trusted_device.token,
                "customer": serialize_onboarding_customer(session.customer, org),
            })

        return Response({"status": session.status})


class WebOnboardingTelegramCompleteView(APIView):
    """
    Completes Telegram web onboarding for new guests (or guests missing a valid name):
    validates name & personal data consent, issues iiko card number, syncs to iiko,
    and returns a 180-day trusted device_token.
    """
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Страница онбординга недоступна"}, status=status.HTTP_404_NOT_FOUND)

        session_id = str(request.data.get('session_id', '')).strip()
        if not session_id:
            return Response({"error": "Идентификатор сессии обязателен"}, status=status.HTTP_400_BAD_REQUEST)

        if not request.data.get('consent_accepted'):
            return Response(
                {"error": "Для завершения регистрации необходимо согласие на обработку персональных данных"},
                status=status.HTTP_400_BAD_REQUEST
            )

        session = WebTelegramAuthSession.objects.filter(
            organization=org,
            session_id=session_id,
            status=WebTelegramAuthSession.STATUS_NEEDS_DETAILS,
            is_consumed=False,
        ).select_related('customer').first()

        if not session or session.is_expired():
            return Response(
                {"error": "Сессия авторизации истекла. Пожалуйста, войдите через Telegram снова."},
                status=status.HTTP_400_BAD_REQUEST
            )

        first_name = str(request.data.get('first_name', '')).strip()
        last_name = str(request.data.get('last_name', '')).strip()
        birthday = request.data.get('birthday') or None
        lang = request.data.get('language') or session.language or 'kz'

        from apps.loyalty.utils import is_valid_name, generate_unique_card_number

        if not is_valid_name(first_name, required=True):
            return Response({
                "error": "Имя не должно содержать цифр, точек, эмодзи или спецсимволов и должно состоять минимум из 2 букв."
            }, status=status.HTTP_400_BAD_REQUEST)

        if last_name and not is_valid_name(last_name, required=False):
            return Response({
                "error": "Фамилия не должна содержать цифр, точек, эмодзи или спецсимволов."
            }, status=status.HTTP_400_BAD_REQUEST)

        parsed_birthday = None
        if birthday:
            try:
                datetime.datetime.strptime(str(birthday)[:10], '%Y-%m-%d')
                parsed_birthday = str(birthday)[:10]
            except ValueError:
                parsed_birthday = None

        from django.db import transaction
        with transaction.atomic():
            locked = WebTelegramAuthSession.objects.select_for_update().get(pk=session.pk)
            if locked.is_consumed or locked.status != WebTelegramAuthSession.STATUS_NEEDS_DETAILS:
                return Response({"error": "Сессия уже использована"}, status=status.HTTP_400_BAD_REQUEST)

            customer = Customer.objects.filter(pk=locked.customer_id).first() if locked.customer_id else None
            if not customer:
                customer = Customer.objects.create(
                    organization=org,
                    telegram_id=locked.telegram_id,
                    phone=locked.phone,
                    first_name=first_name,
                    last_name=last_name,
                    birthday=parsed_birthday,
                    language=lang if lang in ('kz', 'ru') else 'kz',
                    onboarding_source='web_telegram',
                    iiko_card_number=generate_unique_card_number(org),
                )
            else:
                customer.first_name = first_name
                if last_name:
                    customer.last_name = last_name
                if parsed_birthday:
                    customer.birthday = parsed_birthday
                if lang in ('kz', 'ru'):
                    customer.language = lang
                if not customer.iiko_card_number:
                    customer.iiko_card_number = generate_unique_card_number(org)
                if not customer.onboarding_source:
                    customer.onboarding_source = 'web_telegram'
                customer.save(update_fields=[
                    'first_name', 'last_name', 'birthday', 'language',
                    'iiko_card_number', 'onboarding_source', 'updated_at'
                ])

            locked.customer = customer
            locked.status = WebTelegramAuthSession.STATUS_COMPLETED
            locked.is_consumed = True
            locked.save(update_fields=['customer', 'status', 'is_consumed', 'updated_at'])

        trusted_device = create_trusted_device(customer, request=request, days=180)

        try:
            from apps.loyalty.tasks import sync_customer_to_iiko
            sync_customer_to_iiko.delay(customer.id, push=True)
        except Exception as e:
            logger.warning(f"Could not delay sync_customer_to_iiko after Telegram web complete: {e}")

        return Response({
            "status": "success",
            "is_existing": session.is_existing_customer,
            "device_token": trusted_device.token,
            "customer": serialize_onboarding_customer(customer, org),
        })


class WebOnboardingTelegramExchangeView(APIView):
    """
    Exchanges a one-time ?tg_auth=<exchange_code> from the Telegram bot's fallback return button
    for either a needs_details payload (with session_id) or a completed 180-day device_token.
    """
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request, slug, *args, **kwargs):
        org = Organization.objects.filter(slug=slug, is_active=True).first()
        if not org or not org.is_web_onboarding_enabled:
            return Response({"error": "Страница онбординга недоступна"}, status=status.HTTP_404_NOT_FOUND)

        exchange_code = str(request.data.get('exchange_code', '')).strip()
        if not exchange_code:
            return Response({"error": "Код обмена обязателен"}, status=status.HTTP_400_BAD_REQUEST)

        session = WebTelegramAuthSession.objects.filter(
            organization=org,
            exchange_code=exchange_code,
            is_consumed=False,
        ).select_related('customer').first()

        if not session or session.is_expired():
            return Response(
                {"error": "Ссылка устарела или уже использована. Пожалуйста, войдите снова."},
                status=status.HTTP_400_BAD_REQUEST
            )

        if session.status == WebTelegramAuthSession.STATUS_NEEDS_DETAILS:
            return Response({
                "status": "needs_details",
                "session_id": session.session_id,
                "is_existing": session.is_existing_customer,
                "prefill": _build_telegram_session_prefill(session),
            })

        if session.status == WebTelegramAuthSession.STATUS_COMPLETED and session.customer:
            from django.db import transaction
            with transaction.atomic():
                locked = WebTelegramAuthSession.objects.select_for_update().get(pk=session.pk)
                if locked.is_consumed:
                    return Response({"error": "Ссылка уже использована"}, status=status.HTTP_400_BAD_REQUEST)
                locked.is_consumed = True
                locked.save(update_fields=['is_consumed', 'updated_at'])

            trusted_device = create_trusted_device(session.customer, request=request, days=180)
            return Response({
                "status": "completed",
                "is_existing": session.is_existing_customer,
                "device_token": trusted_device.token,
                "customer": serialize_onboarding_customer(session.customer, org),
            })

        return Response({"status": session.status})


class OrganizationIikoWalletsView(APIView):
    """
    Returns unique iiko wallet names present for the current organization
    to populate the tier constructor dropdown.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        user = request.user
        from apps.accounts.models import UserOrganization
        membership = UserOrganization.objects.filter(user=user).select_related('organization').first()
        if not membership and not user.is_superuser:
            return Response({"error": "Forbidden"}, status=status.HTTP_403_FORBIDDEN)

        org = membership.organization if membership else Organization.objects.first()
        if not org:
            return Response({"wallets": []})

        wallets = list(
            CustomerWallet.objects.filter(customer__organization=org)
            .exclude(name__isnull=True)
            .exclude(name__exact='')
            .values_list('name', flat=True)
            .distinct()
        )
        return Response({"wallets": sorted(wallets)})


class DownloadApplePassView(APIView):
    """
    Public view for downloading a signed Apple Wallet pass (.pkpass).
    Verified via signed token with salt 'apple-wallet-pass'.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, token, *args, **kwargs):
        from django.core import signing
        from django.http import HttpResponse, Http404

        try:
            payload = signing.loads(token, salt="apple-wallet-pass", max_age=86400 * 30)
            customer_id = payload.get("customer_id")
            org_id = payload.get("org_id")
        except Exception:
            raise Http404("Ссылка на карту устарела или недействительна")

        customer = Customer.objects.filter(id=customer_id, organization_id=org_id).select_related('organization').first()
        if not customer or not customer.organization.is_active:
            raise Http404("Гость или заведение не найдены")

        if not customer.organization.is_apple_wallet_enabled:
            return Response({"error": "Интеграция с Apple Wallet отключена заведением"}, status=status.HTTP_400_BAD_REQUEST)

        from apps.loyalty.apple_wallet_service import AppleWalletService
        service = AppleWalletService()
        pkpass_io = service.create_pkpass(customer)

        card_num = customer.iiko_card_number or customer.id
        response = HttpResponse(pkpass_io.getvalue(), content_type="application/vnd.apple.pkpass")
        response['Content-Disposition'] = f'attachment; filename="card_{card_num}.pkpass"'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response


def _parse_serial_number(serial_number: str):
    """Extracts (org_slug, customer_id) from pass serialNumber ('{org_slug}_{customer_id}')."""
    if not serial_number:
        return None, None
    parts = serial_number.rsplit('_', 1)
    if len(parts) == 2 and parts[1].isdigit():
        return parts[0], int(parts[1])
    return None, None


class AppleWalletDeviceRegistrationView(APIView):
    """
    Apple PassKit Web Service Protocol:
    POST: Register a device to receive push notifications for a pass.
    DELETE: Unregister a device when a pass is deleted from Apple Wallet.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, device_id, pass_type_id, serial_number, *args, **kwargs):
        from apps.loyalty.models import AppleWalletDeviceRegistration, Customer
        from apps.loyalty.apple_wallet_service import AppleWalletService

        org_slug, customer_id = _parse_serial_number(serial_number)
        customer = Customer.objects.filter(id=customer_id).select_related('organization').first() if customer_id else None
        if not customer:
            reg = AppleWalletDeviceRegistration.objects.filter(
                pass_type_identifier=pass_type_id,
                serial_number=serial_number
            ).select_related('customer', 'customer__organization').first()
            if reg:
                customer = reg.customer

        if not customer or not customer.organization.is_apple_wallet_enabled:
            return Response(status=status.HTTP_404_NOT_FOUND)

        service = AppleWalletService()
        auth_header = request.headers.get('Authorization', '')
        if not service.verify_auth_token(customer, auth_header):
            return Response(status=status.HTTP_401_UNAUTHORIZED)

        push_token = request.data.get('pushToken')
        if not push_token:
            return Response({"error": "pushToken required"}, status=status.HTTP_400_BAD_REQUEST)

        _, created = AppleWalletDeviceRegistration.objects.update_or_create(
            device_library_identifier=device_id,
            pass_type_identifier=pass_type_id,
            serial_number=serial_number,
            defaults={
                'customer': customer,
                'push_token': push_token,
            }
        )

        if customer.wallet_type != 'apple':
            customer.wallet_type = 'apple'
            customer.save(update_fields=['wallet_type'])

        return Response(status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    def delete(self, request, device_id, pass_type_id, serial_number, *args, **kwargs):
        from apps.loyalty.models import AppleWalletDeviceRegistration, Customer
        from apps.loyalty.apple_wallet_service import AppleWalletService

        org_slug, customer_id = _parse_serial_number(serial_number)
        if not customer_id:
            return Response(status=status.HTTP_404_NOT_FOUND)

        customer = Customer.objects.filter(id=customer_id, organization__slug=org_slug).select_related('organization').first()
        if not customer:
            return Response(status=status.HTTP_404_NOT_FOUND)

        service = AppleWalletService()
        auth_header = request.headers.get('Authorization', '')
        if not service.verify_auth_token(customer, auth_header):
            return Response(status=status.HTTP_401_UNAUTHORIZED)

        deleted, _ = AppleWalletDeviceRegistration.objects.filter(
            device_library_identifier=device_id,
            pass_type_identifier=pass_type_id,
            serial_number=serial_number
        ).delete()

        return Response(status=status.HTTP_200_OK if deleted else status.HTTP_404_NOT_FOUND)


class AppleWalletDevicePassesView(APIView):
    """
    Apple PassKit Web Service Protocol:
    GET: Get passes updated since tag/timestamp for this device.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, device_id, pass_type_id, *args, **kwargs):
        from apps.loyalty.models import AppleWalletDeviceRegistration
        import time
        from django.utils.dateparse import parse_datetime
        import datetime

        passes_updated_since = request.query_params.get('passesUpdatedSince')
        qs = AppleWalletDeviceRegistration.objects.filter(
            device_library_identifier=device_id,
            pass_type_identifier=pass_type_id
        ).select_related('customer')

        if passes_updated_since:
            try:
                dt = parse_datetime(passes_updated_since)
                if not dt:
                    dt = datetime.datetime.fromtimestamp(float(passes_updated_since), tz=datetime.timezone.utc)
                from django.db.models import Q
                qs = qs.filter(Q(customer__updated_at__gt=dt) | Q(updated_at__gt=dt))
            except Exception:
                pass

        serials = list(qs.values_list('serial_number', flat=True))
        if not serials:
            return Response(status=status.HTTP_204_NO_CONTENT)

        return Response({
            "lastUpdated": str(int(time.time())),
            "serialNumbers": serials
        }, status=status.HTTP_200_OK)


class AppleWalletPassDetailView(APIView):
    """
    Apple PassKit Web Service Protocol:
    GET: Get latest pass version for a registered serial number.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, pass_type_id, serial_number, *args, **kwargs):
        from apps.loyalty.models import Customer
        from apps.loyalty.apple_wallet_service import AppleWalletService
        from django.http import HttpResponse
        import email.utils

        org_slug, customer_id = _parse_serial_number(serial_number)
        customer = Customer.objects.filter(id=customer_id).select_related('organization').first() if customer_id else None
        if not customer:
            from apps.loyalty.models import AppleWalletDeviceRegistration
            reg = AppleWalletDeviceRegistration.objects.filter(
                pass_type_identifier=pass_type_id,
                serial_number=serial_number
            ).select_related('customer', 'customer__organization').first()
            if reg:
                customer = reg.customer

        if not customer or not customer.organization.is_active or not customer.organization.is_apple_wallet_enabled:
            return Response(status=status.HTTP_404_NOT_FOUND)

        service = AppleWalletService()
        auth_header = request.headers.get('Authorization', '')
        if not service.verify_auth_token(customer, auth_header):
            return Response(status=status.HTTP_401_UNAUTHORIZED)

        # Check If-Modified-Since
        ims = request.headers.get('If-Modified-Since')
        if ims:
            try:
                ims_dt = email.utils.parsedate_to_datetime(ims)
                if customer.updated_at <= ims_dt:
                    return Response(status=status.HTTP_304_NOT_MODIFIED)
            except Exception:
                pass

        pkpass_io = service.create_pkpass(customer)
        response = HttpResponse(pkpass_io.getvalue(), content_type="application/vnd.apple.pkpass")
        response['Last-Modified'] = email.utils.formatdate(customer.updated_at.timestamp(), usegmt=True)
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response


class AppleWalletLogView(APIView):
    """
    Apple PassKit Web Service Protocol:
    POST: Device client error logs.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, *args, **kwargs):
        logs = request.data.get('logs', [])
        for item in logs:
            logger.warning(f"[AppleWallet DeviceLog] {item}")
        return Response(status=status.HTTP_200_OK)





