"""Chiffrement du jeton de renouvellement Spotify gardé en base."""

import pytest

from musytaste.chiffrement import PREFIXE, CleInvalide, Coffre, JetonIllisible, generer_cle


def test_aller_retour():
    coffre = Coffre(generer_cle())
    chiffre = coffre.chiffrer("jeton-de-renouvellement")
    assert chiffre.startswith(PREFIXE) and "jeton-de-renouvellement" not in chiffre
    assert coffre.dechiffrer(chiffre) == ("jeton-de-renouvellement", False)


def test_deux_chiffrements_differents():
    coffre = Coffre(generer_cle())
    assert coffre.chiffrer("j") != coffre.chiffrer("j")


def test_ancien_jeton_en_clair_a_reecrire():
    assert Coffre(generer_cle()).dechiffrer("ancien-jeton") == ("ancien-jeton", True)


def test_autre_cle_illisible():
    chiffre = Coffre(generer_cle()).chiffrer("j")
    with pytest.raises(JetonIllisible):
        Coffre(generer_cle()).dechiffrer(chiffre)


def test_cle_invalide_refusee_sans_la_citer():
    with pytest.raises(CleInvalide) as erreur:
        Coffre("pas-une-cle")
    assert "pas-une-cle" not in str(erreur.value)


def test_la_cle_n_apparait_pas():
    cle = generer_cle()
    assert cle not in repr(Coffre(cle)) and cle not in str(Coffre(cle))
