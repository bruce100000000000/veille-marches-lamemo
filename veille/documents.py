"""Préparation des documents d'un dossier : décompression, typage, extraction du texte page par page."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from .util import log, normaliser, sha256_fichier

EXT_TEXTE = {".pdf", ".docx", ".txt", ".odt"}
EXT_ARCHIVE = {".zip", ".rar", ".7z"}
SEUIL_PDF_SCANNE = 80   # caractères moyens par page en dessous desquels le PDF est probablement scanné


def type_document(nom: str, debut_texte: str = "") -> str:
    n = normaliser(nom) + " " + normaliser(debut_texte[:1500])
    regles = [
        ("RC", r"\brc\b|reglement de (la )?consultation|reglement_consultation|\breglement\b"),
        ("CPS", r"\bcps\b|cahier des prescriptions speciales|cahier_des_prescriptions"),
        ("TDR", r"\btdr\b|termes de reference"),
        ("Avis", r"\bavis\b|avis d'appel"),
        ("BPDE", r"\bbp(de|u)?\b|bordereau des prix|detail estimatif|\bdqe\b"),
        ("Modèles", r"modele|acte d'engagement|declaration sur l'honneur|annexe"),
        ("Rectificatif", r"rectificatif|additif|modificatif|avis de report"),
    ]
    nom_seul = normaliser(nom)
    for t, motif in regles:            # le nom de fichier prime
        if re.search(motif, nom_seul):
            return t
    for t, motif in regles:
        if re.search(motif, n):
            return t
    return "Autre"


def decompresser(dossier: Path) -> list[str]:
    """Décompresse récursivement les archives ZIP. Renvoie les messages pour les archives non traitées."""
    messages = []
    for _ in range(4):                # archives imbriquées
        archives = [p for p in dossier.rglob("*") if p.suffix.lower() in EXT_ARCHIVE and not (p.parent / (p.stem + "_extrait")).exists()]
        if not archives:
            break
        for a in archives:
            cible = a.parent / (a.stem + "_extrait")
            if a.suffix.lower() == ".zip" and zipfile.is_zipfile(a):
                try:
                    with zipfile.ZipFile(a) as z:
                        for info in z.infolist():
                            nom = info.filename
                            try:                    # noms encodés en CP437 par certains outils Windows
                                nom = nom.encode("cp437").decode("utf-8")
                            except (UnicodeEncodeError, UnicodeDecodeError):
                                pass
                            dest = (cible / nom).resolve()
                            if not str(dest).startswith(str(cible.resolve())):
                                continue            # protection contre les chemins hors dossier
                            if info.is_dir():
                                dest.mkdir(parents=True, exist_ok=True)
                                continue
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            with z.open(info) as src, open(dest, "wb") as out:
                                shutil.copyfileobj(src, out)
                except zipfile.BadZipFile as e:
                    messages.append(f"Archive illisible {a.name} : {e}")
                    cible.mkdir(exist_ok=True)
            else:
                septzip = shutil.which("7z") or shutil.which("7z.exe")
                if septzip:
                    cible.mkdir(exist_ok=True)
                    subprocess.run([septzip, "x", "-y", f"-o{cible}", str(a)], capture_output=True)
                else:
                    messages.append(f"{a.name} : format {a.suffix} non pris en charge sans 7-Zip → décompression manuelle")
                    cible.mkdir(exist_ok=True)
    return messages


def extraire_pages(chemin: Path) -> tuple[list[str], str]:
    """Renvoie (pages, statut). Pour un DOCX, une « page » = un bloc de ~35 paragraphes (indiqué « section »)."""
    ext = chemin.suffix.lower()
    try:
        if ext == ".pdf":
            import pymupdf
            with pymupdf.open(chemin) as doc:
                pages = [p.get_text("text") for p in doc]
            moyenne = sum(len(p.strip()) for p in pages) / max(len(pages), 1)
            if moyenne < SEUIL_PDF_SCANNE:
                return pages, "scanne"
            return pages, "ok"
        if ext == ".docx":
            import docx
            d = docx.Document(chemin)
            paras = [p.text for p in d.paragraphs if p.text.strip()]
            for t in d.tables:
                for row in t.rows:
                    paras.append(" | ".join(c.text.strip() for c in row.cells))
            pages = ["\n".join(paras[i:i + 35]) for i in range(0, len(paras), 35)] or [""]
            return pages, "ok_sections"
        if ext == ".txt":
            return [chemin.read_text(encoding="utf-8", errors="replace")], "ok"
    except Exception as e:  # document corrompu ou protégé
        return [], f"erreur : {e}"
    return [], "format_non_lu"


def preparer_dossier(dossier: Path) -> dict:
    """Décompresse puis extrait le texte de tous les documents lisibles. Résultat mis en cache (texte.json)."""
    cache = dossier / "_texte.json"
    messages = decompresser(dossier)
    fichiers = sorted(p for p in dossier.rglob("*") if p.is_file() and not p.name.startswith("_")
                      and p.suffix.lower() not in EXT_ARCHIVE)
    ancien = {}
    if cache.exists():
        try:
            ancien = {d["sha256"]: d for d in json.loads(cache.read_text(encoding="utf-8"))["documents"]}
        except (json.JSONDecodeError, KeyError):
            ancien = {}
    docs = []
    for f in fichiers:
        sha = sha256_fichier(f)
        rel = str(f.relative_to(dossier))
        if sha in ancien:
            d = dict(ancien[sha]); d["chemin"] = rel
            docs.append(d)
            continue
        if f.suffix.lower() in EXT_TEXTE:
            pages, statut = extraire_pages(f)
        elif f.suffix.lower() in (".doc", ".xls", ".xlsx", ".odt", ".rtf"):
            pages, statut = [], "format_non_lu"
        else:
            continue
        d = {"chemin": rel, "nom": f.name, "sha256": sha, "pages": pages, "statut": statut,
             "type": type_document(f.name, pages[0] if pages else "")}
        docs.append(d)
        log.debug("    %s : %s, %s page(s)", f.name, statut, len(pages))
    resultat = {"documents": docs, "messages": messages}
    cache.write_text(json.dumps(resultat, ensure_ascii=False), encoding="utf-8")
    return resultat
