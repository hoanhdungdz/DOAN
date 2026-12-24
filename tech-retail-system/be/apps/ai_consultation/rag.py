"""Grounded consultation: public retrieval + ORM constraints + live, server-owned cards."""

from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import time
from django.conf import settings
from django.core.cache import cache
from django.db.models import F, Prefetch, Q, prefetch_related_objects
from django.utils import timezone
from common.errors import BusinessError
from apps.inventory.models import InventoryBalance
from apps.orders.promotions import available_coupons, coupon_card
from apps.products.models import ProductVariant, Category, Brand, Product
from apps.stores.models import Store
from .index import documents, load_index, normalize
from .provider import GeminiProvider, normalized_vector, ready

STOP = set(
    "toi ban muon can cho la va cua co nao nhung mot cac voi de duoc trong giup xem ve nay khong hang san pham may tim".split()
)
WATCH_PREFIXES = ("Đồng hồ", "Smartwatch", "Apple Watch", "Samsung Galaxy Watch", "Galaxy Watch")
TV_PREFIXES = ("Tivi ", "Smart Tivi ", "TV ", "Smart TV ")
# Each alias maps to product name prefixes within its category. Empty means the whole category.
CATEGORIES = {
    "laptop": {"laptop": (), "may tinh xach tay": ()},
    "dien thoai": {"dien thoai": (), "smartphone": (), "iphone": ("iPhone", "Apple iPhone")},
    "may tinh bang": {"may tinh bang": (), "tablet": (), "ipad": ("iPad", "Apple iPad")},
    "may tinh de ban": {
        "may tinh de ban": (),
        "desktop": (),
        "mac mini": ("Mac mini", "Apple Mac mini"),
    },
    "man hinh": {"man hinh pc": (), "man hinh gaming": (), "monitor": (), "man hinh": ()},
    "am thanh": {
        "am thanh & smartwatch": (),
        "am thanh": ("Tai nghe", "Loa ", "AirPods", "Apple AirPods"),
        "tai nghe": ("Tai nghe", "AirPods", "Apple AirPods"),
        "loa bluetooth": ("Loa Bluetooth",),
        "loa": ("Loa ",),
        "dong ho thong minh": WATCH_PREFIXES,
        "dong ho": WATCH_PREFIXES,
        "smartwatch": WATCH_PREFIXES,
    },
    "gia dung": {
        "gia dung & smarthome": (),
        "gia dung": (),
        "smarthome": (),
        "tivi": TV_PREFIXES,
        "tv": TV_PREFIXES,
        "robot hut bui": ("Robot hút bụi",),
        "noi chien khong dau": ("Nồi chiên không dầu",),
        "may loc khong khi": ("Máy lọc không khí",),
    },
    "phu kien": {
        "phu kien": (),
        "phu kien cong nghe": (),
        "ban phim": ("Bàn phím",),
        "chuot": ("Chuột",),
        "cu sac": ("Củ sạc",),
    },
}
DEFAULT_CHAT_PRODUCTS = 3
MAX_CHAT_PRODUCTS = 100
CATALOG_SUBJECTS = {
    alias: prefixes for group in CATEGORIES.values() for alias, prefixes in group.items()
}
GENERIC_SUBJECTS = {"mau", "san pham", "thiet bi"}
ALIASES = "|".join(sorted(CATALOG_SUBJECTS, key=len, reverse=True))


def _requested_products(question):
    counts = {
        "mot": 1,
        "hai": 2,
        "ba": 3,
        "bon": 4,
        "tu": 4,
        "nam": 5,
        "sau": 6,
        "bay": 7,
        "tam": 8,
        "chin": 9,
        "muoi": 10,
    }
    match = re.match(
        r"^(?:(?:hay )?(?:cho (?:toi|minh)(?: xem)?|tim|liet ke|goi y|dua ra|chon)"
        r"(?: giup (?:toi|minh))? )?(?:danh sach\s+|top\s*)?"
        rf"([0-9]+|{'|'.join(counts)})\s+(?=(?:{ALIASES}|mau|san pham|thiet bi)\b)",
        normalize(question).strip(),
    )
    if not match:
        return None, question
    number = match[1]
    subject = re.sub(
        rf"^(?:mau|san pham|thiet bi) (?=(?:{ALIASES})\b)", "", match.string[match.end() :]
    )
    return int(number) if number.isdigit() else counts[number], subject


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
            if unit.startswith("tr") or unit in ("m", "cu")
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
    unit = r"\s*(trieu\b|tr\b|m\b|cu\b|vnd\b|dong\b|₫)?"
    between = re.search(number + r"\s*(?:-|den|toi)\s*" + number + unit, q)
    if between and between.group(3):
        data["min"] = _money(between.group(1), between.group(3))
        data["max"] = _money(between.group(2), between.group(3))
    else:
        upper = re.search(
            r"(duoi|khong qua|toi da|tam|khoang|ngan sach|gia|gan sat|gan|sat)\s*"
            + number + unit, q
        )
        lower = re.search(r"(?:tren|it nhat|tu)\s*" + number + unit, q)
        if upper:
            data["max"] = _money(upper.group(2), upper.group(3) or "")
            data["strict_max"] = upper.group(1) == "duoi"
        if lower:
            data["min"] = _money(lower.group(1), lower.group(2) or "")
    # Prefer the first subject, e.g. "bàn phím iPad" is an accessory, not a tablet.
    match = re.search(rf"\b({ALIASES})\b", q)
    if match:
        group = next(group for group, aliases in CATEGORIES.items() if match[1] in aliases)
        for category in Category.objects.filter(is_active=True):
            if group in normalize(category.name):
                data["category"] = category.pk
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


_AMOUNT = re.compile(r"(?<!\w)(\d+(?:[.,]\d+)*)\s*(trieu\b|tr\b|m\b|cu\b|vnd\b|dong\b|₫)")
_BUDGET = r"(?:(?:muc )?(?:ngan sach|gia|kinh phi|chi phi|han muc) )?"
_ADJUSTMENTS = (
    ("add", rf"(?:tang|nang|cong|bu|chi|bo ra|co|co gang|them vao) {_BUDGET}(?:len )?them"),
    ("add", rf"(?:tang|nang) {_BUDGET}them khoang"),
    ("add", r"(?:bu|cong|them|tang gia|tang ngan sach|nang ngan sach)"),
    ("subtract", rf"(?:giam|bot|cat|tru|ha) {_BUDGET}(?:di|bot|them)"),
    ("subtract", r"(?:bot|giam|tru)"),
    ("raise_to", rf"(?:tang|nang|day|nhich) {_BUDGET}(?:len|len muc|toi)"),
    ("lower_to", rf"(?:giam|ha|bot) {_BUDGET}(?:xuong con|xuong|con|ve)"),
    ("set", r"(?:doi|chuyen|chot|dat) (?:ngan sach |muc gia )?(?:la|o|thanh|sang|o muc)"),
)


def _provider_pause_key():
    return (
        f"ai:provider-pause:{settings.GEMINI_MODEL}:{settings.GEMINI_FALLBACK_MODEL}:"
        f"{settings.GEMINI_EMBEDDING_MODEL}"
    )


def _budget_change(question, current, deadline, *, has_history):
    q = " ".join(normalize(question).split())
    amounts = list(_AMOUNT.finditer(q))
    if not amounts or re.search(r"\b(?:ma giam|voucher|tra gop|phi ship|giam gia|khuyen mai)\b", q):
        return None
    if len(amounts) != 1:
        return ("unclear", None) if re.search(r"\b(?:tang|nang|bu|giam) .*them\b", q) else None
    match = amounts[0]
    amount = _money(*match.groups())
    prefix = q[:match.start()].strip()
    if re.search(
        r"\b(?:khong|dung|chua|chang) (?:muon |the )?(?:tang|nang|bu|chi|them|giam|bot)\b",
        prefix,
    ):
        return "unclear", None
    for action, pattern in _ADJUSTMENTS:
        if re.search(rf"\b{pattern}$", prefix):
            if not amount or amount != amount.to_integral_value():
                return "unclear", None
            return action, amount

    # Ordinary catalog constraints and ranges already have deterministic handling.
    if current["min"] is not None or current["max"] is not None:
        return None
    if not has_history and not re.search(r"\b(?:ngan sach|tang|nang|them|bot|bu|giam|chi)\b", q):
        return None
    if not amount or amount != amount.to_integral_value():
        return "unclear", None
    # Replaying recent questions for a follow-up should reuse the same interpretation.
    key = "ai:budget:" + hashlib.sha256(
        (settings.GEMINI_MODEL + "\n" + question).encode()
    ).hexdigest()
    action = cache.get(key)
    if action is None:
        if cache.get(_provider_pause_key()):
            return "unclear", None
        try:
            action = GeminiProvider(deadline=deadline).budget_intent(question)
        except BusinessError:
            return "unclear", None
        cache.set(key, action, timeout=600)
    return None if action == "other" else (action, amount)


def _apply_budget(filters, change):
    action, amount = change
    old = filters["max"]
    if action not in ("add", "subtract", "raise_to", "lower_to", "set"):
        return "Bạn muốn cộng thêm một khoản hay đặt mức mới? Ví dụ “thêm 5 triệu” hoặc “đặt ngân sách là 30 triệu”."
    if action in ("add", "subtract"):
        if old is None:
            return "Bạn đang tìm loại thiết bị nào và ngân sách ban đầu là bao nhiêu?"
        limit = old + amount if action == "add" else old - amount
    else:
        if old is not None and (
            (action == "raise_to" and amount <= old)
            or (action == "lower_to" and amount >= old)
        ):
            value = f"{amount:,.0f}".replace(",", ".")
            verb = "thêm" if action == "raise_to" else "bớt"
            return (
                f"Bạn muốn {verb} {value} đồng hay đặt ngân sách mới là {value} đồng? "
                f"Hãy nhập “{verb} {value} đồng” hoặc “đặt ngân sách là {value} đồng”."
            )
        limit = amount
        filters["strict_max"] = False
    minimum = filters["min"] or 0
    if not 0 < limit <= 1_000_000_000_000 or limit < minimum or (
        limit == minimum and filters["strict_max"]
    ):
        return "Mức mới không phù hợp với khoảng giá đã chọn. Bạn muốn tìm trong khoảng giá nào?"
    filters["max"] = limit
    return None


def _followup_context(question, current_filters, history_questions, deadline, change):
    filters = None
    topic = []
    budget_fields = ("min", "max", "strict_max")
    turns = [(turn, criteria(turn)) for turn in history_questions]
    turns.append((question, current_filters))
    # Ignore stale adjustments before a change of category or a new explicit cap.
    start = 0
    category = None
    for i, (_, current) in enumerate(turns):
        if current["category"] and current["category"] != category:
            category = current["category"]
            start = i
    for i, (turn, current) in enumerate(turns[start:], start):
        adjustment = (
            change if i == len(turns) - 1
            else _budget_change(turn, current, deadline, has_history=i > 0)
        )
        if filters is None:
            filters = current.copy()
            if adjustment:
                filters.update(min=None, max=None, strict_max=False)
        else:
            for field in ("stores", "brands", "in_stock"):
                if current[field]:
                    filters[field] = current[field]
            if not adjustment and (current["min"] is not None or current["max"] is not None):
                filters.update((field, current[field]) for field in budget_fields)
        if adjustment:
            error = _apply_budget(filters, adjustment)
            if error and not any(later["max"] is not None for _, later in turns[i + 1:]):
                return filters, "", error
        topic.append(turn)
    # Keep older catalog constraints locally, without enlarging the RAG prompt.
    return filters, "\n".join(topic[-4:])[-4000:], None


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
    order = "-price" if filters["max"] is not None else "price"
    return qs.distinct().order_by(order, "pk")


def _catalog_subject(variants, subject):
    prefixes = CATALOG_SUBJECTS.get(subject)
    if prefixes:
        family = Q()
        for prefix in prefixes:
            family |= Q(product__name__istartswith=prefix)
        return variants.filter(family)
    if subject == "man hinh gaming":
        return variants.filter(product__name__icontains="gaming")
    return variants


def ranked_sources(
    rows,
    query_vector,
    question,
    product_ids,
    *,
    policy_only=False,
    product_limit=DEFAULT_CHAT_PRODUCTS,
):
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
    if product_limit > DEFAULT_CHAT_PRODUCTS and not policy_only:
        distinct_products = {}
        for _, row in ranked:
            if row["kind"] == "product":
                distinct_products.setdefault(row["ref"], row)
        if len(distinct_products) >= product_limit:
            return list(distinct_products.values())[:6]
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


def _coupon_lookup(question, can_view_coupon_codes):
    if not re.fullmatch(
        r"(?:(?:hien (?:tai )?)?(?:co|con|con co)|liet ke|cho (?:toi|minh) xem)"
        r" (?:nhung |cac )?(?:ma giam gia|ma uu dai|voucher|coupon)"
        r"(?: nao)?(?: (?:dang ap dung|con hieu luc))?(?: khong)?[.!?]?",
        question.strip(),
    ):
        return None

    coupons = available_coupons()
    label = "Kiểm tra ở bước thanh toán"
    if not can_view_coupon_codes:
        answer = (
            "Cửa hàng đang có mã giảm giá. Hãy đăng nhập để xem mã và kiểm tra điều kiện khi thanh toán."
            if coupons.exists()
            else "Hiện cửa hàng chưa có mã giảm giá đang trong thời gian áp dụng và còn lượt."
        )
        return _navigation(answer, "/checkout", label)

    active = list(coupons.prefetch_related("categories").order_by("ends_at", "pk")[:6])
    if not active:
        return _navigation(
            "Hiện cửa hàng chưa có mã giảm giá đang trong thời gian áp dụng và còn lượt.",
            "/checkout",
            label,
        )
    lines = []
    for coupon in active[:5]:
        card = coupon_card(coupon, {})
        terms = f"{card['benefit']}. {card['condition']}"
        if card["first_order_only"]:
            terms += ". Chỉ áp dụng cho đơn đầu tiên"
        lines.append(f"• {card['code']} — {terms}.")
    intro = "Một số mã giảm giá của cửa hàng" if len(active) > 5 else "Mã giảm giá của cửa hàng"
    answer = "\n".join(
        [
            intro,
            *lines,
            "Xem các mã áp dụng được cho giỏ hàng và tài khoản của bạn ở bước thanh toán.",
        ]
    )
    return _navigation(answer, "/checkout", label)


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
    balances = InventoryBalance.objects.select_related("warehouse__store").filter(
        warehouse__is_active=True, warehouse__store__is_active=True
    )
    if filters["stores"]:
        balances = balances.filter(warehouse__store_id__in=filters["stores"])
    prefetch_related_objects(
        variants, Prefetch("balances", queryset=balances, to_attr="chat_stock")
    )
    cards = []
    for variant in variants:
        stock_by_store = {}
        for balance in variant.chat_stock:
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


def _first_products(variants, limit=DEFAULT_CHAT_PRODUCTS):
    selected, seen = [], set()
    for variant in variants:
        if variant.product_id not in seen:
            selected.append(variant)
            seen.add(variant.product_id)
        if len(selected) == limit:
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


def _catalog_list(variants, filters, requested_count=None, *, descending=None):
    if descending is None:
        descending = filters["max"] is not None
    selected = _first_products(variants, requested_count or DEFAULT_CHAT_PRODUCTS)
    if not selected:
        answer = "Chưa tìm thấy mẫu trong danh mục theo điều kiện bạn hỏi."
    elif requested_count and len(selected) < requested_count:
        answer = f"Danh mục hiện có {len(selected)} mẫu theo điều kiện bạn hỏi."
    else:
        order = "giảm dần" if descending else "tăng dần"
        answer = f"Đây là {len(selected)} mẫu theo điều kiện bạn hỏi, sắp theo giá {order}."
    result = _navigation(answer, "/products", "Xem danh mục sản phẩm")
    return {**result, "mode": "lookup", "products": _product_cards(selected, filters)}


_NEAR_BUDGET = re.compile(
    r"\b(?:(?:gan|sat|gan sat|gan nhat|sat nhat|vua|het|toi uu|tan dung)"
    r" (?:voi |muc |voi muc |nhat voi )?(?:ngan sach|muc gia|tam gia|gia tran|han muc)"
    r"|(?:gia )?(?:cao|dat) nhat (?:trong|duoi|theo) (?:muc )?ngan sach"
    r"|sat tran|(?:gan|sat) \d+\s*(?:trieu|tr|m))\b"
)


def _budget_lookup(filters, search_question, requested_count):
    """Use live prices and branch balances, independent of the open detail page."""
    if filters["max"] is None:
        return _navigation("Bạn muốn chi tối đa bao nhiêu cho sản phẩm này?")
    if not filters["category"] and not filters["brands"]:
        return _navigation("Bạn muốn tìm loại thiết bị nào trong ngân sách này?")
    subject = next(
        (m[1] for turn in reversed(normalize(search_question).splitlines())
         if (m := re.search(rf"\b({ALIASES})\b", turn))),
        None,
    )
    variants = _catalog_subject(eligible(filters), subject)
    selected = _first_products(variants, requested_count or DEFAULT_CHAT_PRODUCTS)
    if not selected:
        return _no_catalog_matches(filters) if filters["category"] else _catalog_list([], filters)
    budget = f"{filters['max']:,.0f}".replace(",", ".")
    limit = "dưới" if filters["strict_max"] else "tối đa"
    location = ""
    if filters["stores"]:
        names = Store.objects.filter(pk__in=filters["stores"]).values_list("name", flat=True)
        location = " còn hàng tại " + ", ".join(names)
    elif filters["in_stock"]:
        location = " còn hàng"
    answer = (
        f"Với ngân sách {limit} {budget} đồng, đây là {len(selected)} mẫu{location} "
        "có giá gần mức trần nhất, xếp từ cao xuống thấp."
    )
    return {**_navigation(answer), "mode": "lookup", "products": _product_cards(selected, filters)}


def _price_lookup(question, filters, product_slug, requested_count=None):
    if not filters["category"] or filters["max"] is None:
        return None
    # A full match keeps extra requirements (e.g. weight or study use) on the advice path.
    match = re.fullmatch(
        rf"(?:(?:co|tim) )?({ALIASES})"
        r"(?: nao)? (?:gia )?(?:duoi|toi da|khong qua|ngan sach|tam|khoang) \d+(?:[.,]\d+)*\s*(?:trieu|tr|m|cu|vnd|dong|₫)"
        r"(?: con hang(?: (?:o|tai) (.+?))?)?"
        r"(?: khong)?[.!?]?",
        normalize(question).strip(),
    )
    if not match:
        return None
    if match[2]:
        stores = Store.objects.filter(pk__in=filters["stores"]).values_list("name", flat=True)
        if not any(match[2].removeprefix("chi nhanh ") in normalize(name) for name in stores):
            return None
    variants = _catalog_subject(eligible(filters, product_slug), match[1])
    return _catalog_list(variants, filters, requested_count)


def _extreme_price_lookup(
    question, filters, search_question, *, previous_models=False, requested_count=None
):
    q = normalize(question).strip()
    subject = None
    if previous_models:
        match = re.search(r"\bmau nao (?:gia )?(re|dat|cao|thap) nhat[.!?]?$", q)
    else:
        match = re.fullmatch(
            r"(?:(?:tim(?: giup toi)?|cho (?:toi|minh)(?: xem)?) )?"
            rf"(?:(?:mau|san pham|thiet bi) (?=(?:{ALIASES})\b))?"
            r"(?:(?P<subject>.+?)(?: nao)? )?(?:co )?(?:gia )?"
            r"(?P<order>re|dat|thap|cao) nhat(?: la (?:mau )?nao)?[.!?]?",
            q,
        )
        if not match:
            return None
        subject = match["subject"]
        if subject is None or (subject == "mau" and not requested_count):
            if not filters["category"]:
                return _navigation("Bạn muốn xem giá của loại thiết bị nào?")
            # Recover the product family from the most recent catalog subject in the topic.
            for turn in reversed(normalize(search_question).splitlines()[:-1]):
                previous_subject = re.search(rf"\b({ALIASES})\b", turn)
                if previous_subject:
                    subject = previous_subject[1]
                    break
        elif subject not in CATALOG_SUBJECTS and subject not in GENERIC_SUBJECTS:
            return None
        if subject in CATALOG_SUBJECTS and not filters["category"]:
            return _catalog_list(ProductVariant.objects.none(), filters, requested_count)
    if not match:
        return None
    highest = (match[1] if previous_models else match["order"]) in ("dat", "cao")

    variants = _catalog_subject(eligible(filters), subject)
    variants = variants.order_by("-price" if highest else "price", "pk")
    if requested_count:
        return _catalog_list(variants, filters, requested_count, descending=highest)

    selected = variants.first()
    extreme = "cao nhất" if highest else "thấp nhất"
    if selected:
        scope = "các mẫu vừa giới thiệu" if previous_models else "danh mục theo yêu cầu của bạn"
        answer = f"{selected.product.name} có giá {extreme} trong {scope}."
    else:
        answer = f"Chưa tìm thấy mẫu phù hợp để xác định giá {extreme}."
    result = _navigation(answer, "/products", "Xem danh mục sản phẩm")
    cards = _product_cards([selected], filters) if selected else []
    return {**result, "mode": "lookup", "products": cards}


def _catalog_fallback(filters, question, product_slug, policy_only, code, requested_count=None):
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
    selected = _first_products(variants, requested_count or DEFAULT_CHAT_PRODUCTS)
    if not selected:
        result["answer"] += (
            "Chưa tìm thấy sản phẩm theo các điều kiện lọc đã nhận diện. "
            "Bạn có thể đổi ngân sách, hãng hoặc chi nhánh để tìm lại."
        )
        return result
    result["products"] = _product_cards(selected, filters)
    order = "giảm dần" if filters["max"] is not None else "tăng dần"
    result["answer"] += (
        f"Dưới đây là kết quả lọc cơ bản từ danh mục, sắp theo giá {order}. "
        "Đây chưa phải đánh giá mức phù hợp với nhu cầu sử dụng."
    )
    if requested_count and len(selected) < requested_count:
        result["answer"] += f" Tìm được {len(selected)} mẫu theo các điều kiện lọc đã nhận diện."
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


def _capacity_lookup(question, filters, product_slug, requested_count=None):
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
        if len(selected) == (requested_count or DEFAULT_CHAT_PRODUCTS):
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
        "version": 4,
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


def consult(
    question,
    history=None,
    product_slug="",
    previous_product_ids=None,
    *,
    can_view_coupon_codes=False,
):
    deadline = time.monotonic() + settings.GEMINI_REQUEST_BUDGET_SECONDS
    if not ready():
        raise BusinessError("Chức năng tư vấn AI chưa được bật.", "AI_NOT_CONFIGURED", 503)
    q = normalize(question)
    coupon_lookup = _coupon_lookup(q, can_view_coupon_codes)
    if coupon_lookup is not None:
        return coupon_lookup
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
    requested_count, list_subject = _requested_products(question)
    if requested_count is not None and not 1 <= requested_count <= MAX_CHAT_PRODUCTS:
        return _navigation(
            f"Bạn có thể yêu cầu từ 1 đến {MAX_CHAT_PRODUCTS} mẫu mỗi lần. "
            "Hãy chọn số lượng hoặc thu hẹp theo loại sản phẩm.",
            "/products",
            "Xem danh mục sản phẩm",
        )
    product_limit = requested_count or DEFAULT_CHAT_PRODUCTS
    current_filters = criteria(question)
    change = _budget_change(question, current_filters, deadline, has_history=bool(history))
    near_budget = bool(_NEAR_BUDGET.search(q))
    refines_filters = bool(
        history and not current_filters["category"] and (
            current_filters["stores"] or current_filters["brands"] or current_filters["in_stock"]
            or current_filters["max"] is not None
        )
    )
    price_followup = bool(
        history and re.search(
            r"\b(?:ngan sach (?:do|nay|cu|vua|tren|cua toi)|muc gia (?:do|nay|tren)"
            r"|(?:gia )?(?:cao|dat|thap|re) nhat|sat tran|re hon|dat hon)\b", q
        )
    )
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
        change is not None
        or near_budget
        or price_followup
        or refines_filters
        or bool(
            re.match(
                r"^(con |vay |so sanh |cai nao|mau nao|loai nao|co mau|re hon|tot hon|"
                r"(?:gia )?(?:re|dat|cao|thap) nhat\b|"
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
            for item in (history or [])[-6:]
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
        if followup and (not previous_models or near_budget)
        else []
    )
    filters, search_question, error = _followup_context(
        question, current_filters, history_questions, deadline, change
    )
    if error:
        return _navigation(error)
    if change is not None:
        if filters["max"] is None or not filters["category"]:
            return _navigation("Bạn đang tìm loại thiết bị nào và ngân sách ban đầu là bao nhiêu?")
        product_slug = ""
    if near_budget or (history_questions and filters["category"] and followup):
        product_slug = ""
    if previous_models:
        filters = {**filters, "variant_ids": list(dict.fromkeys(previous_product_ids))}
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
    # Simple budget edits should not depend on which documents Gemini retrieves.
    # Keep use-case and specification questions on the advice path.
    needs_advice = re.search(
        r"\b(?:ram|ssd|pin|nhe|gaming|choi game|van phong|lap trinh|do hoa|"
        r"giai thich|so sanh|ly do|hoc tap|sinh vien|ghi chu|tot hon|bao hanh)\b",
        normalize(search_question),
    )
    if (near_budget and not needs_advice) or (
        not previous_models and not needs_advice and filters["max"] is not None
        and (change or (history_questions and refines_filters))
        and not re.search(r"\b(?:re|thap) (?:nhat|hon)\b", q)
    ):
        return _budget_lookup(filters, search_question, requested_count)
    # The ORM already applies matched brands. Strip them only for parsing the
    # catalog command, never from the question sent to the advice provider.
    if filters["brands"] and not previous_models:
        for brand in Brand.objects.filter(pk__in=filters["brands"]):
            name = normalize(brand.name).split(" chinh hang")[0].strip()
            list_subject = re.sub(rf"\b{re.escape(name)}\b", "", normalize(list_subject))
        list_subject = " ".join(list_subject.split())
    if requested_count and not previous_models:
        product_slug = ""
        if list_subject.rstrip(".!?") in GENERIC_SUBJECTS:
            return _catalog_list(eligible(filters), filters, requested_count)
        subject = list_subject.rstrip(".!?")
        if filters["category"] and subject in CATALOG_SUBJECTS:
            variants = _catalog_subject(eligible(filters), subject)
            return _catalog_list(variants, filters, requested_count)
    lookup_question = list_subject if requested_count and not history_questions else search_question
    lookup = (
        _extreme_price_lookup(
            list_subject,
            filters,
            search_question,
            previous_models=previous_models,
            requested_count=requested_count,
        )
        or _price_lookup(lookup_question, filters, product_slug, requested_count)
        or _capacity_lookup(lookup_question, filters, product_slug, requested_count)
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
    pause_key = _provider_pause_key()

    def fallback(error):
        if error.detail.code not in ("AI_PROVIDER_UNAVAILABLE", "AI_QUOTA_EXCEEDED"):
            raise error
        cache.set(pause_key, error.detail.code, timeout=30)
        return _catalog_fallback(
            filters, search_question, product_slug, policy_only, error.detail.code, requested_count
        )

    paused = cache.get(pause_key)
    if paused:
        return _catalog_fallback(
            filters, search_question, product_slug, policy_only, paused, requested_count
        )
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
        product_limit=product_limit,
    )
    source_products = {s["ref"] for s in sources if s["kind"] == "product"}
    matching_variants = [v for v in variants if v.product_id in source_products]
    candidates = (
        _first_products(matching_variants, limit=8)
        if product_limit > DEFAULT_CHAT_PRODUCTS
        else matching_variants[:8]
    )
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
            "closest_budget_first": filters["max"] is not None,
            "budget_applied": filters["min"] is not None or filters["max"] is not None,
            "branch_applied": bool(filters["stores"]),
            "brand_applied": bool(filters["brands"]),
            "branch_names": list(
                Store.objects.filter(pk__in=filters["stores"]).values_list("name", flat=True)
            ),
            "price_and_stock_rendered_by_backend": True,
            "no_matching_products": not candidates,
            "product_limit": product_limit,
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
            or len(ids) > product_limit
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
