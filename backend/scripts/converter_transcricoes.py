"""Converte cada .docx de `docs/transcricoes/` em `AAAA-MM-DD-assunto-bruta.md` (AGENTS.md, 12).

Só converte o .docx que ainda não tem bruta: a primeira linha da bruta diz de qual .docx veio. A
bruta não é versionada (`.gitignore`), porque tem nomes e falas de terceiros; o que vale para o
projeto é o registro sem a parte bruta (`AAAA-MM-DD-assunto.md`), escrito à mão a partir dela.

Lê o XML do .docx com a biblioteca padrão: negrito vira `**`, quebra de linha vira quebra do
Markdown, imagens (as fotos da transcrição do Teams) saem. A data vem do título do Teams
(`-20261204_153528-`), de "4 de dezembro de 2026" no começo ou, sem nenhum, do dia do arquivo.

Uso: `python backend/scripts/converter_transcricoes.py [pasta]`. Roda sozinho a cada pedido ao
Claude (hook em `.claude/settings.json`) e não diz nada quando não há .docx novo.
"""

import re
import sys
import unicodedata
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

FOLDER = Path(__file__).resolve().parents[2] / "docs" / "transcricoes"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
HEADER = '<!-- Convertido de "{name}" em {day}. Fonte bruta: não versionar (.gitignore). -->'
SOURCE = re.compile(r'^<!-- Convertido de "(.+?)"')
TEAMS_DATE = re.compile(r"-(\d{4})(\d{2})(\d{2})_\d{6}-")
WRITTEN_DATE = re.compile(r"\b(\d{1,2}) de (\w+) de (\d{4})\b")
MONTHS = (
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro"
).split()


def _bold(run: ET.Element) -> bool:
    mark = run.find(f"{W}rPr/{W}b")
    return mark is not None and mark.get(f"{W}val", "true") not in ("0", "false")


def _paragraph(paragraph: ET.Element) -> str:
    """O parágrafo em Markdown. Só as runs do próprio parágrafo: o texto de dentro de uma imagem
    (as iniciais na foto do Teams) fica de fora."""
    pieces: list[tuple[bool, str]] = []
    for run in paragraph.findall(f"{W}r") + paragraph.findall(f"{W}hyperlink/{W}r"):
        text = ""
        for node in run:
            if node.tag == f"{W}t":
                text += node.text or ""
            elif node.tag in (f"{W}br", f"{W}cr"):
                text += "\n"
            elif node.tag == f"{W}tab":
                text += " "
        if not text:
            continue
        bold = _bold(run)
        if pieces and pieces[-1][0] == bold:
            pieces[-1] = (bold, pieces[-1][1] + text)
        else:
            pieces.append((bold, text))
    out = ""
    for bold, text in pieces:
        for i, line in enumerate(text.split("\n")):
            if i:
                out += "  \n"
            line = line.replace("*", r"\*")  # asterisco da fala não vira negrito
            core = line.strip()
            if bold and core:  # os espaços ficam fora do ** ("Bruno Conrado   0:04")
                start = line.index(core)
                line = f"{line[:start]}**{core}**{line[start + len(core) :]}"
            out += line
    return out.strip()


def paragraphs(docx: Path) -> list[str]:
    with zipfile.ZipFile(docx) as package:
        root = ET.fromstring(package.read("word/document.xml"))
    body = root.find(f"{W}body")
    found = body.iter(f"{W}p") if body is not None else iter(())
    # só os parágrafos do corpo e das tabelas, não os de dentro das imagens
    inside_drawing = {id(p) for drawing in root.iter(f"{W}drawing") for p in drawing.iter(f"{W}p")}
    return [text for p in found if id(p) not in inside_drawing and (text := _paragraph(p))]


def meeting_day(docx: Path, lines: list[str]) -> date:
    for line in lines[:5]:
        if found := TEAMS_DATE.search(line):
            return date(*map(int, found.groups()))
        if (found := WRITTEN_DATE.search(line)) and found.group(2).lower() in MONTHS:
            day, month, year = found.groups()
            return date(int(year), MONTHS.index(month.lower()) + 1, int(day))
    return date.fromtimestamp(docx.stat().st_mtime)


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "transcricao"


def converted(folder: Path) -> set[str]:
    """Os .docx que já têm bruta, pela primeira linha de cada uma."""
    names = set()
    for raw in folder.glob("*-bruta.md"):
        with raw.open(encoding="utf-8") as file:
            if found := SOURCE.match(file.readline()):
                names.add(found.group(1))
    return names


def convert(docx: Path, today: date | None = None) -> Path:
    lines = paragraphs(docx)
    stem = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", docx.stem)
    base = f"{meeting_day(docx, lines).isoformat()}-{slug(stem)}"
    target = docx.with_name(f"{base}-bruta.md")
    number = 2
    while target.exists():  # outro .docx com o mesmo assunto e dia
        target = docx.with_name(f"{base}-{number}-bruta.md")
        number += 1
    day = (today or date.today()).strftime("%d/%m/%Y")
    text = "\n\n".join([HEADER.format(name=docx.name, day=day), *lines]) + "\n"
    target.write_text(text, encoding="utf-8", newline="\n")  # LF também no Windows
    return target


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    folder = Path(args[0]) if args else FOLDER
    done = converted(folder)
    for docx in sorted(folder.glob("*.docx")):
        if docx.name in done or docx.name.startswith("~$"):  # ~$: o Word com o arquivo aberto
            continue
        try:
            target = convert(docx)
        except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
            print(f"Transcrição não convertida (não é um .docx válido): {docx.name} ({exc})")
            continue
        print(f"Transcrição convertida: {docx.name} -> {target.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
