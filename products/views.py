import json
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from core.system_settings import get_page_size
from growth_center.seo import build_canonical_url

from . import cart
from .catalogue import visible_products
from .forms import CheckoutForm
from .models import ExcelDashboard, Order, OrderItem, WordPressTheme
from .order_email import send_order_notifications


def _query(request):
    return (request.GET.get('q') or '').strip()


def _offset(request):
    try:
        return max(0, int(request.GET.get('offset', 0)))
    except (TypeError, ValueError):
        return 0


def _batch(request, model, kind):
    queryset = visible_products(model, _query(request), request.user)
    offset = _offset(request)
    products = list(queryset[offset:offset + get_page_size()])
    html = ''.join(
        render_to_string(
            'products/partials/card.html',
            {'product': product, 'kind': kind},
            request=request,
        )
        for product in products
    )
    next_offset = offset + len(products)
    return JsonResponse({
        'html': html,
        'next_offset': next_offset,
        'has_more': queryset.count() > next_offset,
    })


def wordpress_more(request):
    return _batch(request, WordPressTheme, 'wordpress')


def excel_more(request):
    return _batch(request, ExcelDashboard, 'excel')


def wordpress_detail(request, slug):
    product = get_object_or_404(
        visible_products(WordPressTheme, '', request.user),
        slug=slug,
    )
    return render(request, 'products/detail.html', {
        'product': product,
        'kind': 'wordpress',
        'canonical_url': build_canonical_url(request, product.get_absolute_url()),
    })


def excel_detail(request, slug):
    product = get_object_or_404(
        visible_products(ExcelDashboard, '', request.user),
        slug=slug,
    )
    return render(request, 'products/detail.html', {
        'product': product,
        'kind': 'excel',
        'canonical_url': build_canonical_url(request, product.get_absolute_url()),
    })


def _safe_extension(product):
    return Path(product.download_file.name).suffix.lower()


def _serve_product_file(request, product):
    if not product.download_file:
        raise Http404('This product has no downloadable file.')
    file_path = Path(product.download_file.storage.path(product.download_file.name)).resolve()
    private_root = Path(settings.PRODUCT_PRIVATE_ROOT).resolve()
    if private_root not in file_path.parents or not file_path.is_file():
        raise Http404('The requested file is unavailable.')
    download = product.download_file.open('rb')
    filename = f'{product.slug}{_safe_extension(product)}'
    return FileResponse(download, as_attachment=True, filename=filename)


@staff_member_required
def download_wordpress(request, pk):
    product = get_object_or_404(WordPressTheme, pk=pk)
    return _serve_product_file(request, product)


@staff_member_required
def download_excel(request, pk):
    product = get_object_or_404(ExcelDashboard, pk=pk)
    return _serve_product_file(request, product)


def quick_preview(request, model, pk):
    product = get_object_or_404(visible_products(model, '', request.user), pk=pk)
    payload = json.loads(product.preview_data_json)
    return JsonResponse(payload)


def wordpress_preview(request, pk):
    return quick_preview(request, WordPressTheme, pk)


def excel_preview(request, pk):
    return quick_preview(request, ExcelDashboard, pk)


@require_POST
def cart_add(request):
    kind = request.POST.get('kind', '')
    model = cart.get_product_model(kind)
    if model is None:
        messages.error(request, 'That product is not available for purchase.')
        return redirect('home')

    try:
        product_id = int(request.POST.get('product_id', 0))
    except (TypeError, ValueError):
        product_id = 0
    product = model.objects.filter(pk=product_id, is_active=True).first()
    if product is None:
        messages.error(request, 'That product is no longer available.')
        return redirect('home')

    try:
        quantity = int(request.POST.get('quantity', 1))
    except (TypeError, ValueError):
        quantity = 1
    cart.add_item(request, product, kind, quantity)
    messages.success(request, f'{product.title} added to your cart.')

    if request.POST.get('next') == 'checkout':
        return redirect('checkout')
    return redirect('cart')


@require_POST
def cart_update(request):
    key = request.POST.get('key', '')
    if cart.update_item(request, key, request.POST.get('quantity', 1)):
        messages.info(request, 'Cart quantity updated.')
    else:
        messages.error(request, 'That cart item could not be updated.')
    return redirect('cart')


@require_POST
def cart_remove(request):
    key = request.POST.get('key', '')
    if cart.remove_item(request, key):
        messages.info(request, 'Item removed from your cart.')
    else:
        messages.error(request, 'That cart item could not be found.')
    return redirect('cart')


def cart_view(request):
    lines = cart.get_cart_lines(request)
    return render(request, 'products/cart.html', {
        'lines': lines,
        'cart_count': cart.get_cart_count(request),
        'cart_total': cart.lines_total(lines),
    })


def checkout(request):
    lines = cart.get_cart_lines(request)
    if not lines:
        messages.error(request, 'Add a theme or dashboard to your cart before checkout.')
        return redirect('cart')

    initial = {}
    if request.user.is_authenticated:
        initial = {
            'full_name': request.user.get_full_name() or request.user.username,
            'email': request.user.email,
        }

    if request.method == 'POST':
        form = CheckoutForm(request.POST)
        if form.is_valid():
            total = cart.lines_total(lines)
            with transaction.atomic():
                order = Order.objects.create(
                    user=request.user if request.user.is_authenticated else None,
                    full_name=form.cleaned_data['full_name'],
                    email=form.cleaned_data['email'],
                    phone=form.cleaned_data['phone'],
                    notes=form.cleaned_data['notes'],
                    total=total,
                )
                OrderItem.objects.bulk_create([
                    OrderItem(
                        order=order,
                        product_title=line['product'].title,
                        product_slug=line['product'].slug,
                        product_kind=line['kind'],
                        unit_price=line['unit_price'],
                        quantity=line['quantity'],
                    )
                    for line in lines
                ])
            delivery = send_order_notifications(order, request)
            cart.clear_cart(request)
            if delivery['owner'] and delivery['customer']:
                messages.success(request, 'Order placed. Our team will call you shortly to set up your project.')
            else:
                messages.warning(
                    request,
                    'Order placed. Email confirmation is delayed, but our team will call you shortly.',
                )
            return redirect('checkout_success', reference=order.reference)
    else:
        form = CheckoutForm(initial=initial)

    return render(request, 'products/checkout.html', {
        'form': form,
        'lines': lines,
        'cart_total': cart.lines_total(lines),
    })


def checkout_success(request, reference):
    order = get_object_or_404(Order, reference=reference)
    return render(request, 'products/checkout_success.html', {'order': order})
