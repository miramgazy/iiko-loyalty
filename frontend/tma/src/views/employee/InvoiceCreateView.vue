<template>
  <div class="min-h-screen relative flex flex-col page-p overflow-x-hidden">
    <!-- Ambient gold background glow -->
    <div class="absolute w-[240px] h-[240px] rounded-full -top-[60px] -right-[40px] pointer-events-none opacity-20"
         style="background: radial-gradient(circle, var(--gold) 0%, transparent 70%);"></div>

    <!-- Header Card -->
    <div class="card-luxury p-4 text-left shadow-sm mb-4 z-10" style="margin-bottom: 16px;">
      <div class="flex items-center justify-between">
        <div>
          <h1 class="text-lg font-black text-[color:var(--text)] tracking-tight">Загрузка накладной</h1>
          <p class="text-xs text-[color:var(--muted)] font-medium mt-0.5">Приемка товаров и запуск AI</p>
        </div>
        <div v-if="filesList.length > 0" class="px-2.5 py-1 rounded-full text-xs font-black bg-[color:var(--gold)]/15 text-[color:var(--gold)] border border-[color:var(--gold)]/30">
          {{ filesList.length }} {{ filesCountWord(filesList.length) }}
        </div>
      </div>
    </div>

    <!-- SUCCESS STATE OVERLAY -->
    <div v-if="uploadSuccess" class="flex-1 flex flex-col items-center justify-center text-center z-20 py-8">
      <div class="w-20 h-20 rounded-full bg-green-500/15 border-2 border-green-500/30 flex items-center justify-center text-green-400 text-4xl mb-4 shadow-lg">
        ✓
      </div>
      <h2 class="text-xl font-black text-[color:var(--text)] mb-2">Накладная отправлена!</h2>
      <p class="text-xs text-[color:var(--muted)] max-w-xs mb-3">
        Номер документа: <span class="font-extrabold text-[color:var(--gold)] font-mono">{{ createdDocNumber }}</span>
      </p>
      <div class="card-luxury p-4 text-xs text-[color:var(--muted)] max-w-xs mb-6 text-left border border-[color:var(--border)]">
        <div class="flex items-start gap-2 mb-2">
          <span class="text-base">🤖</span>
          <span>AI извлекает товары, фасовку и суммы из {{ uploadedPagesCount }} {{ filesCountWord(uploadedPagesCount) }}.</span>
        </div>
        <div class="flex items-start gap-2">
          <span class="text-base">👩‍💼</span>
          <span>Бухгалтер проверит сопоставление и создаст приход в iiko.</span>
        </div>
      </div>

      <div class="flex flex-col gap-3 w-full max-w-xs">
        <button 
          @click="resetForm"
          class="btn-primary w-full py-3 text-xs flex items-center justify-center gap-2"
        >
          <span>📸 Загрузить еще одну накладную</span>
        </button>
        <button 
          @click="$router.push('/employee/invoices')"
          class="w-full py-3 rounded-xl font-bold text-xs bg-[color:var(--bg-secondary)] border border-[color:var(--border)] text-[color:var(--text)] active:scale-95 transition-all cursor-pointer"
        >
          <span>📋 К списку накладных</span>
        </button>
      </div>
    </div>

    <!-- MAIN FORM VIEW -->
    <div v-else class="flex flex-col z-10">
      <!-- 1. Auto-generated Draft Number Card -->
      <div class="card-luxury p-4 flex items-center justify-between mb-4 text-left">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-xl bg-[color:var(--bg-secondary)] border border-[color:var(--border)] flex items-center justify-center text-xl flex-shrink-0">
            🧾
          </div>
          <div class="flex flex-col">
            <span class="sheet-label" style="margin-bottom: 2px;">Номер черновика</span>
            <span class="text-sm font-extrabold text-[color:var(--text)] tracking-tight font-mono">
              {{ autoDocNumber }}
            </span>
          </div>
        </div>
        <span class="text-[10px] px-2.5 py-1 rounded-full bg-blue-500/10 text-blue-400 font-bold border border-blue-500/20">
          Черновик
        </span>
      </div>

      <!-- 2. Warehouse / Store Searchable Selector -->
      <div ref="storeDropdownRef" class="card-luxury p-4 flex flex-col gap-2 text-left mb-4 relative z-20">
        <label class="sheet-label flex items-center justify-between">
          <span>Склад оприходования в iiko</span>
          <span v-if="loadingStores" class="text-[10px] text-[color:var(--muted)] normal-case font-normal flex items-center gap-1">
            <span class="w-2.5 h-2.5 border-2 border-[color:var(--gold)]/30 border-t-[color:var(--gold)] rounded-full animate-spin"></span>
            загрузка складов...
          </span>
        </label>

        <div class="relative w-full">
          <input
            ref="storeInputRef"
            v-model="storeSearchQuery"
            @focus="openStoreDropdown"
            @input="onStoreSearchInput"
            type="text"
            autocomplete="off"
            placeholder="Введите название склада или предприятия..."
            class="sheet-input pr-10"
          />
          <button
            v-if="storeSearchQuery"
            type="button"
            @mousedown.prevent
            @click="clearStoreSearch"
            class="absolute inset-y-0 right-0 flex items-center px-3.5 text-[color:var(--muted)] hover:text-[color:var(--text)] text-xs cursor-pointer"
            title="Очистить"
          >
            ✕
          </button>
          <div
            v-else
            @click="toggleStoreDropdown"
            class="absolute inset-y-0 right-0 flex items-center px-3.5 text-[color:var(--muted)] cursor-pointer"
          >
            <svg class="w-4 h-4 transition-transform duration-150" :class="{ 'rotate-180': isStoreDropdownOpen }" viewBox="0 0 20 20" fill="currentColor">
              <path fill-rule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clip-rule="evenodd" />
            </svg>
          </div>

          <!-- Searchable Dropdown List -->
          <div
            v-if="isStoreDropdownOpen"
            class="absolute left-0 right-0 top-full mt-1.5 max-h-60 overflow-y-auto rounded-xl border border-[color:var(--border)] shadow-2xl z-30 divide-y divide-white/5"
            style="background: var(--bg-secondary, #16161d);"
          >
            <div v-if="loadingStores" class="p-3 text-center text-xs text-[color:var(--muted)]">
              Загрузка складов...
            </div>
            <div v-else-if="filteredStores.length === 0" class="p-3 text-center text-xs text-[color:var(--muted)]">
              Склад не найден
            </div>
            <button
              v-else
              v-for="st in filteredStores"
              :key="st.id"
              type="button"
              @mousedown.prevent
              @click="selectStore(st)"
              class="w-full text-left px-3.5 py-2.5 text-xs flex items-center justify-between gap-2 transition-colors active:bg-white/10 cursor-pointer"
              :class="String(selectedStoreId) === String(st.id)
                ? 'bg-[color:var(--gold)]/15 text-[color:var(--gold)] font-bold'
                : 'text-[color:var(--text)] hover:bg-white/5'"
            >
              <span class="leading-snug">{{ st.name }}</span>
              <span v-if="String(selectedStoreId) === String(st.id)" class="text-[color:var(--gold)] font-black flex-shrink-0">✓</span>
            </button>
          </div>
        </div>

        <span class="text-[11px] text-[color:var(--muted)]">
          {{ selectedStoreName ? `Выбран: ${selectedStoreName}` : 'Выберите склад, куда фактически поступает товар' }}
        </span>
      </div>

      <!-- 3. Photo Capture & Files Section -->
      <div class="card-luxury p-4 flex flex-col gap-3 text-left mb-4">
        <div class="flex items-center justify-between">
          <label class="sheet-label" style="margin-bottom: 0;">
            Фотографии страниц накладной
          </label>
          <span class="text-[10px] text-[color:var(--muted)] font-bold">
            Все страницы одного документа
          </span>
        </div>

        <!-- Hidden inputs (sr-only instead of display:none for Android WebView compatibility) -->
        <input 
          id="tma-camera-input"
          ref="cameraInputRef" 
          type="file" 
          accept="image/*" 
          capture="environment"
          class="sr-only" 
          @change="handleFileInputChange" 
        />
        <input 
          id="tma-gallery-input"
          ref="galleryInputRef" 
          type="file" 
          accept="image/*,application/pdf,.pdf" 
          multiple 
          class="sr-only" 
          @change="handleFileInputChange" 
        />

        <!-- Action Upload Buttons -->
        <div class="grid grid-cols-2 gap-3">
          <!-- Camera Button -->
          <button 
            type="button"
            @click="openCamera"
            :disabled="isProcessingFiles"
            class="py-3 px-3 rounded-xl border border-[color:var(--gold)]/40 bg-[color:var(--gold)]/10 text-[color:var(--gold)] font-extrabold text-xs flex items-center justify-center gap-2 active:scale-95 transition-all cursor-pointer shadow-sm disabled:opacity-50"
          >
            <svg class="w-5 h-5 stroke-current fill-none" viewBox="0 0 24 24" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/>
              <circle cx="12" cy="13" r="4"/>
            </svg>
            <span>Камера (фото)</span>
          </button>

          <!-- Gallery / PDF Button -->
          <button 
            type="button"
            @click="openGallery"
            :disabled="isProcessingFiles"
            class="py-3 px-3 rounded-xl border border-[color:var(--border)] bg-[color:var(--bg-secondary)] text-[color:var(--text)] font-extrabold text-xs flex items-center justify-center gap-2 active:scale-95 transition-all cursor-pointer shadow-sm disabled:opacity-50"
          >
            <svg class="w-5 h-5 stroke-current fill-none" viewBox="0 0 24 24" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/>
            </svg>
            <span>Галерея / PDF</span>
          </button>
        </div>

        <!-- File processing indicator -->
        <div v-if="isProcessingFiles" class="flex items-center gap-2 p-2.5 rounded-xl bg-[color:var(--gold)]/10 border border-[color:var(--gold)]/30 text-[color:var(--gold)] text-xs font-semibold animate-pulse">
          <span class="w-3.5 h-3.5 border-2 border-current border-t-transparent rounded-full animate-spin"></span>
          <span>Оптимизация и сжатие фото...</span>
        </div>

        <!-- Instruction Hint -->
        <p class="text-[11px] text-[color:var(--muted)] leading-relaxed">
          Делайте четкие снимки при хорошем освещении. Если накладная состоит из нескольких страниц, сфотографируйте их по порядку.
        </p>

        <!-- Pages Thumbnails Carousel / Grid -->
        <div v-if="filesList.length > 0" class="flex flex-col gap-2 pt-2">
          <div class="flex items-center justify-between text-xs font-bold text-[color:var(--text)]">
            <span>Добавленные страницы ({{ filesList.length }})</span>
            <button 
              type="button" 
              @click="clearAllFiles" 
              class="text-[11px] text-red-400 font-bold hover:underline"
            >
              Очистить все
            </button>
          </div>

          <div class="grid grid-cols-2 gap-3">
            <div 
              v-for="(item, idx) in filesList" 
              :key="idx"
              class="relative rounded-xl overflow-hidden border border-[color:var(--border)] bg-[color:var(--bg-secondary)] flex flex-col group shadow-sm"
            >
              <!-- Thumbnail container -->
              <div class="h-32 w-full bg-black/25 flex items-center justify-center overflow-hidden relative">
                <!-- If PDF -->
                <div v-if="item.isPdf" class="flex flex-col items-center justify-center text-red-400 p-2 text-center">
                  <span class="text-3xl mb-1">📄</span>
                  <span class="text-[10px] font-mono text-[color:var(--text)] truncate max-w-full px-1">{{ item.file.name }}</span>
                </div>
                <!-- If Image -->
                <img 
                  v-else 
                  :src="item.previewUrl" 
                  alt="Page preview" 
                  class="w-full h-full object-cover cursor-pointer"
                  @click="openPreview(item.previewUrl)"
                />

                <!-- Page number badge -->
                <div class="absolute top-2 left-2 bg-black/75 backdrop-blur-xs text-white text-[10px] font-black px-2 py-0.5 rounded-md">
                  Стр. {{ idx + 1 }}
                </div>

                <!-- Delete button -->
                <button 
                  type="button"
                  @click="removeFile(idx)"
                  class="absolute top-2 right-2 w-6 h-6 rounded-full bg-red-500/85 text-white flex items-center justify-center text-xs active:scale-90 transition-transform cursor-pointer shadow-md"
                  title="Удалить"
                >
                  ✕
                </button>
              </div>

              <!-- Footer with file size -->
              <div class="p-2 text-[10px] text-[color:var(--muted)] flex items-center justify-between bg-[color:var(--bg-secondary)]">
                <span class="truncate max-w-[85px]">{{ item.file.name }}</span>
                <span class="font-mono">{{ formatFileSize(item.file.size) }}</span>
              </div>
            </div>

            <!-- Add next page tile -->
            <button 
              type="button"
              @click="openCamera"
              class="h-32 rounded-xl border-2 border-dashed border-[color:var(--gold)]/40 hover:border-[color:var(--gold)] bg-[color:var(--gold)]/5 flex flex-col items-center justify-center gap-1.5 text-[color:var(--gold)] active:scale-95 transition-all cursor-pointer"
            >
              <span class="text-3xl font-light leading-none">+</span>
              <span class="text-xs font-bold text-center px-2">Добавить страницу</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Error banner if any -->
      <div v-if="submitError" class="p-3.5 rounded-xl bg-red-500/15 border border-red-500/30 text-red-400 text-xs font-semibold mb-4 text-left">
        {{ submitError }}
      </div>

      <!-- Submit Button -->
      <div class="mb-4">
        <button 
          type="button"
          @click="submitInvoice"
          :disabled="isSubmitting || filesList.length === 0"
          class="btn-primary w-full flex items-center justify-center gap-2"
          :class="{
            'opacity-50 cursor-not-allowed': isSubmitting || filesList.length === 0,
          }"
        >
          <span v-if="isSubmitting" class="flex items-center gap-2">
            <span class="w-5 h-5 border-2 border-current border-t-transparent rounded-full animate-spin"></span>
            <span>Отправка на сервер...</span>
          </span>
          <template v-else>
            <svg class="w-5 h-5 stroke-current fill-none" viewBox="0 0 24 24" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
              <line x1="22" y1="2" x2="11" y2="13"/>
              <polygon points="22 2 15 22 11 13 2 9 22 2"/>
            </svg>
            <span>
              {{ filesList.length === 0 ? 'Отправить на сервер' : `Отправить на сервер (${filesList.length} стр.)` }}
            </span>
          </template>
        </button>
      </div>

      <!-- Return to regular client card tile -->
      <div class="mb-4">
        <div @click="$router.push('/')" 
             class="card-luxury flex justify-between items-center p-4 cursor-pointer transition-all duration-300 active:scale-[0.98] hover:scale-[1.01]"
             style="background: linear-gradient(135deg, rgba(201, 168, 76, 0.12) 0%, rgba(201, 168, 76, 0.03) 100%); border-color: rgba(201, 168, 76, 0.25); margin-bottom: 0;">
          <div class="flex items-center gap-3">
            <div class="w-10 h-10 rounded-full flex items-center justify-center bg-white/10" style="color: var(--gold)">
              <svg class="w-5 h-5 stroke-current" viewBox="0 0 24 24" fill="none" stroke-width="2">
                <rect x="2" y="5" width="20" height="14" rx="2" />
                <line x1="2" y1="10" x2="22" y2="10" />
              </svg>
            </div>
            <div class="flex flex-col text-left">
              <span class="text-[14px] font-extrabold text-[color:var(--text)] leading-tight">
                Карта гостя
              </span>
              <span class="text-[10px] text-[color:var(--muted)] font-bold">
                Перейти к карте лояльности
              </span>
            </div>
          </div>
          <svg class="w-5 h-5" style="color: var(--gold); opacity: 0.7;" viewBox="0 0 24 24" fill="none" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <polyline points="9 18 15 12 9 6"/>
          </svg>
        </div>
      </div>
    </div>

    <!-- FULLSCREEN IMAGE PREVIEW MODAL -->
    <div 
      v-if="previewModalUrl" 
      class="fixed inset-0 bg-black/90 z-50 flex flex-col p-4 backdrop-blur-sm"
      @click="previewModalUrl = null"
    >
      <div class="flex items-center justify-end pb-3">
        <button 
          @click="previewModalUrl = null" 
          class="w-9 h-9 rounded-full bg-white/20 text-white flex items-center justify-center text-sm font-bold"
        >
          ✕
        </button>
      </div>
      <div class="flex-1 flex items-center justify-center overflow-auto">
        <img :src="previewModalUrl" alt="Full preview" class="max-w-full max-h-full object-contain rounded-lg" />
      </div>
    </div>

    <!-- ANDROID IN-APP WEBRTC CAMERA MODAL -->
    <div
      v-if="cameraModalOpen"
      class="fixed inset-0 bg-black z-50 flex flex-col select-none"
    >
      <!-- Top Controls -->
      <div class="absolute top-0 left-0 right-0 z-20 flex items-center justify-between px-4 pt-4 pb-3 bg-gradient-to-b from-black/80 to-transparent">
        <button
          type="button"
          @click="closeCameraModal"
          class="w-10 h-10 rounded-full bg-black/50 border border-white/20 text-white flex items-center justify-center text-base font-bold active:scale-90 transition-transform"
          title="Закрыть камеру"
        >
          ✕
        </button>

        <div class="flex items-center gap-2">
          <span
            v-if="filesList.length > 0"
            class="px-3 py-1 rounded-full bg-[color:var(--gold)]/20 border border-[color:var(--gold)]/50 text-[color:var(--gold)] text-xs font-extrabold"
          >
            Снято: {{ filesList.length }} стр.
          </span>
        </div>

        <div class="flex items-center gap-2">
          <button
            v-if="torchSupported"
            type="button"
            @click="toggleTorch"
            class="w-10 h-10 rounded-full border text-white flex items-center justify-center text-base active:scale-90 transition-transform"
            :class="torchEnabled ? 'bg-amber-500/80 border-amber-300 text-black' : 'bg-black/50 border-white/20'"
            title="Вспышка"
          >
            ⚡
          </button>
          <button
            type="button"
            @click="switchCameraFacing"
            class="w-10 h-10 rounded-full bg-black/50 border border-white/20 text-white flex items-center justify-center text-base active:scale-90 transition-transform"
            title="Переключить камеру"
          >
            🔄
          </button>
        </div>
      </div>

      <!-- Video Viewfinder -->
      <div class="relative flex-1 bg-black flex items-center justify-center overflow-hidden">
        <video
          ref="cameraVideoRef"
          autoplay
          playsinline
          muted
          class="w-full h-full object-cover"
        ></video>

        <!-- Document alignment guide corners -->
        <div class="pointer-events-none absolute inset-x-6 inset-y-20">
          <div class="absolute top-0 left-0 w-7 h-7 border-t-2 border-l-2 border-white/70 rounded-tl-lg"></div>
          <div class="absolute top-0 right-0 w-7 h-7 border-t-2 border-r-2 border-white/70 rounded-tr-lg"></div>
          <div class="absolute bottom-0 left-0 w-7 h-7 border-b-2 border-l-2 border-white/70 rounded-bl-lg"></div>
          <div class="absolute bottom-0 right-0 w-7 h-7 border-b-2 border-r-2 border-white/70 rounded-br-lg"></div>
        </div>

        <!-- Shutter flash animation -->
        <div
          v-if="shutterFlash"
          class="pointer-events-none absolute inset-0 bg-white/80 z-10 transition-opacity duration-150"
        ></div>

        <!-- Loading spinner while camera initializes -->
        <div
          v-if="cameraLoading"
          class="absolute inset-0 bg-black/80 flex flex-col items-center justify-center gap-3 text-white z-10"
        >
          <span class="w-8 h-8 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
          <span class="text-xs font-semibold text-white/80">Запуск камеры...</span>
        </div>
      </div>

      <!-- Bottom Controls Bar -->
      <div class="bg-black/90 px-5 pt-4 pb-7 flex items-center justify-between gap-4 border-t border-white/10">
        <!-- Fallback to Gallery -->
        <button
          type="button"
          @click="openGalleryFromCamera"
          class="px-3.5 py-2.5 rounded-xl bg-white/10 border border-white/15 text-white text-xs font-bold active:scale-95 transition-transform"
        >
          Галерея
        </button>

        <!-- Shutter Button -->
        <button
          type="button"
          @click="captureCameraFrame"
          :disabled="cameraLoading || cameraCapturing"
          class="w-18 h-18 rounded-full border-4 border-white flex items-center justify-center active:scale-90 transition-transform disabled:opacity-50"
          style="width: 70px; height: 70px;"
          title="Сделать фото"
        >
          <span
            class="rounded-full bg-white transition-all"
            :class="cameraCapturing ? 'w-8 h-8 bg-amber-400' : 'w-14 h-14'"
            style="display: block;"
          ></span>
        </button>

        <!-- Done Button -->
        <button
          type="button"
          @click="closeCameraModal"
          class="px-4 py-2.5 rounded-xl text-xs font-extrabold active:scale-95 transition-transform"
          :class="filesList.length > 0 ? 'bg-[color:var(--gold)] text-black' : 'bg-white/10 border border-white/15 text-white/70'"
        >
          {{ filesList.length > 0 ? `Готово (${filesList.length})` : 'Закрыть' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount, computed, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import api from '@/services/api'

const router = useRouter()
const auth = useAuthStore()

const cameraInputRef = ref(null)
const galleryInputRef = ref(null)
const cameraVideoRef = ref(null)

// In-app WebRTC camera state (Android Telegram WebView workaround)
const cameraModalOpen = ref(false)
const cameraLoading = ref(false)
const cameraCapturing = ref(false)
const shutterFlash = ref(false)
const cameraFacingMode = ref('environment')
const torchSupported = ref(false)
const torchEnabled = ref(false)
let cameraStream = null

const isAndroidDevice = computed(() => {
  const tgPlatform = (window.Telegram?.WebApp?.platform || '').toLowerCase()
  if (tgPlatform === 'android') return true
  if (tgPlatform === 'ios') return false
  return /android/i.test(navigator.userAgent || '')
})

const filesList = ref([])
const stores = ref([])
const loadingStores = ref(false)
const selectedStoreId = ref('')
const storeSearchQuery = ref('')
const isStoreDropdownOpen = ref(false)
const storeFilterDirty = ref(false)
const storeDropdownRef = ref(null)
const storeInputRef = ref(null)

const isSubmitting = ref(false)
const isProcessingFiles = ref(false)
const submitError = ref(null)
const uploadSuccess = ref(false)
const createdDocNumber = ref('')
const uploadedPagesCount = ref(0)
const previewModalUrl = ref(null)

// Client-side auto doc number preview: НАКЛ-YYYYMMDD-XXXX
const autoDocNumber = ref(generateAutoNumber())

function generateAutoNumber() {
  const d = new Date()
  const ymd = d.toISOString().slice(0, 10).replace(/-/g, '')
  const rand = Math.floor(1000 + Math.random() * 9000)
  return `НАКЛ-${ymd}-${rand}`
}

const selectedStoreName = computed(() => {
  const st = stores.value.find(s => String(s.id) === String(selectedStoreId.value))
  return st?.name || ''
})

const filteredStores = computed(() => {
  if (!storeFilterDirty.value) {
    return stores.value
  }
  const q = storeSearchQuery.value.trim().toLowerCase()
  if (!q) {
    return stores.value
  }
  const tokens = q.split(/\s+/).filter(Boolean)
  return stores.value.filter(st => {
    const hay = `${st.name || ''} ${st.department_name || ''} ${st.raw_name || ''}`.toLowerCase()
    return tokens.every(tok => hay.includes(tok))
  })
})

function openStoreDropdown() {
  isStoreDropdownOpen.value = true
  storeFilterDirty.value = false
}

function toggleStoreDropdown() {
  if (isStoreDropdownOpen.value) {
    isStoreDropdownOpen.value = false
    storeSearchQuery.value = selectedStoreName.value
    storeFilterDirty.value = false
  } else {
    openStoreDropdown()
    storeInputRef.value?.focus()
  }
}

function onStoreSearchInput() {
  isStoreDropdownOpen.value = true
  storeFilterDirty.value = true
}

function clearStoreSearch() {
  storeSearchQuery.value = ''
  storeFilterDirty.value = true
  isStoreDropdownOpen.value = true
  storeInputRef.value?.focus()
}

function selectStore(st) {
  selectedStoreId.value = String(st.id)
  storeSearchQuery.value = st.name
  storeFilterDirty.value = false
  isStoreDropdownOpen.value = false
  triggerHaptic('selection')
}

function handleDocumentClick(e) {
  if (storeDropdownRef.value && !storeDropdownRef.value.contains(e.target)) {
    if (isStoreDropdownOpen.value) {
      isStoreDropdownOpen.value = false
      storeSearchQuery.value = selectedStoreName.value
      storeFilterDirty.value = false
    }
  }
}

function triggerHaptic(type = 'impact', subtype = 'light') {
  const tg = window.Telegram?.WebApp
  if (tg?.HapticFeedback) {
    if (type === 'impact') {
      tg.HapticFeedback.impactOccurred(subtype)
    } else if (type === 'notification') {
      tg.HapticFeedback.notificationOccurred(subtype)
    } else if (type === 'selection') {
      tg.HapticFeedback.selectionChanged()
    }
  }
}

function stopCameraStream() {
  if (cameraStream) {
    cameraStream.getTracks().forEach(track => {
      try { track.stop() } catch (_) {}
    })
    cameraStream = null
  }
  if (cameraVideoRef.value) {
    cameraVideoRef.value.srcObject = null
  }
  torchSupported.value = false
  torchEnabled.value = false
}

async function startCameraStream(facingMode = 'environment') {
  stopCameraStream()
  cameraLoading.value = true
  submitError.value = null

  const constraintAttempts = [
    {
      video: {
        facingMode: { ideal: facingMode },
        width: { ideal: 2560 },
        height: { ideal: 1440 },
      },
      audio: false,
    },
    {
      video: { facingMode: { ideal: facingMode } },
      audio: false,
    },
    {
      video: true,
      audio: false,
    },
  ]

  let stream = null
  let lastError = null

  for (const constraints of constraintAttempts) {
    try {
      stream = await navigator.mediaDevices.getUserMedia(constraints)
      break
    } catch (err) {
      lastError = err
      if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
        break
      }
    }
  }

  if (!stream) {
    cameraLoading.value = false
    cameraModalOpen.value = false
    console.warn('WebRTC camera unavailable, falling back to file input:', lastError)
    if (lastError?.name === 'NotAllowedError' || lastError?.name === 'PermissionDeniedError') {
      submitError.value = 'Нет доступа к камере. Разрешите доступ к камере для Telegram в настройках Android или воспользуйтесь кнопкой «Галерея / PDF».'
    }
    // Попытка резервного открытия системного выбора с capture="environment"
    cameraInputRef.value?.click()
    return
  }

  cameraStream = stream
  await nextTick()

  if (cameraVideoRef.value) {
    cameraVideoRef.value.srcObject = stream
    try {
      await cameraVideoRef.value.play()
    } catch (_) {}
  }

  // Проверяем поддержку вспышки (torch) на Android
  try {
    const track = stream.getVideoTracks()[0]
    const caps = track?.getCapabilities ? track.getCapabilities() : {}
    torchSupported.value = !!caps.torch
    torchEnabled.value = false
  } catch (_) {
    torchSupported.value = false
  }

  cameraLoading.value = false
}

async function openCamera() {
  triggerHaptic('impact', 'light')
  submitError.value = null

  // На Android WebView в Telegram атрибут <input capture="environment"> часто игнорируется
  // и открывает галерею вместо камеры — поэтому используем встроенную WebRTC-камеру.
  // На iOS нативный input с capture="environment" открывает системную камеру напрямую.
  if (isAndroidDevice.value && navigator.mediaDevices?.getUserMedia) {
    cameraFacingMode.value = 'environment'
    cameraModalOpen.value = true
    await startCameraStream('environment')
    return
  }

  cameraInputRef.value?.click()
}

function closeCameraModal() {
  stopCameraStream()
  cameraModalOpen.value = false
  triggerHaptic('impact', 'light')
}

async function toggleTorch() {
  if (!cameraStream || !torchSupported.value) return
  try {
    const track = cameraStream.getVideoTracks()[0]
    const nextState = !torchEnabled.value
    await track.applyConstraints({ advanced: [{ torch: nextState }] })
    torchEnabled.value = nextState
    triggerHaptic('selection')
  } catch (err) {
    console.warn('Torch toggle failed:', err)
  }
}

async function switchCameraFacing() {
  triggerHaptic('selection')
  const nextFacing = cameraFacingMode.value === 'environment' ? 'user' : 'environment'
  cameraFacingMode.value = nextFacing
  await startCameraStream(nextFacing)
}

function openGalleryFromCamera() {
  closeCameraModal()
  setTimeout(() => {
    galleryInputRef.value?.click()
  }, 50)
}

async function captureCameraFrame() {
  if (!cameraStream || cameraCapturing.value) return
  cameraCapturing.value = true
  triggerHaptic('impact', 'medium')

  try {
    let rawFile = null
    const track = cameraStream.getVideoTracks()[0]

    // 1. Попытка сделать снимок в полном разрешении матрицы через ImageCapture API (Chromium/Android)
    if (track && typeof window.ImageCapture === 'function') {
      try {
        const imageCapture = new window.ImageCapture(track)
        const photoBlob = await imageCapture.takePhoto()
        if (photoBlob && photoBlob.size > 0) {
          rawFile = new File([photoBlob], `invoice_page_${filesList.value.length + 1}.jpg`, {
            type: photoBlob.type || 'image/jpeg',
            lastModified: Date.now(),
          })
        }
      } catch (icErr) {
        console.warn('ImageCapture.takePhoto fallback to canvas:', icErr)
      }
    }

    // 2. Fallback: захват кадра высокого разрешения напрямую из <video> через <canvas>
    if (!rawFile && cameraVideoRef.value) {
      const video = cameraVideoRef.value
      const width = video.videoWidth || 1920
      const height = video.videoHeight || 1080
      const canvas = document.createElement('canvas')
      canvas.width = width
      canvas.height = height
      const ctx = canvas.getContext('2d')
      ctx.drawImage(video, 0, 0, width, height)

      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.92))
      if (blob) {
        rawFile = new File([blob], `invoice_page_${filesList.value.length + 1}.jpg`, {
          type: 'image/jpeg',
          lastModified: Date.now(),
        })
      }
    }

    if (rawFile) {
      shutterFlash.value = true
      setTimeout(() => { shutterFlash.value = false }, 150)

      const fileToUse = await compressImageFile(rawFile)
      const previewUrl = URL.createObjectURL(fileToUse)
      filesList.value.push({
        file: fileToUse,
        originalSize: rawFile.size,
        isPdf: false,
        previewUrl,
      })
      triggerHaptic('notification', 'success')
    }
  } catch (err) {
    console.error('Error capturing camera frame:', err)
    triggerHaptic('notification', 'error')
  } finally {
    cameraCapturing.value = false
  }
}

function openGallery() {
  triggerHaptic('impact', 'light')
  galleryInputRef.value?.click()
}

/**
 * Сжимает изображение на клиенте до ~1-2 МБ (макс 2048px, JPEG 82%).
 * Сохраняет полную резкость текста документа для Vision LLM,
 * но предотвращает таймауты и ошибки лимита размера файла.
 */
function compressImageFile(file, maxDimension = 2048, quality = 0.82) {
  if (file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')) {
    return Promise.resolve(file)
  }

  return new Promise((resolve) => {
    const reader = new FileReader()
    reader.onerror = () => resolve(file)
    reader.onload = (e) => {
      const img = new Image()
      img.onerror = () => resolve(file)
      img.onload = () => {
        let width = img.width
        let height = img.height

        if (width > maxDimension || height > maxDimension) {
          if (width > height) {
            height = Math.round((height * maxDimension) / width)
            width = maxDimension
          } else {
            width = Math.round((width * maxDimension) / height)
            height = maxDimension
          }
        }

        const canvas = document.createElement('canvas')
        canvas.width = width
        canvas.height = height
        const ctx = canvas.getContext('2d')

        ctx.fillStyle = '#FFFFFF'
        ctx.fillRect(0, 0, width, height)
        ctx.drawImage(img, 0, 0, width, height)

        canvas.toBlob(
          (blob) => {
            if (!blob) return resolve(file)
            const cleanName = file.name.replace(/\.[^/.]+$/, '') + '.jpg'
            const compressed = new File([blob], cleanName, {
              type: 'image/jpeg',
              lastModified: Date.now()
            })
            resolve(compressed)
          },
          'image/jpeg',
          quality
        )
      }
      img.src = e.target.result
    }
    reader.readAsDataURL(file)
  })
}

async function handleFileInputChange(e) {
  const files = e.target.files
  if (!files || files.length === 0) return

  isProcessingFiles.value = true
  triggerHaptic('impact', 'light')

  try {
    for (let i = 0; i < files.length; i++) {
      const originalFile = files[i]
      const isPdf = originalFile.type === 'application/pdf' || originalFile.name.toLowerCase().endsWith('.pdf')

      // Сжимаем фото до 1-2 МБ
      const fileToUse = isPdf ? originalFile : await compressImageFile(originalFile)
      let previewUrl = null
      if (!isPdf) {
        previewUrl = URL.createObjectURL(fileToUse)
      }

      filesList.value.push({
        file: fileToUse,
        originalSize: originalFile.size,
        isPdf,
        previewUrl,
      })
    }

    triggerHaptic('notification', 'success')
  } catch (err) {
    console.error('Error compressing files:', err)
  } finally {
    isProcessingFiles.value = false
    if (cameraInputRef.value) cameraInputRef.value.value = ''
    if (galleryInputRef.value) galleryInputRef.value.value = ''
  }
}

function removeFile(idx) {
  triggerHaptic('impact', 'light')
  const item = filesList.value[idx]
  if (item?.previewUrl) {
    URL.revokeObjectURL(item.previewUrl)
  }
  filesList.value.splice(idx, 1)
}

function clearAllFiles() {
  triggerHaptic('impact', 'medium')
  filesList.value.forEach(item => {
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
  })
  filesList.value = []
}

function openPreview(url) {
  if (!url) return
  triggerHaptic('impact', 'light')
  previewModalUrl.value = url
}

function formatFileSize(bytes) {
  if (!bytes) return '0 B'
  const kb = bytes / 1024
  if (kb < 1024) return `${kb.toFixed(0)} KB`
  return `${(kb / 1024).toFixed(1)} MB`
}

function filesCountWord(count) {
  if (count % 10 === 1 && count % 100 !== 11) return 'страница'
  if ([2, 3, 4].includes(count % 10) && ![12, 13, 14].includes(count % 100)) return 'страницы'
  return 'страниц'
}

async function loadStores() {
  loadingStores.value = true
  try {
    const orgId = auth.organization?.id
    let res
    try {
      res = await api.get('/invoices/stores/', { params: { organization_id: orgId } })
    } catch (e1) {
      res = await api.get('/invoices/iiko/stores/', { params: { organization_id: orgId } })
    }
    stores.value = res.data || []

    // Preselect defaultStore from organization if available
    const defStore = auth.organization?.default_store_id
    if (defStore && stores.value.some(s => String(s.id) === String(defStore))) {
      selectedStoreId.value = String(defStore)
    } else if (stores.value.length > 0) {
      selectedStoreId.value = String(stores.value[0].id)
    }
    storeSearchQuery.value = selectedStoreName.value
    storeFilterDirty.value = false
  } catch (e) {
    console.error('Error fetching stores:', e)
  } finally {
    loadingStores.value = false
  }
}

async function submitInvoice() {
  if (filesList.value.length === 0) {
    submitError.value = 'Пожалуйста, добавьте хотя бы одну страницу накладной'
    return
  }

  isSubmitting.value = true
  submitError.value = null
  triggerHaptic('impact', 'medium')

  try {
    const formData = new FormData()
    formData.append('source', 'tma')
    if (auth.organization?.id) {
      formData.append('organization_id', auth.organization.id)
    }
    if (selectedStoreId.value) {
      formData.append('iiko_store_id', selectedStoreId.value)
    }
    if (selectedStoreName.value) {
      formData.append('iiko_store_name', selectedStoreName.value)
    }

    // Append each file
    filesList.value.forEach(item => {
      formData.append('files', item.file, item.file.name)
    })

    const res = await api.post('/invoices/upload/', formData, {
      timeout: 60000,
    })

    createdDocNumber.value = res.data.internal_number || autoDocNumber.value
    uploadedPagesCount.value = filesList.value.length
    uploadSuccess.value = true
    triggerHaptic('notification', 'success')
  } catch (e) {
    console.error('Upload error:', e)
    let msg = e.response?.data?.error || e.response?.data?.detail
    if (!msg) {
      if (e.response?.status === 413) {
        msg = 'Размер файла превышает лимит сервера (413). Попробуйте уменьшить количество фото.'
      } else if (e.response?.status === 403) {
        msg = 'Доступ запрещен (403). Проверьте права сотрудника в админ-панели.'
      } else if (e.code === 'ECONNABORTED' || (e.message && e.message.includes('timeout'))) {
        msg = 'Превышено время ожидания ответа сервера. Проверьте интернет-соединение.'
      } else if (e.message) {
        msg = e.message
      } else {
        msg = 'Ошибка при загрузке накладной. Попробуйте еще раз.'
      }
    }
    submitError.value = msg
    triggerHaptic('notification', 'error')
  } finally {
    isSubmitting.value = false
  }
}

function resetForm() {
  clearAllFiles()
  uploadSuccess.value = false
  submitError.value = null
  autoDocNumber.value = generateAutoNumber()
  triggerHaptic('impact', 'light')
}

onMounted(() => {
  loadStores()
  document.addEventListener('click', handleDocumentClick)
})

onBeforeUnmount(() => {
  stopCameraStream()
  document.removeEventListener('click', handleDocumentClick)
})
</script>
