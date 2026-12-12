import random
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from musytaste.ecoutes import confiance_de, ecoutes_simulees, ecoutes_valides
from musytaste.reglages import charger

REGLAGES = charger()
SEUIL = REGLAGES["anti_triche"]["ecoute_valide_secondes"]
MAINTENANT = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def une_ecoute(duree):
    ecoute = ecoutes_simulees(REGLAGES, random.Random(0), MAINTENANT)[0]
    return replace(ecoute, duree_ecoutee_s=duree)


def test_seuil_d_ecoute_valide():
    assert ecoutes_valides([une_ecoute(SEUIL - 1)], REGLAGES) == []
    assert len(ecoutes_valides([une_ecoute(SEUIL)], REGLAGES)) == 1


def test_duree_inconnue_non_valide():
    assert ecoutes_valides([une_ecoute(None)], REGLAGES) == []


def test_ecoutes_simulees_fictives_et_au_format_commun():
    ecoutes = ecoutes_simulees(REGLAGES, random.Random(1), MAINTENANT)
    assert len(ecoutes) == REGLAGES["apercu"]["ecoutes_simulees"]
    for e in ecoutes:
        assert e.morceau.id.startswith("sim:") and e.album.id.startswith("sim:")
        assert all(a.id.startswith("sim:") for a in (*e.morceau.artistes, *e.album.artistes))
        assert e.source == "simulation" and e.confiance == confiance_de("simulation", REGLAGES)
        assert e.debut < MAINTENANT and e.duree_ecoutee_s > 0


def test_ecoutes_simulees_reproductibles_avec_une_graine():
    assert ecoutes_simulees(REGLAGES, random.Random(4), MAINTENANT) == ecoutes_simulees(
        REGLAGES, random.Random(4), MAINTENANT
    )


def test_ecoutes_simulees_contiennent_des_ecoutes_trop_courtes():
    ecoutes = [e for g in range(20) for e in ecoutes_simulees(REGLAGES, random.Random(g), MAINTENANT)]
    courtes = len(ecoutes) - len(ecoutes_valides(ecoutes, REGLAGES))
    attendu = REGLAGES["apercu"]["part_ecoutes_courtes_pct"]
    assert 100 * courtes / len(ecoutes) == pytest.approx(attendu, abs=6)


def test_source_inconnue_refusee():
    with pytest.raises(ValueError):
        confiance_de("source-inventee", REGLAGES)
