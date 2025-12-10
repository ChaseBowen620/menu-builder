from __future__ import annotations

import secrets
from django.conf import settings
from django.db import models


def _generate_slug() -> str:
    # 10 url-safe chars (~60 bits)
    return secrets.token_urlsafe(8).replace("_", "-")


class MenuSite(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="menu_sites",
    )
    slug = models.SlugField(max_length=40, unique=True, default=_generate_slug)
    html = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"MenuSite<{self.slug}>"











