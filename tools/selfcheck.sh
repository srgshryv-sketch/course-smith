#!/usr/bin/env bash
# CourseSmith selfcheck: deterministic install verification.
# Usage: bash tools/selfcheck.sh [--with-llm]

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 2

WITH_LLM=0
if [ "${1:-}" = "--with-llm" ]; then
  WITH_LLM=1
fi

PASS=0
FAIL=0
WARN=0

ok() { printf '[OK]   %s\n' "$1"; PASS=$((PASS + 1)); }
warn() { printf '[WARN] %s\n' "$1"; WARN=$((WARN + 1)); }
fail() { printf '[FAIL] %s\n' "$1"; FAIL=$((FAIL + 1)); }
have() { command -v "$1" >/dev/null 2>&1; }

TMP_LOG="$(mktemp "${TMPDIR:-/tmp}/coursesmith-selfcheck.XXXXXX")"
trap 'rm -f "$TMP_LOG"' EXIT

echo "CourseSmith selfcheck"
echo "Корень: $ROOT"
echo

# --- Инструменты -----------------------------------------------------------

if have git; then ok "git найден"; else fail "git не найден"; fi
if have node; then
  NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
  if [ "$NODE_MAJOR" -ge 18 ]; then ok "Node.js $(node -v)"; else fail "нужен Node.js 18+, найден $(node -v 2>/dev/null)"; fi
else
  fail "Node.js не найден (нужен 18+)"
fi
if have npm; then ok "npm $(npm -v 2>/dev/null)"; else fail "npm не найден"; fi
if have python3; then
  if python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
    ok "Python $(python3 -V 2>&1 | cut -d' ' -f2)"
  else
    fail "нужен Python 3.9+, найден $(python3 -V 2>&1)"
  fi
else
  fail "python3 не найден"
fi
if have unzip; then ok "unzip найден"; else fail "unzip не найден (нужен scorm-kit)"; fi
if have zip; then ok "zip найден"; else fail "zip не найден (нужен scorm-kit)"; fi

# --- Файлы проекта ---------------------------------------------------------

REQUIRED_FILES=(
  "README.md"
  "INSTALL.md"
  "AGENTS.md"
  "docs/course-spec.md"
  "examples/demo/course.json"
  "examples/demo/assets/anatomy.svg"
  "tools/build_course.py"
  "tools/extract_text.py"
  "tools/template/shell.html"
  "tools/template/shared/player.css"
  "tools/template/shared/player.js"
  "tools/template/shared/runtime.js"
  ".kimi-code/agents/course-smith.md"
  ".kimi-code/agents/content-architect.md"
  ".kimi-code/agents/package-builder.md"
)
MISSING=0
for file in "${REQUIRED_FILES[@]}"; do
  if [ ! -f "$file" ]; then
    fail "нет файла: $file"
    MISSING=1
  fi
done
if [ "$MISSING" -eq 0 ]; then ok "структура проекта на месте"; fi

for agent in course-smith content-architect package-builder; do
  FILE=".kimi-code/agents/$agent.md"
  if [ -f "$FILE" ] && grep -q '^name: ' "$FILE" && grep -q '^description: ' "$FILE"; then
    ok "профиль агента: $agent"
  else
    fail "профиль агента повреждён или отсутствует: $agent"
  fi
done

# --- Зависимости -----------------------------------------------------------

if [ -f "node_modules/scorm-kit/bin/scorm-kit.js" ]; then
  ok "scorm-kit установлен"
else
  fail "scorm-kit не установлен — выполните: npm install"
fi

# --- Сборка демо -----------------------------------------------------------

if [ "$FAIL" -eq 0 ]; then
  if python3 tools/build_course.py examples/demo/course.json >"$TMP_LOG" 2>&1; then
    ok "demo: сборка завершилась с кодом 0"
  else
    fail "demo: сборка упала"
  fi
  if grep -Eq 'cmi5 lint: код [01]' "$TMP_LOG" &&
     grep -Eq 'scorm lint: код [01]' "$TMP_LOG" &&
     grep -Eq 'a11y: код [01]' "$TMP_LOG" &&
     grep -Eq 'privacy: код [01]' "$TMP_LOG"; then
    ok "demo: четыре проверки без ошибок"
  else
    fail "demo: не все проверки прошли (ожидались коды 0 или 1)"
  fi
  if [ -f "dist/emk-cmi5-demo-cmi5.zip" ] && [ -f "dist/emk-cmi5-demo-build-report.md" ]; then
    ok "demo: ZIP и отчёт созданы"
  else
    fail "demo: ZIP или отчёт не созданы"
  fi
else
  warn "сборка пропущена: сначала устраните ошибки выше"
fi

# --- Содержимое пакета -----------------------------------------------------

ZIP="dist/emk-cmi5-demo-cmi5.zip"
if [ -f "$ZIP" ]; then
  if python3 - "$ZIP" <<'PY'
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

path = sys.argv[1]
with zipfile.ZipFile(path) as archive:
    names = set(archive.namelist())
    required = {
        "cmi5.xml",
        "imsmanifest.xml",
        "au-1/index.html",
        "au-2/index.html",
        "au-3/index.html",
        "shared/player.css",
        "shared/player.js",
        "shared/runtime.js",
        "assets/anatomy.svg",
    }
    missing = sorted(required - names)
    if missing:
        print("нет в ZIP: " + ", ".join(missing))
        raise SystemExit(1)

    cmi5 = archive.read("cmi5.xml").decode("utf-8")
    manifest = archive.read("imsmanifest.xml").decode("utf-8")
    if "https://w3id.org/xapi/profiles/cmi5/v1" not in cmi5:
        print("cmi5.xml: неверный namespace")
        raise SystemExit(1)
    if len(re.findall(r"<au\b", cmi5)) != 3:
        print("cmi5.xml: ожидались 3 AU")
        raise SystemExit(1)
    if 'lang="en"' not in cmi5:
        print("cmi5.xml: нет английского langstring")
        raise SystemExit(1)
    if manifest.count('adlcp:scormtype="sco"') != 3:
        print("imsmanifest.xml: ожидались 3 SCO")
        raise SystemExit(1)
    if "<adlcp:masteryscore>" not in manifest:
        print("imsmanifest.xml: нет masteryscore")
        raise SystemExit(1)

    for name in names:
        if name.endswith(".html"):
            html = archive.read(name).decode("utf-8")
            if re.search(r'(?:src|href)="https?://', html):
                print(f"{name}: внешняя ссылка в src/href")
                raise SystemExit(1)

    ET.fromstring(cmi5)
    ET.fromstring(manifest)
PY
  then
    ok "demo: манифесты, 3 AU и локальные ссылки корректны"
  else
    fail "demo: проверка содержимого ZIP не прошла"
  fi

  if [ -f "node_modules/scorm-kit/bin/scorm-kit.js" ]; then
    if node node_modules/scorm-kit/bin/scorm-kit.js cmi5 lint "$ZIP" --no-color >"$TMP_LOG" 2>&1; then
      ok "demo: cmi5 lint напрямую — чисто"
    else
      CODE=$?
      if [ "$CODE" -eq 1 ]; then warn "demo: cmi5 lint напрямую — предупреждения"; else fail "demo: cmi5 lint напрямую — ошибка"; fi
    fi
  fi
else
  fail "demo: ZIP не найден"
fi

# --- CLI и профиль агента --------------------------------------------------

if have kimi; then
  ok "Kimi Code CLI: $(kimi --version 2>&1 | head -1)"
  if [ "$WITH_LLM" -eq 1 ]; then
    OUT="$(kimi --agent course-smith -p "Ответь одной строкой: профиль загружен." 2>&1)"
    CODE=$?
    if [ "$CODE" -eq 0 ] && printf '%s' "$OUT" | grep -qi "профиль"; then
      ok "kimi --agent course-smith запускается"
    else
      fail "kimi --agent course-smith не запускается (код $CODE)"
      printf '%s\n' "$OUT" | tail -20
    fi
  else
    warn "проверка LLM-профиля пропущена; запустите: bash tools/selfcheck.sh --with-llm"
  fi
else
  warn "kimi CLI не найден: сборщик работает, но агент не запустится"
fi

echo
echo "ИТОГ: PASS=$PASS FAIL=$FAIL WARN=$WARN"
if [ "$FAIL" -ne 0 ]; then
  echo "Установка не завершена. Исправьте ошибки и повторите."
  exit 1
fi

echo "Установка проверена. Следующий шаг: заполните «референсы/» и «текст для курса/»."
exit 0
