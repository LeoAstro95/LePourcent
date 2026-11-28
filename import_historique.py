"""Import initial : 1 an d'historique des actions du CAC 40.

À lancer UNE fois au démarrage (workflow « Import historique » sur GitHub),
ou plus tard si tu ajoutes de nouvelles actions (S&P 500...).
"""

from commun import (
    bilans_semaines,
    charger_actions,
    connexion,
    lignes_cours_jour,
    par_lots,
    telecharger,
)


def main() -> None:
    sb = connexion()
    actions = charger_actions(sb)
    tickers = list(actions)
    print(f"{len(tickers)} actions à importer…")

    donnees = telecharger(tickers, periode="1y", intervalle="1d")

    cours, bilans = [], []
    for t, df in donnees.items():
        cours += lignes_cours_jour(t, df)
        bilans += bilans_semaines(t, df, inclure_semaine_courante=False)

    par_lots(sb, "cours_jour", cours, on_conflict="ticker,jour")
    par_lots(sb, "bilans_hebdo", bilans, on_conflict="semaine_debut,ticker")

    manquantes = sorted(set(tickers) - set(donnees))
    print(f"OK : {len(cours)} cours journaliers et {len(bilans)} bilans hebdo enregistrés.")
    if manquantes:
        print("Actions sans données (vérifie le symbole Yahoo) :", ", ".join(manquantes))


if __name__ == "__main__":
    main()
