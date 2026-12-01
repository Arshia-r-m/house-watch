"""Small image helpers."""
import io

from PIL import ImageDraw


def to_jpeg(img, max_side=None, quality=85):
    """JPEG bytes, optionally shrunk so the longest side is `max_side`."""
    if max_side:
        img = img.copy()
        img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def annotate(img, detections):
    """Copy of `img` with a red box and confidence around each person."""
    img = img.copy()
    d = ImageDraw.Draw(img)
    for det in detections:
        x1, y1, x2, y2 = det.box
        d.rectangle([x1, y1, x2, y2], outline=(255, 40, 40), width=3)
        d.text((x1 + 4, y1 + 4), f"person {det.score:.0%}", fill=(255, 40, 40))
    return img
