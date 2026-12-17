"""Fonctions utilitaires : normalisation de texte, dates, montants, configuration."""
from __future__ import annotations

import codecs
import hashlib
import json
import logging
import re
import unicodedata
from datetime import datetime, date
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
CONFIG = RACINE / "config"
DONNEES = RACINE / "donnees"
SORTIES = RACINE / "sorties"

log = logging.getLogger("veille")


# ---------------------------------------------------------------- texte

def _repli_cp1252(err: UnicodeDecodeError):
    """Le portail mélange UTF-8 et Windows-1252 dans une même page."""
    morceau = err.object[err.start:err.end]
    return morceau.decode("cp1252", errors="replace"), err.end


codecs.register_error("repli_cp1252", _repli_cp1252)


def decoder_html(octets: bytes) -> str:
    return octets.decode("utf-8", errors="repli_cp1252")


def normaliser(texte: str) -> str:
    """Minuscules, sans accents, apostrophes et espaces unifiés (pour la recherche)."""
    if not texte:
        return ""
    t = unicodedata.normalize("NFKD", texte)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("’", "'").replace("‘", "'").replace("`", "'").replace("´", "'")
    t = t.replace("œ", "oe").replace("æ", "ae").replace("–", "-").replace("—", "-")
    t = t.lower()
    return re.sub(r"\s+", " ", t).strip()


def espaces(texte: str) -> str:
    return re.sub(r"\s+", " ", texte or "").strip()


def empreinte(*valeurs) -> str:
    h = hashlib.sha1()
    for v in valeurs:
        h.update(json.dumps(v, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8"))
        h.update(b"|")
    return h.hexdigest()[:16]


def sha256_fichier(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def nom_fichier_sur(texte: str, longueur: int = 80) -> str:
    t = normaliser(texte)
    t = re.sub(r"[^a-z0-9._-]+", "_", t).strip("_")
    return t[:longueur] or "sans_nom"


# ---------------------------------------------------------------- dates / montants

_MOIS = {
    "jan": 1, "janv": 1, "janvier": 1, "fev": 2, "fevr": 2, "fevrier": 2, "mar": 3, "mars": 3,
    "avr": 4, "avril": 4, "mai": 5, "jun": 6, "juin": 6, "jul": 7, "juil": 7, "juillet": 7,
    "aou": 8, "aout": 8, "sep": 9, "sept": 9, "septembre": 9, "oct": 10, "octobre": 10,
    "nov": 11, "novembre": 11, "dec": 12, "decembre": 12,
}


def parser_date(texte: str) -> datetime | None:
    """Accepte « Lun 22 Mar 2027 10:00 », « 22 déc. 2026 à 12:00 », « 10/12/2027 15:00 »."""
    if not texte:
        return None
    t = normaliser(texte)
    t = re.sub(r"(\d)\s*/\s*(\d)", r"\1/\2", t)          # « 04/01 /2027 »
    t = re.sub(r"(\d)\s*([:h])\s*(\d)", r"\1\2\3", t)    # « 10 :00 »
    m = re.search(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?:\D{1,8}(\d{1,2})[:h](\d{2}))?", t)
    if m:
        j, mo, a, h, mi = m.groups()
        return datetime(int(a), int(mo), int(j), int(h or 0), int(mi or 0))
    m = re.search(r"(\d{1,2})\s+([a-z]+)\.?\s+(\d{4})(?:\D+(\d{1,2})[:h](\d{2}))?", t)
    if m:
        j, mois, a, h, mi = m.groups()
        mo = _MOIS.get(mois) or _MOIS.get(mois[:4]) or _MOIS.get(mois[:3])
        if mo:
            return datetime(int(a), mo, int(j), int(h or 0), int(mi or 0))
    return None


def parser_montant(texte: str) -> float | None:
    if not texte:
        return None
    m = re.search(r"\d[\d\s  .]*(?:,\d+)?", texte)
    if not m:
        return None
    brut = re.sub(r"[\s  ]", "", m.group(0))
    if "," in brut:
        brut = brut.replace(".", "").replace(",", ".")
    elif brut.count(".") > 1 or re.search(r"\.\d{3}$", brut):
        brut = brut.replace(".", "")
    try:
        return float(brut)
    except ValueError:
        return None


def format_montant(v: float | None) -> str:
    if v is None:
        return ""
    return f"{v:,.0f}".replace(",", " ") + " DH"


def format_date(d: datetime | date | str | None, heure: bool = True) -> str:
    if d is None or d == "":
        return ""
    if isinstance(d, str):
        try:
            d = datetime.fromisoformat(d)
        except ValueError:
            return d
    return d.strftime("%d/%m/%Y %H:%M" if heure and isinstance(d, datetime) else "%d/%m/%Y")


# ---------------------------------------------------------------- configuration

def charger_yaml(chemin: Path) -> dict:
    with open(chemin, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def charger_parametres() -> dict:
    return charger_yaml(CONFIG / "parametres.yaml")


def configurer_journal(fichier: Path | None = None, verbeux: bool = False):
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if fichier:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(fichier, encoding="utf-8"))
    logging.basicConfig(
        level=logging.DEBUG if verbeux else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
        force=True,
    )


# ---------------------------------------------------------------- identité de l'entreprise (locale, non publiée)

FICHIER_IDENTITE = CONFIG / "identite_entreprise.yaml"
CHAMPS_IDENTITE = [
    ("raison_sociale", "Raison sociale"),
    ("ice", "ICE (15 chiffres)"),
    ("identifiant_fiscal", "Identifiant fiscal (IF)"),
    ("registre_commerce", "Registre de commerce (RC)"),
    ("email", "E-mail de contact"),
]


def charger_identite() -> dict:
    return (charger_yaml(FICHIER_IDENTITE) or {}) if FICHIER_IDENTITE.exists() else {}


def identite_manquante(ident: dict | None = None) -> list[str]:
    ident = charger_identite() if ident is None else ident
    return [libelle for cle, libelle in CHAMPS_IDENTITE if not str(ident.get(cle) or "").strip()]


def _valide(cle: str, valeur: str) -> str | None:
    if cle == "ice" and not re.fullmatch(r"\d{15}", valeur):
        return "l'ICE doit comporter exactement 15 chiffres"
    if cle == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", valeur):
        return "adresse e-mail invalide"
    if cle in ("identifiant_fiscal", "registre_commerce") and not re.fullmatch(r"[\w/ -]{1,30}", valeur):
        return "valeur invalide"
    return None


def enregistrer_identite(ident: dict) -> None:
    with open(FICHIER_IDENTITE, "w", encoding="utf-8") as f:
        f.write("# Identité de l'entreprise — fichier local, jamais publié (exclu de git).\n"
                "# Modifier : application Veille LAMEMO → Réglages → Identité de l'entreprise.\n")
        yaml.safe_dump(ident, f, allow_unicode=True, sort_keys=False)


def saisir_identite() -> dict:
    """Demande à l'utilisateur l'identité de son entreprise et l'enregistre localement."""
    ident = charger_identite()
    print("\nIdentité de l'entreprise — enregistrée uniquement sur ce poste (config/identite_entreprise.yaml).")
    print("Entrée vide = conserver la valeur actuelle.\n")
    for cle, libelle in CHAMPS_IDENTITE:
        actuel = str(ident.get(cle) or "")
        while True:
            v = input(f"  {libelle}{' [' + actuel + ']' if actuel else ''} : ").strip() or actuel
            erreur = _valide(cle, v) if v else None
            if erreur:
                print(f"    → {erreur}, recommencez.")
                continue
            ident[cle] = v
            break
    enregistrer_identite(ident)
    manque = identite_manquante(ident)
    print("\nEnregistré." + (" Encore à compléter : " + ", ".join(manque) if manque else ""))
    return ident


# ---------------------------------------------------------------- compte du portail (local, non publié)

FICHIER_IDENTIFIANTS = CONFIG / "identifiants_portail.yaml"
FICHIER_ETAT_CONNEXION = DONNEES / "etat_connexion.json"


def charger_identifiants() -> tuple[str, str]:
    import os
    ident = (charger_yaml(FICHIER_IDENTIFIANTS) or {}) if FICHIER_IDENTIFIANTS.exists() else {}
    login = os.environ.get("VEILLE_PORTAIL_LOGIN") or str(ident.get("login") or "")
    mdp = os.environ.get("VEILLE_PORTAIL_MOT_DE_PASSE") or str(ident.get("mot_de_passe") or "")
    return login.strip(), mdp


def enregistrer_identifiants(login: str, mot_de_passe: str) -> None:
    with open(FICHIER_IDENTIFIANTS, "w", encoding="utf-8") as f:
        f.write("# Compte entreprise du portail marchespublics.gov.ma — fichier local, jamais publié (exclu de git).\n"
                "# Modifier : application Veille LAMEMO → Réglages → Compte du portail.\n")
        yaml.safe_dump({"login": login, "mot_de_passe": mot_de_passe}, f, allow_unicode=True, sort_keys=False)


def _empreinte_identifiants(login: str, mdp: str) -> str:
    return hashlib.sha256(f"{login}|{mdp}".encode("utf-8")).hexdigest()


def etat_connexion(login: str, mdp: str) -> dict:
    """Dernier résultat de connexion pour CES identifiants (vide s'ils n'ont jamais été essayés)."""
    try:
        etat = json.loads(FICHIER_ETAT_CONNEXION.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return etat if etat.get("empreinte") == _empreinte_identifiants(login, mdp) else {}


def enregistrer_etat_connexion(login: str, mdp: str, resultat: str) -> None:
    FICHIER_ETAT_CONNEXION.parent.mkdir(parents=True, exist_ok=True)
    FICHIER_ETAT_CONNEXION.write_text(json.dumps({"empreinte": _empreinte_identifiants(login, mdp), "resultat": resultat,
                                                  "date": datetime.now().strftime("%d/%m/%Y %H:%M")}), encoding="utf-8")
