# Veille marchés publics — LAMEMO

Outil Python de veille des marchés publics marocains pour LAMEMO (bureau d'études environnement, eau,
HSE, déchets, énergie/climat, AMO, formation). Notice complète : `LISEZMOI.md`.

## Lancer
- Installation d'un poste : `Installer.cmd` (Python 3.11+ requis).
- Veille complète : `python -m veille veille` (ou `Lancer_veille.cmd`) — collecte portail + bons de commande +
  sites acheteurs, analyse, classement, export dans `sorties/` (`index.html`, Excel, fiches, synthèse).
- Ré-analyse sans réseau (après dépôt manuel d'un DCE dans `donnees/dossiers/<marché>/`) : `python -m veille analyser`.
- Essai rapide : `python -m veille veille --max-pages 2`.
- Tests : `python tests/test_extraction.py`.

## Règles
- Aucune soumission ni prise de contact automatique : l'outil propose, l'utilisateur valide.
- Ne jamais inventer une condition : sans passage cité (document, page, extrait) → « À vérifier ».
- Un partenaire ne satisfait jamais une exigence par défaut : le montage reste « à vérifier ».
- `config/identifiants_portail.yaml` (login du portail) est local à chaque poste et exclu de git : ne jamais
  le committer ni afficher son contenu. `donnees/` et `sorties/` sont propres à chaque poste.
- `config/identite_entreprise.yaml` (raison sociale, ICE, IF, RC, e-mail) est local et exclu de git : saisi par
  l'utilisateur via `python -m veille identite` / `Configurer_identite.cmd`. Ne jamais le committer.
- Téléchargement des DCE du portail : uniquement avec un compte entreprise valide (mode `compte` dans
  `config/parametres.yaml`).
- Ne pas créer de compte sur le portail ni saisir d'identité inventée.

## Configuration (modifiable)
`config/mots_cles.yaml`, `config/parametres.yaml`, `config/capacites/*.yaml`, `config/sources_acheteurs.yaml`,
`config/regles_reglementaires.yaml`.
