#!/usr/bin/env python3
"""Build a SCORM 1.2 + cmi5 course package from course.json.

Usage:
    python3 tools/build_course.py path/to/course.json
    python3 tools/build_course.py path/to/course.json --no-validate
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT / "tools" / "template"
SCORM_KIT = ROOT / "node_modules" / "scorm-kit" / "bin" / "scorm-kit.js"
DEFAULT_DIST = ROOT / "dist"

SLIDE_TYPES = {"title", "content", "media", "quiz", "summary"}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
AU_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

DEFAULT_LIGHT = {
    "accent": "#2f6bff",
    "bg": "#f4f6f8",
    "surface": "#ffffff",
    "ink": "#141a24",
    "muted": "#5c6675",
    "line": "#e3e7ed",
    "radius": "18px",
    "mode": "light",
}

DEFAULT_DARK = {
    "accent": "#6f9bff",
    "bg": "#0d1117",
    "surface": "#151b23",
    "ink": "#e6edf3",
    "muted": "#9aa7b6",
    "line": "#253040",
    "radius": "18px",
    "mode": "dark",
}


class BuildError(Exception):
    pass


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def load_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise BuildError(f"Не найден файл спецификации: {path}")
    except json.JSONDecodeError as exc:
        raise BuildError(f"Ошибка JSON в {path}: строка {exc.lineno}, колонка {exc.colno}: {exc.msg}")
    if not isinstance(data, dict):
        raise BuildError("Корень course.json должен быть объектом.")
    return data


def require_str(obj: dict, key: str, where: str, errors: list[str], allow_empty: bool = False) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        errors.append(f"{where}: поле «{key}» должно быть непустой строкой.")
        return ""
    return value.strip()


def text_to_html(text: str) -> str:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    rendered = []
    for paragraph in paragraphs:
        safe = escape(paragraph).replace("\n", "<br />")
        rendered.append(f"<p>{safe}</p>")
    return "".join(rendered)


def slide_html(slide: dict, where: str, errors: list[str]) -> str:
    html = slide.get("html")
    text = slide.get("text")
    if isinstance(html, str) and html.strip():
        return html.strip()
    if isinstance(text, str) and text.strip():
        return text_to_html(text.strip())
    errors.append(f"{where}: нужен непустой «html» или «text».")
    return ""


def normalize_hex(value: str) -> str:
    value = value.strip()
    if len(value) == 4:
        return "#" + "".join(char * 2 for char in value[1:]).lower()
    return value.lower()


def hex_rgb(value: str) -> tuple[int, int, int]:
    value = normalize_hex(value)
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def rgb_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*[max(0, min(255, round(channel))) for channel in rgb])


def blend(fg: str, bg: str, ratio: float) -> str:
    fg_rgb = hex_rgb(fg)
    bg_rgb = hex_rgb(bg)
    mixed = tuple(fg_rgb[i] * ratio + bg_rgb[i] * (1 - ratio) for i in range(3))
    return rgb_hex(mixed)


def luminance(value: str) -> float:
    channels = []
    for channel in hex_rgb(value):
        part = channel / 255
        channels.append(part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def build_theme(raw: dict, errors: list[str]) -> dict:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        errors.append("theme: должен быть объектом.")
        raw = {}
    mode = raw.get("mode", "light")
    if mode not in ("light", "dark"):
        errors.append("theme.mode: допустимо только «light» или «dark».")
        mode = "light"
    base = dict(DEFAULT_DARK if mode == "dark" else DEFAULT_LIGHT)
    for key in ("accent", "bg", "surface", "ink", "muted", "line"):
        if key in raw:
            value = raw[key]
            if not isinstance(value, str) or not HEX_RE.match(value.strip()):
                errors.append(f"theme.{key}: ожидается HEX-цвет, получено {value!r}.")
                continue
            base[key] = normalize_hex(value)
    radius = raw.get("radius", base["radius"])
    if not isinstance(radius, str) or not re.match(r"^\d{1,2}px$", radius):
        errors.append("theme.radius: ожидается значение вида «18px».")
        radius = base["radius"]
    base["radius"] = radius
    base["mode"] = mode

    accent_ink = raw.get("accentInk")
    if isinstance(accent_ink, str) and HEX_RE.match(accent_ink.strip()):
        base["accent_ink"] = normalize_hex(accent_ink)
    else:
        base["accent_ink"] = "#ffffff" if contrast(base["accent"], "#ffffff") >= 4.5 else "#111111"
        if contrast(base["accent"], base["accent_ink"]) < 4.5:
            base["accent_ink"] = "#000000" if luminance(base["accent"]) > 0.4 else "#ffffff"

    base["accent_soft"] = blend(base["accent"], base["surface"], 0.10)
    return base


def theme_css(theme: dict) -> str:
    keys = ("accent", "accent_ink", "accent_soft", "bg", "surface", "ink", "muted", "line")
    declarations = [f"--{key.replace('_', '-')}: {theme[key]};" for key in keys]
    declarations.append(f"--radius: {theme['radius']};")
    return ":root{" + "".join(declarations) + "}"


def check_media_path(value: str, spec_dir: Path, where: str, errors: list[str]) -> None:
    if value.startswith("data:"):
        return
    if re.match(r"^(https?:)?//", value) or value.startswith("/"):
        errors.append(f"{where}: внешние и абсолютные пути запрещены — скопируйте файл в assets/.")
        return
    if ".." in Path(value).parts:
        errors.append(f"{where}: путь не должен выходить за пределы пакета.")
        return
    if not value.startswith("assets/"):
        errors.append(f"{where}: медиафайлы должны лежать в assets/, получено «{value}».")
        return
    if not (spec_dir / value).is_file():
        errors.append(f"{where}: файл не найден: {spec_dir / value}")


def validate_spec(spec: dict, spec_dir: Path) -> tuple[dict, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    title = require_str(spec, "title", "course", errors)
    slug = require_str(spec, "slug", "course", errors)
    if slug and not SLUG_RE.match(slug):
        errors.append("course.slug: используйте латиницу, цифры и дефис, например «cmi5-basics».")
    language = spec.get("language", "ru")
    if not isinstance(language, str) or not re.match(r"^[a-z]{2}(-[A-Z]{2})?$", language):
        errors.append("course.language: ожидается код вида «ru» или «ru-RU».")
        language = "ru"
    description = spec.get("description", f"Учебный курс «{title}».")
    if not isinstance(description, str) or not description.strip():
        errors.append("course.description: должен быть непустой строкой.")
        description = f"Учебный курс «{title}»."
    version = spec.get("version", "1.0.0")
    if not isinstance(version, str) or not re.match(r"^\d+\.\d+(\.\d+)?$", version):
        errors.append("course.version: ожидается версия вида «1.0» или «1.0.0».")
        version = "1.0.0"
    author = spec.get("author", "")
    if author and not isinstance(author, str):
        errors.append("course.author: должен быть строкой.")
        author = ""
    title_en = spec.get("titleEn", title)
    if not isinstance(title_en, str) or not title_en.strip():
        errors.append("course.titleEn: должен быть непустой строкой.")
        title_en = title

    theme = build_theme(spec.get("theme"), errors)

    aus_raw = spec.get("aus")
    if not isinstance(aus_raw, list) or not aus_raw:
        errors.append("course.aus: нужен непустой массив учебных модулей (AU).")
        aus_raw = []

    aus: list[dict] = []
    used_ids: set[str] = set()
    course_mastery = spec.get("masteryScore", 0.7)
    if not isinstance(course_mastery, (int, float)) or not 0 <= course_mastery <= 1:
        errors.append("course.masteryScore: число от 0 до 1.")
        course_mastery = 0.7

    for au_index, au_raw in enumerate(aus_raw, start=1):
        where = f"aus[{au_index - 1}]"
        if not isinstance(au_raw, dict):
            errors.append(f"{where}: должен быть объектом.")
            continue

        au_id = au_raw.get("id", f"au-{au_index}")
        if not isinstance(au_id, str) or not AU_ID_RE.match(au_id):
            errors.append(f"{where}.id: используйте латиницу, цифры и дефис.")
            au_id = f"au-{au_index}"
        if au_id in used_ids:
            errors.append(f"{where}.id: идентификатор «{au_id}» уже используется.")
        used_ids.add(au_id)

        au_title = require_str(au_raw, "title", where, errors)
        au_description = au_raw.get("description", au_title)
        if not isinstance(au_description, str) or not au_description.strip():
            errors.append(f"{where}.description: должен быть непустой строкой.")
            au_description = au_title
        au_title_en = au_raw.get("titleEn", au_title)
        if not isinstance(au_title_en, str) or not au_title_en.strip():
            errors.append(f"{where}.titleEn: должен быть непустой строкой.")
            au_title_en = au_title

        mastery = au_raw.get("masteryScore", course_mastery)
        if not isinstance(mastery, (int, float)) or not 0 <= mastery <= 1:
            errors.append(f"{where}.masteryScore: число от 0 до 1.")
            mastery = course_mastery

        slides_raw = au_raw.get("slides")
        if not isinstance(slides_raw, list) or not slides_raw:
            errors.append(f"{where}.slides: нужен непустой массив слайдов.")
            slides_raw = []

        slides: list[dict] = []
        quiz_total = 0
        for slide_index, slide_raw in enumerate(slides_raw, start=1):
            s_where = f"{where}.slides[{slide_index - 1}]"
            if not isinstance(slide_raw, dict):
                errors.append(f"{s_where}: должен быть объектом.")
                continue
            slide_type = slide_raw.get("type", "content")
            if slide_type not in SLIDE_TYPES:
                errors.append(f"{s_where}.type: допустимо {', '.join(sorted(SLIDE_TYPES))}.")
                continue

            slide: dict = {"type": slide_type}
            if slide_type != "quiz":
                slide["title"] = slide_raw.get("title", "")
                if not isinstance(slide["title"], str):
                    errors.append(f"{s_where}.title: должен быть строкой.")
                    slide["title"] = ""

            if slide_type == "title":
                subtitle = slide_raw.get("subtitle", "")
                if subtitle and not isinstance(subtitle, str):
                    errors.append(f"{s_where}.subtitle: должен быть строкой.")
                    subtitle = ""
                slide["subtitle"] = subtitle
            elif slide_type in ("content", "summary"):
                slide["html"] = slide_html(slide_raw, s_where, errors)
                lead = slide_raw.get("lead", "")
                if lead and not isinstance(lead, str):
                    errors.append(f"{s_where}.lead: должен быть строкой.")
                    lead = ""
                slide["lead"] = lead
            elif slide_type == "media":
                src = require_str(slide_raw, "src", s_where, errors)
                check_media_path(src, spec_dir, f"{s_where}.src", errors)
                slide["src"] = src
                alt = slide_raw.get("alt", "")
                if not isinstance(alt, str):
                    errors.append(f"{s_where}.alt: должен быть строкой.")
                    alt = ""
                if not alt and not re.search(r"\.(mp4|webm|ogv|mp3|wav|ogg|m4a|aac)$", src, re.I):
                    warnings.append(f"{s_where}: у изображения пустой alt — добавьте описание.")
                slide["alt"] = alt
                for key in ("caption", "transcript", "poster", "captions", "lead"):
                    value = slide_raw.get(key, "")
                    if value and not isinstance(value, str):
                        errors.append(f"{s_where}.{key}: должен быть строкой.")
                        value = ""
                    slide[key] = value
                for key in ("poster", "captions"):
                    if slide[key]:
                        check_media_path(slide[key], spec_dir, f"{s_where}.{key}", errors)
            elif slide_type == "quiz":
                slide["title"] = slide_raw.get("title", "Проверка знаний")
                question = require_str(slide_raw, "question", s_where, errors)
                slide["question"] = question
                multiple = bool(slide_raw.get("multiple", False))
                slide["multiple"] = multiple
                options_raw = slide_raw.get("options")
                if not isinstance(options_raw, list) or len(options_raw) < 2:
                    errors.append(f"{s_where}.options: нужно минимум два варианта.")
                    options_raw = []
                options = []
                for option_index, option_raw in enumerate(options_raw):
                    if not isinstance(option_raw, dict):
                        errors.append(f"{s_where}.options[{option_index}]: должен быть объектом.")
                        continue
                    text = require_str(option_raw, "text", f"{s_where}.options[{option_index}]", errors)
                    options.append({"text": text, "correct": bool(option_raw.get("correct", False))})
                correct_count = sum(1 for option in options if option["correct"])
                if correct_count == 0:
                    errors.append(f"{s_where}: отметьте хотя бы один верный вариант (correct: true).")
                if not multiple and correct_count != 1:
                    errors.append(f"{s_where}: для одиночного выбора нужен ровно один верный вариант.")
                slide["options"] = options
                feedback = slide_raw.get("feedback", {})
                if feedback and not isinstance(feedback, dict):
                    errors.append(f"{s_where}.feedback: должен быть объектом.")
                    feedback = {}
                slide["feedback"] = {
                    "correct": str(feedback.get("correct", "")),
                    "incorrect": str(feedback.get("incorrect", "")),
                }
                quiz_total += 1

            slides.append(slide)

        if not any(slide["type"] == "title" for slide in slides):
            warnings.append(f"{where}: нет стартового слайда type=title.")
        if not any(slide["type"] == "summary" for slide in slides):
            warnings.append(f"{where}: нет итогового слайда type=summary.")
        if quiz_total == 0:
            warnings.append(f"{where}: нет ни одного вопроса — модуль нельзя оценить.")

        aus.append(
            {
                "id": au_id,
                "title": au_title,
                "titleEn": au_title_en,
                "description": au_description,
                "masteryScore": float(mastery),
                "slides": slides,
            }
        )

    if not (spec_dir / "assets").exists():
        warnings.append("В папке спецификации нет assets/ — медиа можно не использовать.")

    normalized = {
        "title": title,
        "titleEn": title_en,
        "slug": slug,
        "language": language,
        "description": description.strip(),
        "version": version,
        "author": author,
        "theme": theme,
        "masteryScore": float(course_mastery),
        "aus": aus,
    }
    return normalized, errors, warnings


def json_for_script(payload: dict) -> str:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    return text.replace("</", "<\\/")


def rebase_asset_ref(value: str) -> str:
    if isinstance(value, str) and value.startswith("assets/"):
        return "../" + value
    return value


def rebase_html_assets(html: str) -> str:
    if not isinstance(html, str):
        return html
    html = re.sub(r'(?i)(src|href|poster)="assets/', r'\1="../assets/', html)
    html = re.sub(r"(?i)url\(\s*['\"]?assets/", "url(../assets/", html)
    return html


def rebase_slide_assets(slide: dict) -> dict:
    rebased = dict(slide)
    for key in ("src", "poster", "captions"):
        if key in rebased:
            rebased[key] = rebase_asset_ref(rebased[key])
    for key in ("html", "transcript"):
        if key in rebased:
            rebased[key] = rebase_html_assets(rebased[key])
    return rebased


def render_shell(course: dict, au: dict, au_index: int, au_count: int) -> str:
    template = (TEMPLATE_DIR / "shell.html").read_text(encoding="utf-8")
    course_payload = {
        "title": course["title"],
        "slug": course["slug"],
        "language": course["language"],
        "version": course["version"],
        "author": course["author"],
        "masteryScore": course["masteryScore"],
        "auIndex": au_index,
        "auCount": au_count,
        "cmi5CourseId": f"urn:course:{course['slug']}:{course['version']}",
    }
    au_payload = dict(au)
    au_payload["slides"] = [rebase_slide_assets(slide) for slide in au["slides"]]
    au_payload["cmi5AuId"] = f"urn:course:{course['slug']}:au:{au['id']}"
    payload = {"course": course_payload, "au": au_payload}

    badge = f"Модуль {au_index} из {au_count}" if au_count > 1 else "Модуль 1"
    replacements = {
        "{{LANG}}": escape(course["language"]),
        "{{PAGE_TITLE}}": escape(f"{au['title']} — {course['title']}"),
        "{{DESCRIPTION}}": escape(course["description"], {'"': "&quot;"}),
        "{{COURSE_TITLE}}": escape(course["title"]),
        "{{AU_TITLE}}": escape(au["title"]),
        "{{AU_BADGE}}": escape(badge),
        "{{THEME_MODE}}": course["theme"]["mode"],
        "{{THEME_CSS}}": theme_css(course["theme"]),
        "{{COURSE_JSON}}": json_for_script(payload),
    }
    html = template
    for key, value in replacements.items():
        html = html.replace(key, value)
    return html


def write_scorm_manifest(course: dict, package_dir: Path) -> str:
    slug = course["slug"]
    version = course["version"]
    manifest_id = f"COURSE-{slug}-{version}"
    org_id = f"ORG-{slug}"
    shared_files = [
        "shared/player.css",
        "shared/player.js",
        "shared/runtime.js",
    ]
    asset_files = sorted(
        str(path.relative_to(package_dir)).replace("\\", "/")
        for path in (package_dir / "assets").rglob("*")
        if path.is_file()
    ) if (package_dir / "assets").exists() else []

    items = []
    resources = []
    for index, au in enumerate(course["aus"], start=1):
        item_id = f"ITEM-{au['id'].upper()}"
        resource_id = f"RES-{au['id'].upper()}"
        launch = f"{au['id']}/index.html"
        mastery_score = int(round(au["masteryScore"] * 100))
        items.append(
            "\n".join(
                [
                    f'      <item identifier="{escape(item_id)}" identifierref="{escape(resource_id)}">',
                    f"        <title>{escape(au['title'])}</title>",
                    f"        <adlcp:masteryscore>{mastery_score}</adlcp:masteryscore>",
                    "      </item>",
                ]
            )
        )
        files = [launch] + shared_files + asset_files
        file_nodes = "\n".join(f'        <file href="{escape(path)}"/>' for path in files)
        resources.append(
            "\n".join(
                [
                    f'    <resource identifier="{escape(resource_id)}" type="webcontent" '
                    f'adlcp:scormtype="sco" href="{escape(launch)}">',
                    file_nodes,
                    "    </resource>",
                ]
            )
        )

    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<manifest identifier="{escape(manifest_id)}" version="1.2"',
            '  xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"',
            '  xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2"',
            '  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
            '  xsi:schemaLocation="http://www.imsproject.org/xsd/imscp_rootv1p1p2 imscp_rootv1p1p2.xsd',
            '                      http://www.adlnet.org/xsd/adlcp_rootv1p2 adlcp_rootv1p2.xsd">',
            "  <metadata>",
            "    <schema>ADL SCORM</schema>",
            "    <schemaversion>1.2</schemaversion>",
            "  </metadata>",
            f'  <organizations default="{escape(org_id)}">',
            f'    <organization identifier="{escape(org_id)}">',
            f"      <title>{escape(course['title'])}</title>",
            "\n".join(items),
            "    </organization>",
            "  </organizations>",
            "  <resources>",
            "\n".join(resources),
            "  </resources>",
            "</manifest>",
            "",
        ]
    )


def langstrings(text_ru: str, text_en: str, indent: str) -> str:
    return (
        f'{indent}<langstring lang="ru">{escape(text_ru)}</langstring>\n'
        f'{indent}<langstring lang="en">{escape(text_en)}</langstring>'
    )


def write_cmi5_manifest(course: dict) -> str:
    course_id = f"urn:course:{course['slug']}:{course['version']}"
    au_nodes = []
    for au in course["aus"]:
        au_id = f"urn:course:{course['slug']}:au:{au['id']}"
        mastery = format(au["masteryScore"], ".2f").rstrip("0").rstrip(".")
        au_nodes.append(
            "\n".join(
                [
                    f'  <au id="{escape(au_id)}" moveOn="CompletedAndPassed" '
                    f'launchMethod="AnyWindow" masteryScore="{mastery}" '
                    f'activityType="http://adlnet.gov/expapi/activities/lesson">',
                    "    <title>",
                    langstrings(au["title"], au["titleEn"], "      "),
                    "    </title>",
                    "    <description>",
                    langstrings(au["description"], au["description"], "      "),
                    "    </description>",
                    f"    <url>{escape(au['id'])}/index.html</url>",
                    "  </au>",
                ]
            )
        )

    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<courseStructure xmlns="https://w3id.org/xapi/profiles/cmi5/v1">',
            f'  <course id="{escape(course_id)}">',
            "    <title>",
            langstrings(course["title"], course["titleEn"], "      "),
            "    </title>",
            "    <description>",
            langstrings(course["description"], course["description"], "      "),
            "    </description>",
            "  </course>",
            "\n".join(au_nodes),
            "</courseStructure>",
            "",
        ]
    )


def build_package(course: dict, spec_dir: Path, out_dir: Path) -> Path:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    shared_dir = out_dir / "shared"
    shared_dir.mkdir()
    for name in ("player.css", "player.js", "runtime.js"):
        shutil.copy2(TEMPLATE_DIR / "shared" / name, shared_dir / name)

    assets_src = spec_dir / "assets"
    if assets_src.exists():
        shutil.copytree(assets_src, out_dir / "assets")

    au_count = len(course["aus"])
    for index, au in enumerate(course["aus"], start=1):
        au_dir = out_dir / au["id"]
        au_dir.mkdir(parents=True)
        (au_dir / "index.html").write_text(
            render_shell(course, au, index, au_count),
            encoding="utf-8",
        )

    (out_dir / "imsmanifest.xml").write_text(write_scorm_manifest(course, out_dir), encoding="utf-8")
    (out_dir / "cmi5.xml").write_text(write_cmi5_manifest(course), encoding="utf-8")
    metadata = {
        "title": course["title"],
        "slug": course["slug"],
        "version": course["version"],
        "language": course["language"],
        "author": course["author"],
        "generatedAt": dt.datetime.now().isoformat(timespec="seconds"),
        "aus": [{"id": au["id"], "title": au["title"], "slides": len(au["slides"])} for au in course["aus"]],
    }
    (out_dir / "course-meta.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return out_dir


def zip_package(package_dir: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(package_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package_dir).as_posix())


def run_check(name: str, args: list[str]) -> dict:
    command = ["node", str(SCORM_KIT)] + args
    try:
        proc = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=180,
        )
    except FileNotFoundError:
        return {
            "name": name,
            "command": " ".join(command),
            "code": 127,
            "output": "Node.js не найден. Установите Node.js 18+ и выполните npm install.",
        }
    except subprocess.TimeoutExpired:
        return {
            "name": name,
            "command": " ".join(command),
            "code": 124,
            "output": "Команда не завершилась за 180 секунд.",
        }
    output = (proc.stdout or "") + (proc.stderr or "")
    return {
        "name": name,
        "command": " ".join(command),
        "code": proc.returncode,
        "output": output.strip(),
    }


def validate_package(zip_path: Path) -> list[dict]:
    if not SCORM_KIT.exists():
        raise BuildError(
            "scorm-kit не установлен. Выполните в корне проекта: npm install github:parthdhanani/scorm-kit"
        )
    checks = [
        run_check("cmi5 lint", ["cmi5", "lint", str(zip_path), "--no-color"]),
        run_check("scorm lint", ["lint", str(zip_path), "--no-color"]),
        run_check("a11y", ["a11y", str(zip_path), "--no-color"]),
        run_check("privacy", ["privacy", str(zip_path), "--no-color"]),
    ]
    return checks


def write_report(
    report_path: Path,
    course: dict,
    zip_path: Path,
    package_dir: Path,
    checks: list[dict],
    warnings: list[str],
) -> None:
    lines = [
        "# Отчёт сборки курса",
        "",
        f"- **Курс:** {course['title']}",
        f"- **Slug:** `{course['slug']}`",
        f"- **Версия:** {course['version']}",
        f"- **Язык:** {course['language']}",
        f"- **Собрано:** {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- **Пакет:** `{rel(zip_path)}` ({zip_path.stat().st_size / 1024:.1f} КБ)",
        f"- **Распакованная версия:** `{rel(package_dir)}`",
        "",
        "## Модули",
        "",
        "| # | AU | Слайдов | Порог |",
        "| --- | --- | --- | --- |",
    ]
    for index, au in enumerate(course["aus"], start=1):
        lines.append(
            f"| {index} | {au['title']} (`{au['id']}`) | {len(au['slides'])} | "
            f"{int(round(au['masteryScore'] * 100))}% |"
        )

    lines += ["", "## Проверки", ""]
    failed = False
    if not checks:
        lines += [
            "Проверки не запускались (`--no-validate`). Такой пакет нельзя считать готовым к LMS.",
        ]
    else:
        lines += ["| Проверка | Код | Итог |", "| --- | --- | --- |"]
        for check in checks:
            code = check["code"]
            ok = code in (0, 1)
            failed = failed or not ok
            verdict = "ок" if code == 0 else ("предупреждения" if code == 1 else "ошибка")
            lines.append(f"| {check['name']} | {code} | {verdict} |")

        for check in checks:
            lines += [
                "",
                f"### {check['name']}",
                "",
                "```text",
                check["output"] or "(пустой вывод)",
                "```",
            ]

    if warnings:
        lines += ["", "## Предупреждения сборщика", ""]
        lines.extend(f"- {warning}" for warning in warnings)

    lines += ["", "## Что дальше", ""]
    if not checks:
        lines.append(
            "Пакет собран без проверок. Перед загрузкой в LMS пересоберите его без `--no-validate`."
        )
    elif failed:
        lines.append("Пакет **не прошёл** проверки. Исправьте ошибки и пересоберите курс.")
    else:
        lines.append(
            "Пакет готов к загрузке в LMS. Один ZIP содержит `cmi5.xml` и `imsmanifest.xml`: "
            "cmi5-совместимые LMS используют xAPI, SCORM 1.2 LMS — SCORM API."
        )
    lines.append("")
    report_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать пакет курса cmi5 + SCORM 1.2.")
    parser.add_argument("spec", help="Путь к course.json")
    parser.add_argument("--out", help="Путь к итоговому ZIP (по умолчанию dist/<slug>-cmi5.zip)")
    parser.add_argument("--no-validate", action="store_true", help="Не запускать scorm-kit")
    args = parser.parse_args()

    spec_path = Path(args.spec).expanduser().resolve()
    spec_dir = spec_path.parent
    try:
        raw = load_json(spec_path)
        course, errors, warnings = validate_spec(raw, spec_dir)
        if errors:
            print("Спецификация содержит ошибки:", file=sys.stderr)
            for error in errors:
                print(f"  ✗ {error}", file=sys.stderr)
            return 2

        zip_path = Path(args.out).expanduser().resolve() if args.out else DEFAULT_DIST / f"{course['slug']}-cmi5.zip"
        package_dir = zip_path.parent / course["slug"]
        print(f"Сборка: {course['title']} ({len(course['aus'])} AU)")
        for warning in warnings:
            print(f"  ! {warning}")

        build_package(course, spec_dir, package_dir)
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        zip_package(package_dir, zip_path)
        print(f"  ✓ SCORM 1.2: {package_dir / 'imsmanifest.xml'}")
        print(f"  ✓ cmi5:      {package_dir / 'cmi5.xml'}")
        print(f"  ✓ ZIP:       {zip_path} ({zip_path.stat().st_size / 1024:.1f} КБ)")

        checks: list[dict] = []
        if args.no_validate:
            print("  - Проверки пропущены (--no-validate)")
        else:
            checks = validate_package(zip_path)
            failed = False
            for check in checks:
                code = check["code"]
                failed = failed or code not in (0, 1)
                mark = "✓" if code == 0 else ("!" if code == 1 else "✗")
                print(f"  {mark} {check['name']}: код {code}")
                if code not in (0, 1):
                    print(check["output"], file=sys.stderr)

        report_path = zip_path.parent / f"{course['slug']}-build-report.md"
        write_report(report_path, course, zip_path, package_dir, checks, warnings)
        print(f"  ✓ Отчёт:     {report_path}")

        if any(check["code"] not in (0, 1) for check in checks):
            print("Пакет не прошёл проверки — см. отчёт.", file=sys.stderr)
            return 2
        print("Готово.")
        return 0
    except BuildError as exc:
        print(f"Ошибка сборки: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
