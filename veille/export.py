"""Sorties : classeur Excel filtrable, fiches HTML par marché, tableau de bord, synthèses quotidienne et hebdomadaire."""
from __future__ import annotations

import html
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .classement import ORDRE_CATEGORIES, PRIORITAIRE, PARTENAIRE, CLARIFIER, ECARTER
from .util import SORTIES, format_date, format_montant, RACINE

COULEURS = {PRIORITAIRE: "C6EFCE", PARTENAIRE: "DDEBF7", CLARIFIER: "FFF2CC", ECARTER: "EDEDED"}
COULEURS_HTML = {PRIORITAIRE: "#1e7d3a", PARTENAIRE: "#1f5fa8", CLARIFIER: "#9a6a00", ECARTER: "#6b6b6b"}
e = html.escape


def _rel(cible: Path, depuis: Path) -> str:
    return Path(os.path.relpath(cible, depuis)).as_posix()


# ------------------------------------------------------------------ Excel

def _feuille(wb, titre, entetes, lignes, largeurs=None, couleur_col=None):
    ws = wb.create_sheet(titre)
    ws.append(entetes)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3B57")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for l in lignes:
        ws.append([v if not isinstance(v, (list, dict)) else json.dumps(v, ensure_ascii=False) for v in l])
    for i, larg in enumerate(largeurs or [], start=1):
        ws.column_dimensions[get_column_letter(i)].width = larg
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        if couleur_col is not None:
            cat = row[couleur_col].value
            if cat in COULEURS:
                row[couleur_col].fill = PatternFill("solid", fgColor=COULEURS[cat])
    ws.freeze_panes = "A2"
    if lignes:
        ws.auto_filter.ref = ws.dimensions
    return ws


def excel(resultats: list[dict], evenements: list, entites: list[dict], chemin: Path):
    wb = Workbook()
    wb.remove(wb.active)
    tri = sorted(resultats, key=lambda r: (ORDRE_CATEGORIES.index(r["classement"]["categorie"]), -r["pertinence"]["score"]))
    lignes = []
    for r in tri:
        a, c = r["avis"], r["classement"]
        lignes.append([
            c["categorie"], r["pertinence"]["score"], c["compatibilite"], c["charge"]["niveau"],
            "\n".join(c["bloquants"] + c["a_verifier"][:3]) or "",
            a["source"], a["reference"], a["acheteur"], a["objet"], a["lieu"], a["procedure"], a["categorie"],
            a.get("estimation"), a.get("caution"), format_date(a.get("date_limite")), c["jours_restants"],
            ", ".join(r["domaines_lib"]),
            (a.get("detail") or {}).get("agrements", "")[:300],
            ", ".join(c["partenaires"]) or "", c["montage"],
            r["groupement_resume"], r["sous_traitance_resume"],
            "\n".join(r["actions"][:6]),
            r["statut_dce"], r["nouveaute"],
            a["url"], r["fiche_rel_sorties"], r["dossier_local"],
            "\n".join(c["motifs"])[:1000],
        ])
    ws = _feuille(wb, "Opportunités", [
        "Catégorie", "Pertinence /100", "Compatibilité conditions", "Charge préparation", "Points bloquants / à vérifier",
        "Source", "Référence", "Acheteur", "Objet", "Lieu", "Procédure", "Catégorie portail",
        "Estimation (DH TTC)", "Caution (DH)", "Date limite", "Jours restants",
        "Domaines LAMEMO", "Agréments (portail)", "Partenaire(s) suggéré(s)", "Montage",
        "Groupement", "Sous-traitance", "Prochaines actions", "Dossier (DCE)", "Nouveauté / modification",
        "Lien portail", "Fiche", "Dossier local", "Motifs du classement",
    ], lignes, [16, 10, 20, 11, 40, 7, 14, 30, 55, 20, 18, 11, 14, 11, 15, 8, 25, 25, 18, 40, 30, 30, 50, 22, 20, 30, 22, 30, 50], couleur_col=0)
    for i, r in enumerate(tri, start=2):
        for col, cible in ((26, r["avis"]["url"]), (27, r["fiche_rel_sorties"])):
            cell = ws.cell(row=i, column=col)
            cell.hyperlink = cible
            cell.font = Font(color="1F5FA8", underline="single")
        for col in (13, 14):
            ws.cell(row=i, column=col).number_format = '#,##0'

    lc, lg, lx, lk = [], [], [], []
    for r in tri:
        a, an = r["avis"], r["analyse"]
        ref = f"{a['reference']} — {a['acheteur'][:40]}"
        for rubrique, points in an["rubriques"].items():
            for p in points:
                cits = p["citations"] or [None]
                for cit in cits[:3]:
                    lc.append([ref, r["classement"]["categorie"], rubrique, p["point"], p["conclusion"], p["qui"], p["source"],
                               "Oui" if p["eliminatoire"] else "", cit["doc"] if cit else "", cit["page"] if cit else "",
                               cit["extrait"] if cit else p.get("note", "")])
        for theme, cle in (("Groupement", "groupement"), ("Sous-traitance", "sous_traitance")):
            for p in an[cle]:
                cit = p["citations"][0] if p["citations"] else None
                lg.append([ref, theme, p["point"], p["conclusion"], p["qui"], cit["doc"] if cit else "", cit["page"] if cit else "",
                           cit["extrait"] if cit else ""])
        for ex in r["classement"]["croisement"]:
            ligne = [ref, ex.get("libelle", ex["type"]), "Oui" if ex.get("eliminatoire") else "", ex.get("qui", "")]
            for ent in entites:
                s, expl = ex["resultats"].get(ent["entite"], ("", ""))
                ligne.append(f"{s} — {expl}" if expl else s)
            lx.append(ligne)
        if r["classement"]["categorie"] in (PRIORITAIRE, PARTENAIRE):
            for item in r["checklist"]:
                cit = item.get("citation")
                lk.append([ref, item["piece"], item["source"], item["statut"],
                           f"{cit['doc']} {cit['page']} : {cit['extrait'][:200]}" if cit else ""])
    _feuille(wb, "Conditions", ["Marché", "Catégorie", "Rubrique", "Point", "Conclusion", "Qui doit remplir", "Source", "Éliminatoire",
                                "Document", "Page", "Passage"], lc, [35, 14, 22, 22, 35, 22, 16, 10, 28, 9, 80], couleur_col=1)
    _feuille(wb, "Groupement & ST", ["Marché", "Thème", "Point", "Conclusion", "Qui", "Document", "Page", "Passage"], lg,
             [35, 14, 30, 40, 22, 28, 9, 80])
    _feuille(wb, "Croisement capacités", ["Marché", "Exigence", "Éliminatoire", "Qui doit remplir (dossier)"] + [ent["entite"] for ent in entites],
             lx, [35, 35, 10, 22] + [40] * len(entites))
    _feuille(wb, "Checklists", ["Marché", "Pièce", "Origine", "Statut LAMEMO", "Extrait du dossier"], lk, [35, 50, 25, 18, 70])
    _feuille(wb, "Modifications", ["Date", "Marché", "Type", "Détail"],
             [[ev["date"], ev["cle"], ev["type"], ev["details"]] for ev in evenements], [18, 22, 14, 100])
    _feuille(wb, "Capacités à compléter", ["Fiche", "Élément", "Statut"], manques_capacites(entites), [20, 50, 25])
    _feuille(wb, "Lisez-moi", ["Rubrique", "Explication"], [
        ["Catégories", "Prioritaire : pertinent et conditions identifiées satisfaites sur pièces. Accessible avec partenaire : une exigence n'est couverte que par un partenaire (montage à vérifier). À clarifier : dossier non analysé ou conditions imprécises. À écarter : incompatibilité, hors cœur de métier, échéance trop proche ou préparation disproportionnée."],
        ["Trois dimensions", "Pertinence (score /100, mots-clés), compatibilité des conditions (croisement avec les fiches capacités) et charge de préparation sont évaluées séparément. Une condition éliminatoire non satisfaite écarte le marché quel que soit le score."],
        ["À vérifier", "Affiché lorsque le dossier ne précise pas la règle ou que l'outil ne trouve pas de passage explicite. L'outil n'invente aucune règle."],
        ["Sources", "Portail = fiche de la consultation sur marchespublics.gov.ma ; Dossier = document téléchargé (nom, page, passage cités) ; règles réglementaires : voir config/regles_reglementaires.yaml (seules les règles marquées « vérifiée » sont présentées comme telles)."],
        ["Aucune action automatique", "L'outil ne soumissionne pas et ne contacte personne. Les « prochaines actions » sont des suggestions à valider."],
    ], [22, 140])
    chemin.parent.mkdir(parents=True, exist_ok=True)
    wb.save(chemin)


def manques_capacites(entites: list[dict]) -> list[list]:
    lignes = []
    for ent in entites:
        nom = ent["entite"]
        for champ in ent.get("_identite_manquante") or []:
            lignes.append([nom, f"Identité : {champ}", "à saisir (application → Réglages → Identité)"])
        for a in ent.get("agrements") or []:
            if not str(a.get("statut", "")).startswith("document"):
                lignes.append([nom, f"Agrément {a.get('code')} {a.get('intitule', '')}", a.get("statut")])
            elif not a.get("valide_jusqu_au"):
                lignes.append([nom, f"Agrément {a.get('code')} : date de validité", "non renseignée"])
        if not ent.get("references"):
            lignes.append([nom, "Références", "aucune renseignée"])
        else:
            nd = sum(1 for r in ent["references"] if not str(r.get("statut", "")).startswith("document"))
            if nd:
                lignes.append([nom, f"Références sans justificatif ({nd})", "déclaré"])
        if not ent.get("experts"):
            lignes.append([nom, "Experts mobilisables", "aucun renseigné"])
        f = ent.get("finances") or {}
        if f.get("chiffre_affaires_moyen_dh") is None:
            lignes.append([nom, "Chiffre d'affaires moyen", "manquant"])
        if ent.get("est_pme") is None:
            lignes.append([nom, "Statut TPE/PME", "inconnu"])
        for cle, p in (ent.get("pieces_administratives") or {}).items():
            if isinstance(p, dict) and not str(p.get("statut", "")).startswith("document"):
                lignes.append([nom, cle.replace("_", " "), p.get("statut")])
    return lignes


# ------------------------------------------------------------------ HTML commun

CSS = """
:root{--bg:#f7f7f5;--fg:#1d1d1b;--mut:#5d5d58;--card:#fff;--line:#deddd8;--accent:#1f5fa8}
@media (prefers-color-scheme:dark){:root{--bg:#161616;--fg:#ececea;--mut:#a8a8a2;--card:#202020;--line:#353535;--accent:#7fb0ea}}
body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,Segoe UI,Arial,sans-serif;margin:0;padding:24px 16px}
main{max-width:1100px;margin:auto}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:28px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
h3{font-size:15px;margin:16px 0 6px}
.mut{color:var(--mut)} a{color:var(--accent)}
.badge{display:inline-block;white-space:nowrap;padding:2px 10px;border-radius:12px;color:#fff;font-weight:600;font-size:13px}
.grille{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}
.carte{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.carte b{display:block;font-size:12px;color:var(--mut);text-transform:uppercase;letter-spacing:.03em}
table{border-collapse:collapse;width:100%;background:var(--card);font-size:14px}
th,td{border:1px solid var(--line);padding:6px 8px;vertical-align:top;text-align:left}
th{background:rgba(127,127,127,.12)}
blockquote{margin:4px 0;padding:4px 10px;border-left:3px solid var(--line);color:var(--mut);font-size:13px}
.bloq{color:#b3261e;font-weight:600} .ok{color:#1e7d3a} .warn{color:#9a6a00}
ul{margin:4px 0 4px 20px;padding:0} input{padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg)}
.wrap{overflow-x:auto}
.alerte{background:#fdf3e1;color:#7a4b00;border:1px solid #e7c98f;border-radius:8px;padding:8px 12px;font-weight:600}
@media (prefers-color-scheme:dark){.alerte{background:#3a2a10;color:#f3cf8a;border-color:#6b5022}}
"""


def _page(titre: str, corps: str) -> str:
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(titre)}</title><style>{CSS}</style></head><body><main>{corps}</main></body></html>"""


def _badge(cat: str) -> str:
    return f'<span class="badge" style="background:{COULEURS_HTML.get(cat, "#555")}">{e(cat)}</span>'


def _citations(cits: list[dict]) -> str:
    return "".join(f"<blockquote><b>{e(c['doc'])}</b>, {e(c['page'])} — « {e(c['extrait'])} »</blockquote>" for c in cits)


def _table_points(points: list[dict]) -> str:
    lignes = "".join(
        f"<tr><td>{e(p['point'])}</td><td{' class=bloq' if p['eliminatoire'] and 'vérifier' not in p['conclusion'].lower() else ''}>{e(p['conclusion'])}"
        f"{'<br><span class=mut>' + e(p['note']) + '</span>' if p.get('note') else ''}</td><td>{e(p['qui'])}</td>"
        f"<td>{e(p['source'])}</td><td>{_citations(p['citations'][:3]) or '<span class=mut>—</span>'}</td></tr>"
        for p in points)
    return f"<div class=wrap><table><tr><th>Point</th><th>Conclusion</th><th>Qui doit remplir</th><th>Source</th><th>Passage(s)</th></tr>{lignes}</table></div>"


# ------------------------------------------------------------------ fiche marché

def fiche(r: dict, regles: list[dict], evenements: list, chemin: Path):
    a, c, an, pe = r["avis"], r["classement"], r["analyse"], r["pertinence"]
    d = a.get("detail") or {}
    dossier = RACINE / r["dossier_local"]
    docs = "".join(
        f"<li><a href=\"{e(_rel(dossier / doc['chemin'], chemin.parent))}\">{e(doc['nom'])}</a> — {e(doc.get('type') or '')}, "
        f"{doc['pages']} page(s){'' if str(doc.get('statut', '')).startswith('ok') else ' — <span class=warn>' + e(str(doc.get('statut'))) + ' : lecture manuelle</span>'}</li>"
        for doc in an["documents"]) or "<li class=mut>Aucun document local.</li>"
    bloquants = "".join(f"<li class=bloq>{e(b)}</li>" for b in c["bloquants"]) + "".join(f"<li class=warn>{e(v)}</li>" for v in c["a_verifier"] + c["justificatifs"])
    actions = "".join(f"<li>{e(x)}</li>" for x in r["actions"])
    check = ""
    if c["categorie"] in (PRIORITAIRE, PARTENAIRE):
        lignes = "".join(f"<tr><td>☐ {e(i['piece'])}</td><td>{e(i['source'])}</td><td>{e(i['statut'] or '')}</td>"
                         f"<td>{_citations([i['citation']]) if i.get('citation') else ''}</td></tr>" for i in r["checklist"])
        check = f"<h2>Checklist des pièces à préparer</h2><div class=wrap><table><tr><th>Pièce</th><th>Origine</th><th>Statut LAMEMO</th><th>Extrait</th></tr>{lignes}</table></div>"
    croisement = ""
    if c["croisement"]:
        noms = list(c["croisement"][0]["resultats"].keys())
        entetes = "".join(f"<th>{e(n)}</th>" for n in noms)
        lignes = "".join(
            f"<tr><td>{e(x.get('libelle', x['type']))}{' <span class=bloq>(éliminatoire)</span>' if x.get('eliminatoire') else ''}</td><td>{e(x.get('qui', ''))}</td>"
            + "".join(f"<td>{e(x['resultats'][n][0])}<br><span class=mut>{e(x['resultats'][n][1])}</span></td>" for n in noms) + "</tr>"
            for x in c["croisement"])
        croisement = f"<h3>Croisement avec les capacités</h3><div class=wrap><table><tr><th>Exigence</th><th>Qui (dossier)</th>{entetes}</tr>{lignes}</table></div>"
    rubriques = "".join(f"<h3>{e(nom)}</h3>{_table_points(pts)}" for nom, pts in an["rubriques"].items())
    regles_html = "".join(
        f"<li>{'<span class=ok>Vérifiée</span>' if rg.get('statut') == 'verifiee' and rg.get('date_verification') else '<span class=warn>À vérifier</span>'} — "
        f"{e(rg.get('texte', ''))} <span class=mut>Source : {e(str(rg.get('source', '')))}"
        f"{' — vérifiée le ' + e(str(rg.get('date_verification'))) if rg.get('date_verification') else ''}</span></li>"
        for rg in regles if rg.get("sujet") in ("groupement", "sous_traitance"))
    hist = "".join(f"<li>{e(ev['date'][:16])} — {e(ev['type'])} : {e(ev['details'][:300])}</li>" for ev in evenements) or "<li class=mut>—</li>"
    visite = next((x.get("texte") for x in an.get("exigences", []) if x["type"] == "visite"), "")
    corps = f"""
<p class=mut><a href="../index.html">← Tableau de bord</a></p>
<h1>{e(a['objet'])}</h1>
<p>{_badge(c['categorie'])} <span class=mut>{e(a['source'])} · réf. {e(a['reference'])} · {e(r['nouveaute'])}</span></p>
<p>{'<br>'.join(e(m) for m in c['motifs'])}</p>
<div class=grille>
 <div class=carte><b>Pertinence commerciale</b>{pe['score']}/100<br><span class=mut>{e('; '.join(pe['raisons'][:3]))}</span></div>
 <div class=carte><b>Compatibilité des conditions</b>{e(c['compatibilite'])}</div>
 <div class=carte><b>Charge de préparation</b>{e(c['charge']['niveau'])}<br><span class=mut>{e('; '.join(c['charge']['raisons']))}</span></div>
</div>
<h2>En bref</h2>
<div class=grille>
 <div class=carte><b>Qui achète ?</b>{e(a['acheteur'])}</div>
 <div class=carte><b>Quoi ?</b>{e(a['objet'][:220])}<br><span class=mut>{e(a['procedure'])} · {e(a['categorie'])}</span></div>
 <div class=carte><b>Où ?</b>{e(a['lieu'][:200])}</div>
 <div class=carte><b>Quand ?</b>{e(format_date(a.get('date_limite')))} ({c['jours_restants']} j)<br><span class=mut>{('Visite : ' + e(visite[:120])) if visite else ''}</span></div>
 <div class=carte><b>Budget / caution</b>{e(format_montant(a.get('estimation')) or 'non publié')} · caution {e(format_montant(a.get('caution')) or '—')}</div>
 <div class=carte><b>Quelles conditions ?</b>{e(c['compatibilite'])} — {len(c['bloquants'])} bloquant(s), {len(c['a_verifier'])} point(s) à vérifier</div>
 <div class=carte><b>Quel partenaire ?</b>{e(', '.join(c['partenaires']) or 'Aucun requis')}<br><span class=mut>{e('; '.join(c['competences_manquantes']))}</span></div>
 <div class=carte><b>Quel montage ?</b>{e(c['montage'])}</div>
</div>
<h2>Points bloquants et à vérifier</h2><ul>{bloquants or '<li class=ok>Aucun identifié.</li>'}</ul>
<h2>Quelles prochaines actions ?</h2><ul>{actions}</ul>
<p class=mut>Aucune soumission ni prise de contact n'est faite par l'outil : ces actions sont à valider.</p>
{check}
<h2>Groupement</h2>{_table_points(an['groupement'])}
<h2>Sous-traitance</h2>{_table_points(an['sous_traitance'])}
<h3>Règles réglementaires (distinctes des exigences du dossier)</h3><ul>{regles_html or '<li class=mut>Aucune renseignée.</li>'}</ul>
<h2>Conditions de candidature</h2>{croisement}{rubriques}
<h2>Documents sources</h2>
<p><a href="{e(a['url'])}">Consultation sur le portail</a> · dossier local : <a href="{e(_rel(dossier, chemin.parent))}">{e(r['dossier_local'])}</a> · statut DCE : {e(r['statut_dce'])}</p>
<ul>{docs}</ul>
<h2>Historique</h2><ul>{hist}</ul>
<p class=mut>Fiche générée le {datetime.now().strftime('%d/%m/%Y %H:%M')}.</p>"""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(_page(a["reference"] + " — " + a["objet"][:60], corps), encoding="utf-8")


# ------------------------------------------------------------------ tableau de bord

def index(resultats: list[dict], chemin: Path, fichier_excel: Path, synthese: Path | None):
    tri = sorted(resultats, key=lambda r: (ORDRE_CATEGORIES.index(r["classement"]["categorie"]), -r["pertinence"]["score"]))
    compte = {cat: sum(1 for r in tri if r["classement"]["categorie"] == cat) for cat in ORDRE_CATEGORIES}
    lignes = "".join(
        f"<tr data-cat=\"{e(r['classement']['categorie'])}\"><td>{_badge(r['classement']['categorie'])}</td><td>{r['pertinence']['score']}</td>"
        f"<td>{e(r['classement']['compatibilite'])}</td><td>{e(r['classement']['charge']['niveau'])}</td>"
        f"<td><a href=\"{e(r['fiche_rel_sorties'])}\">{e(r['avis']['objet'][:140])}</a><br><span class=mut>{e(r['avis']['acheteur'][:60])} · {e(r['avis']['reference'])}</span></td>"
        f"<td>{e(format_date(r['avis'].get('date_limite'), False))}<br><span class=mut>{r['classement']['jours_restants']} j</span></td>"
        f"<td>{e(r['nouveaute'])}</td></tr>"
        for r in tri)
    filtres = " ".join(f'<label><input type=checkbox class=f value="{e(cat)}" {"checked" if cat != ECARTER else ""}> {e(cat)} ({compte[cat]})</label>' for cat in ORDRE_CATEGORIES)
    corps = f"""
<h1>Veille marchés publics — LAMEMO</h1>
<p class=mut>Mise à jour du {datetime.now().strftime('%d/%m/%Y %H:%M')} · <a href="{e(fichier_excel.name)}">Classeur Excel</a>{' · <a href="' + e(synthese.name) + '">Synthèse du jour</a>' if synthese else ''}</p>
<p>{filtres} &nbsp; <input id=q placeholder="Filtrer (acheteur, objet…)" size=30></p>
<div class=wrap><table id=t><tr><th>Catégorie</th><th>Pertinence</th><th>Conditions</th><th>Charge</th><th>Marché</th><th>Échéance</th><th>Nouveauté</th></tr>{lignes}</table></div>
<script>
const app=()=>{{const cats=[...document.querySelectorAll('.f')].filter(x=>x.checked).map(x=>x.value);const q=document.getElementById('q').value.toLowerCase();
document.querySelectorAll('#t tr[data-cat]').forEach(tr=>{{tr.style.display=(cats.includes(tr.dataset.cat)&&tr.textContent.toLowerCase().includes(q))?'':'none'}})}};
document.querySelectorAll('.f').forEach(x=>x.onchange=app);document.getElementById('q').oninput=app;app();
</script>"""
    chemin.write_text(_page("Veille LAMEMO", corps), encoding="utf-8")


def donnees_application(resultats: list[dict], stats: dict, debut: datetime, fichier_excel: Path, synthese: Path,
                        dossier: Path) -> None:
    """Données lues par l'application (python -m veille interface)."""
    lignes = []
    for r in sorted(resultats, key=lambda r: (ORDRE_CATEGORIES.index(r["classement"]["categorie"]), -r["pertinence"]["score"])):
        a, c = r["avis"], r["classement"]
        lignes.append({
            "cle": a["cle"], "categorie": c["categorie"], "pertinence": r["pertinence"]["score"],
            "conditions": c["compatibilite"], "charge": c["charge"]["niveau"], "objet": (a["objet"] or "").lstrip(": "),
            "acheteur": a.get("acheteur") or "", "reference": a.get("reference") or "", "lieu": a.get("lieu") or "",
            "source": a.get("source"), "estimation": format_montant(a.get("estimation")),
            "date_limite": format_date(a.get("date_limite")), "jours": c["jours_restants"],
            "nouveaute": r["nouveaute"], "dce": r["statut_dce"], "motifs": c["motifs"][:3],
            "domaines": r["domaines_lib"], "fiche": r["fiche_rel_sorties"], "url": a.get("url") or "",
        })
    (dossier / "resultats.json").write_text(json.dumps(lignes, ensure_ascii=False), encoding="utf-8")
    (dossier / "derniere_veille.json").write_text(json.dumps({
        "date": debut.strftime("%d/%m/%Y %H:%M"), "stats": stats, "excel": fichier_excel.name,
        "synthese": synthese.name, "categories": {cat: sum(1 for l in lignes if l["categorie"] == cat) for cat in ORDRE_CATEGORIES},
    }, ensure_ascii=False, default=str), encoding="utf-8")


# ------------------------------------------------------------------ synthèses

def synthese_quotidienne(resultats: list[dict], evenements: list, stats: dict, params: dict, chemin: Path) -> str:
    jours_alerte = params.get("synthese", {}).get("jours_alerte_echeance", 7)
    retenus = [r for r in resultats if r["classement"]["categorie"] != ECARTER]
    nouveaux = [r for r in retenus if r["nouveaute"].startswith("Nouveau")]
    modifies = [r for r in retenus if r["nouveaute"].startswith("Modifié")]
    proches = sorted([r for r in retenus if r["classement"]["jours_restants"] is not None and r["classement"]["jours_restants"] <= jours_alerte],
                     key=lambda r: r["classement"]["jours_restants"])
    manuels = [r for r in retenus if r["statut_dce"].startswith("récupération manuelle") and r["classement"]["categorie"] != ECARTER]

    def li(r):
        return (f"<li>{_badge(r['classement']['categorie'])} <a href=\"{e(r['fiche_rel_sorties'])}\">{e(r['avis']['objet'][:120])}</a> "
                f"<span class=mut>— {e(r['avis']['acheteur'][:50])}, échéance {e(format_date(r['avis'].get('date_limite'), False))}, pertinence {r['pertinence']['score']}</span></li>")

    compte = " · ".join(f"{cat} : {sum(1 for r in resultats if r['classement']['categorie'] == cat)}" for cat in ORDRE_CATEGORIES)
    corps = f"""<h1>Synthèse quotidienne — {datetime.now().strftime('%d/%m/%Y')}</h1>
<p class=mut><a href="index.html">Tableau de bord</a> · {stats.get('consultations_vues', 0)} consultations et {stats.get('bdc_vus', 0)} bons de commande parcourus · {stats.get('retenus', 0)} marchés suivis</p>
{f'<p class=alerte>{e(stats["portail_ferme"])}</p>' if stats.get("portail_ferme") else ''}
<p>{e(compte)}</p>
<h2>Nouvelles opportunités ({len(nouveaux)})</h2><ul>{''.join(li(r) for r in nouveaux[:25]) or '<li class=mut>Aucune.</li>'}</ul>
<h2>Modifications de dossiers suivis ({len(modifies)})</h2><ul>{''.join(li(r) for r in modifies[:25]) or '<li class=mut>Aucune.</li>'}</ul>
<h2>Échéances sous {jours_alerte} jours ({len(proches)})</h2><ul>{''.join(li(r) for r in proches[:25]) or '<li class=mut>Aucune.</li>'}</ul>
<h2>Dossiers à récupérer manuellement ({len(manuels)})</h2><ul>{''.join(li(r) for r in manuels[:25]) or '<li class=mut>Aucun.</li>'}</ul>"""
    chemin.write_text(_page("Synthèse " + datetime.now().strftime("%d/%m/%Y"), corps), encoding="utf-8")
    texte = ([f"ATTENTION : {stats['portail_ferme']}"] if stats.get("portail_ferme") else []) + [
             f"Synthèse {datetime.now():%d/%m/%Y} — {compte}",
             f"  Nouvelles opportunités : {len(nouveaux)} · Modifications : {len(modifies)} · Échéances < {jours_alerte} j : {len(proches)} · DCE à récupérer : {len(manuels)}"]
    for r in [r for r in nouveaux if r["classement"]["categorie"] in (PRIORITAIRE, PARTENAIRE)][:8]:
        texte.append(f"  + [{r['classement']['categorie']}] {r['avis']['objet'][:90]} ({r['avis']['acheteur'][:40]})")
    return "\n".join(texte)


def recap_hebdomadaire(base, resultats: list[dict], chemin: Path):
    depuis = datetime.now() - timedelta(days=7)
    evts = base.evenements_depuis(depuis)
    par_cle = {r["avis"]["cle"]: r for r in resultats}
    nouveaux = [par_cle[ev["cle"]] for ev in evts if ev["type"] == "nouveau" and ev["cle"] in par_cle]
    modifs = [ev for ev in evts if ev["type"] == "modification" and ev["cle"] in par_cle
              and par_cle[ev["cle"]]["classement"]["categorie"] != ECARTER]
    blocs = ""
    for cat in ORDRE_CATEGORIES[:3]:
        lst = sorted([r for r in nouveaux if r["classement"]["categorie"] == cat], key=lambda r: -r["pertinence"]["score"])
        blocs += f"<h2>{e(cat)} — {len(lst)} nouveau(x) cette semaine</h2><ul>" + "".join(
            f"<li><a href=\"{e(r['fiche_rel_sorties'])}\">{e(r['avis']['objet'][:120])}</a> <span class=mut>— {e(r['avis']['acheteur'][:50])}, "
            f"échéance {e(format_date(r['avis'].get('date_limite'), False))}</span></li>" for r in lst[:30]) + "</ul>"
    a_venir = sorted([r for r in resultats if r["classement"]["categorie"] in (PRIORITAIRE, PARTENAIRE, CLARIFIER)
                      and r["classement"]["jours_restants"] is not None and r["classement"]["jours_restants"] <= 21],
                     key=lambda r: r["classement"]["jours_restants"])
    corps = f"""<h1>Récapitulatif hebdomadaire — semaine du {depuis:%d/%m} au {datetime.now():%d/%m/%Y}</h1>
<p class=mut><a href="index.html">Tableau de bord</a> · {len(nouveaux)} nouveaux marchés suivis · {len(modifs)} modifications</p>
{blocs}
<h2>Échéances des 3 prochaines semaines ({len(a_venir)})</h2><ul>{''.join(f"<li>{_badge(r['classement']['categorie'])} {e(format_date(r['avis'].get('date_limite'), False))} — <a href='{e(r['fiche_rel_sorties'])}'>{e(r['avis']['objet'][:110])}</a></li>" for r in a_venir[:40])}</ul>
<h2>Modifications</h2><ul>{''.join(f"<li>{e(ev['date'][:10])} — <a href='{e(par_cle[ev['cle']]['fiche_rel_sorties'])}'>{e(par_cle[ev['cle']]['avis']['objet'][:90])}</a> : {e(ev['details'][:200])}</li>" for ev in modifs[:40]) or '<li class=mut>Aucune.</li>'}</ul>"""
    chemin.write_text(_page("Récapitulatif hebdomadaire", corps), encoding="utf-8")
