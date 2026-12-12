"""Server-validated CAPTCHA for the sign-in form.

Stateless challenge: the id carries an expiry and a random nonce and is signed with the server secret together with the
answer, so the server never stores the answer and a tampered id cannot be validated. A solved challenge works once (the
nonce is recorded). The image is drawn with Pillow (letters without look-alikes, noise lines, per-letter rotation).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import random
import secrets
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..security import get_secret

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "DejaVuSans-Bold.ttf"


def _sig(exp: int, nonce: str, answer: str) -> str:
    return hmac.new(get_secret().encode(), f"captcha|{exp}|{nonce}|{answer.upper()}".encode(), hashlib.sha256).hexdigest()[:32]


def _image(text: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    rnd = random.SystemRandom()
    width, height = 180, 60
    img = Image.new("RGB", (width, height), (244, 246, 250))
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONT), 34)
    for _ in range(7):  # noise lines
        draw.line([(rnd.randint(0, width), rnd.randint(0, height)), (rnd.randint(0, width), rnd.randint(0, height))], fill=(rnd.randint(90, 170),) * 3, width=1)
    for i, ch in enumerate(text):
        tile = Image.new("RGBA", (40, 50), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((6, 4), ch, font=font, fill=(rnd.randint(20, 80), rnd.randint(40, 90), rnd.randint(60, 110), 255))
        tile = tile.rotate(rnd.randint(-22, 22), expand=1, resample=Image.BICUBIC)
        img.paste(tile, (8 + i * 28, rnd.randint(0, 8)), tile)
    for _ in range(90):  # speckles
        draw.point((rnd.randint(0, width - 1), rnd.randint(0, height - 1)), fill=(rnd.randint(60, 160),) * 3)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def new_challenge() -> dict:
    answer = "".join(secrets.choice(ALPHABET) for _ in range(5))
    exp = int(time.time()) + settings.captcha_ttl_seconds
    nonce = secrets.token_hex(8)
    return {"id": f"{exp}.{nonce}.{_sig(exp, nonce, answer)}", "image": "data:image/png;base64," + base64.b64encode(_image(answer)).decode(),
            "expires_in": settings.captcha_ttl_seconds}


def verify(db: Session, captcha_id: str, answer: str) -> bool:
    """True when the answer solves a fresh challenge. Every challenge allows exactly ONE attempt (it is consumed before the
    answer is compared), so a bot cannot guess letters against the same image."""
    try:
        exp_s, nonce, sig = captcha_id.split(".")
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < time.time() or len(nonce) > 32:
        return False
    db.query(models.CaptchaUse).filter(models.CaptchaUse.at < models.utcnow() - timedelta(seconds=settings.captcha_ttl_seconds * 2)).delete()
    try:
        db.add(models.CaptchaUse(nonce=nonce))
        db.commit()
    except IntegrityError:  # already used
        db.rollback()
        return False
    return bool(answer) and hmac.compare_digest(sig, _sig(exp, nonce, answer.strip()))
