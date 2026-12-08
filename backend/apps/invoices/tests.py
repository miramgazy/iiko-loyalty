from rest_framework.test import APIClient
from decimal import Decimal
import uuid
from unittest.mock import patch
from django.test import TestCase
from django.utils import timezone
from apps.core.models import Organization, Employee
from apps.accounts.models import User, UserOrganization
from apps.invoices.models import Invoice, InvoiceItem, SupplierProductAlias, IikoProductEmbedding
from apps.invoices.services.calculation_service import PackagingCalculationService
from apps.invoices.services.matching_service import InvoiceMatchingService, normalize_product_name
from apps.invoices.services.iiko_invoice_service import IikoIncomingInvoiceService
from apps.invoices.services.embedding_service import EmbeddingService
from apps.invoices.tasks import sync_and_vectorize_organization_task


class PackagingCalculationServiceTest(TestCase):
    def test_calculate_pack_to_base(self):
        # 10 коробок по 2.5 кг = 25 кг, сумма 50000 ₸ -> цена за кг 2000 ₸
        res = PackagingCalculationService.calculate_item_values(
            raw_amount=Decimal("10"),
            raw_price=Decimal("5000"),
            raw_sum=Decimal("50000"),
            packaging_coefficient=Decimal("2.5")
        )
        self.assertEqual(res["iiko_amount"], Decimal("25.000"))
        self.assertEqual(res["iiko_price"], Decimal("2000.00"))
        self.assertEqual(res["sum_diff"], Decimal("0.00"))

    def test_calculate_with_penny_rounding_diff(self):
        # 3 упаковки по 1.33 кг = 3.99 кг, сумма 1000 ₸
        res = PackagingCalculationService.calculate_item_values(
            raw_amount=Decimal("3"),
            raw_price=Decimal("333.33"),
            raw_sum=Decimal("1000.00"),
            packaging_coefficient=Decimal("1.33")
        )
        self.assertEqual(res["iiko_amount"], Decimal("3.990"))
        # 1000 / 3.99 = 250.6265 -> 250.63
        self.assertEqual(res["iiko_sum"], Decimal("1000.00"))
        self.assertIsNotNone(res["sum_diff"])

    def test_calculate_target_iiko_amount_fish_conversion(self):
        # 15 кг сазана оприходуется как 6 штук, сумма 30 000 ₸
        # K = 6 / 15 = 0.400, цена 30000 / 6 = 5000 ₸, итоговая сумма 30000 ₸
        res = PackagingCalculationService.calculate_item_values(
            raw_amount=Decimal("15"),
            raw_price=Decimal("2000"),
            raw_sum=Decimal("30000"),
            target_iiko_amount=Decimal("6")
        )
        self.assertEqual(res["iiko_amount"], Decimal("6.000"))
        self.assertEqual(res["packaging_coefficient"], Decimal("0.400"))
        self.assertEqual(res["iiko_price"], Decimal("5000.00"))
        self.assertEqual(res["iiko_sum"], Decimal("30000.00"))
        self.assertEqual(res["sum_diff"], Decimal("0.00"))


class MatchingServiceTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Test Org", slug="test-org")
        self.supp_id = uuid.uuid4()
        self.alias = SupplierProductAlias.objects.create(
            organization=self.org,
            supplier_id=self.supp_id,
            supplier_name="ТОО Фуд Мастер",
            raw_product_name="Сыр Моцарелла 45%",
            normalized_raw_name="сыр моцарелла 45",
            iiko_product_id=uuid.uuid4(),
            iiko_product_name="Сыр Моцарелла пицца 45% (блок)",
            default_packaging_coefficient=Decimal("5.0"),
            usage_count=5
        )

    def test_normalize_product_name(self):
        raw = '  Сыр "Моцарелла" 45% (упак.)  '
        norm = normalize_product_name(raw)
        self.assertIn("сыр", norm)
        self.assertIn("моцарелла", norm)
        self.assertNotIn('"', norm)

    def test_match_by_alias(self):
        service = InvoiceMatchingService(self.org)
        match = service.match_item(
            raw_name="Сыр Моцарелла 45%",
            supplier_id=str(self.supp_id),
            raw_amount=2.0,
            raw_price=5000.0,
            raw_sum=10000.0
        )
        self.assertEqual(match["match_status"], InvoiceItem.MATCH_STATUS_GREEN)
        self.assertEqual(match["match_source"], "knowledge_base")
        self.assertEqual(match["product_name"], "Сыр Моцарелла пицца 45% (блок)")
        self.assertEqual(match["packaging_coefficient"], 5.0)

    @patch.object(InvoiceMatchingService, 'get_cached_products')
    def test_fuzzy_match_catalog(self, mock_get_products):
        mock_get_products.return_value = [
            {"id": str(uuid.uuid4()), "name": "Филе куриное охлажденное 1кг", "code": "001", "unit": "кг", "containers": []},
            {"id": str(uuid.uuid4()), "name": "Говядина вырезка 1кг", "code": "002", "unit": "кг", "containers": []},
        ]
        service = InvoiceMatchingService(self.org)
        match = service.match_item(
            raw_name="Филе куриное охл.",
            raw_amount=5.0,
            raw_price=1200.0,
            raw_sum=6000.0
        )
        self.assertIn(match["match_status"], [InvoiceItem.MATCH_STATUS_GREEN, InvoiceItem.MATCH_STATUS_YELLOW])
        self.assertEqual(match["product_name"], "Филе куриное охлажденное 1кг")

    def test_filtering_dishes_with_assemble_and_keeping_direct(self):
        service = InvoiceMatchingService(self.org)
        pid_goods = str(uuid.uuid4())
        pid_dish_assemble = str(uuid.uuid4())
        pid_dish_direct = str(uuid.uuid4())
        pid_service = str(uuid.uuid4())
        pid_modifier = str(uuid.uuid4())

        strategies = {
            pid_dish_assemble.lower(): "ASSEMBLE",
            pid_dish_direct.lower(): "DIRECT",
        }

        raw_items = [
            {"id": pid_goods, "name": "Мука пшеничная в/с", "type": "GOODS", "mainUnit": "кг"},
            {"id": pid_dish_assemble, "name": "Пицца Маргарита", "type": "DISH", "mainUnit": "порц"},
            {"id": pid_dish_direct, "name": "Багет сырно-чесночный", "type": "DISH", "mainUnit": "шт"},
            {"id": pid_service, "name": "Аренда зала", "type": "SERVICE", "mainUnit": "час"},
            {"id": pid_modifier, "name": "Экстра сыр", "type": "MODIFIER", "mainUnit": "порц"},
        ]

        with patch.object(service, '_fetch_assembly_charts_strategies', return_value=strategies):
            with patch('httpx.Client.get') as mock_get:
                class MockResponse:
                    status_code = 200
                    def json(self):
                        return raw_items
                mock_get.return_value = MockResponse()
                self.org.iiko_server_url = "https://iiko.example.com"
                with patch('apps.loyalty.services.IikoServerAuthService.get_access_token', return_value="fake_token"):
                    filtered = service._fetch_products_from_iiko()

        filtered_ids = [p['id'] for p in filtered]
        self.assertIn(pid_goods, filtered_ids)
        self.assertIn(pid_dish_direct, filtered_ids)
        self.assertNotIn(pid_dish_assemble, filtered_ids)
        self.assertNotIn(pid_service, filtered_ids)
        self.assertNotIn(pid_modifier, filtered_ids)


class VectorizationTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(
            name="Vector Org",
            slug="vector-org",
            vision_llm_provider="gemini",
            vision_llm_api_key="test-key",
            is_invoices_enabled=True
        )

    def test_vector_matching_with_pgvector_model(self):
        prod_id = uuid.uuid4()
        # Создаем тестовый вектор единичной длины
        vec = [0.0] * 768
        vec[0] = 1.0  # единичный вектор по первой оси

        IikoProductEmbedding.objects.create(
            organization=self.org,
            iiko_product_id=prod_id,
            name="Молоко пастеризованное 3.2% 1л",
            code="MOL01",
            unit="л",
            product_type="GOODS",
            embedding=vec
        )

        service = InvoiceMatchingService(self.org)
        # При совпадении вектора запроса (тоже vec)
        with patch.object(InvoiceMatchingService, 'get_cached_products', return_value=[]):
            with patch.object(EmbeddingService, 'is_configured', return_value=True):
                with patch.object(EmbeddingService, 'get_embedding', return_value=vec):
                    match = service.match_item(
                        raw_name="мол. паст 3.2%",
                        clean_name="молоко пастеризованное",
                        raw_amount=10.0,
                        raw_price=450.0,
                        raw_sum=4500.0
                    )

        self.assertIn(match["match_status"], [InvoiceItem.MATCH_STATUS_GREEN, InvoiceItem.MATCH_STATUS_YELLOW])
        self.assertEqual(match["product_id"], str(prod_id))
        self.assertEqual(match["product_name"], "Молоко пастеризованное 3.2% 1л")
        self.assertIn("vector", match["match_source"])

    def test_sync_and_vectorize_task(self):
        mock_prods = [
            {"id": str(uuid.uuid4()), "name": "Сахар белый 1кг", "code": "SAH01", "unit": "кг", "type": "GOODS"},
            {"id": str(uuid.uuid4()), "name": "Соль поваренная 1кг", "code": "SOL01", "unit": "кг", "type": "GOODS"},
        ]

        dummy_vec = [0.01] * 768
        with patch.object(InvoiceMatchingService, '_fetch_products_from_iiko', return_value=mock_prods):
            with patch.object(EmbeddingService, 'is_configured', return_value=True):
                with patch.object(EmbeddingService, 'get_embeddings_batch', return_value=[dummy_vec, dummy_vec]):
                    sync_and_vectorize_organization_task(self.org.id)

        embeddings = IikoProductEmbedding.objects.filter(organization=self.org)
        self.assertEqual(embeddings.count(), 2)
        first = embeddings.first()
        self.assertIsNotNone(first.embedding)
        self.assertEqual(len(first.embedding), 768)

    def test_gemini_embedding_001_payload_and_l2_normalization(self):
        import math
        from apps.invoices.services.embedding_service import (
            GEMINI_EMBEDDING_MODEL, EMBEDDING_DIMENSIONS
        )

        self.assertEqual(GEMINI_EMBEDDING_MODEL, "gemini-embedding-001")
        emb_service = EmbeddingService(self.org)
        self.assertEqual(emb_service.model_name, "gemini-embedding-001")

        captured = {}

        class MockResp:
            status_code = 200
            text = ""
            def raise_for_status(self):
                pass
            def json(self):
                return {"embeddings": [{"values": [3.0, 4.0] + [0.0] * (EMBEDDING_DIMENSIONS - 2)}]}

        class MockClient:
            def __init__(self, *a, **kw):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *a):
                pass
            def post(self, url, json=None, headers=None):
                captured["url"] = url
                captured["json"] = json
                return MockResp()

        with patch('apps.invoices.services.embedding_service.httpx.Client', MockClient):
            vecs = emb_service.get_embeddings_batch(["Боржоми 0.33"])

        self.assertIn("models/gemini-embedding-001:batchEmbedContents", captured["url"])
        req_item = captured["json"]["requests"][0]
        self.assertEqual(req_item["model"], "models/gemini-embedding-001")
        self.assertEqual(req_item["outputDimensionality"], 768)

        # Проверяем L2-нормализацию ([3, 4, 0...] -> [0.6, 0.8, 0...], норма = 1.0)
        self.assertEqual(len(vecs), 1)
        self.assertEqual(len(vecs[0]), 768)
        self.assertAlmostEqual(vecs[0][0], 0.6, places=5)
        self.assertAlmostEqual(vecs[0][1], 0.8, places=5)
        norm = math.sqrt(sum(v * v for v in vecs[0]))
        self.assertAlmostEqual(norm, 1.0, places=5)

    def test_match_items_batch_skips_known_and_batches_rerank(self):
        supp_id = uuid.uuid4()
        kb_prod_id = uuid.uuid4()
        exact_prod_id = uuid.uuid4()
        amb_prod_1 = uuid.uuid4()
        amb_prod_2 = uuid.uuid4()

        SupplierProductAlias.objects.create(
            organization=self.org,
            supplier_id=supp_id,
            supplier_name="Поставщик 1",
            raw_product_name="Сахар мешок",
            normalized_raw_name="сахар мешок",
            iiko_product_id=kb_prod_id,
            iiko_product_name="Сахар песок 1кг",
            default_packaging_coefficient=Decimal("5.0"),
        )

        mock_catalog = [
            {"id": str(kb_prod_id), "name": "Сахар песок 1кг", "code": "001", "unit": "кг", "containers": []},
            {"id": str(exact_prod_id), "name": "Вода Боржоми 0.33л", "code": "002", "unit": "шт", "containers": []},
            {"id": str(amb_prod_1), "name": "Пиво Прага светлое кега", "code": "003", "unit": "л", "containers": []},
            {"id": str(amb_prod_2), "name": "Пиво Прага темное кега", "code": "004", "unit": "л", "containers": []},
        ]

        items_data = [
            {"raw_name": "Сахар мешок", "clean_name": "Сахар", "raw_amount": 2, "raw_price": 1000, "raw_sum": 2000},
            {"raw_name": "Боржоми 0.33л", "clean_name": "Боржоми 0.33л", "raw_amount": 10, "raw_price": 500, "raw_sum": 5000},
            {"raw_name": "Пиво Пражское разливное", "clean_name": "Пражское пиво", "raw_amount": 1, "raw_price": 15000, "raw_sum": 15000},
        ]

        service = InvoiceMatchingService(self.org)
        with patch.object(InvoiceMatchingService, 'get_cached_products', return_value=mock_catalog), \
             patch.object(InvoiceMatchingService, 'prefetch_query_embeddings', return_value={}) as mock_prefetch, \
             patch.object(
                 InvoiceMatchingService,
                 '_rerank_batch_with_llm',
                 return_value={2: {"item_idx": 2, "selected_index": 1, "confidence": 0.93, "reason": "совпадает"}},
             ) as mock_rerank:
            results = service.match_items_batch(items_data, supplier_id=str(supp_id))

        self.assertEqual(len(results), 3)
        # 1. База знаний
        self.assertEqual(results[0]["match_source"], "knowledge_base")
        self.assertEqual(results[0]["product_id"], str(kb_prod_id))
        # 2. Точное лексическое совпадение
        self.assertEqual(results[1]["match_status"], InvoiceItem.MATCH_STATUS_GREEN)
        self.assertEqual(results[1]["product_id"], str(exact_prod_id))
        # 3. Спорная строка разрешена батч-реранкером за 1 вызов
        self.assertEqual(results[2]["match_source"], "llm_rerank")
        self.assertEqual(results[2]["match_status"], InvoiceItem.MATCH_STATUS_GREEN)

        # В эмбеддинги НЕ должны передаваться позиции из Базы знаний и точные совпадения
        mock_prefetch.assert_called_once()
        embedded_texts = mock_prefetch.call_args[0][0]
        self.assertNotIn("Сахар мешок", embedded_texts)
        self.assertNotIn("Боржоми 0.33л", embedded_texts)
        self.assertIn("Пражское пиво", embedded_texts)

        # Реранкер вызван ровно 1 раз для всей накладной
        mock_rerank.assert_called_once()

    def test_parse_iiko_stores_with_departments(self):
        from apps.invoices.views import parse_iiko_stores_with_departments

        departments_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <corporateItemDtoes>
            <corporateItemDto>
                <id>corp-1</id>
                <name>Моя Сеть</name>
                <type>CORPORATION</type>
            </corporateItemDto>
            <corporateItemDto>
                <id>dept-1</id>
                <parentId>corp-1</parentId>
                <name>Суло Центр</name>
                <type>DEPARTMENT</type>
            </corporateItemDto>
            <corporateItemDto>
                <id>dept-2</id>
                <parentId>corp-1</parentId>
                <name>Суло Мега</name>
                <type>DEPARTMENT</type>
            </corporateItemDto>
        </corporateItemDtoes>"""

        stores_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <corporateItemDtoes>
            <corporateItemDto>
                <id>store-1</id>
                <parentId>dept-1</parentId>
                <name>Кухня</name>
                <type>STORE</type>
            </corporateItemDto>
            <corporateItemDto>
                <id>store-2</id>
                <parentId>dept-2</parentId>
                <name>Бар</name>
                <type>STORE</type>
            </corporateItemDto>
            <corporateItemDto>
                <id>store-3</id>
                <parentId>dept-1</parentId>
                <name>Суло Центр - Хозтовары</name>
                <type>STORE</type>
            </corporateItemDto>
            <corporateItemDto>
                <id>store-4</id>
                <name>Общий склад</name>
                <type>CENTRALSTORE</type>
            </corporateItemDto>
        </corporateItemDtoes>"""

        parsed = parse_iiko_stores_with_departments(stores_xml, departments_xml)
        by_id = {s["id"]: s for s in parsed}

        self.assertEqual(by_id["store-1"]["name"], "Суло Центр - Кухня")
        self.assertEqual(by_id["store-2"]["name"], "Суло Мега - Бар")
        # Не должно дублировать префикс, если название уже начинается с Торгового предприятия
        self.assertEqual(by_id["store-3"]["name"], "Суло Центр - Хозтовары")
        # Центральный склад без parentId остается с исходным именем
        self.assertEqual(by_id["store-4"]["name"], "Общий склад")



class IikoIncomingInvoiceServiceTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(
            name="Test Resto",
            slug="test-resto",
            iiko_server_url="https://iiko.example.com",
            is_invoices_enabled=True
        )
        self.invoice = Invoice.objects.create(
            organization=self.org,
            invoice_number="АВ-1029",
            invoice_date=timezone.now().date(),
            iiko_store_id=uuid.uuid4(),
            iiko_supplier_id=uuid.uuid4(),
            total_sum=Decimal("15000.00")
        )
        self.item = InvoiceItem.objects.create(
            invoice=self.invoice,
            num=1,
            raw_name="Томаты свежие",
            raw_amount=Decimal("10.000"),
            raw_price=Decimal("1500.00"),
            raw_sum=Decimal("15000.00"),
            iiko_product_id=uuid.uuid4(),
            iiko_product_name="Помидоры тепличные",
            iiko_amount=Decimal("10.000"),
            iiko_price=Decimal("1500.00"),
            iiko_sum=Decimal("15000.00")
        )

    def test_xml_generation_status_new(self):
        service = IikoIncomingInvoiceService(self.org)
        xml_str = service.build_invoice_xml(self.invoice)
        
        # Verify XML structure
        self.assertIn("<document>", xml_str)
        self.assertIn("<status>NEW</status>", xml_str)  # Must be NEW (черновик)
        self.assertIn(f"<incomingDocumentNumber>{self.invoice.invoice_number}</incomingDocumentNumber>", xml_str)
        self.assertIn("<items>", xml_str)
        self.assertIn("<amount>10.000</amount>", xml_str)
        self.assertIn("<price>1500.00</price>", xml_str)
        self.assertIn("<defaultStore>", xml_str)

    def test_xml_generation_different_stores(self):
        store_item = uuid.uuid4()
        self.invoice.has_different_stores = True
        self.invoice.save()
        self.item.iiko_store_id = store_item
        self.item.save()

        service = IikoIncomingInvoiceService(self.org)
        xml_str = service.build_invoice_xml(self.invoice)

        # When has_different_stores is True, defaultStore should NOT be present in header
        self.assertNotIn("<defaultStore>", xml_str)
        # Store should be present inside item
        self.assertIn(f"<store>{str(store_item).upper()}</store>", xml_str)

    def test_update_item_skip_knowledge_base(self):
        client = APIClient()
        user = User.objects.create_user(username="testacc", email="testacc@test.com", password="password")
        UserOrganization.objects.create(user=user, organization=self.org, role=UserOrganization.ROLE_ACCOUNTANT)
        client.force_authenticate(user=user)

        new_prod_id = uuid.uuid4()
        url = f"/api/invoices/documents/{self.invoice.id}/items/{self.item.id}/?organization_id={self.org.id}"
        resp = client.patch(url, {
            "raw_name": "Исправленное название товара",
            "iiko_product_id": str(new_prod_id),
            "iiko_product_name": "Товар в iiko",
            "skip_knowledge_base": True,
            "is_imprecise_recognition": True
        }, format='json')

        self.assertEqual(resp.status_code, 200)
        self.item.refresh_from_db()
        self.assertEqual(self.item.raw_name, "Исправленное название товара")
        self.assertTrue(self.item.skip_knowledge_base)
        self.assertTrue(self.item.is_imprecise_recognition)

        # Check knowledge base was NOT created
        alias_exists = SupplierProductAlias.objects.filter(
            organization=self.org,
            raw_product_name="Исправленное название товара"
        ).exists()
        self.assertFalse(alias_exists)


from rest_framework.test import APITestCase


class InvoiceApiTest(APITestCase):
    def setUp(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.org = Organization.objects.create(
            name="Test Org Invoices",
            slug="test-org-inv",
            is_invoices_enabled=True,
            default_store_id=uuid.uuid4(),
            default_store_name="Основной склад"
        )
        self.user = User.objects.create_user(username="accountant", email="acc@test.com", password="password123")
        UserOrganization.objects.create(
            user=self.user,
            organization=self.org,
            role=UserOrganization.ROLE_ACCOUNTANT
        )
        self.employee = Employee.objects.create(
            organization=self.org,
            first_name="Иван",
            last_name="Шеф",
            telegram_id=999888,
            role="chef",
            can_upload_invoices=True
        )

    @patch('apps.invoices.views.process_invoice_ocr_task.delay')
    def test_upload_invoice_from_web_admin(self, mock_ocr_task):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_authenticate(user=self.user)
        
        file1 = SimpleUploadedFile("page1.jpg", b"fake image content 1", content_type="image/jpeg")
        file2 = SimpleUploadedFile("page2.jpg", b"fake image content 2", content_type="image/jpeg")
        
        response = self.client.post(
            "/api/invoices/upload/",
            {
                "organization_id": str(self.org.id),
                "source": "web_admin",
                "files": [file1, file2]
            },
            format="multipart"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["source"], "web_admin")
        self.assertEqual(len(response.data["images"]), 2)
        self.assertEqual(response.data["author"]["type"], "user")
        mock_ocr_task.assert_called_once()

    @patch('apps.invoices.views.process_invoice_ocr_task.delay')
    def test_upload_invoice_handles_null_strings(self, mock_ocr_task):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_authenticate(user=self.user)

        file1 = SimpleUploadedFile("invoice.pdf", b"%PDF-1.4 fake", content_type="application/pdf")
        response = self.client.post(
            "/api/invoices/upload/",
            {
                "organization_id": "null",
                "iiko_store_id": "null",
                "iiko_store_name": "undefined",
                "source": "web_admin",
                "files": [file1]
            },
            format="multipart"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(str(response.data["iiko_store_id"]), str(self.org.default_store_id))
        self.assertEqual(response.data["iiko_store_name"], "Основной склад")
        self.assertTrue(response.data["images"][0]["is_pdf"])
        mock_ocr_task.assert_called_once()

    def test_upload_invoice_disabled_module(self):
        self.org.is_invoices_enabled = False
        self.org.save()
        self.client.force_authenticate(user=self.user)
        
        response = self.client.post(
            "/api/invoices/upload/",
            {"organization_id": str(self.org.id), "source": "web_admin"},
            format="multipart"
        )
        self.assertEqual(response.status_code, 403)

    def test_delete_invoice(self):
        invoice = Invoice.objects.create(
            organization=self.org,
            internal_number="INV-DEL-001",
            status=Invoice.STATUS_PENDING
        )
        self.client.force_authenticate(user=self.user)
        response = self.client.delete(f"/api/invoices/documents/{invoice.id}/?organization_id={self.org.id}")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Invoice.objects.filter(id=invoice.id).exists())

    def test_filter_invoices_by_supplier_and_number_and_date(self):
        import datetime
        inv1 = Invoice.objects.create(
            organization=self.org,
            internal_number="INV-FILTER-001",
            invoice_number="НАКЛ-101",
            invoice_date=datetime.date(2026, 11, 1),
            raw_supplier_name="ТОО Мясной Двор",
            total_sum=Decimal("25000.00")
        )
        inv2 = Invoice.objects.create(
            organization=self.org,
            internal_number="INV-FILTER-002",
            invoice_number="НАКЛ-202",
            invoice_date=datetime.date(2026, 11, 10),
            raw_supplier_name="ИП Молоко",
            total_sum=Decimal("15000.00")
        )

        self.client.force_authenticate(user=self.user)

        # 1. Фильтр по поставщику
        res = self.client.get(f"/api/invoices/documents/?organization_id={self.org.id}&supplier=Мясной")
        self.assertEqual(res.status_code, 200)
        results = res.data if isinstance(res.data, list) else res.data.get('results', [])
        ids = [i['id'] for i in results]
        self.assertIn(inv1.id, ids)
        self.assertNotIn(inv2.id, ids)

        # 2. Фильтр по номеру
        res = self.client.get(f"/api/invoices/documents/?organization_id={self.org.id}&number=202")
        self.assertEqual(res.status_code, 200)
        results = res.data if isinstance(res.data, list) else res.data.get('results', [])
        ids = [i['id'] for i in results]
        self.assertIn(inv2.id, ids)
        self.assertNotIn(inv1.id, ids)

        # 3. Фильтр по дате
        res = self.client.get(f"/api/invoices/documents/?organization_id={self.org.id}&date_from=2026-11-05&date_to=2026-11-15")
        self.assertEqual(res.status_code, 200)
        results = res.data if isinstance(res.data, list) else res.data.get('results', [])
        ids = [i['id'] for i in results]
        self.assertIn(inv2.id, ids)
        self.assertNotIn(inv1.id, ids)

    def test_suppliers_list_includes_invoice_suppliers(self):
        Invoice.objects.create(
            organization=self.org,
            internal_number="INV-SUP-001",
            raw_supplier_name="ТОО Экзотик Фрут"
        )
        self.client.force_authenticate(user=self.user)
        # По умолчанию без include_raw не должно содержать неподтвержденных поставщиков
        res_default = self.client.get(f"/api/invoices/suppliers/?organization_id={self.org.id}")
        self.assertEqual(res_default.status_code, 200)
        names_default = [s['name'] for s in res_default.data]
        self.assertNotIn("ТОО Экзотик Фрут", names_default)

        # С флагом include_raw=true включает для фильтрации
        res = self.client.get(f"/api/invoices/suppliers/?organization_id={self.org.id}&include_raw=true")
        self.assertEqual(res.status_code, 200)
        names = [s['name'] for s in res.data]
        self.assertIn("ТОО Экзотик Фрут", names)

    def test_update_item_with_unit_and_target_amount(self):
        invoice = Invoice.objects.create(
            organization=self.org,
            internal_number="INV-UNIT-001",
            status=Invoice.STATUS_RECOGNIZED,
            iiko_supplier_id=uuid.uuid4(),
            iiko_supplier_name="ТОО Рыбный Мир"
        )
        item = InvoiceItem.objects.create(
            invoice=invoice,
            num=1,
            raw_name="Сазан свежий",
            clean_name="Сазан свежий",
            raw_unit="кг",
            raw_amount=Decimal("15.000"),
            raw_price=Decimal("2000.00"),
            raw_sum=Decimal("30000.00"),
            iiko_amount=Decimal("15.000"),
            iiko_price=Decimal("2000.00"),
            iiko_sum=Decimal("30000.00")
        )

        self.client.force_authenticate(user=self.user)
        prod_id = str(uuid.uuid4())
        resp = self.client.patch(
            f"/api/invoices/documents/{invoice.id}/items/{item.id}/",
            {
                "organization_id": str(self.org.id),
                "iiko_product_id": prod_id,
                "iiko_product_name": "Сазан штучный",
                "iiko_product_unit": "шт",
                "target_iiko_amount": "6"
            },
            format="json"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["iiko_amount"], "6.000")
        self.assertEqual(resp.data["packaging_coefficient"], "0.400")
        self.assertEqual(resp.data["iiko_price"], "5000.00")
        self.assertEqual(resp.data["iiko_sum"], "30000.00")
        self.assertEqual(resp.data["iiko_product_unit"], "шт")

        # Проверяем, что в базу знаний сохранился коэффициент 0.400
        alias = SupplierProductAlias.objects.filter(
            organization=self.org,
            supplier_id=invoice.iiko_supplier_id
        ).first()
        self.assertIsNotNone(alias)
        self.assertEqual(alias.default_packaging_coefficient, Decimal("0.400"))

    def test_unit_uuid_resolution(self):
        from apps.invoices.services.matching_service import resolve_measure_unit_name
        self.assertEqual(resolve_measure_unit_name("cd19b5ea-1b32-a6e5-1df7-5d2784a0549a"), "шт")
        self.assertEqual(resolve_measure_unit_name("7ba81c3a-8de5-8f9d-fb9f-e39efcbc57cc"), "кг")
        self.assertEqual(resolve_measure_unit_name("69859c74-db72-b006-cba5-326cf6f4fc6e"), "л")
        self.assertEqual(resolve_measure_unit_name("кг"), "кг")

        # Serializer should resolve UUID automatically
        invoice = Invoice.objects.create(organization=self.org, internal_number="INV-UUID-001")
        item = InvoiceItem.objects.create(
            invoice=invoice,
            num=1,
            raw_name="Толкушка",
            iiko_product_unit="cd19b5ea-1b32-a6e5-1df7-5d2784a0549a"
        )
        from apps.invoices.serializers import InvoiceItemSerializer
        ser = InvoiceItemSerializer(item)
        self.assertEqual(ser.data["iiko_product_unit"], "шт")


class AdvancedInvoiceMatchingAndOCRTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Smart Food Org", slug="smart-food-org")
        self.client = APIClient()
        self.user = User.objects.create_user(username="chef@test.com", email="chef@test.com", password="password123")
        UserOrganization.objects.create(user=self.user, organization=self.org, role='admin')
        self.client.force_authenticate(user=self.user)

    def test_extract_food_attributes(self):
        from apps.invoices.services.matching_service import extract_food_attributes

        attrs_milk = extract_food_attributes("Молоко пастеризованное 3.2% 1л Домик в деревне")
        self.assertEqual(attrs_milk.get("fat_percent"), 3.2)
        self.assertEqual(attrs_milk.get("volume_ml"), 1000.0)

        attrs_cream = extract_food_attributes("Сливки кулинарные 33% 500мл")
        self.assertEqual(attrs_cream.get("fat_percent"), 33.0)
        self.assertEqual(attrs_cream.get("volume_ml"), 500.0)

        attrs_chicken = extract_food_attributes("Филе грудки цыпленка охл лоток 2кг")
        self.assertEqual(attrs_chicken.get("meat_part"), "филе")
        self.assertEqual(attrs_chicken.get("state"), "chilled")
        self.assertEqual(attrs_chicken.get("weight_g"), 2000.0)

        attrs_frozen = extract_food_attributes("Бедро индейки с/м монолит")
        self.assertEqual(attrs_frozen.get("meat_part"), "бедро")
        self.assertEqual(attrs_frozen.get("state"), "frozen")

    def test_attribute_guard_compatibility(self):
        from apps.invoices.services.matching_service import (
            extract_food_attributes, check_attribute_compatibility
        )

        q_attrs = extract_food_attributes("Молоко 3.2%")
        cand_32 = extract_food_attributes("Молоко питьевое 3.2% 1л")
        cand_25 = extract_food_attributes("Молоко пастеризованное 2.5% 1л")

        # Совпадение жирности дает бонус
        mult_match = check_attribute_compatibility(q_attrs, cand_32)
        self.assertGreater(mult_match, 1.0)

        # Конфликт жирности дает сильный штраф
        mult_conflict = check_attribute_compatibility(q_attrs, cand_25)
        self.assertLessEqual(mult_conflict, 0.3)

        # Конфликт состояния (охл vs зам)
        q_chilled = extract_food_attributes("Филе куриное охл")
        c_frozen = extract_food_attributes("Филе куриное зам")
        mult_state = check_attribute_compatibility(q_chilled, c_frozen)
        self.assertLessEqual(mult_state, 0.4)

        # Конфликт части разделки (филе vs бедро)
        c_thigh = extract_food_attributes("Бедро куриное охл")
        mult_part = check_attribute_compatibility(q_chilled, c_thigh)
        self.assertLessEqual(mult_part, 0.3)

    def test_rrf_hybrid_fusion(self):
        from apps.invoices.services.matching_service import compute_rrf_hybrid_scores

        lexical = [
            {"id": "id-1", "name": "Сыр Моцарелла 45%", "score": 0.95, "unit": "кг", "containers": []},
            {"id": "id-2", "name": "Сыр Гауда 45%", "score": 0.60, "unit": "кг", "containers": []},
        ]
        vector = [
            {"id": "id-1", "name": "Сыр Моцарелла 45%", "score": 0.92, "unit": "кг", "containers": []},
            {"id": "id-3", "name": "Сыр Российский", "score": 0.70, "unit": "кг", "containers": []},
        ]

        query_attrs = {"fat_percent": 45.0}
        combined = compute_rrf_hybrid_scores(lexical, vector, query_attrs)

        # id-1 есть в обоих источниках -> должен быть на 1-м месте с высокой уверенностью
        self.assertEqual(combined[0]["id"], "id-1")
        self.assertEqual(combined[0]["source"], "hybrid_rrf")
        self.assertGreaterEqual(combined[0]["score"], 0.85)

    def test_validate_and_heal_extracted_data(self):
        from apps.invoices.services.vision_service import validate_and_heal_extracted_data

        raw_llm_data = {
            "invoice_number": "123",
            "total_sum": 0.0,
            "items": [
                {
                    "num": 1,
                    "raw_name": "Томаты свежие",
                    "clean_name": "",
                    "raw_amount": 5.0,
                    "raw_price": 600.0,
                    "raw_sum": 0.0  # Пропущенная сумма
                },
                {
                    "num": 2,
                    "raw_name": "Огурцы тепличные",
                    "clean_name": "Огурцы",
                    "raw_amount": 10.0,
                    "raw_price": 0.0,  # Пропущенная цена
                    "raw_sum": 4500.0
                }
            ]
        }

        healed = validate_and_heal_extracted_data(raw_llm_data)

        # Строка 1: сумма должна быть вычислена как 5 * 600 = 3000.0
        self.assertEqual(healed["items"][0]["raw_sum"], 3000.0)
        self.assertEqual(healed["items"][0]["clean_name"], "Томаты свежие")

        # Строка 2: цена должна быть вычислена как 4500 / 10 = 450.0
        self.assertEqual(healed["items"][1]["raw_price"], 450.0)

        # Итоговая сумма документа должна быть 3000 + 4500 = 7500.0
        self.assertEqual(healed["total_sum"], 7500.0)

    @patch.object(InvoiceMatchingService, '_rerank_with_llm')
    @patch.object(InvoiceMatchingService, 'get_cached_products')
    def test_llm_reranker_promotes_candidate(self, mock_get_products, mock_rerank):
        cand1_id = str(uuid.uuid4())
        cand2_id = str(uuid.uuid4())
        # Два близких кандидата в желтой зоне (оба имеют схожесть ~0.65)
        mock_get_products.return_value = [
            {"id": cand1_id, "name": "Томаты кубанские сорт 1", "code": "01", "unit": "кг", "containers": []},
            {"id": cand2_id, "name": "Томаты астраханские грунтовые", "code": "02", "unit": "кг", "containers": []},
        ]
        # LLM выбирает кандидата 2 ("Томаты астраханские грунтовые")
        mock_rerank.return_value = {
            "selected_index": 2,
            "confidence": 0.96,
            "reason": "Точное совпадение по происхождению"
        }

        service = InvoiceMatchingService(self.org)
        res = service.match_item(
            raw_name="Томаты полевые астрахань ящик 5кг",
            clean_name="Томаты полевые",
            raw_amount=5.0,
            raw_price=800.0,
            raw_sum=4000.0
        )

        self.assertEqual(res["match_status"], InvoiceItem.MATCH_STATUS_GREEN)
        self.assertEqual(res["product_id"], cand2_id)
        self.assertEqual(res["match_source"], "llm_rerank")
        self.assertGreaterEqual(res["confidence"], 0.88)

    def test_vectorize_catalog_api_status(self):
        # Создаем тестовую эмбеддинг запись
        IikoProductEmbedding.objects.create(
            organization=self.org,
            iiko_product_id=uuid.uuid4(),
            name="Томаты Черри",
            embedding=[0.1] * 768
        )
        IikoProductEmbedding.objects.create(
            organization=self.org,
            iiko_product_id=uuid.uuid4(),
            name="Огурцы",
            embedding=None
        )

        resp = self.client.get(
            "/api/invoices/vectorize-catalog/",
            {"organization_id": self.org.id}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["total_products"], 2)
        self.assertEqual(resp.data["vectorized_products"], 1)
        self.assertFalse(resp.data["is_vectorized"])

    def test_vectorize_catalog_stop_and_stale_recovery(self):
        from datetime import timedelta
        from django.utils import timezone
        from django.core.cache import cache

        # Mock cache with a simple dict so test doesn't require Redis
        fake_store = {}

        def fake_get(k, default=None):
            return fake_store.get(k, default)

        def fake_set(k, v, timeout=None):
            fake_store[k] = v

        def fake_delete(k):
            fake_store.pop(k, None)

        with patch.object(cache, 'get', side_effect=fake_get), \
             patch.object(cache, 'set', side_effect=fake_set), \
             patch.object(cache, 'delete', side_effect=fake_delete):

            # 1. Имитируем зависший running-статус (> 3 минут назад)
            stale_ts = (timezone.now() - timedelta(minutes=5)).isoformat()
            fake_store[f"vectorize_catalog_state_{self.org.id}"] = {
                "state": "running",
                "error": "",
                "task_id": "stale-task-1",
                "updated_at": stale_ts,
            }
            resp = self.client.get(
                "/api/invoices/vectorize-catalog/",
                {"organization_id": self.org.id}
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.data["task_state"], "error")
            self.assertIn("3 минут", resp.data["last_error"])

            # 2. Имитируем активный процесс и останавливаем через DELETE
            fake_store[f"vectorize_catalog_state_{self.org.id}"] = {
                "state": "running",
                "error": "",
                "task_id": "active-task-2",
                "updated_at": timezone.now().isoformat(),
            }
            with patch('celery.current_app.control.revoke') as mock_revoke:
                del_resp = self.client.delete(
                    f"/api/invoices/vectorize-catalog/?organization_id={self.org.id}"
                )
            self.assertEqual(del_resp.status_code, 200)
            self.assertEqual(del_resp.data["status"], "cancelled")
            mock_revoke.assert_called_once_with("active-task-2", terminate=True)

            # После остановки GET возвращает cancelled (кнопка разблокирована)
            after_resp = self.client.get(
                "/api/invoices/vectorize-catalog/",
                {"organization_id": self.org.id}
            )
            self.assertEqual(after_resp.data["task_state"], "cancelled")

    @patch.object(InvoiceMatchingService, 'get_cached_products')
    def test_borjomi_brand_preservation_and_matching(self, mock_get_products):
        """
        Проверка кейса пользователя:
        В накладной: 'Боржоми 0,33 стекл'
        Даже если OCR ошибочно очистил до 'минеральная вода':
        1. validate_and_heal восстанавливает название бренда из raw_name
        2. matching_service уверенно находит позицию в каталоге iiko ('Вода Боржоми 0.33л')
        """
        from apps.invoices.services.vision_service import validate_and_heal_extracted_data

        # 1. Проверяем авто-восстановление бренда из гиперонима
        raw_ocr_data = {
            "invoice_number": "BORJ-01",
            "items": [{
                "num": 1,
                "raw_name": "Боржоми 0,33 стекл",
                "clean_name": "минеральная вода",
                "raw_amount": 24.0,
                "raw_price": 500.0,
                "raw_sum": 12000.0,
                "raw_unit": "бут"
            }]
        }
        healed = validate_and_heal_extracted_data(raw_ocr_data)
        item = healed["items"][0]
        # clean_name должно восстановиться с сохранением бренда Боржоми
        self.assertIn("Боржоми", item["clean_name"])

        # 2. Проверяем сопоставление в каталоге iiko
        borjomi_id = str(uuid.uuid4())
        mock_get_products.return_value = [
            {"id": str(uuid.uuid4()), "name": "Вода Tassay 0.5л", "code": "W01", "unit": "бут", "containers": []},
            {"id": borjomi_id, "name": "Вода Боржоми 0.33л", "code": "BORJ01", "unit": "бут", "containers": []},
            {"id": str(uuid.uuid4()), "name": "Coca-Cola 0.5л", "code": "CC01", "unit": "бут", "containers": []},
        ]

        service = InvoiceMatchingService(self.org)
        res = service.match_item(
            raw_name=item["raw_name"],
            clean_name=item["clean_name"],
            raw_amount=item["raw_amount"],
            raw_price=item["raw_price"],
            raw_sum=item["raw_sum"]
        )

        self.assertEqual(res["match_status"], InvoiceItem.MATCH_STATUS_GREEN)
        self.assertEqual(res["product_id"], borjomi_id)
        self.assertEqual(res["product_name"], "Вода Боржоми 0.33л")
        self.assertGreaterEqual(res["confidence"], 0.85)

    def test_catalog_grounding_glossary_and_prompt(self):
        from apps.invoices.services.vision_service import (
            VisionInvoiceService, build_system_prompt_with_glossary
        )

        supp_id = uuid.uuid4()
        # Создаем алиасы для поставщика
        SupplierProductAlias.objects.create(
            organization=self.org,
            supplier_id=supp_id,
            supplier_name="ТОО Напитки Мира",
            raw_product_name="Борж 0.33",
            normalized_raw_name="борж 0 33",
            iiko_product_id=uuid.uuid4(),
            iiko_product_name="Вода Боржоми 0.33л",
            default_packaging_coefficient=Decimal("1.0"),
            usage_count=10
        )
        SupplierProductAlias.objects.create(
            organization=self.org,
            supplier_id=supp_id,
            supplier_name="ТОО Напитки Мира",
            raw_product_name="Кола 0.5",
            normalized_raw_name="кола 0 5",
            iiko_product_id=uuid.uuid4(),
            iiko_product_name="Coca-Cola 0.5л",
            default_packaging_coefficient=Decimal("1.0"),
            usage_count=8
        )

        invoice = Invoice.objects.create(
            organization=self.org,
            internal_number="INV-GROUND-01",
            iiko_supplier_id=supp_id
        )

        self.org.vision_llm_api_key = "test_vision_key"
        self.org.save()

        v_service = VisionInvoiceService(self.org)
        glossary = v_service.get_catalog_grounding_glossary(invoice)

        # Проверяем, что в глоссарий попали позиции поставщика
        self.assertIn("Вода Боржоми 0.33л", glossary)
        self.assertIn("Coca-Cola 0.5л", glossary)

        # Проверяем генерацию промпта с Catalog Grounding
        prompt = build_system_prompt_with_glossary(glossary)
        self.assertIn("CATALOG GROUNDING", prompt)
        self.assertIn("- Вода Боржоми 0.33л", prompt)
        self.assertIn("- Coca-Cola 0.5л", prompt)
        self.assertIn("clean_name", prompt)

    def test_barcode_vs_short_article_false_positives(self):
        from apps.invoices.services.matching_service import (
            score_catalog_item, normalize_product_name, extract_food_attributes
        )

        raw_name = 'Минеральная вода "Боржоми" 0,33 газ. стекло/4860019001339'
        clean_name = 'Боржоми 0.33л газ'
        norm_raw = normalize_product_name(raw_name)
        norm_clean = normalize_product_name(clean_name)
        query_attrs = extract_food_attributes(f"{clean_name} {raw_name}")

        # Товары с 3-значными артикулами, совпадающими с подстроками штрихкода 4860019001339:
        # 860 в 4[860]019001339, 339 в 4860019001[339], 133 в 486001900[133]9
        belizna = {"id": "p-1", "name": "Белизна", "code": "860", "unit": "шт"}
        barbaris = {"id": "p-2", "name": "спец. барбарис", "code": "339", "unit": "кг"}
        maslo = {"id": "p-3", "name": "масло сливочное", "code": "133", "unit": "кг"}

        score_belizna = score_catalog_item(clean_name, raw_name, norm_clean, norm_raw, query_attrs, belizna)
        score_barbaris = score_catalog_item(clean_name, raw_name, norm_clean, norm_raw, query_attrs, barbaris)
        score_maslo = score_catalog_item(clean_name, raw_name, norm_clean, norm_raw, query_attrs, maslo)

        # Ни один из них НЕ должен получить 98% из-за подстроки в штрихкоде!
        self.assertLess(score_belizna, 0.40)
        self.assertLess(score_barbaris, 0.40)
        self.assertLess(score_maslo, 0.40)

        # Настоящий товар Боржоми с полным штрихкодом получает 100%
        borjomi_barcode = {"id": "p-4", "name": "Вода Боржоми 0.33", "code": "4860019001339", "unit": "шт"}
        score_barcode = score_catalog_item(clean_name, raw_name, norm_clean, norm_raw, query_attrs, borjomi_barcode)
        self.assertEqual(score_barcode, 1.0)

        # Настоящий товар Боржоми по смысловому совпадению ядра должен получить 98%
        borjomi_catalog = {"id": "p-5", "name": "Вода минеральная Боржоми 0.33л", "code": "1001", "unit": "шт"}
        score_borjomi = score_catalog_item(clean_name, raw_name, norm_clean, norm_raw, query_attrs, borjomi_catalog)
        self.assertGreaterEqual(score_borjomi, 0.95)

    def test_filter_and_rank_catalog_search(self):
        from apps.invoices.services.matching_service import filter_and_rank_catalog

        catalog = [
            {"id": "1", "name": "Вода минеральная Боржоми 0.33л", "code": "101"},
            {"id": "2", "name": "Вода Боржоми 0.5л газ", "code": "102"},
            {"id": "3", "name": "Белизна", "code": "860"},
            {"id": "4", "name": "спец. барбарис", "code": "339"},
            {"id": "5", "name": "масло сливочное", "code": "133"}
        ]

        # Поиск по точному очищенному названию со словами "газ" и "0.33л"
        results = filter_and_rank_catalog(catalog, "Боржоми 0.33л газ")
        names = [r["name"] for r in results]

        # Боржоми 0.33л должен быть первым
        self.assertIn("Вода минеральная Боржоми 0.33л", names)
        self.assertEqual(names[0], "Вода минеральная Боржоми 0.33л")
        # Посторонние товары не должны попадать в результаты
        self.assertNotIn("Белизна", names)
        self.assertNotIn("спец. барбарис", names)
        self.assertNotIn("масло сливочное", names)



