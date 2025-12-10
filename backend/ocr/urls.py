from django.urls import path
from .views import (
    ocr_upload,
    ocr_openai_upload,
    openai_menu_site,
    save_openai_site,
    view_menu_site,
    login_or_register,
    stripe_checkout,
    checkout_success_page,
    checkout_cancel_page,
    list_user_sites,
    business_meta_lookup,
    business_images_lookup,
)

urlpatterns = [
    path("", ocr_upload, name="ocr_upload"),
    path("openai/", ocr_openai_upload, name="ocr_openai_upload"),
    path("openai/site/", openai_menu_site, name="openai_menu_site"),
    path("site/openai/save/", save_openai_site, name="save_openai_site"),
    path("site/<slug:slug>/", view_menu_site, name="view_menu_site"),
    path("auth/login/", login_or_register, name="auth_login"),
    path("stripe/checkout/", stripe_checkout, name="stripe_checkout"),
    path("site/success/", checkout_success_page, name="checkout_success"),
    path("site/cancel/", checkout_cancel_page, name="checkout_cancel"),
    path("sites/list/", list_user_sites, name="list_user_sites"),
    path("business/meta/", business_meta_lookup, name="business_meta_lookup"),
    path("business/images/", business_images_lookup, name="business_images_lookup"),
]







