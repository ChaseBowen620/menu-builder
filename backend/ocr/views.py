import io
import os
import base64
import subprocess
import tempfile
from typing import List, Any, Dict, Optional

from django.http import JsonResponse, HttpRequest, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth import get_user_model, authenticate
from django.db import transaction
from django.urls import reverse

from .models import MenuSite
import json

try:
    from openai import OpenAI  # type: ignore
except Exception:
    OpenAI = None  # type: ignore

try:
    from PIL import Image  # type: ignore
except Exception:  # pragma: no cover
    Image = None


def _tesseract_available() -> bool:
    try:
        subprocess.run(["tesseract", "-v"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return Image is not None
    except Exception:
        return False


def _run_tesseract(image: "Image.Image") -> Dict[str, List[Any]]:
    # Call tesseract CLI to get TSV (word-level) on stdout
    with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as tmp_in:
        image.save(tmp_in.name, format="PNG")
        cmd = ["tesseract", tmp_in.name, "stdout", "-l", "eng", "--dpi", "300", "tsv"]
        proc = subprocess.run(cmd, check=True, capture_output=True, text=True)
        lines = proc.stdout.splitlines()
    # Parse TSV header
    if not lines:
        return {"text": [], "conf": [], "left": [], "top": [], "width": [], "height": []}
    header = lines[0].split("\t")
    col_idx = {name: i for i, name in enumerate(header)}
    out: Dict[str, List[Any]] = {"text": [], "conf": [], "left": [], "top": [], "width": [], "height": []}
    for row in lines[1:]:
        parts = row.split("\t")
        if len(parts) != len(header):
            continue
        # level 5 corresponds to words
        try:
            level = int(parts[col_idx.get("level", -1)])
        except Exception:
            level = 5
        text = (parts[col_idx.get("text", -1)] or "").strip() if col_idx.get("text", -1) != -1 else ""
        conf_str = parts[col_idx.get("conf", -1)] if col_idx.get("conf", -1) != -1 else "-1"
        try:
            conf = float(conf_str)
        except Exception:
            conf = -1.0
        if level == 5 and text and conf >= 0:
            def _ival(name: str) -> int:
                try:
                    return int(parts[col_idx[name]])
                except Exception:
                    return 0
            out["text"].append(text)
            out["conf"].append(conf)
            out["left"].append(_ival("left"))
            out["top"].append(_ival("top"))
            out["width"].append(_ival("width"))
            out["height"].append(_ival("height"))
    return out


@csrf_exempt
def ocr_upload(request: HttpRequest):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)

    if "image" not in request.FILES:
        return JsonResponse({"detail": "No image provided"}, status=400)

    if not _tesseract_available():
        return JsonResponse({"detail": "Tesseract not installed"}, status=500)

    image_file = request.FILES["image"]
    try:
        image_bytes = image_file.read()
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")

        data = _run_tesseract(image)
        # Build detections in a shape similar to EasyOCR: bbox, text, confidence
        detections = []
        lines: List[str] = []
        n = len(data.get("text", []))
        for i in range(n):
            text = (data["text"][i] or "").strip()
            if not text:
                continue
            conf_raw = data.get("conf", [])[i]
            try:
                conf = float(conf_raw) if conf_raw is not None else 0.0
            except Exception:
                conf = 0.0
            x = int(data.get("left", [0])[i] or 0)
            y = int(data.get("top", [0])[i] or 0)
            w = int(data.get("width", [0])[i] or 0)
            h = int(data.get("height", [0])[i] or 0)
            # Represent bbox as list of 4 corner points similar to EasyOCR's polygon bbox
            bbox = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
            detections.append({"box": bbox, "text": text, "confidence": conf})
            lines.append(text)

        return JsonResponse({"lines": lines, "detections": detections})
    except Exception as exc:
        return JsonResponse({"detail": f"OCR error: {exc}"}, status=500)

@csrf_exempt
def ocr_openai_upload(request: HttpRequest):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if "image" not in request.FILES:
        return JsonResponse({"detail": "No image provided"}, status=400)
    if OpenAI is None:
        return JsonResponse({"detail": "OpenAI SDK not installed"}, status=500)
    api_key = os.environ.get("OPENAI_API_KEY")
    model = os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini")
    if not api_key:
        return JsonResponse({"detail": "OPENAI_API_KEY not configured"}, status=500)
    try:
        image_bytes = request.FILES["image"].read()
        b64 = base64.b64encode(image_bytes).decode("utf-8")
        data_url = f"data:image/jpeg;base64,{b64}"
        client = OpenAI(api_key=api_key)
        prompt = (
            "Extract all legible text from this menu image. "
            "Return a strict JSON object with a single key 'lines' whose value is an array of strings. "
            "Do not include any additional commentary."
        )
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
                    ],
                }
            ],
            temperature=0,
        )
        text = (resp.choices[0].message.content or "").strip()
        lines: List[str]
        try:
            import json
            parsed = json.loads(text)
            lines = [str(x) for x in (parsed.get("lines") or [])]
        except Exception:
            # Fallback: split by lines if model didn't return JSON
            lines = [s.strip() for s in text.splitlines() if s.strip()]
        return JsonResponse({"lines": lines, "detections": []})
    except Exception as exc:
        return JsonResponse({"detail": f"OpenAI OCR error: {exc}"}, status=500)

def _openai_client() -> Optional["OpenAI"]:
    if OpenAI is None:
        return None
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    return OpenAI(api_key=api_key)

def _openai_extract_lines_from_image(image_bytes: bytes) -> List[str]:
    client = _openai_client()
    model = os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini")
    if client is None:
        raise RuntimeError("OpenAI not configured")
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    data_url = f"data:image/jpeg;base64,{b64}"
    prompt = (
        "Extract all legible text from this restaurant menu image. "
        "Return a strict JSON with key 'lines' as array of strings."
    )
    resp = client.chat.completions.create(
        model=model,
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
            ],
        }],
        temperature=0,
    )
    text = (resp.choices[0].message.content or "").strip()
    try:
        parsed = json.loads(text)
        return [str(x) for x in (parsed.get("lines") or [])]
    except Exception:
        return [s.strip() for s in text.splitlines() if s.strip()]

def _openai_extract_menu_items_from_lines(lines: List[str]) -> List[Dict[str, Any]]:
    client = _openai_client()
    model = os.environ.get("OPENAI_TEXT_MODEL", os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini"))
    if client is None:
        raise RuntimeError("OpenAI not configured")
    import json
    instruction = (
        "From these menu text lines, extract distinct menu items. "
        "Return STRICT JSON with key 'items' as an array of objects with: "
        "name (string), price (number if available, else null), calories (number if available, else null). "
        "Do not include any commentary. Use USD format for price if present, but output numeric price only."
    )
    payload = json.dumps({"lines": lines})
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": f"{instruction}\n\nLINES JSON:\n{payload}"}],
        temperature=0,
    )
    content = (resp.choices[0].message.content or "").strip()
    try:
        parsed = json.loads(content)
        items = parsed.get("items") or []
    except Exception:
        # Fallback heuristic: treat each line as an item name only
        items = [{"name": l, "price": None, "calories": None} for l in lines]
    # Normalize and add auto-incrementing id
    normalized: List[Dict[str, Any]] = []
    next_id = 1
    for it in items:
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        price_val = it.get("price")
        try:
            price = float(price_val) if price_val is not None else None
        except Exception:
            price = None
        cal_val = it.get("calories")
        try:
            calories = int(cal_val) if cal_val is not None else None
        except Exception:
            calories = None
        normalized.append({"id": next_id, "name": name, "price": price, "calories": calories})
        next_id += 1
    return normalized

def _openai_extract_catalog_from_lines(lines: List[str]) -> Dict[str, Any]:
    """
    Build a hierarchical catalog with categories and items:
    {
      "categories": [
        { "name": "Entrees", "items": [ { "name": "...", "price": 12.5, "description": "...", "calories": 450 } ] }
      ]
    }
    """
    client = _openai_client()
    model = os.environ.get("OPENAI_TEXT_MODEL", os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini"))
    if client is None:
        raise RuntimeError("OpenAI not configured")
    instruction = (
        "You are given raw OCR lines from a restaurant menu. "
        "Group items under appropriate category names (e.g., Breakfast, Lunch, Dinner, Entrees, Appetizers, Sides, Desserts, Beverages). "
        "Infer categories from headings and context even if implicit. "
        "For each item, extract: name (string), price (number if present else null), description (string or null), calories (integer if present else null). "
        "Descriptions may come from adjacent lines below the item name. "
        "Return STRICT JSON ONLY with the following EXACT structure:\n"
        "{\n"
        '  "categories": [\n'
        '    {\n'
        '      "name": "Category Name",\n'
        '      "items": [\n'
        '        {"name": "Item", "price": 9.99, "description": "Text or null", "calories": 450}\n'
        "      ]\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "Rules:\n"
        "- price must be numeric (e.g., 12.5) or null; do not include currency symbols in the value.\n"
        "- calories must be integer or null.\n"
        "- If an item appears without an obvious category, use a best-fit generic category like 'Entrees' or 'Menu'.\n"
        "- Do not include any commentary or extra keys.\n"
    )
    payload = json.dumps({"lines": lines})
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": f"{instruction}\n\nLINES JSON:\n{payload}"}],
            temperature=0,
            response_format={"type": "json_object"},
        )
    except Exception:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": f"{instruction}\n\nLINES JSON:\n{payload}"}],
            temperature=0,
        )
    content = (resp.choices[0].message.content or "").strip()
    try:
        parsed = json.loads(content)
        categories = parsed.get("categories") or []
    except Exception:
        flat = _openai_extract_menu_items_from_lines(lines)
        categories = [{"name": "Menu", "items": [
            {"name": i["name"], "price": i.get("price"), "description": None, "calories": i.get("calories")}
            for i in flat
        ]}]
    norm_categories: List[Dict[str, Any]] = []
    for cat in categories:
        cname = str((cat or {}).get("name") or "Menu").strip() or "Menu"
        nitems: List[Dict[str, Any]] = []
        for it in (cat or {}).get("items") or []:
            name = str((it or {}).get("name") or "").strip()
            if not name:
                continue
            price_val = (it or {}).get("price")
            try:
                price = float(price_val) if price_val is not None else None
            except Exception:
                price = None
            calories_val = (it or {}).get("calories")
            try:
                calories = int(calories_val) if calories_val is not None else None
            except Exception:
                calories = None
            desc_val = (it or {}).get("description")
            description = None if desc_val is None else str(desc_val)
            nitems.append({"name": name, "price": price, "description": description, "calories": calories})
        if nitems:
            norm_categories.append({"name": cname, "items": nitems})
    if not norm_categories:
        norm_categories = [{"name": "Menu", "items": []}]
    return {"categories": norm_categories}
def _render_menu_html(items: List[Dict[str, Any]]) -> str:
    # Very simple, self-contained HTML/CSS
    def fmt_price(p: Optional[float]) -> str:
        return f"${p:0.2f}" if isinstance(p, (int, float)) else "-"
    def fmt_cal(c: Optional[int]) -> str:
        return f"{c} kcal" if isinstance(c, int) else "-"
    blocks = []
    for it in items:
        blocks.append(
            f'<div class="card">'
            f'  <div class="title"><span class="id">#{it["id"]}</span> {it["name"]}</div>'
            f'  <div class="meta"><span>{fmt_price(it.get("price"))}</span><span>{fmt_cal(it.get("calories"))}</span></div>'
            f'</div>'
        )
    cards = "\n".join(blocks)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Menu</title>
  <style>
    :root {{ --bg:#0d1117; --fg:#e6edf3; --muted:#8b949e; --card:#161b22; --acc:#2f81f7; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--fg); }}
    header {{ padding: 16px 20px; border-bottom: 1px solid #21262d; position: sticky; top:0; background: var(--bg); }}
    h1 {{ margin:0; font-size: 20px; }}
    .grid {{ display: grid; gap: 12px; padding: 16px; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); }}
    .card {{ background: var(--card); border: 1px solid #30363d; border-radius: 10px; padding: 12px; }}
    .title {{ font-weight: 700; margin-bottom: 8px; line-height: 1.3; }}
    .id {{ color: var(--acc); margin-right: 6px; }}
    .meta {{ display:flex; gap: 12px; color: var(--muted); font-size: 14px; }}
    footer {{ padding: 16px; color: var(--muted); text-align:center; border-top: 1px solid #21262d; }}
  </style>
</head>
<body>
  <header><h1>Menu</h1></header>
  <main class="grid">
    {cards}
  </main>
  <footer>Generated by backend</footer>
</body>
</html>"""

def _render_catalog_html(catalog: Dict[str, Any]) -> str:
    def fmt_price(p: Optional[float]) -> str:
        return f"${p:0.2f}" if isinstance(p, (int, float)) else "-"
    def fmt_cal(c: Optional[int]) -> str:
        return f"{c} kcal" if isinstance(c, int) else "-"
    sections: List[str] = []
    for cat in catalog.get("categories", []):
        cname = str(cat.get("name") or "Menu")
        cards: List[str] = []
        for it in (cat.get("items") or []):
            cards.append(
                f'<div class="card">'
                f'  <div class="title">{it.get("name")}</div>'
                f'  <div class="desc">{(it.get("description") or "")}</div>'
                f'  <div class="meta"><span>{fmt_price(it.get("price"))}</span><span>{fmt_cal(it.get("calories"))}</span></div>'
                f'</div>'
            )
        sections.append(
            f'<section class="section">'
            f'  <h2>{cname}</h2>'
            f'  <div class="grid">{"".join(cards)}</div>'
            f'</section>'
        )
    body = "\n".join(sections)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Menu</title>
  <style>
    :root {{ --bg:#0d1117; --fg:#e6edf3; --muted:#8b949e; --card:#161b22; --acc:#2f81f7; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--fg); }}
    header {{ padding: 16px 20px; border-bottom: 1px solid #21262d; position: sticky; top:0; background: var(--bg); }}
    h1 {{ margin:0; font-size: 20px; }}
    h2 {{ margin: 16px 16px 8px; font-size: 18px; }}
    .section {{ padding-bottom: 8px; }}
    .grid {{ display: grid; gap: 12px; padding: 8px 16px 16px; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); }}
    .card {{ background: var(--card); border: 1px solid #30363d; border-radius: 10px; padding: 12px; }}
    .title {{ font-weight: 700; margin-bottom: 6px; line-height: 1.3; }}
    .desc {{ color: var(--muted); font-size: 14px; margin-bottom: 8px; min-height: 18px; }}
    .meta {{ display:flex; gap: 12px; color: var(--muted); font-size: 14px; }}
    footer {{ padding: 16px; color: var(--muted); text-align:center; border-top: 1px solid #21262d; }}
  </style>
</head>
<body>
  <header><h1>Menu</h1></header>
  <main>
    {body}
  </main>
  <footer>Generated by backend</footer>
</body>
</html>"""
@csrf_exempt
def openai_menu_site(request: HttpRequest):
    if request.method == "GET":
        form_html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Generate Menu Site</title>
  <style>
    body { font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 24px; }
    .card { max-width: 720px; margin: 0 auto; padding: 16px; border: 1px solid #ddd; border-radius: 10px; }
    h1 { margin-top: 0; }
    label { display:block; margin: 12px 0 6px; font-weight: 600; }
    textarea { width: 100%; min-height: 120px; }
    .row { display:flex; gap: 12px; align-items:center; }
    .muted { color:#666; font-size: 14px; }
    button { padding: 10px 16px; border: 0; background:#2f81f7; color:white; border-radius: 8px; cursor: pointer; }
  </style>
</head>
<body>
  <div class="card">
    <h1>Generate Menu Site</h1>
    <p class="muted">Upload an image OR paste text lines. Submitting will return a rendered HTML page.</p>
    <form action="" method="post" enctype="multipart/form-data">
      <label for="image">Image</label>
      <input type="file" id="image" name="image" accept="image/*" />
      <div class="muted">If you provide an image, we will OCR with OpenAI Vision.</div>
      <label for="lines">Or paste lines (one per line)</label>
      <textarea id="lines" name="lines" placeholder="Burger $9.99 600 cal&#10;Fries $3.50 300 cal"></textarea>
      <div style="margin-top:16px">
        <button type="submit">Generate</button>
      </div>
    </form>
  </div>
</body>
</html>"""
        return HttpResponse(form_html, content_type="text/html")
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        lines: List[str] = []
        if request.content_type and "application/json" in request.content_type:
            payload = json.loads(request.body.decode("utf-8") or "{}")
            lines = [str(x) for x in (payload.get("lines") or [])]
        # Support form textarea fallback when not JSON
        if not lines:
            raw_lines = request.POST.get("lines", "")
            if raw_lines.strip():
                lines = [s.strip() for s in raw_lines.splitlines() if s.strip()]
        if not lines and "image" in request.FILES:
            image_bytes = request.FILES["image"].read()
            lines = _openai_extract_lines_from_image(image_bytes)
        if not lines:
            return JsonResponse({"detail": "Provide lines[] in JSON body or an image file"}, status=400)
        catalog = _openai_extract_catalog_from_lines(lines)
        html = _render_catalog_html(catalog)
        return HttpResponse(html, content_type="text/html")
    except Exception as exc:
        return JsonResponse({"detail": f"OpenAI site generation error: {exc}"}, status=500)

@csrf_exempt
def save_openai_site(request: HttpRequest):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        # Read credentials and lines/image
        username = request.POST.get("username") or ""
        password = request.POST.get("password") or ""
        if request.content_type and "application/json" in request.content_type:
            payload = json.loads(request.body.decode("utf-8") or "{}")
            username = str(payload.get("username") or username or "")
            password = str(payload.get("password") or password or "")
            lines = [str(x) for x in (payload.get("lines") or [])]
        else:
            raw_lines = request.POST.get("lines", "")
            lines = [s.strip() for s in raw_lines.splitlines() if s.strip()]
        if not lines and "image" in request.FILES:
            image_bytes = request.FILES["image"].read()
            lines = _openai_extract_lines_from_image(image_bytes)
        if not lines:
            return JsonResponse({"detail": "Provide lines[] or an image file"}, status=400)

        # Build catalog and HTML
        catalog = _openai_extract_catalog_from_lines(lines)
        html = _render_catalog_html(catalog)

        # Resolve or create user
        user = None
        if username and password:
            User = get_user_model()
            with transaction.atomic():
                user = User.objects.filter(username=username).first()
                if user is None:
                    # Create new user with hashed password
                    user = User.objects.create_user(username=username, password=password)
                else:
                    # Verify credentials
                    auth_user = authenticate(username=username, password=password)
                    if auth_user is None or auth_user.pk != user.pk:
                        return JsonResponse({"detail": "Invalid credentials"}, status=401)

        # Save MenuSite
        site = MenuSite.objects.create(owner=user, html=html)
        # Build absolute URL if possible
        try:
            path = reverse("view_menu_site", kwargs={"slug": site.slug})
        except Exception:
            path = f"/site/{site.slug}/"
        base = f"{request.scheme}://{request.get_host()}"
        site_url = f"{base}{path}"
        return JsonResponse({"id": site.slug, "site_url": site_url})
    except Exception as exc:
        return JsonResponse({"detail": f"Save site error: {exc}"}, status=500)

def view_menu_site(request: HttpRequest, slug: str):
    try:
        site = MenuSite.objects.get(slug=slug)
        return HttpResponse(site.html, content_type="text/html")
    except MenuSite.DoesNotExist:
        return JsonResponse({"detail": "Not found"}, status=404)

@csrf_exempt
def login_or_register(request: HttpRequest):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        data = {}
        if request.content_type and "application/json" in request.content_type:
            data = json.loads(request.body.decode("utf-8") or "{}")
        username = str(data.get("username") or request.POST.get("username") or "").strip()
        password = str(data.get("password") or request.POST.get("password") or "").strip()
        if not username or not password:
            return JsonResponse({"detail": "username and password required"}, status=400)
        User = get_user_model()
        with transaction.atomic():
            user = User.objects.filter(username=username).first()
            if user is None:
                # Create and return success
                user = User.objects.create_user(username=username, password=password)
                return JsonResponse({"ok": True, "created": True, "username": username})
            # Authenticate existing
            auth_user = authenticate(username=username, password=password)
            if auth_user is None or auth_user.pk != user.pk:
                return JsonResponse({"detail": "Invalid credentials"}, status=401)
            return JsonResponse({"ok": True, "created": False, "username": username})
    except Exception as exc:
        return JsonResponse({"detail": f"Auth error: {exc}"}, status=500)





