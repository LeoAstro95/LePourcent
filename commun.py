"""Fonctions partagées par les scripts de LePourcent."""

import math
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from supabase import Client, create_client

PARIS = ZoneInfo("Europe/Paris")
TAILLE_LOT = 500  # nombre de lignes envoyées à Supabase en une fois


def maintenant_paris() -> datetime:
    return datetime.now(PARIS)


def connexion() -> Client:
    """Connexion à Supabase avec la clé service_role (secret GitHub)."""
    url = os.environ["SUPABASE_URL"]
    cle = os.environ["SUPABASE_SERVICE_KEY"]
    return create_client(url, cle)


def charger_actions(sb: Client) -> dict:
    """Renvoie {ticker: {"code": ..., "nom": ...}} pour les actions actives."""
    rep = sb.table("actions").select("ticker,code,nom").eq("actif", True).execute()
    return {r["ticker"]: {"code": r["code"], "nom": r["nom"]} for r in rep.data}


def par_lots(sb: Client, table: str, lignes: list, on_conflict: str | None = None) -> None:
    """Upsert en plusieurs lots pour ne pas envoyer une requête énorme."""
    for i in range(0, len(lignes), TAILLE_LOT):
        lot = lignes[i : i + TAILLE_LOT]
        req = sb.table(table).upsert(lot, on_conflict=on_conflict) if on_conflict else sb.table(table).upsert(lot)
        req.execute()


def nombre(v, decimales: int = 4):
    """Convertit une valeur pandas/numpy en float Python, ou None si vide."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f):
        return None
    return round(f, decimales)


def telecharger(tickers: list, periode: str, intervalle: str) -> dict:
    """Télécharge les cours chez Yahoo et renvoie {ticker: DataFrame}.

    Chaque DataFrame a les colonnes Open, High, Low, Close, Volume.
    """
    df = yf.download(
        tickers,
        period=periode,
        interval=intervalle,
        group_by="ticker",
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    resultat = {}
    for t in tickers:
        try:
            sous = df[t] if isinstance(df.columns, pd.MultiIndex) else df
        except KeyError:
            print(f"  ! aucune donnée pour {t}")
            continue
        sous = sous.dropna(subset=["Close"])
        if sous.empty:
            print(f"  ! aucune donnée pour {t}")
            continue
        resultat[t] = sous
    return resultat


def lignes_cours_jour(ticker: str, df: pd.DataFrame) -> list:
    """Transforme un DataFrame journalier en lignes pour la table cours_jour."""
    variations = df["Close"].pct_change() * 100
    lignes = []
    for idx, ligne in df.iterrows():
        lignes.append(
            {
                "ticker": ticker,
                "jour": idx.date().isoformat(),
                "ouverture": nombre(ligne["Open"]),
                "haut": nombre(ligne["High"]),
                "bas": nombre(ligne["Low"]),
                "cloture": nombre(ligne["Close"]),
                "volume": int(ligne["Volume"]) if nombre(ligne["Volume"]) is not None else None,
                "variation_pct": nombre(variations.loc[idx]),
            }
        )
    # La 1re ligne n'a pas de clôture précédente : on la garde sans variation
    return [l for l in lignes if l["cloture"] is not None]


def lundi(d: date) -> date:
    return d - timedelta(days=d.weekday())


def bilans_semaines(ticker: str, df: pd.DataFrame, inclure_semaine_courante: bool) -> list:
    """Variation de chaque semaine = dernière clôture de la semaine
    comparée à la dernière clôture de la semaine précédente."""
    clotures = df["Close"].copy()
    clotures.index = [i.date() for i in clotures.index]
    par_semaine = {}
    for jour, valeur in clotures.items():
        par_semaine[lundi(jour)] = float(valeur)  # la dernière valeur de la semaine gagne
    semaines = sorted(par_semaine)
    lundi_courant = lundi(maintenant_paris().date())
    lignes = []
    for precedente, semaine in zip(semaines, semaines[1:]):
        if semaine == lundi_courant and not inclure_semaine_courante:
            continue
        if semaine > lundi_courant:
            continue
        var = (par_semaine[semaine] / par_semaine[precedente] - 1) * 100
        lignes.append(
            {"semaine_debut": semaine.isoformat(), "ticker": ticker, "variation_pct": round(var, 4)}
        )
    return lignes


def fmt_pct(v: float | None) -> str:
    """+1,24 % / −0,86 % (format français)."""
    if v is None:
        return "n.c."
    signe = "+" if v >= 0 else "−"
    return f"{signe}{abs(v):.2f} %".replace(".", ",")
