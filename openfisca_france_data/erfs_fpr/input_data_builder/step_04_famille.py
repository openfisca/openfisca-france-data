import gc
import logging
import numpy as np
import pandas as pd

from openfisca_survey_manager.temporary import temporary_store_decorator  # type: ignore
from openfisca_france_data.utils import assert_dtype
from openfisca_france_data.smic import smic_horaire_brut


log = logging.getLogger(__name__)

AGE_RSA = 25


@temporary_store_decorator(file_name = 'erfs_fpr')
def build_famille(temporary_store = None, year = None):
    """
    Création des familles
    Création des variables 'idfam' and 'quifam'
    """

    assert temporary_store is not None
    assert year is not None

    skip_enfants_a_naitre = True
    kind = 'erfs_fpr'

    log.info(' [1] Preparing the data base')
    log.info(' [1.1] Getting individuals')

    indivi = temporary_store['individus_{}'.format(year)]

    # Si on pense qu'on ne peut pas récupérer les enfants à naître
    if skip_enfants_a_naitre:
        log.info(" [1.2] Skipping enfants à naître")
        enfants_a_naitre = None
    else:
        if year < 2013:
            lpr = "lpr"
        else:
            lpr = "lprm"
        lien = 'lien' if year < 2013 else 'lienprm'  # TODO: attention pas les mêmes modalités
        log.info(" [1.2] Récupération des enfants à naître")
        cohab = 'cohab' if year < 2013 else "coured"
        agepr = 'agepr' if year < 2013 else "ageprm"
        retrai = 'retrai' if year < 2013 else "ret"
        individual_variables = [
            'acteu',
            'actrec',
            'agepf',
            agepr,
            cohab,
            'contra',
            'declar1',
            'forter',
            'ident',
            lien,
            lpr,
            'mrec',
            'naia',
            'naim',
            'noi',
            'noicon',
            'noidec',
            'noimer',
            'noindiv',
            'persfip',
            'quelfic',
            retrai,
            'rga',
            'rstg',
            'sexe',
            'stc',
            'titc',
            'year',
            'ztsai',
            'wprm',
            ] + (["noiper"] if "noiper" in indivi.columns else [])

        enfants_a_naitre = temporary_store['enfants_a_naitre_{}'.format(year)][individual_variables].copy()
        enfants_a_naitre.drop_duplicates('noindiv', inplace = True)

        ean_avant = len(enfants_a_naitre.index)
        enfants_a_naitre = enfants_a_naitre.loc[enfants_a_naitre[lpr] == 3].copy()
        enfants_a_naitre = enfants_a_naitre.loc[~(enfants_a_naitre.noindiv.isin(indivi.noindiv.values))].copy()
        ean_apres = len(enfants_a_naitre.index)

        log.debug("Il y a {} ({}) enfants à naitre avant (après) avoir retiré ceux qui ne sont pas enfants de la personne de référence".format(ean_avant, ean_apres))

    individus = create_familles(indivi = indivi, year = year, kind = kind, enfants_a_naitre = enfants_a_naitre,
        skip_enfants_a_naitre = skip_enfants_a_naitre)

    temporary_store['individus_{}'.format(year)] = individus


# steps

def create_familles(indivi = None, year = None, kind = 'erfs_fpr', enfants_a_naitre = None,
        skip_enfants_a_naitre = True):
    """
    On essaie de repérer un type de famille, à chaque fois.
    Le réliquat on le met où on peut.

    TODO : jeter un oeil à comment INES l'a fait
    """
    assert indivi is not None
    assert year is not None
    assert (enfants_a_naitre is not None) or skip_enfants_a_naitre

    complete_indivi(indivi, year)

    base = famille_1(
        indivi = indivi,
        kind = kind,
        enfants_a_naitre = enfants_a_naitre,
        skip_enfants_a_naitre = True,
        year = year,
        )

    base, famille, personne_de_reference = famille_2(
        base = base,
        year = year,
        )

    base, famille = famille_3(
        base = base,
        famille = famille,
        kind = kind,
        year = year,
        )

    base, famille = famille_5(
        base = base,
        famille = famille,
        kind = kind,
        year = year,
        )

    base, famille = famille_6(
        base = base,
        famille = famille,
        personne_de_reference = personne_de_reference,
        kind = kind,
        year = year,
        )

    # here 17000919 is removed bc. "no chef de famille" - but famille df is not returned
    # so these obs are still in the famille data. return famille df as well? check implications
    # or simply remove manually afterwarfs/workaround
    individus = famille_7(
        base = base,
        famille = famille,
        indivi = indivi,
        kind = kind,
        year = year,
        )

    return individus


def complete_indivi(indivi, year):
    indivi['year'] = year
    # indivi["noidec"] = indivi["declar1"].str[0:2].copy()  # Not converted to int because some NaN are present

    indivi["agepf"] = (
        (indivi.naim < 7) * (indivi.year - indivi.naia) +
        (indivi.naim >= 7) * (indivi.year - indivi.naia - 1)
        )

    try:
        try:
            selection_enfant_en_nourrice = (indivi.lien == 6) & (indivi.agepf < 16)
        except Exception:
            selection_enfant_en_nourrice = (indivi.lienprm == 6) & (indivi.agepf < 16)
    except Exception:
        selection_enfant_en_nourrice = (indivi.lprm == 6) & (indivi.agepf < 16)

    nb_enfants_en_nourrice = selection_enfant_en_nourrice.sum()

    if nb_enfants_en_nourrice > 0:
        indivi = indivi[~(selection_enfant_en_nourrice)].copy()
        log.debug("{} enfants en nourrice sont exlus".format(nb_enfants_en_nourrice.sum()))

    # for series_name in ['agepf']:  # , 'noidec']:  # integer with NaN
    #     assert_dtype(indivi[series_name], "object")


def famille_1(indivi = None, kind = 'erfs_fpr', enfants_a_naitre = None, skip_enfants_a_naitre = True, year = None):
    """
    Préparation de la base de travail
    """
    assert indivi is not None
    assert (enfants_a_naitre is not None) or (skip_enfants_a_naitre)
    assert year is not None
    # TODO check if we can remove acteu forter etc since dealt with in 01_pre_proc
    smic = smic_horaire_brut[year]

    # PB with vars "agepf"  "noidec" "year"  NOTE: quels problèmes ? JS

    log.info(" [1.3] création de la base complète")

    if skip_enfants_a_naitre:
        base = indivi.copy()
    else:
        base = pd.concat([indivi, enfants_a_naitre])

    log.debug("base contient {} lignes ".format(len(base.index)))

    base['noindiv'] = (100 * base.ident + base['noi']).astype(int)
    base['moins_de_15_ans_inclus'] = base.agepf < 16
    base['jeune_non_eligible_rsa'] = (base.agepf >= 16) & (base.agepf < AGE_RSA)
    base['jeune_eligible_rsa'] = base.agepf >= AGE_RSA

    if kind == 'erfs_fpr':
        base['salaire_de_base'] = base['salaire_de_base'].fillna(0)
        base['smic55'] = base.salaire_de_base >= (smic * 151 * 12 * 0.55)  # 55% du smic mensuel brut
    else:
        base['ztsai'] = base['ztsai'].fillna(0)
        base['smic55'] = base.ztsai >= (smic * 151 * 12 * 0.55)  # 55% du smic mensuel brut

    base['famille'] = 0
    base['kid'] = False

    for series_name in ['kid', 'moins_de_15_ans_inclus', 'jeune_non_eligible_rsa', 'jeune_eligible_rsa', 'smic55']:
        assert_dtype(base[series_name], "bool")
    try:
        assert_dtype(base.famille, "int")
    except Exception:
        assert_dtype(base.famille, "int64")

    # TODO: remove or clean from NA assert_dtype(base.ztsai, "int")
    return base


def famille_2(base, year = None):
    assert year is not None
    log.info(" [2] On cherche les enfants ayant père et/ou mère comme personne de référence et conjoint")

    # nom de la variable 'lpr' selon le millésime (Lien à la personne de référence du ménage/logement)
    # il semble qu'en 2021, l'identifiant soit rattaché au logement et non au ménage ; 
    # dans la description des variables, on a ident (logement) et identm (ménage) mais seul ident21 est présent dans la table
    # sans cette modification, on a une erreur car :
    #   -  on a plusieurs personnes de reference pour un même identifiant 
    #   ce qui entraine une erreur dans le merge ci-dessous de nof01 et personne_de_reference car la nof01 mergée contient plus de lignes que nof01 avant merge, ce qui provoque un problème dans la fonction de control_04
    # voir comment régler ce problème pour 2021 et retrouver l'identifiant ménage 
    if year >= 2021: 
        lpr = "lprl"
    elif year >= 2013:
        lpr = "lprm"
    else:
        lpr = "lpr"

    # on copie la dataframe 'base' en ne conservant les personnes de références :
    personne_de_reference = base.loc[base[lpr] == 1, ['ident', 'noi']].copy()
    # on crée un numéro d'identifiant (AAAAAAAABB) :
    #   - IDENT     : Identifiant anonymisé de logement (AAAAAAAA)
    #   - NOI       : Identifiant de l'individu (BB)
    personne_de_reference['noifam'] = (100 * personne_de_reference.ident + personne_de_reference['noi']).astype(int)
    personne_de_reference = personne_de_reference[['ident', 'noifam']].copy()
    log.debug("length personne_de_reference : {}".format(len(personne_de_reference.index)))

    # on copie la dataframe 'base' en ne conservant que certaines catégories :
    nof01 = base.loc[
        base[lpr].isin([1, 2]) | # - les personnes de références et conjoints
        ((base[lpr] == 3) & (base.moins_de_15_ans_inclus)) | # - les enfants de la personne de référence ou du conjoint de 15 ans ou moins
        ((base[lpr] == 3) & base.jeune_non_eligible_rsa & (~base.smic55)) # - les enfants de la personne de référence ou du conjoint non éligible au rsa et salaire de base < 55% du smic
        ].copy()    
    log.debug('longueur de nof01 avant merge: {}'.format(len(nof01.index)))

    # on merge les dataframes nof01 et personne de reference
    nof01 = nof01.merge(personne_de_reference, on = 'ident', how = 'outer')
    nof01['famille'] = 10
    nof01['kid'] = (
        ((nof01[lpr] == 3) & (nof01.moins_de_15_ans_inclus)) |
        ((nof01[lpr] == 3) & (nof01.jeune_non_eligible_rsa) & ~(nof01.smic55))
        )
    for series_name in ['famille', 'noifam']:
        try:
            assert_dtype(nof01[series_name], "int")
        except Exception:
            assert_dtype(nof01[series_name], "int64")

    assert_dtype(nof01.kid, "bool")
    famille = nof01.copy()
    del nof01
    control_04(famille, base)

    log.info(" [2.1] Identification des couples non personne de référence ou conjoint de celle-ci")

    # On adopte une approche non genrée
    couple = subset_base(base, famille)
    cohab = 'cohab' if year < 2013 else ('coupl_men' if year > 2020 else 'coured') # coupl_men remplace coured
    couple = couple[(couple[cohab] == 1) & (couple[lpr] >= 3)].copy()
    # l'identifiant famille est lié au noi de le plus bas
    couple['noifam'] = np.minimum(
        (100 * couple.ident + couple.noi).astype(int),
        (100 * couple.ident + couple.noicon).astype(int)
        )

    # Recherche la présence de polyandes/polygames
    noindiv_conjoint = (100 * base.ident + base.noicon).astype(int)
    conjoints = base.loc[
        base.noindiv.isin(noindiv_conjoint),
        ['noindiv', 'ident', 'noi', lpr, 'noicon']
        ]
    if conjoints.noindiv.duplicated().sum() > 0:
        log.info("Nombre de personnes polyandres/polygames: {}".format(
            conjoints.duplicated().sum()
        ))
    del noindiv_conjoint

    couple['famille'] = 20
    for series_name in ['famille', 'noifam']:
        try:
            assert_dtype(couple[series_name], "int")
        except Exception:
            assert_dtype(couple[series_name], "int64")

    log.debug("Nombre de personnes vivant en couple sans être personne de référence ou conjoint: {} dont {} sans conjoints dans la base".format(
        len(couple), len(couple.loc[~((100 * couple.ident + couple.noicon).astype(int).isin(base.noindiv))])))

    famille = pd.concat([famille, couple])
    control_04(famille, base)
    return base, famille, personne_de_reference


def famille_3(base = None, famille = None, kind = 'erfs_fpr', year = None):

    # nom de la colonne du lien avec la personne de référence selon le millésime
    if year >= 2021: 
        lpr = "lprl"
    elif year >= 2013:
        lpr = "lprm"
    else:
        lpr = "lpr"

    assert base is not None
    assert famille is not None
    assert year is not None

    # à partir de 2021, plus de mère/père mais parent_1 et parent_2
    # on recrée une colonne 'noimer' pour numero identifiant mère :
    if year >= 2021:
        base['noimer'] = np.where(base['noipar1'] == 2, base['noipar1'], 0)
        base['noimer'] = np.where(base['noipar2'] == 2, base['noipar2'], base['noimer'])

    log.info(" [3] Récupération des personnes seules")
    log.info(" [3.1] personnes seules de catégorie 1")

    seul1 = base[~(base.noindiv.isin(famille.noindiv.values))].copy()
    cohab = 'cohab' if year < 2013 else ('coupl_log' if year > 2020 else 'coured') # coupl_log remplace coured

    seul1 = seul1[
        (seul1[lpr].isin([3, 4,5,6])) & ((seul1.jeune_non_eligible_rsa & seul1.smic55) | seul1.jeune_eligible_rsa) & (seul1[cohab] == 1) &
        (seul1.sexe == 2)].copy()

    log.debug("Il y a {} personnes seules de catégorie 1".format(len(seul1.index)))

    if len(seul1.index) > 0:
        seul1['noifam'] = (100 * seul1.ident + seul1.noi).astype(int)
        seul1['famille'] = 31
        for series_name in ['famille', 'noifam']:
            assert_dtype(seul1[series_name], "int")
        famille = pd.concat([famille, seul1])
        control_04(famille, base)

    log.info(" [3.1] personnes seules de catégorie 2")
    seul2 = base[~(base.noindiv.isin(famille.noindiv.values))].copy()
    seul2 = seul2[(seul2[lpr].isin([3, 4,5,6])) & seul2.jeune_non_eligible_rsa & seul2.smic55 & (seul2[cohab] != 1)].copy()
    log.debug("Il y a {} personnes seules de catégorie 2".format(
        len(seul2.index)))
    if len(seul2.index) > 0:
        seul2['noifam'] = (100 * seul2.ident + seul2.noi).astype(int)
        seul2['famille'] = 32

        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(seul2[series_name], "int")
            except Exception:
                assert_dtype(seul2[series_name], "int64")
        famille = pd.concat([famille, seul2])
        control_04(famille, base)

    log.info(" [3.3] personnes seules de catégorie 3")
    seul3 = subset_base(base, famille)
    seul3 = seul3[(seul3[lpr].isin([3, 4,5,6])) & seul3.jeune_eligible_rsa & (seul3[cohab] != 1)].copy()
    # TODO: CHECK erreur dans le guide méthodologique ERF 2002 lpr 3,4 au lieu de 3 seulement
    log.debug("Il y a {} personnes seules de catégorie 3".format(
        len(seul3.index)))
    if len(seul3.index) > 0:
        seul3['noifam'] = (100 * seul3.ident + seul3.noi).astype(int)
        seul3['famille'] = 33
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(seul3[series_name], "int")
            except Exception:
                assert_dtype(seul3[series_name], "int64")
        famille = pd.concat([famille, seul3])
        control_04(famille, base)

    log.info(" [3.4] personnes seules de catégorie 4")
    seul4 = subset_base(base, famille)
    assert seul4.noimer.notnull().all()
    if kind == 'erfs_fpr':
        seul4 = seul4[
            (seul4[lpr].isin([4,5,6])) &
            seul4.jeune_non_eligible_rsa &
            (~(seul4.smic55)) &
            # (seul4.noiper == 0) &
            (seul4.noimer == 0)
            ].copy()
    else:
        seul4 = seul4[
            (seul4[lpr].isin([4,5,6])) &
            seul4.jeune_non_eligible_rsa &
            (~(seul4.smic55)) &
            # (seul4.noiper == 0) &
            (seul4.noimer == 0) &
            (seul4.persfip == 'vous')
            ].copy()
    log.debug("Il y a {} personnes seules de catégorie 4".format(
        len(seul4.index)))

    if len(seul4.index) > 0:
        seul4['noifam'] = (100 * seul4.ident + seul4.noi).astype(int)
        seul4['famille'] = 34
        famille = pd.concat([famille, seul4])
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(seul4[series_name], "int")
            except Exception:
                assert_dtype(seul4[series_name], "int64")

    control_04(famille, base)

    log.info(" [4] traitement des enfants")
    log.info(" [4.1] enfant avec mère")

    avec_mere = subset_base(base, famille)
    avec_mere = avec_mere[
        (avec_mere[lpr].isin([4,5,6])) &
        (avec_mere.jeune_non_eligible_rsa | avec_mere.moins_de_15_ans_inclus) &
        (avec_mere.noimer > 0)
        ].copy()
    log.debug("Il y a {} enfants rattachés à leur mère".format(len(avec_mere.index)))

    avec_mere['noifam'] = (100 * avec_mere.ident + avec_mere.noimer).astype(int)
    avec_mere['famille'] = 41
    avec_mere['kid'] = True
    if len(avec_mere.index) > 0:
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(avec_mere[series_name], "int")
            except Exception:
                assert_dtype(avec_mere[series_name], "int64")

    # On récupère les mères des enfants (elles peuvent avoir plusieurs enfants et il faut unicité de l'identifiant)
    mere = (
        pd.DataFrame(avec_mere['noifam'].copy())
        .rename(columns = {'noifam': 'noindiv'})
        .drop_duplicates()
        .merge(base)
        )
    log.debug("qui sont au nombre de {}".format(len(mere)))

    mere['noifam'] = (100 * mere.ident + mere.noi).astype(int)
    mere['famille'] = 42
    for series_name in ['famille', 'noifam']:
        try:
            assert_dtype(mere[series_name], "int")
        except Exception:
            assert_dtype(mere[series_name], "int64")

    avec_mere = avec_mere[avec_mere.noifam.isin(mere.noindiv)].copy()
    famille = famille[~(famille.noindiv.isin(mere.noindiv.values))].copy()  # Avoid duplication in famille

    # On retrouve les conjoints des mères
    assert mere.noicon.notnull().all()
    conjoint_mere_id = mere.loc[mere.noicon > 0, ['ident', 'noicon', 'noifam']].copy()
    conjoint_mere_id['noindiv'] = (100 * conjoint_mere_id.ident + conjoint_mere_id.noicon).astype(int)
    log.debug("et dont les conjoints sont au nombre de {}".format(len(conjoint_mere_id)))
    conjoint_mere = (conjoint_mere_id[['noindiv', 'noifam']].copy()
        .merge(base)
        )
    conjoint_mere['famille'] = 43
    for series_name in ['famille', 'noifam']:
        try:
            assert_dtype(conjoint_mere[series_name], "int")
        except Exception:
            assert_dtype(conjoint_mere[series_name], "int64")

    famille = famille[~(famille.noindiv.isin(conjoint_mere.noindiv.values))].copy()  # Avoid duplication in famille
    famille = pd.concat([famille, avec_mere, mere, conjoint_mere], sort = True)
    del avec_mere, mere, conjoint_mere, conjoint_mere_id
    control_04(famille, base)

    log.info(" [4.2] enfants avec père")
    avec_pere = subset_base(base, famille)
    if "noiper" in base.columns:
        assert avec_pere.noiper.notnull().all()
        avec_pere = avec_pere[
            (avec_pere[lpr].isin([4,5,6])) &
            (avec_pere.jeune_non_eligible_rsa | avec_pere.moins_de_15_ans_inclus) &
            (avec_pere.noiper > 0)
            ].copy()
        log.debug("Il y a {} enfants rattachés à leur père".format(
            len(avec_pere.index)))
        avec_pere['noifam'] = (100 * avec_pere.ident + avec_pere.noiper).astype(int)
        #Check if father is in the database
        avec_pere = avec_pere[(avec_pere.noifam.isin(base.noindiv))].copy()
        avec_pere['famille'] = 44
        avec_pere['kid'] = True
        assert avec_pere['noifam'].notnull().all(), 'presence of NaN in avec_pere'
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(avec_pere[series_name], "int")
            except Exception:
                assert_dtype(avec_pere[series_name], "int64")

        assert_dtype(avec_pere.kid, "bool")

        pere = (
            pd.DataFrame(avec_pere['noifam'])
            .rename(columns = {'noifam': 'noindiv'})
            .drop_duplicates()
            .merge(base)
            )
        pere['noifam'] = (100 * pere.ident + pere.noi).astype(int)
        pere['famille'] = 45
        famille = famille[~(famille.noindiv.isin(pere.noindiv.values))].copy()  # Avoid duplication in famille

        # On récupère les conjoints des pères
        assert pere.noicon.notnull().all()
        conjoint_pere_id = pere.loc[pere.noicon > 0, ['ident', 'noicon', 'noifam']].copy()
        log.debug("et dont les conjoints sont au nombre de {}".format(
            len(conjoint_pere_id)))

        if len(conjoint_pere_id.index) > 0:
            conjoint_pere_id['noindiv'] = (100 * conjoint_pere_id.ident + conjoint_pere_id.noicon).astype(int)
            conjoint_pere = (conjoint_pere_id[['noindiv', 'noifam']].copy()
                .merge(base)
                )
            conjoint_pere['famille'] = 46
            for series_name in ['famille', 'noifam']:
                try:
                    assert_dtype(conjoint_pere[series_name], "int")
                except Exception:
                    assert_dtype(conjoint_pere[series_name], "int64")

            famille = famille[~(famille.noindiv.isin(conjoint_pere.noindiv.values))].copy()  # Avoid duplication in famille
            famille = pd.concat([famille, avec_pere, pere, conjoint_pere])
        else:
            conjoint_pere = None
            famille = pd.concat([famille, avec_pere, pere], sort = True)
        control_04(famille, base)

        del avec_pere, pere, conjoint_pere, conjoint_pere_id
    if kind == 'erfs_fpr':
        log.info(" [4.3] enfants avec déclarant (ignorée dans erfs_fpr)")
        pass
    else:
        log.info(" [4.3] enfants avec déclarant")
        avec_dec = subset_base(base, famille)
        avec_dec = avec_dec[
            (avec_dec.persfip == "pac") &
            (avec_dec[lpr].isin([4,5,6])) &
            (
                (avec_dec.jeune_non_eligible_rsa & ~(avec_dec.smic55)) | (avec_dec.moins_de_15_ans_inclus == 1)
                )
            ]
        avec_dec['noifam'] = (100 * avec_dec.ident + avec_dec.noidec.astype('int')).astype('int')
        avec_dec['famille'] = 47
        avec_dec['kid'] = True
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(avec_dec[series_name], "int")
            except Exception:
                assert_dtype(avec_dec[series_name], "int64")
        assert_dtype(avec_dec.kid, "bool")
        control_04(avec_dec, base)
        # on récupère les déclarants pour leur attribuer une famille propre
        declarant_id = pd.DataFrame(avec_dec['noifam'].copy()).rename(columns={'noifam': 'noindiv'})
        declarant_id.drop_duplicates(inplace = True)
        dec = declarant_id.merge(base)
        dec['noifam'] = (100 * dec.ident + dec.noi).astype(int)
        dec['famille'] = 48
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(dec[series_name], "int")
            except Exception:
                assert_dtype(dec[series_name], "int64")
        famille = famille[~(famille.noindiv.isin(dec.noindiv.values))].copy()
        famille = pd.concat([famille, avec_dec, dec])
        del dec, declarant_id, avec_dec
        control_04(famille, base)

    return base, famille


def famille_5(base = None, famille = None, kind = 'erfs_fpr', year = None):
    assert base is not None
    assert famille is not None
    assert year is not None
    smic = smic_horaire_brut[year]
    lien = 'lien' if year < 2013 else 'lienprm'  # TODO: attention pas les mêmes modalités
    lpr = 'lpr' if year < 2013 else 'lprm'
    cohab = 'cohab' if year < 2013 else "coured"
    agepr = 'agepr' if year < 2013 else "ageprm"
    retrai = 'retrai' if year < 2013 else "ret"
    if kind == 'erfs_fpr':
        log.info(" [5] Récupération des enfants fip (ignorée dans erfs_fpr)")
        pass
    else:
        log.info(" [5] Récupération des enfants fip")
        log.info(" [5.1] Création de la df fip")
        individual_variables_fip = [
            'acteu',
            'actrec',
            'agepf',
            agepr,
            cohab,
            'contra',
            'declar1',
            'forter',
            'ident',
            lien,
            lpr,
            'mrec',
            'naia',
            'naim',
            'noi',
            'noicon',
            'noidec',
            'noimer',
            'noindiv',
            'persfip',
            'quelfic',
            retrai,
            'rga',
            'rstg',
            'sexe',
            'stc',
            'titc',
            'year',
            'ztsai',
            ] + (["noiper"] if "noiper" in base.columns else [])
        # TODO: temporary_store is not defined here
        fip = temporary_store['fipDat_{}'.format(year)][individual_variables_fip].copy()
        # Variables auxilaires présentes dans base qu'il faut rajouter aux fip'
        # WARNING les noindiv des fip sont construits sur les ident des déclarants
        # pas d'orvelap possible avec les autres noindiv car on a des noi =99, 98, 97 ,...'
        fip['moins_de_15_ans_inclus'] = (fip.agepf < 16)
        fip['jeune_non_eligible_rsa'] = ((fip.agepf >= 16) & (fip.agepf < AGE_RSA))
        fip['jeune_eligible_rsa'] = (fip.agepf >= AGE_RSA)
        fip['smic55'] = (fip.ztsai >= smic * 151 * 12 * 0.55)
        fip['famille'] = 0
        fip['kid'] = False
        for series_name in ['kid', 'moins_de_15_ans_inclus', 'jeune_non_eligible_rsa', 'jeune_eligible_rsa', 'smic55']:
            assert_dtype(fip[series_name], "bool")
        for series_name in ['famille']:
            try:
                assert_dtype(fip[series_name], "int")
            except Exception:
                assert_dtype(fip[series_name], "int64")

        log.info(" [5.2] extension de base avec les fip")
        base_ = pd.concat([base, fip])
        enfant_fip = subset_base(base_, famille)
        enfant_fip = enfant_fip[
            (enfant_fip.quelfic == "FIP") & (
                (enfant_fip.agepf.isin([19, 20]) & ~(enfant_fip.smic55)) |
                ((enfant_fip.naia == enfant_fip.year - 1) & (enfant_fip.rga.astype('int') == 6))
                )
            ].copy()
        enfant_fip['noifam'] = (100 * enfant_fip.ident + enfant_fip.noidec).astype(int)
        enfant_fip['famille'] = 50
        enfant_fip['kid'] = True
        enfant_fip['ident'] = None  # TODO: should we really do this ?
        assert_dtype(enfant_fip.kid, "bool")
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(enfant_fip[series_name], "int")
            except Exception:
                assert_dtype(enfant_fip[series_name], "int64")
        control_04(enfant_fip, base)
        famille = pd.concat([famille, enfant_fip])
        base = pd.concat([base, enfant_fip])
        parent_fip = famille[famille.noindiv.isin(enfant_fip.noifam.values)].copy()
        assert (enfant_fip.noifam.isin(parent_fip.noindiv.values)).any(), \
            "{} doublons entre enfant_fip et parent fip !".format(
                (enfant_fip.noifam.isin(parent_fip.noindiv.values)).sum())
        parent_fip['noifam'] = parent_fip['noindiv'].values.copy()
        parent_fip['famille'] = 51
        parent_fip['kid'] = False
        log.debug("Contrôle de parent_fip")
        control_04(parent_fip, base)
        control_04(famille, base)
        famille = famille.merge(parent_fip, how='outer')
        del enfant_fip, fip, parent_fip

    assert not famille.duplicated().any()

    # TODO: clean this mess
    # manually removing a family (which year?)
    famille = famille[famille["noifam"] != 1402071301]
    if year == 2013:
        famille = famille[famille["noindiv"] != 1300584605]
        famille = famille[famille["noindiv"] != 1302648201]
    elif year == 2015:
        famille = famille[famille["noindiv"] != 1501024703]
    else :
        pass # no such issue detected on other years
    assert not famille.noindiv.duplicated().any()
    control_04(famille, base)
    return base, famille


def famille_6(base = None, famille = None, personne_de_reference = None, kind = 'erfs_fpr', year = None):
    assert base is not None
    assert famille is not None
    assert personne_de_reference is not None
    assert year is not None
    log.info(" [6] gestion des non attribués")
    log.info(" [6.1] non attribués type 1")
    non_attribue1 = subset_base(base, famille)
    lien = 'lien' if year < 2013 else ('lprm' if year >= 2021 else 'lienprm')  # TODO: attention pas les mêmes modalités
    subsetlienfamilial = list(range(1,5)) if year<2013 else list(range(6))
    agepr = 'agepr' if year < 2013 else "ageprm"
    if kind == 'erfs_fpr':
        non_attribue1 = non_attribue1[
            non_attribue1.moins_de_15_ans_inclus |
            (
                non_attribue1.jeune_non_eligible_rsa &
                (non_attribue1[lien].isin(subsetlienfamilial)) &
                (non_attribue1[agepr] >= 35)
                )
            ].copy()

    else:
        non_attribue1 = non_attribue1[
            (~(non_attribue1.quelfic != 'FIP')) &
            (
                non_attribue1.moins_de_15_ans_inclus |
                (
                    non_attribue1.jeune_non_eligible_rsa &
                    (non_attribue1[lien].isin(subsetlienfamilial)) &
                    (non_attribue1[agepr]>= 35)
                    )
                )
            ].copy()
    # On rattache les moins de 15 ans avec la PR (on a déjà éliminé les enfants en nourrice)
    log.debug("Il y a {} enfants non attribués de type 1".format(
        len(non_attribue1.index)))

    if len(non_attribue1.index) > 0:
        non_attribue1 = non_attribue1.merge(personne_de_reference)
        non_attribue1['famille'] = 61 * non_attribue1.moins_de_15_ans_inclus + 62 * ~(non_attribue1.moins_de_15_ans_inclus)
        non_attribue1['kid'] = True
        assert_dtype(non_attribue1.kid, "bool")
        try:
            assert_dtype(non_attribue1.famille, "int")
        except Exception:
            assert_dtype(non_attribue1.famille, "int64")
        famille = pd.concat([famille, non_attribue1], sort = True)
        control_04(famille, base)
        del personne_de_reference, non_attribue1

    log.info(" [6.2] non attribué type 2")
    if kind == 'erfs_fpr':
        non_attribue2 = base[~(base.noindiv.isin(famille.noindiv.values))].copy()
    else:
        non_attribue2 = base[(~(base.noindiv.isin(famille.noindiv.values)) & (base.quelfic != "FIP"))].copy()

    log.debug("Il y a {} enfants non attribués de type 2".format(
        len(non_attribue2.index)))
    if len(non_attribue2.index) > 0:
        non_attribue2['noifam'] = (100 * non_attribue2.ident + non_attribue2.noi).astype(int)
        non_attribue2['kid'] = False
        non_attribue2['famille'] = 63
        assert_dtype(non_attribue2.kid, "bool")
        for series_name in ['famille', 'noifam']:
            try:
                assert_dtype(non_attribue2[series_name], "int")
            except Exception:
                assert_dtype(non_attribue2[series_name], "int64")
        famille = pd.concat([famille, non_attribue2])
        control_04(famille, base)
        del non_attribue2

    return base, famille


# helpers

def control_04(dataframe, base):
    log.debug("longueur de la dataframe après opération : {}".format(len(dataframe)))

    if any(dataframe.duplicated(subset = 'noindiv')):
        log.debug("contrôle des doublons : il y a {} individus en double".format(
            dataframe.duplicated(subset = 'noindiv').sum()))
        # dataframe[dataframe.noindiv.duplicated()].to_csv("laoslasiecoule.csv")
        # lllt = dataframe[dataframe.noindiv.duplicated()]["noindiv"]
        # dataframe[dataframe.noindiv.isin(lllt)].to_csv("bronskibeat.csv")
    # log.info("contrôle des colonnes : il y a {} colonnes".format(len(dataframe.columns)))
    log.debug("Il y a {} identifiants de familles différentes".format(len(dataframe.noifam.unique())))
    assert not dataframe.noifam.isnull().any(), "{} noifam are NaN".format(dataframe.noifam.isnull().sum())

    log.debug("{} lignes dans dataframe vs {} lignes dans base".format(len(dataframe.index), len(base.index)))
    assert len(dataframe.index) <= len(base.index), "dataframe has too many rows compared to base"
    assert set(dataframe.noifam.unique()).issubset(set(base.noindiv)), \
        "The following {} are not in the dataframe: \n {}".format(
            len(dataframe.loc[~dataframe.noifam.isin(base.noindiv)]),
            dataframe.loc[~dataframe.noifam.isin(base.noindiv), ['noifam', 'famille']],
            )

    if 'quifam' in dataframe:
        famille_population = dataframe.query('quifam == 0').groupby('famille')['wprm'].sum()
        log.debug("famille :\n{}".format(
            famille_population / famille_population.sum()
            ))


def famille_7(base = None, famille = None, indivi = None, kind = 'erfs_fpr',
        skip_enfants_a_naitre = True, year = None):
    assert base is not None
    assert famille is not None
    assert indivi is not None
    assert year is not None
    log.info(" [7] Sauvegarde de la table famille")

    log.info(" [7.1] Mise en forme finale")
    # Defragment: famille is built through many successive column insertions upstream
    famille = famille.copy()
    famille['chef'] = (famille.noifam == (100 * famille.ident + famille.noi))
    assert_dtype(famille.chef, "bool")

    famille.reset_index(inplace = True)
    control_04(famille, base)

    log.info(" [7.2] création de la colonne rang")
    famille['rang'] = famille.kid.astype(int)
    while any(famille.loc[famille.rang != 0].duplicated(subset = ['rang', 'noifam'])):
        famille.loc[famille.rang != 0, 'rang'] += (
            famille[
                famille.rang != 0
                ]
            .duplicated(subset = ["rang", 'noifam']).values
            )

    log.info(" [7.3] création de la colonne quifam et troncature")
    log.debug("value_counts chef : \n {}".format(famille['chef'].value_counts()))
    log.debug("value_counts kid :' \n {}".format(famille['kid'].value_counts()))

    famille['quifam'] = -1
    famille['quifam'] = famille['quifam'].where(famille['chef'].values, 0)
    famille.quifam = (
        0 +
        ((~famille.chef) & (~famille.kid)).astype(int) +
        famille.kid * (famille.rang + 1)
        ).astype('int')

    assert (famille.groupby('noifam')['chef'].sum() <= 1).all(), "Il y a plusieurs chefs par famille"

    if not (famille.groupby('noifam')['chef'].sum() == 1).all():
        log.debug("Il y a {} familles qui n'ont pas de chef de famille".format(
            (famille.groupby('noifam')['chef'].sum() == 0).sum()
            ))
        absence_chef = (famille.groupby('noifam')['chef'].sum() == 0)
        noifam_absence_chef = absence_chef.loc[absence_chef].index
        idents = famille.loc[famille.noifam.isin(noifam_absence_chef), 'ident'].unique()
        log.debug(u'Il y a {} ménages contenant des familles sans chefs. on les retire'.format(
            len(idents)))
        famille = famille.loc[~famille.ident.isin(idents)].copy()
        indivi = indivi.loc[~indivi.ident.isin(idents)].copy()

        control_04(famille, base)

    log.info(u"value_counts quifam : \n {}".format(famille['quifam'].value_counts().sort_index()))

    #TODO: pourquoi une famille en 2006 a deux personnes marquees comme conjoint?
    #famille["dup"] = famille.duplicated(subset = ['noifam', 'quifam'], keep = False)
    dup = famille.duplicated(subset = ['noifam', 'quifam'], keep = False)

    for fam in famille.loc[dup==True,"noifam"]:   # ici fam = 601882501
        famille.loc[(famille.noifam==fam) & (famille.quifam != 0),
                "quifam"] = famille.loc[(famille.noifam==fam) & (famille.quifam != 0),
                                        "age"].copy().rank(ascending=False).astype('int')

    famille = famille[['noindiv', 'quifam', 'noifam']].copy()
    famille.rename(columns = {'noifam': 'idfam'}, inplace = True)
    log.debug("Vérifications sur famille")

    log.info(u"Vérifications sur famille")
    duplicated_famillle = famille.duplicated(subset = ['idfam', 'quifam'], keep = False)
    if duplicated_famillle.sum() > 0:
        log.warning("There are {} duplicates of quifam inside famille [{}]".format(
            duplicated_famillle.sum(), duplicated_famillle))
        # raise

    individus = indivi.merge(famille, on = ['noindiv'], how = "inner")
    if skip_enfants_a_naitre:
        del indivi, base
    else:
        del indivi, enfants_a_naitre, base
    gc.collect()

    return individus


def subset_base(base, famille):
    """
    Generates a dataframe containing the values of base that are not already in famille
    """
    return base.loc[~(base.noindiv.isin(famille.noindiv.values))].copy()


if __name__ == '__main__':
    import sys
    logging.basicConfig(level = logging.INFO, stream = sys.stdout)
    # logging.basicConfig(level = logging.INFO, filename = 'step_04.log', filemode = 'w')
    year = 2014
    build_famille(year = year)
