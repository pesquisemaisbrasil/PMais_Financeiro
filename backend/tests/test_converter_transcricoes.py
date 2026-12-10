"""O comando `scripts/converter_transcricoes.py`: cada .docx da pasta vira uma bruta, uma vez só."""

import zipfile
from datetime import date
from pathlib import Path

import pytest

from scripts import converter_transcricoes as conv

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
TITLE = (
    "<w:p><w:r><w:rPr><w:b/></w:rPr>"
    "<w:t>Reunião-20261204_153528-Gravação de Reunião</w:t></w:r></w:p>"
)
# Fala do Teams: foto (com as iniciais dentro), nome em negrito com espaços, hora, quebra, texto.
SPEECH = (
    "<w:p>"
    "<w:r><w:drawing><w:txbxContent><w:p><w:r><w:t>BC</w:t></w:r></w:p></w:txbxContent></w:drawing></w:r>"
    '<w:r><w:rPr><w:b/></w:rPr><w:br/><w:t xml:space="preserve">Pessoa Fictícia   </w:t></w:r>'
    "<w:r><w:t>0:04</w:t></w:r>"
    "<w:r><w:br/><w:t>Valor de **** reais.</w:t></w:r>"
    "</w:p>"
)


def docx(path: Path, *paragraphs: str) -> Path:
    body = "".join(paragraphs)
    with zipfile.ZipFile(path, "w") as package:
        xml = f"<w:document {NS}><w:body>{body}</w:body></w:document>"
        package.writestr("word/document.xml", xml)
    return path


def test_converte_a_fala_do_teams(tmp_path: Path) -> None:
    source = docx(tmp_path / "Revisão e testes.docx", TITLE, SPEECH)

    target = conv.convert(source, today=date(2026, 12, 9))

    assert target.name == "2026-12-04-revisao-e-testes-bruta.md"
    assert target.read_bytes().decode("utf-8").split("\n\n") == [
        '<!-- Convertido de "Revisão e testes.docx" em 09/12/2026.'
        " Fonte bruta: não versionar (.gitignore). -->",
        "**Reunião-20261204_153528-Gravação de Reunião**",
        "**Pessoa Fictícia**   0:04  \nValor de \\*\\*\\*\\* reais.\n",
    ]


def test_data_escrita_e_data_do_arquivo(tmp_path: Path) -> None:
    when = "<w:p><w:r><w:t>4 de dezembro de 2026, 18:35</w:t></w:r></w:p>"
    written = docx(tmp_path / "a.docx", when)
    assert conv.convert(written).name == "2026-12-04-a-bruta.md"

    plain = docx(tmp_path / "2026-11-30-Sem Data.docx", "<w:p><w:r><w:t>Oi</w:t></w:r></w:p>")
    day = date.fromtimestamp(plain.stat().st_mtime).isoformat()
    # sem data no texto: vale o dia do arquivo; a data do nome antigo sai do assunto
    assert conv.convert(plain).name == f"{day}-sem-data-bruta.md"


def test_mesmo_assunto_e_dia_ganha_numero(tmp_path: Path) -> None:
    first = docx(tmp_path / "x.docx", TITLE)
    (tmp_path / "2026-12-04-x-bruta.md").write_text("já existe")
    (tmp_path / "2026-12-04-x-2-bruta.md").write_text("já existe")

    assert conv.convert(first).name == "2026-12-04-x-3-bruta.md"


def test_converte_so_o_novo(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    docx(tmp_path / "Reunião.docx", TITLE, SPEECH)
    (tmp_path / "~$Reunião.docx").write_bytes(b"trava do Word")
    (tmp_path / "quebrado.docx").write_bytes(b"isto nao e um zip")

    assert conv.main([str(tmp_path)]) == 0
    first = capsys.readouterr().out
    assert "Transcrição convertida: Reunião.docx -> 2026-12-04-reuniao-bruta.md" in first
    assert "Transcrição não convertida (não é um .docx válido): quebrado.docx" in first
    assert "~$" not in first

    assert conv.main([str(tmp_path)]) == 0
    assert "convertida:" not in capsys.readouterr().out  # a bruta já diz de qual .docx veio
    assert sorted(p.name for p in tmp_path.glob("*-bruta.md")) == ["2026-12-04-reuniao-bruta.md"]
