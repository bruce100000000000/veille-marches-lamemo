"""Point d'entrée : python -m veille [veille|analyser|hebdo] [options]

  veille    (défaut) collecte sur le portail, télécharge, analyse, classe, exporte.
  analyser  sans connexion : ré-analyse les dossiers locaux (ex. après dépôt manuel d'un DCE) et régénère les sorties.
  hebdo     régénère le récapitulatif hebdomadaire.
  interface application à fenêtre (navigateur) : tableau de bord, marchés, dépôt des DCE, réglages.
  identite  saisir ou modifier l'identité de l'entreprise (raison sociale, ICE, IF, RC, e-mail).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

from . import capacites as cap
from . import documents as docs
from . import export, extraction, sites
from .classement import ECARTER, MotsCles, actions, checklist, classer, initialiser_libelles, pertinence, pertinence_lib
from .portail_ma import Avis, Portail, PortailFerme
from .store import Base
from .util import (CONFIG, DONNEES, RACINE, SORTIES, charger_identite, charger_parametres, charger_yaml, configurer_journal,
                   empreinte, identite_manquante, log, nom_fichier_sur, saisir_identite)


def _dossier(cle: str) -> Path:
    return DONNEES / "dossiers" / cle


def _ligne_vers_avis(row) -> dict:
    d = {k: row[k] for k in row.keys()}
    d["detail"] = json.loads(row["detail_json"] or "{}")
    return d


def collecter(base: Base, params: dict, mc: MotsCles, args, debut: datetime, stats: dict) -> None:
    portail = Portail(params)
    f = params.get("filtres", {})
    seuil = f.get("pertinence_detail", 15)
    pconf = params.get("portail", {})
    max_pages = args.max_pages if args.max_pages is not None else pconf.get("max_pages_consultations")

    def traiter(avis: Avis, detail_fn):
        if not avis.date_limite or avis.date_limite < debut:
            stats["expires_ignores"] = stats.get("expires_ignores", 0) + 1
            return
        d0 = avis.en_dict()
        p0 = pertinence(d0, mc)
        ancien = base.lire(avis.cle)
        fp_liste = empreinte(avis.reference, avis.objet, d0["date_limite"], avis.estimation, avis.caution, avis.lieu)
        candidat = (p0["score"] >= seuil or p0["mission"]) and not p0["exclu"]
        suivi = ancien is not None and (ancien["pertinence"] or 0) >= seuil
        besoin_detail = candidat and (ancien is None or ancien["detail_json"] is None or ancien["empreinte_liste"] != fp_liste or suivi)
        fp_detail = None
        if besoin_detail:
            try:
                detail_fn(avis)
                stats["details_lus"] = stats.get("details_lus", 0) + 1
            except Exception as e:
                log.warning("Détail illisible pour %s : %s", avis.cle, e)
        elif ancien is not None and ancien["detail_json"]:
            avis.detail = json.loads(ancien["detail_json"])
        if avis.detail:
            fp_detail = empreinte({k: v for k, v in avis.detail.items() if k != "texte_page"})
        d = avis.en_dict()
        p = pertinence(d, mc)
        suivre = p["score"] >= seuil and not (avis.detail or {}).get("annule")
        base.enregistrer(d, fp_liste, fp_detail if besoin_detail else None, debut, suivre=suivre)
        base.maj(avis.cle, pertinence=p["score"])
        if suivre:
            stats["retenus"] = stats.get("retenus", 0) + 1

    def portail_ferme(e: Exception):
        stats["portail_ferme"] = str(e)
        log.error("%s Les marchés déjà connus restent dans les résultats ; les sites des acheteurs sont consultés.", e)

    log.info("1/4 Collecte des consultations en cours…")
    try:
        for avis in portail.consultations_en_cours(max_pages):
            stats["consultations_vues"] = stats.get("consultations_vues", 0) + 1
            traiter(avis, portail.detail_consultation)
            if stats["consultations_vues"] % 200 == 0:
                base.valider()
    except PortailFerme as e:
        portail_ferme(e)
    except Exception as e:
        stats["erreur_portail"] = str(e)
        log.error("Collecte des consultations interrompue : %s", e)
    base.valider()
    if pconf.get("bons_de_commande", True) and not args.sans_bdc and not stats.get("portail_ferme"):
        log.info("    Collecte des bons de commande…")
        try:
            for avis in portail.bons_de_commande(pconf.get("categories_bons_de_commande", ["services"]),
                                                 args.max_pages or pconf.get("max_pages_bons_de_commande", 40)):
                stats["bdc_vus"] = stats.get("bdc_vus", 0) + 1
                traiter(avis, portail.detail_bdc)
        except PortailFerme as e:
            portail_ferme(e)
        except Exception as e:
            stats["erreur_portail"] = str(e)
            log.error("Collecte des bons de commande interrompue : %s", e)
        base.valider()

    chemin_src = CONFIG / "sources_acheteurs.yaml"
    sources = (charger_yaml(chemin_src) or {}).get("sources", []) if chemin_src.exists() else []
    if sources and not args.sans_sites:
        log.info("    Sites officiels des acheteurs…")
    for src in ([] if args.sans_sites else sources):
        if not src.get("actif", True):
            continue
        try:
            if src["type"] == "atexo":
                p = Portail(params, base=src["base"], prefixe=nom_fichier_sur(src["nom"], 12).upper(), nom=src["nom"])

                def detail_atexo(a, p=p, src=src):
                    p.detail_consultation(a)
                    a.detail.update(plateforme=src["nom"], base=src["base"])
                for avis in p.consultations_en_cours():
                    stats["sites_vus"] = stats.get("sites_vus", 0) + 1
                    traiter(avis, detail_atexo)
            else:
                p = Portail(params, nom=src["nom"])
                for avis in sites.lire_page(p, src, debut):
                    stats["sites_vus"] = stats.get("sites_vus", 0) + 1
                    if avis.date_limite is None:
                        if pertinence(avis.en_dict(), mc)["score"] < seuil:
                            continue
                        avis.date_limite = sites.date_depuis_documents(p, avis)
                        if avis.date_limite is None:
                            log.info("    %s : échéance introuvable, ignoré — %s", src["nom"], avis.objet[:80])
                            continue
                    traiter(avis, lambda a: None)
        except Exception as e:
            log.error("Source %s en échec : %s", src.get("nom"), e)
        base.valider()

    log.info("2/4 Téléchargement des dossiers…")
    identite = {**params.get("telechargement_dce", {}), **charger_identite()}
    seuil_dl = identite.get("pertinence_minimale", 40)
    for row in base.tous("pertinence>=? AND date_limite>=?", (seuil_dl, debut.isoformat())):
        a = _ligne_vers_avis(row)
        if a["detail"].get("annule"):
            continue
        dossier = _dossier(a["cle"])
        dossier.mkdir(parents=True, exist_ok=True)
        lisezmoi = dossier / "_LISEZMOI.txt"
        if not lisezmoi.exists():
            lisezmoi.write_text("Déposez ici les fichiers du dossier de consultation (ZIP, PDF, DOCX) téléchargés depuis le portail,\n"
                                f"puis, dans l'application Veille LAMEMO, cliquez « Ré-analyser les dossiers déposés ».\nPortail : {a['url']}\n", encoding="utf-8")
        avis = Avis(**{k: a[k] for k in ("cle", "source", "reference", "objet", "acheteur", "procedure", "categorie", "lieu",
                                         "estimation", "caution", "url", "ref_consultation", "org")}, detail=a["detail"])
        fichiers_presents = [p for p in dossier.iterdir() if p.is_file() and not p.name.startswith("_")]
        sur_portail = a["source"] in ("AO", "BDC") and not a["detail"].get("base")
        if sur_portail and stats.get("portail_ferme"):
            continue
        try:
            _telecharger(a, row, avis, dossier, fichiers_presents, portail, params, identite, base, args, debut, stats)
        except PortailFerme as e:
            portail_ferme(e)
        except Exception as e:
            log.warning("Téléchargement impossible pour %s : %s", a["cle"], e)
            if not fichiers_presents:
                base.maj(a["cle"], statut_dce="récupération manuelle (échec du téléchargement automatique)", message_dce=str(e)[:300])
    base.valider()


def _telecharger(a, row, avis, dossier, fichiers_presents, portail, params, identite, base, args, debut, stats):
    """Téléchargement du dossier d'un marché selon sa source (site acheteur, portail, bon de commande)."""
    if a["source"] == "SITE":
        if fichiers_presents or args.sans_telechargement:
            return
        statut, fichiers, message = sites.telecharger_documents(portail, avis, dossier)
        base.maj(a["cle"], statut_dce={"ok": f"documents téléchargés le {debut:%d/%m/%Y} (site de l'acheteur)", "aucun": "aucun document lié — voir la page de l'acheteur"}.get(statut, "récupération manuelle"),
                 message_dce=message)
        return
    if a["source"] == "AO":
        libelle = a["detail"].get("dce_libelle", "")
        if not a["detail"].get("dce_disponible"):
            base.maj(a["cle"], statut_dce="aucun DCE publié sur le portail")
            return
        deja = row["dce_libelle_telecharge"]
        if deja and deja == libelle and fichiers_presents:
            return
        if deja and deja != libelle:
            base.evenement(a["cle"], "modification", f"Dossier de consultation modifié sur le portail : « {deja} » → « {libelle} »", debut)
        if args.sans_telechargement:
            return
        plateforme = Portail(params, base=a["detail"]["base"], nom=a["detail"].get("plateforme", "")) if a["detail"].get("base") else portail
        statut, fichiers, message = plateforme.telecharger_dce(avis, dossier, identite)
        if statut == "ok":
            base.maj(a["cle"], statut_dce=f"téléchargé le {debut:%d/%m/%Y}", dce_libelle_telecharge=libelle, message_dce=message)
            stats["dce_telecharges"] = stats.get("dce_telecharges", 0) + 1
        elif fichiers_presents:
            base.maj(a["cle"], statut_dce="déposé manuellement" + (" — le portail signale une nouvelle version" if deja and deja != libelle else ""),
                     message_dce=message)
        else:
            base.maj(a["cle"], statut_dce="récupération manuelle" + (" (échec du téléchargement automatique)" if statut == "echec" else ""),
                     message_dce=message)
            stats["dce_manuels"] = stats.get("dce_manuels", 0) + 1
    else:
        if fichiers_presents or args.sans_telechargement:
            return
        statut, fichiers, message = portail.telecharger_pieces_bdc(avis, dossier)
        base.maj(a["cle"], statut_dce={"ok": f"pièces jointes téléchargées le {debut:%d/%m/%Y}", "aucun": "aucune pièce jointe publiée"}.get(statut, "récupération manuelle"),
                 message_dce=message)


def analyser_et_exporter(base: Base, params: dict, mc: MotsCles, debut: datetime, stats: dict, hebdo: bool) -> str:
    entites = cap.charger_entites()
    if entites:
        entites[0]["_identite_manquante"] = identite_manquante()
    regles = (charger_yaml(CONFIG / "regles_reglementaires.yaml") or {}).get("regles", [])
    seuil = params.get("filtres", {}).get("pertinence_detail", 15)
    log.info("3/4 Analyse des dossiers et classement…")
    resultats = []
    for row in base.tous("pertinence>=? AND date_limite>=?", (seuil, debut.isoformat())):
        a = _ligne_vers_avis(row)
        if a["detail"].get("annule"):
            continue
        dossier = _dossier(a["cle"])
        documents, texte = [], ""
        if dossier.exists() and any(p.is_file() and not p.name.startswith("_") for p in dossier.rglob("*")):
            prep = docs.preparer_dossier(dossier)
            documents = prep["documents"]
            texte = "\n".join(p for d in documents for p in (d.get("pages") or []))
            if prep["messages"]:
                log.info("    %s : %s", a["cle"], "; ".join(prep["messages"]))
            if not row["statut_dce"] or row["statut_dce"].startswith("récupération manuelle"):
                base.maj(a["cle"], statut_dce="déposé manuellement")
                row = base.lire(a["cle"])
        portail_infos = dict(a["detail"])
        if a["source"] == "BDC" and a["detail"].get("texte_page"):
            # La page du bon de commande sert de document (articles, spécifications).
            documents = documents + [{"nom": "Page du bon de commande (portail)", "chemin": "", "type": "Avis",
                                      "pages": [a["detail"]["texte_page"]], "statut": "ok"}]
        analyse = extraction.analyser(documents, portail_infos, a["objet"])
        pert = pertinence(a, mc, texte)
        res = classer(a, analyse, pert, entites, params, debut)
        evts = base.c.execute("SELECT * FROM evenements WHERE cle=? ORDER BY date DESC", (a["cle"],)).fetchall()
        minuit = debut.replace(hour=0, minute=0, second=0).isoformat(timespec="seconds")
        du_jour = [ev for ev in evts if ev["date"] >= minuit]      # la synthèse couvre toute la journée
        nouveaute = ("Nouveau" if any(ev["type"] == "nouveau" for ev in du_jour)
                     else "Modifié : " + du_jour[0]["details"][:120] if any(ev["type"] == "modification" for ev in du_jour) else "")
        cle_fiche = f"fiches/{a['cle']}.html"
        r = {
            "avis": a, "analyse": analyse, "pertinence": pert, "classement": res,
            "domaines_lib": [pertinence_lib(d) for d in pert["domaines"][:3]],
            "statut_dce": row["statut_dce"] or ("non téléchargé (pertinence sous le seuil)" if a["source"] == "AO" else "—"),
            "nouveaute": nouveaute, "fiche_rel_sorties": cle_fiche,
            "dossier_local": str(dossier.relative_to(RACINE)).replace("\\", "/"),
            "groupement_resume": " / ".join(f"{p['point']} : {p['conclusion']}" for p in analyse["groupement"][:2]),
            "sous_traitance_resume": " / ".join(f"{p['point']} : {p['conclusion']}" for p in analyse["sous_traitance"][:2]),
        }
        r["actions"] = actions(a, analyse, res, r["dossier_local"])
        r["checklist"] = checklist(a, analyse, res, entites)
        resultats.append(r)
        base.maj(a["cle"], analyse_json=json.dumps({"categorie": res["categorie"], "motifs": res["motifs"]}, ensure_ascii=False),
                 date_analyse=debut.isoformat(timespec="seconds"), categorie_resultat=res["categorie"])
        export.fiche(r, regles, evts, SORTIES / cle_fiche)
    base.valider()

    log.info("4/4 Export…")
    SORTIES.mkdir(parents=True, exist_ok=True)
    nom_xlsx = SORTIES / f"Veille_LAMEMO_{debut:%Y-%m-%d}.xlsx"
    evenements = [dict(ev) for ev in base.c.execute("SELECT * FROM evenements ORDER BY date DESC LIMIT 2000").fetchall()]
    try:
        export.excel(resultats, evenements, entites, nom_xlsx)
    except PermissionError:
        nom_xlsx = SORTIES / f"Veille_LAMEMO_{debut:%Y-%m-%d_%H%M}.xlsx"
        log.warning("Le classeur du jour est ouvert dans Excel : export vers %s", nom_xlsx.name)
        export.excel(resultats, evenements, entites, nom_xlsx)
    synthese = SORTIES / f"synthese_{debut:%Y-%m-%d}.html"
    if not stats.get("consultations_vues"):
        # Ré-analyse sans collecte : reprendre les compteurs de la dernière collecte du jour.
        for row in base.c.execute("SELECT stats_json FROM executions WHERE stats_json IS NOT NULL AND debut>=? ORDER BY id DESC",
                                  (debut.replace(hour=0, minute=0, second=0).isoformat(),)):
            anciens = json.loads(row[0])
            if anciens.get("consultations_vues"):
                stats.update({k: v for k, v in anciens.items() if k != "retenus"})
                break
    stats["retenus"] = len(resultats)
    texte = export.synthese_quotidienne(resultats, evenements, stats, params, synthese)
    export.index(resultats, SORTIES / "index.html", nom_xlsx, synthese)
    export.donnees_application(resultats, stats, debut, nom_xlsx, synthese, SORTIES)
    if hebdo or debut.weekday() == params.get("synthese", {}).get("jour_recap_hebdomadaire", 0):
        recap = SORTIES / f"recap_hebdo_{debut:%Y-S%V}.html"
        export.recap_hebdomadaire(base, resultats, recap)
        log.info("Récapitulatif hebdomadaire : %s", recap.name)
    log.info("Classeur : %s", nom_xlsx)
    return texte


def main(argv=None):
    ap = argparse.ArgumentParser(prog="veille", description="Veille des marchés publics marocains pour LAMEMO")
    ap.add_argument("commande", nargs="?", default="veille", choices=["veille", "analyser", "hebdo", "identite", "interface"])
    ap.add_argument("--max-pages", type=int, default=None, help="limiter le nombre de pages parcourues (essai)")
    ap.add_argument("--sans-bdc", action="store_true", help="ne pas parcourir les bons de commande")
    ap.add_argument("--sans-sites", action="store_true", help="ne pas parcourir les sites des acheteurs")
    ap.add_argument("--sans-telechargement", action="store_true", help="ne télécharger aucun document")
    ap.add_argument("--verbeux", action="store_true")
    args = ap.parse_args(argv)

    if args.commande == "interface":
        from .interface import demarrer
        return demarrer()
    if args.commande == "identite":
        saisir_identite()
        return 0
    manque = identite_manquante()
    if manque:
        if sys.stdin.isatty():
            print("L'identité de l'entreprise n'est pas renseignée (" + ", ".join(manque) + ").")
            if input("La saisir maintenant ? (o/n) ").strip().lower().startswith("o"):
                saisir_identite()
        else:
            print("Identité de l'entreprise à compléter : ouvrez l'application Veille LAMEMO → Réglages (" + ", ".join(manque) + ").")
    debut = datetime.now().replace(microsecond=0)
    configurer_journal(DONNEES / "journaux" / f"veille_{debut:%Y-%m-%d}.log", args.verbeux)
    params = charger_parametres()
    mc = MotsCles()
    initialiser_libelles(mc)
    base = Base(DONNEES / "veille.db")
    stats: dict = {}
    ident = base.debut_execution(debut)
    try:
        if args.commande == "veille":
            collecter(base, params, mc, args, debut, stats)
        texte = analyser_et_exporter(base, params, mc, debut, stats, hebdo=args.commande == "hebdo")
        base.fin_execution(ident, stats)
        base.valider()
        print("\n" + texte)
        print(f"\nRésultats : {SORTIES / 'index.html'}")
    except KeyboardInterrupt:
        log.warning("Interrompu.")
        base.valider()
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
