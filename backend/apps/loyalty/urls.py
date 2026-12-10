from django.urls import path, re_path
from apps.loyalty.views import (
    TmaAuthView, 
    CustomerMeView, 
    CustomerSyncView, 
    TmaWebhookView, 
    OrgCustomerViewSet, 
    CustomerGoogleWalletLinkView,
    CustomerAppleWalletLinkView,
    CustomerPhoneUpdateView,
    LoyaltyProgramViewSet,
    OwnerDashboardView,
    WebOnboardingInfoView,
    WebOnboardingSessionView,
    WebOnboardingCheckPhoneView,
    WebOnboardingSendOtpView,
    WebOnboardingVerifyView,
    WebOnboardingWalletView,
    WebOnboardingTelegramInitView,
    WebOnboardingTelegramStatusView,
    WebOnboardingTelegramCompleteView,
    WebOnboardingTelegramExchangeView,
    OrganizationIikoWalletsView,
    DownloadApplePassView,
    AppleWalletDeviceRegistrationView,
    AppleWalletDevicePassesView,
    AppleWalletPassDetailView,
    AppleWalletLogView
)
from apps.loyalty.terminal_views import (
    TerminalPingView,
    TerminalRequestCodeView,
    TerminalResendWhatsAppView,
    TerminalVerifyCodeView,
    TerminalCustomerInfoView
)



urlpatterns = [
    # Apple PassKit Web Service Protocol (v1) - supports with and without trailing slash
    re_path(r'^apple-wallet/v1/devices/(?P<device_id>[^/]+)/registrations/(?P<pass_type_id>[^/]+)/(?P<serial_number>[^/]+)/?$', AppleWalletDeviceRegistrationView.as_view(), name='apple_device_registration'),
    re_path(r'^apple-wallet/v1/devices/(?P<device_id>[^/]+)/registrations/(?P<pass_type_id>[^/]+)/?$', AppleWalletDevicePassesView.as_view(), name='apple_device_registrations_passes'),
    re_path(r'^apple-wallet/v1/devices/(?P<device_id>[^/]+)/passes/(?P<pass_type_id>[^/]+)/?$', AppleWalletDevicePassesView.as_view(), name='apple_device_passes'),
    re_path(r'^apple-wallet/v1/passes/(?P<pass_type_id>[^/]+)/(?P<serial_number>[^/]+)/?$', AppleWalletPassDetailView.as_view(), name='apple_pass_detail'),
    re_path(r'^apple-wallet/v1/log/?$', AppleWalletLogView.as_view(), name='apple_pass_log'),

    path('organizations/iiko-wallets/', OrganizationIikoWalletsView.as_view(), name='org_iiko_wallets'),
    path('tma/auth/', TmaAuthView.as_view(), name='tma_auth'),
    path('customer/me/', CustomerMeView.as_view(), name='customer_me'),
    path('customer/sync/', CustomerSyncView.as_view(), name='customer_sync'),
    path('customer/phone/', CustomerPhoneUpdateView.as_view(), name='customer_phone'),
    path('webhook/<int:org_id>/<str:bot_token>/', TmaWebhookView.as_view(), name='tma_webhook'),
    
    path('owner/dashboard/', OwnerDashboardView.as_view(), name='owner_dashboard'),
    
    path('customer/wallet/google/', CustomerGoogleWalletLinkView.as_view(), name='customer_wallet_google'),
    path('customer/wallet/apple/', CustomerAppleWalletLinkView.as_view(), name='customer_wallet_apple'),
    path('public/passes/<str:token>/card.pkpass', DownloadApplePassView.as_view(), name='download_apple_pass'),
    
    # Organization customer database
    path('organizations/<int:organization_id>/customers/', OrgCustomerViewSet.as_view({'get': 'list'}), name='org_customers'),
    path('organizations/<int:organization_id>/customers/stats/', OrgCustomerViewSet.as_view({'get': 'stats'}), name='org_customers_stats'),
    path('organizations/<int:organization_id>/customers/sync-all/', OrgCustomerViewSet.as_view({'post': 'sync_all'}), name='org_customers_sync_all'),
    path('organizations/<int:organization_id>/customers/push-all-iiko/', OrgCustomerViewSet.as_view({'post': 'push_all_iiko'}), name='org_customers_push_all_iiko'),
    path('organizations/<int:organization_id>/customers/<int:pk>/sync/', OrgCustomerViewSet.as_view({'post': 'sync'}), name='org_customer_sync'),
    path('organizations/<int:organization_id>/customers/<int:pk>/push-iiko/', OrgCustomerViewSet.as_view({'post': 'push_iiko'}), name='org_customer_push_iiko'),

    # Organization loyalty programs list/detail
    path('organizations/<int:organization_id>/loyalty-programs/', LoyaltyProgramViewSet.as_view({'get': 'list', 'post': 'create'}), name='org_loyalty_programs'),
    path('organizations/<int:organization_id>/loyalty-programs/<int:pk>/', LoyaltyProgramViewSet.as_view({
        'get': 'retrieve',
        'put': 'update',
        'patch': 'partial_update',
        'delete': 'destroy'
    }), name='org_loyalty_program_detail'),

    # Public Web Onboarding endpoints
    path('public/onboarding/<str:slug>/info/', WebOnboardingInfoView.as_view(), name='web_onboarding_info'),
    path('public/onboarding/<str:slug>/session/', WebOnboardingSessionView.as_view(), name='web_onboarding_session'),
    path('public/onboarding/<str:slug>/check-phone/', WebOnboardingCheckPhoneView.as_view(), name='web_onboarding_check_phone'),
    path('public/onboarding/<str:slug>/send-otp/', WebOnboardingSendOtpView.as_view(), name='web_onboarding_send_otp'),
    path('public/onboarding/<str:slug>/verify/', WebOnboardingVerifyView.as_view(), name='web_onboarding_verify'),
    path('public/onboarding/<str:slug>/wallet/', WebOnboardingWalletView.as_view(), name='web_onboarding_wallet'),
    path('public/onboarding/<str:slug>/telegram/init/', WebOnboardingTelegramInitView.as_view(), name='web_onboarding_tg_init'),
    path('public/onboarding/<str:slug>/telegram/status/<str:session_id>/', WebOnboardingTelegramStatusView.as_view(), name='web_onboarding_tg_status'),
    path('public/onboarding/<str:slug>/telegram/complete/', WebOnboardingTelegramCompleteView.as_view(), name='web_onboarding_tg_complete'),
    path('public/onboarding/<str:slug>/telegram/exchange/', WebOnboardingTelegramExchangeView.as_view(), name='web_onboarding_tg_exchange'),

    # iikoFront Terminal Endpoints
    path('terminal/ping/', TerminalPingView.as_view(), name='terminal_ping'),
    path('terminal/customer-info/', TerminalCustomerInfoView.as_view(), name='terminal_customer_info'),
    path('terminal/request-code/', TerminalRequestCodeView.as_view(), name='terminal_request_code'),
    path('terminal/resend-whatsapp/', TerminalResendWhatsAppView.as_view(), name='terminal_resend_whatsapp'),
    path('terminal/verify-code/', TerminalVerifyCodeView.as_view(), name='terminal_verify_code'),
]


