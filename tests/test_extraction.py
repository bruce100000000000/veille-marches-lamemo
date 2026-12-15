"""Tests de l'extraction sur un règlement de consultation fictif (formulations usuelles).
Lancer : python -m pytest tests  (ou python tests/test_extraction.py)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from veille import extraction  # noqa: E402
from veille.util import parser_date  # noqa: E402

RC_P1 = """ARTICLE 4 : CONDITIONS REQUISES DES CONCURRENTS
Conformément aux dispositions du décret relatif aux marchés publics, les concurrents peuvent soumissionner
individuellement ou en groupement conjoint ou solidaire.
Le mandataire du groupement doit être solidaire de chacun des membres du groupement pour ses obligations contractuelles.
Chaque membre du groupement doit justifier de l'agrément dans le domaine D19 pour les prestations qui le concernent.
Le dossier du groupement doit comporter une copie légalisée de la convention constitutive du groupement
précisant la répartition des prestations entre les membres.
"""
RC_P2 = """ARTICLE 6 : DOSSIER TECHNIQUE
Le concurrent doit justifier d'au moins deux (02) attestations de références similaires délivrées par les maîtres d'ouvrage.
Le concurrent doit justifier d'un chiffre d'affaires moyen des trois dernières années supérieur ou égal à 1 000 000,00 DH.
Chef de projet : ingénieur d'état en environnement justifiant d'une expérience minimale de 10 ans dans les études d'impact.
La visite des lieux est obligatoire et aura lieu le 12/01/2027 à 10h00 ; l'attestation de visite doit être jointe sous peine de rejet de l'offre.
"""
RC_P3 = """ARTICLE 9 : SOUS-TRAITANCE
La sous-traitance ne peut excéder cinquante pour cent (50%) du montant du marché ni porter sur le lot principal.
Le titulaire doit notifier au maître d'ouvrage la nature des prestations qu'il envisage de sous-traiter ainsi que l'identité des sous-traitants.
ARTICLE 12 : CRITÈRES D'ÉVALUATION DES OFFRES
Les offres techniques seront notées sur 100 points. La note technique minimale est fixée à 70 points ; toute offre n'atteignant pas cette note sera éliminée.
"""


def _analyse():
    docs = [{"nom": "RC.pdf", "type": "RC", "statut": "ok", "pages": [RC_P1, RC_P2, RC_P3]}]
    return extraction.analyser(docs, {"agrements": "D19- Etudes d'impact sur l'environnement"}, "EIES")


def _point(points, nom):
    return next(p for p in points if p["point"] == nom)


def test_groupement():
    an = _analyse()
    g = an["groupement"]
    assert _point(g, "Autorisation")["conclusion"] == "Autorisé"
    assert "conjoint" in _point(g, "Forme")["conclusion"] and "solidaire" in _point(g, "Forme")["conclusion"]
    assert _point(g, "Conditions du mandataire")["citations"][0]["page"] == "p. 1"
    capa = _point(g, "Prise en compte des références, agréments et capacités")
    assert "pour sa part" in capa["conclusion"] or "chaque membre" in capa["conclusion"]
    assert _point(g, "Documents de constitution et répartition des prestations")["citations"]


def test_sous_traitance():
    st = _analyse()["sous_traitance"]
    assert _point(st, "Autorisation")["conclusion"].startswith("Autorisée")
    assert "50" in _point(st, "Limites et prestations exclues")["conclusion"]
    assert _point(st, "Déclaration et acceptation du sous-traitant")["conclusion"].startswith("Trouvé")
    assert _point(st, "Prise en compte des capacités du sous-traitant")["conclusion"].startswith("À vérifier")


def test_exigences():
    an = _analyse()
    types = {e["type"]: e for e in an["exigences"]}
    assert types["agrement"]["codes"] == ["D19"]
    assert types["agrement"]["qui"] == "Chaque membre du groupement"
    assert types["references"]["minimum"] == 2
    assert types["ca"]["minimum"] == 1_000_000
    assert types["expert"]["annees"] == 10
    assert types["visite"]["obligatoire"] is True
    assert types["note_minimale"]["valeur"] == ["70"]


def test_rien_inventer():
    docs = [{"nom": "CPS.pdf", "type": "CPS", "statut": "ok", "pages": ["Le présent marché a pour objet la réalisation d'une étude."]}]
    an = extraction.analyser(docs, {}, "étude")
    assert all(p["conclusion"].startswith("À vérifier") for p in an["groupement"])
    assert all(p["conclusion"].startswith("À vérifier") for p in an["sous_traitance"])


def test_dates():
    assert parser_date("Lun 22 Mar 2027 10:00").isoformat() == "2027-03-22T10:00:00"
    assert parser_date("22 déc. 2026 à 12:00").isoformat() == "2026-12-22T12:00:00"
    assert parser_date("Jeu 04 Fév 2027 10:00").month == 2





# ------------------------------------------------------------------ classement de bout en bout
def _entites(avec_d19=True):
    lamemo = {"entite": "LAMEMO", "type": "candidat", "fiche_complete": True, "domaines": ["environnement"],
              "agrements": [{"code": "D19", "statut": "documente", "valide_jusqu_au": "2028-01-01"}] if avec_d19 else [],
              "references": [{"intitule": f"EIES {i}", "domaines": ["environnement"], "statut": "documente"} for i in range(3)],
              "experts": [{"profil": "Chef de projet environnement", "mots_cles": ["chef de projet"], "experience_ans": 12,
                           "disponibilite": "disponible", "statut": "documente"}],
              "finances": {"chiffre_affaires_moyen_dh": 2_000_000, "statut": "documente"}}
    partenaire = {"entite": "BET Partenaire", "type": "partenaire", "fiche_complete": True, "domaines": ["environnement"],
                  "agrements": [{"code": "D19", "statut": "documente", "valide_jusqu_au": "2028-01-01"}]}
    return [lamemo, partenaire]


def _classer(entites):
    from datetime import datetime
    from veille.classement import MotsCles, classer, pertinence
    avis = {"cle": "AO-1", "source": "AO", "objet": "Réalisation de l'étude d'impact sur l'environnement et du PGES",
            "categorie": "Services", "procedure": "Appel d'offres ouvert", "date_limite": "2027-02-15T10:00:00",
            "caution": 10000, "estimation": 800000, "detail": {"agrements": "D19- Etudes d'impact sur l'environnement"}}
    mc = MotsCles()
    an = _analyse()
    p = pertinence(avis, mc)
    params = {"filtres": {"pertinence_minimale": 30, "jours_minimum_avant_echeance": 3, "pertinence_forte": 60}, "charge": {}}
    return p, classer(avis, an, p, entites, params, datetime(2026, 12, 15))


def test_classement_prioritaire():
    p, res = _classer(_entites(True))
    assert p["score"] >= 60
    assert res["categorie"] == "Prioritaire", res["motifs"]


def test_classement_partenaire():
    _, res = _classer(_entites(False))
    assert res["categorie"] == "Accessible avec partenaire", res["motifs"]
    assert "BET Partenaire" in res["partenaires"]
    assert res["montage"].startswith("Groupement")


def test_condition_eliminatoire_ecarte():
    ent = _entites(False)[:1]          # sans partenaire, agrément manquant, fiche complète
    _, res = _classer(ent)
    assert res["categorie"] == "À écarter" and res["bloquants"]



def test_detection_modifications(tmp=None):
    import tempfile
    from datetime import datetime
    from veille.store import Base
    with tempfile.TemporaryDirectory() as d:
        b = Base(Path(d) / "t.db")
        a = {"cle": "AO-9", "source": "AO", "reference": "1/2027", "objet": "EIES", "acheteur": "X", "procedure": "AOO",
             "categorie": "Services", "lieu": "Rabat", "estimation": 1.0, "caution": 1.0, "date_limite": "2027-01-10T10:00:00",
             "date_publication": None, "url": "u", "ref_consultation": "9", "org": "o", "detail": {"dce_libelle": "DCE - 1 Mo"}}
        assert b.enregistrer(a, "f1", "d1", datetime(2026, 12, 15)) == "nouveau"
        assert b.enregistrer(a, "f1", "d1", datetime(2026, 12, 16)) == "inchange"
        a2 = dict(a, date_limite="2027-01-20T10:00:00", detail={"dce_libelle": "DCE - 2 Mo"})
        assert b.enregistrer(a2, "f2", "d2", datetime(2026, 12, 17)) == "modifie"
        ev = b.evenements_depuis(datetime(2026, 12, 17))[0]
        assert "date_limite" in ev["details"] and "dce_libelle" in ev["details"]
        b.c.close()


if __name__ == "__main__":
    for nom, f in list(globals().items()):
        if nom.startswith("test_"):
            f(); print("OK", nom)
