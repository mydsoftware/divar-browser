"""Best-effort extraction of public ad details from rendered DOM and metadata."""
from __future__ import annotations

from datetime import datetime, timezone

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from extraction.listing import normalize_ad_url


DETAIL_PAYLOAD_JS = r"""() => {
  const clean = (value, limit=12000) => String(value || '').replace(/\s+/g, ' ').trim().slice(0, limit);
  const meta = (selector) => {
    const node = document.querySelector(selector);
    return node ? clean(node.content || node.getAttribute('content') || '') : '';
  };
  const jsonLd = [];
  for (const node of document.querySelectorAll('script[type="application/ld+json"]')) {
    try { jsonLd.push(JSON.parse(node.textContent || 'null')); } catch (_) {}
  }
  const pairs = [];
  const addPair = (label, value) => {
    label = clean(label, 100); value = clean(value, 500);
    // Ignore UI prompts/questions (for example, photo-confirmation controls); they are not ad attributes.
    if (!label || !value || /[؟?]$/.test(label) || /تصویرها? برای همین ملک است/.test(label)) return;
    if (!pairs.some((x) => x.label === label && x.value === value)) pairs.push({label, value});
  };
  // Pair only semantically matching definition-list nodes. Adjacent dt nodes
  // are often separate labels in Divar's layout and must never become values.
  for (const node of document.querySelectorAll('dt')) {
    const value = node.nextElementSibling;
    if (value && value.tagName === 'DD') addPair(node.innerText, value.innerText);
  }
  // Divar groups several labels in one heading row and their values in the
  // immediately following data row. Pair cells by column, never by row text.
  for (const table of document.querySelectorAll('table.kt-group-row')) {
    const heading = table.querySelector('tr.kt-group-row__heading');
    const data = table.querySelector('tr.kt-group-row__data-row');
    if (!heading || !data) continue;
    const labels = Array.from(heading.querySelectorAll(':scope > th'))
      .map((cell) => clean(cell.innerText, 100));
    const values = Array.from(data.querySelectorAll(':scope > td'))
      .map((cell) => clean(cell.innerText, 500));
    for (let index = 0; index < Math.min(labels.length, values.length); index++) {
      addPair(labels[index], values[index]);
    }
  }
  // Divar's regular key/value rows contain explicit title and value nodes.
  for (const row of document.querySelectorAll('.kt-base-row.kt-unexpandable-row')) {
    const label = row.querySelector(':scope .kt-unexpandable-row__title');
    const value = row.querySelector(':scope .kt-unexpandable-row__value');
    if (label && value) addPair(label.innerText, value.innerText);
  }
  // Retain support for conventional tables, excluding Divar's grouped rows.
  for (const row of document.querySelectorAll('tr:not(.kt-group-row__heading):not(.kt-group-row__data-row)')) {
    const header = row.querySelector(':scope > th');
    const value = row.querySelector(':scope > td');
    if (header && value) addPair(header.innerText, value.innerText);
  }
  // Some Divar feature tables have icon-only headers; retain the icon's semantic key.
  const features = [];
  for (const table of document.querySelectorAll('table.kt-group-row')) {
    const heading = table.querySelector('tr.kt-group-row__heading');
    const data = table.querySelector('tr.kt-group-row__data-row');
    if (!heading || !data) continue;
    const icons = Array.from(heading.querySelectorAll(':scope > th [data-icon]'));
    const values = Array.from(data.querySelectorAll(':scope > td'));
    if (!icons.length) continue;
    for (let index = 0; index < Math.min(icons.length, values.length); index++) {
      const value = clean(values[index].innerText, 500);
      const icon = clean(icons[index].getAttribute('data-icon'), 100);
      if (value) features.push({label: 'امکانات', value, icon});
    }
  }
  const locationNode = document.querySelector('.kt-info-row__title');
  const locationText = locationNode ? clean(locationNode.innerText, 500) : '';
  const locationMatch = locationText.match(/در\s+(.+)$/);
  const parsedLocation = locationMatch ? locationMatch[1].replace(/،\s*$/, '').trim() : '';
  const priceRow = (label) => {
    const row = Array.from(document.querySelectorAll('.kt-base-row.kt-unexpandable-row'))
      .find((item) => clean(item.querySelector('.kt-unexpandable-row__title')?.innerText, 100) === label);
    return row ? clean(row.querySelector('.kt-unexpandable-row__value')?.innerText, 200) : '';
  };
  const isLikelyAdImage = (src) => {
    try {
      const parsed = new URL(src, location.href);
      if (!['https:', 'http:'].includes(parsed.protocol)) return false;
      if (parsed.hostname === 'mapimage.divarcdn.com') return false;
      if (/\/web-assets\/publics?\//.test(parsed.pathname)) return false;
      return true;
    } catch (_) { return false; }
  };
  const isVisible = (el) => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 &&
      style.display !== 'none' && style.visibility !== 'hidden';
  };
  // Capture a phone number only after it is visibly rendered in the ad page.
  const toLatinDigits = (value) => String(value || '').replace(/[۰-۹٠-٩]/g, (digit) =>
    String('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩'.indexOf(digit) % 10));
  const normalizePhone = (value) => toLatinDigits(value).replace(/[^+\d]/g, '');
  const validPhone = (value) =>
    /^(?:(?:\+98|0098|98)?9\d{9}|0\d{9,10})$/.test(value);
  const contactScope = document.querySelector('[data-myd-contact-scope="true"]') ||
    Array.from(document.querySelectorAll('[role="dialog"], dialog')).find(isVisible);
  const phoneCandidates = new Set();
  if (contactScope) {
    for (const node of contactScope.querySelectorAll('a[href^="tel:"]')) {
      if (isVisible(node)) {
        const normalized = normalizePhone(node.getAttribute('href').slice(4));
        if (validPhone(normalized)) phoneCandidates.add(normalized);
      }
    }
    const phonePattern = /(?:(?:\+?98|0098)[\s-]*)?0?9(?:[\s-]*[۰-۹٠-٩\d]){9}|0[۰-۹٠-٩\d]{2,3}(?:[\s-]*[۰-۹٠-٩\d]){7,8}/g;
    for (const node of contactScope.querySelectorAll('button, [role="button"], span, div')) {
      if (!isVisible(node)) continue;
      const value = node.innerText || '';
      if (!value || value.length > 40) continue;
      for (const match of value.matchAll(phonePattern)) {
        const normalized = normalizePhone(match[0]);
        if (validPhone(normalized)) phoneCandidates.add(normalized);
      }
    }
  }
  const visiblePhone = phoneCandidates.size === 1 ? [...phoneCandidates][0] : '';
  const images = Array.from(document.images).map((img) => img.currentSrc || img.src || '')
    .filter(isLikelyAdImage);
  const ogImage = meta('meta[property="og:image"]');
  if (ogImage && isLikelyAdImage(ogImage)) images.unshift(ogImage);
  return {
    url: location.href,
    title: clean(document.querySelector('h1')?.innerText) || meta('meta[property="og:title"]') || meta('meta[name="twitter:title"]') || clean(document.title, 500),
    description: meta('meta[property="og:description"]') || meta('meta[name="description"]') || '',
    canonical: document.querySelector('link[rel="canonical"]')?.href || '',
    price: priceRow('قیمت کل') || meta('meta[property="product:price:amount"]') || meta('meta[property="og:price:amount"]'),
    pricePerMeter: priceRow('قیمت هر متر'),
    currency: meta('meta[property="product:price:currency"]') || meta('meta[property="og:price:currency"]') || (priceRow('قیمت کل').includes('تومان') ? 'تومان' : ''),
    location: parsedLocation,
    phone: visiblePhone,
    jsonLd,
    attributes: [...pairs, ...features],
    imageUrls: Array.from(new Set(images)).slice(0, 40)
  };
}"""


def _walk_jsonld(value):
    if isinstance(value, dict):
        yield value
        for key in ("@graph", "mainEntity", "mainEntityOfPage", "item", "offers", "address", "location"):
            nested = value.get(key)
            if isinstance(nested, (dict, list)):
                yield from _walk_jsonld(nested)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_jsonld(item)


def _first(*values):
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return ""


def parse_detail_payload(payload, expected_url=None):
    """Convert a browser snapshot into a stable, privacy-conscious ad record."""
    if not isinstance(payload, dict):
        raise ValueError("ساختار داده صفحه آگهی معتبر نیست.")
    url = normalize_ad_url(payload.get("canonical") or payload.get("url"))
    expected = normalize_ad_url(expected_url) if expected_url else ""
    if not url or (expected and url.rsplit("/", 1)[-1] != expected.rsplit("/", 1)[-1]):
        raise ValueError("نشانی صفحه جزئیات با آگهی درخواستی تطابق ندارد.")

    objects = []
    for node in payload.get("jsonLd") or []:
        objects.extend(_walk_jsonld(node))
    schema = next(
        (
            node for node in objects
            if any(
                kind in (
                    node.get("@type") if isinstance(node.get("@type"), list)
                    else [node.get("@type")]
                )
                for kind in ("Apartment", "Product", "RealEstateListing", "Offer")
            )
        ),
        {},
    )
    offers = schema.get("offers", {})
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if not isinstance(offers, dict):
        offers = {}
    address = schema.get("address", {})
    if isinstance(address, dict):
        location = ", ".join(
            str(address.get(key, "")).strip()
            for key in ("addressLocality", "addressRegion", "streetAddress")
            if address.get(key)
        )
    else:
        location = str(address or "")

    images = []
    for node in objects:
        value = node.get("image")
        if isinstance(value, str):
            images.append(value)
        elif isinstance(value, list):
            images.extend(v for v in value if isinstance(v, str))
    images.extend(v for v in payload.get("imageUrls", []) if isinstance(v, str))
    def is_likely_ad_image(value):
        from urllib.parse import urlparse
        parsed = urlparse(value)
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            return False
        if parsed.hostname == "mapimage.divarcdn.com":
            return False
        if "/web-assets/publics/" in parsed.path or "/publics/" in parsed.path:
            return False
        return True
    image_urls = list(dict.fromkeys(value for value in images if is_likely_ad_image(value)))[:40]

    attrs = payload.get("attributes") if isinstance(payload.get("attributes"), list) else []
    attributes = []
    for item in attrs:
        if isinstance(item, dict) and item.get("label") and item.get("value"):
            label = str(item["label"]).strip()
            if label.endswith(("؟", "?")) or "تصویرها برای همین ملک است" in label:
                continue
            attribute = {
                "label": label[:100],
                "value": str(item["value"])[:500],
            }
            if item.get("icon"):
                attribute["icon"] = str(item["icon"])[:100]
            attributes.append(attribute)

    page_title = str(payload.get("title") or "").strip()
    if page_title in ("سایت دیوار", "Divar", "Divar | دیوار"):
        page_title = ""

    warnings = []
    for field, label in ((page_title, "عنوان"), (_first(payload.get("price"), offers.get("price"), offers.get("lowPrice")), "قیمت"), (_first(payload.get("location"), location), "موقعیت مکانی")):
        if not field:
            warnings.append(f"{label} از DOM یا متادیتای قابل دسترس استخراج نشد.")
    if not attributes:
        warnings.append("ویژگی‌های آگهی از DOM یا متادیتای قابل دسترس استخراج نشدند.")

    return {
        "ad_id": url.rsplit("/", 1)[-1],
        "url": url,
        "title": _first(page_title, schema.get("name"), schema.get("headline")),
        "description": _first(payload.get("description"), schema.get("description")),
        "price": _first(payload.get("price"), offers.get("price"), offers.get("lowPrice")),
        "price_per_meter": _first(payload.get("pricePerMeter")),
        "currency": _first(payload.get("currency"), offers.get("priceCurrency")),
        "location": _first(payload.get("location"), location),
        "phone": _first(payload.get("phone")),
        "phone_status": _first(payload.get("phone_status"), "not_checked"),
        "attributes": attributes,
        "image_urls": image_urls,
        "schema_types": sorted({
            str(node.get("@type")) for node in objects if node.get("@type")
        }),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "warnings": warnings,
    }


CONTACT_BUTTON_CLICK_JS = r"""() => {
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 &&
      style.display !== 'none' && style.visibility !== 'hidden';
  };
  const controls = Array.from(document.querySelectorAll('button, [role="button"], a'))
    .filter(visible)
    .filter((el) => normalize(el.innerText) === 'اطلاعات تماس' ||
      normalize(el.getAttribute('aria-label')) === 'اطلاعات تماس' ||
      normalize(el.getAttribute('title')) === 'اطلاعات تماس');
  if (controls.length === 0) return {status: 'not_found'};
  if (controls.length > 1) return {status: 'ambiguous'};
  const control = controls[0];
  if (control.disabled || control.getAttribute('aria-disabled') === 'true') {
    return {status: 'disabled'};
  }
  // Restrict extraction to the contact control's own nearby container so a
  // signed-in user's phone elsewhere in the page can never be mistaken for the seller's.
  let scope = control;
  for (let depth = 0; depth < 5; depth++) {
    const parent = scope.parentElement;
    if (!parent || parent === document.body) break;
    const text = normalize(parent.innerText);
    if (text.length > 600) break;
    scope = parent;
    if (scope.matches('section, article, [role="region"]')) break;
  }
  scope.setAttribute('data-myd-contact-scope', 'true');
  control.click();
  return {status: 'clicked'};
}""";


PHONE_VISIBLE_JS = r"""() => {
  const visible = (el) => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 &&
      style.display !== 'none' && style.visibility !== 'hidden';
  };
  const digits = (value) => String(value || '').replace(/[۰-۹٠-٩]/g, (digit) =>
    String('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩'.indexOf(digit) % 10)).replace(/[^+\d]/g, '');
  const valid = (value) =>
    /^(?:(?:\+98|0098|98)?9\d{9}|0\d{9,10})$/.test(value);
  const scope = document.querySelector('[data-myd-contact-scope="true"]') ||
    Array.from(document.querySelectorAll('[role="dialog"], dialog')).find(visible);
  if (!scope) return false;
  for (const link of scope.querySelectorAll('a[href^="tel:"]')) {
    if (visible(link) && valid(digits(link.getAttribute('href').slice(4)))) return true;
  }
  const pattern = /(?:(?:\+?98|0098)[\s-]*)?0?9(?:[\s-]*[۰-۹٠-٩\d]){9}|0[۰-۹٠-٩\d]{2,3}(?:[\s-]*[۰-۹٠-٩\d]){7,8}/g;
  for (const node of scope.querySelectorAll('button, [role="button"], span, div')) {
    if (!visible(node)) continue;
    const value = node.innerText || '';
    if (!value || value.length > 40) continue;
    for (const match of value.matchAll(pattern)) if (valid(digits(match[0]))) return true;
  }
  return false;
}""";


def reveal_contact_number(page, timeout_ms=7000):
    """Click the exact visible contact control and wait for a rendered phone number."""
    if page.evaluate(PHONE_VISIBLE_JS):
        return "already_visible"
    result = page.evaluate(CONTACT_BUTTON_CLICK_JS) or {}
    status = result.get("status", "not_found")
    if status != "clicked":
        return status
    try:
        page.wait_for_function(PHONE_VISIBLE_JS, timeout=timeout_ms)
    except Exception as exc:
        # A timeout is a per-ad contact failure, not a reason to discard other details.
        if isinstance(exc, PlaywrightTimeoutError):
            return "number_not_found"
        raise
    return "revealed"


def extract_detail_payload(page, expected_url):
    """Reveal the visible contact number when available, then read the ad snapshot."""
    phone_status = reveal_contact_number(page)
    raw = page.evaluate(DETAIL_PAYLOAD_JS)
    raw["phone_status"] = phone_status
    return parse_detail_payload(raw, expected_url=expected_url)
