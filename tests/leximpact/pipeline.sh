#!/usr/bin/env bash
#
# Construction et tests d'OpenFisca-France-Data sur les données ERFS-FPR.
#
# Ce script tourne DANS le conteneur lancé par `ofd-tester` sur NannyOgg (dépôt
# devops, ansible/nanny_ogg). Il ne se lance pas à la main : voir README.md.
# Il reprend les jobs de l'ancienne CI GitLab, qui n'a plus accès aux données.
#
# Usage : tests/leximpact/pipeline.sh [job] [années…]
#
#   all                              (défaut) copy_previous_build_collections,
#                                    input_data, diagnostics, aggregates, pote
#   copy_previous_build_collections  reprend la collection de master si le
#                                    dossier de sortie n'en a pas
#   build_collection                 SUPPRIME le dossier de sortie, puis
#                                    reconstruit la collection erfs_fpr depuis
#                                    les données brutes (2 à 4 h)
#   input_data [années]              build-erfs-fpr
#   diagnostics [année]              compare-erfs-fpr-input
#   aggregates [années]              test_aggregates.py
#   pote                             build-pote et son test, sur données fictives
#
# Variables fournies par ofd-tester :
#   OUT_FOLDER   dossier de sortie, sous ROOT_FOLDER (master, ou le nom de la branche)
#   ROOT_FOLDER  /mnt/data-out/openfisca-france-data
# Les données brutes sont montées en lecture seule sur /mnt/data-in/erfs-fpr.

set -euo pipefail

# Années traitées par « all ». Les données brutes de chaque année sont déclarées
# dans openfisca_survey_manager_raw_data.ini.
ANNEES_INPUT_DATA="2019 2022 2023"
ANNEES_AGGREGATES="2022 2023"
ANNEE_DIAGNOSTICS="2023"
# Années sans fichier plat erfs_flat_<année>.h5, et dont les CSV d'agrégats vont
# dans tests/ (comme dans l'ancienne CI).
ANNEES_RECENTES=" 2022 2023 "

ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$(cd "$ICI/../.." && pwd)"
ROOT_FOLDER="${ROOT_FOLDER:-/mnt/data-out/openfisca-france-data}"
: "${OUT_FOLDER:?OUT_FOLDER doit désigner le dossier de sortie}"
# OUT_FOLDER sert dans des « rm -rf » et des « sed » : pas de « / » ni de point initial
[[ "$OUT_FOLDER" =~ ^[A-Za-z0-9_-][A-Za-z0-9._-]*$ ]] \
    || { echo "ERREUR : OUT_FOLDER='$OUT_FOLDER' invalide." >&2; exit 1; }
SORTIE="$ROOT_FOLDER/$OUT_FOLDER"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/openfisca-survey-manager"

erreur() { echo "ERREUR : $*" >&2; exit 1; }
titre() { printf '\n========== %s  %s ==========\n' "$(date +%T)" "$*"; }

[[ -d "$ROOT_FOLDER" ]] || erreur "$ROOT_FOLDER n'est pas monté."
mkdir -p "$CONFIG"
cp "$ICI/openfisca_survey_manager_raw_data.ini" "$CONFIG/raw_data.ini"
cd "$SRC"

job_copy_previous_build_collections() {
    titre "copy_previous_build_collections"
    local master="$ROOT_FOLDER/master"
    if [[ "$OUT_FOLDER" == master ]]; then
        echo "Sur master : rien à copier."
    elif [[ -f "$SORTIE/data_collections/erfs_fpr.json" ]]; then
        echo "$SORTIE a déjà sa collection."
    else
        [[ -f "$master/data_collections/erfs_fpr.json" ]] \
            || erreur "pas de collection dans $master : lancer build_collection sur master."
        [[ ! -e "$SORTIE" ]] \
            || erreur "$SORTIE existe sans collection : le supprimer, ou lancer build_collection."
        mkdir -p "$SORTIE/data_collections" "$SORTIE/data_output"
        cp "$master/openfisca_survey_manager_config-after-build-collection.ini" "$SORTIE/"
        sed -i "s/master/$OUT_FOLDER/" "$SORTIE/openfisca_survey_manager_config-after-build-collection.ini"
        cp "$master/data_collections/erfs_fpr.json" "$SORTIE/data_collections/erfs_fpr.json"
        cp "$ICI/empty_openfisca_erfs_fpr.json" "$SORTIE/data_collections/openfisca_erfs_fpr.json"
        echo "Collection de master copiée dans $SORTIE."
    fi
}

job_build_collection() {
    titre "build_collection"
    [[ -d /mnt/data-in/erfs-fpr ]] || erreur "/mnt/data-in/erfs-fpr n'est pas monté."
    rm -rf "$SORTIE"
    mkdir -p "$SORTIE/data_collections" "$SORTIE/data_output"
    cp "$ICI/openfisca_survey_manager_config.ini" "$CONFIG/config.ini"
    sed -i "s/BRANCH_NAME/$OUT_FOLDER/" "$CONFIG/config.ini"
    echo '{"name": "erfs_fpr", "surveys": {}}' > "$SORTIE/data_collections/erfs_fpr.json"
    cp "$ICI/empty_openfisca_erfs_fpr.json" "$SORTIE/data_collections/openfisca_erfs_fpr.json"
    cat "$CONFIG/config.ini" "$CONFIG/raw_data.ini"
    build-collection -c erfs_fpr -d -m -v -p "$CONFIG/"
    cp "$CONFIG/config.ini" "$SORTIE/openfisca_survey_manager_config-after-build-collection.ini"
}

job_input_data() {
    local annee
    # shellcheck disable=SC2086
    [[ $# -gt 0 ]] || set -- $ANNEES_INPUT_DATA
    for annee in "$@"; do
        titre "input_data $annee"
        cp "$SORTIE/openfisca_survey_manager_config-after-build-collection.ini" "$CONFIG/config.ini"
        if [[ "$ANNEES_RECENTES" == *" $annee "* ]]; then
            build-erfs-fpr -y "$annee"
        else
            build-erfs-fpr -y "$annee" -f "$SORTIE/data_output/erfs_flat_$annee.h5"
        fi
        cp "$CONFIG/config.ini" "$SORTIE/openfisca_survey_manager_config_input_data-after-build-erfs-fprs-$annee.ini"
    done
}

job_diagnostics() {
    local annee="${1:-$ANNEE_DIAGNOSTICS}"
    titre "diagnostics $annee"
    cp "$SORTIE/openfisca_survey_manager_config_input_data-after-build-erfs-fprs-$annee.ini" "$CONFIG/config.ini"
    local config_ofd="${XDG_CONFIG_HOME:-$HOME/.config}/openfisca-france-data"
    mkdir -p "$config_ofd"
    cp "$ICI/openfisca_france_data_config.ini" "$config_ofd/config.ini"
    sed -i "s/BRANCH_NAME/$OUT_FOLDER/" "$config_ofd/config.ini"
    compare-erfs-fpr-input -u -s -v
    echo "Figures : $SORTIE/tests/figures_directory"
}

job_aggregates() {
    local annee destination travail
    # shellcheck disable=SC2086
    [[ $# -gt 0 ]] || set -- $ANNEES_AGGREGATES
    for annee in "$@"; do
        titre "aggregates $annee"
        cp "$SORTIE/openfisca_survey_manager_config_input_data-after-build-erfs-fprs-$annee.ini" "$CONFIG/config.ini"
        destination="$SORTIE/data_output"
        [[ "$ANNEES_RECENTES" == *" $annee "* ]] && destination="$SORTIE/tests"
        # Les CSV sont écrits dans le dossier courant
        travail="$(mktemp -d)"
        (cd "$travail" && python "$SRC/tests/erfs_fpr/integration/test_aggregates.py" --year "$annee")
        mkdir -p "$destination"
        cp "$travail"/*.csv "$destination"
        rm -rf "$travail"
    done
}

job_pote() {
    titre "pote (données fictives)"
    cp "$ICI/pote_openfisca_survey_manager_config.ini" "$CONFIG/config.ini"
    python tests/pote/create_fake_data.py -y 2023 -p /tests/pote/fake_data/raw/
    build-pote -y 2023 -c "$CONFIG/"
    pytest -p no:cacheprovider tests/pote/test_pote_survey_scenario.py
}

job_all() {
    job_copy_previous_build_collections
    job_input_data
    job_diagnostics
    job_aggregates
    job_pote
}

job="${1:-all}"
shift || true
case "$job" in
    all) job_all ;;
    copy_previous_build_collections) job_copy_previous_build_collections ;;
    build_collection) job_build_collection ;;
    input_data) job_input_data "$@" ;;
    diagnostics) job_diagnostics "$@" ;;
    aggregates) job_aggregates "$@" ;;
    pote) job_pote ;;
    *) erreur "job inconnu : $job" ;;
esac
titre "« $job » terminé avec succès (sorties : $SORTIE)"
