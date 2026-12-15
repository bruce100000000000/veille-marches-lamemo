"""Fiches capacités (LAMEMO et partenaires) et croisement avec les exigences d'un marché."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from .util import CONFIG, charger_yaml, log, normaliser

DOCUMENTE = "documenté"
DECLARE = "déclaré non justifié"
EXPIRE = "expiré à l'échéance"
MANQUANT = "manquant"
A_VERIFIER = "à vérifier"
ACTION = "action à prévoir"
INFO = "information"

ORDRE = {DOCUMENTE: 0, DECLARE: 1, A_VERIFIER: 2, EXPIRE: 3, MANQUANT: 4}


def charger_entites() -> list[dict]:
    entites = []
    for f in sorted((CONFIG / "capacites").glob("*.yaml")):
        try:
            e = charger_yaml(f)
        except Exception as ex:
            log.error("Fiche capacités illisible %s : %s", f.name, ex)
            continue
        if not e.get("actif", True):
            continue
        e["_fichier"] = f.name
        entites.append(e)
    entites.sort(key=lambda e: 0 if e.get("type") == "candidat" else 1)
    if not entites or entites[0].get("type") != "candidat":
        log.warning("Aucune fiche « candidat » active trouvée dans config/capacites/")
    return entites


def _date(v) -> date | None:
    if not v:
        return None
    if isinstance(v, (date, datetime)):
        return v if isinstance(v, date) else v.date()
    try:
        return datetime.fromisoformat(str(v)).date()
    except ValueError:
        return None


def _statut_piece(piece: dict, echeance: date | None) -> str:
    s = (piece.get("statut") or "manquant").lower()
    if s.startswith("document"):
        fin = _date(piece.get("valide_jusqu_au"))
        if fin and echeance and fin < echeance:
            return EXPIRE
        return DOCUMENTE
    if s.startswith("declar"):
        return DECLARE
    return MANQUANT


def evaluer(exigence: dict, entite: dict, echeance: date | None, domaines_marche: list[str]) -> tuple[str, str]:
    """Renvoie (statut, explication) de l'entité face à une exigence."""
    t = exigence["type"]
    if t == "agrement":
        codes = exigence.get("codes") or []
        if not codes:
            return A_VERIFIER, "agrément mentionné sans code identifié : comparer manuellement"
        detenus = {normaliser(a.get("code", "")).upper(): a for a in entite.get("agrements") or []}
        statuts = {c: (_statut_piece(detenus[c], echeance) if c in detenus else MANQUANT) for c in codes}
        if not entite.get("fiche_complete") and not any(s in (DOCUMENTE, DECLARE, EXPIRE) for s in statuts.values()):
            # Fiche non validée : une absence n'est pas une preuve de non-détention.
            return A_VERIFIER, ", ".join(f"{c} : non renseigné" for c in codes) + " — fiche capacités à compléter (fiche_complete: false)"
        ok = [c for c, s in statuts.items() if s == DOCUMENTE]
        dec = [c for c, s in statuts.items() if s == DECLARE]
        exp = [c for c, s in statuts.items() if s == EXPIRE]
        detail = ", ".join(f"{c} : {s}" for c, s in statuts.items())
        regle = exigence.get("regle")
        if regle == "tous":
            if len(ok) == len(codes):
                return DOCUMENTE, detail
            if len(ok) + len(dec) == len(codes):
                return DECLARE, detail
            return (EXPIRE if exp else MANQUANT), detail
        if regle == "au moins un":
            if ok:
                return DOCUMENTE, detail
            if dec:
                return DECLARE, detail
            return (EXPIRE if exp else MANQUANT), detail
        # règle non précisée
        if len(ok) == len(codes):
            return DOCUMENTE, detail
        if ok or dec:
            return A_VERIFIER, detail + " — nombre d'agréments requis à vérifier dans le RC"
        return (EXPIRE if exp else MANQUANT), detail
    if t == "qualification":
        if entite.get("qualifications"):
            return A_VERIFIER, "comparer les qualifications détenues au libellé exigé"
        return MANQUANT, "aucune qualification renseignée dans la fiche"
    if t == "references":
        mini = exigence.get("minimum")
        refs = entite.get("references") or []
        utiles = [r for r in refs if not domaines_marche or set(r.get("domaines") or []) & set(domaines_marche)]
        doc = [r for r in utiles if (r.get("statut") or "").startswith("document")]
        if not mini:
            if doc:
                return A_VERIFIER, f"{len(doc)} référence(s) documentée(s) dans les domaines du marché ; seuil à lire dans le dossier"
            return (A_VERIFIER if utiles else MANQUANT), f"{len(utiles)} référence(s) dans les domaines du marché (seuil non identifié)"
        if len(doc) >= mini:
            return DOCUMENTE, f"{len(doc)} référence(s) documentée(s) ≥ {mini} (similarité à confirmer)"
        if len(utiles) >= mini:
            return DECLARE, f"{len(utiles)} référence(s) dont {len(doc)} documentée(s) ; {mini} requise(s)"
        return MANQUANT, f"{len(utiles)} référence(s) dans les domaines du marché ; {mini} requise(s)"
    if t == "ca":
        mini = exigence.get("minimum")
        f = entite.get("finances") or {}
        ca = f.get("chiffre_affaires_moyen_dh")
        if not mini:
            return A_VERIFIER, "seuil non identifié"
        if ca is None:
            return MANQUANT, "chiffre d'affaires non renseigné dans la fiche"
        if ca >= mini:
            return (DOCUMENTE if (f.get("statut") or "").startswith("document") else DECLARE), f"CA {ca:,.0f} ≥ {mini:,.0f} DH".replace(",", " ")
        return MANQUANT, f"CA {ca:,.0f} < {mini:,.0f} DH".replace(",", " ")
    if t == "expert":
        profil = normaliser(exigence.get("profil") or "")
        texte = exigence.get("texte") or profil
        experts = entite.get("experts") or []
        candidats = []
        for x in experts:
            mots = [normaliser(m) for m in (x.get("mots_cles") or [])] + [normaliser(x.get("profil") or "")]
            if any(m and (m in texte or (profil and profil in m)) for m in mots):
                candidats.append(x)
        if not candidats:
            return (MANQUANT if experts else A_VERIFIER), ("aucun expert correspondant dans la fiche" if experts else "fiche experts vide")
        annees = exigence.get("annees")
        for x in candidats:
            if (x.get("disponibilite") or "").startswith("indispo"):
                continue
            if annees and (x.get("experience_ans") or 0) < annees:
                continue
            nom = x.get("nom") or x.get("profil")
            return ((DOCUMENTE if (x.get("statut") or "").startswith("document") else DECLARE),
                    f"{nom} ({x.get('experience_ans', '?')} ans, {x.get('disponibilite', 'disponibilité ?')})")
        return MANQUANT, "profil présent mais expérience ou disponibilité insuffisante"
    if t == "pme":
        v = entite.get("est_pme")
        if v is None:
            return A_VERIFIER, "statut TPE/PME non renseigné"
        return (DOCUMENTE, "éligible") if v else (MANQUANT, "marché réservé TPE/PME")
    if t == "visite":
        return ACTION, exigence.get("texte", "")[:150]
    return INFO, exigence.get("libelle", "")


def croiser(exigences: list[dict], entites: list[dict], echeance: date | None, domaines_marche: list[str]) -> list[dict]:
    lignes = []
    for ex in exigences:
        res = {}
        for e in entites:
            statut, expl = evaluer(ex, e, echeance, domaines_marche)
            if statut == MANQUANT and not e.get("fiche_complete"):
                statut, expl = A_VERIFIER, expl + " (fiche capacités incomplète)"
            res[e["entite"]] = (statut, expl)
        lignes.append({**ex, "resultats": res})
    return lignes


def domaines_couverts(entites: list[dict], domaines_marche: list[str]) -> dict:
    return {e["entite"]: sorted(set(e.get("domaines") or []) & set(domaines_marche)) for e in entites}
