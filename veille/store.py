"""Base locale SQLite : consultations vues, historique des modifications, documents, analyses."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS avis (
    cle TEXT PRIMARY KEY,
    source TEXT, reference TEXT, objet TEXT, acheteur TEXT, procedure TEXT, categorie TEXT,
    lieu TEXT, estimation REAL, caution REAL, date_limite TEXT, date_publication TEXT, url TEXT,
    ref_consultation TEXT, org TEXT,
    detail_json TEXT,
    empreinte_liste TEXT, empreinte_detail TEXT,
    premiere_vue TEXT, derniere_vue TEXT,
    statut_dce TEXT, message_dce TEXT, dce_libelle_telecharge TEXT,
    pertinence REAL, analyse_json TEXT, date_analyse TEXT, categorie_resultat TEXT
);
CREATE TABLE IF NOT EXISTS evenements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cle TEXT, date TEXT, type TEXT, details TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    cle TEXT, chemin TEXT, sha256 TEXT, type_doc TEXT, pages INTEGER, statut TEXT, message TEXT,
    PRIMARY KEY (cle, chemin)
);
CREATE TABLE IF NOT EXISTS executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    debut TEXT, fin TEXT, stats_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_evt_date ON evenements(date);
"""


class Base:
    def __init__(self, chemin: Path):
        chemin.parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(chemin)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(SCHEMA)

    def lire(self, cle: str) -> sqlite3.Row | None:
        return self.c.execute("SELECT * FROM avis WHERE cle=?", (cle,)).fetchone()

    def tous(self, condition: str = "1=1", params: tuple = ()) -> list[sqlite3.Row]:
        return self.c.execute(f"SELECT * FROM avis WHERE {condition}", params).fetchall()

    def enregistrer(self, a: dict, empreinte_liste: str, empreinte_detail: str | None, maintenant: datetime,
                    suivre: bool = True) -> str:
        """Insère ou met à jour. Renvoie « nouveau », « modifie » ou « inchange ».
        Les événements ne sont journalisés que pour les marchés suivis (suivre=True)."""
        ancien = self.lire(a["cle"])
        iso = maintenant.isoformat(timespec="seconds")
        champs = dict(
            source=a["source"], reference=a["reference"], objet=a["objet"], acheteur=a["acheteur"],
            procedure=a["procedure"], categorie=a["categorie"], lieu=a["lieu"], estimation=a["estimation"],
            caution=a["caution"], date_limite=a["date_limite"], date_publication=a["date_publication"],
            url=a["url"], ref_consultation=a["ref_consultation"], org=a["org"], derniere_vue=iso,
            empreinte_liste=empreinte_liste,
        )
        if a.get("detail") and (empreinte_detail or ancien is None):
            champs["detail_json"] = json.dumps(a["detail"], ensure_ascii=False)
            champs["empreinte_detail"] = empreinte_detail
        if ancien is None:
            champs.update(cle=a["cle"], premiere_vue=iso)
            cols = ",".join(champs)
            self.c.execute(f"INSERT INTO avis ({cols}) VALUES ({','.join('?' * len(champs))})", tuple(champs.values()))
            if suivre:
                self.evenement(a["cle"], "nouveau", a["objet"][:200], maintenant)
            return "nouveau"
        if suivre and not self.c.execute("SELECT 1 FROM evenements WHERE cle=? AND type='nouveau'", (a["cle"],)).fetchone():
            # marché déjà vu mais devenu pertinent (ex. après modification des mots-clés)
            self.evenement(a["cle"], "nouveau", a["objet"][:200], maintenant)
            self.maj(a["cle"], premiere_vue=iso)
        statut = "inchange"
        changements = []
        if ancien["empreinte_liste"] and ancien["empreinte_liste"] != empreinte_liste:
            for k in ("date_limite", "objet", "estimation", "caution", "lieu"):
                if str(ancien[k] or "") != str(a[k] or ""):
                    changements.append(f"{k} : « {ancien[k] or '—'} » → « {a[k] or '—'} »")
        if empreinte_detail and ancien["empreinte_detail"] and ancien["empreinte_detail"] != empreinte_detail:
            ad = json.loads(ancien["detail_json"] or "{}")
            for k, v in (a.get("detail") or {}).items():
                if k in ("texte_page",):
                    continue
                if json.dumps(ad.get(k), ensure_ascii=False) != json.dumps(v, ensure_ascii=False):
                    changements.append(f"{k} : « {str(ad.get(k) or '—')[:80]} » → « {str(v or '—')[:80]} »")
        if changements and suivre:
            statut = "modifie"
            self.evenement(a["cle"], "modification", " ; ".join(dict.fromkeys(changements))[:1500], maintenant)
        sets = ",".join(f"{k}=?" for k in champs)
        self.c.execute(f"UPDATE avis SET {sets} WHERE cle=?", (*champs.values(), a["cle"]))
        return statut

    def maj(self, cle: str, **champs):
        sets = ",".join(f"{k}=?" for k in champs)
        self.c.execute(f"UPDATE avis SET {sets} WHERE cle=?", (*champs.values(), cle))

    def evenement(self, cle: str, type_: str, details: str, quand: datetime):
        self.c.execute("INSERT INTO evenements (cle, date, type, details) VALUES (?,?,?,?)",
                       (cle, quand.isoformat(timespec="seconds"), type_, details))

    def evenements_depuis(self, depuis: datetime) -> list[sqlite3.Row]:
        return self.c.execute("SELECT * FROM evenements WHERE date>=? ORDER BY date", (depuis.isoformat(),)).fetchall()

    def documents(self, cle: str) -> list[sqlite3.Row]:
        return self.c.execute("SELECT * FROM documents WHERE cle=? ORDER BY chemin", (cle,)).fetchall()

    def enregistrer_document(self, cle, chemin, sha, type_doc, pages, statut, message):
        self.c.execute("INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?,?)",
                       (cle, chemin, sha, type_doc, pages, statut, message))

    def debut_execution(self, quand: datetime) -> int:
        cur = self.c.execute("INSERT INTO executions (debut) VALUES (?)", (quand.isoformat(timespec="seconds"),))
        return cur.lastrowid

    def fin_execution(self, ident: int, stats: dict):
        self.c.execute("UPDATE executions SET fin=?, stats_json=? WHERE id=?",
                       (datetime.now().isoformat(timespec="seconds"), json.dumps(stats, ensure_ascii=False), ident))

    def valider(self):
        self.c.commit()
