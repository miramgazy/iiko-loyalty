<template>
  <div class="p-8 space-y-5">
    <!-- Header -->
    <div class="flex items-center gap-3">
      <button
        @click="$router.push('/admin/invoices')"
        class="w-9 h-9 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 flex items-center justify-center transition-colors flex-shrink-0 cursor-pointer"
      >
        ‹
      </button>
      <div class="min-w-0">
        <h1 class="text-2xl font-bold text-white flex items-center gap-2">
          <span>🧠</span> База знаний сопоставления товаров
        </h1>
        <p class="text-slate-400 text-sm mt-1">
          Непрерывное самообучение: подтвержденные связки «Поставщик + Название из накладной ➔ Товар iiko»
        </p>
      </div>
    </div>

    <!-- Dedicated Vectorization Control Block -->
    <div class="bg-slate-900/90 border border-slate-800 rounded-2xl p-5 shadow-xl space-y-3.5">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <!-- Info & Progress -->
        <div class="flex items-start gap-3.5 min-w-0 flex-1">
          <div class="w-10 h-10 rounded-xl bg-indigo-600/15 border border-indigo-500/30 text-indigo-400 flex items-center justify-center text-lg flex-shrink-0">
            ⚡
          </div>
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="text-sm font-bold text-white">Векторный поиск номенклатуры (pgvector)</h2>
              <span
                v-if="vectorStatus"
                class="text-[11px] font-mono px-2 py-0.5 rounded-md bg-slate-800 text-slate-300 border border-slate-700/70"
              >
                {{ vectorStatus.provider }} / {{ vectorStatus.embedding_model }}
              </span>
            </div>
            <p class="text-xs text-slate-400 mt-0.5">
              Семантическая индексация каталога iiko для точного подбора похожих наименований и синонимов.
            </p>

            <!-- Progress bar -->
            <div v-if="vectorStatus && vectorStatus.total_products > 0" class="mt-2.5 max-w-md">
              <div class="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                <div
                  class="h-full rounded-full transition-all duration-500"
                  :class="vectorStatus.is_vectorized ? 'bg-emerald-500' : 'bg-indigo-500'"
                  :style="{ width: `${vectorProgressPercent}%` }"
                ></div>
              </div>
            </div>
          </div>
        </div>

        <!-- Stats & Action Buttons -->
        <div class="flex flex-wrap items-center gap-3 flex-shrink-0">
          <div class="px-3.5 py-2 rounded-xl bg-slate-950/70 border border-slate-800 flex items-center gap-2.5">
            <span class="text-[11px] text-slate-400">Векторизовано:</span>
            <span
              v-if="vectorStatus"
              class="text-xs font-mono font-bold whitespace-nowrap"
              :class="vectorStatus.vectorized_products > 0 ? 'text-emerald-400' : 'text-amber-400'"
            >
              {{ vectorStatus.vectorized_products }} / {{ vectorStatus.total_products }} поз.
            </span>
            <span v-else class="text-xs text-slate-500">Загрузка...</span>
            <span
              v-if="vectorStatus && vectorStatus.total_products > 0"
              class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300"
            >
              {{ vectorProgressPercent }}%
            </span>
          </div>

          <button
            v-if="!isVectorizeBusy"
            @click="triggerVectorize"
            class="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white font-semibold rounded-xl text-xs flex items-center gap-2 transition-all shadow-lg shadow-indigo-600/20 cursor-pointer active:scale-95 whitespace-nowrap"
            title="Запустить векторизацию номенклатуры для умного семантического сопоставления"
          >
            <span>⚡</span>
            <span>Векторизовать</span>
          </button>

          <div v-else class="flex items-center gap-2">
            <span class="px-3.5 py-2 bg-indigo-600/25 border border-indigo-500/40 text-indigo-200 font-semibold rounded-xl text-xs flex items-center gap-2 whitespace-nowrap">
              <span class="animate-spin text-xs">⏳</span>
              <span>Синхронизация...</span>
            </span>
            <button
              @click="stopVectorize"
              :disabled="stoppingVectorize"
              class="px-3.5 py-2 bg-rose-600/20 hover:bg-rose-600/35 border border-rose-500/40 disabled:opacity-50 text-rose-300 hover:text-rose-200 font-semibold rounded-xl text-xs flex items-center gap-1.5 transition-all cursor-pointer active:scale-95 whitespace-nowrap"
              title="Принудительно остановить процесс векторизации"
            >
              <span>⏹</span>
              <span>{{ stoppingVectorize ? 'Стоп...' : 'Остановить' }}</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Vectorization Error Banner -->
      <div
        v-if="vectorStatus?.last_error"
        class="p-3.5 rounded-xl bg-rose-950/50 border border-rose-800/70 text-rose-200 text-xs flex items-start gap-2.5"
      >
        <span class="text-sm leading-none mt-0.5">⚠️</span>
        <div class="space-y-0.5 min-w-0">
          <p class="font-semibold text-rose-300">Ошибка векторизации каталога:</p>
          <p class="text-rose-200/90 font-mono text-[11px] break-all">{{ vectorStatus.last_error }}</p>
        </div>
      </div>
    </div>

    <!-- Search Bar (below vectorization block) -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="relative w-full sm:max-w-md">
        <input
          v-model="searchQuery"
          @input="debounceSearch"
          type="text"
          placeholder="Поиск по поставщику или товару..."
          class="w-full bg-slate-900 border border-slate-800 focus:border-indigo-500 rounded-xl pl-4 pr-9 py-2.5 text-xs text-white placeholder-slate-500 focus:outline-none transition-colors"
        />
        <button
          v-if="searchQuery"
          type="button"
          @click="clearSearch"
          class="absolute right-3 top-2.5 text-slate-400 hover:text-white text-xs cursor-pointer"
          title="Очистить поиск"
        >
          ✕
        </button>
        <span v-else class="absolute right-3 top-2.5 text-slate-500 text-xs pointer-events-none">🔍</span>
      </div>
      <div class="text-xs text-slate-400">
        Связок в базе: <span class="font-mono font-bold text-slate-200">{{ aliases.length }}</span>
      </div>
    </div>

    <!-- Table -->
    <div class="bg-slate-900 rounded-2xl border border-slate-800 overflow-hidden shadow-xl">
      <div v-if="loading" class="flex items-center justify-center py-20">
        <div class="w-8 h-8 border-2 border-indigo-500/30 border-t-indigo-500 rounded-full animate-spin"></div>
      </div>

      <div v-else class="overflow-x-auto">
        <table class="w-full text-left text-sm text-slate-300">
        <thead>
          <tr class="border-b border-slate-800 text-xs text-slate-400 uppercase tracking-wider bg-slate-950/40">
            <th class="px-6 py-4">Поставщик</th>
            <th class="px-6 py-4">Наименование в накладных (OCR)</th>
            <th class="px-6 py-4">Товар в iiko</th>
            <th class="px-6 py-4 text-center">Фасовка по умолч.</th>
            <th class="px-6 py-4 text-center">Применений</th>
            <th class="px-6 py-4 text-right">Посл. раз</th>
            <th class="px-6 py-4 text-right"></th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-800">
          <tr v-for="alias in aliases" :key="alias.id" class="hover:bg-slate-850/50 transition-colors">
            <td class="px-6 py-4 font-medium text-white">
              {{ alias.supplier_name || 'Любой поставщик' }}
            </td>
            <td class="px-6 py-4">
              <span class="font-medium text-indigo-300 bg-indigo-950/40 border border-indigo-800/40 px-2 py-0.5 rounded text-xs">
                {{ alias.raw_product_name }}
              </span>
            </td>
            <td class="px-6 py-4">
              <div class="flex items-center gap-2">
                <span class="text-emerald-400">➔</span>
                <span class="font-bold text-white">{{ alias.iiko_product_name }}</span>
              </div>
            </td>
            <td class="px-6 py-4 text-center font-mono text-xs">
              {{ alias.default_packaging_coefficient }} {{ alias.default_container_name ? `(${alias.default_container_name})` : '' }}
            </td>
            <td class="px-6 py-4 text-center">
              <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-indigo-950/60 text-indigo-300 border border-indigo-800/60">
                {{ alias.usage_count }} раз
              </span>
            </td>
            <td class="px-6 py-4 text-right text-xs text-slate-400">
              {{ formatDate(alias.last_used_at) }}
            </td>
            <td class="px-6 py-4 text-right">
              <button
                @click="deleteAlias(alias)"
                class="text-xs text-rose-400 hover:text-rose-300 px-2.5 py-1 rounded-lg border border-rose-900/40 hover:bg-rose-900/30 transition-all"
              >
                Удалить
              </button>
            </td>
          </tr>
          <tr v-if="!aliases.length">
            <td colspan="7" class="px-6 py-16 text-center text-slate-500 text-sm">
              В базе знаний пока нет сохраненных связок.
              При каждой отправке проверенной накладной в iiko система автоматически обучается и пополняет эту базу.
            </td>
          </tr>
        </tbody>
      </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import api from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import { useToastStore } from '@/stores/toast'

const auth = useAuthStore()
const toast = useToastStore()

const aliases = ref([])
const loading = ref(true)
const searchQuery = ref('')
let searchTimeout = null
let pollInterval = null
let pollTicks = 0

const vectorStatus = ref(null)
const vectorizing = ref(false)
const stoppingVectorize = ref(false)

const isVectorizeBusy = computed(() => {
  return vectorizing.value || vectorStatus.value?.task_state === 'running'
})

const vectorProgressPercent = computed(() => {
  if (!vectorStatus.value || !vectorStatus.value.total_products) return 0
  return Math.min(100, Math.round((vectorStatus.value.vectorized_products / vectorStatus.value.total_products) * 100))
})

function stopPolling() {
  if (pollInterval) {
    clearInterval(pollInterval)
    pollInterval = null
  }
  pollTicks = 0
}

function startPolling() {
  stopPolling()
  pollTicks = 0
  pollInterval = setInterval(async () => {
    pollTicks += 1
    const prevState = vectorStatus.value?.task_state
    await loadVectorStatus()
    const newState = vectorStatus.value?.task_state

    if (newState === 'completed') {
      stopPolling()
      if (prevState === 'running') {
        toast.success(`Векторизация завершена: ${vectorStatus.value.vectorized_products} / ${vectorStatus.value.total_products} поз.`)
      }
    } else if (newState === 'cancelled') {
      stopPolling()
    } else if (newState === 'error') {
      stopPolling()
      if (prevState === 'running' && vectorStatus.value?.last_error) {
        toast.error(`Ошибка векторизации: ${vectorStatus.value.last_error}`)
      }
    } else if (pollTicks >= 60) {
      // Максимум ~3 минуты опроса
      stopPolling()
    }
  }, 3000)
}

async function loadVectorStatus() {
  try {
    const res = await api.get('/invoices/vectorize-catalog/', {
      params: { organization_id: auth.currentOrgId }
    })
    vectorStatus.value = res.data
    if (res.data?.task_state === 'running' && !pollInterval) {
      startPolling()
    } else if (res.data?.task_state !== 'running' && pollInterval) {
      stopPolling()
    }
  } catch (e) {
    console.warn('Could not load vector status:', e)
  }
}

async function triggerVectorize() {
  vectorizing.value = true
  try {
    const res = await api.post('/invoices/vectorize-catalog/', {
      organization_id: auth.currentOrgId
    })
    toast.success(res.data.message || 'Синхронизация и векторизация запущена!')
    if (vectorStatus.value) {
      vectorStatus.value = { ...vectorStatus.value, task_state: 'running', last_error: '' }
    }
    startPolling()
  } catch (e) {
    const err = e.response?.data?.error || 'Не удалось запустить векторизацию'
    toast.error(err)
  } finally {
    vectorizing.value = false
  }
}

async function stopVectorize() {
  stoppingVectorize.value = true
  try {
    const res = await api.delete('/invoices/vectorize-catalog/', {
      params: { organization_id: auth.currentOrgId }
    })
    stopPolling()
    if (vectorStatus.value) {
      vectorStatus.value = { ...vectorStatus.value, task_state: 'cancelled', last_error: '' }
    }
    toast.info(res.data?.message || 'Векторизация остановлена')
    await loadVectorStatus()
  } catch (e) {
    const err = e.response?.data?.error || 'Не удалось остановить векторизацию'
    toast.error(err)
  } finally {
    stoppingVectorize.value = false
  }
}

async function loadAliases() {
  loading.value = true
  try {
    const res = await api.get('/invoices/knowledge-base/', {
      params: { organization_id: auth.currentOrgId, search: searchQuery.value || undefined }
    })
    aliases.value = res.data.results || res.data || []
  } catch {
    toast.error('Не удалось загрузить базу знаний')
  } finally {
    loading.value = false
  }
}

function debounceSearch() {
  clearTimeout(searchTimeout)
  searchTimeout = setTimeout(() => {
    loadAliases()
  }, 400)
}

function clearSearch() {
  searchQuery.value = ''
  loadAliases()
}

async function deleteAlias(alias) {
  if (!confirm(`Удалить связку '${alias.raw_product_name} ➔ ${alias.iiko_product_name}'?`)) return
  try {
    await api.delete(`/invoices/knowledge-base/${alias.id}/`, {
      params: { organization_id: auth.currentOrgId }
    })
    aliases.value = aliases.value.filter(a => a.id !== alias.id)
    toast.success('Связка удалена из базы знаний')
  } catch {
    toast.error('Ошибка при удалении связки')
  }
}

function formatDate(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleDateString('ru-RU')
}

onMounted(() => {
  loadAliases()
  loadVectorStatus()
})

onBeforeUnmount(() => {
  stopPolling()
  if (searchTimeout) clearTimeout(searchTimeout)
})
</script>
