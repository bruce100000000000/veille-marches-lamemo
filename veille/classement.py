"""Pertinence commerciale, compatibilité des conditions, charge de préparation et classement final.

Les trois dimensions restent séparées. Une condition éliminatoire non satisfaite écarte le marché
quel que soit son score de pertinence.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from . import capacites as cap
from .util import CONFIG, charger_yaml, normaliser, format_montant, format_date

PRIORITAIRE = "Prioritaire"
PARTENAIRE = "Accessible avec partenaire"
CLARIFIER = "À clarifier"
ECARTER = "À écarter"
ORDRE_CATEGORIES = [PRIORITAIRE, PARTENAIRE, CLARIFIER, ECARTER]


# ------------------------------------------------------------------ mots-clés

class MotsCles:
    def __init__(self):
        self.conf = charger_yaml(CONFIG / "mots_cles.yaml")
        self.domaines = {}
        for cle, d in (self.conf.get("domaines") or {}).items():
            self.domaines[cle] = {
                "libelle": d.get("libelle", cle), "poids": float(d.get("poids", 1)),
                "motifs": [(m, self._motif(m)) for m in d.get("mots_cles") or []],
            }
        self.missions = [self._motif(m) for m in self.conf.get("missions_pertinentes") or []]
        self.non_prio = [self._motif(m) for m in self.conf.get("non_prioritaires") or []]
        self.exclusions = [(m, self._motif(m)) for m in self.conf.get("exclusions") or []]
        self.agrements = {k.upper(): v for k, v in (self.conf.get("agrements_coeur_de_metier") or {}).items()}
        self.ignorees = [normaliser(x) for x in self.conf.get("expressions_ignorees") or []]

    def nettoyer(self, texte: str) -> str:
        n = normaliser(texte)
        for x in self.ignorees:
            n = n.replace(x, " ")
        return n

    @staticmethod
    def _motif(mot: str) -> re.Pattern:
        n = normaliser(mot)
        if len(n) <= 5 and " " not in n:
            return re.compile(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])")
        return re.compile(r"(?<![a-z0-9])" + re.escape(n))

    def correspondances(self, texte: str) -> dict[str, list[str]]:
        n = self.nettoyer(texte)
        res = {}
        for cle, d in self.domaines.items():
            trouves = [m for m, r in d["motifs"] if r.search(n)]
            if trouves:
                res[cle] = trouves
        return res

    def libelle(self, cle: str) -> str:
        return self.domaines.get(cle, {}).get("libelle", cle)


def pertinence(avis: dict, mc: MotsCles, texte_dossier: str = "") -> dict:
    detail = avis.get("detail") or {}
    objet = avis.get("objet") or ""
    n_objet = mc.nettoyer(objet)
    for mot, r in mc.exclusions:
        if r.search(n_objet):
            return {"score": 0, "domaines": [], "raisons": [f"exclusion : « {mot} »"], "exclu": mot,
                    "non_prioritaire": False, "mission": False}
    contexte = " ".join(str(detail.get(k, "")) for k in ("domaines_activite", "nature_prestation"))
    scores, raisons = {}, []
    m_objet = mc.correspondances(objet)
    for cle, mots in m_objet.items():
        p = mc.domaines[cle]["poids"]
        scores[cle] = scores.get(cle, 0) + min(40, p * (20 + 8 * (len(mots) - 1)))
        raisons.append(f"objet → {mc.libelle(cle)} ({', '.join(mots[:4])})")
    for cle, mots in mc.correspondances(contexte).items():
        scores[cle] = scores.get(cle, 0) + min(10, mc.domaines[cle]["poids"] * 5 * len(mots))
    if texte_dossier:
        for cle, mots in mc.correspondances(texte_dossier[:60000]).items():
            scores[cle] = scores.get(cle, 0) + min(10, mc.domaines[cle]["poids"] * 2 * len(mots))
    from .extraction import codes_agrements
    bonus_agr = 0
    for code in codes_agrements(detail.get("agrements", "")):
        if code in mc.agrements:
            bonus_agr += mc.agrements[code]
            raisons.append(f"agrément {code} exigé (cœur de métier)")
    total = sum(scores.values()) + bonus_agr
    forts = [c for c, s in scores.items() if s >= 15]
    if len(forts) >= 2:
        total += 10
    generiques = {"ingenierie_amo", "formation"}
    if scores and set(k for k, s in scores.items() if s >= 10) <= generiques and not bonus_agr:
        total *= 0.6
        raisons.append("seuls des termes génériques (AMO / formation) : score réduit")
    mission = any(r.search(n_objet) for r in mc.missions)
    categorie = normaliser(avis.get("categorie") or "")
    non_prio = categorie in ("travaux", "fournitures") or any(r.search(n_objet) for r in mc.non_prio)
    if non_prio and not mission:
        total *= 0.35
        raisons.append("travaux / fournitures / exploitation sans mission d'étude ou d'assistance identifiée : score réduit")
    elif non_prio and mission:
        raisons.append("marché de travaux/fournitures/exploitation comportant une mission pertinente")
    if categorie == "services" and total > 0:
        total += 5
    domaines = sorted(scores, key=lambda c: -scores[c])
    return {"score": round(min(100, total)), "domaines": domaines, "scores_domaines": scores, "raisons": raisons,
            "exclu": None, "non_prioritaire": non_prio and not mission, "mission": mission}


# ------------------------------------------------------------------ charge de préparation

def charge(avis: dict, analyse: dict, besoin_partenaire: bool, params: dict) -> dict:
    pts, raisons = 0, []
    proc = normaliser(avis.get("procedure") or "")
    if avis.get("source") == "BDC":
        raisons.append("bon de commande (dossier léger)")
    elif "concours" in proc or "architectural" in proc:
        pts += 3; raisons.append("concours / consultation architecturale")
    elif "preselection" in proc or "restreint" in proc:
        pts += 2; raisons.append("procédure en deux temps (présélection)")
    elif "appel d'offres" in proc:
        pts += 2; raisons.append("appel d'offres")
    exig = analyse.get("exigences") or []
    experts = [e for e in exig if e["type"] == "expert"]
    if experts:
        p = min(3, (len(experts) + 1) // 2); pts += p; raisons.append(f"{len(experts)} profil(s) d'experts à justifier")
    crit = analyse.get("rubriques", {}).get("Critères de notation", [])
    if any(c["citations"] for c in crit):
        pts += 2; raisons.append("offre technique notée")
    if any(e["type"] == "references" and e.get("minimum") for e in exig):
        pts += 1; raisons.append("références minimales exigées")
    if any(e["type"] == "visite" and e.get("obligatoire") for e in exig):
        pts += 1; raisons.append("visite des lieux obligatoire")
    if besoin_partenaire:
        pts += 2; raisons.append("montage avec partenaire")
    if avis.get("caution"):
        pts += 1; raisons.append(f"caution provisoire {format_montant(avis['caution'])}")
    if not analyse.get("dossier_analyse"):
        pts += 1; raisons.append("dossier à récupérer")
    if (avis.get("estimation") or 0) > 5_000_000:
        pts += 1; raisons.append("montant élevé (> 5 M DH)")
    jours = avis.get("_jours_restants")
    conf = params.get("charge", {})
    seuil = conf.get("seuil_charge_elevee", 7)
    niveau = "Faible" if pts <= 3 else ("Moyenne" if pts < seuil else "Élevée")
    delai = ""
    if jours is not None:
        besoin = {"Faible": 5, "Moyenne": 12, "Élevée": conf.get("jours_confortables", 21)}[niveau]
        if jours < besoin:
            delai = f"délai serré : {jours} j restants pour une charge {niveau.lower()}"
            raisons.append(delai)
    return {"points": pts, "niveau": niveau, "raisons": raisons, "delai_serre": bool(delai)}


# ------------------------------------------------------------------ montage

def _conclusion(points: list[dict], nom: str) -> str:
    for p in points:
        if p["point"] == nom:
            return p["conclusion"]
    return cap.A_VERIFIER


def montage(partenaires: list[str], analyse: dict) -> tuple[str, list[str]]:
    if not partenaires:
        return "LAMEMO seul", []
    g = _conclusion(analyse["groupement"], "Autorisation")
    st = _conclusion(analyse["sous_traitance"], "Autorisation")
    st_capa = _conclusion(analyse["sous_traitance"], "Prise en compte des capacités du sous-traitant")
    noms = ", ".join(partenaires)
    alertes = []
    if g.startswith("Autorisé"):
        formes = _conclusion(analyse["groupement"], "Forme")
        texte = f"Groupement LAMEMO + {noms} ({formes.lower()}) — conditions du mandataire et prise en compte des capacités à vérifier"
    elif g.startswith("Non autorisé"):
        if st.startswith("Exclue"):
            texte = f"Aucun montage possible avec {noms} : groupement et sous-traitance exclus"
            alertes.append("groupement et sous-traitance exclus par le dossier")
        else:
            texte = f"Sous-traitance à {noms} (groupement exclu) — prise en compte de ses capacités : {st_capa}"
            if st_capa.startswith("Non prises"):
                alertes.append("les capacités du sous-traitant ne comptent pas pour la candidature")
    else:
        texte = f"Groupement ou sous-traitance avec {noms} — règles non établies dans les documents analysés : à vérifier dans le RC"
    return texte, alertes


# ------------------------------------------------------------------ classement

def classer(avis: dict, analyse: dict, pert: dict, entites: list[dict], params: dict, maintenant: datetime) -> dict:
    f = params.get("filtres", {})
    echeance = datetime.fromisoformat(avis["date_limite"]).date() if avis.get("date_limite") else None
    jours = (datetime.fromisoformat(avis["date_limite"]) - maintenant).days if avis.get("date_limite") else None
    avis["_jours_restants"] = jours
    candidat = entites[0] if entites else {"entite": "LAMEMO"}
    nom_c = candidat["entite"]
    partenaires = entites[1:]

    exigences = list(analyse.get("exigences") or [])
    ref_pme = (avis.get("detail") or {}).get("referentiels", {})
    for titre, valeur in ref_pme.items():
        if "TPE" in titre and normaliser(valeur).startswith("oui"):
            exigences.append({"type": "pme", "libelle": "Marché réservé aux TPE/PME/coopératives/auto-entrepreneurs",
                              "qui": "Concurrent", "eliminatoire": True})
    domaines_marche = [d for d in pert["domaines"] if pert["scores_domaines"].get(d, 0) >= 10]
    croisement = cap.croiser(exigences, entites, echeance, domaines_marche)

    bloquants, besoin, justificatifs, verifier = [], {}, [], []
    for ex in croisement:
        if not ex.get("eliminatoire") and ex["type"] not in ("expert",):
            continue
        s_c, expl_c = ex["resultats"][nom_c]
        if s_c in (cap.DOCUMENTE, cap.INFO, cap.ACTION):
            continue
        meilleurs = sorted(((cap.ORDRE.get(s, 9), e["entite"], s) for e in partenaires
                            for s, _ in [ex["resultats"][e["entite"]]] if s in (cap.DOCUMENTE, cap.DECLARE)))
        libelle = ex.get("libelle") or ex["type"]
        if s_c in (cap.MANQUANT, cap.EXPIRE):
            if meilleurs:
                for _, nom, s in meilleurs:
                    besoin.setdefault(nom, []).append(f"{libelle} ({s} chez {nom})")
            elif ex.get("eliminatoire"):
                bloquants.append(f"{libelle} : {s_c} pour {nom_c} ({expl_c}), aucun partenaire ne la couvre")
            else:
                verifier.append(f"{libelle} : profil non couvert ({expl_c})")
        elif s_c == cap.DECLARE:
            justificatifs.append(f"{libelle} : justificatif à réunir ({expl_c})")
        else:
            verifier.append(f"{libelle} : {expl_c}")

    # Compétences : domaines du marché non couverts par le candidat
    couverts = cap.domaines_couverts(entites, domaines_marche)
    manquants = [d for d in domaines_marche[:2] if d not in couverts.get(nom_c, [])]
    competences_manquantes = []
    for d in manquants:
        qui_couvre = [n for n, ds in couverts.items() if n != nom_c and d in ds]
        if qui_couvre:
            for n in qui_couvre:
                besoin.setdefault(n, []).append(f"compétence {pertinence_lib(d)}")
        competences_manquantes.append(pertinence_lib(d) + (f" (couverte par {', '.join(qui_couvre)})" if qui_couvre else " (non couverte)"))

    # Visite : date passée ?
    for ex in exigences:
        if ex["type"] == "visite" and ex.get("obligatoire"):
            from .util import parser_date
            dv = parser_date(ex.get("texte", ""))
            if dv and dv < maintenant:
                bloquants.append(f"visite obligatoire déjà passée ({format_date(dv)})")

    texte_montage, alertes_montage = montage(sorted(besoin), analyse)
    bloquants += alertes_montage
    ch = charge(avis, analyse, bool(besoin), params)

    motifs = []
    if pert.get("exclu"):
        cat, motifs = ECARTER, [f"exclusion par mot-clé « {pert['exclu']} »"]
    elif pert["score"] < f.get("pertinence_minimale", 30):
        cat, motifs = ECARTER, [f"pertinence insuffisante ({pert['score']}/100)"]
    elif jours is not None and jours < f.get("jours_minimum_avant_echeance", 3):
        cat, motifs = ECARTER, [f"échéance trop proche ({jours} j)"]
    elif bloquants:
        cat, motifs = ECARTER, ["incompatibilité identifiée : " + b for b in bloquants]
    elif ch["niveau"] == "Élevée" and ch["delai_serre"] and pert["score"] < f.get("pertinence_forte", 60):
        cat, motifs = ECARTER, ["préparation disproportionnée : " + "; ".join(ch["raisons"][-3:])]
    elif not analyse.get("dossier_analyse"):
        illisibles = [d["nom"] for d in analyse.get("documents", []) if not str(d.get("statut", "")).startswith("ok")]
        cat, motifs = CLARIFIER, (["documents présents mais illisibles automatiquement (PDF scanné ou format non lu) : lecture manuelle — "
                                   + ", ".join(illisibles[:3])] if illisibles else ["dossier (DCE) non analysé : conditions de candidature inconnues"])
    elif not any(d.get("type") in ("RC", "Rectificatif") for d in analyse.get("documents", [])) and avis.get("source") != "BDC":
        cat, motifs = CLARIFIER, ["règlement de consultation non identifié parmi les documents"]
    elif besoin:
        cat = PARTENAIRE
        motifs = [f"{n} : " + "; ".join(v) for n, v in besoin.items()]
        if verifier:
            motifs.append("autres points à vérifier : " + "; ".join(verifier[:3]))
    elif verifier or justificatifs or manquants:
        cat = CLARIFIER
        motifs = verifier + justificatifs + [f"compétence non couverte : {c}" for c in competences_manquantes]
    else:
        cat = PRIORITAIRE
        motifs = ["conditions identifiées satisfaites sur pièces par " + nom_c]

    compat = ("Incompatible" if bloquants else "Avec partenaire — montage à vérifier" if besoin
              else "À vérifier" if (verifier or not analyse.get("dossier_analyse")) else "Justificatifs à réunir" if justificatifs
              else "Satisfaite sur pièces")
    return {
        "categorie": cat, "motifs": motifs, "compatibilite": compat, "bloquants": bloquants,
        "a_verifier": verifier, "justificatifs": justificatifs, "partenaires": besoin,
        "competences_manquantes": competences_manquantes, "montage": texte_montage,
        "charge": ch, "jours_restants": jours, "croisement": croisement,
    }


def pertinence_lib(cle: str) -> str:
    return _MC_LIB.get(cle, cle)


_MC_LIB: dict[str, str] = {}


def initialiser_libelles(mc: MotsCles):
    _MC_LIB.update({k: v["libelle"] for k, v in mc.domaines.items()})


# ------------------------------------------------------------------ actions et checklist

def actions(avis: dict, analyse: dict, res: dict, dossier_local: str) -> list[str]:
    a = []
    if res["categorie"] == ECARTER:
        return ["Aucune — sauf si vous jugez l'exclusion erronée (motif ci-dessus)."]
    if not analyse.get("dossier_analyse"):
        if avis.get("source") == "AO":
            a.append(f"Télécharger le DCE sur le portail ({avis['url']}) et le déposer dans « {dossier_local} », puis relancer l'analyse")
        else:
            a.append(f"Consulter le bon de commande sur le portail ({avis['url']})")
    for p in analyse["groupement"] + analyse["sous_traitance"]:
        if p["conclusion"].startswith(cap.A_VERIFIER.capitalize()) and res["partenaires"] and p["point"] in ("Autorisation", "Prise en compte des références, agréments et capacités", "Prise en compte des capacités du sous-traitant"):
            a.append(f"Vérifier dans le RC : {p['point'].lower()} ({'groupement' if p in analyse['groupement'] else 'sous-traitance'})")
    for v in res["a_verifier"][:5]:
        a.append("Vérifier : " + v)
    for j in res["justificatifs"][:5]:
        a.append("Réunir : " + j)
    for nom, raisons in res["partenaires"].items():
        a.append(f"Décider de solliciter {nom} ({'; '.join(raisons)[:150]}) — prise de contact par vous")
    for ex in analyse.get("exigences", []):
        if ex["type"] == "visite":
            a.append("Planifier la visite des lieux : " + ex.get("texte", "")[:150])
    if avis.get("caution"):
        a.append(f"Demander la caution provisoire de {format_montant(avis['caution'])} à la banque")
    if any("contradictoires" in p["conclusion"] for p in analyse["groupement"] + analyse["sous_traitance"]):
        a.append("Envisager une question écrite à l'acheteur via le portail (passages contradictoires)")
    a.append(f"Échéance : {format_date(avis.get('date_limite'))} ({res['jours_restants']} j)")
    return list(dict.fromkeys(a))


def checklist(avis: dict, analyse: dict, res: dict, entites: list[dict]) -> list[dict]:
    """Pièces à préparer. « source » distingue la liste type (à confirmer) des pièces relevées dans le dossier."""
    candidat = entites[0] if entites else {}
    pieces_c = candidat.get("pieces_administratives") or {}
    echeance = datetime.fromisoformat(avis["date_limite"]).date() if avis.get("date_limite") else None

    def statut_piece(cle):
        p = pieces_c.get(cle)
        return cap._statut_piece(p, echeance) if isinstance(p, dict) else cap.MANQUANT

    lst = []

    def ajouter(piece, source, statut="", citation=None):
        lst.append({"piece": piece, "source": source, "statut": statut, "citation": citation})

    type_ = "Liste type (à confirmer avec le RC)"
    ajouter("Déclaration sur l'honneur", type_)
    if avis.get("caution"):
        ajouter(f"Caution provisoire de {format_montant(avis['caution'])} (récépissé ou caution bancaire)", "Portail")
    ajouter("Attestation de situation fiscale", type_, statut_piece("attestation_fiscale"))
    ajouter("Attestation d'affiliation et de situation CNSS", type_, statut_piece("attestation_cnss"))
    ajouter("Certificat d'immatriculation au registre de commerce", type_, statut_piece("registre_commerce"))
    ajouter("Pièces justifiant les pouvoirs du signataire", type_)
    modalites = normaliser((avis.get("detail") or {}).get("modalites_reponse", ""))
    if "signature electronique" in modalites and "obligatoire" in modalites:
        ajouter("Certificat de signature électronique valide (réponse électronique obligatoire)", "Portail", statut_piece("certificat_signature_electronique"))
    if res["partenaires"]:
        ajouter("Convention / engagement de groupement et répartition des prestations, ou déclaration de sous-traitance", "Montage envisagé")
    for ex in res["croisement"]:
        if ex["type"] == "agrement" and ex.get("codes"):
            s, _ = ex["resultats"].get(candidat.get("entite"), ("", ""))
            ajouter("Copie de l'agrément " + ", ".join(ex["codes"]), "Exigence dossier/portail", s)
        elif ex["type"] == "references":
            s, _ = ex["resultats"].get(candidat.get("entite"), ("", ""))
            ajouter("Attestations de références similaires" + (f" (au moins {ex['minimum']})" if ex.get("minimum") else ""), "Exigence dossier", s)
        elif ex["type"] == "expert":
            s, e = ex["resultats"].get(candidat.get("entite"), ("", ""))
            ajouter(f"CV et diplôme : {ex['libelle']}", "Exigence dossier", s)
        elif ex["type"] == "ca":
            s, _ = ex["resultats"].get(candidat.get("entite"), ("", ""))
            ajouter("Justificatif du chiffre d'affaires (bilans / attestation)", "Exigence dossier", s)
        elif ex["type"] == "visite":
            ajouter("Attestation de visite des lieux", "Exigence dossier/portail")
    for p in analyse["rubriques"].get("Attestations particulières", []):
        if p["citations"]:
            c = p["citations"][0]
            ajouter("Attestation / certificat particulier : voir extrait", "Dossier", "", c)
    ajouter("Offre technique (note méthodologique, planning, équipe)", type_)
    ajouter("Offre financière (acte d'engagement, bordereau des prix / détail estimatif)", type_)
    vus, uniques = set(), []
    for x in lst:
        if x["piece"] not in vus:
            vus.add(x["piece"]); uniques.append(x)
    return uniques
