"""Grounded consultation: public retrieval + ORM constraints + live, server-owned cards."""

from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import time
from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.utils import timezone
from common.errors import BusinessError
from apps.products.models import ProductVariant, Category, Brand, Product
from apps.stores.models import Store
from .index import documents, load_index, normalize
from .provider import GeminiProvider, normalized_vector, ready

STOP = set(
    "toi ban muon can cho la va cua co nao nhung mot cac voi de duoc trong giup xem ve nay khong hang san pham may tim".split()
)
CATEGORIES = {
    "laptop": ("laptop", "may tinh xach tay"),
    "dien thoai": ("dien thoai", "iphone", "smartphone"),
    "may tinh bang": ("may tinh bang", "ipad", "tablet"),
    "may tinh de ban": ("mac mini", "may tinh de ban", "desktop"),
    "man hinh": ("man hinh pc", "man hinh gaming", "monitor"),
    "am thanh": ("tai nghe", "loa bluetooth", "dong ho", "smartwatch"),
    "gia dung": ("tivi", "robot hut bui", "smarthome"),
}


def redact(text):
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", "[email đã ẩn]", str(text))
    text = re.sub(r"(?<!\w)(?:\+?84|0)\d[\d .-]{7,14}\d(?!\w)", "[điện thoại đã ẩn]", text)
    return re.sub(r"AIza[\w-]{20,}|Bearer\s+[\w.-]+", "[khóa đã ẩn]", text, flags=re.I)


def words(text):
    return set(re.findall(r"[a-z0-9]+", normalize(text))) - STOP


def _money(number, unit):
    try:
        value = (
            Decimal(number.replace(",", ".")) * 1_000_000
            if unit.startswith("tr")
            else Decimal(number.replace(".", "").replace(",", ""))
        )
        return (
            value
            if value.is_finite() and 0 <= value <= 1_000_000_000_000 and (unit or value >= 10_000)
            else None
        )
    except InvalidOperation:
        return None


def criteria(question):
    q = normalize(question)
    data = {
        "stores": [],
        "brands": [],
        "category": None,
        "min": None,
        "max": None,
        "strict_max": False,
        "in_stock": "con hang" in q,
    }
    number = r"(\d+(?:[.,]\d+)*)"
    unit = r"\s*(trieu|tr\b|vnd|dong|₫)?"
    between = re.search(number + r"\s*(?:-|den|toi)\s*" + number + unit, q)
    if between and between.group(3):
        data["min"] = _money(between.group(1), between.group(3))
        data["max"] = _money(between.group(2), between.group(3))
    else:
        upper = re.search(r"(duoi|khong qua|toi da|tam|khoang|ngan sach|gia)\s*" + number + unit, q)
        lower = re.search(r"(?:tren|it nhat|tu)\s*" + number + unit, q)
        if upper:
            data["max"] = _money(upper.group(2), upper.group(3) or "")
            data["strict_max"] = upper.group(1) == "duoi"
        if lower:
            data["min"] = _money(lower.group(1), lower.group(2) or "")
    for category in Category.objects.filter(is_active=True):
        name = normalize(category.name)
        for group, aliases in CATEGORIES.items():
            if group in name and any(
                re.search(r"\b" + re.escape(alias) + r"\b", q) for alias in aliases
            ):
                data["category"] = category.pk
                break
        if data["category"]:
            break
    for store in Store.objects.filter(is_active=True):
        aliases = [
            normalize(s).replace("chi nhanh", "").strip() for s in re.split(r"[-—]", store.name)
        ]
        if any(len(alias) >= 4 and alias in q for alias in aliases):
            data["stores"].append(store.pk)
    for brand in Brand.objects.filter(is_active=True):
        name = normalize(brand.name).split(" chinh hang")[0].strip()
        if len(name) >= 2 and re.search(r"\b" + re.escape(name) + r"\b", q):
            data["brands"].append(brand.pk)
    return data


def _budget_increase(question):
    match = re.search(
        r"\b(?:tang|nang) (?:muc )?ngan sach them "
        r"(\d+(?:[.,]\d+)*)\s*(trieu\b|tr\b|vnd\b|dong\b|₫)",
        normalize(question),
    )
    return _money(match[1], match[2]) if match else None


def _followup_context(question, current_filters, history_questions):
    filters = None
    topic = []
    budget_fields = ("min", "max", "strict_max")
    turns = [(turn, criteria(turn)) for turn in history_questions]
    for turn, current in [*turns, (question, current_filters)]:
        increase = _budget_increase(turn)
        if filters is None or (current["category"] and current["category"] != filters["category"]):
            filters = current.copy()
            topic.clear()
        else:
            for field in ("stores", "brands", "in_stock"):
                if current[field]:
                    filters[field] = current[field]
            if current["min"] is not None or current["max"] is not None:
                filters.update((field, current[field]) for field in budget_fields)
        if increase is not None and filters["max"] is not None:
            filters["max"] += increase
        topic.append(turn)
    return filters, "\n".join(topic)[-4000:]


def eligible(filters, product_slug=""):
    qs = (
        ProductVariant.objects.filter(
            is_active=True,
            product__is_active=True,
            product__category__is_active=True,
            product__brand__is_active=True,
        )
        .select_related("product")
        .prefetch_related("product__images")
    )
    if filters["category"]:
        qs = qs.filter(product__category_id=filters["category"])
    if filters["brands"]:
        qs = qs.filter(product__brand_id__in=filters["brands"])
    if filters["min"] is not None:
        qs = qs.filter(price__gte=filters["min"])
    if filters["max"] is not None:
        qs = qs.filter(**{"price__lt" if filters["strict_max"] else "price__lte": filters["max"]})
    if "variant_ids" in filters:
        qs = qs.filter(pk__in=filters["variant_ids"])
    if product_slug:
        qs = qs.filter(product__slug=product_slug)
    if filters["in_stock"] or filters["stores"]:
        lookup = {
            "balances__on_hand__gt": F("balances__reserved"),
            "balances__warehouse__is_active": True,
            "balances__warehouse__store__is_active": True,
        }
        if filters["stores"]:
            lookup["balances__warehouse__store_id__in"] = filters["stores"]
        qs = qs.filter(**lookup)
    return qs.distinct().order_by("price", "pk")


def ranked_sources(rows, query_vector, question, product_ids, *, policy_only=False):
    tokens = words(question)
    ranked = []
    for row in rows:
        if row["kind"] == "product" and (policy_only or row["ref"] not in product_ids):
            continue
        vector = row.get("vector")
        similarity = (
            sum(a * b for a, b in zip(query_vector, vector, strict=True))
            if query_vector is not None and vector is not None
            else 0
        )
        overlap = len(tokens & words(row["text"])) / max(len(tokens), 1)
        title_overlap = len(tokens & words(row["title"])) / max(len(tokens), 1)
        if similarity < 0.35 and overlap == 0:
            continue
        score = similarity + min(0.25, overlap * 0.25) + min(0.15, title_overlap * 0.15)
        ranked.append((score, row))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    sources, per_ref = [], {}
    for _, row in ranked:
        ref = (row["kind"], row["ref"])
        if per_ref.get(ref, 0) >= 2:
            continue
        per_ref[ref] = per_ref.get(ref, 0) + 1
        sources.append(row)
        if len(sources) == 6:
            break
    return sources


def _navigation(answer, path="", label=""):
    return {
        "answer": answer,
        "products": [],
        "sources": [],
        "mode": "guidance",
        "actions": [{"path": path, "label": label}] if path else [],
        "checked_at": timezone.now().isoformat(),
    }


def customer_wording(text):
    # Remove presentation notes only, after validating the original provider output.
    # VNPay test-environment information and substantive policy terms stay intact.
    text = re.sub(r"\([^()\n]*(?:mô phỏng|đồ án)[^()\n]*\)", "", text, flags=re.I)
    sentences = re.split(r"(?<=[.!?])\s+|\n", text.strip())
    sentences = [
        sentence
        for sentence in sentences
        if not (
            normalize(sentence).startswith(("day la ", "luu y: day la "))
            and any(label in normalize(sentence) for label in ("mo phong", "do an"))
        )
    ]
    return re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"\s+", " ", " ".join(sentences))).strip()


def _product_cards(variants, filters):
    cards = []
    for variant in variants:
        balances = variant.balances.select_related("warehouse__store").filter(
            warehouse__is_active=True,
            warehouse__store__is_active=True,
        )
        if filters["stores"]:
            balances = balances.filter(warehouse__store_id__in=filters["stores"])
        stock_by_store = {}
        for balance in balances:
            store = balance.warehouse.store
            stock = stock_by_store.setdefault(store.pk, {"store_name": store.name, "available": 0})
            stock["available"] += balance.available
        cards.append(
            {
                "id": variant.pk,
                "name": variant.product.name,
                "sku": variant.sku,
                "path": "/products/" + variant.product.slug,
                "image": next((image.url for image in variant.product.images.all()), ""),
                "price": str(variant.price),
                "condition": variant.condition,
                "warranty_months": variant.warranty_months,
                "stock": list(stock_by_store.values()),
            }
        )
    return cards


def _first_products(variants):
    selected, seen = [], set()
    for variant in variants:
        if variant.product_id not in seen:
            selected.append(variant)
            seen.add(variant.product_id)
        if len(selected) == 3:
            break
    return selected


def _no_catalog_matches(filters):
    category = Category.objects.values_list("name", flat=True).get(pk=filters["category"])
    answer = f"Chưa tìm thấy {category.lower()}"
    if filters["brands"]:
        brands = ", ".join(
            Brand.objects.filter(pk__in=filters["brands"])
            .order_by("name")
            .values_list("name", flat=True)
        )
        answer += f" của {brands}"
    if filters["max"] is not None:
        limit = "dưới" if filters["strict_max"] else "tối đa"
        budget = f"{filters['max']:,.0f}".replace(",", ".")
        answer += f" với ngân sách {limit} {budget} đồng"
    if filters["stores"] or filters["in_stock"] or filters["min"] is not None:
        answer += " theo các điều kiện bạn đã nêu"
    answer += " trong danh mục."
    if filters["brands"]:
        answer += " Bạn có muốn xem các hãng khác theo cùng điều kiện không?"
    elif filters["max"] is not None:
        answer += " Bạn có muốn thử tăng ngân sách không?"
    result = _navigation(answer, "/products", "Xem danh mục sản phẩm")
    return {**result, "mode": "lookup"}


def _price_lookup(question, filters, product_slug):
    if not filters["category"] or filters["max"] is None:
        return None
    # A full match keeps extra requirements (e.g. weight or study use) on the advice path.
    if not re.fullmatch(
        r"(?:(?:co|tim) )?(?:laptop|may tinh xach tay|dien thoai|may tinh bang|may tinh de ban)"
        r"(?: nao)? (?:gia )?(?:duoi|toi da|khong qua) \d+(?:[.,]\d+)*\s*(?:trieu|tr|vnd|dong|₫)"
        r"(?: khong)?[.!?]?",
        normalize(question).strip(),
    ):
        return None
    cards = _product_cards(_first_products(eligible(filters, product_slug)), filters)
    result = _navigation(
        "Có. Đây là các mẫu trong mức giá bạn hỏi, sắp theo giá tăng dần."
        if cards
        else "Chưa tìm thấy mẫu trong mức giá bạn hỏi.",
        "/products",
        "Xem danh mục sản phẩm",
    )
    return {**result, "mode": "lookup", "products": cards}


def _catalog_fallback(filters, question, product_slug, policy_only, code):
    notice = (
        "Dịch vụ AI đang tạm hết hạn mức. "
        if code == "AI_QUOTA_EXCEEDED"
        else "Dịch vụ AI đang tạm gián đoạn. "
    )
    result = _navigation(notice, "/products", "Xem danh mục sản phẩm")
    # This mode retains the customer's question for a budget/branch follow-up.
    # No generated advice or RAG citations are claimed while the provider is down.
    result["mode"] = "catalog"
    if policy_only:
        result["answer"] += "Tôi chưa thể trả lời câu hỏi chính sách lúc này. Vui lòng thử lại sau."
        return result
    if not (filters["category"] or filters["brands"] or product_slug or filters.get("variant_ids")):
        result["answer"] += (
            "Bạn muốn tìm laptop, máy tính để bàn hay thiết bị nào, và ngân sách bao nhiêu? "
            "Tôi vẫn có thể lọc sản phẩm từ danh mục theo loại máy, hãng, giá và chi nhánh."
        )
        return result
    variants = eligible(filters, product_slug)
    if re.search(r"\bgaming\b", normalize(question)):
        variants = variants.filter(product__name__icontains="gaming")
    # Return at most three distinct products; never promote inactive or over-budget items.
    selected = _first_products(variants)
    if not selected:
        result["answer"] += (
            "Chưa tìm thấy sản phẩm theo các điều kiện lọc đã nhận diện. "
            "Bạn có thể đổi ngân sách, hãng hoặc chi nhánh để tìm lại."
        )
        return result
    result["products"] = _product_cards(selected, filters)
    result["answer"] += (
        "Dưới đây là kết quả lọc cơ bản từ danh mục, sắp theo giá tăng dần. "
        "Đây chưa phải đánh giá mức phù hợp với nhu cầu sử dụng."
    )
    if filters["min"] is None and filters["max"] is None:
        result["answer"] += " Bạn dự kiến ngân sách bao nhiêu để tôi lọc tiếp?"
    return result


def _weight_values(fields):
    weights = set()
    for key, value, unit in fields:
        if normalize(key).strip() not in {"trong luong", "khoi luong", "weight"}:
            continue
        match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)(?:\s*(kg|g|gram))?\s*", normalize(value))
        if match:
            amount = Decimal(match[1].replace(",", "."))
            weight_unit = match[2] or normalize(unit).strip()
            if amount > 0 and weight_unit in {"kg", "g", "gram"}:
                weights.add(amount * (1000 if weight_unit == "kg" else 1))
    return weights


def _compare_previous_weights(filters):
    variants = list(
        eligible(filters).prefetch_related(
            "product__specifications__definition", "product__variants"
        )
    )
    weights = {}
    for variant in variants:
        fields = variant.attributes.items() if isinstance(variant.attributes, dict) else ()
        known = _weight_values((key, value, "") for key, value in fields)
        if not known and sum(v.is_active for v in variant.product.variants.all()) == 1:
            known = _weight_values(
                (spec.definition.name, spec.value, spec.unit)
                for spec in variant.product.specifications.all()
            )
            if not known:
                known = _weight_values(
                    (*part.split(":", 1), "")
                    for part in re.split(r"[|\n]", variant.product.raw_specs)
                    if ":" in part
                )
        if len(known) == 1:
            weights[variant.pk] = known.pop()

    if not variants:
        answer = "Các mẫu bạn muốn so sánh hiện không còn trong danh mục phù hợp."
    elif len(weights) != len(variants) or len(variants) != len(filters["variant_ids"]):
        answer = "Danh mục chưa có đủ thông tin trọng lượng để xác định mẫu nhẹ nhất trong các mẫu vừa giới thiệu."
    else:
        minimum = min(weights.values())
        unit = "kg" if minimum >= 1000 else "g"
        amount = minimum / 1000 if unit == "kg" else minimum
        value = format(amount.normalize(), "f").replace(".", ",")
        names = [
            v.product.name if v.name in ("", "Mặc định") else f"{v.product.name} ({v.name})"
            for v in variants
            if weights[v.pk] == minimum
        ]
        if len(variants) == 1:
            answer = f"{names[0]} có trọng lượng {value} {unit} theo thông số trong danh mục."
        else:
            answer = f"{', '.join(names)} {'cùng nhẹ nhất' if len(names) > 1 else 'nhẹ nhất'}, với trọng lượng {value} {unit}."
    return {**_navigation(answer), "mode": "lookup", "products": _product_cards(variants, filters)}


def _capacity_lookup(question, filters, product_slug):
    """Serve explicit RAM/SSD lookups directly from the catalog."""
    match = re.fullmatch(
        r"(?:tim(?: giup toi)? |co )?laptop (?:(?:gia )?(?:duoi|toi da|khong qua) "
        r"\d+(?:[.,]\d+)?\s*trieu,?\s+)?"
        r"ram\s+(?:(it nhat|tu)\s+)?(\d+)\s*gb,?\s+(?:va\s+)?"
        r"ssd\s+(?:(it nhat|tu)\s+)?(\d+)\s*(gb|tb)"
        r"(?:\s+(?:va\s+)?con hang(?:\s+(?:tai|o)\s+(.+?))?)?(?:\s+khong)?[.!?]?",
        normalize(question).strip(),
    )
    if not match or not filters["category"]:
        return None
    ram_min, ram_size, ssd_min, ssd_size, ssd_unit, branch = match.groups()
    if branch:
        names = Store.objects.filter(pk__in=filters["stores"]).values_list("name", flat=True)
        branch_names = {
            normalize(part).removeprefix("chi nhanh ").strip()
            for name in names
            for part in [name, *re.split(r"\s+[-—]\s+", name)]
        }
        if branch.removeprefix("chi nhanh ") not in branch_names:
            return None

    def capacity(key, value, kind):
        key = normalize(key).strip()
        value = normalize(value).strip()
        if kind == "ram" and key not in {"ram", "dung luong ram"}:
            return None
        if kind == "ssd":
            if key not in {"ssd", "dung luong ssd", "o cung", "luu tru", "storage"}:
                return None
            first_drive = re.split(r"[,(;+]|\b(?:hoac|nang cap|toi da)\b", value, maxsplit=1)[0]
            if re.search(r"\bhdd\b", first_drive):
                return None
            if key not in {"ssd", "dung luong ssd"} and not re.search(
                r"\b(?:ssd|nvme)\b", first_drive
            ):
                return None
        size = re.match(r"^(\d+(?:[.,]\d+)?)\s*(gb|tb)\b", value)
        if not size:
            return None
        return Decimal(size[1].replace(",", ".")) * (1000 if size[2] == "tb" else 1)

    def matches_capacity(fields, kind, minimum, required):
        known = {size for k, v in fields if (size := capacity(k, v, kind)) is not None}
        if len(known) != 1:
            return False
        actual = next(iter(known))
        return actual >= required if minimum else actual == required

    selected, seen = [], set()
    variants = eligible(filters, product_slug).prefetch_related(
        "product__specifications__definition", "product__variants"
    )
    for variant in variants:
        product = variant.product
        if product.pk in seen:
            continue
        fields = list(variant.attributes.items()) if isinstance(variant.attributes, dict) else []
        # Product-level specifications are safe to apply with one active variant.
        if sum(v.is_active for v in product.variants.all()) == 1:
            fields.extend(
                (spec.definition.name, f"{spec.value} {spec.unit}")
                for spec in product.specifications.all()
            )
            fields.extend(
                tuple(part.split(":", 1))
                for part in re.split(r"[|\n]", product.raw_specs)
                if ":" in part
            )
        if matches_capacity(fields, "ram", ram_min, int(ram_size)) and matches_capacity(
            fields, "ssd", ssd_min, int(ssd_size) * (1000 if ssd_unit == "tb" else 1)
        ):
            seen.add(product.pk)
            selected.append(variant)
        if len(selected) == 3:
            break
    result = _navigation(
        "Các mẫu dưới đây đáp ứng cấu hình đã yêu cầu. Xem giá và tồn kho trên từng thẻ."
        if selected
        else "Chưa tìm thấy mẫu có đủ thông số xác nhận và đáp ứng các điều kiện bạn yêu cầu.",
        "/products",
        "Xem danh mục sản phẩm",
    )
    result["mode"] = "lookup"
    result["products"] = _product_cards(selected, filters)
    return result


def _answer_key(question, product_slug, filters, docs, variants):
    # Only public, redacted input is shared. Any source or eligibility change invalidates it.
    payload = {
        "version": 3,
        "models": [
            settings.GEMINI_MODEL,
            settings.GEMINI_FALLBACK_MODEL,
            settings.GEMINI_EMBEDDING_MODEL,
        ],
        "question": question,
        "slug": product_slug,
        "filters": filters,
        "documents": [(doc["id"], doc["hash"]) for doc in docs],
        "variants": [(v.pk, v.sku, v.condition, v.warranty_months) for v in variants],
    }
    return (
        "ai:answer:"
        + hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()
        ).hexdigest()
    )


def _live_answer(answer, filters, product_slug):
    ids = answer["variant_ids"]
    fresh = {v.pk: v for v in eligible(filters, product_slug).filter(pk__in=ids)}
    if any(ident not in fresh for ident in ids):
        return None
    return {
        "answer": answer["answer"],
        "products": _product_cards([fresh[i] for i in dict.fromkeys(ids)], filters),
        "mode": "rag",
        "actions": [],
        "sources": answer["sources"],
        "checked_at": timezone.now().isoformat(),
    }


def consult(question, history=None, product_slug="", previous_product_ids=None):
    deadline = time.monotonic() + settings.GEMINI_REQUEST_BUDGET_SECONDS
    if not ready():
        raise BusinessError("Chức năng tư vấn AI chưa được bật.", "AI_NOT_CONFIGURED", 503)
    q = normalize(question)
    if re.fullmatch(r"(?:(?:da|vang),?\s+)?(?:co|da|vang|duoc|ok|dong y)(?:\s+a)?[.!]?", q.strip()):
        return _navigation(
            "Bạn muốn tìm hiểu thiết bị nào? Hãy cho tôi biết loại thiết bị hoặc tên mẫu bạn quan tâm."
        )
    if re.search(r"\btr[a-z0-9]{8,}\b", q) or any(
        token in q
        for token in ["don hang cua toi", "tra cuu don", "kiem tra don", "ma don", "don cua toi"]
    ):
        return _navigation(
            "Bạn hãy mở Đơn hàng của tôi để xem trạng thái bằng tài khoản đã đặt đơn. "
            "Tôi không truy cập dữ liệu đơn hàng cá nhân trong cuộc trò chuyện.",
            "/orders",
            "Đơn hàng của tôi",
        )
    if any(
        token in q
        for token in ["mat khau", "password", "api key", "otp", "so tai khoan", "so the ngan hang"]
    ):
        return _navigation(
            "Bạn không cần gửi mật khẩu, API key, OTP hay thông tin ngân hàng cho chatbot. "
            "Hãy dùng trang Tài khoản để quản lý bảo mật.",
            "/profile",
            "Tài khoản",
        )
    question = redact(question)
    current_filters = criteria(question)
    budget_increase = _budget_increase(question)
    previous_models = bool(
        re.search(
            r"\b(?:mau|san pham|thiet bi)(?: [a-z]+){0,3} vua (?:gioi thieu|goi y|de xuat)\b", q
        )
    )
    if previous_models and not previous_product_ids:
        return _navigation(
            "Bạn muốn so sánh những mẫu nào? Hãy gửi tên các mẫu để tôi tra đúng thông tin."
        )
    # Follow-ups retain only recent user questions, never client-provided assistant answers.
    followup = (
        budget_increase is not None
        or bool(
            re.match(
                r"^(con |vay |so sanh |cai nao|mau nao|loai nao|co mau|re hon|tot hon|"
                r"(?:duoi|tren|tu|tam|khoang|ngan sach|toi da)\s+\d)",
                q,
            )
        )
        or bool(
            history
            and not current_filters["category"]
            and re.search(
                r"\b(?:toi (?:lam|la|hoc)|uu tien|hay chon|chon giup|giai thich ly do|"
                r"may nhe|pin lau|phu hop nhat)\b",
                q,
            )
            and not re.search(
                r"\b(?:bao hanh|doi tra|doi loi|thanh toan|vnpay|voucher|giao hang)\b", q
            )
        )
    )
    history_questions = (
        [
            redact(item["question"])
            for item in (history or [])[-3:]
            if not any(
                token in normalize(item["question"])
                for token in [
                    "mat khau",
                    "password",
                    "api key",
                    "otp",
                    "tai khoan",
                    "don hang",
                    "ma don",
                ]
            )
            and not re.search(r"\btr[a-z0-9]{8,}\b", normalize(item["question"]))
        ]
        if followup and not previous_models
        else []
    )
    filters, search_question = _followup_context(question, current_filters, history_questions)
    if budget_increase is not None:
        if filters["max"] is None or not filters["category"]:
            return _navigation("Bạn đang tìm loại thiết bị nào và ngân sách ban đầu là bao nhiêu?")
        product_slug = ""
    if previous_models:
        filters = {**current_filters, "variant_ids": list(dict.fromkeys(previous_product_ids))}
        product_slug = ""
        if re.search(r"\bnhe nhat\b", q):
            return _compare_previous_weights(filters)
    if product_slug and filters["category"]:
        context_category = (
            Product.objects.filter(slug=product_slug, is_active=True)
            .values_list("category_id", flat=True)
            .first()
        )
        if context_category != filters["category"]:
            product_slug = ""
    lookup = _price_lookup(search_question, filters, product_slug) or _capacity_lookup(
        search_question, filters, product_slug
    )
    if lookup is not None:
        return lookup
    variants = list(eligible(filters, product_slug))
    if (
        not variants
        and not previous_models
        and filters["category"]
        and (filters["max"] is not None or (followup and current_filters["brands"]))
    ):
        return _no_catalog_matches(filters)
    if previous_models:
        search_question += "\n" + "\n".join(dict.fromkeys(v.product.name for v in variants))
    policy_only = (
        not product_slug
        and not filters["category"]
        and any(
            token in q
            for token in [
                "bao hanh",
                "doi tra",
                "doi loi",
                "thanh toan",
                "vnpay",
                "dat hang",
                "ma giam",
                "voucher",
                "tra gop",
                "giao hang",
            ]
        )
    )
    docs = documents()
    answer_key = _answer_key(search_question, product_slug, filters, docs, variants)
    if settings.RAG_ANSWER_CACHE_SECONDS:
        cached_answer = cache.get(answer_key)
        if cached_answer:
            result = _live_answer(cached_answer, filters, product_slug)
            if result is not None:
                return result
            cache.delete(answer_key)
    pause_key = f"ai:provider-pause:{settings.GEMINI_MODEL}:{settings.GEMINI_FALLBACK_MODEL}:{settings.GEMINI_EMBEDDING_MODEL}"

    def fallback(error):
        if error.detail.code not in ("AI_PROVIDER_UNAVAILABLE", "AI_QUOTA_EXCEEDED"):
            raise error
        cache.set(pause_key, error.detail.code, timeout=30)
        return _catalog_fallback(
            filters, search_question, product_slug, policy_only, error.detail.code
        )

    paused = cache.get(pause_key)
    if paused:
        return _catalog_fallback(filters, search_question, product_slug, policy_only, paused)
    provider = GeminiProvider(deadline=deadline)
    product_ids = {v.product_id for v in variants}
    rows = [
        doc.copy()
        for doc in docs
        if (doc["kind"] != "product" and not previous_models)
        or (doc["kind"] == "product" and not policy_only and doc["ref"] in product_ids)
    ]
    embedding_pause_key = f"ai:embedding-pause:{settings.GEMINI_EMBEDDING_MODEL}"
    query_vector = None
    if not cache.get(embedding_pause_key):
        stored = load_index()
        for row in rows:
            entry = stored.get(row["id"], {})
            if row["hash"] == entry.get("hash"):
                try:
                    row["vector"] = normalized_vector(entry.get("vector"))
                except BusinessError:
                    pass
        if any("vector" in row for row in rows):
            try:
                query_vector = provider.embed([search_question], query=True)[0]
            except BusinessError as error:
                if error.detail.code not in (
                    "AI_PROVIDER_UNAVAILABLE",
                    "AI_QUOTA_EXCEEDED",
                    "AI_INVALID_RESPONSE",
                ):
                    raise
                cache.set(embedding_pause_key, True, timeout=30)
    sources = ranked_sources(
        rows,
        query_vector,
        search_question,
        product_ids,
        policy_only=policy_only,
    )
    source_products = {s["ref"] for s in sources if s["kind"] == "product"}
    candidates = [v for v in variants if v.product_id in source_products][:8]
    if not sources:
        return _navigation(
            "Tôi chưa tìm thấy thông tin phù hợp. Bạn có thể nêu loại sản phẩm, "
            "ngân sách và nhu cầu sử dụng để tôi tìm lại.",
            "/products",
            "Xem sản phẩm",
        )
    context = {
        "sources": [{k: s[k] for k in ("id", "title", "text")} for s in sources],
        "variants": [
            {
                "id": v.pk,
                "product_name": v.product.name,
                "sku": v.sku,
                "condition": v.condition,
                "warranty_months": v.warranty_months,
            }
            for v in candidates
        ],
        "constraints": {
            "budget_applied": filters["min"] is not None or filters["max"] is not None,
            "branch_applied": bool(filters["stores"]),
            "brand_applied": bool(filters["brands"]),
            "branch_names": list(
                Store.objects.filter(pk__in=filters["stores"]).values_list("name", flat=True)
            ),
            "price_and_stock_rendered_by_backend": True,
            "no_matching_products": not candidates,
        },
    }
    try:
        answer = provider.consult(search_question, context)
    except BusinessError as error:
        return fallback(error)
    allowed_variants = {v.pk: v for v in candidates}
    allowed_sources = {s["id"]: s for s in sources}
    invalid = not isinstance(answer, dict)
    if not invalid:
        text, ids, source_ids = (
            answer.get("answer"),
            answer.get("variant_ids"),
            answer.get("source_ids"),
        )
        invalid = (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > 6000
            or not isinstance(ids, list)
            or len(ids) > 3
            or any(type(ident) is not int or ident not in allowed_variants for ident in ids)
            or not isinstance(source_ids, list)
            or len(source_ids) > 8
            or any(
                not isinstance(ident, str) or ident not in allowed_sources for ident in source_ids
            )
        )
        if not invalid:
            # Monetary prose is removed for validated product recommendations below.
            # A model repeating the customer's budget must not discard valid cards.
            money = re.compile(r"₫|\d[\d.,]*\s*(?:triệu|trieu|tr|VND|đồng|dong|đ)\b", re.I)
            invalid = bool(re.search(r"https?://|<[^>]+>", text, re.I)) or bool(
                not ids and money.search(text)
            )
            cited_products = {
                allowed_sources[s]["ref"]
                for s in source_ids
                if allowed_sources[s]["kind"] == "product"
            }
            invalid = invalid or bool(
                ids and any(allowed_variants[i].product_id not in cited_products for i in ids)
            )
            insufficient = any(
                phrase in normalize(text)
                for phrase in [
                    "chua co",
                    "chua tim",
                    "khong co thong tin",
                    "can them",
                    "cho biet",
                    "ngoai pham vi",
                ]
            )
            invalid = invalid or bool(
                not source_ids and (ids or not insufficient or len(text) > 600)
            )
    if invalid:
        raise BusinessError(
            "Chưa xác minh được nội dung tư vấn. Vui lòng hỏi lại cụ thể hơn.",
            "AI_INVALID_RESPONSE",
            503,
        )
    text = customer_wording(text)
    if ids:
        # The model never owns monetary or live inventory claims. Keep those in
        # server-rendered cards, including when the model repeats the user's budget.
        # Validate IDs, citations and unsafe markup before dropping any sentences.
        sentences = re.split(r"(?<=[.!?])\s+|\n", text.strip())
        text = " ".join(
            sentence
            for sentence in sentences
            if not money.search(sentence)
            and not any(
                phrase in normalize(sentence)
                for phrase in [
                    "ton kho",
                    "con hang",
                    "het hang",
                    "gia ban",
                    "gia va",
                    "gia cu the",
                    "hien thi gia",
                    "du lieu gia",
                    "thong tin gia",
                    "gia chinh xac",
                    "gia san pham",
                    "tinh trang hang",
                ]
            )
        ).strip()
        if not text:
            text = "Bạn có thể tham khảo các sản phẩm dưới đây và xem thông tin hiện tại trong từng thẻ."
        text = re.sub(r"^(?:Tuy nhiên|Tuy vậy|Nhưng)[,:]?\s*", "", text, flags=re.I)
        text = text[:1].upper() + text[1:]
    elif not text:
        text = "Bạn có thể xem nội dung chi tiết trong nguồn tham khảo bên dưới."
    # Cache only validated prose/references, never prices, stock cards or timestamps.
    validated_answer = {
        "answer": text.strip(),
        "variant_ids": list(dict.fromkeys(ids)),
        "sources": [
            {"id": s, "title": allowed_sources[s]["title"], "excerpt": allowed_sources[s]["text"]}
            for s in dict.fromkeys(source_ids)
        ],
    }
    result = _live_answer(validated_answer, filters, product_slug)
    if result is None:
        raise BusinessError(
            "Dữ liệu sản phẩm vừa thay đổi. Vui lòng hỏi lại để cập nhật.",
            "AI_CONTEXT_CHANGED",
            503,
        )
    if settings.RAG_ANSWER_CACHE_SECONDS:
        cache.set(answer_key, validated_answer, timeout=settings.RAG_ANSWER_CACHE_SECONDS)
    return result
