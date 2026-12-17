# Veille marchés publics — LAMEMO

Outil Python de veille des marchés publics marocains pour LAMEMO (bureau d'études environnement, eau,
HSE, déchets, énergie/climat, AMO, formation). Notice complète : `LISEZMOI.md`.

## Lancer
- Installation d'un poste : `Installer.cmd` (Python 3.11+ requis) ; crée le raccourci bureau « Veille LAMEMO ».
- Application (usage normal) : `Veille LAMEMO.cmd` = `python -m veille interface` — serveur local 127.0.0.1:8765
  (`veille/interface.py` + `veille/interface.html`) : tableau de bord, marchés, dépôt des DCE, réglages.
- Veille complète : `python -m veille veille` (ou `outils/Lancer_veille.cmd`) — collecte portail + bons de commande +
  sites acheteurs, analyse, classement, export dans `sorties/` (`index.html`, Excel, fiches, synthèse).
- Ré-analyse sans réseau (après dépôt manuel d'un DCE dans `donnees/dossiers/<marché>/`) : `python -m veille analyser`.
- Essai rapide : `python -m veille veille --max-pages 2`.
- Tests : `python tests/test_extraction.py`.

## Installer pour un nouvel utilisateur (demande « installe la veille », « crée la tâche quotidienne »)
1. Vérifier Python 3.11+ (`python --version`) ; sinon proposer `winget install -e --id Python.Python.3.12` (avec
   l'accord de l'utilisateur) ou lui demander de l'installer depuis python.org en cochant « Add python.exe to PATH ».
2. Lancer `Installer.cmd` (bibliothèques, tests, raccourci bureau « Veille LAMEMO », ouverture de l'application).
3. Créer la tâche planifiée Claude décrite dans `outils/tache_claude_quotidienne.md` (outil de tâches planifiées de
   l'application Claude), en remplaçant `{DOSSIER}` par le chemin absolu de ce dossier.
4. Dire à l'utilisateur de remplir les Réglages de l'application (identité, compte du portail, veille Windows
   quotidienne en secours). Ne jamais saisir soi-même l'identité, le mot de passe ni créer de compte sur le portail.

## Règles
- Aucune soumission ni prise de contact automatique : l'outil propose, l'utilisateur valide.
- Ne jamais inventer une condition : sans passage cité (document, page, extrait) → « À vérifier ».
- Un partenaire ne satisfait jamais une exigence par défaut : le montage reste « à vérifier ».
- `config/identifiants_portail.yaml` (login du portail) est local à chaque poste et exclu de git : ne jamais
  le committer ni afficher son contenu. `donnees/` et `sorties/` sont propres à chaque poste.
- `config/identite_entreprise.yaml` (raison sociale, ICE, IF, RC, e-mail) est local et exclu de git : saisi par
  l'utilisateur dans l'application (Réglages) ou `python -m veille identite`. Ne jamais le committer.
- Le portail n'est ouvert que de 7h30 à minuit (heure du Maroc) ; hors créneau il renvoie une page 503
  (`PortailFerme`) : la collecte continue sur les sites des acheteurs.
- Des identifiants refusés par le portail ne sont jamais renvoyés (`donnees/etat_connexion.json`) : risque de blocage.
- Téléchargement des DCE du portail : uniquement avec un compte entreprise valide (mode `compte` dans
  `config/parametres.yaml`, réglable dans l'application).
- Ne pas créer de compte sur le portail ni saisir d'identité inventée.

## Configuration (modifiable)
`config/mots_cles.yaml`, `config/parametres.yaml`, `config/capacites/*.yaml`, `config/sources_acheteurs.yaml`,
`config/regles_reglementaires.yaml`.
