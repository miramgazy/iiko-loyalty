import re
import os
import json
import logging
from typing import List, Dict, Any, Optional
from decimal import Decimal
import xml.etree.ElementTree as ET
import httpx
from django.core.cache import cache
from django.utils import timezone
from django.db import connection
from rapidfuzz import fuzz, process

from apps.core.models import Organization
from apps.loyalty.services import IikoServerAuthService, IikoAuthService
from apps.invoices.models import SupplierProductAlias, InvoiceItem, IikoProductEmbedding
from apps.invoices.services.calculation_service import PackagingCalculationService
from apps.invoices.services.embedding_service import EmbeddingService

logger = logging.getLogger(__name__)

# Базовые единицы измерения iiko RMS (UUID -> Человекочитаемое название)
STANDARD_IIKO_MEASURE_UNITS = {
    '7ba81c3a-8de5-8f9d-fb9f-e39efcbc57cc': 'кг',
    'cd19b5ea-1b32-a6e5-1df7-5d2784a0549a': 'шт',
    '6040d92d-e286-f4f9-a613-ed0e6fd241e1': 'порц',
    '69859c74-db72-b006-cba5-326cf6f4fc6e': 'л',
    'b003f902-de36-c128-019f-7e1d6ef2280b': 'услуга',
    'b003f902-de36-c128-019f-7e1d6ef228b2': 'м',
    'b003f902-de36-c128-019f-7e1d6ef22a4a': 'пара',
}

def resolve_measure_unit_name(raw_unit: Optional[str], custom_map: Optional[Dict[str, str]] = None) -> str:
    """
    Преобразует ID единицы измерения (UUID) в человекочитаемое наименование (например: 'кг', 'шт', 'л').
    Если raw_unit уже является названием, возвращает его без изменений.
    """
    if not raw_unit:
        return "кг"
    val = str(raw_unit).strip()
    val_lower = val.lower()

    if custom_map and val_lower in custom_map:
        return custom_map[val_lower]

    if val_lower in STANDARD_IIKO_MEASURE_UNITS:
        return STANDARD_IIKO_MEASURE_UNITS[val_lower]

    # Если значение является UUID (36 символов с 4 дефисами), но не найдено в словаре:
    if len(val) == 36 and val.count('-') == 4:
        return "шт"

    return val


def normalize_product_name(s: str) -> str:
    if not s:
        return ""
    s = s.lower().replace('ё', 'е')
    # Отделяем единицы измерения от чисел (0.33л -> 0.33, 0.5л -> 0.5)
    s = re.sub(r'(\d+(?:[.,]\d+)?)\s*(л|мл|кг|г|гр|шт|бут)\b', r'\1', s)
    # Заменяем знаки препинания на пробелы
    s = re.sub(r'["\'«»“”()\[\],.:;!/?\\_+\-*#%№@]', ' ', s)
    # Удаляем распространенные стоп-слова, юр. формы и тару
    stop_words = {
        'ооо', 'зао', 'оао', 'пао', 'тоо', 'ип', 'чуп', 'тм',
        'кг', 'гр', 'г', 'л', 'мл', 'шт', 'уп', 'кор', 'бан',
        'арт', 'артикул', 'код', 'сорт', 'кат', 'срт', 'категория',
        'блок', 'ящик', 'пакет', 'бутылка', 'бут', 'упак', 'пачка', 'пач',
        'нетто', 'брутто', 'вес', 'весовой', 'охл', 'зам', 'с/м',
        'стекло', 'стекл', 'ст', 'пэт', 'ж/б', 'жб', 'жесть', 'тетрапак', 'тетра', 'вак', 'вакуум'
    }
    tokens = [w for w in s.split() if w not in stop_words and not (w.isdigit() and len(w) >= 4)]
    return ' '.join(tokens)


def extract_food_attributes(text: str) -> Dict[str, Any]:
    """
    Извлекает жесткие кулинарные и физические атрибуты товара:
    - Процент жирности (например: 3.2%, 2.5%, 33%, 82.5%)
    - Объем или вес (в мл или граммах)
    - Состояние (охлажденное vs замороженное)
    - Часть мяса/птицы (филе, бедро, голень, фарш и т.д.)
    """
    if not text:
        return {}
    t = text.lower().replace('ё', 'е')
    attrs = {}

    # 1. Жирность (%)
    fat_match = re.search(r'(\d+(?:[.,]\d+)?)\s*%', t)
    if fat_match:
        try:
            attrs['fat_percent'] = float(fat_match.group(1).replace(',', '.'))
        except ValueError:
            pass

    # 2. Объем / вес в мл или граммах
    vol_match = re.search(r'\b(\d+(?:[.,]\d+)?)\s*(л|мл|кг|г|гр)\b', t)
    if vol_match:
        try:
            val = float(vol_match.group(1).replace(',', '.'))
            u = vol_match.group(2)
            if u == 'л':
                attrs['volume_ml'] = round(val * 1000.0, 1)
            elif u == 'мл':
                attrs['volume_ml'] = round(val, 1)
            elif u == 'кг':
                attrs['weight_g'] = round(val * 1000.0, 1)
            elif u in ('г', 'гр'):
                attrs['weight_g'] = round(val, 1)
        except ValueError:
            pass

    # 3. Физическое состояние
    if re.search(r'\b(охл|охлажден\w*)\b', t):
        attrs['state'] = 'chilled'
    elif re.search(r'\b(зам|заморож\w*|с/м|св/м|свежеморож\w*)\b', t):
        attrs['state'] = 'frozen'

    # 4. Часть разделки мяса / птицы
    parts = ['филе', 'фарш', 'бедро', 'голень', 'крыло', 'тушка', 'грудка', 'окорок', 'шея', 'вырезка', 'лопатка']
    for p in parts:
        if re.search(r'\b' + p + r'\w*\b', t):
            attrs['meat_part'] = p
            break

    return attrs


def check_attribute_compatibility(query_attrs: Dict[str, Any], cand_attrs: Dict[str, Any]) -> float:
    """
    Attribute Guard: Вычисляет коэффициент совместимости атрибутов (0.2 .. 1.2):
    - Несовпадение жирности (3.2% vs 2.5%) -> штраф 0.25
    - Несовпадение состояния (охл vs заморозка) -> штраф 0.35
    - Несовпадение части мяса (филе vs бедро) -> штраф 0.25
    - Совпадение жирности -> бонус 1.15
    - Совпадение части мяса -> бонус 1.10
    """
    multiplier = 1.0

    # Проверка жирности
    q_fat = query_attrs.get('fat_percent')
    c_fat = cand_attrs.get('fat_percent')
    if q_fat is not None and c_fat is not None:
        if abs(q_fat - c_fat) > 0.1:
            return 0.25  # Жесткий конфликт жирности
        else:
            multiplier *= 1.15

    # Проверка состояния
    q_state = query_attrs.get('state')
    c_state = cand_attrs.get('state')
    if q_state and c_state:
        if q_state != c_state:
            return 0.35  # Жесткий конфликт: охлажденное vs замороженное
        else:
            multiplier *= 1.05

    # Проверка части мяса
    q_part = query_attrs.get('meat_part')
    c_part = cand_attrs.get('meat_part')
    if q_part and c_part:
        if q_part != c_part:
            return 0.25  # Жесткий конфликт: филе vs бедро
        else:
            multiplier *= 1.10

    # Проверка фасовки (если оба явно указали объем/вес)
    q_vol = query_attrs.get('volume_ml')
    c_vol = cand_attrs.get('volume_ml')
    if q_vol and c_vol and abs(q_vol - c_vol) > 50:
        multiplier *= 0.70

    q_wt = query_attrs.get('weight_g')
    c_wt = cand_attrs.get('weight_g')
    if q_wt and c_wt and abs(q_wt - c_wt) > 50:
        multiplier *= 0.70

    return round(multiplier, 3)


def score_catalog_item(
    clean_name: str,
    raw_name: str,
    norm_clean: str,
    norm_raw: str,
    query_attrs: Dict[str, Any],
    prod: Dict[str, Any]
) -> float:
    """
    Вычисляет оценку схожести (0.0..1.0) между товаром из накладной и позицией каталога iiko.
    Применяет Attribute Guard для предотвращения путаницы параметров (жирность, сорт, вид разделки).
    """
    prod_name = prod.get('name', '')
    if not prod_name:
        return 0.0

    norm_prod = normalize_product_name(prod_name)
    cand_attrs = extract_food_attributes(prod_name)
    attr_mult = check_attribute_compatibility(query_attrs, cand_attrs)

    # Если есть жесткий конфликт атрибутов (жирность/состояние), сразу сбрасываем оценку
    if attr_mult < 0.4:
        return round(0.20 * attr_mult, 3)

    # 1. Точное совпадение после нормализации
    if norm_prod and (norm_prod == norm_clean or norm_prod == norm_raw):
        return round(min(1.0, 1.0 * attr_mult), 3)

    # 1.1 Прямое совпадение по штрихкоду (EAN-8/12/13/14)
    prod_code = str(prod.get('code') or '').strip()
    barcodes_in_raw = set(re.findall(r'\b\d{8,14}\b', raw_name))
    prod_barcodes = set(prod.get('barcodes') or [])
    if (prod_code and prod_code in barcodes_in_raw) or (prod_barcodes & barcodes_in_raw):
        return round(min(1.0, 1.0 * attr_mult), 3)

    # 1.2 Точное совпадение за вычетом родовых категорий и упаковок
    # Например: 'боржоми 0 33' и 'вода боржоми 0 33' или 'минеральная вода боржоми 0.33 газ стекло' -> совпадение 98%
    generic_words = {
        'вода', 'минеральная', 'питьевая', 'напиток', 'лимонад', 'сок', 'морс', 'сироп',
        'сыр', 'масло', 'молоко', 'сливки', 'творог', 'сметана',
        'чай', 'кофе', 'соус', 'паста', 'крупа', 'мука', 'сахар', 'соль',
        'газ', 'газированная', 'негаз', 'негазированная', 'сгазом', 'безгаза',
        'стекло', 'жб', 'бут', 'бутылка', 'пак', 'пакет', 'уп', 'упаковка', 'шт', 'банка'
    }
    set_prod = set(norm_prod.split())
    set_clean = set(norm_clean.split()) if norm_clean else set()
    set_raw = set(norm_raw.split()) if norm_raw else set()

    core_prod = set_prod - generic_words
    core_clean = set_clean - generic_words
    core_raw = set_raw - generic_words

    # Если после вычета родовых слов содержательная часть идентична
    if core_prod and ((core_clean and core_prod == core_clean) or (core_raw and core_prod == core_raw)):
        return round(min(1.0, 0.98 * attr_mult), 3)

    if set_prod and (set_clean or set_raw):
        diff_clean = set_prod ^ set_clean
        diff_raw = set_prod ^ set_raw
        if (diff_clean and diff_clean.issubset(generic_words) and (set_prod & set_clean)) or \
           (diff_raw and diff_raw.issubset(generic_words) and (set_prod & set_raw)):
            return round(min(1.0, 0.98 * attr_mult), 3)

    # 2. Проверка артикула iiko в тексте накладной
    # Исключаем штрихкоды из текста перед поиском коротких артикулов, чтобы цифры штрихкода
    # (например 860, 339, 133 внутри 4860019001339) не триггерили ложные совпадения чужих товаров!
    raw_without_barcodes = re.sub(r'\b\d{7,14}\b', ' ', raw_name)
    if prod_code and len(prod_code) >= 3:
        code_pattern = r'(?<![A-Za-z0-9а-яА-ЯёЁ])' + re.escape(prod_code) + r'(?![A-Za-z0-9а-яА-ЯёЁ])'
        if re.search(code_pattern, raw_without_barcodes):
            # Проверяем контекст:
            # Для коротких чисто цифровых артикулов требуем либо префикса (арт/код/№),
            # либо базового смыслового сходства названий, чтобы случайные цифры в строке не сопоставили чужой товар!
            has_explicit_prefix = bool(re.search(r'(?:арт(?:икул)?\.?|код|art(?:icle)?\.?|№)\s*:?\s*' + re.escape(prod_code), raw_without_barcodes, re.IGNORECASE))
            has_name_relevance = fuzz.token_set_ratio(norm_prod, norm_clean) >= 35 or fuzz.token_set_ratio(norm_prod, norm_raw) >= 35

            if not prod_code.isdigit() or len(prod_code) >= 6 or has_explicit_prefix or has_name_relevance:
                return round(min(1.0, 0.98 * attr_mult), 3)

    # 3. Совпадение подстроки для составных названий (не менее 2 слов)
    tokens_prod = norm_prod.split()
    tokens_clean = norm_clean.split()
    sub_score = 0.0
    if len(tokens_prod) >= 2 and len(tokens_clean) >= 2:
        if norm_prod in norm_clean or norm_clean in norm_prod:
            sub_score = 0.92

    # 4. Метрики на clean_name (primary)
    score_clean = 0.0
    if clean_name:
        w_clean = fuzz.WRatio(clean_name, prod_name)
        set_clean = fuzz.token_set_ratio(clean_name, prod_name)
        score_clean = max(w_clean, set_clean, sub_score * 100)

    # 5. Метрики на raw_name
    score_raw = 0.0
    if raw_name:
        w_raw = fuzz.WRatio(raw_name, prod_name)
        set_raw = fuzz.token_set_ratio(raw_name, prod_name)
        score_raw = max(w_raw, set_raw)

    best = max(score_clean, score_raw)
    final_score = min(1.0, (best / 100.0) * attr_mult)
    return round(final_score, 3)


def compute_rrf_hybrid_scores(
    lexical_candidates: List[Dict[str, Any]],
    vector_candidates: List[Dict[str, Any]],
    query_attrs: Dict[str, Any],
    k: int = 60
) -> List[Dict[str, Any]]:
    """
    Объединяет кандидатов лексического и векторного поиска по алгоритму Reciprocal Rank Fusion (RRF):
    RRF(d) = sum( 1 / (k + rank_i) )
    С учетом Attribute Guard и бонуса за одновременное вхождение в оба источника.
    """
    # Сортируем списки по исходному скору
    lex_sorted = sorted(lexical_candidates, key=lambda x: x.get('score', 0.0), reverse=True)
    vec_sorted = sorted(vector_candidates, key=lambda x: x.get('score', 0.0), reverse=True)

    pool: Dict[str, Dict[str, Any]] = {}

    for rank, item in enumerate(lex_sorted, start=1):
        pid = item['id']
        pool[pid] = {
            'item': item,
            'lex_rank': rank,
            'vec_rank': None,
            'lex_score': item.get('score', 0.0),
            'vec_score': 0.0,
            'containers': item.get('containers') or []
        }

    for rank, item in enumerate(vec_sorted, start=1):
        pid = item['id']
        if pid in pool:
            pool[pid]['vec_rank'] = rank
            pool[pid]['vec_score'] = item.get('score', 0.0)
        else:
            pool[pid] = {
                'item': item,
                'lex_rank': None,
                'vec_rank': rank,
                'lex_score': 0.0,
                'vec_score': item.get('score', 0.0),
                'containers': item.get('containers') or []
            }

    # Максимальный теоретический RRF балл (ранг 1 в обоих источниках): 2 / (k + 1)
    max_theoretical_rrf = (1.0 / (k + 1)) + (1.0 / (k + 1))

    results = []
    for pid, data in pool.items():
        base_item = data['item']
        lex_rank = data['lex_rank']
        vec_rank = data['vec_rank']
        lex_score = data['lex_score']
        vec_score = data['vec_score']

        rrf = 0.0
        if lex_rank is not None:
            rrf += 1.0 / (k + lex_rank)
        if vec_rank is not None:
            rrf += 1.0 / (k + vec_rank)

        norm_rrf = min(1.0, rrf / max_theoretical_rrf)
        in_both = (lex_rank is not None and vec_rank is not None)

        if in_both:
            # Синергия двух источников
            source = 'hybrid_rrf'
            blended = max(norm_rrf, max(lex_score, vec_score) * 1.05)
        elif lex_rank is not None:
            source = 'fuzzy'
            blended = max(norm_rrf, lex_score)
        else:
            source = 'vector'
            blended = max(norm_rrf, vec_score)

        # Применяем Attribute Guard
        cand_attrs = extract_food_attributes(base_item.get('name', ''))
        attr_mult = check_attribute_compatibility(query_attrs, cand_attrs)

        final_score = min(1.0, round(blended * attr_mult, 3))

        results.append({
            'id': pid,
            'name': base_item.get('name', ''),
            'code': base_item.get('code') or '',
            'unit': base_item.get('unit') or 'кг',
            'containers': data['containers'],
            'score': final_score,
            'source': source
        })

    results.sort(key=lambda x: x['score'], reverse=True)
    return results


def filter_and_rank_catalog(
    catalog: List[Dict[str, Any]],
    query: str,
    limit: int = 50
) -> List[Dict[str, Any]]:
    """
    Интеллектуальный поиск и ранжирование товаров в каталоге iiko.
    Поддерживает:
    - Поиск по коду/артикулу и штрихкоду
    - Точный поиск по подстроке
    - Пословный / токенизированный поиск (например 'Боржоми 0.33л газ' находит 'Вода минеральная Боржоми 0.33л')
    - Нечеткий поиск (fuzzy token_set_ratio) для опечаток
    """
    query = (query or '').strip().lower()
    if not query:
        return catalog[:limit]

    # Разбиваем запрос на токены (слова и числа)
    query_tokens = [t for t in re.split(r'[\s,._/\"\'\-]+', query) if t]
    stopwords = {
        'газ', 'негаз', 'ст', 'стекло', 'жб', 'бут', 'уп', 'пак',
        'л', 'мл', 'кг', 'г', 'гр', 'шт', 'вода', 'мин'
    }
    significant_tokens = [t for t in query_tokens if t not in stopwords and len(t) > 1] or query_tokens

    scored = []
    for p in catalog:
        name = p.get('name', '')
        name_lower = name.lower()
        code = str(p.get('code') or '').strip().lower()
        barcodes = [str(b).strip().lower() for b in p.get('barcodes') or []]

        # 1. Поиск по коду / артикулу или штрихкоду
        if query == code or query in barcodes:
            scored.append((3000, p))
            continue
        if len(query) >= 3 and query in code:
            scored.append((2500, p))
            continue

        # 2. Прямое вхождение всей фразы целиком
        if query in name_lower:
            scored.append((2000 - len(name), p))
            continue

        # 3. Совпадение ключевых токенов запроса
        name_tokens = set(re.split(r'[\s,._/\"\'\-]+', name_lower))
        matched_sig = 0
        for t in significant_tokens:
            if t in name_tokens:
                matched_sig += 1
            elif len(t) >= 3 and any(nt.startswith(t) or t.startswith(nt) for nt in name_tokens if len(nt) >= 3):
                matched_sig += 1

        if matched_sig == 0:
            # Если ключевые токены не совпали, проверяем общий fuzzy token_set_ratio только для длинных запросов
            if len(query) >= 4:
                tsr = fuzz.token_set_ratio(query, name_lower)
                if tsr >= 65:
                    scored.append((tsr, p))
            continue

        token_ratio = matched_sig / len(significant_tokens)
        tsr = fuzz.token_set_ratio(query, name_lower)
        score = (token_ratio * 300) + tsr
        scored.append((score, p))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in scored][:limit]


class InvoiceMatchingService:
    def __init__(self, organization: Organization):
        self.org = organization

    def get_cached_products(self) -> List[Dict[str, Any]]:
        """
        Возвращает список товаров организации из iiko (кэшируется на 1 час).
        Каждый элемент: {'id': 'uuid', 'name': 'Название', 'code': '123', 'unit': 'кг', 'containers': [...]}
        """
        cache_key = f"iiko_products_catalog_{self.org.id}"
        try:
            cached = cache.get(cache_key)
            if cached:
                # Проверяем, нет ли в кэше старых UUID вместо названий единиц
                has_uuid_unit = any(len(p.get("unit", "")) == 36 and "-" in p.get("unit", "") for p in cached[:20])
                if not has_uuid_unit:
                    return cached
        except Exception:
            pass

        products = self._fetch_products_from_iiko()
        if products:
            try:
                cache.set(cache_key, products, timeout=3600)
            except Exception:
                pass
        return products

    def _fetch_measure_units(self, base_url: str, token: str) -> Dict[str, str]:
        """
        Запрашивает актуальный справочник единиц измерения (/resto/api/v2/entities/list?rootType=MeasureUnit)
        и возвращает словарь {unit_uuid: unit_name} (например, {"cd19b5ea-...": "шт", "7ba81c3a-...": "кг"}).
        """
        units_map = dict(STANDARD_IIKO_MEASURE_UNITS)
        try:
            url = f"{base_url}/resto/api/v2/entities/list"
            with httpx.Client(timeout=15, verify=False) as client:
                resp = client.get(url, params={"key": token, "rootType": "MeasureUnit"})
                if resp.status_code == 200:
                    data = resp.json()
                    items = data if isinstance(data, list) else []
                    for u in items:
                        uid = str(u.get("id")).lower()
                        uname = u.get("name")
                        if uid and uname:
                            units_map[uid] = uname
        except Exception as e:
            logger.warning(f"Failed to fetch measure units for org {self.org.id}: {e}")
        return units_map

    def _fetch_assembly_charts_strategies(self, base_url: str, token: str) -> Dict[str, str]:
        """
        Запрашивает актуальные технологические карты (/resto/api/v2/assemblyCharts/getAll)
        и возвращает словарь {assembledProductId: productWriteoffStrategy}.
        - 'ASSEMBLE': списание по ингредиентам (кухонные блюда, соусы, полуфабрикаты). Исключаем!
        - 'DIRECT': списание готовым блюдом (самостоятельные штучные единицы на складе). Оставляем!
        """
        strategies = {}
        try:
            today_str = timezone.now().date().strftime("%Y-%m-%d")
            url = f"{base_url}/resto/api/v2/assemblyCharts/getAll"
            with httpx.Client(timeout=30, verify=False) as client:
                resp = client.get(url, params={"key": token, "dateFrom": today_str, "dateTo": today_str})
                if resp.status_code == 200:
                    data = resp.json()
                    charts = data.get("assemblyCharts", []) if isinstance(data, dict) else data
                    for c in charts:
                        pid = c.get("assembledProductId")
                        strategy = c.get("productWriteoffStrategy")
                        if pid and strategy:
                            strategies[str(pid).lower()] = strategy
        except Exception as e:
            logger.warning(f"Failed to fetch assembly charts for org {self.org.id}: {e}")
        return strategies

    def _fetch_products_from_iiko(self) -> List[Dict[str, Any]]:
        products = []

        # 1. Попытка получить номенклатуру из iiko Server (RMS REST API)
        if self.org.iiko_server_url:
            try:
                auth_service = IikoServerAuthService(self.org)
                token = auth_service.get_access_token()
                base_url = self.org.iiko_server_url.rstrip('/')

                # Получаем стратегии списания из активных ТТК
                strategies = self._fetch_assembly_charts_strategies(base_url, token)

                # Получаем справочник единиц измерения (UUID -> 'кг', 'шт', 'л')
                measure_units = self._fetch_measure_units(base_url, token)

                # Попытка v2 JSON
                v2_url = f"{base_url}/resto/api/v2/entities/products/list"
                with httpx.Client(timeout=30, verify=False) as client:
                    resp = client.get(v2_url, params={"key": token})
                    if resp.status_code == 200:
                        data = resp.json()
                        raw_items = data if isinstance(data, list) else data.get("products", [])
                        for item in raw_items:
                            if item.get("deleted"):
                                continue

                            ptype = (item.get("type") or "GOODS").upper()
                            # Исключаем услуги, модификаторы, тарифы
                            if ptype in ("SERVICE", "MODIFIER", "RATE"):
                                continue

                            pid = str(item.get("id")).lower()
                            strategy = strategies.get(pid)

                            # Для блюд и заготовок:
                            # Если списание по ингредиентам (ASSEMBLE) -> исключаем!
                            # Если списание готовым блюдом (DIRECT) -> оставляем!
                            if ptype in ("DISH", "PREPARED"):
                                if strategy == "ASSEMBLE":
                                    continue
                                if strategy != "DIRECT" and ptype == "DISH":
                                    continue

                            unit_raw = item.get("mainUnit") or item.get("unit") or "кг"
                            unit_name = resolve_measure_unit_name(unit_raw, measure_units)

                            raw_barcodes = item.get("barcodes") or []
                            if isinstance(raw_barcodes, str):
                                raw_barcodes = [raw_barcodes]
                            barcodes = [str(b).strip() for b in raw_barcodes if b]

                            products.append({
                                "id": str(item.get("id")),
                                "name": item.get("name", ""),
                                "code": item.get("code") or item.get("article") or "",
                                "barcodes": barcodes,
                                "unit": unit_name,
                                "containers": item.get("containers", []),
                                "type": ptype
                            })
                        if products:
                            return products

                # Fallback на v1 XML /resto/api/products
                v1_url = f"{base_url}/resto/api/products"
                with httpx.Client(timeout=30, verify=False) as client:
                    resp = client.get(v1_url, params={"key": token})
                    if resp.status_code == 200:
                        root = ET.fromstring(resp.text)
                        for prod_elem in root.findall('.//productDto'):
                            pid = prod_elem.findtext('id')
                            name = prod_elem.findtext('name')
                            code = prod_elem.findtext('num') or prod_elem.findtext('code') or ""
                            main_unit = prod_elem.findtext('mainUnit') or "кг"
                            main_unit = resolve_measure_unit_name(main_unit, measure_units)
                            deleted = prod_elem.findtext('deleted') == 'true'
                            ptype = (prod_elem.findtext('productType') or prod_elem.findtext('type') or 'GOODS').upper()

                            if deleted or not pid or not name:
                                continue

                            if ptype in ("SERVICE", "MODIFIER", "RATE"):
                                continue

                            pid_lower = str(pid).lower()
                            strategy = strategies.get(pid_lower)
                            if ptype in ("DISH", "PREPARED"):
                                if strategy == "ASSEMBLE":
                                    continue
                                if strategy != "DIRECT" and ptype == "DISH":
                                    continue

                            containers = []
                            for c_elem in prod_elem.findall('.//container'):
                                cid = c_elem.findtext('id')
                                cname = c_elem.findtext('name')
                                ccount = c_elem.findtext('count')
                                if cid and cname:
                                    try:
                                        cnt = float(ccount) if ccount else 1.0
                                    except ValueError:
                                        cnt = 1.0
                                    containers.append({'id': cid, 'name': cname, 'count': cnt})

                            xml_barcodes = [b.text.strip() for b in prod_elem.findall('.//barcode') if b.text and b.text.strip()]

                            products.append({
                                "id": pid,
                                "name": name,
                                "code": code,
                                "barcodes": xml_barcodes,
                                "unit": main_unit,
                                "containers": containers,
                                "type": ptype
                            })
                        if products:
                            return products
            except Exception as e:
                logger.warning(f"Failed to fetch products from iiko Server for org {self.org.id}: {e}")

        # 2. Fallback на iiko Cloud Transport API (если доступен)
        if self.org.iiko_api_login and self.org.iiko_organization_id:
            try:
                cloud_auth = IikoAuthService(self.org)
                token = cloud_auth.get_access_token()
                base_cloud = self.org.iiko_api_base_url.rstrip('/')
                if '/api/v2' in base_cloud:
                    base_cloud = base_cloud.replace('/api/v2', '/api/1')
                url = f"{base_cloud}/nomenclature"
                payload = {"organizationId": str(self.org.iiko_organization_id)}
                headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
                with httpx.Client(timeout=30) as client:
                    resp = client.post(url, json=payload, headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        for p in data.get("products", []):
                            if p.get("isDeleted"):
                                continue
                            ptype = (p.get("type") or "GOODS").upper()
                            if ptype in ("SERVICE", "MODIFIER", "RATE", "DISH"):
                                continue
                            barcodes = []
                            if p.get("barcode"):
                                barcodes.append(str(p["barcode"]).strip())
                            for b in p.get("barcodes") or []:
                                if b and str(b).strip() not in barcodes:
                                    barcodes.append(str(b).strip())

                            products.append({
                                "id": str(p.get("id")),
                                "name": p.get("name", ""),
                                "code": p.get("code") or "",
                                "barcodes": barcodes,
                                "unit": resolve_measure_unit_name(p.get("unit") or "кг"),
                                "containers": [],
                                "type": ptype
                            })
            except Exception as e:
                logger.error(f"Failed to fetch nomenclature from iiko Cloud for org {self.org.id}: {e}")

        return products

    def prefetch_query_embeddings(self, texts: List[str]) -> Dict[str, List[float]]:
        """
        Вычисляет эмбеддинги для всех строк накладной ОДНИМ батч-запросом вместо десятков
        последовательных HTTP-запросов. Ускоряет сопоставление накладной в 10-20 раз.
        """
        emb_service = EmbeddingService(self.org)
        if not emb_service.is_configured():
            return {}

        try:
            has_embeddings = IikoProductEmbedding.objects.filter(
                organization=self.org,
                embedding__isnull=False
            ).exists()
            if not has_embeddings:
                return {}

            unique_texts = []
            seen = set()
            for t in texts:
                cleaned = (t or "").strip()
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    unique_texts.append(cleaned)

            if not unique_texts:
                return {}

            vectors = emb_service.get_embeddings_batch(unique_texts, batch_size=50)
            return {
                txt: vec
                for txt, vec in zip(unique_texts, vectors)
                if vec is not None
            }
        except Exception as e:
            logger.warning(f"Prefetch query embeddings failed for org {self.org.id}: {e}")
            return {}

    def _find_vector_candidates(
        self,
        query_text: str,
        precomputed_vec: Optional[List[float]] = None,
        has_embeddings: Optional[bool] = None,
    ) -> List[Dict[str, Any]]:
        """
        Выполняет семантический векторный поиск в pgvector (IikoProductEmbedding)
        по тексту (clean_name или raw_name).
        """
        if not query_text:
            return []

        try:
            if has_embeddings is None:
                has_embeddings = IikoProductEmbedding.objects.filter(
                    organization=self.org,
                    embedding__isnull=False
                ).exists()
            if not has_embeddings:
                return []

            if precomputed_vec is not None:
                query_vec = precomputed_vec
            else:
                emb_service = EmbeddingService(self.org)
                if not emb_service.is_configured():
                    return []
                query_vec = emb_service.get_embedding(query_text)

            if not query_vec:
                return []

            vector_candidates = []
            if connection.vendor == 'postgresql':
                from pgvector.django import CosineDistance
                qs = (
                    IikoProductEmbedding.objects.filter(
                        organization=self.org,
                        embedding__isnull=False
                    )
                    .annotate(distance=CosineDistance('embedding', query_vec))
                    .order_by('distance')[:10]
                )
                for item in qs:
                    dist = float(item.distance) if item.distance is not None else 1.0
                    sim = round(max(0.0, 1.0 - dist), 3)
                    if sim >= 0.40:
                        vector_candidates.append({
                            'id': str(item.iiko_product_id),
                            'name': item.name,
                            'code': item.code or '',
                            'unit': resolve_measure_unit_name(item.unit or 'кг'),
                            'score': sim,
                            'source': 'vector'
                        })
            else:
                # Python / NumPy fallback для SQLite и модульных тестов
                import numpy as np
                emb_items = list(
                    IikoProductEmbedding.objects.filter(
                        organization=self.org,
                        embedding__isnull=False
                    )[:2000]
                )
                if emb_items:
                    q_arr = np.array(query_vec, dtype=np.float32)
                    q_norm = np.linalg.norm(q_arr)
                    if q_norm > 0:
                        q_arr = q_arr / q_norm
                        for item in emb_items:
                            v_arr = np.array(item.embedding, dtype=np.float32)
                            v_norm = np.linalg.norm(v_arr)
                            if v_norm > 0:
                                sim = float(np.dot(q_arr, v_arr / v_norm))
                                if sim >= 0.40:
                                    vector_candidates.append({
                                        'id': str(item.iiko_product_id),
                                        'name': item.name,
                                        'code': item.code or '',
                                        'unit': resolve_measure_unit_name(item.unit or 'кг'),
                                        'score': round(sim, 3),
                                        'source': 'vector'
                                    })
                        vector_candidates.sort(key=lambda x: x['score'], reverse=True)
                        vector_candidates = vector_candidates[:10]

            return vector_candidates
        except Exception as e:
            logger.warning(f"Vector search failed for org {self.org.id}: {e}")
            return []

    def _rerank_with_llm(
        self,
        raw_name: str,
        clean_name: str,
        candidates: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """
        Использует быструю LLM (Gemini 2.5 Flash / GPT-4o-mini) как Cross-Encoder Reranker
        для разрешения неоднозначных и спорных совпадений между топ-кандидатами.
        """
        api_key = (
            self.org.vision_llm_api_key
            or os.environ.get('GEMINI_API_KEY')
            or os.environ.get('OPENAI_API_KEY')
        )
        if not api_key or not candidates:
            return None

        provider = (self.org.vision_llm_provider or 'gemini').lower()
        # Для быстрого реранкинга OpenAI используем gpt-4o-mini вместо тяжёлого gpt-4o
        if provider == 'openai':
            model = 'gpt-4o-mini' if (self.org.vision_llm_model in ('', None, 'gpt-4o')) else self.org.vision_llm_model
        else:
            model = self.org.vision_llm_model or 'gemini-2.5-flash'
        base_url = (self.org.vision_llm_base_url or '').rstrip('/')

        cand_descriptions = []
        for idx, c in enumerate(candidates, start=1):
            unit = c.get('unit') or 'кг'
            cand_descriptions.append(f"[{idx}] \"{c['name']}\" (ед.изм: {unit})")

        prompt = (
            f"Вы — кулинарный эксперт и товаровед по ресторанному учету (iiko).\n"
            f"Сопоставьте товар из товарной накладной с позицией каталога ресторана.\n\n"
            f"Товар из накладной: \"{raw_name}\" (очищенное наименование: \"{clean_name}\")\n\n"
            f"Кандидаты из каталога ресторана:\n"
            + "\n".join(cand_descriptions) + "\n\n"
            f"Правила выбора:\n"
            f"1. Выберите номер (от 1 до {len(candidates)}), который ТОЧНО соответствует товару по кулинарному назначению, сорту, жирности и виду разделки.\n"
            f"2. Если ни один вариант точно не подходит — укажите selected_index: 0.\n"
            f"3. Ответ верните СТРОГО в формате JSON:\n"
            f"{{\"selected_index\": 1, \"confidence\": 0.95, \"reason\": \"Краткая причина выбора\"}}"
        )

        try:
            if provider == 'openai':
                url = f"{base_url}/chat/completions" if base_url else "https://api.openai.com/v1/chat/completions"
                headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.0,
                    "response_format": {"type": "json_object"}
                }
                with httpx.Client(timeout=8.0) as client:
                    resp = client.post(url, json=payload, headers=headers)
                    if resp.status_code == 200:
                        content = resp.json()["choices"][0]["message"]["content"]
                        return json.loads(content)
            else:
                # Gemini
                url = (
                    f"{base_url}/v1beta/models/{model}:generateContent?key={api_key}"
                    if base_url
                    else f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                )
                payload = {
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"}
                }
                with httpx.Client(timeout=8.0) as client:
                    resp = client.post(url, json=payload)
                    if resp.status_code == 200:
                        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                        return json.loads(text)
        except Exception as e:
            logger.warning(f"LLM reranking call failed for '{raw_name}': {e}")
            return None

    def match_item(
        self,
        raw_name: str,
        clean_name: str = "",
        supplier_id: Optional[str] = None,
        raw_amount: float = 0.0,
        raw_price: float = 0.0,
        raw_sum: float = 0.0,
        packaging_hint: str = "",
        catalog_override: Optional[List[Dict[str, Any]]] = None,
        precomputed_embeddings: Optional[Dict[str, List[float]]] = None,
        has_embeddings: Optional[bool] = None,
        allow_llm_rerank: bool = True,
    ) -> Dict[str, Any]:
        """
        Сопоставляет строку документа со справочником iiko.
        Использует:
        1. Базу знаний поставщика (exact match по нормализованным алиасам)
        2. Attribute Guard (проверка жирности, объема, заморозки/охлаждения, части туши)
        3. Гибридный поиск (RapidFuzz + pgvector с Reciprocal Rank Fusion)
        4. LLM-as-a-Reranker для спорных позиций
        """
        raw_name = (raw_name or "").strip()
        clean_name = (clean_name or "").strip()

        norm_raw = normalize_product_name(raw_name)
        norm_clean = normalize_product_name(clean_name) if clean_name else norm_raw
        query_attrs = extract_food_attributes(f"{clean_name} {raw_name}")

        # 1-й Уровень: База знаний (Exact Match по алиасам для поставщика)
        alias_query = SupplierProductAlias.objects.filter(organization=self.org)
        if supplier_id:
            alias_query = alias_query.filter(supplier_id=supplier_id)

        alias = (
            alias_query.filter(normalized_raw_name=norm_raw).first() or
            (alias_query.filter(normalized_raw_name=norm_clean).first() if norm_clean else None)
        )

        catalog = catalog_override if catalog_override is not None else (self.get_cached_products() or [])

        if alias:
            calc = PackagingCalculationService.calculate_item_values(
                raw_amount, raw_price, raw_sum, alias.default_packaging_coefficient
            )
            alias_unit = "кг"
            for p in catalog:
                if str(p['id']).lower() == str(alias.iiko_product_id).lower():
                    alias_unit = resolve_measure_unit_name(p.get('unit') or 'кг')
                    break
            alias_unit = resolve_measure_unit_name(alias_unit)

            return {
                'match_status': InvoiceItem.MATCH_STATUS_GREEN,
                'match_source': 'knowledge_base',
                'confidence': 1.0,
                'product_id': str(alias.iiko_product_id),
                'product_name': alias.iiko_product_name,
                'product_code': '',
                'product_unit': alias_unit,
                'packaging_coefficient': float(alias.default_packaging_coefficient),
                'container_id': str(alias.default_container_id) if alias.default_container_id else None,
                'container_name': alias.default_container_name,
                'candidates': [],
                **calc
            }

        # Определение фасовки из текста
        packaging_coeff = Decimal('1.000')
        container_id = None
        container_name = ""

        full_text = f"{raw_name} {clean_name} {packaging_hint}".lower()
        weight_match = re.search(r'(\d+(?:[.,]\d+)?)\s*(кг|г|гр|л|мл)\b', full_text)
        if weight_match:
            num_val = float(weight_match.group(1).replace(',', '.'))
            unit_val = weight_match.group(2)
            if unit_val in ('г', 'гр', 'мл'):
                packaging_coeff = Decimal(str(round(num_val / 1000.0, 3)))
            elif unit_val in ('кг', 'л'):
                packaging_coeff = Decimal(str(round(num_val, 3)))

        calc = PackagingCalculationService.calculate_item_values(
            raw_amount, raw_price, raw_sum, packaging_coeff
        )

        # 2-й Уровень: Лексический поиск с Attribute Guard
        scored_candidates = []
        for prod in catalog:
            score = score_catalog_item(
                clean_name=clean_name,
                raw_name=raw_name,
                norm_clean=norm_clean,
                norm_raw=norm_raw,
                query_attrs=query_attrs,
                prod=prod
            )
            if score >= 0.35:
                scored_candidates.append({
                    'id': str(prod['id']),
                    'name': prod['name'],
                    'code': prod.get('code') or '',
                    'unit': resolve_measure_unit_name(prod.get('unit') or 'кг'),
                    'containers': prod.get('containers') or [],
                    'score': score,
                    'source': 'fuzzy'
                })

        # 3-й Уровень: Семантический векторный поиск в pgvector
        # Если лексический поиск уже нашел почти точное совпадение (>= 0.95), не тратим время на векторный запрос
        top_lex_score = max((c['score'] for c in scored_candidates), default=0.0)
        vector_candidates = []
        if top_lex_score < 0.95:
            # Ищем и по clean_name, и по raw_name, чтобы не потерять бренды ("Боржоми", "Tassay", "Heinz")
            if clean_name:
                pre_clean = precomputed_embeddings.get(clean_name) if precomputed_embeddings is not None else None
                if precomputed_embeddings is None or pre_clean is not None:
                    vector_candidates = self._find_vector_candidates(
                        clean_name, precomputed_vec=pre_clean, has_embeddings=has_embeddings
                    )
            if raw_name and raw_name.lower() != clean_name.lower():
                pre_raw = precomputed_embeddings.get(raw_name) if precomputed_embeddings is not None else None
                if precomputed_embeddings is None or pre_raw is not None:
                    raw_vectors = self._find_vector_candidates(
                        raw_name, precomputed_vec=pre_raw, has_embeddings=has_embeddings
                    )
                    existing_v_ids = {v['id'] for v in vector_candidates}
                    for rv in raw_vectors:
                        if rv['id'] not in existing_v_ids:
                            vector_candidates.append(rv)
                        else:
                            for v in vector_candidates:
                                if v['id'] == rv['id']:
                                    v['score'] = max(v['score'], rv['score'])

        # 4-й Уровень: Слияние через Reciprocal Rank Fusion (RRF)
        combined_candidates = compute_rrf_hybrid_scores(
            lexical_candidates=scored_candidates,
            vector_candidates=vector_candidates,
            query_attrs=query_attrs,
            k=60
        )
        candidates = combined_candidates[:5]

        # 5-й Уровень: LLM Reranker для спорных кандидатов
        top_cand = candidates[0] if candidates else None
        second_cand = candidates[1] if len(candidates) > 1 else None

        if allow_llm_rerank and top_cand and len(candidates) >= 1:
            needs_rerank = False
            # Если топовый кандидат в зоне сомнения (0.40 .. 0.84)
            if 0.40 <= top_cand['score'] < 0.85:
                needs_rerank = True
            # Или если топ-2 кандидата идут вплотную
            elif second_cand and abs(top_cand['score'] - second_cand['score']) < 0.08 and top_cand['score'] >= 0.45:
                needs_rerank = True

            if needs_rerank:
                llm_res = self._rerank_with_llm(raw_name=raw_name, clean_name=clean_name, candidates=candidates)
                if llm_res and isinstance(llm_res, dict):
                    sel_idx = llm_res.get('selected_index')
                    if isinstance(sel_idx, int) and 1 <= sel_idx <= len(candidates):
                        chosen = candidates[sel_idx - 1]
                        conf = float(llm_res.get('confidence') or 0.90)
                        if conf >= 0.70:
                            chosen['score'] = max(0.88, round(conf, 3))
                            chosen['source'] = 'llm_rerank'
                            chosen['match_reason'] = llm_res.get('reason', '')
                            # Перемещаем выбранного на первое место
                            candidates.remove(chosen)
                            candidates.insert(0, chosen)

        best_candidate = candidates[0] if candidates else None
        best_score = best_candidate['score'] if best_candidate else 0.0
        best_source = best_candidate.get('source', 'fuzzy') if best_candidate else 'fuzzy'
        best_unit = resolve_measure_unit_name(best_candidate.get('unit') or 'кг') if best_candidate else 'кг'

        # Градация уверенности:
        # Score >= 0.85 -> ЗЕЛЕНЫЙ (Точное совпадение)
        # 0.50 <= Score < 0.85 -> ЖЕЛТЫЙ (Вероятный вариант, предлагаем подтвердить)
        # Score < 0.50 -> КРАСНЫЙ (Не найдено, но кандидаты доступны для выбора в 1 клик)
        if best_score >= 0.85 and best_candidate:
            return {
                'match_status': InvoiceItem.MATCH_STATUS_GREEN,
                'match_source': best_source,
                'confidence': best_score,
                'product_id': best_candidate['id'],
                'product_name': best_candidate['name'],
                'product_code': best_candidate['code'],
                'product_unit': best_unit,
                'packaging_coefficient': float(packaging_coeff),
                'container_id': container_id,
                'container_name': container_name,
                'candidates': candidates,
                **calc
            }
        elif best_score >= 0.50 and best_candidate:
            return {
                'match_status': InvoiceItem.MATCH_STATUS_YELLOW,
                'match_source': best_source,
                'confidence': best_score,
                'product_id': best_candidate['id'],
                'product_name': best_candidate['name'],
                'product_code': best_candidate['code'],
                'product_unit': best_unit,
                'packaging_coefficient': float(packaging_coeff),
                'container_id': container_id,
                'container_name': container_name,
                'candidates': candidates,
                **calc
            }
        else:
            return {
                'match_status': InvoiceItem.MATCH_STATUS_RED,
                'match_source': 'manual',
                'confidence': best_score,
                'product_id': None,
                'product_name': '',
                'product_code': '',
                'product_unit': '',
                'packaging_coefficient': float(packaging_coeff),
                'container_id': container_id,
                'container_name': container_name,
                'candidates': candidates,
                **calc
            }

    def _rerank_batch_with_llm(
        self,
        ambiguous_items: List[Dict[str, Any]],
        chunk_size: int = 20,
    ) -> Dict[int, Dict[str, Any]]:
        """
        Пакетный LLM-реранкер: отправляет все спорные позиции накладной ОДНИМ запросом
        вместо N отдельных HTTP-вызовов.
        Ускоряет реранкинг в 5-10 раз и экономит ~60-70% входных токенов.
        Возвращает словарь {item_idx: {"selected_index": int, "confidence": float, "reason": str}}.
        """
        api_key = (
            self.org.vision_llm_api_key
            or os.environ.get('GEMINI_API_KEY')
            or os.environ.get('OPENAI_API_KEY')
        )
        if not api_key or not ambiguous_items:
            return {}

        provider = (self.org.vision_llm_provider or 'gemini').lower()
        if provider == 'openai':
            model = 'gpt-4o-mini' if (self.org.vision_llm_model in ('', None, 'gpt-4o')) else self.org.vision_llm_model
        elif provider == 'gemini':
            model = self.org.vision_llm_model or 'gemini-2.5-flash'
        else:
            # Для неподдерживаемых провайдеров пропускаем пакетный реранк
            return {}

        base_url = (self.org.vision_llm_base_url or '').rstrip('/')
        merged_results: Dict[int, Dict[str, Any]] = {}

        for start in range(0, len(ambiguous_items), chunk_size):
            batch = ambiguous_items[start : start + chunk_size]
            blocks = []
            for entry in batch:
                item_idx = entry['item_idx']
                raw_name = entry['raw_name']
                clean_name = entry['clean_name']
                cands = entry['candidates']
                cand_lines = [
                    f"  [{ci}] \"{c['name']}\" (ед: {c.get('unit') or 'кг'})"
                    for ci, c in enumerate(cands, start=1)
                ]
                blocks.append(
                    f"Позиция #{item_idx}: \"{raw_name}\" (ядро: \"{clean_name}\")\n"
                    + "\n".join(cand_lines)
                )

            prompt = (
                "Вы — товаровед ресторанного учета iiko. Сопоставьте каждую позицию накладной с подходящим кандидатом из каталога.\n"
                "Правила:\n"
                "1. Для каждой позиции выберите номер кандидата (1..N), точно совпадающего по товару, бренду, жирности, сорту и виду разделки.\n"
                "2. Если ни один кандидат точно не подходит — укажите selected_index: 0.\n"
                "3. Верните СТРОГО JSON вида:\n"
                "{\"results\": [{\"item_idx\": 0, \"selected_index\": 1, \"confidence\": 0.95, \"reason\": \"кратко\"}]}\n\n"
                + "\n\n".join(blocks)
            )

            try:
                raw_json_str = None
                if provider == 'openai':
                    url = f"{base_url}/chat/completions" if base_url else "https://api.openai.com/v1/chat/completions"
                    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
                    payload = {
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                    }
                    with httpx.Client(timeout=20.0) as client:
                        resp = client.post(url, json=payload, headers=headers)
                        if resp.status_code == 200:
                            raw_json_str = resp.json()["choices"][0]["message"]["content"]
                else:
                    url = (
                        f"{base_url}/v1beta/models/{model}:generateContent?key={api_key}"
                        if base_url
                        else f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                    )
                    payload = {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
                    }
                    with httpx.Client(timeout=20.0) as client:
                        resp = client.post(url, json=payload)
                        if resp.status_code == 200:
                            raw_json_str = resp.json()["candidates"][0]["content"]["parts"][0]["text"]

                if raw_json_str:
                    parsed = json.loads(raw_json_str)
                    for r in parsed.get("results", []):
                        if isinstance(r, dict) and isinstance(r.get("item_idx"), int):
                            merged_results[r["item_idx"]] = r
            except Exception as e:
                logger.warning(f"Batch LLM reranking failed for chunk ({len(batch)} items): {e}")

        return merged_results

    def match_items_batch(
        self,
        items_data: List[Dict[str, Any]],
        supplier_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Оптимизированный 3-этапный пакетный матчинг всех строк накладной:
        1. Локальный проход (База знаний + лексический поиск): 0 сетевых вызовов.
        2. Один батч-запрос эмбеддингов ТОЛЬКО для ненайденных (score < 0.95) строк.
        3. Один батч-запрос LLM-реранкера ТОЛЬКО для спорных строк (0.40..0.84).
        """
        if not items_data:
            return []

        catalog = self.get_cached_products() or []
        catalog_unit_by_id = {
            str(p['id']).lower(): resolve_measure_unit_name(p.get('unit') or 'кг')
            for p in catalog
            if p.get('id')
        }

        # Загружаем алиасы Базы знаний одним SQL-запросом
        alias_qs = SupplierProductAlias.objects.filter(organization=self.org)
        if supplier_id:
            alias_qs = alias_qs.filter(supplier_id=supplier_id)
        alias_map = {a.normalized_raw_name: a for a in alias_qs}

        working: List[Dict[str, Any]] = []
        texts_to_embed: List[str] = []

        # === Этап 1: Мгновенный локальный проход (База знаний + лексический скоринг) ===
        for idx, it in enumerate(items_data):
            raw_name = (it.get('raw_name') or '').strip()
            clean_name = (it.get('clean_name') or '').strip()
            raw_amount = float(it.get('raw_amount') or 0.0)
            raw_price = float(it.get('raw_price') or 0.0)
            raw_sum = float(it.get('raw_sum') or 0.0)
            packaging_hint = str(it.get('packaging_hint') or '')

            norm_raw = normalize_product_name(raw_name)
            norm_clean = normalize_product_name(clean_name) if clean_name else norm_raw
            query_attrs = extract_food_attributes(f"{clean_name} {raw_name}")

            # 1.1 Проверка Базы знаний
            alias = alias_map.get(norm_raw) or (alias_map.get(norm_clean) if norm_clean else None)
            if alias:
                calc = PackagingCalculationService.calculate_item_values(
                    raw_amount, raw_price, raw_sum, alias.default_packaging_coefficient
                )
                alias_unit = catalog_unit_by_id.get(str(alias.iiko_product_id).lower(), 'кг')
                working.append({
                    'done': True,
                    'result': {
                        'match_status': InvoiceItem.MATCH_STATUS_GREEN,
                        'match_source': 'knowledge_base',
                        'confidence': 1.0,
                        'product_id': str(alias.iiko_product_id),
                        'product_name': alias.iiko_product_name,
                        'product_code': '',
                        'product_unit': alias_unit,
                        'packaging_coefficient': float(alias.default_packaging_coefficient),
                        'container_id': str(alias.default_container_id) if alias.default_container_id else None,
                        'container_name': alias.default_container_name,
                        'candidates': [],
                        **calc
                    }
                })
                continue

            # Определение фасовки из текста
            packaging_coeff = Decimal('1.000')
            full_text = f"{raw_name} {clean_name} {packaging_hint}".lower()
            weight_match = re.search(r'(\d+(?:[.,]\d+)?)\s*(кг|г|гр|л|мл)\b', full_text)
            if weight_match:
                num_val = float(weight_match.group(1).replace(',', '.'))
                unit_val = weight_match.group(2)
                if unit_val in ('г', 'гр', 'мл'):
                    packaging_coeff = Decimal(str(round(num_val / 1000.0, 3)))
                elif unit_val in ('кг', 'л'):
                    packaging_coeff = Decimal(str(round(num_val, 3)))

            calc = PackagingCalculationService.calculate_item_values(
                raw_amount, raw_price, raw_sum, packaging_coeff
            )

            # 1.2 Лексический поиск с Attribute Guard
            scored_candidates = []
            for prod in catalog:
                score = score_catalog_item(
                    clean_name=clean_name,
                    raw_name=raw_name,
                    norm_clean=norm_clean,
                    norm_raw=norm_raw,
                    query_attrs=query_attrs,
                    prod=prod
                )
                if score >= 0.35:
                    scored_candidates.append({
                        'id': str(prod['id']),
                        'name': prod['name'],
                        'code': prod.get('code') or '',
                        'unit': resolve_measure_unit_name(prod.get('unit') or 'кг'),
                        'containers': prod.get('containers') or [],
                        'score': score,
                        'source': 'fuzzy'
                    })

            top_lex = max((c['score'] for c in scored_candidates), default=0.0)
            needs_vector = top_lex < 0.95
            if needs_vector:
                if clean_name:
                    texts_to_embed.append(clean_name)
                if raw_name and raw_name.lower() != clean_name.lower():
                    texts_to_embed.append(raw_name)

            working.append({
                'done': False,
                'idx': idx,
                'raw_name': raw_name,
                'clean_name': clean_name,
                'query_attrs': query_attrs,
                'scored_candidates': scored_candidates,
                'needs_vector': needs_vector,
                'packaging_coeff': packaging_coeff,
                'calc': calc,
            })

        # === Этап 2: Один батч-запрос эмбеддингов ТОЛЬКО для оставшихся строк ===
        precomputed_embeddings = self.prefetch_query_embeddings(texts_to_embed) if texts_to_embed else {}
        has_embeddings = bool(precomputed_embeddings)

        ambiguous_for_rerank: List[Dict[str, Any]] = []

        for entry in working:
            if entry['done']:
                continue

            vector_candidates = []
            if entry['needs_vector'] and has_embeddings:
                cn = entry['clean_name']
                rn = entry['raw_name']
                if cn and cn in precomputed_embeddings:
                    vector_candidates = self._find_vector_candidates(
                        cn, precomputed_vec=precomputed_embeddings[cn], has_embeddings=True
                    )
                if rn and rn.lower() != cn.lower() and rn in precomputed_embeddings:
                    raw_vectors = self._find_vector_candidates(
                        rn, precomputed_vec=precomputed_embeddings[rn], has_embeddings=True
                    )
                    existing_v_ids = {v['id'] for v in vector_candidates}
                    for rv in raw_vectors:
                        if rv['id'] not in existing_v_ids:
                            vector_candidates.append(rv)
                        else:
                            for v in vector_candidates:
                                if v['id'] == rv['id']:
                                    v['score'] = max(v['score'], rv['score'])

            combined = compute_rrf_hybrid_scores(
                lexical_candidates=entry['scored_candidates'],
                vector_candidates=vector_candidates,
                query_attrs=entry['query_attrs'],
                k=60
            )
            candidates = combined[:5]
            entry['candidates'] = candidates

            top_cand = candidates[0] if candidates else None
            second_cand = candidates[1] if len(candidates) > 1 else None
            if top_cand:
                is_ambiguous = (
                    (0.40 <= top_cand['score'] < 0.85)
                    or (second_cand is not None and abs(top_cand['score'] - second_cand['score']) < 0.08 and top_cand['score'] >= 0.45)
                )
                if is_ambiguous:
                    ambiguous_for_rerank.append({
                        'item_idx': entry['idx'],
                        'raw_name': entry['raw_name'],
                        'clean_name': entry['clean_name'],
                        'candidates': candidates,
                    })

        # === Этап 3: Один батч-запрос LLM-реранкера для всех спорных позиций ===
        rerank_map = self._rerank_batch_with_llm(ambiguous_for_rerank) if ambiguous_for_rerank else {}

        final_results: List[Dict[str, Any]] = []
        for entry in working:
            if entry['done']:
                final_results.append(entry['result'])
                continue

            candidates = entry['candidates']
            llm_res = rerank_map.get(entry['idx'])
            if llm_res and isinstance(llm_res, dict):
                sel_idx = llm_res.get('selected_index')
                if isinstance(sel_idx, int) and 1 <= sel_idx <= len(candidates):
                    chosen = candidates[sel_idx - 1]
                    conf = float(llm_res.get('confidence') or 0.90)
                    if conf >= 0.70:
                        chosen['score'] = max(0.88, round(conf, 3))
                        chosen['source'] = 'llm_rerank'
                        chosen['match_reason'] = llm_res.get('reason', '')
                        candidates.remove(chosen)
                        candidates.insert(0, chosen)

            best_candidate = candidates[0] if candidates else None
            best_score = best_candidate['score'] if best_candidate else 0.0
            best_source = best_candidate.get('source', 'fuzzy') if best_candidate else 'fuzzy'
            best_unit = resolve_measure_unit_name(best_candidate.get('unit') or 'кг') if best_candidate else 'кг'
            packaging_coeff = entry['packaging_coeff']
            calc = entry['calc']

            if best_score >= 0.85 and best_candidate:
                final_results.append({
                    'match_status': InvoiceItem.MATCH_STATUS_GREEN,
                    'match_source': best_source,
                    'confidence': best_score,
                    'product_id': best_candidate['id'],
                    'product_name': best_candidate['name'],
                    'product_code': best_candidate['code'],
                    'product_unit': best_unit,
                    'packaging_coefficient': float(packaging_coeff),
                    'container_id': None,
                    'container_name': '',
                    'candidates': candidates,
                    **calc
                })
            elif best_score >= 0.50 and best_candidate:
                final_results.append({
                    'match_status': InvoiceItem.MATCH_STATUS_YELLOW,
                    'match_source': best_source,
                    'confidence': best_score,
                    'product_id': best_candidate['id'],
                    'product_name': best_candidate['name'],
                    'product_code': best_candidate['code'],
                    'product_unit': best_unit,
                    'packaging_coefficient': float(packaging_coeff),
                    'container_id': None,
                    'container_name': '',
                    'candidates': candidates,
                    **calc
                })
            else:
                final_results.append({
                    'match_status': InvoiceItem.MATCH_STATUS_RED,
                    'match_source': 'manual',
                    'confidence': best_score,
                    'product_id': None,
                    'product_name': '',
                    'product_code': '',
                    'product_unit': '',
                    'packaging_coefficient': float(packaging_coeff),
                    'container_id': None,
                    'container_name': '',
                    'candidates': candidates,
                    **calc
                })

        return final_results
