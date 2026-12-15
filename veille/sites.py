"""Sites officiels des acheteurs : lecture générique des tableaux / listes d'appels d'offres.

Deux types de sources (config/sources_acheteurs.yaml) :
- « atexo » : plateforme identique au portail national (ex. MASEN) → collecteur du portail ;
- « page »  : page publique listant les appels d'offres (tableau ou liste) → lecture générique ci-dessous.
Chaque ligne retenue doit comporter un intitulé et une date limite ; les avis d'attribution,
résultats, PV et programmes prévisionnels sont ignorés. Les documents liés (PDF, ZIP, DOCX) sont
publics et téléchargés directement.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse, unquote

from bs4 import BeautifulSoup

from .portail_ma import Avis, Portail
from .util import decoder_html, empreinte, espaces, log, nom_fichier_sur, normaliser, parser_date

DOC = re.compile(r"\.(pdf|zip|rar|docx?|xlsx?)(\?|#|$)", re.I)
IGNORER = re.compile(r"attribution|resultats?\b|proces[- ]verbal|\bpv\b|programme previsionnel|annul|infructueu|report de la seance|liste des entreprises exclues|recrutement|concours de recrutement")
DATE = re.compile(r"\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{4}(?:\D{1,8}\d{1,2}\s*[:h]\s*\d{2})?|\d{1,2}\s+(?:janv|fevr|mars|avr|mai|juin|juil|aout|sept|oct|nov|dec)[a-z.]*\s+\d{4}")


def lire_page(portail: Portail, conf: dict, maintenant: datetime) -> list[Avis]:
    url = conf["url"]
    r = portail._req("GET", url)
    soupe = BeautifulSoup(decoder_html(r.content), "lxml")
    for x in soupe(["script", "style", "nav", "header", "footer"]):
        x.decompose()
    lignes = soupe.select("tr") or []
    if len(lignes) < 2:
        lignes = soupe.select("article, li, .views-row, .card, .item")
    avis, vus = [], set()
    for ligne in lignes:
        if ligne.find("th") and not ligne.find("td"):
            continue
        texte = espaces(ligne.get_text(" ", strip=True))
        norm = normaliser(texte)
        if len(texte) < 25 or IGNORER.search(norm):
            continue
        dates = [d for d in (parser_date(m.group(0)) for m in DATE.finditer(norm)) if d]
        a_docs = any(DOC.search(a.get("href", "")) for a in ligne.select("a[href]"))
        if not dates and not a_docs:
            continue
        date_limite = max(dates) if dates else None      # sans date : lue plus tard dans l'avis PDF
        if date_limite and date_limite < maintenant:
            continue
        cellules = [espaces(c.get_text(" ", strip=True)) for c in ligne.find_all(["td", "h2", "h3", "h4", "a", "p"])]
        cellules = [c for c in cellules if not DATE.fullmatch(normaliser(c)) and normaliser(c) not in ("voir", "telecharger", "en cours", "details", "detail")]
        objet = max(cellules, key=len) if cellules else texte
        objet = re.sub(r"\s*\.\.\.$", "", objet)[:500]
        ref = ""
        m = re.search(r"\b((?:AO|AOO|AOR|BC|CONS?)\s*[N°n°º]*\s*[\w/-]*\d[\w/-]*)", texte)
        if m:
            ref = m.group(1)
        docs = []
        detail = ""
        for a in ligne.select("a[href]"):
            lien = urljoin(url, a["href"])
            if DOC.search(lien):
                docs.append({"nom": unquote(Path(urlparse(lien).path).name) or espaces(a.get_text()), "url": lien})
            elif not detail and urlparse(lien).netloc == urlparse(url).netloc and lien.rstrip("/") != url.rstrip("/") and not a["href"].startswith("#"):
                detail = lien
        cle_contenu = normaliser(objet)[:200] + "|" + ref
        if cle_contenu in vus:
            continue
        vus.add(cle_contenu)
        ident = empreinte(conf["nom"], cle_contenu)[:12]
        avis.append(Avis(
            cle=f"SITE-{nom_fichier_sur(conf['nom'], 20)}-{ident}", source="SITE", reference=ref,
            objet=objet, acheteur=conf.get("acheteur") or conf["nom"], procedure=conf.get("procedure", "Appel d'offres (site acheteur)"),
            categorie="", lieu=conf.get("lieu", ""), date_limite=date_limite,
            url=detail or url, ref_consultation=ident,
            detail={"plateforme": conf["nom"], "page_source": url, "texte_ligne": texte[:2000], "documents": docs,
                    "texte_page": texte[:2000]},
        ))
    log.info("  %s : %s appel(s) d'offres en cours lu(s)", conf["nom"], len(avis))
    return avis


def telecharger_documents(portail: Portail, avis: Avis, dossier: Path) -> tuple[str, list[Path], str]:
    docs = (avis.detail or {}).get("documents") or []
    if not docs:
        return "aucun", [], "Aucun document lié sur la page de l'acheteur : consulter la page source."
    dossier.mkdir(parents=True, exist_ok=True)
    fichiers = []
    for d in docs:
        try:
            r = portail._req("GET", d["url"])
        except RuntimeError as e:
            log.warning("    document non récupéré %s : %s", d["url"], e)
            continue
        if r.status_code != 200 or r.content.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
            continue
        nom = Path(d["nom"] or "document")
        f = dossier / (nom_fichier_sur(nom.stem, 100) + (nom.suffix.lower() or ".pdf"))
        f.write_bytes(r.content)
        fichiers.append(f)
    if not fichiers:
        return "echec", [], "Documents liés non récupérés."
    return "ok", fichiers, f"{len(fichiers)} document(s) téléchargé(s) depuis le site de l'acheteur."


MOTS_ECHEANCE = re.compile(r"(date limite|remise des (plis|offres)|ouverture des plis|depot des (plis|offres)|seance d'ouverture|au plus tard le)")


def date_depuis_documents(portail: Portail, avis: Avis) -> datetime | None:
    """Lit la date limite dans le premier document lié (avis PDF) quand la page ne l'affiche pas."""
    import pymupdf
    for d in ((avis.detail or {}).get("documents") or [])[:2]:
        if not d["url"].lower().split("?")[0].endswith(".pdf"):
            continue
        try:
            r = portail._req("GET", d["url"])
            with pymupdf.open(stream=r.content, filetype="pdf") as doc:
                texte = " ".join(doc[i].get_text() for i in range(min(3, len(doc))))
        except Exception as e:
            log.debug("    avis illisible %s : %s", d["url"], e)
            continue
        n = normaliser(texte)
        for m in MOTS_ECHEANCE.finditer(n):
            fenetre = n[m.start(): m.start() + 250]
            for md in DATE.finditer(fenetre):
                dt = parser_date(md.group(0))
                if dt:
                    avis.detail["date_source"] = f"{d['nom']} : « {fenetre[:160]} »"
                    return dt
    return None
