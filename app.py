# -*- coding: utf-8 -*-
"""
오늘의 운세 블로그 메이커 (Streamlit)
- 띠별 / 별자리별 오늘의 운세를 Gemini로 생성
- 짧게 / 길게 2가지 버전
- 캐릭터가 들어간 블로그용 카드 이미지(JPG) 생성 + 개별/ZIP 다운로드
- Gemini 3.6 Flash -> (한도 소진/오류 시) Gemini 3.5 Flash Lite 자동 전환
"""
import io
import json
import math
import os
import random
import re
import zipfile
import datetime as dt
from functools import lru_cache
from pathlib import Path

import streamlit as st
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).parent
W = 1080          # 카드 가로 폭 (px)
M = 72            # 좌우 여백
PANEL_TOP = 800   # 본문 패널 시작 y
MIN_H = 1350      # 카드 최소 높이 (4:5)

DEFAULT_MODELS = ["gemini-3.6-flash", "gemini-3.5-flash-lite"]

# 띠별 운세에 표시할 출생연도 범위 (성인만 표시)
MIN_BIRTH_YEAR = 1948   # 가장 윗세대 (원하면 1960 등으로 변경)
ADULT_AGE = 19          # 만 19세 미만(미성년)은 제외

# ───────────────────────── 데이터 ─────────────────────────
ZODIAC_NAMES = ["쥐", "소", "호랑이", "토끼", "용", "뱀", "말", "양", "원숭이", "닭", "개", "돼지"]
ZODIAC_ASCII = ["rat", "ox", "tiger", "rabbit", "dragon", "snake", "horse", "sheep", "monkey", "rooster", "dog", "pig"]
ZODIAC_EMOJI = ["🐭", "🐮", "🐯", "🐰", "🐲", "🐍", "🐴", "🐑", "🐵", "🐔", "🐶", "🐷"]

STAR_DATA = [
    ("양자리", "aries", "🐏", "♈", "3/21 ~ 4/19"),
    ("황소자리", "taurus", "🐂", "♉", "4/20 ~ 5/20"),
    ("쌍둥이자리", "gemini", "👯", "♊", "5/21 ~ 6/21"),
    ("게자리", "cancer", "🦀", "♋", "6/22 ~ 7/22"),
    ("사자자리", "leo", "🦁", "♌", "7/23 ~ 8/22"),
    ("처녀자리", "virgo", "🧚", "♍", "8/23 ~ 9/22"),
    ("천칭자리", "libra", "⚖", "♎", "9/23 ~ 10/22"),
    ("전갈자리", "scorpio", "🦂", "♏", "10/23 ~ 11/22"),
    ("사수자리", "sagittarius", "🏹", "♐", "11/23 ~ 12/24"),
    ("염소자리", "capricorn", "🐐", "♑", "12/25 ~ 1/19"),
    ("물병자리", "aquarius", "🏺", "♒", "1/20 ~ 2/18"),
    ("물고기자리", "pisces", "🐟", "♓", "2/19 ~ 3/20"),
]

THEMES = {
    "달빛 보라": dict(top="#2b2260", bottom="#8a67d8", accent="#5b3fb0", accent2="#b79cff", ink="#241c4a",
                    on_bg="#ffffff", chip="#efe9ff", tipbg="#f3eeff", star="#ffb703", star_off="#d9d4ea"),
    "벚꽃 핑크": dict(top="#e8689a", bottom="#ffbfd6", accent="#c2306b", accent2="#ff9ec0", ink="#4a1830",
                    on_bg="#ffffff", chip="#ffe6ef", tipbg="#fff0f5", star="#ffb703", star_off="#f1d3de"),
    "민트 숲": dict(top="#0f6b62", bottom="#86dcc0", accent="#0f8f80", accent2="#7fd6b9", ink="#0b2f2b",
                  on_bg="#ffffff", chip="#e1f6ef", tipbg="#ebfaf5", star="#ffb703", star_off="#cfe5de"),
    "골드 선셋": dict(top="#ff6f3c", bottom="#ffd56e", accent="#d9531e", accent2="#ffb36b", ink="#4a2008",
                    on_bg="#ffffff", chip="#fff0d9", tipbg="#fff6e6", star="#f59e0b", star_off="#efdcc0"),
    "메디엄 틸": dict(top="#0b2334", bottom="#0f9a8c", accent="#0f9a8c", accent2="#d8b879", ink="#0b2334",
                    on_bg="#ffffff", chip="#e3f4f2", tipbg="#eef8f7", star="#d8b879", star_off="#d2dfe0"),
}


def _max_birth_year() -> int:
    try:
        from zoneinfo import ZoneInfo
        this_year = dt.datetime.now(ZoneInfo("Asia/Seoul")).year
    except Exception:
        this_year = dt.date.today().year
    return this_year - ADULT_AGE


def years_list(i: int):
    """i번째 띠(쥐=0)의 출생연도 목록 (MIN_BIRTH_YEAR ~ 성인 최연소 출생연도)"""
    return [y for y in range(MIN_BIRTH_YEAR, _max_birth_year() + 1) if (y - 4) % 12 == i]


def years_for(i: int) -> str:
    return "·".join(f"{y % 100:02d}" for y in years_list(i)) + "년생"


def get_signs(kind: str):
    """kind: 'zodiac' | 'star' -> 공통 dict 리스트"""
    out = []
    if kind == "zodiac":
        for i, n in enumerate(ZODIAC_NAMES):
            out.append(dict(name=f"{n}띠", ascii=ZODIAC_ASCII[i], emoji=ZODIAC_EMOJI[i], badge=None,
                            sub=years_for(i), prompt_sub=years_for(i), years=years_list(i)))
    else:
        for n, a, e, b, rng in STAR_DATA:
            out.append(dict(name=n, ascii=a, emoji=e, badge=b, sub=rng, prompt_sub=rng))
    return out


# ───────────────────────── 폰트 / 이모지 / 이미지 유틸 ─────────────────────────
BOLD_FONTS = [
    BASE_DIR / "assets/fonts/bold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumSquareRoundEB.ttf",
    "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf",
    "/usr/share/fonts/truetype/nanum/NanumBarunGothicBold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/malgunbd.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
]
REG_FONTS = [
    BASE_DIR / "assets/fonts/regular.ttf",
    "/usr/share/fonts/truetype/nanum/NanumSquareRoundR.ttf",
    "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/malgun.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
]
EMOJI_FONTS = [
    BASE_DIR / "assets/fonts/NotoColorEmoji.ttf",
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
    "C:/Windows/Fonts/seguiemj.ttf",
    "/System/Library/Fonts/Apple Color Emoji.ttc",
]


@lru_cache(maxsize=64)
def get_font(size: int, bold: bool = False):
    cands = (BOLD_FONTS + REG_FONTS) if bold else (REG_FONTS + BOLD_FONTS)
    for p in cands:
        if Path(p).exists():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


@lru_cache(maxsize=1)
def _emoji_font():
    for p in EMOJI_FONTS:
        if Path(p).exists():
            for size in (109, 136, 128, 160, 96):
                try:
                    return ImageFont.truetype(str(p), size), size
                except OSError:
                    continue
    return None


@lru_cache(maxsize=128)
def emoji_img(ch: str, px: int):
    """컬러 이모지를 RGBA 이미지로 렌더 (실패 시 None)"""
    ef = _emoji_font()
    if not ef:
        return None
    font, size = ef
    try:
        canvas = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        ImageDraw.Draw(canvas).text((size // 2, size // 2), ch, font=font, embedded_color=True)
        bbox = canvas.getbbox()
        if not bbox:
            return None
        im = canvas.crop(bbox)
        scale = px / max(im.size)
        return im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
    except Exception:
        return None


def character_img(sign: dict, px: int):
    """assets/characters/{ascii}.png 가 있으면 우선 사용, 없으면 이모지"""
    custom = BASE_DIR / "assets" / "characters" / f"{sign['ascii']}.png"
    if custom.exists():
        try:
            im = Image.open(custom).convert("RGBA")
            scale = px / max(im.size)
            return im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
        except Exception:
            pass
    return emoji_img(sign["emoji"], px)


def _hex(c: str):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def gradient(w, h, top, bot):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    t, b = _hex(top), _hex(bot)
    for y in range(h):
        r = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(t[i] + (b[i] - t[i]) * r) for i in range(3)))
    return img.convert("RGBA")


def rrect(base, box, radius, fill, outline=None, width=0):
    x0, y0, x1, y1 = [int(v) for v in box]
    ov = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius=radius,
                                         fill=fill, outline=outline, width=width)
    base.alpha_composite(ov, (x0, y0))


def ellipse_a(base, cx, cy, r, fill, outline=None, width=0):
    ov = Image.new("RGBA", (2 * r + 2, 2 * r + 2), (0, 0, 0, 0))
    ImageDraw.Draw(ov).ellipse((0, 0, 2 * r, 2 * r), fill=fill, outline=outline, width=width)
    base.alpha_composite(ov, (int(cx - r), int(cy - r)))


def sparkle(d, cx, cy, r, fill):
    k = 0.25
    pts = [(cx, cy - r), (cx + r * k, cy - r * k), (cx + r, cy), (cx + r * k, cy + r * k),
           (cx, cy + r), (cx - r * k, cy + r * k), (cx - r, cy), (cx - r * k, cy - r * k)]
    d.polygon(pts, fill=fill)


def star_poly(cx, cy, r):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def draw_stars(d, x, cy, score, r, gap, on, off):
    for i in range(5):
        d.polygon(star_poly(x + r + i * (2 * r + gap), cy, r), fill=on if i < score else off)
    return 5 * 2 * r + 4 * gap


def wrap(text, font, max_w):
    lines = []
    for para in str(text).split("\n"):
        cur = ""
        for word in para.split(" "):
            trial = f"{cur} {word}".strip() if cur else word
            if font.getlength(trial) <= max_w:
                cur = trial
                continue
            if cur:
                lines.append(cur)
            cur = ""
            for ch in word:
                if font.getlength(cur + ch) <= max_w:
                    cur += ch
                else:
                    lines.append(cur)
                    cur = ch
        lines.append(cur)
    return lines


def ellipsize(text, font, max_w):
    if font.getlength(text) <= max_w:
        return text
    while text and font.getlength(text + "…") > max_w:
        text = text[:-1]
    return text + "…"


def decor(base, H, seed):
    rnd = random.Random(seed)
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for _ in range(5):
        r = rnd.randint(120, 260)
        x, y = rnd.randint(-60, W + 60), rnd.randint(0, H)
        od.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 22))
    for _ in range(28):
        x, y = rnd.randint(20, W - 20), rnd.randint(20, H - 20)
        sparkle(od, x, y, rnd.randint(8, 22), (255, 255, 255, rnd.randint(90, 190)))
    base.alpha_composite(ov)


def to_jpg(img, quality=95) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality, subsampling=0, optimize=True)
    return buf.getvalue()


def paste_char(base, sign, cx, cy, px):
    im = character_img(sign, px)
    if im is not None:
        base.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))
        return True
    return False


# ───────────────────────── 카드 렌더링 ─────────────────────────
def _fonts(long_):
    body = 33 if long_ else 40
    return dict(pill=get_font(30), head=get_font(64, True), name=get_font(78, True), sub=get_font(30),
                title=get_font(46, True), body=get_font(body), body_size=body, label=get_font(30, True),
                chip=get_font(28, True), tipl=get_font(22, True), tip=get_font(30),
                foot=get_font(34, True), disc=get_font(24),
                lead=get_font(32), lead_size=32, yr=get_font(32 if not long_ else 29),
                yr_size=32 if not long_ else 29, yrlabel=get_font(26, True))


def content_flow(ctx, f, base, d, y0):
    """본문 패널 내용. d=None 이면 높이만 계산. 패널 하단 y 반환."""
    th = THEMES[ctx["theme"]]
    item = ctx["item"]
    long_ = ctx["length"] == "long"
    tw = W - 2 * M - 96
    cx, xl = W // 2, M + 48
    y = y0 + 44

    for ln in wrap(item["title"], f["title"], tw)[:3]:
        if d:
            d.text((cx, y), ln, font=f["title"], fill=th["accent"], anchor="mt")
        y += 62
    y += 14
    if d:
        d.line([(cx - 60, y), (cx + 60, y)], fill=th["accent2"], width=4)
    y += 28

    is_z = bool(ctx["sign"].get("years"))
    body_font = f["lead"] if is_z else f["body"]
    lh = int((f["lead_size"] if is_z else f["body_size"]) * 1.55)
    for ln in wrap(item["body"], body_font, tw):
        if d:
            if long_ and not is_z:
                d.text((xl, y), ln, font=body_font, fill=th["ink"], anchor="lt")
            else:
                d.text((cx, y), ln, font=body_font, fill=th["ink"], anchor="mt")
        y += lh
    y += 30

    if is_z:
        # 출생연도별 개별 운세
        tx, tww = xl + 176, tw - 176
        ylh = int(f["yr_size"] * 1.5)
        for yr in item["years"]:
            lines = wrap(yr["text"], f["yr"], tww)
            rh = max(len(lines) * ylh, 84)
            if d:
                rrect(base, (xl, y, xl + 150, y + 46), 23, _hex(th["accent"]) + (255,))
                d.text((xl + 75, y + 23), yr["label"], font=f["yrlabel"], fill="#ffffff", anchor="mm")
                draw_stars(d, xl + 24, y + 68, int(yr["score"]), 9, 3, th["star"], th["star_off"])
                for k, ln in enumerate(lines):
                    d.text((tx, y + k * ylh), ln, font=f["yr"], fill=th["ink"], anchor="lt")
                d.line([(xl, y + rh + 10), (xl + tw, y + rh + 10)], fill=_hex(th["chip"]), width=2)
            y += rh + 22
        y += 8

    if long_ and not is_z:
        cols = [xl, xl + tw // 2 + 10]
        order = ["재물", "애정", "건강", "직장"]
        for r in range(2):
            for c in range(2):
                k = order[r * 2 + c]
                sc = int(item["scores"].get(k, 3))
                if d:
                    d.text((cols[c], y + 30), k, font=f["label"], fill=th["ink"], anchor="lm")
                    draw_stars(d, cols[c] + 90, y + 30, sc, 13, 5, th["star"], th["star_off"])
            y += 64
        y += 22
    if long_:
        tip = item.get("tip", "").strip()
        if tip:
            tl = wrap(tip, f["tip"], tw - 56)[:3]
            bh = 44 + len(tl) * 44 + 22
            if d:
                rrect(base, (xl, y, xl + tw, y + bh), 28, _hex(th["tipbg"]) + (255,))
                d.text((xl + 28, y + 28), "TODAY'S TIP", font=f["tipl"], fill=th["accent"], anchor="lm")
                for i, ln in enumerate(tl):
                    d.text((xl + 28, y + 52 + i * 44), ln, font=f["tip"], fill=th["ink"], anchor="lt")
            y += bh + 28

    # 행운 칩
    chips = [("행운의 색", item.get("lucky_color", ""), item.get("lucky_color_hex")),
             ("행운의 숫자", str(item.get("lucky_number", "")), None)]
    if long_ and item.get("lucky_item"):
        chips.append(("행운의 아이템", item["lucky_item"], None))
    chips = [c for c in chips if c[1]]
    rows, cur, cur_w = [], [], 0
    for lab, val, hx in chips:
        txt = f"{lab}  {val}"
        w = int(f["chip"].getlength(txt)) + 56 + (34 if hx else 0)
        if cur and cur_w + 14 + w > tw:
            rows.append(cur)
            cur, cur_w = [], 0
        cur.append((txt, w, hx))
        cur_w += w + (14 if len(cur) > 1 else 0)
    if cur:
        rows.append(cur)
    for row in rows:
        total = sum(c[1] for c in row) + 14 * (len(row) - 1)
        x = cx - total // 2
        for txt, w, hx in row:
            if d:
                rrect(base, (x, y, x + w, y + 60), 30, _hex(th["chip"]) + (255,))
                tx = x + 28
                if hx:
                    ellipse_a(base, x + 28 + 12, y + 30, 12, _hex(hx) + (255,), outline=(0, 0, 0, 40), width=2)
                    tx += 34
                d.text((tx, y + 30), txt, font=f["chip"], fill=th["ink"], anchor="lm")
            x += w + 14
        y += 74
    return y + 30


def render_card_jpg(ctx: dict) -> bytes:
    th = THEMES[ctx["theme"]]
    long_ = ctx["length"] == "long"
    f = _fonts(long_)
    sign = ctx["sign"]

    bottom = content_flow(ctx, f, None, None, PANEL_TOP)
    H = max(MIN_H, bottom + 40 + 130)

    base = gradient(W, H, th["top"], th["bottom"])
    decor(base, H, sign["name"])
    d = ImageDraw.Draw(base)

    # 날짜 pill
    pw = int(f["pill"].getlength(ctx["date_label"])) + 64
    rrect(base, ((W - pw) // 2, 52, (W + pw) // 2, 108), 28, (255, 255, 255, 60))
    d.text((W // 2, 80), ctx["date_label"], font=f["pill"], fill=th["on_bg"], anchor="mm")
    d.text((W // 2, 128), ctx["heading"], font=f["head"], fill=th["on_bg"], anchor="mt")

    # 캐릭터
    ccx, ccy = W // 2, 400
    ellipse_a(base, ccx, ccy, 164, (255, 255, 255, 70))
    ellipse_a(base, ccx, ccy, 142, (255, 255, 255, 215))
    if not paste_char(base, sign, ccx, ccy, 210):
        d.text((ccx, ccy), sign["name"][0], font=get_font(150, True), fill=th["accent"], anchor="mm")
    if sign.get("badge"):
        bx, by = ccx + 118, ccy + 118
        ellipse_a(base, bx, by, 50, (255, 255, 255, 255), outline=_hex(th["accent2"]) + (255,), width=4)
        if not paste_char(base, dict(emoji=sign["badge"], ascii="__badge__"), bx, by, 56):
            d.text((bx, by), sign["badge"], font=get_font(48, True), fill=th["accent"], anchor="mm")

    d.text((W // 2, 580), sign["name"], font=f["name"], fill=th["on_bg"], anchor="mt")
    d.text((W // 2, 676), sign["sub"], font=f["sub"], fill=th["on_bg"], anchor="mt")
    total = int(ctx["item"]["scores"].get("총운", 3))
    sw = 5 * 40 + 4 * 8
    draw_stars(d, (W - sw) // 2, 750, total, 20, 8, th["star"], (255, 255, 255, 90))

    # 본문 패널
    rrect(base, (M, PANEL_TOP, W - M, bottom), 48, (255, 255, 255, 235))
    d = ImageDraw.Draw(base)
    content_flow(ctx, f, base, d, PANEL_TOP)

    # 푸터
    if ctx.get("blog_name"):
        d.text((W // 2, H - 112), ctx["blog_name"], font=f["foot"], fill=th["on_bg"], anchor="mt")
    d.text((W // 2, H - 60), "운세는 재미로만 즐겨주세요", font=f["disc"], fill=th["on_bg"], anchor="mt")
    return to_jpg(base)


def render_overview_jpg(ctx: dict) -> bytes:
    th = THEMES[ctx["theme"]]
    items, signs = ctx["items"], ctx["signs"]
    f_name, f_sub, f_title = get_font(36, True), get_font(20), get_font(28)
    rowh, gap, top = 132, 14, 340
    H = top + len(items) * (rowh + gap) + 150
    base = gradient(W, H, th["top"], th["bottom"])
    decor(base, H, "overview")
    d = ImageDraw.Draw(base)

    f_pill = get_font(30)
    pw = int(f_pill.getlength(ctx["date_label"])) + 64
    rrect(base, ((W - pw) // 2, 52, (W + pw) // 2, 108), 28, (255, 255, 255, 60))
    d.text((W // 2, 80), ctx["date_label"], font=f_pill, fill=th["on_bg"], anchor="mm")
    d.text((W // 2, 140), ctx["heading"], font=get_font(66, True), fill=th["on_bg"], anchor="mt")
    d.text((W // 2, 232), "한눈에 보기", font=get_font(40), fill=th["on_bg"], anchor="mt")
    d.text((W // 2, 292), "오늘의 총운 한 줄 요약", font=get_font(26), fill=th["on_bg"], anchor="mt")

    for i, (it, sg) in enumerate(zip(items, signs)):
        y = top + i * (rowh + gap)
        rrect(base, (M, y, W - M, y + rowh), 36, (255, 255, 255, 235))
        if not paste_char(base, sg, M + 78, y + rowh // 2, 92):
            d.text((M + 78, y + rowh // 2), sg["name"][0], font=get_font(60, True), fill=th["accent"], anchor="mm")
        d.text((M + 150, y + 22), sg["name"], font=f_name, fill=th["accent"], anchor="lt")
        d.text((M + 150, y + 68), ellipsize(sg["sub"], f_sub, 310), font=f_sub, fill=th["ink"], anchor="lt")
        draw_stars(d, M + 150, y + 104, int(it["scores"].get("총운", 3)), 10, 4, th["star"], th["star_off"])
        lines = wrap(it["title"], f_title, W - 2 * M - 480 - 24)[:2]
        if len(lines) == 2 and f_title.getlength(lines[1]) > W - 2 * M - 480 - 24:
            lines[1] = ellipsize(lines[1], f_title, W - 2 * M - 480 - 24)
        ty = y + rowh // 2 - len(lines) * 20
        for k, ln in enumerate(lines):
            d.text((M + 480, ty + k * 40), ln, font=f_title, fill=th["ink"], anchor="lt")

    if ctx.get("blog_name"):
        d.text((W // 2, H - 112), ctx["blog_name"], font=get_font(34, True), fill=th["on_bg"], anchor="mt")
    d.text((W // 2, H - 60), "운세는 재미로만 즐겨주세요", font=get_font(24), fill=th["on_bg"], anchor="mt")
    return to_jpg(base)


@st.cache_data(show_spinner=False, max_entries=200)
def cached_card(ctx_json: str) -> bytes:
    return render_card_jpg(json.loads(ctx_json))


@st.cache_data(show_spinner=False, max_entries=20)
def cached_overview(ctx_json: str) -> bytes:
    return render_overview_jpg(json.loads(ctx_json))


# ───────────────────────── Gemini ─────────────────────────
EMOJI_RE = re.compile(r"[\U00010000-\U0010ffff\u2600-\u27bf\u2b50\ufe0f\u2665\u2661]")


def clean(s) -> str:
    return EMOJI_RE.sub("", str(s or "")).strip()


def norm_key(s: str) -> str:
    return re.sub(r"(띠|자리)$", "", str(s).strip().replace(" ", ""))


def build_prompt(kind, length, date, signs):
    n = len(signs)
    wd = "월화수목금토일"[date.weekday()]
    common = f"""- 말투는 다정하고 가벼운 ~해요 체, 전체적으로 긍정적이고 따뜻하게.
- 모든 문장, 표현, 행운 요소(색/숫자/아이템)가 서로 겹치지 않게 전부 다르게 쓸 것. 복사한 듯 비슷한 문장 금지.
- 의학·투자·법률에 대한 단정적 조언, 불안 조장, 불행 단정 금지. 안 좋은 운도 "~만 조심하면 괜찮아요"처럼 조언으로 마무리.
- 점수는 한쪽으로 몰리지 않게 분산 (1~5 정수).
- 이모지·특수기호(♥, ★ 등) 사용 금지. 순수 한글/숫자/기본 문장부호만 사용."""
    if kind == "zodiac":
        listing = "\n".join(
            f"- {s['name']}: " + ", ".join(f"{y}년생(약 {date.year - y}세)" for y in s["years"]) for s in signs)
        if length == "short":
            rule = ('· title: 띠 전체 한 줄 요약 12~20자\n'
                    '· body: 띠 총평 1문장 30~50자\n'
                    '· scores: {"총운": 1~5}\n'
                    '· years: 위 목록의 모든 출생연도 각각 {"year": 출생연도(4자리 정수), "score": 1~5, "text": 딱 1문장 30~45자}\n'
                    '· lucky_color, lucky_color_hex(#RRGGBB), lucky_number(1~99 정수)')
        else:
            rule = ('· title: 띠 전체 한 줄 요약 12~22자\n'
                    '· body: 띠 총평 2문장 60~90자\n'
                    '· scores: {"총운": 1~5}\n'
                    '· years: 위 목록의 모든 출생연도 각각 {"year": 출생연도(4자리 정수), "score": 1~5, "text": 2문장 60~80자 (지루하지 않게 핵심만)}\n'
                    '· tip: 띠 전체 행동 팁 한 줄 (40자 이내)\n'
                    '· lucky_color, lucky_color_hex(#RRGGBB), lucky_number(1~99 정수), lucky_item(짧게)')
        extra = ("\n- 같은 띠라도 출생연도마다 나이와 생활 단계(학생, 사회초년생, 직장인, 중장년, 은퇴 전후 등)가 다르다. "
                 "각 출생연도의 운세는 그 나이대에 맞는 구체적 상황(학업, 취업, 직장, 육아, 건강관리, 노후 준비 등)으로 "
                 "서로 완전히 다르게 쓸 것. 출생연도 목록 중 하나라도 빠뜨리면 안 된다.")
        example = ('{"intro": "블로그 도입 인사 1~2문장 (오늘 날짜/요일 느낌 포함)",\n'
                   ' "items": [{"key": "띠 이름 그대로", "title": "...", "body": "...", "scores": {...}, '
                   '"years": [{"year": 1948, "score": 3, "text": "..."}, ...], ...} x ' + str(n) + '개]}')
        head = f"{date.year}년 {date.month}월 {date.day}일 {wd}요일 기준, 아래 {n}개 띠의 '오늘의 운세'를 출생연도별로 작성해줘."
    else:
        listing = "\n".join(f"- {s['name']} ({s['prompt_sub']})" for s in signs)
        if length == "short":
            rule = ('· title: 12~20자의 한 줄 요약\n· body: 딱 2문장, 공백 포함 70~100자\n'
                    '· scores: {"총운": 1~5}\n· lucky_color, lucky_color_hex(#RRGGBB), lucky_number(1~99 정수)')
        else:
            rule = ('· title: 12~22자의 한 줄 요약\n'
                    '· body: 4~5문장, 공백 포함 200~250자. 구체적인 상황 1~2개(출근길, 점심, 연락, 지출 등)를 넣어 지루하지 않게\n'
                    '· scores: {"총운","재물","애정","건강","직장"} 각각 1~5 정수\n· tip: 오늘의 행동 팁 한 줄 (40자 이내)\n'
                    '· lucky_color, lucky_color_hex(#RRGGBB), lucky_number(1~99 정수), lucky_item(짧게)')
        extra = "\n- 총운은 2~5점."
        example = ('{"intro": "블로그 도입 인사 1~2문장 (오늘 날짜/요일 느낌 포함)",\n'
                   ' "items": [{"key": "대상 이름 그대로", "title": "...", "body": "...", "scores": {...}, ...} x ' + str(n) + '개]}')
        head = f"{date.year}년 {date.month}월 {date.day}일 {wd}요일 기준, 아래 {n}개 별자리의 '오늘의 운세'를 작성해줘."
    return f"""너는 네이버 블로그에서 인기 있는 다정한 운세 에디터야.
{head}

대상:
{listing}

작성 규칙:
{common}{extra}

항목별 형식:
{rule}

반드시 아래 JSON만 출력해 (설명, 코드블록 금지):
{example}"""


def parse_json(text: str):
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, flags=re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def _clamp(v, default=3):
    try:
        return max(1, min(5, int(v)))
    except (TypeError, ValueError):
        return default


def normalize(data, signs, length):
    raw = data.get("items") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        raise ValueError("items 형식 오류")
    by = {norm_key(it.get("key", "")): it for it in raw if isinstance(it, dict)}
    out = []
    for s in signs:
        it = by.get(norm_key(s["name"]))
        if not it:
            raise ValueError(f"{s['name']} 결과 누락")
        sc_raw = it.get("scores") or {}
        zodiac = bool(s.get("years"))
        score_keys = ["총운"] if (length == "short" or zodiac) else ["총운", "재물", "애정", "건강", "직장"]
        scores = {k: _clamp(sc_raw.get(k)) for k in score_keys}
        hx = str(it.get("lucky_color_hex", "")).strip()
        rec = dict(
            key=s["name"], title=clean(it.get("title")), body=clean(it.get("body")), scores=scores,
            tip=clean(it.get("tip")), lucky_color=clean(it.get("lucky_color")),
            lucky_color_hex=hx if re.fullmatch(r"#[0-9a-fA-F]{6}", hx) else None,
            lucky_number=clean(it.get("lucky_number")), lucky_item=clean(it.get("lucky_item")),
        )
        if not rec["title"] or not rec["body"]:
            raise ValueError(f"{s['name']} 본문 비어있음")
        if zodiac:
            ymap = {}
            for y in it.get("years") or []:
                if not isinstance(y, dict):
                    continue
                digits = re.sub(r"\D", "", str(y.get("year", "")))
                if digits:
                    ymap[int(digits) % 100] = y
            rec["years"] = []
            for yr in s["years"]:
                y = ymap.get(yr % 100)
                if not y or not clean(y.get("text")):
                    raise ValueError(f"{s['name']} {yr}년생 운세 누락")
                rec["years"].append(dict(year=yr, label=f"{yr % 100:02d}년생",
                                         text=clean(y["text"]), score=_clamp(y.get("score"))))
            # 같은 띠 안에서 년생별 문장이 복붙된 경우 재시도
            if len({y["text"] for y in rec["years"]}) < len(rec["years"]):
                raise ValueError(f"{s['name']} 년생별 문장 중복")
        out.append(rec)
    return dict(intro=clean(data.get("intro")) if isinstance(data, dict) else "", items=out)


def is_quota_error(msg: str) -> bool:
    m = msg.lower()
    return any(k in m for k in ("429", "resource_exhausted", "quota", "rate limit", "rate_limit"))


def _call_chain(client, types, models, prompt, signs, length, logs):
    for m in models:
        for attempt in range(2):
            try:
                resp = client.models.generate_content(
                    model=m, contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json", temperature=1.0, max_output_tokens=32768),
                )
                data = normalize(parse_json(resp.text), signs, length)
                logs.append(f"[{m}] 성공")
                return data, m
            except Exception as e:  # noqa
                msg = f"{type(e).__name__}: {str(e)[:260]}"
                logs.append(f"[{m}] 시도 {attempt + 1} 실패 - {msg}")
                # 무료 한도 소진 / 모델 없음 -> 같은 모델 재시도 없이 다음 모델로 자동 전환
                if is_quota_error(msg) or "404" in msg or "NOT_FOUND" in msg:
                    break
    raise RuntimeError("\n".join(logs))


def generate_fortunes(api_key, models, kind, length, date, progress=None):
    from google import genai
    from google.genai import types

    signs = get_signs(kind)
    # 띠별은 12띠 x 년생별 문장이라 분량이 많아 6개씩 나눠서 생성 (잘림 방지)
    chunks = [signs[i:i + 6] for i in range(0, len(signs), 6)] if kind == "zodiac" else [signs]
    client = genai.Client(api_key=api_key)
    logs, items, intro, used = [], [], "", []
    for ci, ch in enumerate(chunks):
        if progress:
            progress(ci, len(chunks))
        prompt = build_prompt(kind, length, date, ch)
        data, m = _call_chain(client, types, models, prompt, ch, length, logs)
        items += data["items"]
        intro = intro or data["intro"]
        if m not in used:
            used.append(m)
    return dict(intro=intro, items=items), " + ".join(used), logs


# ───────────────────────── 블로그 본문 텍스트 ─────────────────────────
def blog_text(res, kind, length, date, blog_name):
    signs = get_signs(kind)
    label = "띠별" if kind == "zodiac" else "별자리별"
    wd = "월화수목금토일"[date.weekday()]
    out = [f"{date.month}월 {date.day}일 {wd}요일 {label} 오늘의 운세", ""]
    if res.get("intro"):
        out += [res["intro"], ""]
    for it, s in zip(res["items"], signs):
        out.append(f"■ {s['name']} ({s['sub']})")
        out.append(it["title"])
        out.append(it["body"])
        for y in it.get("years", []):
            out.append(f"· {y['label']}: {y['text']}")
        if length == "long" and it.get("tip"):
            out.append(f"TIP) {it['tip']}")
        lucky = f"행운의 색 {it['lucky_color']} / 행운의 숫자 {it['lucky_number']}"
        if length == "long" and it.get("lucky_item"):
            lucky += f" / 행운의 아이템 {it['lucky_item']}"
        out += [lucky, ""]
    tags = ["#오늘의운세", f"#{label}운세", f"#{date.month}월{date.day}일운세", "#운세", "#무료운세",
            "#띠별운세" if kind == "zodiac" else "#별자리운세", "#데일리운세"]
    out.append(" ".join(tags))
    return "\n".join(out)


# ───────────────────────── 앱 ─────────────────────────
def today_kst():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("Asia/Seoul")).date()
    except Exception:
        return dt.date.today()


def get_api_key():
    try:
        k = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        k = ""
    return k or os.environ.get("GEMINI_API_KEY", "")


def main():
    st.set_page_config(page_title="오늘의 운세 블로그 메이커", page_icon="🔮", layout="wide")
    st.markdown("""<style>
    .block-container{padding-top:2rem;max-width:1250px}
    div[data-testid="stImage"] img{border-radius:14px;box-shadow:0 4px 18px rgba(0,0,0,.15)}
    </style>""", unsafe_allow_html=True)
    st.title("🔮 오늘의 운세 블로그 메이커")
    st.caption("띠별 · 별자리별 운세를 캐릭터 카드로 만들어 JPG로 바로 저장하세요.")

    # ── 사이드바
    with st.sidebar:
        st.header("설정")
        api_key = get_api_key()
        if not api_key:
            api_key = st.text_input("Gemini API Key", type="password",
                                    help="Streamlit Secrets에 GEMINI_API_KEY로 저장하면 입력 없이 사용됩니다.")
        else:
            st.success("API Key 확인됨")
        blog_name = st.text_input("블로그 이름 (카드 하단 표기)", value="")
        theme_name = st.selectbox("카드 테마", list(THEMES.keys()))
        with st.expander("모델 자동 전환 설정"):
            m1 = st.text_input("1순위 모델", value=DEFAULT_MODELS[0])
            m2 = st.text_input("2순위 모델 (한도 소진/오류 시 자동 전환)", value=DEFAULT_MODELS[1])
            st.caption("모델 ID는 Google AI Studio에 표시되는 이름과 동일하게 입력하세요.")
        with st.expander("캐릭터 이미지 교체 방법"):
            st.markdown("기본 캐릭터는 이모지입니다. 직접 만든 캐릭터를 쓰려면 `assets/characters/` 폴더에 "
                        "영문 이름의 PNG(투명 배경 권장)를 넣으세요.\n\n"
                        "- 띠: `rat.png, ox.png, tiger.png, rabbit.png, dragon.png, snake.png, horse.png, "
                        "sheep.png, monkey.png, rooster.png, dog.png, pig.png`\n"
                        "- 별자리: `aries.png, taurus.png, gemini.png, cancer.png, leo.png, virgo.png, "
                        "libra.png, scorpio.png, sagittarius.png, capricorn.png, aquarius.png, pisces.png`")

    # ── 옵션
    c1, c2, c3 = st.columns([1, 1, 1])
    mode = c1.radio("운세 종류", ["띠별", "별자리별"], horizontal=True)
    length_label = c2.radio("글 길이", ["짧게", "길게"], horizontal=True)
    date = c3.date_input("날짜", value=today_kst())
    kind = "zodiac" if mode == "띠별" else "star"
    length = "short" if length_label == "짧게" else "long"
    if kind == "zodiac":
        st.caption("※ 띠는 음력 설(입춘) 기준이라 1~2월 초 출생자는 전년도 띠일 수 있어요.")

    st.session_state.setdefault("results", {})
    st.session_state.setdefault("gen_counter", 0)
    rkey = f"{kind}|{length}|{date.isoformat()}"

    if st.button("✨ 운세 생성하기", type="primary"):
        if not api_key:
            st.error("Gemini API Key를 입력해주세요.")
        else:
            models = [m for m in (m1.strip(), m2.strip()) if m]
            bar = st.progress(0.0, text="운세를 쓰는 중이에요...")
            with st.spinner("운세를 쓰는 중이에요..."):
                try:
                    data, used, logs = generate_fortunes(
                        api_key, models, kind, length, date,
                        progress=lambda i, n: bar.progress(i / n, text=f"운세를 쓰는 중이에요... ({i + 1}/{n})"))
                    bar.empty()
                    st.session_state["gen_counter"] += 1
                    st.session_state["results"][rkey] = dict(data=data, model=used, logs=logs,
                                                             gid=st.session_state["gen_counter"])
                except Exception as e:
                    bar.empty()
                    st.error("운세 생성에 실패했어요. 아래 로그를 확인해주세요.")
                    st.code(str(e))

    res = st.session_state["results"].get(rkey)
    if not res:
        st.info("옵션을 고르고 '운세 생성하기'를 눌러주세요.")
        return

    data, gid = res["data"], res["gid"]
    fallback = res["model"] != m1.strip()
    st.caption(f"사용 모델: **{res['model']}**" + (" (1순위 모델 한도 소진/오류로 자동 전환됨)" if fallback else ""))
    with st.expander("모델 시도 로그"):
        st.code("\n".join(res["logs"]))

    signs = get_signs(kind)
    date_label = f"{date.year}. {date.month:02d}. {date.day:02d} ({'월화수목금토일'[date.weekday()]})"
    heading = "오늘의 띠별 운세" if kind == "zodiac" else "오늘의 별자리 운세"
    prefix = f"{date.isoformat()}_{'zodiac' if kind == 'zodiac' else 'star'}_{length}"

    # 사용자가 수정한 문구 반영
    items = []
    for i, it in enumerate(data["items"]):
        it = dict(it)
        it["title"] = st.session_state.get(f"t_{gid}_{i}", it["title"])
        it["body"] = st.session_state.get(f"b_{gid}_{i}", it["body"])
        if it.get("years"):
            it["years"] = [dict(y, text=st.session_state.get(f"y_{gid}_{i}_{j}", y["text"]))
                           for j, y in enumerate(it["years"])]
        items.append(it)

    base_ctx = dict(theme=theme_name, length=length, date_label=date_label, heading=heading,
                    blog_name=blog_name.strip())

    # 한눈에 보기 + 전체 다운로드
    st.subheader("📌 한눈에 보기 카드")
    ov_ctx = dict(base_ctx, items=items, signs=signs)
    ov_bytes = cached_overview(json.dumps(ov_ctx, ensure_ascii=False, sort_keys=True))
    oc1, oc2 = st.columns([1, 2])
    oc1.image(ov_bytes, use_container_width=True)
    with oc2:
        st.download_button("⬇️ 한눈에 보기 JPG 저장", ov_bytes, file_name=f"{prefix}_overview.jpg",
                           mime="image/jpeg", key=f"dl_ov_{gid}")
        card_bytes = []
        for i, (it, sg) in enumerate(zip(items, signs)):
            ctx = dict(base_ctx, item=it, sign=sg)
            card_bytes.append(cached_card(json.dumps(ctx, ensure_ascii=False, sort_keys=True)))
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_STORED) as z:
            z.writestr(f"{prefix}_00_overview.jpg", ov_bytes)
            for i, (b, sg) in enumerate(zip(card_bytes, signs), start=1):
                z.writestr(f"{prefix}_{i:02d}_{sg['ascii']}.jpg", b)
        st.download_button("📦 전체 JPG (ZIP) 저장", zbuf.getvalue(), file_name=f"{prefix}_all.zip",
                           mime="application/zip", key=f"dl_zip_{gid}")
        st.markdown("**블로그 본문용 텍스트** (복사해서 이미지 아래에 붙여넣기)")
        st.code(blog_text(dict(data, items=items), kind, length, date, blog_name), language=None)

    # 개별 카드
    st.subheader("🃏 개별 카드")
    cols = st.columns(3)
    for i, (it, sg) in enumerate(zip(items, signs)):
        with cols[i % 3]:
            st.image(card_bytes[i], use_container_width=True)
            st.download_button(f"⬇️ {sg['name']} JPG", card_bytes[i], file_name=f"{prefix}_{i + 1:02d}_{sg['ascii']}.jpg",
                               mime="image/jpeg", key=f"dl_{gid}_{i}", use_container_width=True)
            with st.expander("문구 수정"):
                st.text_input("한 줄 제목", value=data["items"][i]["title"], key=f"t_{gid}_{i}")
                st.text_area("본문" if not it.get("years") else "띠 총평", value=data["items"][i]["body"],
                             key=f"b_{gid}_{i}", height=110)
                for j, y in enumerate(data["items"][i].get("years", [])):
                    st.text_area(f"{y['label']}", value=y["text"], key=f"y_{gid}_{i}_{j}", height=100)


if __name__ == "__main__":
    main()
