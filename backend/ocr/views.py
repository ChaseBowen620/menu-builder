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
from django.conf import settings

from .models import MenuSite
import json

try:
    from openai import OpenAI  # type: ignore
except Exception:
    OpenAI = None  # type: ignore

try:
    import stripe  # type: ignore
except Exception:
    stripe = None  # type: ignore

try:
    from PIL import Image  # type: ignore
except Exception:  # pragma: no cover
    Image = None

try:
    import requests  # type: ignore
except Exception:
    requests = None  # type: ignore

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
def _openai_extract_restaurant_meta(lines: List[str]) -> Dict[str, Any]:
    """
    Extract metadata for a homepage: name, description, hours, location (address), phone, website.
    Fallback to heuristics if OpenAI is unavailable.
    """
    # Heuristic fallback
    def _heuristic() -> Dict[str, Any]:
        name = ""
        for l in lines[:5]:
            s = str(l).strip()
            if len(s) >= 3 and s.upper() == s and any(c.isalpha() for c in s):
                name = s.title()
                break
        if not name and lines:
            name = str(lines[0]).strip().title()
        desc = "Welcome to our restaurant. Explore our menu below."
        address = ""
        phone = ""
        hours = ""
        website = ""
        for l in lines:
            s = str(l).strip()
            if not phone and any(k in s.lower() for k in ["phone", "tel", "call", "contact"]) or (len(s) >= 10 and any(ch.isdigit() for ch in s) and "-" in s):
                phone = s
            if not address and any(k in s.lower() for k in ["st.", "street", "ave", "road", "rd", "blvd", "dr", "suite", "ste"]):
                address = s
            if not hours and any(k in s.lower() for k in ["hours", "open", "mon", "tue", "wed", "thu", "fri", "sat", "sun"]):
                hours = s
            if not website and "http" in s.lower():
                website = s
        return {"name": name, "description": desc, "hours": hours, "location": address, "phone": phone, "website": website}
    client = _openai_client()
    model = os.environ.get("OPENAI_TEXT_MODEL", os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini"))
    if client is None:
        return _heuristic()
def _openai_lookup_business_info(name: str, city: str, state: str) -> Dict[str, Any]:
    """
    Use OpenAI to research likely business details based on name and city/state.
    Returns keys: name, description, hours, location, phone, email, website.
    """
    def base_defaults() -> Dict[str, Any]:
        return {
            "name": name.strip(),
            "description": "Welcome to our restaurant. Explore our menu below.",
            "hours": None,
            "location": f"{city.strip()}, {state.strip()}".strip(", "),
            "phone": None,
            "email": None,
            "website": None,
        }
    client = _openai_client()
    model = os.environ.get("OPENAI_TEXT_MODEL", os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini"))
    if client is None:
        return base_defaults()
    import json as _json
    instruction = (
        "You are given a restaurant business name and its city/state. "
        "Provide likely business details as structured JSON. "
        "Important constraints:\n"
        "- DO NOT include any image URLs or media. This prompt is ONLY for textual business info.\n"
        "- Return STRICT JSON ONLY with the EXACT keys: "
        "name (string), description (string), hours (string or null), location (string or null), "
        "phone (string or null), email (string or null), website (string or null).\n"
        "- If a value is unknown or uncertain, set it to null. Do not invent data.\n"
        "- Do not include extra keys, comments, or explanations."
    )
    payload = _json.dumps({"name": name, "city": city, "state": state})
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": f"{instruction}\n\nINPUT JSON:\n{payload}"}],
            temperature=0,
            response_format={"type": "json_object"},
        )
    except Exception:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": f"{instruction}\n\nINPUT JSON:\n{payload}"}],
            temperature=0,
        )
    content = (resp.choices[0].message.content or "").strip()
    try:
        parsed = _json.loads(content)
    except Exception:
        parsed = {}
    out = base_defaults()
    for k in ["name", "description", "hours", "location", "phone", "email", "website"]:
        if k in parsed:
            val = parsed.get(k)
            out[k] = None if val in ("", None) else str(val)
    if not out.get("description"):
        out["description"] = base_defaults()["description"]
    return out
def _openai_lookup_business_images(name: str, city: str, state: str) -> List[str]:
    """
    Use OpenAI to suggest three public image URLs for the business based on name and city/state.
    Output is a list of HTTPS URLs (best-effort).
    """
    client = _openai_client()
    if client is None:
        return []
    model = os.environ.get("OPENAI_TEXT_MODEL", os.environ.get("OPENAI_VISION_MODEL", "gpt-4o-mini"))
    import json as _json
    instruction = (
        "Given a restaurant name and its city/state, provide three public image URLs that likely depict the business. "
        "Use only stable, publicly accessible HTTPS links (e.g., official sites, social pages, or review platforms). "
        "Important constraints:\n"
        "- This prompt is ONLY for image links. Do NOT include any other fields.\n"
        "- Return STRICT JSON ONLY with the EXACT key 'images' as an array of up to 3 https URLs.\n"
        "- Prefer direct .jpg/.jpeg/.png links if possible; avoid redirects and data-URIs.\n"
        "- Do not include comments or additional keys."
    )
    payload = _json.dumps({"name": name, "city": city, "state": state})
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": f"{instruction}\n\nINPUT:\n{payload}"}],
            temperature=0,
            response_format={"type": "json_object"},
        )
    except Exception:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": f"{instruction}\n\nINPUT:\n{payload}"}],
            temperature=0,
        )
    content = (resp.choices[0].message.content or "").strip()
    try:
        parsed = _json.loads(content)
        raw = parsed.get("images") or []
        urls: List[str] = []
        for u in raw:
            try:
                s = str(u).strip()
                if s.startswith("http://") or s.startswith("https://"):
                    urls.append(s)
            except Exception:
                continue
        return urls[:3]
    except Exception:
        return []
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

def _hex_from_rgb(rgb: Any) -> str:
    try:
        r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return "#000000"

def _relative_luminance(rgb: Any) -> float:
    # rgb expected in 0-255
    def _c(v: float) -> float:
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = float(rgb[0]), float(rgb[1]), float(rgb[2])
    return 0.2126 * _c(r) + 0.7152 * _c(g) + 0.0722 * _c(b)

def _choose_fg_for_bg(bg_rgb: Any) -> str:
    # Choose white or near-black for contrast
    L = _relative_luminance(bg_rgb)
    return "#0b0f14" if L > 0.6 else "#ffffff"

def _blend(a: Any, b: Any, t: float) -> Any:
    # linear blend between rgb tuples
    return (
        int((1 - t) * int(a[0]) + t * int(b[0])),
        int((1 - t) * int(a[1]) + t * int(b[1])),
        int((1 - t) * int(a[2]) + t * int(b[2])),
    )

def _extract_palette_from_image(image_bytes: bytes) -> Optional[Dict[str, str]]:
    if Image is None:
        return None
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        # Reduce resolution and quantize to find dominant colors
        small = img.resize((128, 128))
        pal_img = small.quantize(colors=6, method=Image.MEDIANCUT)
        pal_rgb = pal_img.convert("RGB")
        colors = pal_rgb.getcolors(128 * 128) or []
        # Sort by frequency
        colors.sort(key=lambda c: c[0], reverse=True)
        # Extract top colors
        top_rgbs = [c[1] for c in colors[:6]]
        if not top_rgbs:
            return None
        bg = top_rgbs[0]
        # pick an accent that contrasts with bg
        acc = None
        for c in top_rgbs[1:]:
            if abs(_relative_luminance(c) - _relative_luminance(bg)) > 0.25:
                acc = c
                break
        if acc is None:
            acc = (255 - bg[0], 255 - bg[1], 255 - bg[2])
        fg_hex = _choose_fg_for_bg(bg)
        bg_hex = _hex_from_rgb(bg)
        acc_hex = _hex_from_rgb(acc)
        # card slightly different than bg to provide elevation
        dark_ref = (12, 16, 21)
        card_rgb = _blend(bg, dark_ref, 0.15)
        card_hex = _hex_from_rgb(card_rgb)
        # muted based on fg mix with bg
        fg_rgb = (14, 15, 16) if fg_hex.startswith("#0") else (230, 237, 243)
        muted_rgb = _blend(fg_rgb, bg, 0.5)
        muted_hex = _hex_from_rgb(muted_rgb)
        return {"bg": bg_hex, "fg": fg_hex, "card": card_hex, "muted": muted_hex, "acc": acc_hex}
    except Exception:
        return None

def _render_catalog_html(catalog: Dict[str, Any], theme: Optional[Dict[str, str]] = None, meta: Optional[Dict[str, Any]] = None) -> str:
    def fmt_price(p: Optional[float]) -> str:
        return f"${p:0.2f}" if isinstance(p, (int, float)) else "-"
    def fmt_cal(c: Optional[int]) -> str:
        return f"{c} kcal" if isinstance(c, int) else "-"
    # Theme variables with sensible defaults
    t = {
        "bg": "#ffffff",
        "fg": "#0f172a",
        "muted": "#64748b",
        "card": "#ffffff",
        "acc": "#2563eb",
        "danger": "#dc2626",
    }
    if isinstance(theme, dict):
        t.update({k: v for k, v in theme.items() if isinstance(v, str) and v.startswith("#")})
    title_text = "Menu"
    if isinstance(meta, dict):
        mt = str((meta.get("name") or "")).strip()
        if mt:
            title_text = mt
    home_desc = ""
    if isinstance(meta, dict):
        home_desc = str(meta.get("description") or "")
    home_hours = (meta or {}).get("hours") if isinstance(meta, dict) else None
    home_location = (meta or {}).get("location") if isinstance(meta, dict) else None
    home_phone = (meta or {}).get("phone") if isinstance(meta, dict) else None
    home_website = (meta or {}).get("website") if isinstance(meta, dict) else None
    # Build Google Maps link for location
    maps_href = ""
    if isinstance(home_location, str) and home_location.strip():
        try:
            from urllib.parse import quote_plus  # type: ignore
            maps_href = f"https://www.google.com/maps/search/?api=1&query={quote_plus(home_location)}"
        except Exception:
            maps_href = ""
    images_html = ""
    if isinstance(meta, dict):
        try:
            imgs = [str(u).strip() for u in (meta.get("images") or [])]
            imgs = [u for u in imgs if u.startswith("http")]
            if imgs:
                images_html = "<div class='hero-images'>" + "".join([f"<img alt='Photo' src='{u}' />" for u in imgs[:3]]) + "</div>"
        except Exception:
            images_html = ""
    sections: List[str] = []
    for cat in catalog.get("categories", []):
        cname = str(cat.get("name") or "Menu")
        cards: List[str] = []
        for it in (cat.get("items") or []):
            name = str(it.get("name") or "")
            desc = "" if it.get("description") is None else str(it.get("description"))
            price = it.get("price")
            cal = it.get("calories")
            data_attrs = f'data-name="{name.replace("&","&amp;").replace("\"","&quot;")}" data-description="{desc.replace("&","&amp;").replace("\"","&quot;")}"'
            if isinstance(price, (int, float)):
                data_attrs += f' data-price="{price}"'
            if isinstance(cal, int):
                data_attrs += f' data-calories="{cal}"'
            cards.append(
                f'<div class="card" {data_attrs}>'
                f'  <div class="title">{name}</div>'
                f'  <div class="desc">{desc}</div>'
                f'  <div class="meta"><span>{fmt_price(price)}</span><span>{fmt_cal(cal)}</span></div>'
                f'</div>'
            )
        sections.append(
            f'<section class="section">'
            f'  <h2>{cname}</h2>'
            f'  <div class="grid">{"".join(cards)}</div>'
            f'</section>'
        )
    body = "\n".join(sections)
    catalog_json = json.dumps(catalog)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title_text}</title>
  <style>
    :root {{ --bg:{t["bg"]}; --fg:{t["fg"]}; --muted:{t["muted"]}; --card:{t["card"]}; --acc:{t["acc"]}; --danger:{t["danger"]}; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--fg); }}
    header {{ padding: 12px 16px; border-bottom: 1px solid #21262d; position: sticky; top:0; background: var(--bg); display:flex; justify-content: space-between; align-items:center; gap:12px; }}
    h1 {{ margin:0; font-size: 20px; }}
    h2 {{ margin: 16px 16px 8px; font-size: 18px; }}
    .section {{ padding-bottom: 8px; }}
    .grid {{ display: grid; gap: 12px; padding: 8px 16px 16px; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); }}
    .card {{ background: var(--card); border: 1px solid #30363d; border-radius: 10px; padding: 12px; cursor: pointer; }}
    .card:hover {{ border-color: #3b434b; }}
    .title {{ font-weight: 700; margin-bottom: 6px; line-height: 1.3; }}
    .desc {{ color: var(--muted); font-size: 14px; margin-bottom: 8px; min-height: 18px; }}
    .meta {{ display:flex; gap: 12px; color: var(--muted); font-size: 14px; }}
    .cart-btn {{ background: transparent; border: 1px solid #30363d; color: var(--fg); border-radius: 999px; padding: 8px 12px; display:flex; align-items:center; gap: 8px; cursor: pointer; }}
    .cart-count {{ background: var(--acc); color: white; font-size: 12px; padding: 2px 8px; border-radius: 999px; }}
    .modal-backdrop {{ position: fixed; inset: 0; background: rgba(0,0,0,0.6); display:none; align-items: center; justify-content: center; padding: 16px; }}
    .modal {{ width: 100%; max-width: 520px; background: var(--card); border: 1px solid #30363d; border-radius: 12px; padding: 16px; }}
    .row {{ display:flex; align-items:center; gap: 8px; }}
    .qty {{ display:flex; align-items:center; gap: 8px; }}
    .btn {{ padding: 8px 12px; border: 1px solid #30363d; background: transparent; color: var(--fg); border-radius: 8px; cursor:pointer; }}
    .btn.primary {{ background: var(--acc); border-color: var(--acc); }}
    .btn.ghost {{ background: transparent; }}
    .btn.danger {{ background: transparent; border-color: var(--danger); color: var(--danger); }}
    .right {{ margin-left:auto; }}
    footer {{ padding: 16px; color: var(--muted); text-align:center; border-top: 1px solid #21262d; }}
    .cart-list {{ display:flex; flex-direction: column; gap: 8px; max-height: 40vh; overflow:auto; margin-top: 8px; }}
    .cart-item {{ display:flex; gap: 8px; justify-content: space-between; align-items:center; border-bottom: 1px solid #30363d; padding-bottom: 8px; }}
    .hero {{ padding: 24px 16px 8px; }}
    .hero h1 {{ font-size: 28px; margin: 0 0 8px; }}
    .nav {{ display:flex; gap: 12px; align-items:center; }}
    .link {{ color: var(--acc); text-decoration: none; }}
    .chips {{ display:flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }}
    .chip {{ border: 1px solid #e5e7eb; border-radius: 999px; padding: 6px 10px; background: #f8fafc; color: #0f172a; }}
    .hero-images {{ display: grid; gap: 8px; padding: 8px 0; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); }}
    .hero-images img {{ width: 100%; height: 120px; object-fit: cover; border-radius: 8px; border: 1px solid #e5e7eb; background: #f8fafc; }}
  </style>
</head>
<body>
  <header>
    <div class="nav">
      <a class="link" href="#home">Home</a>
      <a class="link" href="#menu">Menu</a>
    </div>
    <button class="cart-btn" id="cartButton" aria-label="Cart">
      <span>🛒</span>
      <span class="cart-count" id="cartCount">0</span>
    </button>
  </header>
  <main>
    <section id="home" class="hero">
      <h1>{title_text}</h1>
      {"<p class='desc'>" + home_desc + "</p>" if home_desc else ""}
      {images_html}
      <div class="chips">
        {"<span class='chip'>⏰ " + str(home_hours) + "</span>" if home_hours else ""}
        {("<a class='chip link' target='_blank' href='" + maps_href + "'>📍 " + str(home_location) + "</a>") if maps_href else ("<span class='chip'>📍 " + str(home_location) + "</span>" if home_location else "")}
        {"<span class='chip'>☎ " + str(home_phone) + "</span>" if home_phone else ""}
      </div>
    </section>
    <section id="menu">
      {body}
    </section>
  </main>
  <div class="modal-backdrop" id="itemModalBackdrop" role="dialog" aria-modal="true" aria-hidden="true">
    <div class="modal">
      <div class="row" style="margin-bottom:6px">
        <h2 id="modalTitle" style="margin:0;font-size:18px">Item</h2>
        <button class="btn ghost right" id="closeItemModal">✕</button>
      </div>
      <div id="modalDesc" class="desc"></div>
      <div class="row" style="margin:8px 0 12px">
        <div id="modalPrice" class="row" style="gap:6px"></div>
      </div>
      <div class="row" style="margin-bottom:12px">
        <span>Quantity</span>
        <div class="qty">
          <button class="btn" id="qtyMinus">−</button>
          <span id="qtyValue">1</span>
          <button class="btn" id="qtyPlus">＋</button>
        </div>
      </div>
      <div class="row">
        <button class="btn" id="addToCart">Add to cart</button>
      </div>
    </div>
  </div>
  <div class="modal-backdrop" id="cartModalBackdrop" role="dialog" aria-modal="true" aria-hidden="true">
    <div class="modal">
      <div class="row" style="margin-bottom:6px">
        <h2 style="margin:0;font-size:18px">Your Cart</h2>
        <button class="btn ghost right" id="closeCartModal">✕</button>
      </div>
      <div id="cartEmpty" class="desc">Your cart is empty.</div>
      <div id="cartList" class="cart-list"></div>
      <div class="row" style="margin-top:12px">
        <div id="cartTotal" class="right"></div>
        <button class="btn primary" id="checkoutBtn">Checkout</button>
      </div>
    </div>
  </div>
  <script>
    window.CATALOG = {catalog_json};
    const $ = (sel) => document.querySelector(sel);
    function readCart() {{
      try {{ return JSON.parse(localStorage.getItem("menu_cart") || "[]"); }} catch {{ return []; }}
    }}
    function writeCart(items) {{
      localStorage.setItem("menu_cart", JSON.stringify(items));
      updateCartCount();
    }}
    function updateCartCount() {{
      const cart = readCart();
      const count = cart.reduce((s, it) => s + (parseInt(it.quantity||0)||0), 0);
      const el = $("#cartCount");
      if (el) el.textContent = String(count);
    }}
    function openItemModal(item) {{
      $("#modalTitle").textContent = item.name || "Item";
      $("#modalDesc").textContent = item.description || "";
      const priceEl = $("#modalPrice");
      priceEl.innerHTML = "";
      const price = typeof item.price === "number" ? item.price : null;
      const cal = Number.isInteger(item.calories) ? item.calories : null;
      if (price !== null) {{
        const span = document.createElement("span"); span.textContent = "$" + price.toFixed(2); priceEl.appendChild(span);
      }}
      if (cal !== null) {{
        const span = document.createElement("span"); span.textContent = cal + " kcal"; span.style.color = "#8b949e"; priceEl.appendChild(span);
      }}
      $("#qtyValue").textContent = "1";
      $("#itemModalBackdrop").style.display = "flex";
      $("#addToCart").onclick = () => {{
        const qty = Math.max(0, parseInt($("#qtyValue").textContent || "1", 10) || 1);
        if (qty <= 0) {{ closeItemModal(); return; }}
        const cart = readCart();
        const key = (item.name||"").trim().toLowerCase();
        const idx = cart.findIndex(x => (x.name||"").trim().toLowerCase() === key);
        if (idx >= 0) {{
          cart[idx].quantity = (parseInt(cart[idx].quantity||0, 10)||0) + qty;
        }} else {{
          cart.push({{ name: item.name, description: item.description || null, price: typeof item.price === "number" ? item.price : null, quantity: qty }});
        }}
        writeCart(cart);
        closeItemModal();
      }};
    }}
    function closeItemModal() {{ $("#itemModalBackdrop").style.display = "none"; }}
    function openCartModal() {{
      const list = $("#cartList");
      const empty = $("#cartEmpty");
      const totalEl = $("#cartTotal");
      const cart = readCart();
      list.innerHTML = "";
      let total = 0;
      if (!cart.length) {{
        empty.style.display = "block";
      }} else {{
        empty.style.display = "none";
        cart.forEach((it, i) => {{
          const row = document.createElement("div");
          row.className = "cart-item";
          const left = document.createElement("div");
          left.innerHTML = "<strong>"+(it.name||"")+"</strong>" + (typeof it.price === "number" ? " — $"+it.price.toFixed(2) : " — -") + " × " + (parseInt(it.quantity||0,10)||0);
          const right = document.createElement("div");
          const rm = document.createElement("button"); rm.className = "btn danger"; rm.textContent = "Remove";
          rm.onclick = () => {{ const c = readCart(); c.splice(i,1); writeCart(c); openCartModal(); }};
          right.appendChild(rm);
          row.appendChild(left); row.appendChild(right);
          list.appendChild(row);
          if (typeof it.price === "number") total += it.price * (parseInt(it.quantity||0,10)||0);
        }});
      }}
      totalEl.textContent = "Total: $" + total.toFixed(2);
      $("#cartModalBackdrop").style.display = "flex";
    }}
    function closeCartModal() {{ $("#cartModalBackdrop").style.display = "none"; }}
    document.addEventListener("DOMContentLoaded", () => {{
      updateCartCount();
      document.querySelectorAll(".card[data-name]").forEach(card => {{
        card.addEventListener("click", () => {{
          const item = {{
            name: card.getAttribute("data-name"),
            description: card.getAttribute("data-description"),
            price: card.getAttribute("data-price") ? parseFloat(card.getAttribute("data-price")) : null,
            calories: card.getAttribute("data-calories") ? parseInt(card.getAttribute("data-calories")) : null,
          }};
          openItemModal(item);
        }});
      }});
      $("#qtyMinus").onclick = () => {{ const v = Math.max(0, (parseInt($("#qtyValue").textContent||"1",10)||1) - 1); $("#qtyValue").textContent = String(v); }};
      $("#qtyPlus").onclick = () => {{ const v = Math.max(1, (parseInt($("#qtyValue").textContent||"1",10)||1) + 1); $("#qtyValue").textContent = String(v); }};
      $("#closeItemModal").onclick = closeItemModal;
      $("#cartButton").onclick = openCartModal;
      $("#closeCartModal").onclick = closeCartModal;
      $("#checkoutBtn").onclick = async () => {{
        const cart = readCart()
          .filter(it => (parseInt(it.quantity||0,10)||0) > 0 && typeof it.price === "number" && it.price > 0)
          .map(it => ({{ name: it.name, description: it.description || null, price: it.price, quantity: parseInt(it.quantity||0,10)||0 }}));
        if (!cart.length) {{ alert("Your cart is empty or contains non-payable items."); return; }}
        try {{
          const currentUrl = window.location.href.split('#')[0];
          const resp = await fetch("/api/ocr/stripe/checkout/", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json", "Accept": "application/json" }},
            body: JSON.stringify({{ items: cart, return_url: currentUrl }}),
          }});
          if (!resp.ok) {{
            const t = await resp.text();
            throw new Error(t);
          }}
          const data = await resp.json();
          if (data && data.url) {{
            window.location.href = data.url;
          }} else {{
            alert("Unexpected response from server.");
          }}
        }} catch (e) {{
          alert("Checkout failed: " + (e && e.message ? e.message : String(e)));
        }}
      }};
    }});
  </script>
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
        theme: Optional[Dict[str, str]] = None
        meta: Optional[Dict[str, Any]] = None
        if request.content_type and "application/json" in request.content_type:
            payload = json.loads(request.body.decode("utf-8") or "{}")
            lines = [str(x) for x in (payload.get("lines") or [])]
            if isinstance(payload.get("meta"), dict):
                meta = payload.get("meta")
        # Support form textarea fallback when not JSON
        if not lines:
            raw_lines = request.POST.get("lines", "")
            if raw_lines.strip():
                lines = [s.strip() for s in raw_lines.splitlines() if s.strip()]
        if not lines and "image" in request.FILES:
            image_bytes = request.FILES["image"].read()
            lines = _openai_extract_lines_from_image(image_bytes)
            palette = _extract_palette_from_image(image_bytes)
            if palette:
                theme = palette
        if lines and meta is None:
            try:
                meta = _openai_extract_restaurant_meta(lines)
            except Exception:
                meta = None
        # Augment meta with images if possible and not already provided
        if isinstance(meta, dict) and not meta.get("images"):
            try:
                name = str(meta.get("name") or "").strip()
                loc = str(meta.get("location") or "").strip()
                city = ""
                state = ""
                if "," in loc:
                    parts = [p.strip() for p in loc.split(",")]
                    if len(parts) >= 2:
                        city, state = parts[0], parts[1]
                imgs = _openai_lookup_business_images(name or "", city, state)
                if imgs:
                    meta["images"] = imgs
            except Exception:
                pass
        if not lines:
            return JsonResponse({"detail": "Provide lines[] in JSON body or an image file"}, status=400)
        catalog = _openai_extract_catalog_from_lines(lines)
        html = _render_catalog_html(catalog, theme, meta)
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
        theme: Optional[Dict[str, str]] = None
        meta: Optional[Dict[str, Any]] = None
        if request.content_type and "application/json" in request.content_type:
            payload = json.loads(request.body.decode("utf-8") or "{}")
            username = str(payload.get("username") or username or "")
            password = str(payload.get("password") or password or "")
            lines = [str(x) for x in (payload.get("lines") or [])]
            if isinstance(payload.get("meta"), dict):
                meta = payload.get("meta")
        else:
            raw_lines = request.POST.get("lines", "")
            lines = [s.strip() for s in raw_lines.splitlines() if s.strip()]
        if not lines and "image" in request.FILES:
            image_bytes = request.FILES["image"].read()
            lines = _openai_extract_lines_from_image(image_bytes)
            palette = _extract_palette_from_image(image_bytes)
            if palette:
                theme = palette
        if lines and meta is None:
            try:
                meta = _openai_extract_restaurant_meta(lines)
            except Exception:
                meta = None
        if isinstance(meta, dict) and not meta.get("images"):
            try:
                name = str(meta.get("name") or "").strip()
                loc = str(meta.get("location") or "").strip()
                city = ""
                state = ""
                if "," in loc:
                    parts = [p.strip() for p in loc.split(",")]
                    if len(parts) >= 2:
                        city, state = parts[0], parts[1]
                imgs = _openai_lookup_business_images(name or "", city, state)
                if imgs:
                    meta["images"] = imgs
            except Exception:
                pass
        if not lines:
            return JsonResponse({"detail": "Provide lines[] or an image file"}, status=400)

        # Build catalog and HTML (first pass, may localize images after we get a slug)
        catalog = _openai_extract_catalog_from_lines(lines)
        html = _render_catalog_html(catalog, theme, meta)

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

        # Save MenuSite (first)
        site = MenuSite.objects.create(owner=user, html=html)

        # Localize images (download and point to /media/) and update the HTML if applicable
        try:
            if isinstance(meta, dict) and meta.get("images"):
                meta_local = _localize_meta_images(meta, site.slug)
                if meta_local.get("images") != meta.get("images"):
                    html2 = _render_catalog_html(catalog, theme, meta_local)
                    site.html = html2
                    site.save(update_fields=["html"])
        except Exception:
            pass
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
def stripe_checkout(request: HttpRequest):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        if stripe is None:
            return JsonResponse({"detail": "Stripe SDK not installed"}, status=500)
        secret_key = os.environ.get("STRIPE_API_KEY") or os.environ.get("STRIPE_SECRET_KEY")
        if not secret_key:
            return JsonResponse({"detail": "STRIPE_API_KEY not configured"}, status=500)
        payload: Dict[str, Any] = {}
        if request.content_type and "application/json" in request.content_type:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        items = payload.get("items") or []
        return_url = str(payload.get("return_url") or "").strip()
        if not isinstance(items, list):
            return JsonResponse({"detail": "items must be an array"}, status=400)
        line_items: List[Dict[str, Any]] = []
        for raw in items:
            try:
                name = str((raw or {}).get("name") or "").strip()
                qty = int((raw or {}).get("quantity") or 0)
                price_val = (raw or {}).get("price")
                desc_val = (raw or {}).get("description")
                unit_amount = int(round(float(price_val) * 100)) if price_val is not None else 0
            except Exception:
                name, qty, unit_amount = "", 0, 0
                desc_val = None
            if not name or qty <= 0 or unit_amount <= 0:
                continue
            line_items.append({
                "quantity": qty,
                "price_data": {
                    "currency": "usd",
                    "product_data": {"name": name, "description": None if desc_val is None else str(desc_val)[:500]},
                    "unit_amount": unit_amount,
                },
            })
        if not line_items:
            return JsonResponse({"detail": "No payable items"}, status=400)
        stripe.api_key = secret_key
        base = f"{request.scheme}://{request.get_host()}"
        # Prefer client-provided return_url to send user back to the generated site page
        if return_url.startswith("http://") or return_url.startswith("https://"):
            success_url = return_url
            cancel_url = return_url
        else:
            success_url = f"{base}/api/ocr/site/success/?session_id={{CHECKOUT_SESSION_ID}}"
            cancel_url = f"{base}/api/ocr/site/cancel/"
        session = stripe.checkout.Session.create(
            mode="payment",
            line_items=line_items,
            success_url=success_url,
            cancel_url=cancel_url,
        )
        return JsonResponse({"url": session.url})
    except Exception as exc:
        return JsonResponse({"detail": f"Stripe error: {exc}"}, status=500)
def checkout_success_page(request: HttpRequest):
    html = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Payment Successful</title>
<style>body{font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:24px} .card{max-width:640px;margin:0 auto;border:1px solid #ddd;border-radius:10px;padding:16px}</style>
</head><body>
  <div class="card">
    <h1>Thank you!</h1>
    <p>Your payment was successful.</p>
    <p><a href="/api/ocr/openai/site/">Back to menu generator</a></p>
  </div>
</body></html>"""
    return HttpResponse(html, content_type="text/html")
def checkout_cancel_page(request: HttpRequest):
    html = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Payment Canceled</title>
<style>body{font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:24px} .card{max-width:640px;margin:0 auto;border:1px solid #ddd;border-radius:10px;padding:16px}</style>
</head><body>
  <div class="card">
    <h1>Payment canceled</h1>
    <p>Your payment was canceled. You can return to your cart and try again.</p>
    <p><a href="javascript:history.back()">Go back</a></p>
  </div>
</body></html>"""
    return HttpResponse(html, content_type="text/html")
@csrf_exempt
def list_user_sites(request: HttpRequest):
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
        user = User.objects.filter(username=username).first()
        if not user:
            return JsonResponse({"detail": "Invalid credentials"}, status=401)
        auth_user = authenticate(username=username, password=password)
        if auth_user is None or auth_user.pk != user.pk:
            return JsonResponse({"detail": "Invalid credentials"}, status=401)
        # List sites
        sites = MenuSite.objects.filter(owner=user).order_by("-created_at")
        base = f"{request.scheme}://{request.get_host()}"
        items = []
        for s in sites:
            try:
                path = reverse("view_menu_site", kwargs={"slug": s.slug})
            except Exception:
                path = f"/site/{s.slug}/"
            items.append({
                "slug": s.slug,
                "url": f"{base}{path}",
                "created_at": s.created_at.isoformat(),
            })
        return JsonResponse({"sites": items})
    except Exception as exc:
        return JsonResponse({"detail": f"List sites error: {exc}"}, status=500)
@csrf_exempt
def business_meta_lookup(request: HttpRequest):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        data: Dict[str, Any] = {}
        if request.content_type and "application/json" in request.content_type:
            data = json.loads(request.body.decode("utf-8") or "{}")
        name = str(data.get("name") or request.POST.get("name") or "").strip()
        city = str(data.get("city") or request.POST.get("city") or "").strip()
        state = str(data.get("state") or request.POST.get("state") or "").strip()
        if not name or not city or not state:
            return JsonResponse({"detail": "name, city, and state are required"}, status=400)
        meta = _openai_lookup_business_info(name, city, state)
        try:
            images = _openai_lookup_business_images(meta.get("name") or name, city, state)
        except Exception:
            images = []
        if images:
            meta["images"] = images
        return JsonResponse({"meta": meta})
    except Exception as exc:
        return JsonResponse({"detail": f"Meta lookup error: {exc}"}, status=500)
def _google_cse_image_search(name: str, city: str, state: str, num: int = 3) -> List[str]:
    api_key = os.environ.get("GOOGLE_API_KEY")
    cx = os.environ.get("GOOGLE_CSE_ID")
    if not api_key or not cx:
        return []
    import urllib.parse
    q = f"{name} {city} {state}".strip()
    params = {
        "q": q,
        "searchType": "image",
        "num": str(max(1, min(num, 10))),
        "safe": "active",
        "key": api_key,
        "cx": cx,
    }
    url = "https://customsearch.googleapis.com/customsearch/v1?" + urllib.parse.urlencode(params)
    try:
        resp = requests.get(url, timeout=10) if requests else None
        if resp is None or resp.status_code != 200:
            return []
        data = resp.json()
        items = data.get("items") or []
        urls: List[str] = []
        for it in items:
            link = str(it.get("link") or "").strip()
            if link.startswith("http://") or link.startswith("https://"):
                urls.append(link)
        return urls[:num]
    except Exception:
        return []
def _validate_image_urls(urls: List[str], max_count: int = 3) -> List[str]:
    out: List[str] = []
    if not urls:
        return out
    for u in urls:
        if len(out) >= max_count:
            break
        try:
            if requests is None:
                out.append(u)
                continue
            head = requests.head(u, timeout=6, allow_redirects=True)
            ctype = head.headers.get("Content-Type", "")
            if head.status_code == 200 and ("image/" in ctype or u.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                out.append(u)
        except Exception:
            continue
    return out
def _localize_meta_images(meta: Dict[str, Any], site_slug: str) -> Dict[str, Any]:
    """
    Download images listed in meta['images'] and store under MEDIA_ROOT/menu_sites/<slug>/,
    returning a modified meta with images pointing at /media/... paths.
    """
    try:
        imgs = [str(u).strip() for u in (meta.get("images") or [])]
        imgs = [u for u in imgs if u.startswith("http")]
        if not imgs:
            return meta
        media_root = getattr(settings, "MEDIA_ROOT", None)
        media_url = getattr(settings, "MEDIA_URL", "/media/")
        if not media_root:
            return meta
        import os as _os
        _dir = _os.path.join(str(media_root), "menu_sites", site_slug)
        _os.makedirs(_dir, exist_ok=True)
        out_urls: List[str] = []
        for idx, u in enumerate(imgs[:3], start=1):
            try:
                if requests is None:
                    break
                r = requests.get(u, timeout=10, stream=True)
                ctype = r.headers.get("Content-Type", "")
                if r.status_code != 200 or ("image/" not in ctype and not u.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                    continue
                ext = ".jpg"
                if "png" in ctype or u.lower().endswith(".png"):
                    ext = ".png"
                elif "webp" in ctype or u.lower().endswith(".webp"):
                    ext = ".webp"
                elif u.lower().endswith(".jpeg"):
                    ext = ".jpeg"
                fname = f"img{idx}{ext}"
                fpath = _os.path.join(_dir, fname)
                with open(fpath, "wb") as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                out_urls.append(f"{media_url.rstrip('/')}/menu_sites/{site_slug}/{fname}")
            except Exception:
                continue
        if out_urls:
            meta = dict(meta)
            meta["images"] = out_urls
        return meta
    except Exception:
        return meta
@csrf_exempt
def business_images_lookup(request: HttpRequest):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        data: Dict[str, Any] = {}
        if request.content_type and "application/json" in request.content_type:
            data = json.loads(request.body.decode("utf-8") or "{}")
        name = str(data.get("name") or request.POST.get("name") or "").strip()
        city = str(data.get("city") or request.POST.get("city") or "").strip()
        state = str(data.get("state") or request.POST.get("state") or "").strip()
        if not name or not city or not state:
            return JsonResponse({"detail": "name, city, and state are required"}, status=400)
        urls = _google_cse_image_search(name, city, state, num=5)
        urls = _validate_image_urls(urls, max_count=3)
        return JsonResponse({"images": urls})
    except Exception as exc:
        return JsonResponse({"detail": f"Images lookup error: {exc}"}, status=500)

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





