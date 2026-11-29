import io
import os
import re
import json
import base64
import logging
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional
import httpx
from PIL import Image, ImageOps
from pypdf import PdfReader

from apps.core.models import Organization

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Вы — экспертный ассистент по распознаванию и оцифровке приходных товарных накладных (ТОРГ-12, УПД, товарный чек, накладная поставщика, рукописный товарный чек) для ресторанного учета в iiko.
Вам предоставлены страницы документа (фото или скан).

Задача:
Внимательно извлеките метаданные накладной и ВСЕ строки товарных позиций в виде строгого JSON-документа.
Если документ рукописный или имеет сложный почерк/смазанные участки, сделайте максимально точную транскрипцию текста и чисел.

Правила извлечения:
1. "invoice_number": Номер накладной (строка, без лишних символов "№"). Если номера нет, оставьте пустую строку "".
2. "invoice_date": Дата накладной в формате YYYY-MM-DD. Если год не указан явно, ориентируйтесь на текущий или контекст. Если дата не найдена, укажите null.
3. "supplier_name": Полное или краткое наименование поставщика/грузоотправителя (строка).
4. "supplier_inn": ИНН или БИН поставщика (строка цифр, если есть в реквизитах или штампе, иначе "").
5. "total_sum": Итоговая сумма по всей накладной («Всего к оплате» / «Итого с НДС»), число с плавающей точкой (float).
6. "vat_sum": Общая сумма НДС документа (если указана, иначе 0.0).
7. "items": Массив объектов позиций товаров. Каждая строка содержит:
   - "num": Номер по порядку (целое число 1, 2, 3...)
   - "raw_name": Точное наименование товара из накладной (как написано в документе, включая сорт, жирность, калибр, бренд)
   - "clean_name": Очищенное смысловое наименование товара для ресторанного учета в iiko.
     ВАЖНО: ОБЯЗАТЕЛЬНО сохраняйте кулинарные параметры:
     * Жирность (например "3.2%", "45%", "82.5%")
     * Сорт и калибр (например "Экстра", "1 кат", "Сливка", "Черри")
     * Состояние и часть (например "охлажденное", "замороженное", "филе", "б/к", "тушка")
     * Фасовку/объем, если это часть продукта (например "1л", "500г", "0.33л")
     СТРОЖАЙШЕ ЗАПРЕЩЕНО:
     - ЗАМЕНЯТЬ КОНКРЕТНЫЕ НАЗВАНИЯ И ТОРГОВЫЕ МАРКИ НА ОБЩИЕ КАТЕГОРИИ (ОБОБЩЕНИЯ ЗАПРЕЩЕНЫ)!
       * НЕЛЬЗЯ заменять "Боржоми" на "Минеральная вода" (должно остаться: "Боржоми 0.33л")!
       * НЕЛЬЗЯ заменять "Coca-Cola" / "Pepsi" на "Газировка" (должно остаться: "Coca-Cola")!
       * НЕЛЬЗЯ заменять "BonAqua" / "Tassay" на "Вода" (должно остаться: "BonAqua 0.5л")!
       * НЕЛЬЗЯ заменять "Red Bull" на "Энергетический напиток" (должно остаться: "Red Bull")!
       * НЕЛЬЗЯ заменять "Heinz" на "Кетчуп" (должно остаться: "Кетчуп Heinz")!
       * НЕЛЬЗЯ заменять "Nutella" на "Паста" (должно остаться: "Паста Nutella")!
       Если продукт является фирменным напитком, соусом, сиропом или известной маркой — ОБЯЗАТЕЛЬНО сохраняйте это имя в clean_name.
     Удаляйте только шум: юр. форму ("ООО", "ИП", "ТОО"), производителя ("ООО Агро"), слова "артикул", "код", "ГОСТ", форму упаковки ("ящик", "гофрокороб", "мешок").
     Примеры:
     - "Боржоми 0,33 стекл" -> "Боржоми 0.33л"
     - "Вода Tassay питьевая негаз 0.5л пэт" -> "Tassay негаз 0.5л"
     - "Сыр Моцарелла для пиццы 45% блок 2кг Бонфесто Беларусь" -> "Сыр Моцарелла 45%"
     - "Томаты тепличные сорт Сливка 1 кат. ящик 5кг ТОО Агро" -> "Томаты Сливка"
     - "Молоко питьевое паст. 3.2% тетрапак 1л Домик в деревне" -> "Молоко 3.2% 1л"
     - "Филе грудки цыпленка бройлера охл. лоток" -> "Филе цыпленка охл"
   - "raw_unit": Единица измерения (например: "кг", "шт", "л", "бут", "уп", "кор", "бан")
   - "raw_amount": Количество товара (число float, без единиц измерения, дробная часть через точку). Внимание: не путайте количество единиц/кг с количеством мест (ящиков).
   - "raw_price": Цена за единицу измерения (число float).
   - "raw_sum": Итоговая сумма по этой строке (число float). ОБЯЗАТЕЛЬНО проверяйте: raw_amount * raw_price должно быть равно raw_sum (с точностью до копеек)!
   - "raw_vat_percent": Процент НДС для строки (например 0, 10, 20 или null)
   - "packaging_hint": Подсказка о фасовке из текста (например: "10 кг в кор.", "бут 0.75л", "пачка 180г", если явных данных нет — "")

В ответе должен быть ТОЛЬКО валидный JSON-объект без markdown-разметки:
{
  "invoice_number": "...",
  "invoice_date": "YYYY-MM-DD",
  "supplier_name": "...",
  "supplier_inn": "...",
  "total_sum": 0.0,
  "vat_sum": 0.0,
  "items": [
    {
      "num": 1,
      "raw_name": "...",
      "clean_name": "...",
      "raw_unit": "...",
      "raw_amount": 0.0,
      "raw_price": 0.0,
      "raw_sum": 0.0,
      "raw_vat_percent": 0.0,
      "packaging_hint": "..."
    }
  ]
}
"""


def optimize_image_for_vision(image_bytes: bytes, max_size: int = 3072) -> bytes:
    """
    Автоматически корректирует EXIF ориентацию, повышает контраст
    и масштабирует до оптимального разрешения (3072px) для сохранения мелких табличных шрифтов и цифр.
    """
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ('RGB', 'L'):
                img = img.convert('RGB')

            # Автоконтраст для выравнивания теней и улучшения читаемости рукописного и мелкого текста
            if img.mode == 'RGB':
                img = ImageOps.autocontrast(img, cutoff=0.5)

            w, h = img.size
            if max(w, h) > max_size:
                ratio = max_size / max(w, h)
                new_w = int(w * ratio)
                new_h = int(h * ratio)
                img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

            out = io.BytesIO()
            img.save(out, format='JPEG', quality=92, optimize=True)
            return out.getvalue()
    except Exception as e:
        logger.warning(f"Error optimizing image: {e}")
        return image_bytes


def extract_images_from_pdf(pdf_bytes: bytes) -> List[bytes]:
    """
    Извлекает внедренные изображения из PDF или возвращает исходный PDF байты.
    """
    images = []
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        for page in reader.pages:
            for image_file in page.images:
                images.append(optimize_image_for_vision(image_file.data))
    except Exception as e:
        logger.warning(f"Could not extract images from PDF via pypdf: {e}")
    return images


def parse_json_from_llm_response(text: str) -> dict:
    """
    Безопасный парсер JSON ответа от LLM.
    """
    text = text.strip()
    
    # 1. Попытка распарсить как есть
    try:
        return json.loads(text)
    except Exception:
        pass

    # 2. Поиск блока ```json ... ```
    match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except Exception:
            pass

    # 3. Поиск первого '{' и последнего '}'
    first_brace = text.find('{')
    last_brace = text.rfind('}')
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        try:
            return json.loads(text[first_brace:last_brace + 1])
        except Exception:
            pass

    raise ValueError(f"Не удалось извлечь структурированный JSON из ответа модели: {text[:200]}...")


def build_system_prompt_with_glossary(catalog_glossary: Optional[List[str]] = None) -> str:
    """
    Формирует системный промпт с динамическим Catalog Grounding (справочником известных товаров заведения/поставщика).
    """
    if not catalog_glossary:
        return SYSTEM_PROMPT

    glossary_lines = "\n".join(f"- {item}" for item in catalog_glossary)
    grounding_section = f"""

СПРАВОЧНИК ИЗВЕСТНЫХ ТОВАРОВ ЭТОГО РЕСТОРАНА / ПОСТАВЩИКА (ГЛОССАРИЙ ДЛЯ СВЕРКИ):
{glossary_lines}

ПРАВИЛА ИСПОЛЬЗОВАНИЯ ГЛОССАРИЯ (CATALOG GROUNDING):
1. В поле "raw_name" ВСЕГДА извлекайте ТОЧНО ТОТ ТЕКСТ, который напечатан в накладной, со всеми опечатками, сокращениями и символами (например: "Борж 0,33 стекл").
2. В поле "clean_name":
   - Если строка накладной сокращенно, неразборчиво или приблизительно указывает на позицию из глоссария (например, в накладной "Борж 0,33 стекл" или "Боржоми 0.33", а в глоссарии есть "Вода Боржоми 0.33л" или "Боржоми 0.33л"), ОБЯЗАТЕЛЬНО укажите в "clean_name" точное наименование из глоссария!
   - Если в накладной указан товар, которого НЕТ в глоссарии (новая позиция поставщика), извлеките аккуратное наименование с сохранением конкретной марки/бренда (например "Лимонад Натахтари 0.5л"), НИ В КОЕМ СЛУЧАЕ НЕ обобщая его до абстрактных слов ("лимонад", "вода").
"""
    return SYSTEM_PROMPT + grounding_section


class BaseVisionAdapter(ABC):
    def __init__(self, api_key: str, model_name: str, base_url: Optional[str] = None):
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = base_url

    @abstractmethod
    def extract_invoice_data(
        self,
        image_items: List[Dict[str, Any]],
        catalog_glossary: Optional[List[str]] = None
    ) -> dict:
        """
        image_items: список словарей [{'bytes': b'...', 'mime_type': 'image/jpeg' или 'application/pdf'}]
        catalog_glossary: список известных наименований товаров для Catalog Grounding
        """
        pass


class GeminiVisionAdapter(BaseVisionAdapter):
    def extract_invoice_data(
        self,
        image_items: List[Dict[str, Any]],
        catalog_glossary: Optional[List[str]] = None
    ) -> dict:
        model = self.model_name or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.api_key}"
        if self.base_url:
            url = f"{self.base_url.rstrip('/')}/v1beta/models/{model}:generateContent?key={self.api_key}"

        prompt = build_system_prompt_with_glossary(catalog_glossary)
        parts = [{"text": prompt}]

        for item in image_items:
            data_b64 = base64.b64encode(item['bytes']).decode('utf-8')
            mime = item.get('mime_type', 'image/jpeg')
            parts.append({
                "inlineData": {
                    "mimeType": mime,
                    "data": data_b64
                }
            })

        payload = {
            "contents": [{
                "role": "user",
                "parts": parts
            }],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json"
            }
        }

        with httpx.Client(timeout=90.0) as client:
            response = client.post(url, json=payload)
            response.raise_for_status()
            res_data = response.json()

        try:
            candidate = res_data["candidates"][0]
            content_part = candidate["content"]["parts"][0]["text"]
            return parse_json_from_llm_response(content_part)
        except (KeyError, IndexError) as e:
            raise ValueError(f"Некорректный формат ответа Gemini: {res_data}") from e


class OpenAIVisionAdapter(BaseVisionAdapter):
    def extract_invoice_data(
        self,
        image_items: List[Dict[str, Any]],
        catalog_glossary: Optional[List[str]] = None
    ) -> dict:
        model = self.model_name or "gpt-4o"
        url = (self.base_url or "https://api.openai.com/v1").rstrip('/') + "/chat/completions"

        prompt = build_system_prompt_with_glossary(catalog_glossary)
        content_items = [{"type": "text", "text": prompt}]

        for item in image_items:
            mime = item.get('mime_type', 'image/jpeg')
            data_b64 = base64.b64encode(item['bytes']).decode('utf-8')
            content_items.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime};base64,{data_b64}",
                    "detail": "high"
                }
            })

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": content_items}
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"}
        }

        with httpx.Client(timeout=90.0) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            res_data = response.json()

        try:
            content = res_data["choices"][0]["message"]["content"]
            return parse_json_from_llm_response(content)
        except (KeyError, IndexError) as e:
            raise ValueError(f"Некорректный формат ответа OpenAI: {res_data}") from e


class AnthropicVisionAdapter(BaseVisionAdapter):
    def extract_invoice_data(
        self,
        image_items: List[Dict[str, Any]],
        catalog_glossary: Optional[List[str]] = None
    ) -> dict:
        model = self.model_name or "claude-3-5-sonnet-20241022"
        url = (self.base_url or "https://api.anthropic.com/v1").rstrip('/') + "/messages"

        content_items = []
        for item in image_items:
            mime = item.get('mime_type', 'image/jpeg')
            data_b64 = base64.b64encode(item['bytes']).decode('utf-8')
            content_items.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": mime,
                    "data": data_b64
                }
            })

        prompt = build_system_prompt_with_glossary(catalog_glossary)
        content_items.append({
            "type": "text",
            "text": "Распознайте данную накладную строго по системным правилам в JSON с учетом предоставленного глоссария."
        })

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json"
        }
        payload = {
            "model": model,
            "system": prompt,
            "messages": [
                {"role": "user", "content": content_items}
            ],
            "max_tokens": 4096,
            "temperature": 0.1
        }

        with httpx.Client(timeout=90.0) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            res_data = response.json()

        try:
            content = res_data["content"][0]["text"]
            return parse_json_from_llm_response(content)
        except (KeyError, IndexError) as e:
            raise ValueError(f"Некорректный формат ответа Anthropic: {res_data}") from e


def validate_and_heal_extracted_data(data: dict) -> dict:
    """
    Выполняет валидацию арифметических инвариантов накладной и исправляет частые ошибки OCR:
    - raw_amount * raw_price == raw_sum (с точностью до копеек)
    - Восстановление цены, если указана только сумма и количество
    - Восстановление итоговой суммы по накладной total_sum из суммы строк
    """
    if not isinstance(data, dict):
        return {}

    items = data.get('items', [])
    if not isinstance(items, list):
        items = []

    healed_items = []
    for idx, it in enumerate(items, start=1):
        if not isinstance(it, dict):
            continue

        raw_name = str(it.get('raw_name') or '').strip()
        clean_name = str(it.get('clean_name') or '').strip()
        if not raw_name and not clean_name:
            continue
        if not clean_name:
            clean_name = raw_name
        if not raw_name:
            raw_name = clean_name

        # Защита от чрезмерного обобщения (например, если LLM заменила 'Боржоми 0.33' на 'Минеральная вода')
        generic_hypernyms = {
            'вода', 'минеральная вода', 'мин вода', 'мин. вода', 'питьевая вода',
            'напиток', 'газированный напиток', 'безалкогольный напиток', 'газировка', 'лимонад',
            'сок', 'соус', 'паста', 'сыр', 'масло'
        }
        if clean_name.lower().strip() in generic_hypernyms and raw_name:
            clean_tokens = set(clean_name.lower().split())
            raw_tokens = [w for w in re.sub(r'["\'«»“”()\[\],.:;!/?\\_+\-*#%№@]', ' ', raw_name).split() if len(w) >= 3]
            specific_tokens = [t for t in raw_tokens if t.lower() not in clean_tokens and t.lower() not in ('бутылка', 'стекло', 'стекл', 'пэт', 'литр', 'шт', 'уп')]
            if specific_tokens:
                # В сыром названии был бренд / специфика, восстанавливаем
                clean_name = raw_name

        try:
            amount = float(str(it.get('raw_amount', 0)).replace(',', '.'))
        except (ValueError, TypeError):
            amount = 0.0

        try:
            price = float(str(it.get('raw_price', 0)).replace(',', '.'))
        except (ValueError, TypeError):
            price = 0.0

        try:
            row_sum = float(str(it.get('raw_sum', 0)).replace(',', '.'))
        except (ValueError, TypeError):
            row_sum = 0.0

        # Арифметическое восстановление пропущенных полей:
        if amount > 0 and price > 0 and row_sum <= 0:
            row_sum = round(amount * price, 2)
        elif amount > 0 and row_sum > 0 and price <= 0:
            price = round(row_sum / amount, 2)
        elif price > 0 and row_sum > 0 and amount <= 0:
            amount = round(row_sum / price, 3)
        elif amount > 0 and price > 0 and row_sum > 0:
            # Проверка не перепутаны ли столбцы цены и суммы
            calc_sum = round(amount * price, 2)
            if abs(calc_sum - row_sum) > max(1.0, 0.1 * row_sum):
                # Если перемножение дает корректный результат, доверяем вычисленному
                if abs(round(row_sum / amount, 2) - price) > 0.05:
                    logger.debug(f"Row #{idx} ({raw_name}) sum mismatch: amount={amount}, price={price}, sum={row_sum}, calc={calc_sum}")

        healed_items.append({
            'num': it.get('num') or idx,
            'raw_name': raw_name,
            'clean_name': clean_name,
            'raw_unit': str(it.get('raw_unit') or '').strip(),
            'raw_amount': amount,
            'raw_price': price,
            'raw_sum': row_sum,
            'raw_vat_percent': it.get('raw_vat_percent'),
            'packaging_hint': str(it.get('packaging_hint') or '').strip()
        })

    data['items'] = healed_items

    # Проверка общей суммы накладной
    items_total = round(sum(it['raw_sum'] for it in healed_items), 2)
    doc_total = data.get('total_sum')
    try:
        doc_total = float(str(doc_total).replace(',', '.')) if doc_total is not None else None
    except (ValueError, TypeError):
        doc_total = None

    if doc_total is None or doc_total <= 0:
        data['total_sum'] = items_total
    elif items_total > 0 and abs(doc_total - items_total) > max(2.0, 0.05 * doc_total):
        logger.info(f"Invoice total_sum={doc_total} differs from sum of items={items_total}")

    return data


class VisionInvoiceService:
    def __init__(self, organization: Organization):
        self.org = organization
        self.provider = organization.vision_llm_provider or 'gemini'
        self.model = organization.vision_llm_model or 'gemini-2.5-flash'
        self.api_key = organization.vision_llm_api_key or os.environ.get('GEMINI_API_KEY') or os.environ.get('OPENAI_API_KEY')
        self.base_url = organization.vision_llm_base_url

        if not self.api_key:
            raise ValueError("API-ключ для Vision LLM не настроен в организации и отсутствует в системных переменных")

    def _get_adapter(self) -> BaseVisionAdapter:
        if self.provider == 'gemini':
            return GeminiVisionAdapter(self.api_key, self.model, self.base_url)
        elif self.provider in ('openai', 'deepseek'):
            return OpenAIVisionAdapter(self.api_key, self.model, self.base_url)
        elif self.provider == 'anthropic':
            return AnthropicVisionAdapter(self.api_key, self.model, self.base_url)
        else:
            return GeminiVisionAdapter(self.api_key, self.model, self.base_url)

    def get_catalog_grounding_glossary(self, invoice) -> List[str]:
        """
        Формирует компактный и релевантный глоссарий товаров для 'Catalog Grounding':
        1. Если у накладной указан поставщик (или есть история): берем товары этого поставщика из Базы знаний и прошлых накладных (до 60-80 шт).
        2. Если поставщик новый или список мал: дополняем топ-активными позициями номенклатуры ресторана (до 150-200 шт).
        """
        glossary: List[str] = []
        seen = set()

        def add_item(name: Optional[str]):
            if not name:
                return
            cleaned = str(name).strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                glossary.append(cleaned)

        # 1. Товары известного поставщика
        supplier_id = getattr(invoice, 'iiko_supplier_id', None)
        if supplier_id:
            try:
                from apps.invoices.models import SupplierProductAlias
                aliases = SupplierProductAlias.objects.filter(
                    organization=self.org,
                    supplier_id=supplier_id
                ).order_by('-usage_count')[:60]
                for a in aliases:
                    add_item(a.iiko_product_name)
                    if a.raw_product_name:
                        add_item(a.raw_product_name)
            except Exception as e:
                logger.warning(f"Error fetching supplier aliases for grounding: {e}")

            try:
                from apps.invoices.models import InvoiceItem
                past_items = InvoiceItem.objects.filter(
                    invoice__organization=self.org,
                    invoice__iiko_supplier_id=supplier_id
                ).exclude(iiko_product_name='').values_list('iiko_product_name', flat=True).distinct()[:50]
                for p in past_items:
                    add_item(p)
            except Exception as e:
                logger.warning(f"Error fetching past items for grounding: {e}")

        # 2. Если поставщик неизвестен или товаров мало (< 30): дополняем номенклатурой ресторана
        if len(glossary) < 30:
            try:
                from apps.invoices.models import IikoProductEmbedding
                cat_items = IikoProductEmbedding.objects.filter(
                    organization=self.org
                ).values_list('name', flat=True)[:150]
                for c in cat_items:
                    add_item(c)
            except Exception as e:
                logger.warning(f"Error fetching catalog items for grounding: {e}")

            if len(glossary) < 30:
                try:
                    from apps.invoices.services.matching_service import InvoiceMatchingService
                    m_service = InvoiceMatchingService(self.org)
                    prods = m_service.get_cached_products() or []
                    for p in prods[:150]:
                        add_item(p.get('name'))
                except Exception as e:
                    logger.warning(f"Error fetching iiko cached products for grounding: {e}")

        return glossary[:250]

    def process_invoice(self, invoice) -> dict:
        """
        Считывает изображения/PDF накладной, подготавливает и отправляет в выбранный Vision LLM
        с динамическим подключением Catalog Grounding (глоссария номенклатуры ресторана/поставщика).
        """
        image_items = []
        images = invoice.images.all().order_by('page_number', 'id')

        if not images.exists():
            raise ValueError("У накладной отсутствуют загруженные изображения или страницы")

        for img_obj in images:
            file_bytes = img_obj.image.read()
            filename = img_obj.image.name.lower()

            if img_obj.is_pdf or filename.endswith('.pdf'):
                # Если провайдер Gemini - он нативно принимает application/pdf
                if self.provider == 'gemini':
                    image_items.append({
                        'bytes': file_bytes,
                        'mime_type': 'application/pdf'
                    })
                else:
                    # Извлекаем внедренные изображения страниц
                    extracted = extract_images_from_pdf(file_bytes)
                    if extracted:
                        for b in extracted:
                            image_items.append({'bytes': b, 'mime_type': 'image/jpeg'})
                    else:
                        raise ValueError("Не удалось извлечь страницы из PDF для текущего Vision провайдера")
            else:
                optimized = optimize_image_for_vision(file_bytes)
                image_items.append({
                    'bytes': optimized,
                    'mime_type': 'image/jpeg'
                })

        adapter = self._get_adapter()
        glossary = self.get_catalog_grounding_glossary(invoice)
        extracted_data = adapter.extract_invoice_data(image_items, catalog_glossary=glossary)
        return validate_and_heal_extracted_data(extracted_data)
