# Veille marchés publics — LAMEMO

Veille automatique des appels d'offres marocains (marchespublics.gov.ma, bons de commande, sites des acheteurs)
pour un bureau d'études : environnement, eau, HSE, déchets, énergie, AMO, formation. Notice complète :
[LISEZMOI.md](LISEZMOI.md).

## Installation en une phrase, avec Claude

Dans l'application Claude de bureau (onglet Code), collez le lien de cette page et écrivez :
**« installe cet outil »**.

## Pour Claude : procédure d'installation (Windows)

1. Choisir un dossier (par défaut `Documents\veille-marches-lamemo`) et y récupérer le dépôt :
   `git clone https://github.com/bruce100000000000/veille-marches-lamemo` si Git est présent, sinon télécharger et
   décompresser https://github.com/bruce100000000000/veille-marches-lamemo/archive/refs/heads/main.zip.
2. Vérifier Python 3.11+ (`python --version`). S'il manque : proposer à l'utilisateur
   `winget install -e --id Python.Python.3.12` et attendre son accord, ou lui demander de l'installer depuis
   python.org en cochant « Add python.exe to PATH ».
3. Suivre ensuite la section « Installer pour un nouvel utilisateur » de [CLAUDE.md](CLAUDE.md) depuis ce dossier :
   `Installer.cmd`, puis la tâche quotidienne Claude (`outils/tache_claude_quotidienne.md`).
4. Dire à l'utilisateur de remplir l'onglet **Réglages** de l'application (identité de l'entreprise, compte du
   portail, veille quotidienne). Ne jamais saisir soi-même l'identité, le mot de passe, ni créer de compte sur le
   portail.

L'outil ne dépose aucune offre et ne contacte personne.
