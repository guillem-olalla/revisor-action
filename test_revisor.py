#!/usr/bin/env python3
"""Gate test del revisor. Determinista, local, sin red y sin tocar el repo.

Monta un arbol de mentira con la misma forma que CV-Agent y comprueba las dos
cosas que de verdad importan: que caza lo que tiene que cazar, y sobre todo que
NO grita por lo que no debe. Los casos de la segunda lista salen de referencias
reales que ya existen en los .md del repo, que es donde estaban las minas.
"""

import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import revisor  # noqa: E402

# Arbol simulado: (archivos, directorios, basenames, primer_nivel)
ARCHIVOS = {
    "README.md",
    "contexto/GITHUB_WORKFLOW.md",
    "contexto/NO_REDACTAR_ASI.md",
    "contexto/TONO_Guillem.md",
    "cvs/archivo/viejo.pdf",
    "skills/job-application-agent/SKILL.md",
    "skills/job-application-agent/references/github_workflow.md",
    "skills/job-application-agent/scripts/generate_cv.js",
    ".github/workflows/revisor.yml",
    "revisor/config.json",
}
DIRECTORIOS, BASENAMES, PRIMER_NIVEL = set(), set(), set()
for _f in ARCHIVOS:
    _p = _f.split("/")
    BASENAMES.add(_p[-1])
    PRIMER_NIVEL.add(_p[0])
    for _i in range(1, len(_p)):
        DIRECTORIOS.add("/".join(_p[:_i]))
PRIMER_NIVEL |= {d for d in DIRECTORIOS if "/" not in d}
ARBOL = (ARCHIVOS, DIRECTORIOS, BASENAMES, PRIMER_NIVEL)

# Lista corta a proposito. Ver la nota en config.json: palabras como ARCHIVO o
# NOMBRE creaban un punto ciego, porque son palabras normales en nombres de
# archivo en mayusculas de un repo en espanol.
PLACEHOLDERS = ["DATE", "FECHA", "XXX", "TODO", "EJEMPLO", "EXAMPLE", "SLUG",
                "PLACEHOLDER"]

CFG = {
    "placeholders": PLACEHOLDERS,
    "ignorar_referencias": [],
    "marcadores_externos": ["AI-Brain", "identidad/", "agentes/", "mcp-brain",
                            "FundAImental-SaaS", "polymarket-copytrader",
                            "agent-analisi-fonamental", "mailagent"],
    "excluir_de_patrones": ["contexto/GITHUB_WORKFLOW.md", "revisor/config.json"],
    "marca_permitido": "revisor:permitido",
    "extensiones_binarias": [".pdf", ".png", ".docx"],
    "carpetas_vigiladas": [
        {"carpeta": "cvs/", "extensiones_permitidas": [".pdf"], "motivo": "m"},
    ],
    "patrones_prohibidos": [
        {"etiqueta": "git add .", "patron": r"git add\s+\./?(?![\w./\-])", "motivo": "m"},
        {"etiqueta": "git add -A", "patron": r"git add\s+-A(?![\w./\-])", "motivo": "m"},
        {"etiqueta": "git add --all", "patron": r"git add\s+--all(?![\w./\-])", "motivo": "m"},
        {"etiqueta": ".ps1", "patron": r"\.ps1\b", "motivo": "m"},
        {"etiqueta": "Push-CV", "patron": r"Push-CV", "motivo": "m"},
        {"etiqueta": "push-to-repo", "patron": r"push-to-repo", "motivo": "m"},
    ],
}
COMPILADOS = [(p["etiqueta"], re.compile(p["patron"]), p["motivo"])
              for p in CFG["patrones_prohibidos"]]

# --- referencias que DEBEN reportarse como rotas ---------------------------
ROTAS = [
    ("`contexto/NO_EXISTE.md`", "contexto/NO_EXISTE.md"),
    ("mira `cvs/carpeta_inventada/`", "cvs/carpeta_inventada/"),
    ("ver [esto](contexto/fantasma.md)", "contexto/fantasma.md"),
    ("el archivo `INVENTADO_TOTAL.md` manda", "INVENTADO_TOTAL.md"),
    ("`skills/job-application-agent/references/no_esta.md`",
     "skills/job-application-agent/references/no_esta.md"),
    # Una ruta con barra SI se comprueba aunque la linea nombre otro repo: el
    # primer segmento ya dice a que repo pertenece.
    ("En AI-Brain y aqui `contexto/NO_EXISTE.md`", "contexto/NO_EXISTE.md"),
    # Punto ciego que encontro el PR de prueba en vivo: la palabra ARCHIVO
    # estaba en la lista de placeholders y silenciaba nombres reales.
    ("`contexto/NO_EXISTE_ESTE_ARCHIVO.md` no existe",
     "contexto/NO_EXISTE_ESTE_ARCHIVO.md"),
    ("`contexto/NOMBRE_INVENTADO.md` tampoco", "contexto/NOMBRE_INVENTADO.md"),
    ("`contexto/ROL_QUE_NO_HAY.md` tampoco", "contexto/ROL_QUE_NO_HAY.md"),
]

# --- referencias que NO deben reportarse (aqui estaban los falsos positivos) --
LIMPIAS = [
    "`contexto/GITHUB_WORKFLOW.md` existe",
    "`contexto/` existe como carpeta",
    "`cvs/archivo/` existe",
    "`.github/workflows/` existe",
    "`GITHUB_WORKFLOW.md` por basename",
    "`SKILL.md` por basename",
    "`identidad/tono.md` es de AI-Brain, otro repo",
    "`agentes/cv-agent/cv-agent.md` es de AI-Brain",
    "`references/fit_and_ats.md` es relativa a la skill",
    "`scripts/generate_cv.js` es relativa a la skill",
    "`/mnt/skills/public/docx/scripts/office/soffice.py` es del sistema",
    "no crees `sesion_DATE.md` nunca",
    "`CONTEXTO_*.md` es un glob",
    "`<Name>_<Role>.docx` es un placeholder",
    "`Guillem_Olalla_<Rol>.pdf` es un placeholder",
    "color `#1F3A5F`",
    "`*.md text eol=lf` en gitattributes",
    "extension `.md` pelada",
    "extension `.env` pelada",
    "commit `8e21c97`",
    "`after: 20` es config",
    "el repo `CV-Agent`",
    "el repo `guillem-olalla/AI-Brain`",
    "estado `[PENDIENTE]`",
    "ver [la web](https://github.com/guillem-olalla/CV-Agent)",
    "`./relativa.md` empieza por punto barra",
    "`~/casa.md` es del home",
    # Casos reales de contexto/HOJA_DE_RUTA_FULL_STACK_IA.md lineas 74 y 122:
    # nombres pelados de AI-Brain en una linea que ya se sitúa en ese repo.
    "- [x] `identidad/` completa: `quien-soy.md`, `conocimientos.md`, `tono.md`, `no-redactar.md`.",
    "Para AI-Brain, Claude lee `cv-agent.md`, edita anclado a su contenido real.",
    # Marcadores sin distinguir mayusculas y con cualquier separador. Antes solo
    # casaba el slug exacto y estas lineas se reportaban.
    "Viene de ai-brain: `quien-soy.md`.",
    "Doc de Polymarket Copytrader: `00_RESUMEN.md`.",
    "Ver polymarket_copytrader: `00_RESUMEN.md`.",
    "En PolymarketCopytrader esta `01_ARQUITECTURA.md`.",
    "En MAILAGENT esta `ARCHITECTURE.md`.",
    "Carpeta IDENTIDAD/ con `tono.md`.",
]

# --- marcadores: lo que NO debe hacer que una linea se trate como ajena -----
# Si casaran, silenciarian nombres pelados rotos. La variante solo cubre
# separadores y mayusculas, no trozos sueltos del nombre.
ROTAS_PESE_A_PARECIDO = [
    ("Solo Polymarket, sin el resto: `NO_ESTA.md`", "NO_ESTA.md"),
    ("Un agent cualquiera: `NO_ESTA.md`", "NO_ESTA.md"),
    ("Una brain suelta: `NO_ESTA.md`", "NO_ESTA.md"),
]

# --- patrones: (texto, cuantos hallazgos se esperan) -----------------------
PATRONES = [
    # En documentacion casi siempre van dentro de backticks: ese era el agujero
    # que cazo este test la primera vez que se corrio.
    ("corre `git add .` y listo", 1),
    ("nunca `git add -A` jamas", 1),
    ("evita `git add --all` siempre", 1),
    ("corre git add . y listo", 1),
    ("nunca git add -A", 1),
    ("evita git add --all", 1),
    ("(git add .)", 1),
    ('dice "git add ." literal', 1),
    ("git add ./ tambien cuenta", 1),
    ("el script `subir.ps1` no existe", 1),
    ("llama a Push-CV", 1),
    ("usa push-to-repo", 1),
    # Estilo PowerShell: se reporta A PROPOSITO. En este repo PowerShell esta
    # fuera, asi que `git add .\algo` es justo lo que se quiere cazar.
    (r"git add .\contexto\x.md", 1),
    # Los que NO deben saltar:
    ("git add contexto/X.md es correcto", 0),
    ("git add .github/workflows/revisor.yml es correcto", 0),
    ("git add revisor/config.json", 0),
    ("git add ./contexto/x.md es una ruta explicita", 0),
    ("hablamos de powershell en general", 0),
    ("git added something", 0),
    ("add -Auto no es una flag de git add", 0),
]


# --- carpetas vigiladas: (ruta, es_binario, cuantos hallazgos) -------------
CARPETAS = [
    # Lo que debe cazar: binario que no es PDF dentro de cvs/.
    ("cvs/Guillem_Olalla_AIConsultant.docx", True, 1),
    ("cvs/archivo/viejo.docx", True, 1),
    ("cvs/portada.png", True, 1),
    ("cvs/sin_extension", True, 1),
    # Lo que NO debe tocar:
    ("cvs/Guillem_Olalla_AIConsultant.pdf", True, 0),   # es PDF, permitido
    ("cvs/archivo/viejo.pdf", True, 0),
    ("cvs/notas.md", False, 0),                         # texto, no es su asunto
    ("cvs/LEEME.txt", False, 0),
    ("contexto/algo.docx", True, 0),                    # fuera de cvs/
    ("linkedin/mapa.png", True, 0),                     # fuera de cvs/
    ("formacion/titulo.docx", True, 0),                 # formacion/ no se vigila hoy
    ("cvsx/otro.docx", True, 0),                         # no es la carpeta cvs/
]


def main() -> int:
    fallos = 0

    print("=== referencias que deben reportarse ===")
    for texto, esperado in ROTAS:
        h = revisar(texto)
        ok = [x["referencia"] for x in h] == [esperado]
        fallos += 0 if ok else 1
        print(f"{'OK  ' if ok else 'MAL '} {texto[:58]:60} -> {[x['referencia'] for x in h]}")

    print("\n=== referencias que NO deben reportarse (falsos positivos) ===")
    for texto in LIMPIAS:
        h = revisar(texto)
        ok = not h
        fallos += 0 if ok else 1
        print(f"{'OK  ' if ok else 'MAL '} {texto[:58]:60} -> {[x['referencia'] for x in h]}")

    print("\n=== un parecido parcial al nombre de otro repo NO silencia ===")
    for texto, esperado in ROTAS_PESE_A_PARECIDO:
        h = revisar(texto)
        ok = [x["referencia"] for x in h] == [esperado]
        fallos += 0 if ok else 1
        print(f"{'OK  ' if ok else 'MAL '} {texto[:58]:60} -> {[x['referencia'] for x in h]}")

    print("\n=== archivos ilegibles se reportan, no se descartan ===")
    fallos += comprobar_ilegibles()

    print("\n=== bloques de codigo cercados se ignoran ===")
    cercado = "texto\n```\n`contexto/NO_EXISTE.md`\ngit add .\n```\nfin"
    h = revisar(cercado)
    ok = not h
    fallos += 0 if ok else 1
    print(f"{'OK  ' if ok else 'MAL '} referencia dentro de ``` -> {[x['referencia'] for x in h]}")

    print("\n=== patrones prohibidos ===")
    for texto, esperado in PATRONES:
        h = revisar_pat(texto)
        ok = len(h) == esperado
        fallos += 0 if ok else 1
        etiquetas = [x["etiqueta"] for x in h]
        print(f"{'OK  ' if ok else 'MAL '} esperaba {esperado}, salio {len(h)}  "
              f"{texto[:46]:48} {etiquetas}")

    print("\n=== la exclusion por archivo funciona ===")
    h = revisar_pat("git add .", rel="contexto/GITHUB_WORKFLOW.md")
    ok = not h
    fallos += 0 if ok else 1
    print(f"{'OK  ' if ok else 'MAL '} GITHUB_WORKFLOW.md excluido -> {len(h)} hallazgos")

    print("\n=== la marca de escape funciona ===")
    h = revisar_pat("git add .   <!-- revisor:permitido -->")
    ok = not h
    fallos += 0 if ok else 1
    print(f"{'OK  ' if ok else 'MAL '} linea con marca -> {len(h)} hallazgos")

    print("\n=== carpetas vigiladas (solo PDFs en cvs/) ===")
    for rel, es_bin, esperado in CARPETAS:
        h = revisor.revisar_carpetas(rel, es_bin, CFG)
        ok = len(h) == esperado
        fallos += 0 if ok else 1
        print(f"{'OK  ' if ok else 'MAL '} esperaba {esperado}, salio {len(h)}  "
              f"{'bin ' if es_bin else 'txt '} {rel}")

    print(f"\nVEREDICTO: {'todo correcto' if fallos == 0 else str(fallos) + ' FALLOS'}")
    return 1 if fallos else 0


def comprobar_ilegibles() -> int:
    """Arbol real en un temporal: UTF-16 (el requirements.txt de un pip freeze
    en PowerShell 5), bytes no UTF-8, un binario por extension y uno legible."""
    fallos = 0
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        (raiz / "requirements.txt").write_bytes("git add .\nhttpx\n".encode("utf-16"))
        (raiz / "latin1.md").write_bytes("se\xf1al `NO_EXISTE.md`\n".encode("latin-1"))
        (raiz / "foto.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
        (raiz / "bien.md").write_text("git add .\n", encoding="utf-8")
        cambiados = ["requirements.txt", "latin1.md", "foto.png", "bien.md", "borrado.md"]

        rotas, patrones, carpetas, ilegibles = revisor.revisar_archivos(
            raiz, cambiados, ARBOL, CFG, COMPILADOS)
        casos = [
            ("fuera de cvs/ no hay binarios fuera de sitio", not carpetas),
            ("los dos ilegibles, en orden",
             [x["archivo"] for x in ilegibles] == ["requirements.txt", "latin1.md"]),
            ("motivo UTF-16 explicito", ilegibles[0]["motivo"] == "codificado en UTF-16, no en UTF-8"
             if ilegibles else False),
            ("motivo no UTF-8 con byte y posicion",
             len(ilegibles) > 1 and ilegibles[1]["motivo"] == "no es UTF-8 valido (byte 0xf1 en la posicion 2)"),
            ("el binario por extension no cuenta como ilegible",
             all(x["archivo"] != "foto.png" for x in ilegibles)),
            ("un borrado no cuenta como ilegible",
             all(x["archivo"] != "borrado.md" for x in ilegibles)),
            ("el legible se sigue revisando", [x["archivo"] for x in patrones] == ["bien.md"]),
            ("del ilegible no sale nada mas", not rotas),
        ]

        md = revisor.render(cambiados, rotas, patrones, ilegibles=ilegibles)
        casos += [
            ("comentario: seccion propia con recuento",
             "### No he podido leer este archivo (2)" in md),
            ("comentario: fila con archivo y motivo",
             "| `requirements.txt` | codificado en UTF-16, no en UTF-8 |" in md),
            ("comentario: con solo ilegibles NO dice Limpio",
             "**Limpio.**" not in revisor.render(cambiados, [], [], ilegibles=ilegibles)),
            ("comentario: sin nada dice Limpio",
             "**Limpio.**" in revisor.render(cambiados, [], [], [], [])),
        ]

    # Cruce con la regla de carpetas (PR #9). Binario para carpetas = extension
    # binaria o no decodifica; pero lo que no decodifica sin extension binaria
    # ademas es ilegible, nunca se salta en silencio.
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        (raiz / "cvs").mkdir()
        (raiz / "cvs/cv.docx").write_bytes(b"PK\x03\x04\xff\x00")
        (raiz / "cvs/sin_extension").write_bytes(b"\x00\xff\xfe\x80")
        (raiz / "cvs/cv.pdf").write_bytes(b"%PDF-1.7\n\xff")
        (raiz / "cvs/notas.md").write_text("git add .\n", encoding="utf-8")
        cambiados = ["cvs/cv.docx", "cvs/sin_extension", "cvs/cv.pdf", "cvs/notas.md"]

        rotas, patrones, carpetas, ilegibles = revisor.revisar_archivos(
            raiz, cambiados, ARBOL, CFG, COMPILADOS)
        md = revisor.render(cambiados, rotas, patrones, carpetas, ilegibles)
        casos += [
            ("carpetas: .docx y binario sin extension, en orden",
             [x["archivo"] for x in carpetas] == ["cvs/cv.docx", "cvs/sin_extension"]),
            ("carpetas: el binario sin extension ademas es ilegible",
             [x["archivo"] for x in ilegibles] == ["cvs/sin_extension"]),
            ("carpetas: el .docx (binario por extension) no es ilegible",
             all(x["archivo"] != "cvs/cv.docx" for x in ilegibles)),
            ("carpetas: el .md de texto se sigue revisando",
             [x["archivo"] for x in patrones] == ["cvs/notas.md"]),
            ("comentario: salen las dos secciones",
             "### Binarios no permitidos en su carpeta (2)" in md
             and "### No he podido leer este archivo (1)" in md),
        ]
    for nombre, ok in casos:
        fallos += 0 if ok else 1
        print(f"{'OK  ' if ok else 'MAL '} {nombre}")
    return fallos


def revisar(texto, rel="doc.md"):
    return revisor.revisar_referencias(rel, texto, ARBOL, CFG)


def revisar_pat(texto, rel="doc.md"):
    return revisor.revisar_patrones(rel, texto, CFG, COMPILADOS)


if __name__ == "__main__":
    sys.exit(main())
