import io
import logging
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

from src.services.creative_instructions import EnhancementSpec

logger = logging.getLogger(__name__)


def enhance_product_image(
    image_bytes: bytes,
    price_text: str,
    output_path: Path,
    spec: Optional[EnhancementSpec] = None,
) -> None:
    """Remove background (when rembg available) and apply price/overlay per spec."""
    enhancement = spec or EnhancementSpec()
    image = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    processed = _remove_background(image)

    if enhancement.extra_overlay_text:
        processed = _add_banner_text(processed, enhancement.extra_overlay_text)

    if enhancement.show_price and price_text and price_text != "—":
        processed = _add_price_badge(processed, price_text, enhancement)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    processed.save(output_path, format="PNG")


def _rembg_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("onnxruntime") is not None
    except Exception:
        return False


def _remove_background(image: Image.Image) -> Image.Image:
    if not _rembg_available():
        logger.info(
            "Background removal skipped (install rembg[cpu] for transparent backgrounds)."
        )
        return image
    try:
        from rembg import remove

        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        result_bytes = remove(buffer.getvalue())
        return Image.open(io.BytesIO(result_bytes)).convert("RGBA")
    except Exception as exc:
        logger.warning("rembg failed, using original image: %s", exc)
        return image


def _badge_coordinates(
    image: Image.Image, box_w: int, box_h: int, padding: int, position: str
) -> tuple[int, int, int, int]:
    if position == "top_left":
        x1, y1 = padding, padding
    elif position == "top_right":
        x1, y1 = image.width - box_w - padding, padding
    elif position == "bottom_left":
        x1, y1 = padding, image.height - box_h - padding
    else:
        x1, y1 = image.width - box_w - padding, image.height - box_h - padding
    return x1, y1, x1 + box_w, y1 + box_h


def _add_price_badge(
    image: Image.Image, price_text: str, spec: EnhancementSpec
) -> Image.Image:
    base_size = max(18, image.width // 22)
    font = _load_font(int(base_size * spec.font_scale))
    display_price = price_text.strip()
    padding = max(12, image.width // 40)

    draw = ImageDraw.Draw(image)
    bbox = draw.textbbox((0, 0), display_price, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    box_w = text_w + padding * 2
    box_h = text_h + padding * 2
    x1, y1, x2, y2 = _badge_coordinates(
        image, box_w, box_h, padding, spec.price_position
    )

    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    overlay_draw.rounded_rectangle(
        (x1, y1, x2, y2),
        radius=12,
        fill=spec.badge_rgba,
    )
    image = Image.alpha_composite(image, overlay)
    draw = ImageDraw.Draw(image)
    draw.text(
        (x1 + padding, y1 + padding),
        display_price,
        fill=spec.text_rgba,
        font=font,
    )
    return image


def _add_banner_text(image: Image.Image, banner_text: str) -> Image.Image:
    draw = ImageDraw.Draw(image)
    font = _load_font(max(16, image.width // 28))
    padding = max(10, image.width // 50)
    text = banner_text.strip()[:40]
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    x1 = padding
    y1 = padding
    x2 = x1 + text_w + padding * 2
    y2 = y1 + text_h + padding * 2

    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    overlay_draw.rounded_rectangle(
        (x1, y1, x2, y2),
        radius=10,
        fill=(220, 38, 38, 230),
    )
    image = Image.alpha_composite(image, overlay)
    draw = ImageDraw.Draw(image)
    draw.text((x1 + padding, y1 + padding), text, fill=(255, 255, 255, 255), font=font)
    return image


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "arial.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()
