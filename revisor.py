#!/usr/bin/env python3
"""Revisor de PRs: referencias rotas y patrones prohibidos.

Informativo: encuentra cosas y las escribe en un comentario, pero nunca hace
fallar al job. El poder de veto se le dara cuando haya historico.

Solo mira los archivos que toca el PR, no el repo entero.

Sesgo deliberado: ante la duda, NO reportar. Un revisor que grita por nada se
acaba ignorando, y entonces no sirve ni cuando acierta.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# Un candidato a referencia no puede llevar ninguno de estos. Mata de golpe
# URLs (por el ':'), colores (#1F3A5F), globs (CONTEXTO_*.md), placeholders con
# angulos (<Name>_<Role>.docx) y trozos de comando ("after: 20").
VETADOS = set(" \t$|<>*?{}[]()#:@!\"'\\,=&;^`\n")

RE_CODIGO_INLINE = re.compile(r"`([^`\n]+)`")
RE_ENLACE_MD = re.compile(r"\]\(([^)\s]+)\)")
RE_CERCA = re.compile(r"^\s*(```|~~~)")


def arbol(raiz: Path):
    """Devuelve (archivos, directorios, basenames, entradas_primer_nivel)."""
    salida = subprocess.run(
        ["git", "-C", str(raiz), "ls-files"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    archivos = {l.strip() for l in salida if l.strip()}
    directorios, basenames, primer_nivel = set(), set(), set()
    for f in archivos:
        partes = f.split("/")
        basenames.add(partes[-1])
        primer_nivel.add(partes[0])
        for i in range(1, len(partes)):
            directorios.add("/".join(partes[:i]))
    primer_nivel |= {d for d in directorios if "/" not in d}
    return archivos, directorios, basenames, primer_nivel


def lineas_utiles(texto: str):
    """Lineas fuera de los bloques de codigo cercados, con su numero."""
    dentro = False
    for n, linea in enumerate(texto.splitlines(), 1):
        if RE_CERCA.match(linea):
            dentro = not dentro
            continue
        if not dentro:
            yield n, linea


def candidatos(linea: str):
    """Solo de code spans y destinos de enlace. La prosa suelta es demasiado ruidosa."""
    for c in RE_CODIGO_INLINE.findall(linea):
        yield c.strip()
    for c in RE_ENLACE_MD.findall(linea):
        yield c.strip()


def es_referencia(c: str, primer_nivel, placeholders) -> bool:
    if not c or len(c) > 200:
        return False
    if VETADOS & set(c):
        return False
    if c.startswith(("/", "~", "./", "../")):
        return False
    if any(ph in c for ph in placeholders):
        return False
    if "/" in c:
        # Solo rutas del repo: su primer segmento tiene que ser una entrada real
        # de primer nivel. Asi identidad/tono.md (otro repo) o references/x.md
        # (relativa a la skill) se ignoran sin ruido.
        return c.split("/")[0] in primer_nivel
    # Sin barra: solo nombres de documento. Nada de ".md" pelado ni de .js.
    return c.endswith(".md") and len(c) > len(".md") and not c.startswith(".")


def existe(c: str, archivos, directorios, basenames) -> bool:
    limpio = c.rstrip("/")
    if "/" in c:
        return limpio in archivos or limpio in directorios
    return c in basenames


def patron_marcador(marcador: str):
    """Regex que casa el marcador sin mirar mayusculas y con cualquier separador.

    "polymarket-copytrader" casa tambien "Polymarket Copytrader",
    "polymarket_copytrader" y "PolymarketCopytrader". Un alias que no sea una
    variante de separador (p. ej. "Polymarket" a secas) va como marcador propio
    en la config: aqui no se adivinan trozos, porque "agent" solo casaria todo.
    """
    partes = [re.escape(p) for p in re.split(r"[-_\s]+", marcador) if p]
    return re.compile(r"[-_\s]?".join(partes), re.IGNORECASE)


def revisar_referencias(rel, texto, arbol_repo, cfg):
    archivos, directorios, basenames, primer_nivel = arbol_repo
    placeholders = cfg["placeholders"]
    ignorar = set(cfg.get("ignorar_referencias", []))
    externos = [patron_marcador(m) for m in cfg.get("marcadores_externos", [])]
    hallazgos, vistos = [], set()
    for n, linea in lineas_utiles(texto):
        # Si la linea ya se sitúa en otro repo (lo nombra, o cita una de sus
        # carpetas), sus nombres pelados son de ESE repo, no de este. Las rutas
        # con barra se siguen comprobando: esas se validan solas por su primer
        # segmento. Sin esto, un "identidad/ completa: `tono.md`, ..." se
        # reporta entero, y son cinco gritos falsos de golpe.
        linea_ajena = any(rx.search(linea) for rx in externos)
        for c in candidatos(linea):
            if c in ignorar or (rel, c) in vistos:
                continue
            if not es_referencia(c, primer_nivel, placeholders):
                continue
            if "/" not in c and linea_ajena:
                continue
            if not existe(c, archivos, directorios, basenames):
                vistos.add((rel, c))
                hallazgos.append({"archivo": rel, "linea": n, "referencia": c})
    return hallazgos


def revisar_patrones(rel, texto, cfg, compilados):
    if rel in set(cfg.get("excluir_de_patrones", [])):
        return []
    marca = cfg.get("marca_permitido")
    hallazgos = []
    for n, linea in enumerate(texto.splitlines(), 1):
        if marca and marca in linea:
            continue
        for etiqueta, rx, motivo in compilados:
            if rx.search(linea):
                hallazgos.append({
                    "archivo": rel, "linea": n, "etiqueta": etiqueta,
                    "motivo": motivo, "fragmento": linea.strip()[:120],
                })
    return hallazgos


def es_texto(rel, cfg) -> bool:
    return not any(rel.lower().endswith(e) for e in cfg["extensiones_binarias"])


def leer(f: Path):
    """Devuelve (texto, None) o (None, motivo). Nunca descarta en silencio.

    Un archivo que el revisor no puede leer es justo donde se esconderia algo,
    asi que el motivo acaba en el comentario.
    """
    try:
        datos = f.read_bytes()
    except OSError as e:
        return None, f"no se puede abrir: {e.strerror or e}"
    try:
        return datos.decode("utf-8"), None
    except UnicodeDecodeError as e:
        if datos.startswith((b"\xff\xfe", b"\xfe\xff")):
            return None, "codificado en UTF-16, no en UTF-8"
        return None, f"no es UTF-8 valido (byte 0x{datos[e.start]:02x} en la posicion {e.start})"


def revisar_carpetas(rel, es_bin: bool, cfg):
    """Carpetas donde solo se admiten ciertas extensiones.

    Vigila la regla que ya esta escrita en contexto/GITHUB_WORKFLOW.md y que
    hasta ahora no vigilaba nadie: en las carpetas de CV solo entran PDFs.

    Solo se reportan BINARIOS. Un .md dentro de cvs/ no es asunto de esta
    regla: lo que se quiere impedir es que se cuele un artefacto intermedio
    como un .docx.
    """
    hallazgos = []
    for regla in cfg.get("carpetas_vigiladas", []):
        carpeta = regla["carpeta"]
        if not rel.startswith(carpeta):
            continue
        permitidas = [e.lower() for e in regla["extensiones_permitidas"]]
        ext = Path(rel).suffix.lower()
        if ext in permitidas:
            continue
        if not es_bin:
            continue
        hallazgos.append({
            "archivo": rel, "carpeta": carpeta,
            "extension": ext or "(sin extension)",
            "permitidas": ", ".join(permitidas),
            "motivo": regla.get("motivo", ""),
        })
    return hallazgos


def revisar_archivos(raiz: Path, cambiados, arbol_repo, cfg, compilados):
    """Devuelve (rotas, patrones, carpetas, ilegibles) de los archivos cambiados.

    Binario, para la regla de carpetas: extension binaria conocida, o contenido
    que no decodifica en UTF-8 (asi un binario con extension que no esta en la
    lista tambien cuenta, se llame como se llame).

    Pero un archivo sin extension binaria que no decodifica NO se salta en
    silencio: ademas va a ilegibles, porque no se ha podido revisar su contenido
    y es justo donde se esconderia algo. Un .docx dentro de cvs/ sale solo en
    carpetas; un binario sin extension conocida dentro de cvs/ sale en las dos.
    """
    rotas, patrones, carpetas, ilegibles = [], [], [], []
    for rel in cambiados:
        f = raiz / rel
        if not f.is_file():
            continue
        binario_por_extension = not es_texto(rel, cfg)
        texto, motivo = (None, None) if binario_por_extension else leer(f)

        # La regla de carpetas se aplica ANTES de filtrar binarios: justamente
        # lo que persigue es un binario, asi que no puede ir detras del filtro.
        carpetas += revisar_carpetas(rel, binario_por_extension or texto is None, cfg)

        if binario_por_extension:
            continue   # el resto de comprobaciones son sobre texto
        if texto is None:
            ilegibles.append({"archivo": rel, "motivo": motivo})
            continue
        if rel.lower().endswith(".md"):
            rotas += revisar_referencias(rel, texto, arbol_repo, cfg)
        patrones += revisar_patrones(rel, texto, cfg, compilados)
    return rotas, patrones, carpetas, ilegibles


def render(cambiados, rotas, patrones, carpetas=(), ilegibles=()) -> str:
    L = ["## Revisor de PRs", ""]
    n = len(cambiados)
    L.append(f"Revisado{'' if n == 1 else 's'} **{n}** archivo{'' if n == 1 else 's'} "
             "del PR. Esta comprobacion es informativa: no bloquea el merge.")
    L.append("")
    if not rotas and not patrones and not carpetas and not ilegibles:
        L.append("**Limpio.** Ninguna referencia rota, ningun patron prohibido, "
                 "ningun binario fuera de sitio y ningun archivo ilegible.")
    else:
        if ilegibles:
            L.append(f"### No he podido leer este archivo ({len(ilegibles)})")
            L.append("")
            L.append("No se ha revisado nada de su contenido: ni referencias ni patrones.")
            L.append("")
            L.append("| archivo | motivo |")
            L.append("|---|---|")
            for h in ilegibles:
                L.append(f"| `{h['archivo']}` | {h['motivo']} |")
            L.append("")
        if rotas:
            L.append(f"### Referencias rotas ({len(rotas)})")
            L.append("")
            L.append("Citadas en un `.md` del PR, pero no existen en el arbol del repo.")
            L.append("")
            L.append("| archivo | linea | referencia |")
            L.append("|---|---|---|")
            for h in rotas:
                L.append(f"| `{h['archivo']}` | {h['linea']} | `{h['referencia']}` |")
            L.append("")
        if patrones:
            L.append(f"### Patrones prohibidos ({len(patrones)})")
            L.append("")
            L.append("| archivo | linea | patron | por que |")
            L.append("|---|---|---|---|")
            for h in patrones:
                L.append(f"| `{h['archivo']}` | {h['linea']} | `{h['etiqueta']}` | {h['motivo']} |")
            L.append("")
        if carpetas:
            L.append(f"### Binarios no permitidos en su carpeta ({len(carpetas)})")
            L.append("")
            L.append("| archivo | extension | permitidas en la carpeta | por que |")
            L.append("|---|---|---|---|")
            for h in carpetas:
                L.append(f"| `{h['archivo']}` | `{h['extension']}` | "
                         f"`{h['permitidas']}` | {h['motivo']} |")
            L.append("")
    L.append("")
    L.append("<sub>La lista de patrones y las exclusiones viven en `revisor/config.json`, "
             "fuera de `.github/`, para poder ampliarlas sin tocar el workflow.</sub>")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default=".")
    ap.add_argument("--cambios", required=True,
                    help="archivo con una ruta por linea (los que toca el PR)")
    ap.add_argument("--config", default="revisor/config.json")
    ap.add_argument("--salida", required=True)
    a = ap.parse_args()

    raiz = Path(a.raiz).resolve()
    cfg = json.loads((raiz / a.config).read_text(encoding="utf-8"))
    compilados = [(p["etiqueta"], re.compile(p["patron"]), p["motivo"])
                  for p in cfg["patrones_prohibidos"]]
    arbol_repo = arbol(raiz)

    cambiados = [l.strip() for l in
                 Path(a.cambios).read_text(encoding="utf-8").splitlines() if l.strip()]

    rotas, patrones, carpetas, ilegibles = revisar_archivos(
        raiz, cambiados, arbol_repo, cfg, compilados)

    Path(a.salida).write_text(render(cambiados, rotas, patrones, carpetas, ilegibles),
                              encoding="utf-8")
    print(f"referencias rotas: {len(rotas)}   patrones prohibidos: {len(patrones)}   "
          f"binarios fuera de sitio: {len(carpetas)}   ilegibles: {len(ilegibles)}")
    return 0   # nunca falla: eso es deliberado


if __name__ == "__main__":
    sys.exit(main())
