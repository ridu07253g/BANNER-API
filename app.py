import io
import os
import secrets
import unicodedata
from functools import wraps
import requests
from flask import Flask, jsonify, request, send_file
from PIL import Image, ImageDraw, ImageFont

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KEY_FILE_PATH = os.environ.get("API_KEY_FILE", os.path.join(BASE_DIR, "key.txt"))

INFO_API_URL = "https://nirob-x-info.vercel.app/info?uid={uid}"
ICON_API_URL = "https://star-icon-png.lovable.app/png?icon_id={icon_id}"


def load_api_keys() -> set[str]:
    keys: set[str] = set()
    env_key = os.environ.get("API_KEY", "").strip()
    if env_key:
        keys.add(env_key)

    if os.path.exists(KEY_FILE_PATH):
        with open(KEY_FILE_PATH, "r", encoding="utf-8") as f:
            for line in f:
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    keys.add(cleaned)
    return keys


def save_api_key(new_key: str) -> None:
    with open(KEY_FILE_PATH, "w", encoding="utf-8") as f:
        f.write("# Akhane apnar API key din (proti line-e akta kore key rakhte parben)\n")
        f.write(f"{new_key}\n")


def extract_provided_key() -> str:
    header_key = request.headers.get("X-API-Key", "").strip()
    if header_key:
        return header_key

    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()

    query_key = request.args.get("key", "").strip()
    if query_key:
        return query_key

    return ""


def is_valid_key(provided: str) -> bool:
    if not provided:
        return False
    valid_keys = load_api_keys()
    return any(secrets.compare_digest(provided, k) for k in valid_keys)


def require_api_key(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        valid_keys = load_api_keys()
        if not valid_keys:
            return jsonify({"error": "Server API key configuration missing (key.txt is empty)"}), 500

        provided = extract_provided_key()
        if not provided:
            return jsonify({"error": "API key required. Pass via ?key=YOUR_KEY or X-API-Key header"}), 401

        if not any(secrets.compare_digest(provided, k) for k in valid_keys):
            return jsonify({"error": "Invalid API key"}), 403

        return fn(*args, **kwargs)

    return wrapper


def find_first_value(obj, keys: list[str], default: str = "") -> str:
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] not in (None, ""):
                return str(obj[k])
        for v in obj.values():
            found = find_first_value(v, keys, default="")
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = find_first_value(item, keys, default="")
            if found:
                return found
    return default


def fetch_image(url: str) -> Image.Image:
    resp = requests.get(url, timeout=20)
    resp.raise_for_status()
    return Image.open(io.BytesIO(resp.content)).convert("RGBA")


def crop_inward(img: Image.Image, zoom: float = 1.0) -> Image.Image:
    if zoom <= 1.0:
        return img
    w, h = img.size
    new_w = max(1, int(round(w / zoom)))
    new_h = max(1, int(round(h / zoom)))
    left = max(0, (w - new_w) // 2)
    top = max(0, (h - new_h) // 2)
    return img.crop((left, top, left + new_w, top + new_h))


def cover_resize(img: Image.Image, width: int, height: int, zoom: float = 1.0) -> Image.Image:
    cropped = crop_inward(img, zoom=zoom)
    src_w, src_h = cropped.size
    scale = max(width / src_w, height / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    left = max(0, (new_w - width) // 2)
    top = max(0, (new_h - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def extract_tilted_banner_core(
    banner_img: Image.Image,
    angle_deg: float = 15.0,
    box_ratio: tuple[float, float, float, float] = (0.24, 0.34, 0.74, 0.62),
) -> Image.Image:
    rotated = banner_img.rotate(
        angle_deg,
        resample=Image.Resampling.BICUBIC,
        expand=False,
    )
    w, h = rotated.size
    x1 = max(0, int(w * box_ratio[0]))
    y1 = max(0, int(h * box_ratio[1]))
    x2 = min(w, int(w * box_ratio[2]))
    y2 = min(h, int(h * box_ratio[3]))
    return rotated.crop((x1, y1, x2, y2))


def _load_single_font(paths: list[str], size: int):
    for p in paths:
        if p and os.path.exists(p):
            try:
                return ImageFont.truetype(p, size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def load_fonts(nick_size: int, clan_size: int, lvl_size: int):
    font_paths = [
        os.path.join(BASE_DIR, "DejaVuSans.ttf"),
        os.path.join(BASE_DIR, "NotoSansBengali-Regular.ttf"),
        os.path.join(BASE_DIR, "NotoSans-Regular.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/system/fonts/NotoSansBengali-Regular.ttf",
        "/system/fonts/NotoSans-Regular.ttf",
        "/system/fonts/DroidSansFallback.ttf",
        "/system/fonts/Roboto-Regular.ttf",
        "arial.ttf",
        "DejaVuSans.ttf",
    ]
    return (
        _load_single_font(font_paths, max(16, nick_size)),
        _load_single_font(font_paths, max(14, clan_size)),
        _load_single_font(font_paths, max(14, lvl_size)),
    )


def _char_supported_by_font(ch: str, font) -> bool:
    if ch in ("\n", "\r", "\t"):
        return True
    try:
        mask = font.getmask(ch)
        bbox = mask.getbbox()
        return bbox is not None
    except Exception:
        return False


def sanitize_stylish_text(text: str, font) -> str:
    """
    Stylish / mathematical / enclosed unicode characters-ke NFKC diye readable
    characters-e ante chesta kore ebong font-e na thaka missing-glyph box ([][][]) soray.
    """
    if not text:
        return ""

    # First normalize stylized unicode like 𝕄, 𝒜, １, etc.
    normalized = unicodedata.normalize("NFKC", text)

    # Common gaming symbol replacements if font lacks them
    symbol_map = {
        "亗": "TS",
        "〆": "X",
        "乂": "X",
        "卂": "A",
        "么": "Y",
        "彡": "///",
        "ッ": "ツ",
        "★": "*",
        "☆": "*",
        "♥": "<3",
        "♡": "<3",
        "♛": "W",
        "♚": "K",
    }

    out_chars: list[str] = []
    for ch in normalized:
        if _char_supported_by_font(ch, font):
            out_chars.append(ch)
        elif ch in symbol_map:
            for repl in symbol_map[ch]:
                if _char_supported_by_font(repl, font):
                    out_chars.append(repl)
        else:
            # Try decomposing character (e.g., accented or styled letters)
            decomposed = unicodedata.normalize("NFKD", ch)
            kept_any = False
            for dch in decomposed:
                if unicodedata.combining(dch):
                    continue
                if _char_supported_by_font(dch, font):
                    out_chars.append(dch)
                    kept_any = True
            # If still unsupported, skip instead of rendering ugly [] boxes
            if not kept_any:
                continue

    cleaned = "".join(out_chars).strip()
    return cleaned if cleaned else unicodedata.normalize("NFKC", text)


def draw_text_with_shadow(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font,
    fill=(255, 255, 255, 255),
    shadow=(0, 0, 0, 235),
    offset: int = 5,
):
    safe_text = sanitize_stylish_text(text, font)
    if not safe_text:
        return
    x, y = pos
    for ox, oy in [
        (-offset, 0),
        (offset, 0),
        (0, -offset),
        (0, offset),
        (offset, offset),
    ]:
        draw.text((x + ox, y + oy), safe_text, font=font, fill=shadow)
    draw.text((x, y), safe_text, font=font, fill=fill)


def build_4k_banner_bytes(
    uid: str,
    target_width: int = 3840,
    avatar_zoom: float = 1.24,
    banner_angle: float = 15.0,
    banner_box_ratio: tuple[float, float, float, float] = (0.24, 0.34, 0.74, 0.62),
) -> io.BytesIO:
    info_resp = requests.get(INFO_API_URL.format(uid=uid), timeout=20)
    info_resp.raise_for_status()
    info_json = info_resp.json()

    head_pic = find_first_value(info_json, ["headPic", "head_pic", "avatar", "avatarId"])
    banner_id = find_first_value(info_json, ["bannerId", "banner_id", "banner"])
    nickname = find_first_value(info_json, ["nickname", "nickName", "name"])
    clan_name = find_first_value(info_json, ["clanName", "clan_name", "guildName", "guild_name"])
    level = find_first_value(info_json, ["level", "lvl"])

    if not head_pic or not banner_id:
        raise ValueError("headPic ba bannerId pawa jay nai")

    head_url = head_pic if head_pic.startswith("http") else ICON_API_URL.format(icon_id=head_pic)
    banner_url = banner_id if banner_id.startswith("http") else ICON_API_URL.format(icon_id=banner_id)

    head_img = fetch_image(head_url)
    banner_img = fetch_image(banner_url)

    card_height = int(target_width * 0.24)  # 3840 x 921
    head_size = card_height
    banner_width = target_width - head_size

    border_px = max(6, int(target_width * 0.002))
    inner_head_size = head_size - (border_px * 2)
    head_covered = cover_resize(head_img, inner_head_size, inner_head_size, zoom=avatar_zoom)

    head_panel = Image.new("RGBA", (head_size, head_size), (245, 245, 245, 255))
    head_panel.paste(head_covered, (border_px, border_px), head_covered)

    banner_core = extract_tilted_banner_core(
        banner_img,
        angle_deg=banner_angle,
        box_ratio=banner_box_ratio,
    )
    banner_stretched = banner_core.resize((banner_width, card_height), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (target_width, card_height), (15, 15, 15, 255))
    canvas.paste(head_panel, (0, 0), head_panel)
    canvas.paste(banner_stretched, (head_size, 0), banner_stretched)

    draw = ImageDraw.Draw(canvas)
    font_nick, font_clan, font_lvl = load_fonts(
        int(card_height * 0.22),
        int(card_height * 0.15),
        int(card_height * 0.14),
    )

    x_text = head_size + int(target_width * 0.025)
    y_nick = int(card_height * 0.14)
    y_clan = int(card_height * 0.52)

    if nickname:
        draw_text_with_shadow(draw, (x_text, y_nick), nickname, font_nick)

    if clan_name:
        draw_text_with_shadow(draw, (x_text, y_clan), clan_name, font_clan, fill=(245, 245, 245, 255))

    if level:
        lvl_label = level if level.lower().startswith("lvl") else f"Lvl. {level}"
        safe_lvl = sanitize_stylish_text(lvl_label, font_lvl) or lvl_label
        bbox = draw.textbbox((0, 0), safe_lvl, font=font_lvl)
        lvl_w = bbox[2] - bbox[0]
        lvl_h = bbox[3] - bbox[1]
        x_lvl = target_width - lvl_w - int(target_width * 0.02)
        y_lvl = card_height - lvl_h - int(card_height * 0.14)
        draw_text_with_shadow(draw, (x_lvl, y_lvl), safe_lvl, font=font_lvl)

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return buf


@app.get("/")
def home():
    return jsonify({
        "status": "ok",
        "message": "4K Banner Card API is running",
        "endpoints": {
            "banner": "/banner?uid=PLAYER_UID&width=3840&key=YOUR_API_KEY",
            "creator": "RIDOY CODEXZZ",
            "telegram": "@ridoyxbot3",
        },
    })


@app.route("/change_api_key=<path:new_key>", methods=["GET", "POST"])
def change_api_key_path(new_key: str):
    old_key = extract_provided_key()
    if not old_key:
        return jsonify({"error": "Current API key required (?key=OLD_KEY or X-API-Key header)"}), 401
    if not is_valid_key(old_key):
        return jsonify({"error": "Invalid current API key"}), 403

    cleaned_new = new_key.strip()
    if len(cleaned_new) < 4 or "\n" in cleaned_new or "\r" in cleaned_new:
        return jsonify({"error": "new_key must be at least 4 characters without newlines"}), 400

    save_api_key(cleaned_new)
    return jsonify({
        "status": "success",
        "message": "API key updated in key.txt",
        "new_key": cleaned_new,
    })


@app.route("/change_api_key", methods=["GET", "POST"])
def change_api_key_query():
    old_key = extract_provided_key()
    if not old_key:
        return jsonify({"error": "Current API key required (?key=OLD_KEY or X-API-Key header)"}), 401
    if not is_valid_key(old_key):
        return jsonify({"error": "Invalid current API key"}), 403

    data = request.get_json(silent=True) or {}
    cleaned_new = (request.args.get("new_key") or data.get("new_key") or "").strip()
    if len(cleaned_new) < 4 or "\n" in cleaned_new or "\r" in cleaned_new:
        return jsonify({"error": "new_key must be at least 4 characters without newlines"}), 400

    save_api_key(cleaned_new)
    return jsonify({
        "status": "success",
        "message": "API key updated in key.txt",
        "new_key": cleaned_new,
    })


@app.get("/banner")
@require_api_key
def banner_endpoint():
    uid = request.args.get("uid", "").strip()
    if not uid:
        return jsonify({"error": "uid query parameter is required"}), 400

    try:
        width = int(request.args.get("width", "3840"))
        width = max(640, min(width, 3840))
    except ValueError:
        width = 3840

    try:
        img_buf = build_4k_banner_bytes(uid=uid, target_width=width)
        return send_file(img_buf, mimetype="image/png", download_name=f"banner_{uid}.png")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404
    except requests.RequestException as exc:
        return jsonify({"error": f"Upstream API error: {exc}"}), 502
    except Exception as exc:
        return jsonify({"error": f"Failed to generate banner: {exc}"}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
