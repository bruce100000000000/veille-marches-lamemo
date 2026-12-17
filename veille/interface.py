"""Application locale de la veille : python -m veille interface (ou « Veille LAMEMO.cmd »).

Un petit serveur HTTP, accessible uniquement depuis ce poste (127.0.0.1), sert une page unique :
tableau de bord, liste des marchés, dépôt des DCE, réglages (identité, compte du portail, veille quotidienne,
mots-clés). Il lance la veille dans un processus séparé et en affiche la progression.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import urlopen

import yaml

from .util import (CHAMPS_IDENTITE, CONFIG, DONNEES, RACINE, SORTIES, _valide, charger_identifiants, charger_identite,
                   charger_parametres, charger_yaml, enregistrer_identifiants, enregistrer_identite, etat_connexion,
                   identite_manquante)

PORT = 8765
JETON = secrets.token_urlsafe(24)
NOM_TACHE = "Veille marches LAMEMO"
SCRIPT_TACHE = RACINE / "outils" / "Veille_planifiee.cmd"
FICHIER_PREFS = DONNEES / "interface.json"
DOSSIERS = DONNEES / "dossiers"
TAILLE_MAX_DEPOT = 300 * 1024 * 1024
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _prefs() -> dict:
    try:
        return json.loads(FICHIER_PREFS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _maj_prefs(**kw) -> None:
    p = _prefs()
    p.update(kw)
    FICHIER_PREFS.parent.mkdir(parents=True, exist_ok=True)
    FICHIER_PREFS.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")


def _lire_json(chemin: Path, defaut):
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


# ------------------------------------------------------------------ exécution de la veille

class Execution:
    """Une seule veille à la fois, lancée dans un processus séparé."""

    LIBELLES = {"veille": "Veille complète", "rapide": "Essai rapide", "analyser": "Ré-analyse des dossiers déposés"}
    ETAPES = ["Collecte des marchés", "Téléchargement des dossiers", "Analyse et classement", "Export des résultats"]

    def __init__(self):
        self.verrou = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.lignes: deque[str] = deque(maxlen=400)
        self.type = ""
        self.debut = self.fin = None
        self.code: int | None = None

    def en_cours(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def lancer(self, type_: str) -> str | None:
        with self.verrou:
            if self.en_cours():
                return "Une veille est déjà en cours."
            args = {"veille": ["veille"], "rapide": ["veille", "--max-pages", "2"], "analyser": ["analyser"]}.get(type_)
            if not args:
                return "Commande inconnue."
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            self.lignes.clear()
            self.type, self.debut, self.fin, self.code = type_, datetime.now(), None, None
            self.proc = subprocess.Popen([sys.executable, "-m", "veille", *args], cwd=RACINE, env=env,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         creationflags=SANS_FENETRE)
            threading.Thread(target=self._lire, args=(self.proc,), daemon=True).start()
        return None

    def _lire(self, proc: subprocess.Popen):
        for brut in proc.stdout:
            ligne = brut.decode("utf-8", "replace").rstrip()
            if ligne:
                self.lignes.append(ligne)
        proc.wait()
        self.code, self.fin = proc.returncode, datetime.now()

    def arreter(self) -> None:
        if self.en_cours():
            self.proc.terminate()
            self.lignes.append("Veille arrêtée à la demande de l'utilisateur.")

    def _progression(self) -> tuple[int, str]:
        etape, frac, texte = 0, 0.0, "Démarrage…"
        poids = [0.70, 0.15, 0.10, 0.05]
        for l in self.lignes:
            m = re.search(r"\b([1-4])/4\b", l)
            if m and ("Collecte" in l or "Téléchargement" in l or "Analyse" in l or "Export" in l):
                etape, frac = int(m.group(1)), 0.0
                texte = self.ETAPES[etape - 1]
            if etape == 1:
                m = re.search(r"page (\d+)/(\d+)", l)
                if m and "consultations" in l and "MASEN" not in l:
                    frac = 0.6 * int(m.group(1)) / max(1, int(m.group(2)))
                    texte = f"Consultations du portail : page {m.group(1)} sur {m.group(2)}"
                m = re.search(r"bons de commande (\w+), page (\d+)", l)
                if m:
                    frac = max(frac, 0.6 + 0.3 * min(1, int(m.group(2)) / 80))
                    texte = f"Bons de commande ({m.group(1)}) : page {m.group(2)}"
                if "Sites officiels" in l:
                    frac, texte = max(frac, 0.92), "Sites des acheteurs"
        if etape == 0:
            return 1, texte
        fait = sum(poids[:etape - 1]) + poids[etape - 1] * frac
        return int(100 * fait), texte

    def etat(self) -> dict:
        en_cours = self.en_cours()
        pct, texte = self._progression() if (en_cours or self.lignes) else (0, "")
        lignes = list(self.lignes)
        erreurs = [l for l in lignes if " ERROR " in l or "Traceback" in l]
        return {
            "en_cours": en_cours, "type": self.LIBELLES.get(self.type, ""), "progression": 100 if (not en_cours and self.code == 0) else pct,
            "etape": texte, "debut": self.debut.strftime("%H:%M") if self.debut else "",
            "fin": self.fin.strftime("%d/%m/%Y %H:%M") if self.fin else "", "code": self.code,
            "lignes": [re.sub(r"^\d\d:\d\d:\d\d (INFO|WARNING|ERROR)\s+", "", l) for l in lignes[-80:]],
            "erreurs": [re.sub(r"^\d\d:\d\d:\d\d ERROR\s+", "", l) for l in erreurs[-3:]],
        }


EXECUTION = Execution()


# ------------------------------------------------------------------ état du portail (mis en cache)

class EtatPortail:
    def __init__(self):
        self.valeur = {"etat": "inconnu", "message": "Vérification du portail…", "heure": ""}
        self.horodatage = 0.0
        self.verrou = threading.Lock()

    def lire(self, forcer: bool = False) -> dict:
        if forcer or time.time() - self.horodatage > 120:
            if self.verrou.acquire(blocking=False):
                threading.Thread(target=self._verifier, daemon=True).start()
        return self.valeur

    def _verifier(self):
        try:
            from .portail_ma import verifier_portail
            etat, message = verifier_portail()
            self.valeur = {"etat": etat, "message": message, "heure": datetime.now().strftime("%H:%M")}
            self.horodatage = time.time()
        finally:
            self.verrou.release()


PORTAIL = EtatPortail()


# ------------------------------------------------------------------ tâche planifiée Windows

def _schtasks(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, creationflags=SANS_FENETRE)


def etat_tache() -> dict:
    if os.name != "nt":
        return {"disponible": False, "active": False, "heure": ""}
    r = _schtasks("/Query", "/TN", NOM_TACHE, "/FO", "CSV", "/NH")
    if r.returncode != 0:
        return {"disponible": True, "active": False, "heure": _prefs().get("heure_tache", "09:00")}
    heure = _prefs().get("heure_tache", "")
    if not heure:
        sortie = r.stdout.decode("utf-8", "ignore") or r.stdout.decode("cp1252", "ignore")
        m = re.search(r"(\d{1,2}):(\d{2}):\d{2}\s*(AM|PM)?", sortie)
        if m:
            h = int(m.group(1)) % 12 + (12 if m.group(3) == "PM" else 0) if m.group(3) else int(m.group(1))
            heure = f"{h:02d}:{m.group(2)}"
    heure = heure or "09:00"
    # Tâche créée par une ancienne version (script déplacé dans outils\ ou dossier déplacé) : on la remet à jour.
    detail = _schtasks("/Query", "/TN", NOM_TACHE, "/V", "/FO", "LIST").stdout.decode("cp1252", "ignore")
    if str(SCRIPT_TACHE).lower() not in detail.lower():
        regler_tache(True, heure)
    return {"disponible": True, "active": True, "heure": heure}


def regler_tache(active: bool, heure: str) -> str:
    if os.name != "nt":
        return "La planification automatique n'est disponible que sous Windows."
    if not active:
        _schtasks("/Delete", "/TN", NOM_TACHE, "/F")
        return ""
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", heure or ""):
        return "Heure invalide (format HH:MM)."
    r = _schtasks("/Create", "/TN", NOM_TACHE, "/SC", "DAILY", "/ST", heure, "/F", "/TR", f'"{SCRIPT_TACHE}"')
    if r.returncode != 0:
        return "Windows a refusé la création de la tâche : " + (r.stderr or r.stdout).decode("cp1252", "ignore").strip()[:200]
    _maj_prefs(heure_tache=heure)
    return ""


# ------------------------------------------------------------------ réglages

def _ecrire_mode_dce(auto: bool) -> None:
    chemin = CONFIG / "parametres.yaml"
    texte = chemin.read_text(encoding="utf-8")
    nouveau, n = re.subn(r"(?m)^(\s+mode:\s*)(desactive|compte)\b", r"\g<1>" + ("compte" if auto else "desactive"), texte, count=1)
    if n != 1:
        raise ValueError("Ligne « mode: » introuvable dans config/parametres.yaml")
    chemin.write_text(nouveau, encoding="utf-8")


def etat_compte() -> dict:
    login, mdp = charger_identifiants()
    test = etat_connexion(login, mdp) if login and mdp else {}
    mode = (charger_parametres().get("telechargement_dce") or {}).get("mode", "desactive")
    return {"login": login, "mot_de_passe_enregistre": bool(mdp), "auto": mode == "compte",
            "test": test.get("resultat", ""), "date_test": test.get("date", "")}


TEST_COMPTE = {"en_cours": False, "message": ""}


def tester_compte() -> None:
    TEST_COMPTE.update(en_cours=True, message="Test en cours…")
    try:
        from .portail_ma import Portail, PortailFerme, verifier_portail
        etat, message = verifier_portail()
        if etat != "ouvert":
            TEST_COMPTE["message"] = message
            return
        ok, message = Portail(charger_parametres()).connexion()
        TEST_COMPTE["message"] = "Connexion réussie : les DCE peuvent être téléchargés automatiquement." if ok else message
    except PortailFerme as e:
        TEST_COMPTE["message"] = str(e)
    except Exception as e:
        TEST_COMPTE["message"] = f"Test impossible : {e}"
    finally:
        TEST_COMPTE["en_cours"] = False


LISTES_MOTS_CLES = [("missions_pertinentes", "Missions qui rendent un marché intéressant (même s'il s'agit de travaux)"),
                    ("non_prioritaires", "Indices de travaux, fournitures ou exploitation (non prioritaires)"),
                    ("exclusions", "Exclusions : le marché est toujours écarté")]


def lire_mots_cles() -> dict:
    mc = charger_yaml(CONFIG / "mots_cles.yaml")
    return {
        "domaines": [{"cle": k, "libelle": v.get("libelle", k), "mots": v.get("mots_cles") or []} for k, v in mc.get("domaines", {}).items()],
        "listes": [{"cle": k, "libelle": lib, "mots": mc.get(k) or []} for k, lib in LISTES_MOTS_CLES],
    }


def _remplacer_liste(lignes: list[str], debut: int, retrait: int, mots: list[str]) -> None:
    """Remplace les éléments « - … » qui suivent la ligne debut (commentaires de la liste compris).
    Une liste vide est écrite « cle: [] » pour rester une liste."""
    lignes[debut] = re.sub(r"\s*\[\]\s*$", "", lignes[debut].rstrip()) + ("" if mots else " []")
    fin = debut + 1
    while fin < len(lignes):
        l = lignes[fin]
        if re.match(r"^\s{%d,}(-|#)" % retrait, l) and (len(l) - len(l.lstrip())) >= retrait:
            fin += 1
        else:
            break
    lignes[debut + 1:fin] = [" " * retrait + "- " + json.dumps(m, ensure_ascii=False) for m in mots]


def enregistrer_mots_cles(donnees: dict) -> str:
    chemin = CONFIG / "mots_cles.yaml"
    texte = chemin.read_text(encoding="utf-8")
    lignes = texte.split("\n")

    def propres(mots) -> list[str]:
        vus, res = set(), []
        for m in mots or []:
            m = re.sub(r"\s+", " ", str(m)).strip().strip('"')
            if m and m.lower() not in vus:
                vus.add(m.lower())
                res.append(m)
        return res

    for d in donnees.get("domaines", []):
        i = next((k for k, l in enumerate(lignes) if re.match(r"^  %s:\s*$" % re.escape(d["cle"]), l)), None)
        if i is None:
            return f"Domaine introuvable : {d['cle']}"
        j = next((k for k in range(i + 1, len(lignes)) if re.match(r"^    mots_cles:\s*(\[\])?\s*$", lignes[k])), None)
        if j is None:
            return f"Liste de mots-clés introuvable pour {d['cle']}"
        _remplacer_liste(lignes, j, 6, propres(d.get("mots")))
    for l_ in donnees.get("listes", []):
        if l_["cle"] not in dict(LISTES_MOTS_CLES):
            continue
        i = next((k for k, l in enumerate(lignes) if re.match(r"^%s:\s*(\[\])?\s*$" % l_["cle"], l)), None)
        if i is None:
            return f"Liste introuvable : {l_['cle']}"
        _remplacer_liste(lignes, i, 2, propres(l_.get("mots")))
    nouveau = "\n".join(lignes)
    try:
        verif = yaml.safe_load(nouveau)
        assert isinstance(verif.get("domaines"), dict)
    except Exception as e:
        return f"Modification refusée (fichier invalide) : {e}"
    sauvegarde = chemin.with_suffix(".yaml.bak")
    if not sauvegarde.exists():
        sauvegarde.write_text(texte, encoding="utf-8")
    chemin.write_text(nouveau, encoding="utf-8")
    return ""


# ------------------------------------------------------------------ marchés et dossiers

def _dossier_marche(cle: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", cle or ""):
        return None
    d = (DOSSIERS / cle).resolve()
    return d if d.parent == DOSSIERS.resolve() else None


def _fichiers_deposes(cle: str) -> list[str]:
    d = _dossier_marche(cle)
    if not d or not d.exists():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_file() and not p.name.startswith("_"))


def _ouvrir(chemin: Path) -> None:
    if os.name == "nt":
        os.startfile(str(chemin))          # noqa: S606 — chemin construit par l'application
    else:
        subprocess.Popen(["xdg-open", str(chemin)])


def etat_general() -> dict:
    derniere = _lire_json(SORTIES / "derniere_veille.json", {})
    marches = _lire_json(SORTIES / "resultats.json", [])
    suivis = [m for m in marches if m["categorie"] != "À écarter"]
    return {
        "portail": PORTAIL.lire(),
        "execution": EXECUTION.etat(),
        "derniere": derniere,
        "resume": {
            "nouveaux": sum(1 for m in suivis if (m.get("nouveaute") or "").startswith("Nouveau")),
            "proches": sum(1 for m in suivis if m.get("jours") is not None and m["jours"] <= 7),
            "dce_manquants": sum(1 for m in suivis if (m.get("dce") or "").startswith("récupération manuelle")),
        },
        "identite_manquante": identite_manquante(),
        "compte": etat_compte(),
        "tache": etat_tache(),
    }


# ------------------------------------------------------------------ serveur HTTP

class Gestionnaire(BaseHTTPRequestHandler):
    server_version = "VeilleLAMEMO"

    def log_message(self, *args):          # pas de journal console pour chaque requête
        pass

    # -- sécurité : uniquement ce poste, et jeton pour toute modification
    def _hote_autorise(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _envoyer(self, code: int, corps: bytes, type_: str = "application/json; charset=utf-8", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corps)

    def _json(self, obj, code: int = 200):
        self._envoyer(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))

    def _corps_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            raise ValueError("requête trop volumineuse")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if not self._hote_autorise():
            return self._envoyer(403, b"Acces refuse", "text/plain")
        url = urlparse(self.path)
        chemin = url.path
        if chemin in ("/", "/index.html"):
            page = (Path(__file__).parent / "interface.html").read_text(encoding="utf-8").replace("__JETON__", JETON)
            return self._envoyer(200, page.encode("utf-8"), "text/html; charset=utf-8",
                                 {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                             "script-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"})
        if chemin == "/api/ping":
            return self._json({"app": "veille-lamemo"})
        if chemin == "/api/etat":
            return self._json(etat_general())
        if chemin == "/api/marches":
            marches = _lire_json(SORTIES / "resultats.json", [])
            for m in marches:
                m["fichiers"] = _fichiers_deposes(m["cle"])
            return self._json(marches)
        if chemin == "/api/reglages":
            ident = charger_identite()
            return self._json({"identite": [{"cle": k, "libelle": lib, "valeur": str(ident.get(k) or "")} for k, lib in CHAMPS_IDENTITE],
                               "compte": etat_compte(), "test_compte": TEST_COMPTE, "tache": etat_tache(),
                               "mots_cles": lire_mots_cles()})
        if chemin == "/api/test-compte":
            return self._json({**TEST_COMPTE, "compte": etat_compte()})
        if chemin.startswith("/sorties/"):
            return self._fichier_sorties(unquote(chemin[len("/sorties/"):]))
        return self._envoyer(404, b"Introuvable", "text/plain")

    def _fichier_sorties(self, rel: str):
        cible = (SORTIES / rel).resolve()
        racine = SORTIES.resolve()
        if racine not in cible.parents or not cible.is_file():
            return self._envoyer(404, b"Introuvable", "text/plain")
        type_ = mimetypes.guess_type(cible.name)[0] or "application/octet-stream"
        if type_.startswith("text/"):
            type_ += "; charset=utf-8"
        extra = {}
        if cible.suffix.lower() == ".xlsx":
            extra["Content-Disposition"] = f'attachment; filename="{cible.name}"'
        return self._envoyer(200, cible.read_bytes(), type_, extra)

    def do_POST(self):
        if not self._hote_autorise() or not secrets.compare_digest(self.headers.get("X-Jeton", ""), JETON):
            return self._envoyer(403, b"Acces refuse", "text/plain")
        url = urlparse(self.path)
        try:
            if url.path == "/api/deposer":
                return self._deposer(parse_qs(url.query))
            d = self._corps_json()
            return self._action(url.path, d)
        except Exception as e:                     # l'erreur est montrée à l'utilisateur, l'application continue
            return self._json({"erreur": str(e)}, 400)

    def _action(self, chemin: str, d: dict):
        if chemin == "/api/lancer":
            if d.get("type") != "analyser" and not d.get("forcer"):
                p = PORTAIL.lire()
                if p["etat"] == "ferme":
                    return self._json({"confirmer": p["message"] + " Lancer quand même ? Seuls les sites des acheteurs seront consultés."})
            erreur = EXECUTION.lancer(d.get("type", "veille"))
            return self._json({"erreur": erreur} if erreur else {"ok": True})
        if chemin == "/api/arreter":
            EXECUTION.arreter()
            return self._json({"ok": True})
        if chemin == "/api/portail":
            return self._json(PORTAIL.lire(forcer=True))
        if chemin == "/api/identite":
            ident = charger_identite()
            for cle, libelle in CHAMPS_IDENTITE:
                v = re.sub(r"\s+", " ", str(d.get(cle, ""))).strip()
                erreur = _valide(cle, v) if v else None
                if erreur:
                    return self._json({"erreur": f"{libelle} : {erreur}."})
                ident[cle] = v
            enregistrer_identite(ident)
            return self._json({"ok": True, "manque": identite_manquante(ident)})
        if chemin == "/api/compte":
            login = str(d.get("login", "")).strip()
            mdp = str(d.get("mot_de_passe", ""))
            ancien_login, ancien_mdp = charger_identifiants()
            if not mdp:
                mdp = ancien_mdp if login == ancien_login or not login else ""
            if login and not mdp:
                return self._json({"erreur": "Saisissez le mot de passe du compte."})
            enregistrer_identifiants(login, mdp)
            auto = bool(d.get("auto")) and bool(login and mdp)
            _ecrire_mode_dce(auto)
            return self._json({"ok": True, "compte": etat_compte()})
        if chemin == "/api/tester-compte":
            if TEST_COMPTE["en_cours"]:
                return self._json({"erreur": "Un test est déjà en cours."})
            if EXECUTION.en_cours():
                return self._json({"erreur": "Attendez la fin de la veille en cours."})
            threading.Thread(target=tester_compte, daemon=True).start()
            return self._json({"ok": True})
        if chemin == "/api/tache":
            erreur = regler_tache(bool(d.get("active")), str(d.get("heure", "")))
            return self._json({"erreur": erreur} if erreur else {"ok": True, "tache": etat_tache()})
        if chemin == "/api/mots-cles":
            erreur = enregistrer_mots_cles(d)
            return self._json({"erreur": erreur} if erreur else {"ok": True})
        if chemin == "/api/ouvrir":
            quoi = d.get("quoi")
            if quoi == "dossier":
                dossier = _dossier_marche(d.get("cle", ""))
                if not dossier:
                    return self._json({"erreur": "Marché inconnu."})
                dossier.mkdir(parents=True, exist_ok=True)
                _ouvrir(dossier)
            elif quoi == "excel":
                nom = _lire_json(SORTIES / "derniere_veille.json", {}).get("excel", "")
                f = SORTIES / Path(nom).name
                if not nom or not f.exists():
                    return self._json({"erreur": "Aucun classeur : lancez d'abord une veille."})
                _ouvrir(f)
            elif quoi == "sorties":
                SORTIES.mkdir(parents=True, exist_ok=True)
                _ouvrir(SORTIES)
            elif quoi == "capacites":
                _ouvrir(CONFIG / "capacites")
            else:
                return self._json({"erreur": "Action inconnue."})
            return self._json({"ok": True})
        if chemin == "/api/quitter":
            self._json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return None
        return self._json({"erreur": "Action inconnue."}, 404)

    def _deposer(self, q: dict):
        """Dépôt d'un fichier du DCE (corps brut de la requête) dans le dossier du marché."""
        cle = (q.get("cle") or [""])[0]
        dossier = _dossier_marche(cle)
        nom = Path(unquote((q.get("nom") or [""])[0])).name
        nom = re.sub(r"[^\w.() -]+", "_", nom).strip(" .")[:150]
        n = int(self.headers.get("Content-Length") or 0)
        if not dossier or not nom or nom.startswith("_"):
            return self._json({"erreur": "Dépôt refusé (marché ou nom de fichier invalide)."}, 400)
        if not re.search(r"\.(zip|7z|rar|pdf|docx?|xlsx?|odt|txt)$", nom, re.I):
            return self._json({"erreur": f"Type de fichier non pris en charge : {nom} (ZIP, PDF, Word, Excel)."}, 400)
        if n <= 0 or n > TAILLE_MAX_DEPOT:
            return self._json({"erreur": "Fichier vide ou trop volumineux (300 Mo maximum)."}, 400)
        dossier.mkdir(parents=True, exist_ok=True)
        cible = dossier / nom
        restant = n
        with open(cible, "wb") as f:
            while restant > 0:
                bloc = self.rfile.read(min(1 << 20, restant))
                if not bloc:
                    break
                f.write(bloc)
                restant -= len(bloc)
        if restant:
            cible.unlink(missing_ok=True)
            return self._json({"erreur": "Transfert interrompu."}, 400)
        return self._json({"ok": True, "fichiers": _fichiers_deposes(cle)})


def _deja_lance(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            return json.loads(r.read()).get("app") == "veille-lamemo"
    except Exception:
        return False


def demarrer(ouvrir_navigateur: bool | None = None) -> int:
    if ouvrir_navigateur is None:
        ouvrir_navigateur = not os.environ.get("VEILLE_SANS_NAVIGATEUR")
    serveur = None
    for port in range(PORT, PORT + 10):
        if _deja_lance(port):
            print(f"L'application est déjà ouverte : http://127.0.0.1:{port}/")
            if ouvrir_navigateur:
                webbrowser.open(f"http://127.0.0.1:{port}/")
            return 0
        try:
            serveur = ThreadingHTTPServer(("127.0.0.1", port), Gestionnaire)
            break
        except OSError:
            continue
    if serveur is None:
        print("Impossible de démarrer l'application (ports 8765 à 8774 occupés).")
        return 1
    adresse = f"http://127.0.0.1:{serveur.server_address[1]}/"
    print(f"Veille LAMEMO est ouverte dans votre navigateur : {adresse}")
    print("Laissez cette fenêtre ouverte pendant l'utilisation. Pour quitter : bouton « Quitter » de l'application, ou fermez cette fenêtre.")
    PORTAIL.lire(forcer=True)
    if ouvrir_navigateur:
        threading.Timer(0.8, webbrowser.open, args=(adresse,)).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        EXECUTION.arreter()
        serveur.server_close()
    return 0
