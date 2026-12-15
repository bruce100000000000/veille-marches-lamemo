# Veille marchés publics — LAMEMO

Outil de veille des marchés publics marocains : il repère les consultations auxquelles LAMEMO peut
répondre (seule ou avec ses partenaires), lit les dossiers, extrait les conditions de candidature
avec leurs sources, et classe chaque opportunité. **Il ne soumissionne pas et ne contacte personne.**

## Démarrage

1. `Installer.cmd` — une seule fois (bibliothèques Python).
2. Compléter `config/capacites/LAMEMO.yaml` (agréments, références, experts, CA) et une fiche par partenaire
   (copier `partenaire_modele.yaml`).
3. `Lancer_veille.cmd` — collecte, analyse, classement ; ouvre le tableau de bord à la fin.
   Essai rapide : `Lancer_veille.cmd --max-pages 3`.
4. Exécution quotidienne : tâche Windows « Veille marches LAMEMO » créée le 15/12/2026, chaque jour à 7 h 30
   (journal : `donnees/journaux/tache_planifiee.log`). Pour la recréer ou changer l'heure : `Planifier_tache_quotidienne.cmd`.
   Pour la supprimer : `schtasks /Delete /TN "Veille marches LAMEMO" /F`.

## Utiliser l'outil sur un autre poste

Dépôt public : https://github.com/bruce100000000000/veille-marches-lamemo

1. Installer sur le poste : [Python 3.11+](https://www.python.org/downloads/) (cocher « Add python.exe to PATH ») et
   [Git](https://git-scm.com/download/win) ; Claude Code en option (se connecter avec son compte Claude).
2. Dans un terminal : `git clone https://github.com/bruce100000000000/veille-marches-lamemo`
3. Dans le dossier cloné : `Installer.cmd` — installe les bibliothèques, lance les tests, **demande l'identité
   de l'entreprise** (raison sociale, ICE, IF, RC, e-mail) et propose la tâche quotidienne.
4. Si un compte du portail fonctionne : copier `config/identifiants_portail.exemple.yaml` en
   `config/identifiants_portail.yaml` et le remplir.
5. `Lancer_veille.cmd` — ou ouvrir le dossier dans Claude Code et demander « lance la veille ».

**Données qui ne quittent jamais le poste** (exclues de git) : l'identité de l'entreprise
(`config/identite_entreprise.yaml`, à modifier avec `Configurer_identite.cmd`), le compte du portail
(`config/identifiants_portail.yaml`), les dossiers téléchargés (`donnees/`) et les résultats (`sorties/`).
Si l'identité n'est pas renseignée, l'outil la demande au lancement et la signale dans l'onglet
« Capacités à compléter ».

Mettre à jour un poste : `git pull` dans le dossier.

## Résultats (`sorties/`)

| Fichier | Contenu |
|---|---|
| `index.html` | Tableau de bord filtrable (catégorie, texte) avec lien vers chaque fiche |
| `Veille_LAMEMO_AAAA-MM-JJ.xlsx` | Classeur filtrable : Opportunités, Conditions (avec passages cités), Groupement & ST, Croisement capacités, Checklists, Modifications, Capacités à compléter |
| `fiches/*.html` | Une fiche par marché : qui, quoi, où, quand, conditions, partenaire, montage, prochaines actions, checklist, points bloquants, documents sources |
| `synthese_AAAA-MM-JJ.html` | Synthèse quotidienne : nouveautés, modifications, échéances proches, DCE à récupérer |
| `recap_hebdo_AAAA-Sxx.html` | Récapitulatif hebdomadaire (le lundi, ou `python -m veille hebdo`) |

## Fichiers à modifier (`config/`)

- `mots_cles.yaml` — domaines, mots-clés, poids, missions pertinentes, exclusions, faux amis.
- `parametres.yaml` — seuils, délais, sources, mode de téléchargement des DCE.
- `Configurer_identite.cmd` — saisie de l'identité de l'entreprise (stockée localement, jamais publiée).
- `capacites/*.yaml` — fiche LAMEMO et fiches partenaires (statut `documente` / `declare` / `manquant`).
- `sources_acheteurs.yaml` — sites officiels des acheteurs (plateformes type portail comme MASEN, ou pages publiques
  d'appels d'offres comme AMEE, Al Omrane, ANDZOA). Ajouter une ligne suffit pour suivre un nouvel acheteur.
- `regles_reglementaires.yaml` — règles générales (groupement, sous-traitance…) ; seules celles marquées
  `verifiee` avec source et date sont présentées comme vérifiées.

## Fonctionnement

1. **Collecte** — toutes les consultations en cours du portail (≈ 3 300, 67 pages), les bons de commande
   (services, travaux) puis les sites officiels des acheteurs listés dans `sources_acheteurs.yaml`. Pour une page
   d'acheteur sans date affichée, l'échéance est lue dans l'avis PDF lié. Filtrage local par mots-clés ; échéances dépassées exclues ; doublons évités
   (clé = référence portail + organisme).
2. **Détail** — pour les marchés pertinents : agréments, qualifications, visite, réunion, domaines d'activité,
   estimation, caution, modalités de réponse.
3. **Modifications** — chaque exécution compare la fiche et le dossier (taille du DCE) à la version précédente
   et journalise les changements (onglet « Modifications », synthèse).
4. **Documents** — bons de commande et sites d'acheteurs : pièces téléchargées directement. Consultations du portail :
   le DCE n'est délivré qu'à un **compte entreprise connecté** (constat du 15/12/2026 ; l'option « anonyme » n'est pas
   active et la création d'un compte exige un ICE réel). Deux modes (`config/parametres.yaml`) :
   - `desactive` (défaut) : DCE signalé **« récupération manuelle »** ; déposez le ZIP/PDF dans
     `donnees/dossiers/<marché>/` puis lancez `Analyser_dossiers.cmd` ;
   - `compte` : copiez `config/identifiants_portail.exemple.yaml` en `identifiants_portail.yaml`, saisissez le login
     et le mot de passe du compte LAMEMO ; l'outil se connecte et télécharge les DCE des marchés pertinents.
5. **Extraction** — texte page par page ; recherche des clauses sur le groupement (autorisation, forme,
   mandataire, membres, prise en compte des capacités, pièces de constitution), la sous-traitance
   (autorisation, plafonds, déclaration/acceptation, prise en compte des capacités), agréments, références,
   CA, experts, visite, attestations, critères de notation, clauses d'élimination. Chaque conclusion cite
   **document, page et passage** ; sans passage explicite : **« À vérifier »**.
6. **Croisement** — chaque exigence est confrontée aux fiches LAMEMO et partenaires :
   documenté / déclaré non justifié / expiré à l'échéance / manquant / à vérifier.
   Un partenaire n'est jamais supposé suffire : le montage (groupement ou sous-traitance) reste « à vérifier »
   tant que le dossier ne l'établit pas.
7. **Classement** — trois dimensions séparées : pertinence (/100), compatibilité des conditions, charge de
   préparation. Puis :
   - **Prioritaire** : pertinent, RC analysé, conditions identifiées satisfaites sur pièces ;
   - **Accessible avec partenaire** : exigence couverte seulement par un partenaire (compétences manquantes et montage indiqués) ;
   - **À clarifier** : dossier non analysé/illisible, conditions imprécises, justificatifs à réunir ;
   - **À écarter** : condition éliminatoire non satisfaite, hors cœur de métier, échéance trop proche ou préparation disproportionnée.
   Une condition éliminatoire non satisfaite écarte le marché **quel que soit le score**.

## Limites de cette première version

- L'extraction repose sur des règles de lecture (expressions usuelles des RC/CPS) : elle repère et cite les
  passages, mais une formulation inhabituelle peut lui échapper — d'où les « À vérifier ». À calibrer sur des
  marchés déjà analysés ensemble.
- PDF scannés : signalés « lecture manuelle » (pas encore d'OCR). Documents en arabe non analysés.
- `fiche_complete: false` (par défaut) : un agrément absent de la fiche est « à vérifier », pas éliminatoire.
- Sites d'acheteurs : lecture générique des tableaux ; un site au format inhabituel peut nécessiter un réglage.
  ONEE injoignable et page du Département du Développement durable sans liste au 15/12/2026.

## Tests

`python tests/test_extraction.py` — extraction et classement sur un règlement fictif.
