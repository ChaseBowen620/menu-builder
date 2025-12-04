from django.urls import path
from .views import (
    ocr_upload,
    ocr_openai_upload,
    openai_menu_site,
    save_openai_site,
    view_menu_site,
    login_or_register,
)

urlpatterns = [
    path("", ocr_upload, name="ocr_upload"),
    path("openai/", ocr_openai_upload, name="ocr_openai_upload"),
    path("openai/site/", openai_menu_site, name="openai_menu_site"),
    path("site/openai/save/", save_openai_site, name="save_openai_site"),
    path("site/<slug:slug>/", view_menu_site, name="view_menu_site"),
    path("auth/login/", login_or_register, name="auth_login"),
]







