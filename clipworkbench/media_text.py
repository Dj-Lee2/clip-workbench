"""Unicode text rasterization for FFmpeg; user text never enters filter syntax.

The default font is read from the user's OS; copyrighted Windows fonts are not
bundled or copied into drafts. An explicit preset ``font`` may instead select one
of the bundled open-licensed (SIL OFL) display faces. CapCut text remains
separate, editable TextSegments using CapCut's own fonts.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import unicodedata

from PIL import Image, ImageColor, ImageDraw, ImageFont


def font_path(text: str = "") -> Path:
    windows = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    korean_candidates = [
        windows / "malgun.ttf", windows / "malgunbd.ttf",
        Path("/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf"),
        Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
    ]
    for candidate in korean_candidates:
        if candidate.is_file():
            return candidate
    if re.search(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]", text):
        if os.name == "nt":
            raise RuntimeError("한글 글꼴이 없습니다. Windows의 맑은 고딕 등 한글 글꼴을 설치해 주세요.")
        raise RuntimeError("한글 글꼴이 없습니다. Debian/Ubuntu에서는 fonts-noto-cjk 또는 fonts-nanum을 설치해 주세요.")
    for candidate in [windows / "segoeui.ttf", windows / "arial.ttf",
                      Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]:
        if candidate.is_file():
            return candidate
    raise RuntimeError("영상에 사용할 Unicode 글꼴을 찾을 수 없습니다.")


FONT_DIR = Path(__file__).resolve().parent / "static" / "assets" / "fonts" / "render"
# Explicit preset choice -> bundled OFL face. "gothic" keeps the OS gothic font,
# so presets saved before this field render exactly as before.
RENDER_FONTS = {
    "gothic": None,
    "bold": "Pretendard-Bold.otf",
    "black-han-sans": "BlackHanSans-Regular.ttf",
    "do-hyeon": "DoHyeon-Regular.ttf",
    "jua": "Jua-Regular.ttf",
}
FONT_LABELS = {"gothic": "기본 고딕", "bold": "굵은 고딕", "black-han-sans": "검은고딕",
               "do-hyeon": "도현", "jua": "주아"}


def _missing_glyphs(path: Path, text: str) -> list[str]:
    """Characters this face would draw as its missing-glyph box."""
    font = ImageFont.truetype(str(path), 32)
    blank = (bytes(font.getmask("\U0010fffe")), font.getbbox("\U0010fffe"))
    missing = []
    for cluster in dict.fromkeys(_clusters(text)):
        char = cluster[0]
        if char.isspace() or unicodedata.category(char) in {"Cc", "Cf", "Zs", "Zl", "Zp"}:
            continue
        if (bytes(font.getmask(char)), font.getbbox(char)) == blank:
            missing.append(char)
    return missing


def font_plan(key: object, text: str = "") -> tuple[Path, dict[str, Path], str | None]:
    """Resolve the preset font: (face, per-character substitutes, visible warning).

    Display faces cover a limited Hangul/symbol set. Never draw silent tofu for
    a character another available font can draw: such characters alone use
    Pretendard Bold, then the OS gothic font, and the result says so.
    """
    if not isinstance(key, str) or key not in RENDER_FONTS:
        raise ValueError("글꼴 선택이 올바르지 않습니다.")
    system = font_path(text)
    if RENDER_FONTS[key] is None:
        return system, {}, None
    path = FONT_DIR / RENDER_FONTS[key]
    if path.is_symlink() or not path.is_file():
        return system, {}, f"선택한 글꼴({FONT_LABELS[key]})을 사용할 수 없어 기본 고딕으로 표시했습니다."
    missing = _missing_glyphs(path, text)
    substitutes: dict[str, Path] = {}
    for candidate in (FONT_DIR / RENDER_FONTS["bold"], system):
        wanted = [char for char in missing if char not in substitutes]
        if not wanted or candidate == path or candidate.is_symlink() or not candidate.is_file():
            continue
        lacking = set(_missing_glyphs(candidate, "".join(wanted)))
        substitutes.update({char: candidate for char in wanted if char not in lacking})
    shown = [char for char in missing if char in substitutes]
    warning = (f"선택한 글꼴({FONT_LABELS[key]})에 없는 글자({' '.join(shown[:5])})는 다른 고딕 글꼴로 표시했습니다."
               if shown else None)
    return path, substitutes, warning


def _sized(substitutes: dict[str, Path], size: int) -> dict[str, ImageFont.FreeTypeFont]:
    loaded: dict[Path, ImageFont.FreeTypeFont] = {}
    return {char: loaded.setdefault(path, ImageFont.truetype(str(path), size)) for char, path in substitutes.items()}


def _runs(line: str, font, substitutes: dict) -> list[tuple]:
    runs: list[list] = []
    for cluster in _clusters(line):
        face = substitutes.get(cluster[0], font)
        if runs and runs[-1][0] is face:
            runs[-1][1] += cluster
        else:
            runs.append([face, cluster])
    return [(face, segment) for face, segment in runs]


def _mixed_layout(center, text: str, font, substitutes: dict, spacing: int):
    """Centered lines of same-size runs sharing one baseline."""
    ascent, descent = font.getmetrics()
    lines = [_runs(line, font, substitutes) for line in text.split("\n")]
    widths = [[face.getlength(segment) for face, segment in line] for line in lines]
    step = ascent + descent + spacing
    top = center[1] - (len(lines) * step - spacing) / 2
    return lines, widths, top, step, ascent


def text_bounds(draw, center, text: str, font, substitutes: dict, stroke_width: int, spacing: int = 0):
    if not any(char in substitutes for char in text):
        layout = {"align": "center", "spacing": spacing} if "\n" in text else {}
        return draw.textbbox(center, text, font=font, anchor="mm", stroke_width=stroke_width, **layout)
    lines, widths, top, step, _ = _mixed_layout(center, text, font, substitutes, spacing)
    half = max(sum(row) for row in widths) / 2
    return (round(center[0] - half - stroke_width), round(top - stroke_width),
            round(center[0] + half + stroke_width), round(top + len(lines) * step - spacing + stroke_width))


def strip_highlight(text: str) -> str:
    """Caption text without the *emphasis* markers (SRT, CapCut text, receipts)."""
    return text.replace("*", "")


def _marked_layout(center, text: str, font, substitutes: dict, spacing: int):
    """Like _mixed_layout, but runs also carry the emphasis state toggled by '*'.

    The state carries across wrapped lines so an emphasised phrase can span a line break.
    """
    ascent, descent = font.getmetrics()
    emphasised = False
    lines = []
    for raw in text.split("\n"):
        runs: list[list] = []
        for cluster in _clusters(raw):
            if cluster == "*":
                emphasised = not emphasised
                continue
            face = substitutes.get(cluster[0], font)
            if runs and runs[-1][0] is face and runs[-1][2] == emphasised:
                runs[-1][1] += cluster
            else:
                runs.append([face, cluster, emphasised])
        lines.append([tuple(run) for run in runs])
    widths = [[face.getlength(segment) for face, segment, _ in line] for line in lines]
    step = ascent + descent + spacing
    top = center[1] - (len(lines) * step - spacing) / 2
    return lines, widths, top, step, ascent


def marked_bounds(center, text: str, font, substitutes: dict, stroke_width: int, spacing: int = 0):
    lines, widths, top, step, _ = _marked_layout(center, text, font, substitutes, spacing)
    half = max((sum(row) for row in widths), default=0) / 2
    return (round(center[0] - half - stroke_width), round(top - stroke_width),
            round(center[0] + half + stroke_width), round(top + len(lines) * step - spacing + stroke_width))


def draw_marked_text(draw, center, text: str, font, substitutes: dict, *, fill, highlight, stroke_width: int,
                     spacing: int = 0):
    lines, widths, top, step, ascent = _marked_layout(center, text, font, substitutes, spacing)
    for outline in ((True, False) if stroke_width else (False,)):
        for index, (line, row) in enumerate(zip(lines, widths)):
            x = center[0] - sum(row) / 2
            for (face, segment, emphasised), width in zip(line, row):
                draw.text((x, top + index * step + ascent), segment, font=face, anchor="ls",
                          fill=(0, 0, 0, 255) if outline else (highlight if emphasised else fill),
                          stroke_width=stroke_width if outline else 0, stroke_fill=(0, 0, 0, 255))
                x += width


def draw_text(draw, center, text: str, font, substitutes: dict, *, fill, stroke_width: int, spacing: int = 0):
    """Draw centered text. Without substitutes this is exactly the original Pillow call."""
    if not any(char in substitutes for char in text):
        layout = {"align": "center", "spacing": spacing} if "\n" in text else {}
        draw.text(center, text, font=font, anchor="mm", fill=fill, stroke_width=stroke_width,
                  stroke_fill=(0, 0, 0, 255), **layout)
        return
    lines, widths, top, step, ascent = _mixed_layout(center, text, font, substitutes, spacing)
    # Outlines first, fills second: a later run's outline never covers a neighbour's fill.
    for outline in ((True, False) if stroke_width else (False,)):
        for index, (line, row) in enumerate(zip(lines, widths)):
            x = center[0] - sum(row) / 2
            for (face, segment), width in zip(line, row):
                draw.text((x, top + index * step + ascent), segment, font=face, anchor="ls",
                          fill=(0, 0, 0, 255) if outline else fill,
                          stroke_width=stroke_width if outline else 0, stroke_fill=(0, 0, 0, 255))
                x += width


def clean_text(value: object, limit: int, label: str) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{label}은(는) {limit:,}자 이내의 문자열이어야 합니다.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise ValueError(f"{label}에 올바르지 않은 문자가 있습니다.") from None
    if any(unicodedata.category(c) == "Cc" and c not in "\t\r\n" for c in value):
        raise ValueError(f"{label}에 사용할 수 없는 제어 문자가 있습니다.")
    return value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").strip()


def _clusters(text: str) -> list[str]:
    # Keep combining marks, variation selectors and simple emoji ZWJ sequences
    # with their base character when wrapping; no markup interpretation.
    result: list[str] = []
    for char in text:
        if result and (unicodedata.combining(char) or char in "\ufe0e\ufe0f\u200d"
                       or result[-1].endswith("\u200d")):
            result[-1] += char
        else:
            result.append(char)
    return result


def wrap_lines(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    result: list[str] = []
    for paragraph in text.splitlines():
        pending = _clusters(" ".join(paragraph.split()))
        while pending:
            used = 0
            width = ""
            last_space = 0
            for i, char in enumerate(pending):
                if font.getlength(width + char) > max_width and i > 0:
                    break
                width += char
                used = i + 1
                if char == " ":
                    last_space = used
            if used < len(pending) and last_space > max(1, used // 2):
                used = last_space
            result.append("".join(pending[:used]).strip())
            pending = pending[used:]
            while pending and pending[0] == " ":
                pending.pop(0)
    return [line for line in result if line]


def subtitle_lines(script: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    # Sentence punctuation is only a readability hint, never speech recognition.
    parts = re.split(r"\n+|(?<=[.!?。！？])\s+", script)
    return [line for part in parts for line in wrap_lines(part, font, width)]


def wrap_cue_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    """Keep a hand-timed cue's own line breaks; wrap only lines wider than the frame."""
    return "\n".join(line for part in text.splitlines() for line in wrap_lines(part, font, max_width))


def prepare_visuals(directory: Path, title: str, script: str, preset: dict,
                    width: int, height: int, extra_text: str = "") -> dict:
    """Rasterize layout layers. Preset pixel values are defined on the 720-wide
    reference canvas and scaled for larger outputs; 720 output is unchanged."""
    directory.mkdir(parents=True, exist_ok=True)
    scale = width / 720

    def px(value: float) -> int:
        return round(value * scale)

    chosen_font, substitutes, font_warning = font_plan(preset.get("font", "gothic"), title + script + extra_text)
    caption_font = ImageFont.truetype(str(chosen_font), px(preset["font_size"]))
    wrap_width = width - px(96)
    lines = subtitle_lines(script, caption_font, wrap_width)
    title_style = preset.get("title_style", "banner")
    title_size = 48
    title_font = ImageFont.truetype(str(chosen_font), px(title_size))
    title_lines = wrap_lines(title, title_font, wrap_width) if title_style != "hidden" else []
    while len(title_lines) > 4 and title_size > 20:
        title_size -= 2
        title_font = ImageFont.truetype(str(chosen_font), px(title_size))
        title_lines = wrap_lines(title, title_font, wrap_width)
    title_height = len(title_lines) * px(title_size + 12)
    header_height = title_height + px(64) if title_lines else 0
    header = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if title_lines and title_style == "banner":
        draw = ImageDraw.Draw(header)
        draw.rectangle((0, 0, width, header_height), fill=(*ImageColor.getrgb(preset["background"]), 245))
        draw.rectangle((px(48), header_height - px(13), width - px(48), header_height - px(8)), fill=preset["accent"])
    header.save(directory / "header.png")
    background = Image.new("RGB", (width, height), preset["background"])
    background.save(directory / "background.png")
    title_layer = header.copy()
    title_center_y = px(26) + title_height / 2
    if title_lines and not any(char in substitutes for char in title):
        ImageDraw.Draw(title_layer).multiline_text(
            (width / 2, title_center_y), "\n".join(title_lines), font=title_font,
            fill=preset["title_color"], anchor="mm", align="center", spacing=px(12),
            stroke_width=px(2) if title_style == "plain" else 0, stroke_fill=(0, 0, 0, 255),
        )
    elif title_lines:
        draw_text(ImageDraw.Draw(title_layer), (width / 2, title_center_y), "\n".join(title_lines), title_font,
                  _sized(substitutes, px(title_size)), fill=preset["title_color"], spacing=px(12),
                  stroke_width=px(2) if title_style == "plain" else 0)
    title_layer.save(directory / "title-preview.png")
    return {
        "font_path": chosen_font, "font_name": caption_font.getname()[0],
        "caption_font": caption_font, "lines": lines, "title_layer": title_layer,
        # title_size stays on the reference canvas: CapCut text sizes are relative.
        "title_text": "\n".join(title_lines), "title_size": title_size,
        "title_center_y": title_center_y, "scale": scale, "wrap_width": wrap_width,
        "font_warning": font_warning, "caption_substitutes": _sized(substitutes, px(preset["font_size"])),
        "header_path": directory / "header.png", "background_path": directory / "background.png",
        "title_preview_path": directory / "title-preview.png",
    }


def save_caption_overlay(path: Path, text: str, visuals: dict, preset: dict,
                         width: int, height: int) -> None:
    frame = visuals["title_layer"].copy()
    if text:
        scale = visuals.get("scale", 1)

        def px(value: float) -> int:
            return round(value * scale)

        draw = ImageDraw.Draw(frame)
        center = (width / 2, height * preset["caption_y"])
        font = visuals["caption_font"]
        caption_style = preset.get("caption_style", "box")
        # Only hand-timed cues contain line breaks, and only display faces have
        # substitutes; otherwise this is the original single-line drawing path.
        substitutes = visuals.get("caption_substitutes", {})
        highlight = preset.get("highlight_color")
        marked = bool(highlight) and "*" in text
        if caption_style == "box":
            bounds = (marked_bounds(center, text, font, substitutes, px(2), px(10)) if marked
                      else text_bounds(draw, center, text, font, substitutes, px(2), px(10)))
            box = (max(px(24), bounds[0] - px(18)), bounds[1] - px(14),
                   min(width - px(24), bounds[2] + px(18)), bounds[3] + px(14))
            draw.rounded_rectangle(box, radius=px(12), fill=(12, 18, 28, 215))
        if marked:
            draw_marked_text(draw, center, text, font, substitutes, fill=preset["caption_color"], highlight=highlight,
                             stroke_width=px(3) if caption_style == "outline" else px(1), spacing=px(10))
        else:
            draw_text(draw, center, text, font, substitutes, fill=preset["caption_color"],
                      stroke_width=px(3) if caption_style == "outline" else px(1), spacing=px(10))
    frame.save(path)
