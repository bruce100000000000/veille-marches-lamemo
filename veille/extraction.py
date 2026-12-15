"""Extraction des conditions de candidature à partir des documents du dossier et de la fiche portail.

Principe : chaque constat cite le document, la page et le passage. Sans passage explicite,
la conclusion est « À vérifier » — l'outil n'invente jamais de règle.
Les recherches se font sur le texte normalisé (minuscules, sans accents) ; l'extrait affiché est le texte d'origine.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .util import espaces, normaliser, parser_montant

A_VERIFIER = "À vérifier"
PRIORITE_DOC = {"RC": 0, "CPS": 1, "TDR": 2, "Rectificatif": 0, "Avis": 3, "Modèles": 4, "BPDE": 5, "Autre": 4}


@dataclass
class Segment:
    doc: str
    type_doc: str
    page: int
    unite: str      # « p. » (PDF) ou « section » (Word)
    texte: str
    norm: str

    def citation(self, longueur: int = 450) -> dict:
        t = self.texte if len(self.texte) <= longueur else self.texte[:longueur].rsplit(" ", 1)[0] + " […]"
        return {"doc": self.doc, "type": self.type_doc, "page": f"{self.unite} {self.page}", "extrait": t}


# ------------------------------------------------------------------ découpage

def segments(documents: list[dict]):
    for d in documents:
        unite = "section" if d.get("statut") == "ok_sections" else "p."
        for i, page in enumerate(d.get("pages") or [], start=1):
            txt = re.sub(r"-\n(?=[a-zà-ÿ])", "", page)
            txt = re.sub(r"[ \t ]+", " ", txt)
            paras, courant = [], []
            for ligne in txt.split("\n"):
                l = ligne.strip()
                if not l:
                    if courant:
                        paras.append(" ".join(courant)); courant = []
                    continue
                debut_liste = re.match(r"^([-•▪➢►*o]|\d{1,2}[.)-]|[a-h][.)])\s", l)
                if debut_liste and courant:
                    paras.append(" ".join(courant)); courant = []
                courant.append(l)
                if re.search(r"[.;:]$", l) and len(" ".join(courant)) > 250:
                    paras.append(" ".join(courant)); courant = []
            if courant:
                paras.append(" ".join(courant))
            for para in paras:
                for phrase in _phrases(para):
                    if len(phrase) >= 25:
                        yield Segment(d["nom"], d.get("type", "Autre"), i, unite, phrase, normaliser(phrase))


def _phrases(para: str):
    morceaux = re.split(r"(?<=[.;!?])\s+(?=[A-ZÀ-Ý«\"(•-])", para)
    tampon = ""
    for m in morceaux:
        tampon = (tampon + " " + m).strip() if tampon else m
        if len(tampon) >= 60:
            # découpe les blocs trop longs en fenêtres
            while len(tampon) > 900:
                coupe = tampon.rfind(" ", 0, 700)
                yield tampon[:coupe]
                tampon = tampon[coupe:].strip()
            yield tampon
            tampon = ""
    if tampon:
        yield tampon


# ------------------------------------------------------------------ « qui doit remplir »

def qui(norm: str) -> str:
    if re.search(r"chaque membre|chacun des membres|tous les membres|chacun des (cotraitants|co-traitants|groupes)", norm):
        return "Chaque membre du groupement"
    if re.search(r"au moins (un|l'un) des membres|l'un des membres|un des membres", norm):
        return "Au moins un membre"
    if re.search(r"\bmandataire\b", norm):
        return "Mandataire"
    if re.search(r"l'ensemble (des membres|du groupement)|groupement dans son ensemble|cumul|cumulativement|au niveau du groupement|par le groupement", norm):
        return "Groupement dans son ensemble"
    if re.search(r"sous[- ]?traitant", norm):
        return "Sous-traitant"
    if re.search(r"\b(concurrent|soumissionnaire|candidat|attributaire|titulaire|prestataire|bureau d'etudes)s?\b", norm):
        return "Concurrent (LAMEMO si candidat seul)"
    return A_VERIFIER


# ------------------------------------------------------------------ recherche

def chercher(segs: list[Segment], motif: str, exclure: str | None = None, maxi: int = 8) -> list[Segment]:
    r = re.compile(motif)
    ex = re.compile(exclure) if exclure else None
    trouves = [s for s in segs if r.search(s.norm) and not (ex and ex.search(s.norm))]
    vus, uniques = set(), []
    for s in sorted(trouves, key=lambda s: (PRIORITE_DOC.get(s.type_doc, 4), s.doc, s.page)):
        cle = s.norm[:160]
        if cle not in vus:
            vus.add(cle)
            uniques.append(s)
    return uniques[:maxi]


def constat(point: str, conclusion: str, segs: list[Segment] | None = None, qui_: str | None = None,
            source: str = "Dossier", eliminatoire: bool = False, note: str = "") -> dict:
    segs = segs or []
    return {
        "point": point,
        "conclusion": conclusion,
        "qui": qui_ if qui_ is not None else (qui(segs[0].norm) if segs else A_VERIFIER),
        "source": source if segs or source != "Dossier" else "—",
        "eliminatoire": eliminatoire,
        "note": note,
        "citations": [s.citation() for s in segs],
    }


GROUPEMENT = r"\bgroupements?\b"
FAUX_GROUPEMENT = r"groupements? (des |de )?(communes|collectivites|d'interet|regional|urbain|d'agglomeration|hospitalier|scolaire)"
ST = r"sous[- ]?trait"


# ------------------------------------------------------------------ groupement

def analyser_groupement(segs: list[Segment]) -> list[dict]:
    tous = chercher(segs, GROUPEMENT, FAUX_GROUPEMENT, maxi=60)
    res = []
    neg = [s for s in tous if re.search(
        r"(groupements? (ne (sont|seront|est|sera) pas|non) (admis|autorises?|acceptes?|permis))"
        r"|(groupements? (sont|est|seront) (interdits?|exclus?))"
        r"|((n'est|ne sont|ne sera|ne seront) pas (autorises?|admis|acceptes?) (a (soumissionner|concourir) )?en groupement)"
        r"|pas de groupement|aucun groupement", s.norm)]
    pos = [s for s in tous if re.search(
        r"((peuvent|peut|pourront|pourra|sont autorises a|est autorise a|ont la faculte de|a la faculte de)\s+(se\s+)?"
        r"(constituer|presenter|soumissionner|concourir|participer|grouper|regrouper|repondre)[^.]{0,90}groupement)"
        r"|(groupements? (conjoints?|solidaires?)( ou (conjoints?|solidaires?))? (sont|est|peuvent|pourront|seront) )"
        r"|((sous (la )?forme|dans le cadre) d'un groupement)|(en groupement (conjoint|solidaire))"
        r"|(groupements? (sont|est|seront) (autorises?|admis|acceptes?))", s.norm) and s not in neg]
    if neg and not pos:
        res.append(constat("Autorisation", "Non autorisé", neg[:3], qui_="—", eliminatoire=True))
    elif pos and not neg:
        res.append(constat("Autorisation", "Autorisé", pos[:3], qui_="—"))
    elif pos and neg:
        res.append(constat("Autorisation", A_VERIFIER + " — passages contradictoires", (neg + pos)[:4], qui_="—",
                           note="Le dossier contient des passages qui semblent autoriser et interdire le groupement."))
    else:
        res.append(constat("Autorisation", A_VERIFIER + (" — groupement mentionné sans règle explicite" if tous else " — non précisé dans les documents analysés"),
                           tous[:2], qui_="—"))

    formes = set()
    imposee = [s for s in tous if re.search(r"(?<!mandataire du )(?<!mandataire de ce )\b(le|tout|ce) groupement (doit|devra) (obligatoirement )?(etre|revetir la forme d'un groupement|prendre la forme d'un groupement) (conjoint|solidaire)", s.norm)
               or re.search(r"seuls? les groupements? (conjoints?|solidaires?) (sont|est|seront) (admis|autorises?|acceptes?)", s.norm)]
    for s in pos + imposee + tous:
        for f in re.findall(r"groupements? (conjoint|solidaire)", s.norm):
            formes.add(f)
        if re.search(r"conjoints? ou solidaires?|solidaires? ou conjoints?", s.norm):
            formes.update({"conjoint", "solidaire"})
    if imposee:
        m = re.search(r"(?:groupement (?:doit|devra) (?:obligatoirement )?\S+ |groupements? )(conjoint|solidaire)", imposee[0].norm)
        f = m.group(1) if m else "à lire"
        res.append(constat("Forme", f"Forme imposée : groupement {f}", imposee[:2], qui_="—"))
    elif formes:
        segs_forme = [s for s in tous if re.search(r"groupements? (conjoint|solidaire)", s.norm)][:3]
        res.append(constat("Forme", "Formes mentionnées : " + " ou ".join(sorted(formes)), segs_forme, qui_="—"))
    else:
        res.append(constat("Forme", A_VERIFIER, qui_="—"))

    mand = chercher(segs, r"\bmandataire\b", maxi=6)
    if mand:
        details = []
        n = " ".join(s.norm for s in mand)
        if re.search(r"mandataire.{0,60}solidaire|solidaire.{0,60}mandataire", n):
            details.append("solidarité du mandataire mentionnée")
        if re.search(r"mandataire.{0,120}(agrement|qualification|reference|chiffre d'affaires|capacite)", n):
            details.append("exigences propres au mandataire mentionnées")
        concl = "Règles trouvées" + (" (" + ", ".join(details) + ")" if details else "") + " — voir extraits"
        res.append(constat("Conditions du mandataire", concl, mand, qui_="Mandataire"))
    else:
        res.append(constat("Conditions du mandataire", A_VERIFIER, qui_="Mandataire"))

    membres = chercher(segs, r"chaque membre|chacun des membres|tous les membres|autres membres|membres du groupement", maxi=6)
    res.append(constat("Conditions des autres membres", "Règles trouvées — voir extraits" if membres else A_VERIFIER, membres,
                       qui_=qui(membres[0].norm) if membres else "Chaque membre du groupement"))

    capa = [s for s in chercher(segs, r"(groupement|membre|mandataire|cotraitant|co-traitant)", FAUX_GROUPEMENT, maxi=80)
            if re.search(r"agrement|qualification|reference|capacite|chiffre d'affaires|moyens (humains|materiels|techniques)|classification", s.norm)][:6]
    if capa:
        n = " ".join(s.norm for s in capa)
        lecture = []
        if re.search(r"cumul|cumulativement|l'ensemble des membres|groupement dans son ensemble|au niveau du groupement", n):
            lecture.append("capacités appréciées au niveau du groupement (cumul)")
        if re.search(r"(chaque|chacun des) membres?.{0,120}(prestations|parties?|lots?) (qui le concerne|dont il (a|aura) la charge|qu'il (execute|realise|assure))", n):
            lecture.append("chaque membre justifie pour sa part de prestations")
        if re.search(r"chaque membre.{0,80}(doit|devra|est tenu).{0,60}(agrement|qualification)", n):
            lecture.append("agrément/qualification exigé de chaque membre")
        concl = ("Règle trouvée : " + " ; ".join(lecture)) if lecture else "Passages trouvés — lecture à confirmer"
        res.append(constat("Prise en compte des références, agréments et capacités", concl, capa))
    else:
        res.append(constat("Prise en compte des références, agréments et capacités", A_VERIFIER, qui_=A_VERIFIER))

    docs = chercher(segs, r"convention (constitutive )?(de |du )?groupement|acte (constitutif )?(de |du )?groupement|copie (legalisee )?de la convention"
                          r"|repartition des (prestations|taches|missions)|note (indiquant|precisant).{0,60}(prestations|parties|taches)"
                          r"|engagement.{0,40}groupement", maxi=5)
    res.append(constat("Documents de constitution et répartition des prestations",
                       "Pièces demandées — voir extraits" if docs else A_VERIFIER, docs))
    return res


# ------------------------------------------------------------------ sous-traitance

def analyser_sous_traitance(segs: list[Segment]) -> list[dict]:
    tous = chercher(segs, ST, maxi=60)
    res = []
    limite_motif = r"(\d{1,3}(?:[.,]\d+)?)\s?%"
    neg, pos, lim = [], [], []
    for s in tous:
        est_limite = re.search(limite_motif, s.norm) and re.search(r"exceder|depasser|plus de|au[- ]dela|limite|superieur|ne peut|ne pourra|maximum", s.norm)
        if re.search(r"ne peut (en aucun cas )?porter sur|ne pourra (en aucun cas )?porter sur|lots? principa|prestations? principales?|corps d'etat principal", s.norm):
            lim.append(s)
        elif est_limite:
            lim.append(s)
        elif re.search(r"(sous[- ]?traitance (n'est pas (autorisee|admise|permise)|est (interdite|exclue|prohibee|non autorisee)|n'est pas acceptee))"
                       r"|((ne peut|ne pourra|ne doit|n'est pas autorise a) (pas )?(sous[- ]?traiter|recourir a la sous[- ]?traitance))"
                       r"|aucune sous[- ]?traitance|interdit de sous[- ]?traiter", s.norm):
            neg.append(s)
        elif re.search(r"((peut|pourra|peuvent|est autorise a|a la faculte de|ont la faculte de) (librement )?(sous[- ]?traiter|recourir a la sous[- ]?traitance))"
                       r"|(sous[- ]?traitance (est|sera) (autorisee|admise|permise))|(en cas de (recours a la )?sous[- ]?traitance)", s.norm):
            pos.append(s)
    if neg and not (pos or lim):
        res.append(constat("Autorisation", "Exclue", neg[:3], qui_="—", eliminatoire=False))
    elif (pos or lim) and not neg:
        res.append(constat("Autorisation", "Autorisée" + (" avec limites" if lim else ""), (pos + lim)[:3], qui_="—"))
    elif neg and (pos or lim):
        res.append(constat("Autorisation", A_VERIFIER + " — passages contradictoires", (neg + pos + lim)[:4], qui_="—"))
    else:
        res.append(constat("Autorisation", A_VERIFIER + (" — sous-traitance mentionnée sans règle explicite" if tous else " — non précisé dans les documents analysés"),
                           tous[:2], qui_="—"))

    if lim:
        pourcents = sorted({m for s in lim for m in re.findall(limite_motif, s.norm)})
        txt = []
        if pourcents:
            txt.append("plafond mentionné : " + ", ".join(p + " %" for p in pourcents))
        if any(re.search(r"lots? principa|prestations? principales?|porter sur (la totalite|l'ensemble)", s.norm) for s in lim):
            txt.append("exclusion des prestations principales / de la totalité mentionnée")
        res.append(constat("Limites et prestations exclues", "Limites trouvées : " + " ; ".join(txt) if txt else "Limites mentionnées — voir extraits", lim[:4], qui_="—"))
    else:
        res.append(constat("Limites et prestations exclues", A_VERIFIER, qui_="—"))

    decl = [s for s in tous if re.search(r"declar|indiquer|preciser|mentionner|identite|nature des prestations|liste des sous|dans (son|l'|sa) (offre|soumission)|notifier|informer", s.norm)]
    acc = [s for s in tous if re.search(r"(agre(e|ment|er)|accept|approb|autorisation prealable|consentement|accord prealable)", s.norm)
           and re.search(r"maitre d'ouvrage|administration|autorite|acheteur|maitre de l'ouvrage", s.norm)]
    if decl or acc:
        parts = []
        if decl: parts.append("déclaration / indication du sous-traitant demandée")
        if acc: parts.append("acceptation ou agrément par le maître d'ouvrage mentionné")
        res.append(constat("Déclaration et acceptation du sous-traitant", "Trouvé : " + " ; ".join(parts), (acc + decl)[:4], qui_="Concurrent (LAMEMO si candidat seul)"))
    else:
        res.append(constat("Déclaration et acceptation du sous-traitant", A_VERIFIER, qui_="—"))

    capa = [s for s in tous if re.search(r"capacites?|references?|moyens|qualifications?|agrements?|experience", s.norm)]
    if capa:
        n = " ".join(s.norm for s in capa)
        if re.search(r"(ne sont pas|ne seront pas|ne peuvent pas etre|non) (pris|prises|retenus?|retenues) en (compte|consideration)", n):
            concl = "Non prises en compte pour la candidature (selon extrait)"
        elif re.search(r"(sont|seront|peuvent etre) (pris|prises|retenus?|retenues) en (compte|consideration)", n):
            concl = "Prises en compte (selon extrait) — vérifier les conditions"
        else:
            concl = A_VERIFIER + " — passages trouvés sans règle explicite"
        res.append(constat("Prise en compte des capacités du sous-traitant", concl, capa[:4]))
    else:
        res.append(constat("Prise en compte des capacités du sous-traitant", A_VERIFIER + " — ne pas supposer qu'elles comptent", qui_="—"))
    return res


# ------------------------------------------------------------------ exigences de candidature

NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "dix": 10}


def _nombre(txt: str) -> int | None:
    m = re.search(r"(?:au moins|minimum(?: de)?|au minimum|un minimum de|justifier de)\s+(\d{1,2}|un|une|deux|trois|quatre|cinq|six|sept|huit|dix)\b", txt)
    if not m:
        return None
    v = m.group(1)
    return int(v) if v.isdigit() else NOMBRES.get(v)


def codes_agrements(texte: str) -> list[str]:
    """Codes d'agrément des bureaux d'études (D1…D21, etc.)."""
    codes = re.findall(r"\b[Dd]\s?-?\s?(\d{1,2})\b(?=[\s.\-–:]|$)", texte or "")
    return sorted({f"D{int(c)}" for c in codes if 1 <= int(c) <= 40}, key=lambda c: int(c[1:]))


def analyser_exigences(segs: list[Segment], portail: dict, objet: str) -> tuple[dict, list[dict]]:
    """Renvoie (rubriques d'affichage, exigences structurées pour le croisement des capacités)."""
    rub: dict[str, list[dict]] = {}
    exig: list[dict] = []

    # ---- agréments et qualifications
    pts = []
    codes_portail = codes_agrements(portail.get("agrements", ""))
    seg_agr = chercher(segs, r"\bagrements?\b|\bagree(e|s)? (par|aupres)|certificat de qualification|qualification et (de )?classification|\bclasse\b.{0,40}\bsecteur\b|\bsecteur\b.{0,40}\bclasse\b",
                       r"sous[- ]?trait", maxi=8)
    codes_doc = sorted({c for s in seg_agr for c in codes_agrements(s.texte)}, key=lambda c: int(c[1:]))
    regle_liste = A_VERIFIER
    n_agr = " ".join(s.norm for s in seg_agr)
    if re.search(r"(l'un|un) des (agrements|domaines)|au moins (un|l'un)|l'un ou l'autre|ou bien", n_agr):
        regle_liste = "au moins un"
    elif re.search(r"(tous les|l'ensemble des) (agrements|domaines)|cumulativement", n_agr):
        regle_liste = "tous"
    codes = sorted(set(codes_portail) | set(codes_doc), key=lambda c: int(c[1:]))
    if codes:
        src = "Portail + dossier" if codes_portail and codes_doc else ("Portail (fiche consultation)" if codes_portail else "Dossier")
        lecture = {"au moins un": "au moins un des agréments listés", "tous": "tous les agréments listés"}.get(regle_liste, "nombre requis à vérifier (un ou plusieurs ?)")
        pts.append(constat("Agréments exigés", f"{', '.join(codes)} — {lecture}", seg_agr[:4],
                           qui_=qui(n_agr) if seg_agr else A_VERIFIER, source=src, eliminatoire=True,
                           note=("Libellé portail : " + portail.get("agrements", "")[:400]) if codes_portail else ""))
        exig.append({"type": "agrement", "codes": codes, "regle": regle_liste, "qui": qui(n_agr) if seg_agr else A_VERIFIER,
                     "eliminatoire": True, "libelle": "Agréments " + ", ".join(codes)})
    elif seg_agr:
        pts.append(constat("Agréments / qualifications", "Mentionnés — codes non identifiés automatiquement", seg_agr[:4], eliminatoire=True))
        exig.append({"type": "agrement", "codes": [], "regle": A_VERIFIER, "qui": qui(n_agr), "eliminatoire": True,
                     "libelle": "Agrément/qualification mentionné (à lire)"})
    else:
        pts.append(constat("Agréments exigés", "Aucun agrément détecté sur la fiche portail ni dans le dossier — " + A_VERIFIER, source="—"))
    qualif = portail.get("qualifications", "")
    if qualif and qualif.strip("- "):
        pts.append(constat("Qualifications (portail)", qualif[:400], source="Portail (fiche consultation)", qui_=A_VERIFIER, eliminatoire=True))
        exig.append({"type": "qualification", "libelle": qualif[:200], "qui": A_VERIFIER, "eliminatoire": True})
    rub["Agréments et qualifications"] = pts

    # ---- références
    seg_ref = chercher(segs, r"attestations? de (bonne execution|references?)|references? (techniques|similaires|professionnelles|equivalentes)"
                             r"|prestations? (similaires|analogues|de meme nature|comparables)|projets? (similaires|analogues)|missions? (similaires|analogues)",
                       r"sous[- ]?trait", maxi=6)
    if seg_ref:
        n = min((x for x in (_nombre(s.norm) for s in seg_ref) if x), default=None)
        concl = (f"Au moins {n} référence(s) similaire(s) mentionnée(s)" if n else "Références demandées — nombre/montant à lire")
        rub["Références"] = [constat("Références exigées", concl, seg_ref, eliminatoire=bool(n))]
        exig.append({"type": "references", "minimum": n, "qui": qui(seg_ref[0].norm), "eliminatoire": bool(n),
                     "libelle": concl, "objet": objet})
    else:
        rub["Références"] = [constat("Références exigées", A_VERIFIER)]

    # ---- chiffre d'affaires
    seg_ca = chercher(segs, r"chiffre d'affaires", maxi=5)
    if seg_ca:
        montants = []
        for s in seg_ca:
            for m in re.finditer(r"(\d[\d . ]*(?:,\d+)?)\s*(?:de\s+)?(dh|dhs|mad|dirhams|millions? de dirhams)", s.norm):
                v = parser_montant(m.group(1))
                if v and "million" in m.group(2):
                    v *= 1_000_000
                if v and v >= 10000:
                    montants.append(v)
        mini = min(montants) if montants else None
        concl = f"Seuil mentionné : {mini:,.0f} DH".replace(",", " ") if mini else "Mentionné — seuil à lire"
        rub["Capacités financières"] = [constat("Chiffre d'affaires", concl, seg_ca, eliminatoire=bool(mini))]
        exig.append({"type": "ca", "minimum": mini, "qui": qui(seg_ca[0].norm), "eliminatoire": bool(mini), "libelle": concl})
    else:
        rub["Capacités financières"] = [constat("Chiffre d'affaires", A_VERIFIER)]

    # ---- moyens humains / experts
    profils = (r"chef (de )?(projet|mission|d'equipe)|directeur de (projet|mission)|\bexperts?\b|ingenieur|specialiste|environnementaliste|sociologue"
               r"|hydrogeologue|hydrologue|hydraulicien|geologue|juriste|economiste|technicien|consultant|formateur|auditeur|biologiste|chimiste|ecologue|cartographe|sigiste|topographe|architecte")
    seg_exp = [s for s in chercher(segs, profils, maxi=60)
               if re.search(r"diplome|ans? d'experience|annees d'experience|\bbac ?\+ ?\d|ingenieur d'etat|doctorat|\bmaster\b|licence|\bcv\b|experience (minimale|professionnelle|generale|specifique|d'au moins)|justifi", s.norm)][:10]
    if seg_exp:
        pts = []
        for s in seg_exp:
            ans = re.findall(r"(\d{1,2})\s*(?:ans|annees)", s.norm)
            dipl = re.findall(r"(bac ?\+ ?\d|ingenieur d'etat|doctorat|master|licence|diplome d'ingenieur|dess|dea|mba)", s.norm)
            prof = re.search(profils, s.norm)
            resume = (prof.group(0) if prof else "profil") + (f" — {max(map(int, ans))} ans" if ans else "") + (f" — {', '.join(sorted(set(dipl)))}" if dipl else "")
            pts.append(constat("Profil exigé", resume, [s]))
            exig.append({"type": "expert", "profil": prof.group(0) if prof else "", "annees": max(map(int, ans)) if ans else None,
                         "diplomes": sorted(set(dipl)), "qui": qui(s.norm), "eliminatoire": False, "libelle": resume, "texte": s.norm[:300]})
        rub["Moyens humains et experts"] = pts
    else:
        rub["Moyens humains et experts"] = [constat("Profils exigés", A_VERIFIER)]

    # ---- visite des lieux
    pts = []
    seg_vis = chercher(segs, r"visite (des lieux|du site|de site|des sites|obligatoire)", maxi=4)
    vis_portail = re.sub(r"(?i)^\s*visites? des lieux\s*:?\s*", "", portail.get("visite_lieux", "") or "").strip()
    if vis_portail.strip("- ") == "":
        vis_portail = ""
    obligatoire = any(re.search(r"obligatoire|sous peine|attestation de visite|certificat de visite", s.norm) for s in seg_vis)
    if vis_portail:
        pts.append(constat("Visite (portail)", vis_portail[:300], source="Portail (fiche consultation)", qui_="Concurrent (LAMEMO si candidat seul)", eliminatoire=obligatoire))
    if seg_vis:
        pts.append(constat("Visite des lieux", "Obligatoire (selon extrait)" if obligatoire else "Mentionnée — caractère obligatoire à vérifier", seg_vis, eliminatoire=obligatoire))
    if not pts:
        pts.append(constat("Visite des lieux", "Aucune visite indiquée sur le portail" + (" ni dans le dossier" if segs else "") , source="Portail (fiche consultation)", qui_="—"))
    if vis_portail or seg_vis:
        exig.append({"type": "visite", "obligatoire": obligatoire, "texte": vis_portail or seg_vis[0].texte[:200],
                     "qui": "Concurrent", "eliminatoire": obligatoire, "libelle": "Visite des lieux" + (" obligatoire" if obligatoire else "")})
    if portail.get("reunion") and portail["reunion"].strip("- "):
        pts.append(constat("Réunion", portail["reunion"], source="Portail (fiche consultation)", qui_="—"))
    rub["Visite des lieux et réunions"] = pts

    # ---- attestations particulières
    std = r"attestation (fiscale|de (la )?cnss|d'affiliation|de regularite fiscale|de situation)|registre de commerce|caution|declaration sur l'honneur|pouvoirs?"
    seg_att = chercher(segs, r"\b(attestation|certificat|certification|iso ?\d{3,5})\b", std, maxi=8)
    rub["Attestations particulières"] = ([constat("Attestation / certificat", "Pièce mentionnée — voir extrait", [s]) for s in seg_att]
                                         or [constat("Attestations particulières", "Aucune détectée hors pièces administratives standard — " + A_VERIFIER)])

    # ---- critères de notation
    seg_crit = chercher(segs, r"criteres? (d'evaluation|de notation|d'attribution|de jugement|de selection|d'admissibilite|d'appreciation)|note technique|bareme"
                              r"|ponderation|note (minimale|eliminatoire)|seuil (minimal|d'admissibilite)|offre technique.{0,40}(notee|evaluee|appreciee)|points?\b.{0,30}(methodologie|references|equipe|experience)", maxi=8)
    notes_min = sorted({m for s in seg_crit for m in re.findall(r"(?:note|seuil) (?:technique )?(?:minimale|eliminatoire|d'admissibilite)[^0-9]{0,40}(\d{1,3})", s.norm)})
    rub["Critères de notation"] = ([constat("Critères", ("Note minimale mentionnée : " + ", ".join(notes_min) + " points") if notes_min else "Critères trouvés — voir extraits", seg_crit, eliminatoire=bool(notes_min))]
                                   if seg_crit else [constat("Critères de notation", A_VERIFIER + " (attribution au moins-disant possible)")])
    if notes_min:
        exig.append({"type": "note_minimale", "valeur": notes_min, "qui": "Concurrent", "eliminatoire": True,
                     "libelle": "Note technique minimale " + ", ".join(notes_min)})

    # ---- risques d'élimination
    seg_elim = chercher(segs, r"sous peine (d'exclusion|de rejet|d'elimination|d'irrecevabilite|de nullite)|(sera|seront|est|sont) (elimine|ecarte|rejete|exclu)e?s?"
                              r"|\beliminatoires?\b|irrecevables?|motifs? de rejet|entraine(ra)? (le rejet|l'exclusion|l'elimination)|non conforme.{0,30}rejet", maxi=10)
    rub["Risques d'élimination"] = ([constat("Clause d'élimination", "Voir extrait", [s], eliminatoire=True) for s in seg_elim]
                                    or [constat("Risques d'élimination", A_VERIFIER)])
    return rub, exig


# ------------------------------------------------------------------ point d'entrée

def analyser(documents: list[dict], portail: dict, objet: str) -> dict:
    lisibles = [d for d in documents if d.get("pages") and d.get("statut", "").startswith("ok")]
    segs = list(segments(lisibles))
    rubriques, exigences = analyser_exigences(segs, portail, objet)
    return {
        "dossier_analyse": bool(segs),
        "documents": [{"nom": d["nom"], "chemin": d.get("chemin", d["nom"]), "type": d.get("type"), "pages": len(d.get("pages") or []), "statut": d.get("statut")} for d in documents],
        "groupement": analyser_groupement(segs) if segs else [constat(p, A_VERIFIER + " — dossier non analysé", qui_="—") for p in
                      ("Autorisation", "Forme", "Conditions du mandataire", "Conditions des autres membres",
                       "Prise en compte des références, agréments et capacités", "Documents de constitution et répartition des prestations")],
        "sous_traitance": analyser_sous_traitance(segs) if segs else [constat(p, A_VERIFIER + " — dossier non analysé", qui_="—") for p in
                          ("Autorisation", "Limites et prestations exclues", "Déclaration et acceptation du sous-traitant",
                           "Prise en compte des capacités du sous-traitant")],
        "rubriques": rubriques,
        "exigences": exigences,
        "nb_segments": len(segs),
    }
