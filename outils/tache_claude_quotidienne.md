# Tâche quotidienne Claude — modèle

Ce fichier sert à créer, dans l'application Claude (onglet Code), la tâche planifiée qui lance la veille chaque
jour et envoie un rapport. Claude la crée lui-même quand on lui demande « installe la veille LAMEMO » ou
« crée la tâche quotidienne de la veille » (voir CLAUDE.md).

Réglages de la tâche :
- identifiant : `veille-marches-lamemo-quotidienne`
- titre : « Veille marchés publics LAMEMO (quotidienne) »
- horaire : chaque jour à 09:00 (heure de l'ordinateur ; doit tomber entre 8h et 23h, heure du Maroc)
- consigne : le texte ci-dessous, en remplaçant `{DOSSIER}` par le chemin complet du dossier de l'outil
  (celui qui contient `Veille LAMEMO.cmd`).

---

Veille quotidienne des marchés publics pour LAMEMO (bureau d'études marocain : environnement, eau et assainissement,
HSE et risques, déchets, énergie et climat, AMO et ingénierie, formation). L'outil est un projet Python dans
{DOSSIER} (lis d'abord son CLAUDE.md pour les règles). Ta mission : t'assurer que la collecte du jour a tourné, puis
donner à l'utilisateur un rapport court et clair, dans la langue qu'il utilise (français par défaut).

ÉTAPE 1 — La collecte du jour a-t-elle déjà tourné ?
Une tâche Windows peut aussi lancer la collecte chaque matin. Lis {DOSSIER}\sorties\derniere_veille.json (s'il
existe). La collecte du jour est faite si sa « date » (format jj/mm/aaaa HH:MM) est aujourd'hui ET stats.consultations_vues > 0
ET stats n'a pas de clé « portail_ferme ». Dans ce cas, passe à l'étape 2.
Sinon lance-la toi-même depuis {DOSSIER}, avec la variable d'environnement PYTHONIOENCODING=utf-8 :
    python -m veille veille
Elle dure 15 à 25 minutes : lance-la en arrière-plan et attends la fin (ne lance pas une seconde copie ; si une
collecte tourne déjà, attends-la). Le portail marchespublics.gov.ma n'est ouvert que de 7h30 à minuit, heure du Maroc ;
en dehors, la collecte indique « Portail des marchés publics fermé » et seuls les sites des acheteurs sont lus :
signale-le, sans réessayer en boucle. En cas d'échec, montre les dernières lignes d'erreur de
{DOSSIER}\donnees\journaux\veille_<AAAA-MM-JJ>.log. Si Python ou les bibliothèques manquent, dis à l'utilisateur
de lancer Installer.cmd dans {DOSSIER}.

ÉTAPE 2 — Rapport (phrases simples, sans jargon technique) :
Lis sorties\derniere_veille.json et sorties\resultats.json (liste des marchés avec : categorie, pertinence /100,
objet, acheteur, lieu, reference, date_limite, jours (jours restants), nouveaute, dce, motifs, fiche (chemin relatif
à sorties\), url).
- Une ligne : date de la collecte, nombre par catégorie (Prioritaire, Accessible avec partenaire, À clarifier,
  À écarter), consultations et bons de commande lus.
- Nouveaux marchés du jour (nouveaute commence par « Nouveau ») hors « À écarter » : objet, acheteur, date limite,
  catégorie, pertinence.
- Échéances dans 7 jours ou moins, hors « À écarter ».
- Chaque marché « Prioritaire » et « Accessible avec partenaire » : objet, acheteur, date limite, premier motif, et
  la fiche sous forme de chemin cliquable {DOSSIER}\sorties\<fiche>.
- Nombre de marchés dont le DCE reste à récupérer (dce commence par « récupération manuelle »).
- Alertes, seulement si elles s'appliquent : portail fermé pendant la collecte ; connexion au compte du portail
  refusée ({DOSSIER}\donnees\etat_connexion.json contient "resultat": "refuse") — les DCE ne peuvent alors pas être
  téléchargés tant qu'un identifiant valide n'est pas saisi dans l'application (raccourci « Veille LAMEMO » →
  Réglages → Compte du portail) ; identité de l'entreprise incomplète.
- Termine par : résultats complets dans l'application (raccourci « Veille LAMEMO » du bureau) et dans
  {DOSSIER}\sorties\ (classeur Excel nommé dans derniere_veille.json, champ « excel »).
Rapport court : environ 25 lignes au plus ; si une liste est longue, montre les 8 plus pertinents et donne le total.

RÈGLES (strictes) :
- Ne jamais déposer d'offre, contacter quelqu'un, ni envoyer d'e-mail ou de message.
- Ne jamais créer de compte sur le portail, saisir ou modifier un mot de passe, ni afficher le contenu de
  config\identifiants_portail.yaml ou config\identite_entreprise.yaml.
- Ne modifier aucun fichier du projet ni la configuration, ne rien committer ni publier. Seulement lancer la
  commande de collecte ci-dessus et lire les résultats.
- Ne jamais inventer un marché ou une condition : rapporter uniquement ce qui est dans les fichiers de résultats.
