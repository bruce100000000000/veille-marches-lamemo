"""Collecte sur le Portail marocain des marchés publics (www.marchespublics.gov.ma).

Deux sources :
- consultations (appels d'offres, consultations architecturales, etc.) : application PRADO ;
- bons de commande (« avis d'achat ») : application /bdc/.

Accès uniquement par les pages publiques. Le DCE n'est téléchargé que si une identité
de téléchargement est configurée (le portail l'exige) ; sinon il est signalé « récupération manuelle ».
"""
from __future__ import annotations

import re
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, unquote

import requests
from bs4 import BeautifulSoup

try:  # magasin de certificats du système (certains sites d'acheteurs ont une chaîne incomplète)
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

from .util import decoder_html, espaces, log, parser_date, parser_montant, nom_fichier_sur

BASE = "https://www.marchespublics.gov.ma"
INDEX = BASE + "/index.php"
URL_DETAIL = INDEX + "?page=entreprise.EntrepriseDetailsConsultation&refConsultation={ref}&orgAcronyme={org}"
URL_DCE = INDEX + "?page=entreprise.EntrepriseDemandeTelechargementDce&refConsultation={ref}&orgAcronyme={org}"
URL_BDC = BASE + "/bdc/entreprise/consultation/"
URL_BDC_DETAIL = BASE + "/bdc/entreprise/consultation/show/{id}"
R = "ctl0$CONTENU_PAGE$resultSearch$"
F = "ctl0$CONTENU_PAGE$EntrepriseFormulaireDemande$"
ID_RESUME = "ctl0_CONTENU_PAGE_idEntrepriseConsultationSummary_"
HORAIRES = "tous les jours de 7h30 à minuit (heure du Maroc)"
MESSAGE_FERME = f"Portail des marchés publics fermé : il n'est accessible que {HORAIRES}. Relancez la veille dans ce créneau."


class PortailFerme(RuntimeError):
    """Le portail affiche sa page de fermeture (hors des heures d'ouverture)."""


def _page_de_fermeture(r: requests.Response) -> bool:
    if r.status_code != 503:
        return False
    t = r.content[:20000].decode("utf-8", "ignore").lower()
    return "accessible quotidiennement" in t or "temporairement indisponible" in t


def verifier_portail(timeout: int = 20) -> tuple[str, str]:
    """État du portail : (« ouvert » | « ferme » | « injoignable », message)."""
    try:
        r = requests.get(INDEX + "?page=entreprise.EntrepriseHome", timeout=timeout,
                         headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VeilleMarches/1.0"})
    except requests.RequestException as e:
        return "injoignable", f"Portail injoignable ({type(e).__name__}). Vérifiez la connexion Internet."
    if _page_de_fermeture(r):
        return "ferme", MESSAGE_FERME
    if r.status_code == 200:
        return "ouvert", f"Portail ouvert ({HORAIRES})."
    return "injoignable", f"Le portail répond avec une erreur (HTTP {r.status_code})."


@dataclass
class Avis:
    """Une consultation ou un bon de commande, tel que vu sur le portail."""
    cle: str
    source: str                      # "AO" (consultation) ou "BDC"
    reference: str = ""
    objet: str = ""
    acheteur: str = ""
    procedure: str = ""
    categorie: str = ""
    lieu: str = ""
    estimation: float | None = None
    caution: float | None = None
    date_limite: datetime | None = None
    date_publication: datetime | None = None
    url: str = ""
    ref_consultation: str = ""
    org: str = ""
    detail: dict = field(default_factory=dict)

    def en_dict(self) -> dict:
        d = self.__dict__.copy()
        for k in ("date_limite", "date_publication"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


class Portail:
    def __init__(self, params: dict, base: str = BASE, prefixe: str = "AO", nom: str = "Portail marocain des marchés publics"):
        p = params.get("portail", {})
        self.base, self.prefixe, self.nom = base.rstrip("/"), prefixe, nom
        self.index = self.base + "/index.php"
        self.url_en_cours = self.index + "?page=entreprise.EntrepriseAdvancedSearch&AllCons&EnCours"
        self.url_detail = self.index + "?page=entreprise.EntrepriseDetailsConsultation&refConsultation={ref}&orgAcronyme={org}"
        self.url_dce = self.index + "?page=entreprise.EntrepriseDemandeTelechargementDce&refConsultation={ref}&orgAcronyme={org}"
        self.pause = float(p.get("pause_entre_requetes_s", 1.5))
        self.timeout = int(p.get("timeout_s", 90))
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": p.get("user_agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VeilleMarches/1.0"),
            "Accept-Language": "fr-FR,fr;q=0.9",
        })
        self._derniere = 0.0
        self.connecte = False
        self.refus = ""                 # message de refus de connexion : on ne réessaie pas (risque de blocage du compte)

    # ------------------------------------------------------------ connexion (compte entreprise)
    def connexion(self) -> tuple[bool, str]:
        """Connexion avec les identifiants saisis par l'utilisateur (Réglages de l'application, enregistrés dans
        config/identifiants_portail.yaml, ou variables d'environnement VEILLE_PORTAIL_LOGIN / VEILLE_PORTAIL_MOT_DE_PASSE).

        Des identifiants déjà refusés ne sont jamais renvoyés au portail : trop d'essais bloqueraient le compte."""
        from .util import charger_identifiants, enregistrer_etat_connexion, etat_connexion
        if self.refus:
            return False, self.refus
        login, mdp = charger_identifiants()
        if not login or not mdp:
            return False, "Compte du portail non renseigné (Réglages → Compte du portail) : récupération manuelle."
        etat = etat_connexion(login, mdp)
        if etat.get("resultat") == "refuse":
            self.refus = (f"Ces identifiants ont déjà été refusés par le portail le {etat.get('date', '?')} : corrigez-les dans "
                          "Réglages → Compte du portail. Aucun nouvel essai n'est fait (risque de blocage du compte).")
            return False, self.refus
        url = self.index + "?page=entreprise.EntrepriseHome"
        html, soupe = self._page(self._req("GET", url))
        data = self._formulaire(html, soupe)
        data["ctl0$CONTENU_PAGE$login"] = login
        data["ctl0$CONTENU_PAGE$password"] = mdp
        data["PRADO_POSTBACK_TARGET"] = "ctl0$CONTENU_PAGE$authentificationButton"
        html, soupe = self._page(self._req("POST", url, data=data, headers={"Referer": url}))
        if "ctl0$CONTENU_PAGE$authentificationButton" in html:
            enregistrer_etat_connexion(login, mdp, "refuse")
            self.refus = "Connexion au portail refusée : identifiant ou mot de passe erroné (Réglages → Compte du portail)."
            return False, self.refus
        enregistrer_etat_connexion(login, mdp, "ok")
        self.connecte = True
        log.info("Connecté au compte entreprise du portail.")
        return True, ""

    # ------------------------------------------------------------ HTTP
    def _attendre(self):
        ecart = time.time() - self._derniere
        if ecart < self.pause:
            time.sleep(self.pause - ecart)
        self._derniere = time.time()

    def _req(self, methode: str, url: str, **kw) -> requests.Response:
        kw.setdefault("timeout", self.timeout)
        for essai in range(3):
            self._attendre()
            try:
                r = self.s.request(methode, url, **kw)
                if _page_de_fermeture(r):
                    raise PortailFerme(MESSAGE_FERME)
                if r.status_code in (429, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                return r
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
                attente = 5 * (essai + 1)
                log.warning("Requête échouée (%s), nouvel essai dans %ss : %s", e, attente, url[:120])
                time.sleep(attente)
        raise RuntimeError(f"Portail injoignable : {url}")

    @staticmethod
    def _formulaire(html: str, soupe: BeautifulSoup) -> dict:
        """Reproduit les champs d'un formulaire PRADO, y compris le jeton d'état de page."""
        data = {}
        for el in soupe.select("input,select,textarea"):
            n = el.get("name")
            t = (el.get("type") or "").lower()
            if not n or t in ("submit", "reset", "image", "button"):
                continue
            if t in ("radio", "checkbox"):
                if el.has_attr("checked"):
                    data[n] = el.get("value", "on")
                continue
            if el.name == "select":
                o = el.find("option", selected=True) or el.find("option")
                data[n] = o.get("value", "") if o else ""
            else:
                data[n] = el.get("value") or ""
        # lxml perd parfois ce champ : on le relit directement dans le HTML.
        m = re.search(r'name="PRADO_PAGESTATE"[^>]*value="([^"]*)"', html)
        if m:
            data["PRADO_PAGESTATE"] = m.group(1)
        data["PRADO_POSTBACK_PARAMETER"] = ""
        return data

    def _page(self, r: requests.Response) -> tuple[str, BeautifulSoup]:
        html = decoder_html(r.content)
        return html, BeautifulSoup(html, "lxml")

    # ------------------------------------------------------------ consultations
    def consultations_en_cours(self, max_pages: int | None = None):
        """Parcourt toutes les consultations en cours (50 par page). Renvoie des Avis (sans détail)."""
        html, soupe = self._page(self._req("GET", self.url_en_cours))
        data = self._formulaire(html, soupe)
        data[R + "listePageSizeTop"] = "50"
        data["PRADO_POSTBACK_TARGET"] = R + "listePageSizeTop"
        html, soupe = self._page(self._req("POST", self.url_en_cours, data=data, headers={"Referer": self.url_en_cours}))
        el = soupe.select_one("#ctl0_CONTENU_PAGE_resultSearch_nombrePageTop")
        nb_pages = int(re.sub(r"\D", "", el.get_text()) or 1) if el else 1
        el = soupe.select_one("#ctl0_CONTENU_PAGE_resultSearch_nombreElement")
        total = el.get_text(strip=True) if el else "?"
        log.info("%s : %s consultations en cours, %s pages", self.nom, total, nb_pages)
        if max_pages:
            nb_pages = min(nb_pages, max_pages)
        vus = set()
        for page in range(1, nb_pages + 1):
            nouveaux = 0
            for avis in self._cartes_consultations(soupe):
                if avis.cle not in vus:
                    vus.add(avis.cle)
                    nouveaux += 1
                    yield avis
            log.info("  page %s/%s : %s consultations", page, nb_pages, nouveaux)
            if page == nb_pages:
                break
            data = self._formulaire(html, soupe)
            data["PRADO_POSTBACK_TARGET"] = R + "PagerTop$ctl2"   # « page suivante »
            html, soupe = self._page(self._req("POST", self.url_en_cours, data=data, headers={"Referer": self.url_en_cours}))

    def _cartes_consultations(self, soupe: BeautifulSoup):
        for carte in soupe.select("div.tender_item"):
            lien = carte.find("a", href=re.compile(r"refConsultation=\d+"))
            if not lien:
                parent = carte.find_parent(attrs={"onclick": re.compile("refConsultation")})
                cible = parent.get("onclick", "") if parent else ""
            else:
                cible = lien["href"]
            m = re.search(r"refConsultation=(\d+)&(?:amp;)?orgAcronyme=(\w+)", cible)
            if not m:
                continue
            ref, org = m.groups()
            texte = espaces(carte.get_text(" ", strip=True))

            def champ(suffixe):
                el = carte.find(id=re.compile(suffixe + "$"))
                return espaces(el.get_text(" ", strip=True)) if el else ""

            objet = ""
            el = carte.select_one(".p-objet")
            if el:
                objet = re.sub(r"^Objet\s*:\s*", "", espaces(el.get_text(" ", strip=True)))
                objet = re.sub(r"\s*D[ée]tail\s*\.\.\.$", "", objet).strip()
                objet = re.sub(r"^[\s:]+", "", objet)
            acheteur = ""
            m2 = re.search(r"Acheteur public\s*:\s*(.+?)\s+Date limite", texte)
            if m2:
                acheteur = m2.group(1)
            m3 = re.search(r"Date limite de remise des plis\s+(\w+\s+\d{1,2}\s+\S+\s+\d{4}\s+\d{1,2}:\d{2})", texte)
            proc = carte.select_one("span.verticalText span[title]")
            caution = None
            m4 = re.search(r"Caution provisoire \(en DH\)\s*:\s*([\d\s.,]+)", texte)
            if m4:
                caution = parser_montant(m4.group(1))
            lieu = champ("infosLieuExecution") or ""
            yield Avis(
                cle=f"{self.prefixe}-{ref}-{org}", source="AO", ref_consultation=ref, org=org,
                reference=champ("referencem"), objet=objet, acheteur=acheteur,
                procedure=(proc.get("title") if proc else ""),
                lieu=lieu, estimation=parser_montant(champ("estimationLabel")), caution=caution,
                date_limite=parser_date(m3.group(1)) if m3 else None,
                url=self.url_detail.format(ref=ref, org=org),
            )

    def detail_consultation(self, avis: Avis) -> Avis:
        html, soupe = self._page(self._req("GET", avis.url))

        def val(suffixe):
            el = soupe.find(id=ID_RESUME + suffixe)
            return espaces(el.get_text(" ", strip=True)) if el else ""

        def complet(base):
            # Champ tronqué « ... » + version complète dans un bloc masqué.
            candidats = [espaces(e.get_text(" ", strip=True)) for e in soupe.find_all(id=re.compile("^" + ID_RESUME + base))]
            candidats = [c for c in candidats if c and c != "..."]
            return max(candidats, key=len) if candidats else ""

        d = {
            "reference": val("reference"),
            "objet": val("objet"),
            "date_publication": val("dateMiseEnLigne"),
            "date_limite": val("dateHeureLimiteRemisePlis"),
            "modalites_reponse": val("modalitesReponse"),
            "caution": val("cautionProvisoire"),
            "acheteur": val("entiteAchat"),
            "type_annonce": val("annonce"),
            "procedure": espaces(val("typeProcedure") + " " + val("modePassation")),
            "categorie": val("categoriePrincipale"),
            "lieu": complet("lieuxExecutions") or complet("lieux"),
            "domaines_activite": complet("domainesActivite"),
            "qualifications": complet("qualification"),
            "agrements": complet("agrements"),
            "reunion": val("dateReunion"),
            "echantillons": val("dateEchantillons"),
            "variante": val("varianteValeur"),
            "lieu_ouverture_plis": val("lieuOuverturePlis"),
            "prix_plans": val("prixAcquisitionPlan"),
            "contact": espaces(" ".join([val("contactAdministratif"), val("email"), val("telephone")])),
        }
        # Visites des lieux : soit « - », soit un tableau de dates/adresses.
        bloc_visite = ""
        for el in soupe.find_all(id=re.compile(ID_RESUME + ".*[Vv]isite")):
            t = espaces(el.get_text(" ", strip=True))
            if len(t) > len(bloc_visite):
                bloc_visite = t
        bloc_visite = re.sub(r"(?i)^\s*visites? des lieux\s*:?\s*", "", bloc_visite).strip()
        d["visite_lieux"] = bloc_visite if bloc_visite.strip("- ") else ""
        # Référentiels (estimation, réservé PME, considérations environnementales).
        for titre in soupe.find_all(id=re.compile(ID_RESUME + r"id\w+_ctl\d+_titre$")):
            cle = espaces(titre.get_text(" ", strip=True))
            racine = titre["id"][: -len("titre")]
            valeur = soupe.find(id=re.compile("^" + re.escape(racine) + "label"))
            if valeur:
                d.setdefault("referentiels", {})[cle] = espaces(valeur.get_text(" ", strip=True))
        dce = soupe.find(id="ctl0_CONTENU_PAGE_linkDownloadDce")
        d["dce_libelle"] = espaces(dce.get_text(" ", strip=True)) if dce else ""
        d["dce_disponible"] = bool(dce and dce.get("href"))
        rc = soupe.find(id="ctl0_CONTENU_PAGE_linkDownloadReglement")
        d["rc_lien"] = urljoin(self.index, rc["href"]) if rc is not None and rc.get("href") else ""
        d["avis_liens"] = sorted({urljoin(self.index, a["href"]) for a in soupe.select("a[href*=EntrepriseDownloadAvis]")
                                  if not a["href"].endswith("idAvis=")})
        d["annule"] = "annul" in (d["type_annonce"] or "").lower()

        avis.detail = d
        avis.reference = d["reference"] or avis.reference
        avis.objet = re.sub(r"^[\s:]+", "", d["objet"] or avis.objet)
        avis.acheteur = d["acheteur"] or avis.acheteur
        avis.procedure = d["procedure"] or avis.procedure
        avis.categorie = d["categorie"] or avis.categorie
        avis.lieu = d["lieu"] or avis.lieu
        avis.caution = parser_montant(d["caution"]) if d["caution"] else avis.caution
        est = (d.get("referentiels") or {}).get("Estimation (en Dhs TTC)")
        if est:
            avis.estimation = parser_montant(est)
        avis.date_limite = parser_date(d["date_limite"]) or avis.date_limite
        avis.date_publication = parser_date(d["date_publication"])
        return avis

    # ------------------------------------------------------------ téléchargement DCE
    def telecharger_dce(self, avis: Avis, dossier: Path, identite: dict) -> tuple[str, list[Path], str]:
        """Renvoie (statut, fichiers, message). Statuts : ok, manuel, echec."""
        mode = (identite or {}).get("mode", "desactive")
        if mode != "compte":
            return "manuel", [], ("Téléchargement automatique désactivé : le portail exige un compte entreprise "
                                  "(config/parametres.yaml → telechargement_dce.mode: compte, identifiants dans config/identifiants_portail.yaml).")
        if not self.connecte:
            ok, message = self.connexion()
            if not ok:
                return "manuel", [], message
        url = self.url_dce.format(ref=avis.ref_consultation, org=avis.org)
        html, soupe = self._page(self._req("GET", url, headers={"Referer": avis.url}))
        if "ctl0$CONTENU_PAGE$authentificationButton" in html:
            self.connecte = False
            return "manuel", [], "Session portail expirée ou refusée : récupération manuelle."
        fichier = None
        data = self._formulaire(html, soupe)
        data[F + "RadioGroup"] = F + "choixTelechargement"
        data[F + "accepterConditions"] = "on"
        if identite.get("raison_sociale") and not data.get(F + "raisonSocial"):
            data[F + "raisonSocial"] = identite["raison_sociale"]
        for cle_portail, cle_conf in (("nom", "nom"), ("prenom", "prenom"), ("email", "email")):
            if identite.get(cle_conf):            # rien n'est inventé : champ laissé vide s'il n'est pas renseigné
                data[F + cle_portail] = identite[cle_conf]
        # Compte connecté : le portail préremplit l'ICE et l'établissement ; on ne les écrase pas.
        for cle_portail, cle_conf in (("address", "adresse"), ("cp", "code_postal"), ("ville", "ville"), ("tel", "telephone")):
            if identite.get(cle_conf):
                data[F + cle_portail] = identite[cle_conf]
        data["PRADO_POSTBACK_TARGET"] = "ctl0$CONTENU_PAGE$validateButton"
        r = self._req("POST", url, data=data, headers={"Referer": url})
        dossier.mkdir(parents=True, exist_ok=True)
        fichier = self._enregistrer_si_fichier(r, dossier)
        if not fichier:
            # Le portail renvoie en général une page avec un lien de téléchargement final.
            html, soupe = self._page(r)
            erreur = soupe.select_one("[id*=validationSummary]")
            if erreur and espaces(erreur.get_text(" ", strip=True)):
                return "echec", [], "Formulaire refusé par le portail : " + espaces(erreur.get_text(" ", strip=True))[:200]
            liens = [a for a in soupe.select("a[href]") if re.search(r"(?i)download|telecharg", a["href"])
                     and "DemandeTelechargement" not in a["href"] and "Guide" not in a["href"]]
            boutons = [i for i in soupe.select("input[type=submit],input[type=image],a[id]")
                       if re.search(r"(?i)t[ée]l[ée]charg", (i.get("value") or i.get("title") or i.get_text() or ""))]
            for a in liens:
                r2 = self._req("GET", urljoin(self.index, a["href"]), headers={"Referer": url})
                fichier = self._enregistrer_si_fichier(r2, dossier)
                if fichier:
                    break
            if not fichier and boutons:
                cible = boutons[0].get("name") or boutons[0].get("id", "").replace("_", "$")
                data = self._formulaire(html, soupe)
                data["PRADO_POSTBACK_TARGET"] = cible
                r3 = self._req("POST", url, data=data, headers={"Referer": url})
                fichier = self._enregistrer_si_fichier(r3, dossier)
            if not fichier:
                (dossier / "_reponse_portail_dce.html").write_text(html, encoding="utf-8")
                return "echec", [], "Réponse du portail non reconnue (page enregistrée dans _reponse_portail_dce.html)."
        return "ok", [fichier], f"DCE téléchargé : {fichier.name}"

    def _enregistrer_si_fichier(self, r: requests.Response, dossier: Path) -> Path | None:
        ctype = (r.headers.get("content-type") or "").lower()
        dispo = r.headers.get("content-disposition") or ""
        if "text/html" in ctype and "attachment" not in dispo.lower():
            return None
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", dispo)
        nom = unquote(m.group(1)) if m else ("dce.zip" if r.content[:2] == b"PK" else "document.bin")
        chemin = dossier / nom_fichier_sur(Path(nom).stem, 100)
        chemin = chemin.with_suffix(Path(nom).suffix.lower() or ".bin")
        chemin.write_bytes(r.content)
        return chemin

    # ------------------------------------------------------------ bons de commande
    def bons_de_commande(self, categories: list[str], max_pages: int = 60):
        codes = {"travaux": "1", "fournitures": "2", "services": "3"}
        for cat in categories:
            code = codes.get(cat.lower())
            vus = set()
            for page in range(1, max_pages + 1):
                params = {"search_consultation_entreprise[categorie]": code or "",
                          "search_consultation_entreprise[pageSize]": "50", "page": str(page)}
                html, soupe = self._page(self._req("GET", URL_BDC, params=params))
                cartes = soupe.select("article.bdc-card")
                nouveaux = 0
                for carte in cartes:
                    a = carte.select_one("a.bdc-card__title")
                    if not a:
                        continue
                    ident = re.search(r"/show/(\d+)", a["href"]).group(1)
                    if ident in vus:
                        continue
                    vus.add(ident)
                    nouveaux += 1
                    texte = espaces(carte.get_text(" ", strip=True))
                    if re.search(r"\bAnnul[ée]\b", texte):
                        continue
                    side = carte.select_one(".bdc-card__side")
                    date_txt = espaces(side.get_text(" ", strip=True)) if side else ""
                    meta = carte.select(".bdc-card__meta span")
                    ref = carte.select_one(".bdc-card__ref")
                    yield Avis(
                        cle=f"BDC-{ident}", source="BDC", ref_consultation=ident,
                        reference=espaces(ref.get_text()) if ref else "",
                        objet=espaces(a.get_text(" ", strip=True)),
                        acheteur=espaces(meta[0].get_text(" ", strip=True)) if meta else "",
                        lieu=espaces(meta[1].get_text(" ", strip=True)) if len(meta) > 1 else "",
                        procedure="Bon de commande", categorie=cat.capitalize(),
                        date_limite=parser_date(date_txt), url=URL_BDC_DETAIL.format(id=ident),
                    )
                log.info("  bons de commande %s, page %s : %s", cat, page, nouveaux)
                if not cartes or nouveaux == 0:
                    break

    def detail_bdc(self, avis: Avis) -> Avis:
        html, soupe = self._page(self._req("GET", avis.url))
        for x in soupe(["script", "style", "svg"]):
            x.decompose()
        texte = espaces(soupe.get_text(" ", strip=True))

        def entre(debut, fins):
            m = re.search(re.escape(debut) + r"\s*(.+?)\s*(?:" + "|".join(map(re.escape, fins)) + ")", texte)
            return m.group(1) if m else ""

        d = {
            "acheteur": entre("Acheteur public", ["Date mise en ligne"]),
            "date_publication": entre("Date mise en ligne", ["Date limite"]),
            "date_limite": entre("Date limite de réception des devis", ["Lieu d'exécution", "Lieu d’exécution"]),
            "lieu": entre("Lieu d'exécution", ["Catégorie principale"]),
            "categorie": entre("Catégorie principale", ["Nature de prestation"]),
            "nature_prestation": entre("Nature de prestation", ["Pièces jointes", "Articles"]),
            "annule": "annulation" in texte.lower()[:600],
            "texte_page": texte[texte.find("Détails"):][:6000],
        }
        d["pieces_jointes"] = [
            {"nom": espaces(a.get_text(" ", strip=True)) or "piece_jointe", "url": urljoin(BASE, a["href"])}
            for a in soupe.select("a[href*='/consultation/download/']") if "/annulation/" not in a["href"]
        ]
        avis.detail = d
        avis.acheteur = d["acheteur"] or avis.acheteur
        avis.lieu = d["lieu"] or avis.lieu
        avis.categorie = d["categorie"] or avis.categorie
        avis.date_limite = parser_date(d["date_limite"]) or avis.date_limite
        avis.date_publication = parser_date(d["date_publication"])
        return avis

    def telecharger_pieces_bdc(self, avis: Avis, dossier: Path) -> tuple[str, list[Path], str]:
        pieces = avis.detail.get("pieces_jointes") or []
        if not pieces:
            return "aucun", [], "Aucune pièce jointe publiée pour ce bon de commande."
        dossier.mkdir(parents=True, exist_ok=True)
        fichiers = []
        for p in pieces:
            r = self._req("GET", p["url"], headers={"Referer": avis.url})
            f = self._enregistrer_si_fichier(r, dossier)
            if not f and r.content and not r.content.lstrip().startswith(b"<"):
                f = dossier / nom_fichier_sur(p["nom"], 100)
                f.write_bytes(r.content)
            if f:
                fichiers.append(f)
        if not fichiers:
            return "echec", [], "Pièces jointes non récupérées."
        return "ok", fichiers, f"{len(fichiers)} pièce(s) jointe(s) téléchargée(s)."
