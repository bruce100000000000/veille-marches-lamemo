# Veille marchés publics — LAMEMO

Outil de veille des marchés publics marocains : il repère les consultations auxquelles LAMEMO peut
répondre (seule ou avec ses partenaires), lit les dossiers, extrait les conditions de candidature
avec leurs sources, et classe chaque opportunité. **Il ne soumissionne pas et ne contacte personne.**

## Démarrage

1. **Installer** — double-cliquez sur `Installer.cmd` (une seule fois par ordinateur). Il installe les bibliothèques
   et crée le raccourci **« Veille LAMEMO »** sur le bureau, puis ouvre l'application.
2. **Ouvrir l'application** — double-cliquez sur « Veille LAMEMO » (bureau) ou `Veille LAMEMO.cmd`. Elle s'ouvre
   dans le navigateur ; laissez la petite fenêtre noire ouverte pendant l'utilisation.
3. **Réglages (premier usage)** — identité de l'entreprise, compte du portail (puis « Tester la connexion »),
   veille automatique quotidienne, mots-clés.
4. **Accueil → « Lancer la veille »** — progression affichée en direct. Les résultats apparaissent dans « Marchés ».
5. **Marchés** — filtres (catégorie, recherche, nouveaux, échéance proche, DCE à récupérer), fiche complète de
   chaque marché, lien vers le portail. Pour un DCE non téléchargé : glissez ses fichiers sur la ligne du marché
   (ou « Déposer le DCE »), puis « Ré-analyser les dossiers déposés ».

**Horaires du portail** : marchespublics.gov.ma n'est accessible que **de 7h30 à minuit (heure du Maroc)**. En dehors,
la veille le signale, garde les marchés déjà connus et consulte seulement les sites des acheteurs. Choisissez
l'heure de la veille automatique dans ce créneau (09:00 par défaut).

**Compte du portail** : les DCE ne sont délivrés qu'à un compte entreprise connecté. Des identifiants refusés ne
sont jamais renvoyés au portail (pour ne pas bloquer le compte) : corrigez-les dans Réglages.

Les fiches capacités (`config/capacites/LAMEMO.yaml` et une par partenaire, à partir de `partenaire_modele.yaml`)
se complètent à la main : Réglages → « Ouvrir le dossier des fiches capacités ».

Outils en ligne de commande (dossier `outils/`) : `Lancer_veille.cmd` (veille sans l'application ;
`--max-pages 3` pour un essai), `Analyser_dossiers.cmd`, `Configurer_identite.cmd`,
`Planifier_tache_quotidienne.cmd`, `Veille_planifiee.cmd` (utilisé par la tâche Windows).

## Installer sur un autre ordinateur

Dépôt public : https://github.com/bruce100000000000/veille-marches-lamemo

**Le plus simple — avec Claude** (application Claude de bureau, onglet Code, connecté au compte Claude) :
1. Installer [Python 3.11+](https://www.python.org/downloads/) en cochant « Add python.exe to PATH ».
2. Télécharger l'outil : sur la page du dépôt, bouton vert « Code » → « Download ZIP », puis décompresser le ZIP
   (par exemple dans le dossier Documents).
3. Dans Claude (onglet Code), ouvrir ce dossier et écrire : **« installe la veille LAMEMO »**. Claude lance
   l'installation, crée le raccourci « Veille LAMEMO » sur le bureau et la tâche quotidienne Claude
   (rapport chaque matin).
4. Dans l'application qui s'ouvre, onglet **Réglages** : identité de l'entreprise, compte du portail, et
   « Veille automatique chaque jour » (la veille Windows, qui tourne même si Claude est fermé).

**Sans Claude** : étapes 1 et 2, puis double-cliquer sur `Installer.cmd`, puis Réglages comme à l'étape 4.

**Données qui ne quittent jamais le poste** (exclues de git) : l'identité de l'entreprise
(`config/identite_entreprise.yaml`), le compte du portail (`config/identifiants_portail.yaml`), les dossiers
téléchargés (`donnees/`) et les résultats (`sorties/`). Tout se saisit dans Réglages.

Mettre à jour : `git pull` dans le dossier (ou retélécharger le ZIP et le décompresser par-dessus : l'identité, le compte du
portail, `donnees/` et `sorties/` sont conservés ; les mots-clés et paramètres modifiés sont remplacés par ceux du ZIP).

## Résultats (`sorties/`)

| Fichier | Contenu |
|---|---|
| `index.html` | Tableau de bord statique filtrable (l'application Veille LAMEMO offre la même liste, avec le dépôt des DCE) |
| `Veille_LAMEMO_AAAA-MM-JJ.xlsx` | Classeur filtrable : Opportunités, Conditions (avec passages cités), Groupement & ST, Croisement capacités, Checklists, Modifications, Capacités à compléter |
| `fiches/*.html` | Une fiche par marché : qui, quoi, où, quand, conditions, partenaire, montage, prochaines actions, checklist, points bloquants, documents sources |
| `synthese_AAAA-MM-JJ.html` | Synthèse quotidienne : nouveautés, modifications, échéances proches, DCE à récupérer |
| `recap_hebdo_AAAA-Sxx.html` | Récapitulatif hebdomadaire (le lundi, ou `python -m veille hebdo`) |

## Fichiers à modifier (`config/`)

- `mots_cles.yaml` — domaines, mots-clés, poids, missions pertinentes, exclusions, faux amis (les listes se
  modifient aussi dans Réglages → Mots-clés).
- `parametres.yaml` — seuils, délais, sources, mode de téléchargement des DCE.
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
   - désactivé (défaut) : DCE signalé **« récupération manuelle »** ; déposez-le sur la ligne du marché
     (onglet Marchés) puis « Ré-analyser les dossiers déposés » ;
   - activé (Réglages → Compte du portail → « Télécharger automatiquement les DCE ») : l'outil se connecte avec le
     compte LAMEMO et télécharge les DCE des marchés pertinents.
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
