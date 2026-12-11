#!/usr/bin/env python3
"""Keep HelloShard's translations in step with its interface.

    translations.py update     collect marked text into helloshard.pot and add
                               it to every language file, keeping translations
    translations.py check      fail if anything is out of date or broken
    translations.py status     how much of each language is translated
    translations.py new LANG   start a language, such as "fr" or "pt_BR"

Text is marked in the code with _(), N_() and ngettext(); see helloshard/i18n.py.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "helloshard"
sys.path.insert(0, str(ROOT / "src"))
from helloshard.i18n import PO_DIR, parse_po  # noqa: E402

TEMPLATE = PO_DIR / "helloshard.pot"
PLACEHOLDER_HINT = "#. Keep each {placeholder} exactly as it is."
HEADER = '''msgid ""
msgstr ""
"Project-Id-Version: HelloShard\\n"
"Report-Msgid-Bugs-To: https://github.com/SpiderX09/helloshard-linux/issues\\n"
"Language: {language}\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"
"Plural-Forms: {plural}\\n"
'''
# Plural rules for languages someone may start; others get the same rule as
# English, which the translator corrects.
PLURALS = {
    "de": "nplurals=2; plural=(n != 1);", "es": "nplurals=2; plural=(n != 1);",
    "fr": "nplurals=2; plural=(n > 1);", "pt_BR": "nplurals=2; plural=(n > 1);",
    "ru": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && "
          "(n%100<10 || n%100>=20) ? 1 : 2);",
    "tr": "nplurals=2; plural=(n != 1);", "fa": "nplurals=2; plural=(n > 1);",
    "zh_CN": "nplurals=1; plural=0;", "vi": "nplurals=1; plural=0;",
    "id": "nplurals=1; plural=0;", "ar": "nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 "
          ": n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);",
}


def quote(text):
    escaped = (text.replace("\\", "\\\\").replace('"', '\\"')
               .replace("\n", "\\n").replace("\t", "\\t"))
    return f'"{escaped}"'


def extract():
    """{(msgid, plural): [locations]} for every marked text, in file order."""
    found = {}
    for path in sorted(SOURCE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        calls = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Name)
                        and n.func.id in ("_", "N_", "ngettext")),
                       key=lambda n: (n.lineno, n.col_offset))
        for call in calls:
            where = f"{path.relative_to(ROOT)}:{call.lineno}"
            wanted = 2 if call.func.id == "ngettext" else 1
            if any(isinstance(a, ast.JoinedStr) for a in call.args[:wanted]):
                sys.exit(f"{where}: {call.func.id}() needs plain text, not an "
                         "f-string: use {placeholders} and .format()")
            texts = [a.value for a in call.args[:wanted] if isinstance(a, ast.Constant)
                     and isinstance(a.value, str)]
            if len(texts) < wanted:
                continue          # text marked elsewhere with N_(), such as a name
            key = (texts[0], texts[1] if wanted == 2 else None)
            found.setdefault(key, []).append(where)
    return found


def _placeholders(text):
    import string
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)


def _entry(msgid, plural, translations, locations, nplurals):
    lines = []
    if _placeholders(msgid):
        lines.append(PLACEHOLDER_HINT)
    lines += [f"#: {where}" for where in locations]
    lines.append(f"msgid {quote(msgid)}")
    if plural is None:
        lines.append(f"msgstr {quote(translations.get(0, ''))}")
    else:
        lines.append(f"msgid_plural {quote(plural)}")
        for index in range(nplurals):
            lines.append(f"msgstr[{index}] {quote(translations.get(index, ''))}")
    return "\n".join(lines)


def _nplurals(header):
    import re
    match = re.search(r"nplurals\s*=\s*(\d+)", header)
    return int(match.group(1)) if match else 2


def render(found, language=None, old=None):
    old = old or []
    known = {(e.msgid, e.plural): e for e in old if e.msgid}
    header_entry = next((e for e in old if e.msgid == ""), None)
    if header_entry is not None:
        header = "msgid \"\"\nmsgstr \"\"\n" + "\n".join(
            quote(line + "\n") for line in header_entry.msgstr[0].splitlines())
        plural_rule = header_entry.msgstr[0]
    else:
        rule = PLURALS.get(language, PLURALS.get((language or "").split("_")[0],
                                                 "nplurals=2; plural=(n != 1);"))
        header = HEADER.format(language=language or "", plural=rule if language else
                               "nplurals=INTEGER; plural=EXPRESSION;").rstrip("\n")
        plural_rule = rule
    nplurals = _nplurals(plural_rule) if language else 2
    parts = [header]
    for (msgid, plural), locations in found.items():
        previous = known.get((msgid, plural))
        translations = previous.msgstr if previous and language else {}
        text = _entry(msgid, plural, translations, locations, nplurals)
        if previous is not None and language and "fuzzy" in previous.flags:
            text = "#, fuzzy\n" + text
        parts.append(text)
    return "\n\n".join(parts) + "\n"


def languages():
    return sorted(p for p in PO_DIR.glob("*.po"))


def update():
    found = extract()
    TEMPLATE.write_text(render(found), encoding="utf-8")
    for path in languages():
        old = parse_po(path.read_text(encoding="utf-8"), path.name)
        path.write_text(render(found, path.stem, old), encoding="utf-8")
    print(f"{len(found)} texts; updated {TEMPLATE.name} and "
          f"{', '.join(p.name for p in languages()) or 'no languages'}")


def _texts(po):
    """A .po file without its source line numbers, which move with every edit."""
    return [line for line in po.splitlines() if not line.startswith("#:")]


def problems():
    """Everything wrong with the translation files, as readable lines."""
    found = extract()
    wrong = []
    if not TEMPLATE.exists() or _texts(TEMPLATE.read_text(encoding="utf-8")) \
            != _texts(render(found)):
        wrong.append(f"{TEMPLATE.name} is out of date: run packaging/translations.py update")
    for path in languages():
        try:
            entries = parse_po(path.read_text(encoding="utf-8"), path.name)
        except (ValueError, SyntaxError, UnicodeDecodeError) as exc:
            wrong.append(f"{path.name}: {exc}")
            continue
        keys = {(e.msgid, e.plural) for e in entries if e.msgid}
        if keys != set(found):
            wrong.append(f"{path.name} is out of date: run packaging/translations.py update")
        for entry in entries:
            if not entry.msgid or not entry.translated:
                continue
            wanted = _placeholders(entry.msgid)
            for index, text in entry.msgstr.items():
                if _placeholders(text) != wanted:
                    wrong.append(f"{path.name}: placeholders differ in "
                                 f"{entry.msgid[:50]!r}: {wanted} vs {_placeholders(text)}")
    return wrong


def status():
    found = extract()
    for path in languages():
        entries = parse_po(path.read_text(encoding="utf-8"), path.name)
        done = sum(1 for e in entries if e.msgid and e.translated)
        print(f"{path.stem}: {done} of {len(found)} translated")


def new(language):
    path = PO_DIR / f"{language}.po"
    if path.exists():
        sys.exit(f"{path.name} already exists")
    path.write_text(render(extract(), language), encoding="utf-8")
    print(f"Created {path.relative_to(ROOT)}")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "update":
        update()
    elif command == "check":
        wrong = problems()
        print("\n".join(wrong) or "Translations are up to date")
        sys.exit(1 if wrong else 0)
    elif command == "status":
        status()
    elif command == "new" and len(sys.argv) == 3:
        new(sys.argv[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
