import json
import logging
import re
from dataclasses import dataclass
from html import unescape
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-IN,en-US;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}


@dataclass
class PdpScrapeResult:
    pdp_url: str
    product_title: str
    product_price: str
    image_url: str
    image_bytes: bytes


class PdpScrapeError(Exception):
    pass


def scrape_pdp(pdp_url: str) -> PdpScrapeResult:
    normalized = normalize_pdp_url(pdp_url)
    host = urlparse(normalized).netloc.lower()

    if "amazon." in host:
        return _scrape_amazon(normalized)
    if "nykaa.com" in host:
        return _scrape_nykaa(normalized)
    return _scrape_generic(normalized)


def normalize_pdp_url(url: str) -> str:
    value = url.strip().strip("<>").strip("\"'")
    value = re.sub(r"[\]\),.;!?]+(?=(?:\s|$))", "", value)
    value = re.sub(r"\s+", "", value)
    if not value.startswith(("http://", "https://")):
        value = f"https://{value}"

    parsed = urlparse(value)
    if not parsed.scheme or not parsed.netloc or "." not in parsed.netloc:
        raise PdpScrapeError(
            "Invalid PDP URL. Use a full link like "
            "https://www.nykaa.com/... or https://www.amazon.in/..."
        )
    return value


def _browser_headers(referer: Optional[str] = None) -> Dict[str, str]:
    headers = dict(DEFAULT_HEADERS)
    if referer:
        headers["Referer"] = referer
    return headers


def _fetch_html(url: str, referer: Optional[str] = None) -> str:
    parsed = urlparse(url)
    referer = referer or f"{parsed.scheme}://{parsed.netloc}/"
    try:
        with httpx.Client(
            timeout=30.0,
            follow_redirects=True,
            headers=_browser_headers(referer),
        ) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.text
    except httpx.ConnectError as exc:
        host = parsed.netloc or url
        raise PdpScrapeError(
            f"Could not reach {host}. Check your network connection and that the URL "
            f"is correct. ({exc})"
        ) from exc
    except httpx.HTTPError as exc:
        raise PdpScrapeError(f"Failed to fetch PDP page: {exc}") from exc


def _fetch_json(url: str, headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    try:
        with httpx.Client(
            timeout=30.0,
            follow_redirects=True,
            headers=headers or DEFAULT_HEADERS,
        ) as client:
            response = client.get(url)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise PdpScrapeError("Unexpected API response from product page.")
            return payload
    except httpx.ConnectError as exc:
        raise PdpScrapeError(
            f"Could not reach product API. Check your network connection. ({exc})"
        ) from exc
    except httpx.HTTPError as exc:
        raise PdpScrapeError(f"Failed to fetch product data: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PdpScrapeError("Product page returned invalid JSON.") from exc


def _download_image(image_url: str) -> bytes:
    parsed = urlparse(image_url)
    if not parsed.scheme or not parsed.netloc:
        raise PdpScrapeError(f"Invalid product image URL: {image_url}")

    referer = f"{parsed.scheme}://{parsed.netloc}/"
    try:
        with httpx.Client(
            timeout=60.0,
            follow_redirects=True,
            headers=_browser_headers(referer),
        ) as client:
            response = client.get(image_url)
            response.raise_for_status()
            content_type = response.headers.get("content-type", "")
            if "image" not in content_type and not image_url.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp", ".gif")
            ):
                raise PdpScrapeError("URL did not return an image.")
            return response.content
    except httpx.ConnectError as exc:
        raise PdpScrapeError(
            f"Could not download product image from {parsed.netloc}. ({exc})"
        ) from exc
    except httpx.HTTPError as exc:
        raise PdpScrapeError(f"Failed to download product image: {exc}") from exc


def _scrape_amazon(url: str) -> PdpScrapeResult:
    html = _fetch_html(url)
    title = _extract_amazon_title(html) or _extract_title(html) or "Product"
    price = _extract_amazon_price(html) or _extract_price(html) or "—"
    image_url = _extract_amazon_image(html) or _extract_image_url(html, url)
    if not image_url:
        raise PdpScrapeError(
            "Could not find a product image on this Amazon page. "
            "The page may require login or block automated access."
        )

    image_bytes = _download_image(image_url)
    return PdpScrapeResult(
        pdp_url=url,
        product_title=title,
        product_price=price,
        image_url=image_url,
        image_bytes=image_bytes,
    )


def _scrape_nykaa(url: str) -> PdpScrapeResult:
    product_id = _extract_nykaa_product_id(url)
    if not product_id:
        raise PdpScrapeError(
            "Could not read Nykaa product ID from URL. "
            "Use a link like https://www.nykaa.com/.../p/465236"
        )

    api_url = (
        "https://www.nykaa.com/app-api/index.php/products/details"
        f"?product_id={product_id}"
    )
    payload = _fetch_json(
        api_url,
        headers={
            "User-Agent": "NykaaAndroid/1.0",
            "Accept": "application/json",
        },
    )
    if payload.get("status") != "success":
        message = payload.get("message") or "Nykaa product lookup failed."
        raise PdpScrapeError(str(message))

    product = payload.get("response")
    if not isinstance(product, dict):
        raise PdpScrapeError("Nykaa returned an empty product response.")

    title = (
        product.get("product_title")
        or product.get("name")
        or product.get("title")
        or "Product"
    )
    price = _format_nykaa_price(product)
    image_url = product.get("image_url")
    if not image_url and isinstance(product.get("all_images"), dict):
        images = product["all_images"]
        image_url = images.get("0") or next(iter(images.values()), None)
    if not image_url:
        raise PdpScrapeError("Nykaa product has no image in the API response.")

    image_bytes = _download_image(str(image_url))
    return PdpScrapeResult(
        pdp_url=url,
        product_title=str(title).strip(),
        product_price=price,
        image_url=str(image_url),
        image_bytes=image_bytes,
    )


def _scrape_generic(url: str) -> PdpScrapeResult:
    html = _fetch_html(url)
    title = _extract_title(html) or "Product"
    price = _extract_price(html) or "—"
    image_url = _extract_image_url(html, url)
    if not image_url:
        raise PdpScrapeError("Could not find a product image on this PDP page.")

    image_bytes = _download_image(image_url)
    return PdpScrapeResult(
        pdp_url=url,
        product_title=title,
        product_price=price,
        image_url=image_url,
        image_bytes=image_bytes,
    )


def _extract_nykaa_product_id(url: str) -> Optional[str]:
    match = re.search(r"/p/(\d+)", url)
    if match:
        return match.group(1)
    match = re.search(r"[?&]productId=(\d+)", url, flags=re.IGNORECASE)
    if match:
        return match.group(1)
    return None


def _format_nykaa_price(product: Dict[str, Any]) -> str:
    final_price = product.get("final_price") or product.get("offer_price")
    list_price = product.get("price")
    amount = final_price or list_price
    if amount is None:
        return "—"
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return str(amount)
    return f"₹{int(round(value)):,}"


def _extract_amazon_title(html: str) -> Optional[str]:
    match = re.search(r'id="productTitle"[^>]*>\s*([^<]+)\s*<', html, flags=re.IGNORECASE)
    if match:
        return _clean_text(match.group(1))
    return None


def _extract_amazon_price(html: str) -> Optional[str]:
    patterns = [
        r"₹\s*([0-9][0-9,]*(?:\.[0-9]{2})?)",
        r'class="a-price-whole"[^>]*>([0-9,]+)',
        r'"priceAmount"\s*:\s*([0-9.]+)',
    ]
    for pattern in patterns:
        match = re.search(pattern, html)
        if match:
            value = match.group(1).replace(",", "")
            return f"₹{value}"
    return None


def _extract_amazon_image(html: str) -> Optional[str]:
    patterns = [
        r'"hiRes"\s*:\s*"([^"]+)"',
        r'"large"\s*:\s*"(https://[^"]+\.(?:jpg|jpeg|png|webp))"',
        r'data-old-hires="([^"]+)"',
        r'id="landingImage"[^>]+src="([^"]+)"',
        r'id="imgBlkFront"[^>]+src="([^"]+)"',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE)
        if match:
            image_url = unescape(match.group(1))
            if image_url and not image_url.endswith(".gif"):
                return image_url
    return None


def _extract_title(html: str) -> Optional[str]:
    patterns = [
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']',
        r'<meta[^>]+name=["\']twitter:title["\'][^>]+content=["\']([^"\']+)["\']',
        r"<title>([^<]+)</title>",
        r'itemprop=["\']name["\'][^>]*content=["\']([^"\']+)["\']',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE)
        if match:
            return _clean_text(match.group(1))
    return None


def _extract_price(html: str) -> Optional[str]:
    for block in _json_ld_blocks(html):
        price = _price_from_json_ld(block)
        if price:
            return price

    patterns = [
        r'itemprop=["\']price["\'][^>]*content=["\']([^"\']+)["\']',
        r'itemprop=["\']price["\'][^>]*>([^<]+)<',
        r'"price"\s*:\s*"?([0-9]+(?:\.[0-9]{1,2})?)"?',
        r'class=["\'][^"\']*price[^"\']*["\'][^>]*>([^<]{1,32})<',
        r'(?:₹|Rs\.?|\$|€|£)\s*([0-9][0-9,]*(?:\.[0-9]{2})?)',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE)
        if match:
            value = _clean_text(match.group(1))
            if value:
                if re.match(r"^[\d.,]+$", value):
                    return f"₹{value}" if "₹" in html or "INR" in html else f"${value}"
                return value
    return None


def _extract_image_url(html: str, page_url: str) -> Optional[str]:
    candidates: List[str] = []
    patterns = [
        r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image(?::secure_url)?["\']',
        r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
        r'itemprop=["\']image["\'][^>]+(?:src|content)=["\']([^"\']+)["\']',
        r'<link[^>]+rel=["\']image_src["\'][^>]+href=["\']([^"\']+)["\']',
        r'<img[^>]+class=["\'][^"\']*(?:product|pdp|hero|primary)[^"\']*["\'][^>]+src=["\']([^"\']+)["\']',
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, html, flags=re.IGNORECASE):
            candidates.append(_absolute_url(page_url, unescape(match.group(1))))

    for block in _json_ld_blocks(html):
        image = block.get("image")
        if isinstance(image, str):
            candidates.append(_absolute_url(page_url, image))
        elif isinstance(image, list) and image:
            first = image[0]
            if isinstance(first, str):
                candidates.append(_absolute_url(page_url, first))
            elif isinstance(first, dict) and first.get("url"):
                candidates.append(_absolute_url(page_url, first["url"]))

    for candidate in candidates:
        if candidate and not candidate.endswith(".svg"):
            return candidate
    return candidates[0] if candidates else None


def _absolute_url(page_url: str, value: str) -> str:
    if value.startswith(("http://", "https://")):
        return value
    parsed = urlparse(page_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    if value.startswith("//"):
        return f"{parsed.scheme}:{value}"
    if value.startswith("/"):
        return f"{base}{value}"
    return f"{base}/{value.lstrip('/')}"


def _json_ld_blocks(html: str) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    for match in re.finditer(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        raw = match.group(1).strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            blocks.extend(item for item in data if isinstance(item, dict))
        elif isinstance(data, dict):
            blocks.append(data)
    return blocks


def _price_from_json_ld(block: Dict[str, Any]) -> Optional[str]:
    offers = block.get("offers")
    if isinstance(offers, dict):
        return _format_price_value(offers.get("price"), offers.get("priceCurrency"))
    if isinstance(offers, list) and offers:
        first = offers[0]
        if isinstance(first, dict):
            return _format_price_value(first.get("price"), first.get("priceCurrency"))
    return _format_price_value(block.get("price"), block.get("priceCurrency"))


def _format_price_value(price: Any, currency: Any) -> Optional[str]:
    if price is None:
        return None
    price_str = str(price).strip()
    if not price_str:
        return None
    currency_code = (currency or "").upper()
    symbols = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}
    prefix = symbols.get(currency_code, f"{currency_code} " if currency_code else "")
    if prefix and not price_str.startswith(prefix):
        return f"{prefix}{price_str}"
    return price_str


def _clean_text(value: str) -> str:
    return unescape(re.sub(r"\s+", " ", value)).strip()
