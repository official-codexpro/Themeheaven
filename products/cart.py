from decimal import Decimal

CART_SESSION_KEY = 'themehaven_cart'
MAX_QUANTITY = 10

PRODUCT_MODELS = {}


def _register_models():
    if not PRODUCT_MODELS:
        from .models import ExcelDashboard, WordPressTheme

        PRODUCT_MODELS.update({
            'wordpress': WordPressTheme,
            'excel': ExcelDashboard,
        })


def _cart_key(kind, product_id):
    return f'{kind}:{product_id}'


def get_cart(request):
    session = getattr(request, 'session', None)
    if session is None:
        return {}
    return session.get(CART_SESSION_KEY, {})


def save_cart(request, cart):
    session = getattr(request, 'session', None)
    if session is None:
        return
    session[CART_SESSION_KEY] = cart
    session.modified = True


def get_cart_lines(request):
    _register_models()
    lines = []
    for key, entry in get_cart(request).items():
        model = PRODUCT_MODELS.get(entry.get('kind'))
        if model is None:
            continue
        try:
            product = model.objects.get(pk=int(entry.get('id', 0)), is_active=True)
            quantity = max(1, min(int(entry.get('qty', 1)), MAX_QUANTITY))
        except (model.DoesNotExist, TypeError, ValueError):
            continue
        unit_price = product.sale_price if product.has_sale else product.price
        lines.append({
            'key': key,
            'product': product,
            'kind': entry['kind'],
            'quantity': quantity,
            'unit_price': unit_price,
            'line_total': unit_price * quantity,
        })
    return lines


def get_product_model(kind):
    _register_models()
    return PRODUCT_MODELS.get(kind)


def get_cart_count(request):
    return sum(line['quantity'] for line in get_cart_lines(request))


def lines_total(lines):
    return sum((line['line_total'] for line in lines), Decimal('0'))


def get_cart_total(request):
    return lines_total(get_cart_lines(request))


def add_item(request, product, kind, quantity=1):
    cart = get_cart(request)
    key = _cart_key(kind, product.pk)
    entry = cart.get(key, {'kind': kind, 'id': product.pk, 'qty': 0})
    try:
        entry['qty'] = max(1, min(int(entry.get('qty', 0)) + int(quantity), MAX_QUANTITY))
    except (TypeError, ValueError):
        entry['qty'] = 1
    cart[key] = entry
    save_cart(request, cart)


def update_item(request, key, quantity):
    cart = get_cart(request)
    if key not in cart:
        return False
    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        return False
    if quantity < 1:
        cart.pop(key, None)
    else:
        cart[key]['qty'] = min(quantity, MAX_QUANTITY)
    save_cart(request, cart)
    return True


def remove_item(request, key):
    cart = get_cart(request)
    if key not in cart:
        return False
    cart.pop(key)
    save_cart(request, cart)
    return True


def clear_cart(request):
    session = getattr(request, 'session', None)
    if session is None:
        return
    session.pop(CART_SESSION_KEY, None)
    session.modified = True
