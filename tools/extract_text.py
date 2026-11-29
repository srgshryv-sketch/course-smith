#!/usr/bin/env python3
"""Extract plain text from course source files.

Supported: .txt, .md, .html, .htm, .docx, .pptx, .pdf (pypdf or pdftotext).
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


def read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "cp1251"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def strip_html(raw: str) -> str:
    raw = re.sub(r"<(script|style|noscript)\b[^>]*>.*?</\1>", " ", raw, flags=re.I | re.S)
    raw = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
    raw = re.sub(r"</(p|div|li|h[1-6]|tr|section|article)>", "\n", raw, flags=re.I)
    raw = re.sub(r"<li\b[^>]*>", "- ", raw, flags=re.I)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = html.unescape(raw)
    return normalize(raw)


def normalize(raw: str) -> str:
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r" *\n *", "\n", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    return raw.strip()


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", errors="replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab\b[^>]*/>", "\t", xml)
    xml = re.sub(r"<w:br\b[^>]*/>", "\n", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    return normalize(html.unescape(xml))


def pptx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        names = [
            name
            for name in archive.namelist()
            if re.match(r"ppt/slides/slide\d+\.xml$", name)
        ]
        names.sort(key=lambda name: int(re.search(r"(\d+)\.xml$", name).group(1)))
        chunks = []
        for index, name in enumerate(names, start=1):
            xml = archive.read(name).decode("utf-8", errors="replace")
            texts = [html.unescape(value) for value in re.findall(r"<a:t>(.*?)</a:t>", xml, re.S)]
            body = normalize("\n".join(texts))
            if body:
                chunks.append(f"## Слайд {index}\n\n{body}")
    return "\n\n".join(chunks)


def pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        PdfReader = None  # type: ignore
    if PdfReader is not None:
        reader = PdfReader(str(path))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages.append(f"## Страница {index}\n\n{normalize(text)}")
        return "\n\n".join(pages)

    if shutil.which("pdftotext"):
        proc = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return normalize(proc.stdout)

    raise RuntimeError(
        "Для PDF нужен pypdf или pdftotext. Установите: python3 -m pip install --user pypdf"
    )


def extract(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md", ".markdown", ".csv"):
        return normalize(read_text(path))
    if suffix in (".html", ".htm"):
        return strip_html(read_text(path))
    if suffix == ".docx":
        return docx_text(path)
    if suffix == ".pptx":
        return pptx_text(path)
    if suffix == ".pdf":
        return pdf_text(path)
    raise RuntimeError(f"Формат {suffix or '(без расширения)'} не поддерживается.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Извлечь текст из материала курса.")
    parser.add_argument("source", help="Путь к файлу")
    parser.add_argument("--out", help="Записать результат в файл вместо stdout")
    args = parser.parse_args()

    source = Path(args.source).expanduser().resolve()
    if not source.is_file():
        print(f"Файл не найден: {source}", file=sys.stderr)
        return 2

    try:
        text = extract(source)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"Не удалось извлечь текст: {exc}", file=sys.stderr)
        return 2

    if args.out:
        target = Path(args.out).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
        print(f"{source.name} → {target} ({len(text)} символов)", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
