"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from core import views
from growth_center.conversion_views import analytics_conversion
from growth_center.views import analytics_beacon, robots_txt, sitemap_view
from products import views as product_views

handler404 = 'core.views.custom_404'

urlpatterns = [
    path('robots.txt', robots_txt, name='robots_txt'),
    path('sitemap.xml', sitemap_view, name='sitemap'),
    path('analytics/beacon/', analytics_beacon, name='analytics_beacon'),
    path('conversion/beacon/', analytics_conversion, name='analytics_conversion'),
    path('admin/', admin.site.urls),
    path('', views.home, name='home'),
    path('support/', views.support, name='support'),
    path('accounts/', include('core.auth_urls')),
    path('email/', include('growth_center.email_tracking_urls')),
    path('products/', include('products.urls')),
    path('cart/', product_views.cart_view, name='cart'),
    path('cart/add/', product_views.cart_add, name='cart_add'),
    path('cart/update/', product_views.cart_update, name='cart_update'),
    path('cart/remove/', product_views.cart_remove, name='cart_remove'),
    path('checkout/', product_views.checkout, name='checkout'),
    path('checkout/success/<uuid:reference>/', product_views.checkout_success, name='checkout_success'),
    path('privacy-policy/', views.policy, {'slug': 'privacy-policy'}, name='privacy_policy'),
    path('terms-conditions/', views.policy, {'slug': 'terms-conditions'}, name='terms_conditions'),
    path('refund-cancellation-policy/', views.policy, {'slug': 'refund-cancellation-policy'}, name='refund_cancellation_policy'),
    path('shipping-delivery-policy/', views.policy, {'slug': 'shipping-delivery-policy'}, name='shipping_delivery_policy'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
