<template>
  <div class="min-h-screen bg-slate-950 text-slate-100 flex flex-col justify-between selection:bg-indigo-500 selection:text-white relative overflow-x-hidden">
    <!-- Ambient Background Glows -->
    <div class="fixed inset-0 pointer-events-none overflow-hidden z-0">
      <div
        class="absolute -top-32 -left-32 w-96 h-96 rounded-full blur-3xl opacity-20 transition-all duration-700"
        :style="{ backgroundColor: accentColor }"
      ></div>
      <div
        class="absolute top-1/2 -right-32 w-80 h-80 rounded-full blur-3xl opacity-15 transition-all duration-700"
        :style="{ backgroundColor: accentColor }"
      ></div>
    </div>

    <!-- Top Navigation Bar -->
    <header class="relative z-10 w-full max-w-md mx-auto px-4 pt-4 pb-2 flex items-center justify-between">
      <!-- Language Switcher (KZ default) -->
      <div class="inline-flex items-center p-1 bg-slate-900/90 border border-slate-800 rounded-full backdrop-blur-md shadow-lg">
        <button
          type="button"
          @click="lang = 'kz'"
          class="px-3 py-1 rounded-full text-xs font-semibold transition-all duration-200 cursor-pointer"
          :class="lang === 'kz' ? 'bg-indigo-600 text-white shadow-sm' : 'text-slate-400 hover:text-slate-200'"
        >
          🇰🇿 ҚАЗ
        </button>
        <button
          type="button"
          @click="lang = 'ru'"
          class="px-3 py-1 rounded-full text-xs font-semibold transition-all duration-200 cursor-pointer"
          :class="lang === 'ru' ? 'bg-indigo-600 text-white shadow-sm' : 'text-slate-400 hover:text-slate-200'"
        >
          🇷🇺 РУС
        </button>
      </div>

      <!-- Telegram Mini App Shortcut (Before and After onboarding) -->
      <a
        v-if="info?.tma_link"
        :href="info.tma_link"
        target="_blank"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 bg-sky-500/10 hover:bg-sky-500/20 text-sky-400 border border-sky-500/30 rounded-full text-xs font-semibold transition-all backdrop-blur-md shadow-sm"
      >
        <svg class="w-3.5 h-3.5 fill-current" viewBox="0 0 24 24">
          <path d="M12 0C5.373 0 0 5.373 0 12s5.373 12 12 12 12-5.373 12-12S18.627 0 12 0zm5.894 8.221l-1.97 9.28c-.145.658-.537.818-1.084.508l-3-2.21-1.446 1.394c-.16.16-.295.295-.605.295l.213-3.053 5.56-5.023c.242-.213-.054-.333-.373-.121l-6.871 4.326-2.962-.924c-.643-.204-.657-.643.136-.953l11.57-4.458c.538-.196 1.006.128.832.943z"/>
        </svg>
        <span>{{ lang === 'kz' ? 'Telegram TMA' : 'Telegram TMA' }}</span>
      </a>
    </header>

    <!-- Main Container (Centered Smartphone Frame on Desktop) -->
    <main class="relative z-10 w-full max-w-md mx-auto flex-1 flex flex-col justify-start px-4 py-2">
      <!-- Loading State -->
      <div v-if="loading" class="flex-1 flex flex-col items-center justify-center py-20 space-y-4">
        <div class="w-10 h-10 border-3 border-indigo-500/30 border-t-indigo-500 rounded-full animate-spin"></div>
        <p class="text-xs text-slate-400 animate-pulse font-medium">
          {{ lang === 'kz' ? 'Жүктелуде...' : 'Загрузка...' }}
        </p>
      </div>

      <!-- Disabled State -->
      <div v-else-if="!info?.is_web_onboarding_enabled" class="flex-1 flex flex-col items-center justify-center text-center p-6 space-y-4">
        <div class="w-16 h-16 rounded-3xl bg-slate-800/80 border border-slate-700 flex items-center justify-center text-3xl">
          🔒
        </div>
        <h2 class="text-lg font-bold text-white">
          {{ lang === 'kz' ? 'Тіркелу парақшасы уақытша өшірілген' : 'Страница регистрации временно отключена' }}
        </h2>
        <p class="text-xs text-slate-400 max-w-xs">
          {{ lang === 'kz' ? 'Бұл мекеме онлайн тіркелуді тоқтатты. Сұрақтар бойынша әкімшіге хабарласыңыз.' : 'Ресторан временно приостановил онлайн-регистрацию. Пожалуйста, обратитесь к персоналу.' }}
        </p>
        <a
          v-if="info?.tma_link"
          :href="info.tma_link"
          class="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-xl text-xs font-semibold shadow-lg shadow-indigo-600/30 transition-all inline-flex items-center gap-2"
        >
          <span>💬</span> {{ lang === 'kz' ? 'Telegram арқылы тіркелу' : 'Регистрация через Telegram' }}
        </a>
      </div>

      <!-- Active Onboarding Flow -->
      <div v-else class="space-y-5">
        <!-- Hero Card with Restaurant Banner and Logo -->
        <div class="relative rounded-3xl overflow-hidden border border-slate-800/80 bg-slate-900/60 backdrop-blur-xl shadow-2xl">
          <!-- Banner Image or Gradient Header -->
          <div class="h-36 w-full relative overflow-hidden bg-slate-800">
            <img
              v-if="info.settings?.banner_url"
              :src="info.settings.banner_url"
              alt="Restaurant Banner"
              class="w-full h-full object-cover"
            />
            <div
              v-else
              class="w-full h-full bg-gradient-to-br from-indigo-950 via-slate-900 to-slate-950 flex items-center justify-center"
            >
              <div class="text-center opacity-40">
                <span class="text-4xl block">✨</span>
              </div>
            </div>
            <!-- Gradient Overlay for Contrast -->
            <div class="absolute inset-0 bg-gradient-to-t from-slate-900 via-transparent to-black/20"></div>
          </div>

          <!-- Logo & Header info -->
          <div class="px-5 pb-5 pt-0 relative">
            <div class="flex items-end justify-between -mt-10 mb-3">
              <div class="w-20 h-20 rounded-2xl border-3 border-slate-900 bg-slate-800 overflow-hidden shadow-xl flex items-center justify-center flex-shrink-0">
                <img
                  v-if="info.branding?.logo_url"
                  :src="info.branding.logo_url"
                  alt="Logo"
                  class="w-full h-full object-cover"
                />
                <span v-else class="text-2xl font-black text-indigo-400">
                  {{ (info.organization_name || 'R').charAt(0) }}
                </span>
              </div>

              <!-- Welcome Bonus Badge (if available) -->
              <div
                v-if="bonusText"
                class="px-3 py-1.5 rounded-full text-[11px] font-bold bg-amber-500/15 border border-amber-500/30 text-amber-300 shadow-sm flex items-center gap-1.5"
              >
                <span>🎁</span>
                <span>{{ bonusText }}</span>
              </div>
            </div>

            <h1 class="text-xl font-bold text-white tracking-tight">
              {{ info.organization_name }}
            </h1>
            <p class="text-xs text-indigo-400 font-medium mt-0.5">
              {{ heroTitle }}
            </p>
            <p class="text-xs text-slate-400 mt-1 leading-relaxed">
              {{ heroSubtitle }}
            </p>
          </div>
        </div>

        <!-- NO WHATSAPP NOTIFICATION (Displayed instead of OTP input when number is not registered on WhatsApp) -->
        <div
          v-if="noWhatsappError"
          id="notice-no-whatsapp"
          class="bg-slate-900/80 border border-amber-500/40 rounded-3xl p-6 backdrop-blur-xl shadow-2xl space-y-5 text-center animate-fade-in"
        >
          <div class="w-16 h-16 mx-auto rounded-3xl bg-amber-500/20 text-amber-400 flex items-center justify-center text-3xl border border-amber-500/30 shadow-lg">
            ⚠️
          </div>

          <div class="space-y-2">
            <h3 class="text-base font-bold text-white tracking-tight">
              {{ lang === 'kz' ? 'Бұл нөмірде WhatsApp жоқ!' : 'На данном номере нет WhatsApp!' }}
            </h3>
            <p class="text-xs text-slate-300 leading-relaxed max-w-sm mx-auto">
              {{ lang === 'kz'
                ? `«${formattedPhoneNumber}» нөмірі WhatsApp жүйесінде тіркелмеген. Растау коды тек WhatsApp арқылы жіберіледі. Тіркелу үшін белсенді WhatsApp бар нөмірді енгізіңіз.`
                : `Номер «${formattedPhoneNumber}» не зарегистрирован в WhatsApp. Проверочный код не может быть доставлен. Для регистрации укажите номер с активным WhatsApp.`
              }}
            </p>
          </div>

          <div class="p-3 bg-slate-950/60 border border-slate-800 rounded-2xl flex items-center gap-3 text-left">
            <div class="w-7 h-7 rounded-lg bg-emerald-500/10 text-emerald-400 flex items-center justify-center text-sm flex-shrink-0">
              💬
            </div>
            <p class="text-[11px] text-slate-400 leading-tight">
              {{ lang === 'kz'
                ? 'Қате енгізілсе, телефон нөмірін тексеріп, қайта жазыңыз.'
                : 'Проверьте правильность ввода или укажите другой номер с WhatsApp.'
              }}
            </p>
          </div>

          <button
            v-if="hasTelegramAuth"
            id="btn-fallback-telegram-nowhatsapp"
            type="button"
            @click="startTelegramAuth"
            :disabled="initializingTg"
            class="w-full py-3.5 px-4 rounded-xl text-xs font-semibold text-white bg-[#2AABEE] hover:bg-[#229ED9] shadow-xl shadow-sky-500/20 transition-all duration-200 flex items-center justify-center gap-2 cursor-pointer active:scale-98 disabled:opacity-50"
          >
            <span v-if="initializingTg" class="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
            <template v-else>
              <svg class="w-4 h-4 fill-current" viewBox="0 0 24 24">
                <path d="M12 0C5.373 0 0 5.373 0 12s5.373 12 12 12 12-5.373 12-12S18.627 0 12 0zm5.894 8.221l-1.97 9.28c-.145.658-.537.818-1.084.508l-3-2.21-1.446 1.394c-.16.16-.295.295-.605.295l.213-3.053 5.56-5.023c.242-.213-.054-.333-.373-.121l-6.871 4.326-2.962-.924c-.643-.204-.657-.643.136-.953l11.57-4.458c.538-.196 1.006.128.832.943z"/>
              </svg>
              <span>{{ lang === 'kz' ? 'Telegram арқылы тіркелу' : 'Войти через Telegram' }}</span>
            </template>
          </button>

          <button
            id="btn-change-phone-nowhatsapp"
            type="button"
            @click="changePhoneAfterNoWhatsapp"
            class="w-full py-3.5 px-4 rounded-xl text-xs font-semibold text-white shadow-xl transition-all duration-200 flex items-center justify-center gap-2 cursor-pointer active:scale-98"
            :style="{ backgroundColor: accentColor }"
          >
            ← {{ lang === 'kz' ? 'Басқа телефон нөмірін енгізу' : 'Указать другой номер телефона' }}
          </button>
        </div>

        <!-- STEP 0: Method Selection (Telegram & WhatsApp) -->
        <div
          v-else-if="step === 'method'"
          class="bg-slate-900/70 border border-slate-800 rounded-3xl p-5 backdrop-blur-xl shadow-xl space-y-4 animate-fade-in"
        >
          <div class="space-y-1 text-center">
            <h2 class="text-base font-bold text-white">
              {{ lang === 'kz' ? 'Кіру немесе тіркелу' : 'Вход или регистрация' }}
            </h2>
            <p class="text-xs text-slate-400 leading-relaxed">
              {{ hasBothMethods
                ? (lang === 'kz' ? 'Лоялдық картасын алу үшін ыңғайлы тәсілді таңдаңыз' : 'Выберите удобный способ для получения карты лояльности')
                : (lang === 'kz' ? 'Нөміріңізді Telegram арқылы жылдам растаңыз' : 'Быстро подтвердите номер телефона через Telegram')
              }}
            </p>
          </div>

          <div v-if="errorMessage" class="p-3 bg-rose-950/50 border border-rose-800/60 rounded-xl text-xs text-rose-300 leading-tight">
            {{ errorMessage }}
          </div>

          <div class="space-y-3 pt-1">
            <!-- Telegram Auth Button -->
            <button
              v-if="hasTelegramAuth"
              id="btn-choose-telegram"
              type="button"
              @click="startTelegramAuth"
              :disabled="initializingTg"
              class="w-full py-3.5 px-4 rounded-2xl bg-[#2AABEE] hover:bg-[#229ED9] active:scale-[0.99] text-white shadow-xl shadow-sky-500/20 transition-all duration-200 flex items-center justify-between gap-3 cursor-pointer disabled:opacity-60"
            >
              <div class="flex items-center gap-3 text-left">
                <div class="w-10 h-10 rounded-xl bg-white/15 flex items-center justify-center flex-shrink-0">
                  <span v-if="initializingTg" class="w-5 h-5 border-2 border-white/40 border-t-white rounded-full animate-spin"></span>
                  <svg v-else class="w-5 h-5 fill-current" viewBox="0 0 24 24">
                    <path d="M12 0C5.373 0 0 5.373 0 12s5.373 12 12 12 12-5.373 12-12S18.627 0 12 0zm5.894 8.221l-1.97 9.28c-.145.658-.537.818-1.084.508l-3-2.21-1.446 1.394c-.16.16-.295.295-.605.295l.213-3.053 5.56-5.023c.242-.213-.054-.333-.373-.121l-6.871 4.326-2.962-.924c-.643-.204-.657-.643.136-.953l11.57-4.458c.538-.196 1.006.128.832.943z"/>
                  </svg>
                </div>
                <div>
                  <div class="text-sm font-bold leading-tight">
                    {{ lang === 'kz' ? 'Telegram арқылы кіру' : 'Войти через Telegram' }}
                  </div>
                  <div class="text-[11px] text-white/85 mt-0.5">
                    {{ lang === 'kz' ? 'SMS және кодсыз — 1 батырмамен' : 'Без SMS и кодов — в 1 клик' }}
                  </div>
                </div>
              </div>
              <span class="text-white/90 text-base font-bold pr-1">→</span>
            </button>

            <!-- WhatsApp Auth Button -->
            <button
              v-if="hasWhatsappAuth"
              id="btn-choose-whatsapp"
              type="button"
              @click="selectWhatsappAuth"
              class="w-full py-3.5 px-4 rounded-2xl bg-emerald-600/90 hover:bg-emerald-500 active:scale-[0.99] text-white shadow-xl shadow-emerald-600/20 border border-emerald-400/20 transition-all duration-200 flex items-center justify-between gap-3 cursor-pointer"
            >
              <div class="flex items-center gap-3 text-left">
                <div class="w-10 h-10 rounded-xl bg-white/15 flex items-center justify-center flex-shrink-0 text-lg">
                  💬
                </div>
                <div>
                  <div class="text-sm font-bold leading-tight">
                    {{ lang === 'kz' ? 'WhatsApp арқылы кіру' : 'Войти через WhatsApp' }}
                  </div>
                  <div class="text-[11px] text-white/85 mt-0.5">
                    {{ lang === 'kz' ? 'WhatsApp-қа келетін код арқылы' : 'По коду подтверждения в WhatsApp' }}
                  </div>
                </div>
              </div>
              <span class="text-white/90 text-base font-bold pr-1">→</span>
            </button>
          </div>

          <div class="pt-1 text-center">
            <a
              href="/privacy"
              target="_blank"
              rel="noopener noreferrer"
              class="text-[11px] text-slate-400 hover:text-slate-200 underline decoration-slate-600 transition-colors"
            >
              {{ lang === 'kz' ? 'Құпиялылық саясаты' : 'Политика конфиденциальности' }}
            </a>
          </div>
        </div>

        <!-- STEP 1-TG: Waiting for Telegram confirmation (Reference UX) -->
        <div
          v-else-if="step === 'telegram_wait'"
          class="bg-slate-900/75 border border-slate-800 rounded-3xl p-5 backdrop-blur-xl shadow-xl space-y-4 animate-fade-in"
        >
          <div class="space-y-1.5">
            <h2 class="text-lg font-bold text-white tracking-tight">
              {{ lang === 'kz' ? 'Telegram-да кіруді растаңыз' : 'Подтвердите вход в Telegram' }}
            </h2>
            <p class="text-xs text-slate-400 leading-relaxed">
              {{ lang === 'kz'
                ? `Нөмір ${info?.organization_name || ''} ботындағы чатта расталады — SMS-код қажет емес.`
                : `Номер подтверждается в чате с ботом ${info?.organization_name || ''} — код из SMS не нужен.`
              }}
            </p>
          </div>

          <!-- 3-Step Guide Card -->
          <div class="bg-slate-950/75 border border-slate-800 rounded-2xl p-4 space-y-3">
            <div class="flex items-start gap-3">
              <span class="w-5 h-5 rounded-full bg-sky-500/20 text-sky-400 text-[11px] font-bold flex items-center justify-center flex-shrink-0 mt-0.5">1</span>
              <p class="text-xs text-slate-200 leading-snug">
                {{ lang === 'kz' ? `${info?.organization_name || ''} ботымен чатты ашыңыз` : `Откройте чат с ботом ${info?.organization_name || ''}` }}
              </p>
            </div>
            <div class="flex items-start gap-3">
              <span class="w-5 h-5 rounded-full bg-sky-500/20 text-sky-400 text-[11px] font-bold flex items-center justify-center flex-shrink-0 mt-0.5">2</span>
              <p class="text-xs text-slate-200 leading-snug">
                <template v-if="tgStatus === 'awaiting_confirm'">
                  {{ lang === 'kz' ? 'Чатта «✅ Кіру» батырмасын басыңыз' : 'Нажмите «✅ Войти» в чате с ботом' }}
                </template>
                <template v-else>
                  {{ lang === 'kz' ? '«📱 Нөмірмен бөлісу» батырмасын басыңыз' : 'Нажмите «📱 Поделиться номером»' }}
                </template>
              </p>
            </div>
            <div class="flex items-start gap-3">
              <span class="w-5 h-5 rounded-full bg-sky-500/20 text-sky-400 text-[11px] font-bold flex items-center justify-center flex-shrink-0 mt-0.5">3</span>
              <p class="text-xs text-slate-200 leading-snug">
                {{ lang === 'kz' ? 'Осында оралыңыз — кіру автоматты түрде аяқталады' : 'Вернитесь сюда — вход завершится сам' }}
              </p>
            </div>

            <!-- Live waiting indicator -->
            <div class="pt-2 border-t border-slate-800/80 flex items-center gap-2 text-xs">
              <template v-if="tgStatus === 'expired'">
                <span class="w-2 h-2 rounded-full bg-amber-400 flex-shrink-0"></span>
                <span class="text-amber-300 font-medium">
                  {{ lang === 'kz' ? 'Күту уақыты аяқталды. Қайта бастап көріңіз.' : 'Время ожидания истекло. Попробуйте снова.' }}
                </span>
              </template>
              <template v-else>
                <span class="w-2 h-2 rounded-full bg-sky-400 animate-pulse flex-shrink-0"></span>
                <span class="text-slate-400">
                  {{ tgStatus === 'awaiting_contact'
                    ? (lang === 'kz' ? 'Ботта нөміріңізбен бөлісуіңізді күтудеміз...' : 'Ждём, пока вы поделитесь номером в боте...')
                    : tgStatus === 'awaiting_confirm'
                      ? (lang === 'kz' ? 'Ботта «Кіру» батырмасын басуыңызды күтудеміз...' : 'Ждём нажатия «Войти» в Telegram...')
                      : (lang === 'kz' ? 'Растауды күтудеміз...' : 'Ждём подтверждение...')
                  }}
                </span>
              </template>
            </div>
          </div>

          <!-- Desktop QR Code for scanning with phone -->
          <div v-if="deviceOS === 'other' && tgDeepLinkQr && tgStatus !== 'expired'" class="flex flex-col items-center gap-2 py-1">
            <div class="bg-white p-2.5 rounded-2xl shadow-lg">
              <img :src="tgDeepLinkQr" alt="Telegram QR" class="w-36 h-36 object-contain" />
            </div>
            <p class="text-[11px] text-slate-400 text-center">
              {{ lang === 'kz' ? 'Немесе телефон камерасымен QR-кодты сканерлеңіз' : 'Или отсканируйте QR-код камерой смартфона' }}
            </p>
          </div>

          <div v-if="errorMessage" class="p-3 bg-rose-950/50 border border-rose-800/60 rounded-xl text-xs text-rose-300 leading-tight">
            {{ errorMessage }}
          </div>

          <!-- Open Telegram Again / Restart Button -->
          <div class="space-y-2.5 pt-1">
            <button
              v-if="tgStatus === 'expired'"
              type="button"
              @click="startTelegramAuth"
              :disabled="initializingTg"
              class="w-full py-3.5 px-4 rounded-2xl bg-[#2AABEE] hover:bg-[#229ED9] text-white text-sm font-semibold shadow-xl shadow-sky-500/20 flex items-center justify-center gap-2 transition-all cursor-pointer"
            >
              <span>↺</span>
              <span>{{ lang === 'kz' ? 'Telegram-ды қайта бастау' : 'Попробовать снова' }}</span>
            </button>
            <a
              v-else-if="tgDeepLink"
              id="btn-open-telegram-again"
              :href="tgDeepLink"
              :target="deviceOS === 'other' ? '_blank' : '_self'"
              rel="noopener noreferrer"
              class="w-full py-3.5 px-4 rounded-2xl bg-[#2AABEE] hover:bg-[#229ED9] active:scale-[0.99] text-white text-sm font-semibold shadow-xl shadow-sky-500/20 flex items-center justify-center gap-2 transition-all"
            >
              <svg class="w-4 h-4 fill-current" viewBox="0 0 24 24">
                <path d="M12 0C5.373 0 0 5.373 0 12s5.373 12 12 12 12-5.373 12-12S18.627 0 12 0zm5.894 8.221l-1.97 9.28c-.145.658-.537.818-1.084.508l-3-2.21-1.446 1.394c-.16.16-.295.295-.605.295l.213-3.053 5.56-5.023c.242-.213-.054-.333-.373-.121l-6.871 4.326-2.962-.924c-.643-.204-.657-.643.136-.953l11.57-4.458c.538-.196 1.006.128.832.943z"/>
              </svg>
              <span>{{ lang === 'kz' ? 'Telegram-ды тағы ашу' : 'Открыть Telegram ещё раз' }}</span>
            </a>

            <button
              id="btn-cancel-telegram-auth"
              type="button"
              @click="cancelTelegramAuth"
              class="w-full py-2.5 text-xs font-semibold text-rose-400 hover:text-rose-300 transition-colors cursor-pointer"
            >
              {{ lang === 'kz' ? 'Бас тарту' : 'Отмена' }}
            </button>

            <div class="text-center pt-1">
              <a
                href="/privacy"
                target="_blank"
                rel="noopener noreferrer"
                class="text-[11px] text-slate-500 hover:text-slate-300 underline decoration-slate-700 transition-colors"
              >
                {{ lang === 'kz' ? 'Құпиялылық саясаты' : 'Политика конфиденциальности' }}
              </a>
            </div>
          </div>
        </div>

        <!-- STEP 1: Phone input -->
        <div
          v-else-if="step === 'phone'"
          class="bg-slate-900/70 border border-slate-800 rounded-3xl p-5 backdrop-blur-xl shadow-xl space-y-4"
        >
          <div class="space-y-1">
            <h2 class="text-sm font-bold text-white flex items-center gap-2">
              <span class="w-6 h-6 rounded-lg bg-indigo-500/20 text-indigo-400 flex items-center justify-center text-xs">1</span>
              {{ lang === 'kz' ? 'Телефон нөміріңізді енгізіңіз' : 'Введите ваш номер телефона' }}
            </h2>
            <p class="text-xs text-slate-400 leading-relaxed">
              {{ lang === 'kz' ? 'WhatsApp тіркелген нөмірді көрсетіңіз. Растау коды сол нөмірге жіберіледі.' : 'Укажите номер с активным WhatsApp для получения кода подтверждения.' }}
            </p>
          </div>

          <!-- WhatsApp Notice Callout -->
          <div class="p-3 bg-emerald-950/40 border border-emerald-500/30 rounded-2xl flex items-center gap-3">
            <div class="w-8 h-8 rounded-xl bg-emerald-500/20 text-emerald-400 flex items-center justify-center text-base flex-shrink-0">
              💬
            </div>
            <p class="text-[11px] text-emerald-200/90 leading-tight">
              {{ lang === 'kz' ? 'Маңызды: Растау коды тек WhatsApp арқылы жіберіледі' : 'Важно: Код подтверждения отправляется через WhatsApp' }}
            </p>
          </div>

          <!-- Phone Form -->
          <form @submit.prevent="handlePhoneSubmit" class="space-y-4">
            <div>
              <label class="block text-xs font-semibold text-slate-300 mb-1.5">
                {{ lang === 'kz' ? 'Телефон нөмірі' : 'Номер телефона' }}
              </label>
              <div class="relative">
                <span class="absolute left-4 top-1/2 -translate-y-1/2 text-sm font-mono text-slate-400 select-none">🇰🇿 +7</span>
                <input
                  id="input-onboarding-phone"
                  v-model="phoneInput"
                  @input="formatPhoneInput"
                  type="tel"
                  placeholder="(701) 000-00-00"
                  maxlength="18"
                  class="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 text-white font-mono text-base rounded-2xl pl-16 pr-4 py-3.5 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 transition-all placeholder:text-slate-600"
                  required
                  autofocus
                />
              </div>
            </div>

            <div v-if="errorMessage" class="p-3 bg-rose-950/50 border border-rose-800/60 rounded-xl text-xs text-rose-300 leading-tight">
              {{ errorMessage }}
            </div>

            <button
              id="btn-phone-submit"
              type="submit"
              :disabled="checkingPhone || cleanPhoneDigits.length < 10"
              class="w-full py-3.5 px-4 rounded-2xl text-sm font-semibold text-white shadow-xl transition-all duration-200 flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              :style="{ backgroundColor: accentColor }"
            >
              <span v-if="checkingPhone" class="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
              <span v-else>
                {{ lang === 'kz' ? 'Жалғастыру' : 'Продолжить' }} →
              </span>
            </button>

            <button
              v-if="hasTelegramAuth"
              id="btn-phone-back-method"
              type="button"
              @click="backToMethodSelection"
              class="w-full py-2.5 px-4 rounded-xl text-xs font-semibold text-slate-400 hover:text-white bg-slate-800/50 hover:bg-slate-800 border border-slate-700/70 transition-all cursor-pointer"
            >
              ← {{ lang === 'kz' ? 'Басқа тәсілді таңдау (Telegram)' : 'Выбрать другой способ (Telegram)' }}
            </button>
          </form>
        </div>

        <!-- STEP 2: Name, Birthday & Personal Data Consent (for NEW guests: WhatsApp or Telegram) -->
        <div
          v-else-if="step === 'details'"
          class="bg-slate-900/70 border border-slate-800 rounded-3xl p-5 backdrop-blur-xl shadow-xl space-y-4 animate-fade-in"
        >
          <div class="space-y-1">
            <h2 class="text-sm font-bold text-white flex items-center gap-2">
              <span class="w-6 h-6 rounded-lg bg-indigo-500/20 text-indigo-400 flex items-center justify-center text-xs">2</span>
              {{ lang === 'kz' ? 'Өзіңіз туралы мәліметтер' : 'Данные для выпуска карты' }}
            </h2>
            <p class="text-xs text-slate-400 leading-relaxed">
              {{ lang === 'kz' ? 'Картада көрсетілетін атыңыз бен туған күніңізді енгізіңіз' : 'Укажите имя для карты лояльности и дату рождения для праздничных бонусов' }}
            </p>
          </div>

          <!-- Confirmed Telegram phone badge -->
          <div
            v-if="authMethod === 'telegram' && tgVerifiedPhone"
            class="p-3 bg-sky-950/40 border border-sky-500/30 rounded-2xl flex items-center gap-2.5"
          >
            <div class="w-7 h-7 rounded-lg bg-sky-500/20 text-sky-400 flex items-center justify-center text-xs font-bold flex-shrink-0">
              ✓
            </div>
            <div class="text-[11px] leading-tight">
              <span class="font-mono font-semibold text-white">{{ tgVerifiedPhone }}</span>
              <span class="text-sky-300/90 block">
                {{ lang === 'kz' ? 'Нөмір Telegram арқылы расталды' : 'Номер подтверждён через Telegram' }}
              </span>
            </div>
          </div>

          <form @submit.prevent="handleDetailsSubmit" class="space-y-3.5">
            <div>
              <label class="block text-xs font-semibold text-slate-300 mb-1">
                {{ lang === 'kz' ? 'Атыңыз' : 'Ваше имя' }} <span class="text-rose-400">*</span>
              </label>
              <input
                id="input-first-name"
                v-model="firstName"
                type="text"
                :placeholder="lang === 'kz' ? 'Мысалы: Азамат' : 'Например: Азамат'"
                class="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 text-white text-sm rounded-xl px-4 py-3 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 transition-all placeholder:text-slate-600"
                required
              />
            </div>

            <div>
              <label class="block text-xs font-semibold text-slate-300 mb-1">
                {{ lang === 'kz' ? 'Тегіңіз' : 'Фамилия' }} <span class="text-slate-500 text-[11px]">({{ lang === 'kz' ? 'міндетті емес' : 'необязательно' }})</span>
              </label>
              <input
                id="input-last-name"
                v-model="lastName"
                type="text"
                :placeholder="lang === 'kz' ? 'Мысалы: Серіков' : 'Например: Сериков'"
                class="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 text-white text-sm rounded-xl px-4 py-3 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 transition-all placeholder:text-slate-600"
              />
            </div>

            <div>
              <label class="block text-xs font-semibold text-slate-300 mb-1">
                {{ lang === 'kz' ? 'Туған күніңіз' : 'Дата рождения' }} <span class="text-slate-500 text-[11px]">({{ lang === 'kz' ? 'сыйлықтар үшін' : 'для подарков' }})</span>
              </label>
              <input
                id="input-birthday"
                v-model="birthday"
                type="date"
                class="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 text-white text-sm rounded-xl px-4 py-3 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 transition-all placeholder:text-slate-600"
              />
            </div>

            <!-- Mandatory Personal Data Consent Checkbox (Both WhatsApp & Telegram) -->
            <label
              for="checkbox-personal-data-consent"
              class="flex items-start gap-3 p-3 rounded-xl bg-slate-950/70 border border-slate-800 hover:border-slate-700 cursor-pointer transition-colors"
            >
              <input
                id="checkbox-personal-data-consent"
                v-model="consentAccepted"
                type="checkbox"
                class="mt-0.5 w-4 h-4 rounded border-slate-600 bg-slate-900 text-indigo-500 focus:ring-indigo-500/30 cursor-pointer flex-shrink-0"
              />
              <span class="text-[11px] text-slate-300 leading-relaxed select-none">
                <template v-if="lang === 'kz'">
                  Мен
                  <a
                    href="/privacy"
                    target="_blank"
                    rel="noopener noreferrer"
                    @click.stop
                    class="text-indigo-400 hover:text-indigo-300 underline"
                  >Құпиялылық саясатына</a>
                  сәйкес дербес деректерді жинауға және өңдеуге келісім беремін <span class="text-rose-400">*</span>
                </template>
                <template v-else>
                  Я даю согласие на сбор и обработку персональных данных в соответствии с
                  <a
                    href="/privacy"
                    target="_blank"
                    rel="noopener noreferrer"
                    @click.stop
                    class="text-indigo-400 hover:text-indigo-300 underline"
                  >Политикой конфиденциальности</a>
                  <span class="text-rose-400">*</span>
                </template>
              </span>
            </label>

            <div v-if="errorMessage" class="p-3 bg-rose-950/50 border border-rose-800/60 rounded-xl text-xs text-rose-300 leading-tight">
              {{ errorMessage }}
            </div>

            <div class="flex gap-2 pt-2">
              <button
                type="button"
                @click="handleDetailsBack"
                class="py-3 px-4 rounded-xl text-xs font-semibold text-slate-400 hover:text-white bg-slate-800/60 hover:bg-slate-800 border border-slate-700 transition-all cursor-pointer"
              >
                ← {{ lang === 'kz' ? 'Артқа' : 'Назад' }}
              </button>

              <button
                id="btn-details-submit"
                type="submit"
                :disabled="sendingOtp || completingTg || !firstName.trim() || !consentAccepted"
                class="flex-1 py-3 px-4 rounded-xl text-xs font-semibold text-white shadow-xl transition-all duration-200 flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                :style="{ backgroundColor: accentColor }"
              >
                <span v-if="sendingOtp || completingTg" class="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                <span v-else-if="authMethod === 'telegram'">
                  ✓ {{ lang === 'kz' ? 'Тіркелуді аяқтау' : 'Завершить и выпустить карту' }}
                </span>
                <span v-else>
                  {{ lang === 'kz' ? 'WhatsApp-қа код жіберу' : 'Получить код в WhatsApp' }} →
                </span>
              </button>
            </div>
          </form>
        </div>

        <!-- STEP 3: OTP Verification -->
        <div
          v-else-if="step === 'otp'"
          class="bg-slate-900/70 border border-slate-800 rounded-3xl p-5 backdrop-blur-xl shadow-xl space-y-4"
        >
          <div class="space-y-1">
            <h2 class="text-sm font-bold text-white flex items-center gap-2">
              <span class="w-6 h-6 rounded-lg bg-indigo-500/20 text-indigo-400 flex items-center justify-center text-xs">
                {{ isUntrustedExistingLogin ? '🔒' : '3' }}
              </span>
              {{ isUntrustedExistingLogin
                ? (lang === 'kz' ? 'Жаңа құрылғыдан кіруді растау' : 'Подтверждение входа с нового устройства')
                : (lang === 'kz' ? 'Растау кодын енгізіңіз' : 'Введите код подтверждения')
              }}
            </h2>
            <p class="text-xs text-slate-400 leading-relaxed">
              {{ lang === 'kz' ? 'Біз мына нөмірдегі WhatsApp-қа 4-таңбалы код жібердік:' : 'Мы отправили 4-значный проверочный код в WhatsApp на номер:' }}
              <span class="font-mono text-white font-semibold block mt-0.5">{{ formattedPhoneNumber }}</span>
            </p>
          </div>

          <!-- Untrusted device explanation callout -->
          <div
            v-if="isUntrustedExistingLogin"
            class="p-3 bg-indigo-950/40 border border-indigo-500/30 rounded-2xl flex items-center gap-3"
          >
            <div class="w-8 h-8 rounded-xl bg-indigo-500/20 text-indigo-400 flex items-center justify-center text-sm flex-shrink-0">
              🛡️
            </div>
            <p class="text-[11px] text-indigo-200/90 leading-tight">
              {{ lang === 'kz'
                ? 'Сіз жүйеде тіркелгенсіз. Қауіпсіздік үшін және картаңызды осы құрылғыға 180 күнге бекіту үшін WhatsApp-тағы кодты енгізіңіз.'
                : 'Вы уже зарегистрированы. В целях безопасности и для привязки карты к этому устройству на 180 дней введите проверочный код.'
              }}
            </p>
          </div>

          <form @submit.prevent="handleVerifyOtp" class="space-y-4">
            <div>
              <input
                id="input-otp-code"
                v-model="otpCode"
                type="text"
                inputmode="numeric"
                pattern="[0-9]*"
                maxlength="6"
                placeholder="• • • •"
                class="w-full bg-slate-950 border border-slate-800 focus:border-indigo-500 text-white font-mono text-2xl text-center tracking-widest rounded-2xl py-3.5 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 transition-all placeholder:text-slate-600"
                required
                autofocus
              />
            </div>

            <div v-if="errorMessage" class="p-3 bg-rose-950/50 border border-rose-800/60 rounded-xl text-xs text-rose-300 leading-tight">
              {{ errorMessage }}
            </div>

            <!-- Resend Countdown Timer -->
            <div class="text-center text-xs text-slate-400">
              <span v-if="resendCountdown > 0">
                {{ lang === 'kz' ? `Кодты қайта жіберу: ${resendCountdown} сек` : `Повторная отправка через ${resendCountdown} сек` }}
              </span>
              <button
                v-else
                type="button"
                @click="resendOtp"
                :disabled="sendingOtp"
                class="text-indigo-400 hover:text-indigo-300 font-semibold underline cursor-pointer"
              >
                {{ lang === 'kz' ? 'Кодты қайта жіберу' : 'Отправить код повторно' }}
              </button>
            </div>

            <div class="flex gap-2 pt-2">
              <button
                type="button"
                @click="handleOtpBack"
                class="py-3 px-4 rounded-xl text-xs font-semibold text-slate-400 hover:text-white bg-slate-800/60 hover:bg-slate-800 border border-slate-700 transition-all cursor-pointer"
              >
                ← {{ lang === 'kz' ? 'Артқа' : 'Назад' }}
              </button>

              <button
                id="btn-verify-submit"
                type="submit"
                :disabled="verifyingOtp || otpCode.length < 4"
                class="flex-1 py-3 px-4 rounded-xl text-xs font-semibold text-white shadow-xl transition-all duration-200 flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50"
                :style="{ backgroundColor: accentColor }"
              >
                <span v-if="verifyingOtp" class="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                <span v-else>
                  ✓ {{ isUntrustedExistingLogin ? (lang === 'kz' ? 'Кіру және бекіту' : 'Подтвердить и войти') : (lang === 'kz' ? 'Тіркелуді аяқтау' : 'Подтвердить и выпустить') }}
                </span>
              </button>
            </div>
          </form>
        </div>

        <!-- STEP 4: SUCCESS & WALLET ADD CARD (No navigation to profile, single OS wallet button) -->
        <div
          v-else-if="step === 'success'"
          class="bg-slate-900/80 border border-slate-800 rounded-3xl p-6 backdrop-blur-xl shadow-2xl space-y-6 animate-fade-in"
        >
          <!-- Header -->
          <div class="text-center space-y-2 pt-1">
            <h2 class="text-xl font-bold text-white tracking-tight">
              {{ isExistingCustomer ? (lang === 'kz' ? 'Қайта оралуыңызбен!' : 'С возвращением!') : (lang === 'kz' ? 'Құттықтаймыз!' : 'Поздравляем!') }}
            </h2>
            <p class="text-xs text-slate-400 max-w-xs mx-auto leading-relaxed">
              {{ isExistingCustomer
                ? (lang === 'kz' ? 'Сіз лоялдық бағдарламасында тіркелгенсіз. Картаңызды смартфон кошелегіне қосыңыз:' : 'Вы уже зарегистрированы в программе лояльности. Добавьте карту в кошелек смартфона:')
                : (lang === 'kz' ? 'Сіздің жеке лоялдық картаңыз сәтті шығарылды. Әрбір тапсырыстан бонустар жинаңыз!' : 'Ваша карта лояльности успешно выпущена. Копите бонусы и получайте привилегии!')
              }}
            </p>
          </div>

          <!-- Interactive 3D Digital Loyalty Card with QR Flip -->
          <div class="card-perspective w-full">
            <div
              id="loyalty-card-flipper"
              class="card-flipper hover:scale-[1.01] active:scale-[0.99] transition-transform duration-200"
              :class="{ 'is-flipped': isCardFlipped }"
              @click="toggleCardFlip"
            >
              <!-- FRONT FACE: Digital Loyalty Card (Matching TMA layout) -->
              <div
                class="card-face card-front relative rounded-3xl p-5 text-white overflow-hidden flex flex-col justify-between h-[240px] border border-white/20 select-none shadow-2xl transition-all duration-300"
                :style="cardBackgroundStyle"
              >
                <!-- Shiny element for premium card feeling -->
                <div class="absolute top-0 -left-[60%] w-[50%] h-full bg-gradient-to-r from-transparent via-white/15 to-transparent skew-x-[-20deg] animate-card-shine pointer-events-none"></div>

                <!-- Top row: Owner Name, Tier Badge & Branding Icon -->
                <div class="flex justify-between items-start z-10">
                  <div class="flex flex-col text-left">
                    <div class="flex items-center gap-1.5 mb-1">
                      <span class="text-[9px] opacity-75 uppercase tracking-wider font-extrabold">
                        {{ lang === 'kz' ? 'Карта иесі' : 'Владелец' }}
                      </span>
                      <span v-if="resolvedTierBadge" class="text-[9px] uppercase font-mono px-2 py-0.5 bg-black/35 backdrop-blur-sm rounded-full border border-white/20 text-white font-bold">
                        {{ resolvedTierBadge }}
                      </span>
                    </div>
                    <span class="text-[17px] font-extrabold tracking-tight leading-none truncate max-w-[200px] mb-1">
                      {{ customerName }}
                    </span>
                    <span class="text-[11px] opacity-80 font-semibold tracking-wider font-mono">
                      {{ customerData?.phone || '' }}
                    </span>
                  </div>
                  
                  <!-- Small branding logo/icon -->
                  <div class="w-12 h-12 rounded-xl overflow-hidden bg-white/10 border border-white/10 flex items-center justify-center p-0.5 flex-shrink-0">
                    <img
                      v-if="info?.branding?.logo_url"
                      :src="info.branding.logo_url"
                      alt="Logo"
                      class="w-full h-full object-contain"
                    />
                    <span v-else class="text-sm font-black">{{ (info?.organization_name || 'L').charAt(0) }}</span>
                  </div>
                </div>

                <!-- Middle row: Balance & QR Flip button -->
                <div class="flex justify-between items-center z-10 my-auto">
                  <div class="flex flex-col">
                    <span class="text-[9px] opacity-75 uppercase tracking-wider font-bold mb-0.5">
                      {{ customerData?.tier?.cashback_percent ? `Кэшбэк ${customerData.tier.cashback_percent}%` : (lang === 'kz' ? 'Карта балансы' : 'Баланс карты') }}
                    </span>
                    <div class="flex items-baseline gap-1">
                      <span class="text-2xl font-black tracking-tight leading-none">
                        {{ customerData?.balance || 0 }}
                      </span>
                      <span class="text-lg font-bold opacity-85">₸</span>
                    </div>
                  </div>

                  <!-- QR Flip Button on right of middle row -->
                  <button
                    type="button"
                    @click.stop="toggleCardFlip"
                    class="px-2.5 py-1 rounded-full bg-white/15 hover:bg-white/25 active:scale-95 border border-white/15 text-white text-[11px] font-bold flex items-center gap-1.5 backdrop-blur-md shadow-sm transition-all cursor-pointer"
                    title="QR-код"
                  >
                    <span class="text-xs">↺</span>
                    <span>QR</span>
                  </button>
                </div>

                <!-- Bottom row: Card Number (Left) & Flip Action (Right) -->
                <div class="flex justify-between items-end z-10">
                  <!-- Card Number & Copy action -->
                  <div class="flex flex-col text-left">
                    <span class="text-[9px] opacity-75 uppercase tracking-wider font-bold mb-1">
                      {{ lang === 'kz' ? 'Карта нөмірі' : 'Номер карты' }}
                    </span>
                    <div class="flex items-center gap-2">
                      <span class="font-mono text-xs font-bold tracking-wider">
                        № {{ customerData?.card_number || customerData?.phone || '•••• ••••' }}
                      </span>
                      <button
                        type="button"
                        @click.stop="copyCardNumber"
                        class="px-2 py-0.5 text-[9px] font-bold rounded bg-white/10 hover:bg-white/20 active:scale-95 border border-white/10 text-white cursor-pointer transition-all duration-200"
                      >
                        {{ isCopied ? (lang === 'kz' ? 'Көшірілді' : 'Скопировано') : (lang === 'kz' ? 'Көшіру' : 'Скопировать') }}
                      </button>
                    </div>
                  </div>

                  <!-- Flip Hint Button (Right side, hinting to flip to QR) -->
                  <div
                    @click.stop="toggleCardFlip"
                    class="flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-white/10 hover:bg-white/20 border border-white/10 text-white text-[10px] font-semibold transition-all cursor-pointer active:scale-95 shadow-sm"
                  >
                    <span>↺</span>
                    <span>{{ lang === 'kz' ? 'QR-кодты ашу' : 'Открыть QR' }}</span>
                  </div>
                </div>
              </div>

              <!-- BACK FACE: High Contrast QR Code for Cashier -->
              <div
                class="card-face card-back absolute inset-0 rounded-3xl p-4 text-white overflow-hidden flex flex-col justify-between h-[240px] border border-white/20 select-none shadow-2xl transition-all duration-300"
                :style="cardBackgroundStyle"
              >
                <!-- Shiny element for premium card feeling -->
                <div class="absolute top-0 -left-[60%] w-[50%] h-full bg-gradient-to-r from-transparent via-white/15 to-transparent skew-x-[-20deg] animate-card-shine pointer-events-none"></div>

                <!-- Top Row: Org branding & Flip back button -->
                <div class="relative z-10 flex items-center justify-between">
                  <div class="flex items-center gap-2 min-w-0 pr-2">
                    <div class="w-6 h-6 rounded-lg bg-white/20 backdrop-blur-md border border-white/30 flex items-center justify-center font-black text-xs text-white overflow-hidden flex-shrink-0">
                      <img
                        v-if="info?.branding?.logo_url"
                        :src="info.branding.logo_url"
                        alt="Logo"
                        class="w-full h-full object-contain"
                      />
                      <span v-else>{{ (info?.organization_name || 'L').charAt(0) }}</span>
                    </div>
                    <span class="text-xs font-bold tracking-wider uppercase truncate opacity-95">
                      {{ info?.organization_name }}
                    </span>
                  </div>

                  <button
                    type="button"
                    @click.stop="toggleCardFlip"
                    class="px-2.5 py-0.5 rounded-full bg-white/25 hover:bg-white/35 active:scale-95 text-white text-[10px] font-semibold flex items-center gap-1 backdrop-blur-md border border-white/30 shadow-sm transition-all cursor-pointer"
                  >
                    <span>↺</span>
                    <span>{{ lang === 'kz' ? 'Лицевая' : 'Лицевая' }}</span>
                  </button>
                </div>

                <!-- Center Area: Crisp White QR Box -->
                <div class="relative z-10 my-auto py-0.5">
                  <div class="bg-white rounded-xl p-2 shadow-xl flex flex-col items-center justify-center mx-auto max-w-[175px] w-full border border-black/10">
                    <div v-if="cardQrCodeDataUrl" class="w-24 h-24 flex items-center justify-center">
                      <img :src="cardQrCodeDataUrl" alt="Card QR Code" class="w-full h-full object-contain" />
                    </div>
                    <div v-else class="w-24 h-24 flex items-center justify-center">
                      <div class="w-6 h-6 border-2 border-slate-300 border-t-slate-800 rounded-full animate-spin"></div>
                    </div>
                    <span class="text-[11px] font-mono font-bold text-slate-900 tracking-wider mt-0.5">
                      № {{ customerData?.card_number || customerData?.phone }}
                    </span>
                  </div>
                </div>

                <!-- Bottom Area: Cashier Scan Guidance & Flip Hint -->
                <div class="relative z-10 space-y-0.5 text-center">
                  <p class="text-[10px] text-white/90 leading-tight max-w-xs mx-auto font-medium">
                    {{ lang === 'kz' ? 'Бонустар үшін QR-кодты кассирге көрсетіңіз' : 'Покажите QR-код кассиру для начисления или списания бонусов' }}
                  </p>
                  <div class="pt-0.5 border-t border-white/15 flex items-center justify-center gap-1 text-[9px] font-semibold text-white/80">
                    <span>↺</span>
                    <span>{{ lang === 'kz' ? 'Алдыңғы бетке оралу үшін басыңыз' : 'Нажмите, чтобы вернуться на лицевую сторону' }}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <!-- WALLET SECTION (Strictly by operating system, no cross-OS buttons) -->
          <div class="space-y-3 pt-2">
            <!-- 1. iOS: ONLY Apple Wallet -->
            <template v-if="deviceOS === 'ios'">
              <!-- If already added to Apple Wallet -->
              <div v-if="customerData?.wallet_type === 'apple'" class="space-y-2">
                <div class="py-3 px-4 rounded-2xl bg-emerald-950/40 border border-emerald-500/40 text-emerald-300 flex items-center justify-center gap-2 text-xs font-semibold">
                  <span>✓</span>
                  <span>{{ lang === 'kz' ? 'Карта Apple Wallet-ке қосылған' : 'Карта уже добавлена в Apple Wallet' }}</span>
                </div>
                <button
                  id="btn-readd-apple-wallet"
                  type="button"
                  @click="handleAddWallet('apple')"
                  :disabled="loadingWallet"
                  class="w-full py-2.5 px-4 rounded-xl bg-slate-900/90 hover:bg-slate-800 text-slate-300 hover:text-white font-medium text-xs border border-slate-700/60 flex items-center justify-center gap-2 transition-all cursor-pointer"
                >
                  <span v-if="loadingWallet" class="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                  <template v-else>
                    <span>↺</span>
                    <span>{{ lang === 'kz' ? 'Қайта қосу / жаңарту' : 'Переустановить / обновить карту' }}</span>
                  </template>
                </button>
              </div>

              <!-- If Apple Wallet is enabled but not yet added -->
              <button
                v-else-if="info.is_apple_wallet_enabled"
                id="btn-add-apple-wallet"
                type="button"
                @click="handleAddWallet('apple')"
                :disabled="loadingWallet"
                class="w-full py-4 px-6 rounded-2xl bg-black hover:bg-neutral-900 text-white font-semibold text-sm shadow-xl border border-neutral-700 flex items-center justify-center gap-3 transition-all duration-200 cursor-pointer active:scale-98"
              >
                <span v-if="loadingWallet" class="w-5 h-5 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                <template v-else>
                  <span class="text-2xl leading-none"></span>
                  <span>{{ lang === 'kz' ? 'Apple Wallet-ке қосу' : 'Добавить в Apple Wallet' }}</span>
                </template>
              </button>

              <div
                v-else
                id="notice-apple-wallet-disabled"
                class="p-4 rounded-2xl bg-slate-900/90 border border-slate-800 text-center space-y-1.5"
              >
                <div class="w-8 h-8 mx-auto rounded-full bg-neutral-800 border border-neutral-700 flex items-center justify-center text-sm text-neutral-300">
                  
                </div>
                <p class="text-xs font-semibold text-slate-200">
                  {{ lang === 'kz' ? 'Apple Wallet бапталмаған' : 'Apple Wallet не настроен' }}
                </p>
                <p class="text-[11px] text-slate-400 leading-relaxed max-w-xs mx-auto">
                  {{ lang === 'kz'
                    ? 'Бұл мекеме үшін Apple Wallet картасын шығару әлі бапталмаған.'
                    : 'Для данной компании не настроено добавление карты в Apple Wallet.'
                  }}
                </p>
              </div>
            </template>

            <!-- 2. Android: ONLY Google Wallet -->
            <template v-else-if="deviceOS === 'android'">
              <!-- If already added to Google Wallet -->
              <div v-if="customerData?.wallet_type === 'google'" class="space-y-2">
                <div class="py-3 px-4 rounded-2xl bg-emerald-950/40 border border-emerald-500/40 text-emerald-300 flex items-center justify-center gap-2 text-xs font-semibold">
                  <span>✓</span>
                  <span>{{ lang === 'kz' ? 'Карта Google Wallet-ке қосылған' : 'Карта уже добавлена в Google Кошелек' }}</span>
                </div>
                <button
                  id="btn-readd-google-wallet"
                  type="button"
                  @click="handleAddWallet('google')"
                  :disabled="loadingWallet"
                  class="w-full py-2.5 px-4 rounded-xl bg-slate-900/90 hover:bg-slate-800 text-slate-300 hover:text-white font-medium text-xs border border-slate-700/60 flex items-center justify-center gap-2 transition-all cursor-pointer"
                >
                  <span v-if="loadingWallet" class="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                  <template v-else>
                    <span>↺</span>
                    <span>{{ lang === 'kz' ? 'Қайта қосу / ашу' : 'Переустановить / открыть карту' }}</span>
                  </template>
                </button>
              </div>

              <!-- If Google Wallet is enabled but not yet added -->
              <button
                v-else-if="info.is_google_wallet_enabled"
                id="btn-add-google-wallet"
                type="button"
                @click="handleAddWallet('google')"
                :disabled="loadingWallet"
                class="w-full py-4 px-6 rounded-2xl bg-slate-900 hover:bg-slate-850 text-white font-semibold text-sm shadow-xl border border-slate-700 flex items-center justify-center gap-3 transition-all duration-200 cursor-pointer active:scale-98"
              >
                <span v-if="loadingWallet" class="w-5 h-5 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                <template v-else>
                  <span class="w-6 h-6 rounded-lg bg-sky-500/20 text-sky-400 flex items-center justify-center text-xs font-black">G</span>
                  <span>{{ lang === 'kz' ? 'Google Wallet-ке қосу' : 'Добавить в Google Кошелек' }}</span>
                </template>
              </button>

              <div
                v-else
                id="notice-google-wallet-disabled"
                class="p-4 rounded-2xl bg-slate-900/90 border border-slate-800 text-center space-y-1.5"
              >
                <div class="w-8 h-8 mx-auto rounded-full bg-sky-500/10 border border-sky-500/20 flex items-center justify-center text-xs font-bold text-sky-400">
                  G
                </div>
                <p class="text-xs font-semibold text-slate-200">
                  {{ lang === 'kz' ? 'Google Кошелек бапталмаған' : 'Google Кошелек не настроен' }}
                </p>
                <p class="text-[11px] text-slate-400 leading-relaxed max-w-xs mx-auto">
                  {{ lang === 'kz'
                    ? 'Бұл мекеме үшін Google Wallet картасын шығару әлі бапталмаған.'
                    : 'Для данной компании не настроено добавление карты в Google Кошелек.'
                  }}
                </p>
              </div>
            </template>

            <!-- 3. Other systems (Desktop Windows, Mac, Linux): No wallet buttons -->
            <template v-else>
              <div
                id="notice-desktop-wallet"
                class="p-3.5 rounded-2xl bg-slate-900/60 border border-slate-800 text-center space-y-1"
              >
                <p class="text-[11px] text-slate-400 leading-relaxed">
                  {{ lang === 'kz'
                    ? 'Картаны телефон кошелегіне (Apple Wallet / Google Wallet) қосу үшін парақшаны смартфоннан ашыңыз.'
                    : 'Для добавления карты в кошелек (Apple Wallet / Google Wallet) откройте эту страницу со смартфона.'
                  }}
                </p>
              </div>
            </template>

            <!-- Notice when wallet added or link opened -->
            <div v-if="walletMessage" class="p-3.5 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-center space-y-1 animate-fade-in shadow-lg">
              <div class="flex items-center justify-center gap-2 font-bold text-xs">
                <span class="w-4 h-4 rounded-full bg-emerald-500/20 flex items-center justify-center text-[10px]">✓</span>
                <span>{{ walletMessage }}</span>
              </div>
              <p class="text-[11px] text-emerald-400/80">
                {{ lang === 'kz' ? 'Карта смартфон кошелегінде сақталды' : 'Карта сохранена в приложении вашего смартфона' }}
              </p>
            </div>

            <!-- Telegram Mini App link (Always visible after registration) -->
            <div class="pt-3 border-t border-slate-800 text-center space-y-2">
              <p class="text-[11px] text-slate-400">
                {{ lang === 'kz' ? 'Тапсырыс беру және бонустарды көру үшін Telegram-да ашыңыз:' : 'Для заказов и баланса баллов откройте Telegram Mini App:' }}
              </p>
              <a
                v-if="info.tma_link"
                :href="info.tma_link"
                target="_blank"
                class="w-full py-3 px-4 rounded-xl bg-sky-500/10 hover:bg-sky-500/20 text-sky-400 border border-sky-500/30 text-xs font-semibold flex items-center justify-center gap-2 transition-all"
              >
                <svg class="w-4 h-4 fill-current" viewBox="0 0 24 24">
                  <path d="M12 0C5.373 0 0 5.373 0 12s5.373 12 12 12 12-5.373 12-12S18.627 0 12 0zm5.894 8.221l-1.97 9.28c-.145.658-.537.818-1.084.508l-3-2.21-1.446 1.394c-.16.16-.295.295-.605.295l.213-3.053 5.56-5.023c.242-.213-.054-.333-.373-.121l-6.871 4.326-2.962-.924c-.643-.204-.657-.643.136-.953l11.57-4.458c.538-.196 1.006.128.832.943z"/>
                </svg>
                <span>{{ lang === 'kz' ? 'Telegram Mini App-та ашу' : 'Открыть в Telegram Mini App' }}</span>
              </a>
            </div>

            <!-- Logout / Switch Account Action -->
            <div class="pt-2 text-center">
              <button
                id="btn-logout-device"
                type="button"
                @click="handleLogoutDevice"
                class="text-[11px] text-slate-500 hover:text-slate-300 transition-colors underline cursor-pointer inline-flex items-center gap-1.5"
              >
                <span>⇄</span>
                <span>{{ lang === 'kz' ? 'Басқа телефон нөмірімен кіру' : 'Войти под другим номером' }}</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </main>

    <!-- Modal: Wallet Card Added Success -->
    <div
      v-if="showWalletModal"
      class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-md animate-fade-in"
      @click.self="showWalletModal = false"
    >
      <div
        class="w-full max-w-sm bg-slate-900 border border-slate-700/80 rounded-3xl p-6 text-center space-y-4 shadow-2xl relative overflow-hidden"
      >
        <!-- Background subtle glow -->
        <div class="absolute -top-12 -right-12 w-32 h-32 bg-emerald-500/10 rounded-full blur-2xl pointer-events-none"></div>

        <!-- Success Icon -->
        <div class="w-16 h-16 mx-auto rounded-full bg-emerald-500/20 border border-emerald-500/40 text-emerald-400 flex items-center justify-center text-2xl shadow-lg">
          ✓
        </div>

        <div class="space-y-1.5">
          <h3 class="text-lg font-bold text-white">
            {{ walletModalType === 'apple'
              ? (lang === 'kz' ? 'Apple Wallet-ке қосылды!' : 'Карта добавлена в Apple Wallet!')
              : (lang === 'kz' ? 'Google Кошелекке қосылды!' : 'Карта добавлена в Google Кошелек!')
            }}
          </h3>
          <p class="text-xs text-slate-400 leading-relaxed max-w-xs mx-auto">
            {{ lang === 'kz'
              ? 'Лоялдық картаңыз сәтті сақталды. Оны кассада кез келген уақытта кошелек қосымшасынан көрсете аласыз.'
              : 'Ваша карта лояльности успешно сохранена. Вы можете открывать её в приложении кошелька и показывать на кассе для накопления и списания бонусов.'
            }}
          </p>
        </div>

        <div class="pt-2 space-y-2">
          <button
            type="button"
            @click="showWalletModal = false"
            class="w-full py-3 px-4 rounded-xl text-xs font-semibold text-white bg-emerald-600 hover:bg-emerald-500 shadow-lg shadow-emerald-900/30 transition-all cursor-pointer"
          >
            {{ lang === 'kz' ? 'Жақсы, түсінікті' : 'Отлично, понятно' }}
          </button>

          <button
            v-if="walletModalUrl"
            type="button"
            @click="reopenWalletUrl"
            class="w-full py-2.5 px-4 rounded-xl text-xs font-medium text-slate-400 hover:text-white bg-slate-800/60 hover:bg-slate-800 border border-slate-700/60 transition-all cursor-pointer flex items-center justify-center gap-1.5"
          >
            <span>↺</span>
            <span>{{ lang === 'kz' ? 'Картаны қайта ашу' : 'Открыть карту повторно' }}</span>
          </button>
        </div>
      </div>
    </div>

    <!-- Footer -->
    <footer class="relative z-10 w-full max-w-md mx-auto px-4 py-4 text-center text-[11px] text-slate-500 space-y-1">
      <p>© {{ new Date().getFullYear() }} {{ info?.organization_name || 'Loyalty' }}</p>
      <p>
        {{ lang === 'kz' ? 'Әзірлеген' : 'Разработано' }}
        <a
          href="https://loyalty.mevent.kz"
          target="_blank"
          rel="noopener noreferrer"
          class="text-indigo-400 hover:text-indigo-300 font-semibold underline decoration-indigo-400/40 hover:decoration-indigo-300 transition-colors"
        >
          ИП-Maditech
        </a>
      </p>
    </footer>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import axios from 'axios'
import QRCode from 'qrcode'

const route = useRoute()
const router = useRouter()
const slug = computed(() => route.params.slug)

// Language state: Kazakh (KZ) default
const lang = ref('kz')

// Step flow: 'method' | 'telegram_wait' | 'phone' | 'details' | 'otp' | 'success'
const step = ref('method')
const authMethod = ref('whatsapp') // 'whatsapp' | 'telegram'

const loading = ref(true)
const info = ref(null)
const errorMessage = ref('')
const noWhatsappError = ref(false)

// Form fields
const phoneInput = ref('')
const firstName = ref('')
const lastName = ref('')
const birthday = ref('')
const otpCode = ref('')
const consentAccepted = ref(false)

// Async states
const checkingPhone = ref(false)
const sendingOtp = ref(false)
const verifyingOtp = ref(false)
const loadingWallet = ref(false)
const walletMessage = ref('')

// Telegram Web Auth states
const initializingTg = ref(false)
const completingTg = ref(false)
const tgSessionId = ref('')
const tgDeepLink = ref('')
const tgDeepLinkQr = ref('')
const tgStatus = ref('pending')
const tgVerifiedPhone = ref('')
let tgPollInterval = null

const hasWhatsappAuth = computed(() => Boolean(info.value?.is_whatsapp_auth_enabled))
const hasTelegramAuth = computed(() => Boolean(info.value?.is_telegram_auth_enabled))
const hasBothMethods = computed(() => hasWhatsappAuth.value && hasTelegramAuth.value)

function resolveInitialStep() {
  if (hasTelegramAuth.value) {
    return 'method'
  }
  authMethod.value = 'whatsapp'
  return 'phone'
}

// Customer result
const isExistingCustomer = ref(false)
const isUntrustedExistingLogin = ref(false)
const customerData = ref(null)

// 3D Card Flip & QR Code
const isCardFlipped = ref(false)
const cardQrCodeDataUrl = ref('')

function toggleCardFlip() {
  isCardFlipped.value = !isCardFlipped.value
}

const customerName = computed(() => {
  if (!customerData.value) return lang.value === 'kz' ? 'Қонақ' : 'Гость'
  return [customerData.value.first_name, customerData.value.last_name].filter(Boolean).join(' ') || (lang.value === 'kz' ? 'Қонақ' : 'Гость')
})

const resolvedTierBadge = computed(() => {
  return customerData.value?.tier?.badge || customerData.value?.tier?.name || null
})

const isCopied = ref(false)

function copyCardNumber() {
  if (isCopied.value) return
  const numToCopy = customerData.value?.card_number || customerData.value?.phone || ''
  if (!numToCopy) return

  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(numToCopy).then(() => {
      isCopied.value = true
      setTimeout(() => {
        isCopied.value = false
      }, 1500)
    }).catch(() => {})
  }
}

async function generateCardQr() {
  const codeValue = customerData.value?.card_number || customerData.value?.phone || ''
  if (!codeValue) return
  try {
    cardQrCodeDataUrl.value = await QRCode.toDataURL(String(codeValue), {
      width: 320,
      margin: 1,
      color: {
        dark: '#0f172a',
        light: '#ffffff',
      },
      errorCorrectionLevel: 'M',
    })
  } catch (err) {
    console.error('Failed to generate card QR code:', err)
  }
}

watch(
  customerData,
  (newVal) => {
    if (newVal) {
      generateCardQr()
    }
  },
  { immediate: true }
)

// Resend timer
const resendCountdown = ref(0)
let timerInterval = null

// Device detection (iOS vs Android vs other)
const deviceOS = computed(() => {
  if (typeof window === 'undefined') return 'other'
  const ua = (navigator.userAgent || navigator.vendor || window.opera || '').toLowerCase()
  const isIOS = /iphone|ipad|ipod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
  if (isIOS) return 'ios'
  if (/android/.test(ua)) return 'android'
  return 'other'
})

// Dynamic branding helpers
const accentColor = computed(() => {
  return customerData.value?.tier?.color || info.value?.brand_color || info.value?.settings?.accent_color || info.value?.branding?.design_color || '#6366f1'
})

// Premium Card Background Style driven by resolved tier or unified brand color
const cardBackgroundStyle = computed(() => {
  if (customerData.value?.tier?.banner_url) {
    const banner = customerData.value.tier.banner_url
    return {
      background: `linear-gradient(rgba(0, 0, 0, 0.3), rgba(0, 0, 0, 0.75)), url(${banner}) center/cover no-repeat`,
      color: '#ffffff',
      borderColor: 'rgba(255,255,255,0.25)',
      boxShadow: `0 20px 45px -12px rgba(0, 0, 0, 0.6), 0 0 35px -10px ${customerData.value.tier.color || '#000'}`
    }
  }
  if (customerData.value?.tier?.gradient) {
    return {
      background: customerData.value.tier.gradient,
      color: '#ffffff',
      borderColor: 'rgba(255,255,255,0.2)',
      boxShadow: `0 20px 45px -12px rgba(0, 0, 0, 0.6), 0 0 35px -10px ${customerData.value.tier.color || '#000'}`
    }
  }
  if (customerData.value?.tier?.color) {
    return {
      background: `linear-gradient(135deg, ${customerData.value.tier.color} 0%, #09090b 100%)`,
      color: '#ffffff',
      borderColor: 'rgba(255,255,255,0.2)',
      boxShadow: `0 20px 45px -12px rgba(0, 0, 0, 0.6), 0 0 35px -10px ${customerData.value.tier.color}`
    }
  }
  const color = accentColor.value || '#6366f1'
  return {
    background: `linear-gradient(135deg, ${color} 0%, #09090b 100%)`,
    color: '#ffffff',
    borderColor: 'rgba(255,255,255,0.2)',
    boxShadow: `0 20px 45px -12px rgba(0, 0, 0, 0.6), 0 0 35px -10px ${color}`
  }
})

const heroTitle = computed(() => {
  if (lang.value === 'kz') {
    return info.value?.settings?.title_kz || 'Лоялдық картасын алыңыз'
  }
  return info.value?.settings?.title_ru || 'Получите карту лояльности'
})

const heroSubtitle = computed(() => {
  if (lang.value === 'kz') {
    return info.value?.settings?.subtitle_kz || 'Тіркеліп, әрбір тапсырыстан бонустар жинаңыз!'
  }
  return info.value?.settings?.subtitle_ru || 'Зарегистрируйтесь и получайте бонусы с каждого заказа!'
})

const bonusText = computed(() => {
  if (lang.value === 'kz') {
    return info.value?.settings?.welcome_bonus_kz || ''
  }
  return info.value?.settings?.welcome_bonus_ru || ''
})

// Clean digits
const cleanPhoneDigits = computed(() => {
  return phoneInput.value.replace(/\D/g, '')
})

const formattedPhoneNumber = computed(() => {
  const d = cleanPhoneDigits.value
  if (!d) return ''
  return `+7 (${d.slice(0, 3)}) ${d.slice(3, 6)}-${d.slice(6, 8)}-${d.slice(8, 10)}`
})

function formatPhoneInput(event) {
  noWhatsappError.value = false
  errorMessage.value = ''
  let val = event.target.value.replace(/\D/g, '')

  // If 11+ digits entered (e.g. pasted +7... or 8...), strip leading 7/8 country code
  if (val.length > 10 && (val.startsWith('7') || val.startsWith('8'))) {
    val = val.substring(1)
  } else if (val.startsWith('8')) {
    // If user starts typing with 8 (domestic trunk prefix), drop 8 since +7 is already fixed
    val = val.substring(1)
  }
  val = val.substring(0, 10)

  let formatted = ''
  if (val.length > 0) {
    formatted = '(' + val.substring(0, 3)
  }
  if (val.length >= 4) {
    formatted += ') ' + val.substring(3, 6)
  }
  if (val.length >= 7) {
    formatted += '-' + val.substring(6, 8)
  }
  if (val.length >= 9) {
    formatted += '-' + val.substring(8, 10)
  }
  phoneInput.value = formatted
}

function changePhoneAfterNoWhatsapp() {
  noWhatsappError.value = false
  errorMessage.value = ''
  step.value = 'phone'
}

// Trusted Device Storage & Helpers (180 days)
const storageKey = computed(() => `loyalty_device_token_${slug.value}`)
const tgSessionStorageKey = computed(() => `loyalty_tg_auth_session_${slug.value}`)

function getStoredTgSession() {
  try {
    const raw = sessionStorage.getItem(tgSessionStorageKey.value)
    return raw ? JSON.parse(raw) : null
  } catch (e) {
    return null
  }
}

function setStoredTgSession(payload) {
  try {
    if (payload) {
      sessionStorage.setItem(tgSessionStorageKey.value, JSON.stringify(payload))
    } else {
      sessionStorage.removeItem(tgSessionStorageKey.value)
    }
  } catch (e) {}
}

function stopTgPolling() {
  if (tgPollInterval) {
    clearInterval(tgPollInterval)
    tgPollInterval = null
  }
}

function getStoredDeviceToken() {
  try {
    return localStorage.getItem(storageKey.value) || ''
  } catch (e) {
    return ''
  }
}

function setStoredDeviceToken(tok) {
  try {
    if (tok) {
      localStorage.setItem(storageKey.value, tok)
    } else {
      localStorage.removeItem(storageKey.value)
    }
  } catch (e) {}
}

function handleLogoutDevice() {
  stopTgPolling()
  setStoredTgSession(null)
  setStoredDeviceToken('')
  customerData.value = null
  isExistingCustomer.value = false
  isUntrustedExistingLogin.value = false
  phoneInput.value = ''
  firstName.value = ''
  lastName.value = ''
  birthday.value = ''
  otpCode.value = ''
  consentAccepted.value = false
  tgSessionId.value = ''
  tgDeepLink.value = ''
  tgDeepLinkQr.value = ''
  tgVerifiedPhone.value = ''
  tgStatus.value = 'pending'
  errorMessage.value = ''
  noWhatsappError.value = false
  step.value = resolveInitialStep()
}

function selectWhatsappAuth() {
  stopTgPolling()
  setStoredTgSession(null)
  authMethod.value = 'whatsapp'
  errorMessage.value = ''
  noWhatsappError.value = false
  step.value = 'phone'
}

function backToMethodSelection() {
  stopTgPolling()
  setStoredTgSession(null)
  errorMessage.value = ''
  noWhatsappError.value = false
  step.value = resolveInitialStep()
}

function handleDetailsBack() {
  errorMessage.value = ''
  if (authMethod.value === 'telegram') {
    cancelTelegramAuth()
  } else {
    step.value = 'phone'
  }
}

function handleOtpBack() {
  errorMessage.value = ''
  otpCode.value = ''
  if (isUntrustedExistingLogin.value) {
    step.value = 'phone'
  } else {
    step.value = 'details'
  }
}

async function generateTgDeepLinkQr(link) {
  if (!link) {
    tgDeepLinkQr.value = ''
    return
  }
  try {
    tgDeepLinkQr.value = await QRCode.toDataURL(link, {
      width: 280,
      margin: 1,
      color: { dark: '#0f172a', light: '#ffffff' },
      errorCorrectionLevel: 'M',
    })
  } catch (err) {
    tgDeepLinkQr.value = ''
  }
}

function applyTelegramSessionResult(data) {
  if (!data) return false

  if (data.status === 'completed' && data.customer) {
    stopTgPolling()
    setStoredTgSession(null)
    if (data.device_token) {
      setStoredDeviceToken(data.device_token)
    }
    customerData.value = data.customer
    isExistingCustomer.value = Boolean(data.is_existing)
    isUntrustedExistingLogin.value = false
    step.value = 'success'
    return true
  }

  if (data.status === 'needs_details') {
    stopTgPolling()
    authMethod.value = 'telegram'
    if (data.session_id) {
      tgSessionId.value = data.session_id
    }
    isExistingCustomer.value = Boolean(data.is_existing)
    const prefill = data.prefill || {}
    tgVerifiedPhone.value = prefill.phone || ''
    firstName.value = prefill.first_name || ''
    lastName.value = prefill.last_name || ''
    birthday.value = prefill.birthday || ''
    consentAccepted.value = false
    errorMessage.value = ''
    setStoredTgSession({
      session_id: tgSessionId.value,
      deep_link: tgDeepLink.value,
    })
    step.value = 'details'
    return true
  }

  if (data.status === 'expired' || data.status === 'cancelled' || data.status === 'not_found') {
    stopTgPolling()
    setStoredTgSession(null)
    tgStatus.value = 'expired'
    return true
  }

  if (data.status) {
    tgStatus.value = data.status
  }
  return false
}

async function pollTelegramStatusOnce() {
  if (!tgSessionId.value) return false
  try {
    const res = await axios.get(`/api/loyalty/public/onboarding/${slug.value}/telegram/status/${tgSessionId.value}/`)
    return applyTelegramSessionResult(res.data)
  } catch (e) {
    if (e.response?.status === 404) {
      stopTgPolling()
      setStoredTgSession(null)
      tgStatus.value = 'expired'
    }
    return false
  }
}

function startTgPolling() {
  stopTgPolling()
  tgPollInterval = setInterval(() => {
    if (step.value === 'telegram_wait' && tgSessionId.value) {
      pollTelegramStatusOnce()
    } else {
      stopTgPolling()
    }
  }, 1800)
}

function handleVisibilityChange() {
  if (document.visibilityState === 'visible' && step.value === 'telegram_wait' && tgSessionId.value) {
    pollTelegramStatusOnce()
  }
}

async function startTelegramAuth() {
  errorMessage.value = ''
  noWhatsappError.value = false
  initializingTg.value = true
  try {
    const res = await axios.post(`/api/loyalty/public/onboarding/${slug.value}/telegram/init/`, {
      language: lang.value
    })
    authMethod.value = 'telegram'
    tgSessionId.value = res.data.session_id
    tgDeepLink.value = res.data.deep_link
    tgStatus.value = 'pending'
    setStoredTgSession({
      session_id: res.data.session_id,
      deep_link: res.data.deep_link,
    })

    if (deviceOS.value === 'other') {
      await generateTgDeepLinkQr(res.data.deep_link)
    }

    step.value = 'telegram_wait'
    startTgPolling()

    if (res.data.deep_link) {
      if (deviceOS.value === 'other') {
        window.open(res.data.deep_link, '_blank', 'noopener,noreferrer')
      } else {
        window.location.href = res.data.deep_link
      }
    }
  } catch (e) {
    errorMessage.value = e.response?.data?.error || (lang.value === 'kz' ? 'Telegram арқылы кіруді бастау мүмкін болмады' : 'Не удалось запустить вход через Telegram')
  } finally {
    initializingTg.value = false
  }
}

function cancelTelegramAuth() {
  stopTgPolling()
  setStoredTgSession(null)
  tgSessionId.value = ''
  tgDeepLink.value = ''
  tgDeepLinkQr.value = ''
  tgVerifiedPhone.value = ''
  tgStatus.value = 'pending'
  errorMessage.value = ''
  step.value = resolveInitialStep()
}

async function loadInfo() {
  loading.value = true
  errorMessage.value = ''
  try {
    const res = await axios.get(`/api/loyalty/public/onboarding/${slug.value}/info/`)
    info.value = res.data

    if (!info.value?.is_web_onboarding_enabled) {
      return
    }

    // 1. Handle fallback return link from Telegram bot (?tg_auth=<exchange_code>)
    const tgAuthCode = typeof route.query.tg_auth === 'string' ? route.query.tg_auth.trim() : ''
    if (tgAuthCode) {
      router.replace({ query: { ...route.query, tg_auth: undefined } }).catch(() => {})
      try {
        const exchangeRes = await axios.post(`/api/loyalty/public/onboarding/${slug.value}/telegram/exchange/`, {
          exchange_code: tgAuthCode
        })
        if (applyTelegramSessionResult(exchangeRes.data)) {
          return
        }
      } catch (e) {
        errorMessage.value = e.response?.data?.error || (lang.value === 'kz' ? 'Сілтеме мерзімі аяқталды. Қайта кіріп көріңіз.' : 'Ссылка устарела. Пожалуйста, войдите снова.')
      }
    }

    // 2. Check trusted device session for instant zero-click return
    const storedToken = getStoredDeviceToken()
    if (storedToken) {
      try {
        const sessionRes = await axios.post(`/api/loyalty/public/onboarding/${slug.value}/session/`, {
          device_token: storedToken
        })
        if (sessionRes.data?.authenticated && sessionRes.data?.customer) {
          customerData.value = sessionRes.data.customer
          isExistingCustomer.value = true
          step.value = 'success'
          return
        } else {
          setStoredDeviceToken('')
        }
      } catch (e) {
        setStoredDeviceToken('')
      }
    }

    // 3. Recover pending Telegram auth session if mobile browser reloaded the tab
    const savedTg = getStoredTgSession()
    if (savedTg?.session_id && hasTelegramAuth.value) {
      tgSessionId.value = savedTg.session_id
      tgDeepLink.value = savedTg.deep_link || ''
      const handled = await pollTelegramStatusOnce()
      if (handled && (step.value === 'success' || step.value === 'details')) {
        return
      }
      if (!handled && ['pending', 'awaiting_contact', 'awaiting_confirm'].includes(tgStatus.value)) {
        authMethod.value = 'telegram'
        if (deviceOS.value === 'other' && tgDeepLink.value) {
          await generateTgDeepLinkQr(tgDeepLink.value)
        }
        step.value = 'telegram_wait'
        startTgPolling()
        return
      }
    }

    // 4. Default entry screen (2 buttons when Telegram is active, or direct phone when WhatsApp-only)
    step.value = resolveInitialStep()
  } catch (e) {
    errorMessage.value = e.response?.data?.error || 'Заведение не найдено'
  } finally {
    loading.value = false
  }
}

// Reusable WhatsApp OTP dispatcher
async function sendOtpForPhone(fullPhone) {
  sendingOtp.value = true
  try {
    await axios.post(`/api/loyalty/public/onboarding/${slug.value}/send-otp/`, {
      phone: fullPhone
    })
    step.value = 'otp'
    startCountdown(60)
  } catch (e) {
    if (e.response?.data?.error_code === 'NO_WHATSAPP') {
      noWhatsappError.value = true
    } else {
      errorMessage.value = e.response?.data?.error || (lang.value === 'kz' ? 'Код жіберу мүмкін болмады' : 'Не удалось отправить код')
    }
  } finally {
    sendingOtp.value = false
  }
}

// 1. Submit Phone
async function handlePhoneSubmit() {
  errorMessage.value = ''
  noWhatsappError.value = false
  const digits = cleanPhoneDigits.value
  if (digits.length < 10) {
    errorMessage.value = lang.value === 'kz' ? 'Телефон нөмірін толық енгізіңіз' : 'Введите полный номер телефона'
    return
  }

  const fullPhone = `+7${digits}`
  checkingPhone.value = true
  try {
    const res = await axios.post(`/api/loyalty/public/onboarding/${slug.value}/check-phone/`, {
      phone: fullPhone,
      device_token: getStoredDeviceToken()
    })

    if (res.data.exists) {
      if (res.data.is_trusted_device && res.data.customer) {
        // Trusted device: Instant login without OTP!
        isExistingCustomer.value = true
        isUntrustedExistingLogin.value = false
        customerData.value = res.data.customer
        step.value = 'success'
      } else {
        // Untrusted device: Customer already exists, protect data and request OTP confirmation
        isExistingCustomer.value = true
        isUntrustedExistingLogin.value = true
        await sendOtpForPhone(fullPhone)
      }
    } else {
      // New customer: ask for Name, details & consent first
      authMethod.value = 'whatsapp'
      isExistingCustomer.value = false
      isUntrustedExistingLogin.value = false
      consentAccepted.value = false
      step.value = 'details'
    }
  } catch (e) {
    errorMessage.value = e.response?.data?.error || (lang.value === 'kz' ? 'Қате орын алды' : 'Произошла ошибка')
  } finally {
    checkingPhone.value = false
  }
}

// 2. Submit Details (Telegram complete OR WhatsApp Send OTP)
async function handleDetailsSubmit() {
  errorMessage.value = ''
  noWhatsappError.value = false
  if (!firstName.value.trim() || firstName.value.trim().length < 2) {
    errorMessage.value = lang.value === 'kz' ? 'Атыңызды дұрыс енгізіңіз (кемінде 2 әріп)' : 'Введите настоящее имя (не менее 2 букв)'
    return
  }
  if (!consentAccepted.value) {
    errorMessage.value = lang.value === 'kz'
      ? 'Жалғастыру үшін дербес деректерді өңдеуге келісім беріңіз'
      : 'Для продолжения необходимо согласие на обработку персональных данных'
    return
  }

  if (authMethod.value === 'telegram') {
    completingTg.value = true
    try {
      const res = await axios.post(`/api/loyalty/public/onboarding/${slug.value}/telegram/complete/`, {
        session_id: tgSessionId.value,
        first_name: firstName.value.trim(),
        last_name: lastName.value.trim(),
        birthday: birthday.value || null,
        language: lang.value,
        consent_accepted: true,
      })

      setStoredTgSession(null)
      if (res.data.device_token) {
        setStoredDeviceToken(res.data.device_token)
      }
      customerData.value = res.data.customer
      isExistingCustomer.value = Boolean(res.data.is_existing)
      isUntrustedExistingLogin.value = false
      step.value = 'success'
    } catch (e) {
      errorMessage.value = e.response?.data?.error || (lang.value === 'kz' ? 'Тіркелуді аяқтау мүмкін болмады' : 'Не удалось завершить регистрацию')
    } finally {
      completingTg.value = false
    }
    return
  }

  const fullPhone = `+7${cleanPhoneDigits.value}`
  await sendOtpForPhone(fullPhone)
}

// Resend OTP
async function resendOtp() {
  if (resendCountdown.value > 0 || sendingOtp.value) return
  errorMessage.value = ''
  noWhatsappError.value = false
  const fullPhone = `+7${cleanPhoneDigits.value}`
  await sendOtpForPhone(fullPhone)
}

function startCountdown(sec) {
  resendCountdown.value = sec
  clearInterval(timerInterval)
  timerInterval = setInterval(() => {
    if (resendCountdown.value > 0) {
      resendCountdown.value--
    } else {
      clearInterval(timerInterval)
    }
  }, 1000)
}

// 3. Verify OTP & Issue 180-Day Trusted Device Token
async function handleVerifyOtp() {
  errorMessage.value = ''
  const fullPhone = `+7${cleanPhoneDigits.value}`
  verifyingOtp.value = true
  try {
    const res = await axios.post(`/api/loyalty/public/onboarding/${slug.value}/verify/`, {
      phone: fullPhone,
      code: otpCode.value.trim(),
      first_name: firstName.value.trim(),
      last_name: lastName.value.trim(),
      birthday: birthday.value || null,
      language: lang.value,
      consent_accepted: isUntrustedExistingLogin.value ? true : consentAccepted.value
    })

    if (res.data.device_token) {
      setStoredDeviceToken(res.data.device_token)
    }

    customerData.value = res.data.customer
    isUntrustedExistingLogin.value = false
    step.value = 'success'
  } catch (e) {
    errorMessage.value = e.response?.data?.error || (lang.value === 'kz' ? 'Қате растау коды' : 'Неверный код подтверждения')
  } finally {
    verifyingOtp.value = false
  }
}

// 4. Add to Wallet
const showWalletModal = ref(false)
const walletModalType = ref('')
const walletModalUrl = ref('')

function reopenWalletUrl() {
  if (walletModalUrl.value) {
    window.location.href = walletModalUrl.value
  }
}

async function handleAddWallet(walletType) {
  if (!customerData.value?.id) return
  loadingWallet.value = true
  walletMessage.value = ''
  const fullPhone = customerData.value?.phone || `+7${cleanPhoneDigits.value}`
  try {
    const res = await axios.post(`/api/loyalty/public/onboarding/${slug.value}/wallet/`, {
      customer_id: customerData.value.id,
      phone: fullPhone,
      wallet_type: walletType,
      device_token: getStoredDeviceToken()
    })

    if (customerData.value) {
      customerData.value.wallet_type = walletType
    }

    const isApple = walletType === 'apple'
    walletMessage.value = isApple
      ? (lang.value === 'kz' ? 'Карта Apple Wallet-ке сәтті қосылды!' : 'Карта успешно добавлена в Apple Wallet!')
      : (lang.value === 'kz' ? 'Карта Google Wallet-ке сәтті қосылды!' : 'Карта успешно добавлена в Google Кошелек!')

    walletModalType.value = walletType
    walletModalUrl.value = res.data?.url || ''
    showWalletModal.value = true

    if (res.data?.url) {
      setTimeout(() => {
        window.location.href = res.data.url
      }, 350)
    }
  } catch (e) {
    errorMessage.value = e.response?.data?.error || (lang.value === 'kz' ? 'Кошелекке қосу мүмкін болмады' : 'Не удалось добавить карту в кошелек')
  } finally {
    loadingWallet.value = false
  }
}

onMounted(() => {
  loadInfo()
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onUnmounted(() => {
  clearInterval(timerInterval)
  stopTgPolling()
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<style scoped>
@keyframes fadeIn {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
.animate-fade-in {
  animation: fadeIn 0.3s cubic-bezier(0.16, 1, 0.3, 1) forwards;
}

/* 3D Loyalty Card Flip Animation */
.card-perspective {
  perspective: 1200px;
  -webkit-perspective: 1200px;
}

.card-flipper {
  position: relative;
  width: 100%;
  height: 240px;
  transform-style: preserve-3d;
  -webkit-transform-style: preserve-3d;
  transition: transform 0.65s cubic-bezier(0.4, 0.2, 0.2, 1);
  cursor: pointer;
  user-select: none;
  -webkit-tap-highlight-color: transparent;
}

.card-flipper.is-flipped {
  transform: rotateY(180deg);
  -webkit-transform: rotateY(180deg);
}

.card-face {
  backface-visibility: hidden;
  -webkit-backface-visibility: hidden;
  width: 100%;
  height: 240px;
}

.card-front {
  position: relative;
  z-index: 2;
  transform: rotateY(0deg);
  -webkit-transform: rotateY(0deg);
}

.card-back {
  position: absolute;
  inset: 0;
  transform: rotateY(180deg);
  -webkit-transform: rotateY(180deg);
  z-index: 1;
}

@keyframes cardShine {
  0%, 100% { left: -60%; }
  50% { left: 120%; }
}
.animate-card-shine {
  animation: cardShine 4s ease-in-out infinite;
}

@keyframes spinSlow {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}
.animate-spin-slow {
  animation: spinSlow 8s linear infinite;
}
</style>
