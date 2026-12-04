import os

from xdg import BaseDirectory

from openfisca_france_data.pote.survey_scenario import PoteSurveyScenario

# Under pytest, openfisca_survey_manager's default_config_files_directory points to its own
# test fixtures (tests/data_files), which do not know the 'pote' collection.
# build-pote writes the collection to the user config directory (see .gitlab-ci.yml),
# so we read it from there (overridable with OPENFISCA_SURVEY_MANAGER_CONFIG_DIR).
pote_config_files_directory = os.environ.get(
    "OPENFISCA_SURVEY_MANAGER_CONFIG_DIR",
    BaseDirectory.save_config_path("openfisca-survey-manager"),
    )


def test_pote_survey_scenario(period=2023, config_file_directory=pote_config_files_directory):
    survey_scenario = PoteSurveyScenario(period = period, config_files_directory=config_file_directory, annee_donnees=period)
    assert survey_scenario.simulations['baseline'].compute_aggregate('irpp_economique', period=period, weighted = False) is not None, "La simulation ne s'est pas bien passée"
