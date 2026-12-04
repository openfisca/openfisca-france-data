# OpenFisca-France-Data sur l'infrastructure LexImpact

Ce dossier contient les fichiers utilisés pour lancer OpenFisca-France-Data sur les données dans l'infrastructure LexImpact.

## Ce qui a changé

Les données ERFS-FPR sont sur **NannyOgg**, le serveur qui sert de coffre-fort aux données protégées. La forge GitLab n'y a aucun accès : l'ancienne CI GitLab (`.gitlab-ci.yml`) a été supprimée.

Seules les personnes habilitées (accès CASD) peuvent faire tourner du code sur ces données. NannyOgg **tire** donc lui-même les commits que l'une d'elles a approuvés par une **étiquette Git signée**. Il construit les données et lance les tests, sans rien recevoir de la forge. Simu-État fonctionne de la même façon.

| Avant (CI GitLab, runner avec les données montées) | Maintenant |
|---|---|
| `test` (`make test`), `check-version-and-changelog` | CI GitHub du dépôt OpenFisca, sans données |
| `build docker image` (Docker Hub) | Image construite sur NannyOgg pour chaque commit, jamais publiée |
| `copy_previous_build_collections`, `input_data-*`, `diagnostics`, `aggregates-*`, `build_and_test_pote` | Sur NannyOgg, à chaque étiquette signée `donnees-*` |
| `build_collection`, `clean_folder` (manuels) | Sur NannyOgg, à la main, par une personne habilitée |
| `build_conda_package` | Supprimé : rien n'est publié depuis le coffre |
| Artefacts et journaux dans GitLab | Dans le coffre uniquement |

## Contenu

| Fichier | Rôle |
|---|---|
| `pipeline.sh` | Les jobs. Tourne **dans le conteneur** lancé par NannyOgg, pas à la main |
| `openfisca_survey_manager_raw_data.ini` | Emplacement des données brutes ERFS-FPR, par année |
| `openfisca_survey_manager_config.ini` | Modèle de configuration d'openfisca-survey-manager (`BRANCH_NAME` est remplacé par le dossier de sortie) |
| `openfisca_france_data_config.ini` | Modèle de configuration d'openfisca-france-data (dossier des figures) |
| `pote_openfisca_survey_manager_config.ini` | Configuration du test POTE sur données fictives |
| `empty_openfisca_erfs_fpr.json` | Collection `openfisca_erfs_fpr` vide, pour démarrer une branche |

Le côté NannyOgg (compte de service, vérification des étiquettes, image, timer) est dans le dépôt **devops**, `ansible/nanny_ogg/` : playbook `tasks/openfisca_france_data.yml`, script `templates/ofd-tester.sh.j2`. Procédure d'exploitation : `notes_installations/refonte_2026/NannyOgg_install.md`, section 12.

## Lancer le pipeline : signer une étiquette

Réservé aux personnes habilitées. Signer une étiquette, c'est approuver l'exécution de ce commit sur l'ERFS : relire le code avant.

```bash
git fetch origin
# Sur le commit à construire et tester
git tag -s -m "Données ERFS-FPR" donnees-$(date +%Y%m%d-%H%M)
# Un simple « git push » ne pousse pas les étiquettes
git push origin donnees-<AAAAMMJJ-HHMM>
```

Pousser l'étiquette sur `git.leximpact.dev` seulement, **pas sur GitHub** : les scripts de version du dépôt OpenFisca prennent la dernière étiquette pour un numéro de version.

Dans les 5 minutes, NannyOgg trouve l'étiquette, construit l'image du commit et lance le pipeline. Le pipeline complet est long (plusieurs heures quand la collection est à reconstruire).

NannyOgg refuse une étiquette :

- **légère** (sans `-s`) ;
- **signée par une clé** absente de sa liste. Seules les clés **SSH** sont acceptées, pas GPG. La liste est celle de Simu-État : `nannyogg_simu_etat_signataires`, dans `ansible/nanny_ogg/vars/main.yml` du dépôt devops ;
- **renommée sur la forge** : le nom est dans l'objet signé ;
- **plus ancienne** que la dernière étiquette acceptée.

Une étiquette refusée, ou dont le pipeline échoue, n'est pas retentée : après correction, il faut en signer une nouvelle.

Configurer la signature SSH, une fois par poste :

```bash
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/<clé>.pub
git config --global tag.gpgsign true
```

## Dossier de sortie

Comme avec l'ancienne CI, chaque branche a son dossier dans `/srv/protege/donnees/output/openfisca-france-data/` :

| Commit étiqueté | Dossier |
|---|---|
| Déjà dans `master` | `master` |
| Tête d'une branche `ma_branche` | `ma_branche` (un `/` devient `_`) |
| Ni l'un ni l'autre | `commit-<12 premiers caractères du sha>` |

Une branche qui n'a pas encore de dossier reprend la collection de `master` (`copy_previous_build_collections`).

## Jobs

Une étiquette lance `all`, qui enchaîne dans cet ordre et s'arrête au premier échec :

| Job | Ce qu'il fait |
|---|---|
| `copy_previous_build_collections` | Reprend la collection de `master` si le dossier de sortie n'en a pas. Ne fait rien sur `master` |
| `input_data [années]` | `build-erfs-fpr` : transforme l'enquête en données d'entrée d'OpenFisca-France. Par défaut 2019, 2022 et 2023 |
| `diagnostics [année]` | `compare-erfs-fpr-input` : figures comparant les entrées à l'enquête. Par défaut 2023 |
| `aggregates [années]` | `test_aggregates.py` : compare les agrégats aux valeurs de référence. Par défaut 2022 et 2023 |
| `pote` | `build-pote` et son test, sur des données fictives |

Un job ne se lance qu'à la main (voir ci-dessous) :

| Job | Ce qu'il fait |
|---|---|
| `build_collection` | **Supprime le dossier de sortie**, puis reconstruit la collection `erfs_fpr` depuis les données brutes (2 à 4 h). À faire sur `master` quand une année est ajoutée |

Les années par défaut sont en tête de `pipeline.sh`.

## Lancer un job à la main, tester une branche

Réservé aux personnes habilitées, sur NannyOgg, coffre ouvert. Pas d'étiquette : c'est la personne connectée qui désigne le commit.

```bash
ssh nannyogg
sudo machinectl shell ofd-test@
T=/usr/local/lib/openfisca-france-data/ofd-tester

$T --tester ma_branche                          # pipeline complet de la branche
$T --tester ma_branche -- input_data 2023       # un seul job
$T --tester master -- build_collection          # reconstruire la collection de master
$T --tester <sha> --dossier essai               # choisir le dossier de sortie
```

Le pipeline complet dure des heures : le lancer dans `tmux`, ou par `systemd-run --user --unit ofd-manuel $T --tester ma_branche` pour qu'il survive à une déconnexion.

## Consulter les résultats

Journaux et sorties peuvent contenir des montants issus de l'ERFS : ils restent dans le coffre et ne remontent pas dans la forge.

```bash
ssh nannyogg
sudo machinectl shell ofd-test@
journalctl --user -u ofd-tester                 # déroulé : étiquette, image, résultat
ls -t /srv/protege/travail/ofd-test/tests/      # un dossier par passage
less /srv/protege/travail/ofd-test/tests/<date>-<sha>/pipeline.log
```

Sorties, dans `/srv/protege/donnees/output/openfisca-france-data/<dossier>/` :

| Chemin | Produit par |
|---|---|
| `data_collections/erfs_fpr.json`, `data_output/erfs_fpr_<année>.h5` | `build_collection` |
| `openfisca_survey_manager_config-after-build-collection.ini` | `build_collection` |
| `data_collections/openfisca_erfs_fpr.json`, `data_output/openfisca_erfs_fpr_<année>.h5` | `input_data` |
| `openfisca_survey_manager_config_input_data-after-build-erfs-fprs-<année>.ini` | `input_data` |
| `tests/aggregates_erfs_fpr_<année>.csv` | `aggregates` |
| `tests/figures_directory/` | `diagnostics` |

## Fonctionnement

À chaque passage, `ofd-tester` (compte de service `ofd-test`, Podman rootless) :

1. met à jour son clone en HTTPS anonyme et vérifie l'étiquette ;
2. construit l'image `localhost/openfisca-france-data:<commit>` : le code du commit et ses dépendances, aucune donnée ;
3. lance `tests/leximpact/pipeline.sh` de ce commit dans un conteneur **sans réseau** : le code testé ne peut rien envoyer dehors.

Les données sont montées aux chemins de l'ancienne CI. Les `.ini` et `.json` déjà produits restent donc valables :

| Sur NannyOgg | Dans le conteneur | Accès |
|---|---|---|
| `/srv/protege/donnees/input/erfs-fpr` | `/mnt/data-in/erfs-fpr` | lecture seule |
| `/srv/protege/donnees/output/openfisca-france-data` | `/mnt/data-out/openfisca-france-data` | écriture |

Le conteneur ne voit ni les autres enquêtes, ni les extractions CASD, ni les données de Simu-État.

## Ajouter une année

1. Déposer les données brutes dans `/srv/protege/donnees/input/erfs-fpr/<année>/` (personne habilitée).
2. Ajouter la ligne dans `openfisca_survey_manager_raw_data.ini`, et l'année dans les listes en tête de `pipeline.sh`.
3. Reconstruire la collection : `ofd-tester --tester <branche> -- build_collection`, puis le pipeline complet.

## Points d'attention

- **Pas pendant une démo** : les workers de Simu-État tournent sur la même machine (32 Go). Le pipeline tourne en priorité basse et partage un verrou avec les sauvegardes, mais il ajoute un gros pic de mémoire.
- **Dépendances non figées** : l'image installe les dernières versions autorisées par `setup.py` au moment de sa construction. Deux commits construits à des dates différentes peuvent donc différer par leurs dépendances.
- **Pas de retour dans la forge** : le résultat n'apparaît ni sur la MR ni sur le commit. Il faut aller le lire sur NannyOgg.
