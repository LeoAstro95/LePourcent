"""Mise à jour du soir de LePourcent (lundi → vendredi, vers 17h45).

1. cours de clôture du jour des 40 actions
2. cours toutes les 5 minutes de la journée (courbe 24 h)
3. actualités (Google News, titre + source + lien)
4. bilan de la semaine (calculé chaque soir, envoyé le vendredi)
5. rapport Telegram à chaque utilisateur qui a relié son compte

Lancement manuel pour tester : python maj_soir.py --force
"""

import argparse
import html
import os
import sys
import time
from datetime import datetime, time as heure, timedelta, timezone
from urllib.parse import quote_plus

import feedparser
import requests

from commun import (
    bilans_semaines,
    charger_actions,
    connexion,
    fmt_pct,
    lignes_cours_jour,
    lundi,
    maintenant_paris,
    nombre,
    par_lots,
    telecharger,
)

FENETRE_DEBUT = heure(17, 35)  # la Bourse de Paris ferme à 17h30
FENETRE_FIN = heure(21, 0)
ACTUS_PAR_ACTION = 8
ACTUS_JOURS_GARDES = 30


# ---------------------------------------------------------------- contrôles
def doit_tourner(sb, force: bool) -> bool:
    now = maintenant_paris()
    if force:
        print("Mode --force : on lance sans vérifier l'heure.")
        return True
    if now.weekday() >= 5:
        print("Week-end : rien à faire.")
        return False
    if not (FENETRE_DEBUT <= now.time() <= FENETRE_FIN):
        # GitHub lance le script 2 fois (heure d'été / d'hiver) : on garde le bon passage
        print(f"Il est {now:%H:%M} à Paris, hors de la fenêtre 17h35–21h00.")
        return False
    deja = sb.table("executions").select("jour").eq("jour", now.date().isoformat()).execute()
    if deja.data:
        print("Déjà fait aujourd'hui.")
        return False
    return True


# ---------------------------------------------------------------- étapes
def maj_cours(sb, tickers):
    """Clôtures du dernier mois (pour corriger d'éventuels trous) + bilans hebdo."""
    donnees = telecharger(tickers, periode="1mo", intervalle="1d")
    cours, bilans = [], []
    est_vendredi = maintenant_paris().weekday() == 4
    for t, df in donnees.items():
        cours += lignes_cours_jour(t, df)
        bilans += bilans_semaines(t, df, inclure_semaine_courante=est_vendredi)
    par_lots(sb, "cours_jour", cours, on_conflict="ticker,jour")
    par_lots(sb, "bilans_hebdo", bilans, on_conflict="semaine_debut,ticker")
    dernier_jour = max((df.index[-1].date() for df in donnees.values()), default=None)
    print(f"Cours : {len(cours)} lignes, dernier jour de cotation = {dernier_jour}")
    return dernier_jour


def maj_intraday(sb, tickers):
    donnees = telecharger(tickers, periode="1d", intervalle="5m")
    lignes = []
    for t, df in donnees.items():
        for idx, ligne in df.iterrows():
            prix = nombre(ligne["Close"])
            if prix is not None:
                lignes.append({"ticker": t, "instant": idx.isoformat(), "prix": prix})
    sb.table("cours_intraday").delete().neq("ticker", "").execute()  # on ne garde que le jour
    par_lots(sb, "cours_intraday", lignes, on_conflict="ticker,instant")
    print(f"Intraday : {len(lignes)} points")


NAVIGATEUR = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def lire_flux(url: str, t: str, source_par_defaut: str | None = None) -> list:
    """Lit un flux RSS et renvoie des lignes pour la table actualites."""
    flux = feedparser.parse(url, agent=NAVIGATEUR)
    lignes = []
    for e in flux.entries[:ACTUS_PAR_ACTION]:
        source = getattr(getattr(e, "source", None), "title", None) or source_par_defaut
        titre = e.title
        if source and titre.endswith(f" - {source}"):
            titre = titre[: -len(f" - {source}")]
        if not getattr(e, "published_parsed", None) or not getattr(e, "link", None):
            continue
        publie = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
        lignes.append({"ticker": t, "titre": titre, "source": source, "url": e.link, "publie_le": publie.isoformat()})
    return lignes


def maj_actualites(sb, actions):
    lignes, secours = [], 0
    for t, info in actions.items():
        requete = quote_plus(f'"{info["nom"]}" bourse when:7d')
        trouvees = lire_flux(f"https://news.google.com/rss/search?q={requete}&hl=fr&gl=FR&ceid=FR:fr", t)
        if not trouvees:
            # Google News a pu bloquer la requête : on essaie le flux Yahoo Finance
            trouvees = lire_flux(
                f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={t}&region=FR&lang=fr-FR", t, "Yahoo Finance"
            )
            secours += 1 if trouvees else 0
        lignes += trouvees
        time.sleep(1)  # on reste poli avec les sites d'actualités
    # Un même article peut ressortir pour 2 actions : on garde la 1re occurrence
    uniques = list({l["url"]: l for l in reversed(lignes)}.values())
    par_lots(sb, "actualites", uniques, on_conflict="url")
    limite = (datetime.now(timezone.utc) - timedelta(days=ACTUS_JOURS_GARDES)).isoformat()
    sb.table("actualites").delete().lt("publie_le", limite).execute()
    print(f"Actualités : {len(uniques)} articles ({secours} action(s) via Yahoo en secours)")


# ---------------------------------------------------------------- Telegram
def envoyer_telegram(chat_id: int, texte: str) -> bool:
    """Envoie le message et renvoie True seulement si Telegram l'a accepté."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print("  (pas de TELEGRAM_BOT_TOKEN : message non envoyé)")
        return False
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": texte, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=20,
    )
    if not r.ok:
        print(f"  ! Telegram a refusé l'envoi à {chat_id} : {r.text}")
        return False
    return True


def ligne(nom: str, pct) -> str:
    puce = "🟢" if (pct or 0) >= 0 else "🔴"
    return f"{puce} {html.escape(nom)} : <b>{fmt_pct(pct)}</b>"


def rapports_telegram(sb, actions, jour):
    profils = sb.table("profiles").select("id,telegram_chat_id").not_.is_("telegram_chat_id", "null").execute().data
    if not profils:
        print("Telegram : aucun utilisateur relié pour l'instant.")
        return

    du_jour = sb.table("cours_jour").select("ticker,variation_pct").eq("jour", jour.isoformat()).execute().data
    pct_jour = {r["ticker"]: nombre(r["variation_pct"], 2) for r in du_jour}

    est_vendredi = jour.weekday() == 4
    pct_semaine = {}
    if est_vendredi:
        sem = sb.table("bilans_hebdo").select("ticker,variation_pct").eq("semaine_debut", lundi(jour).isoformat()).execute().data
        pct_semaine = {r["ticker"]: nombre(r["variation_pct"], 2) for r in sem}

    envoyes = 0
    for p in profils:
        liste = [r["ticker"] for r in sb.table("watchlist").select("ticker").eq("user_id", p["id"]).execute().data]
        liste.sort(key=lambda t: actions[t]["nom"])
        msg = [f"📊 <b>LePourcent</b> — clôture du {jour:%d/%m}", ""]
        if liste:
            msg.append("<b>Ma liste</b>")
            msg += [ligne(actions[t]["nom"], pct_jour.get(t)) for t in liste]
            valeurs = [pct_jour[t] for t in liste if pct_jour.get(t) is not None]
            if valeurs:
                msg += ["", f"Moyenne de ma liste : <b>{fmt_pct(sum(valeurs) / len(valeurs))}</b>"]
        else:
            msg.append("Ta liste est vide : ajoute des actions sur le site.")

        if est_vendredi and pct_semaine:
            classement = sorted(pct_semaine.items(), key=lambda kv: kv[1], reverse=True)
            msg += ["", "🗓 <b>Bilan de la semaine</b>"]
            if liste:
                msg += [ligne(actions[t]["nom"], pct_semaine.get(t)) for t in liste]
            msg += ["", "🏆 <b>Top 3 du CAC 40</b>"]
            msg += [ligne(actions[t]["nom"], v) for t, v in classement[:3]]
            msg += ["", "📉 <b>Flop 3 du CAC 40</b>"]
            msg += [ligne(actions[t]["nom"], v) for t, v in classement[-3:][::-1]]

        if envoyer_telegram(p["telegram_chat_id"], "\n".join(msg)):
            envoyes += 1
    print(f"Telegram : {envoyes} rapport(s) envoyé(s) sur {len(profils)}")


# ---------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="lancer sans vérifier l'heure ni les doublons")
    args = parser.parse_args()

    sb = connexion()
    if not doit_tourner(sb, args.force):
        return

    actions = charger_actions(sb)
    tickers = list(actions)
    aujourd_hui = maintenant_paris().date()

    dernier_jour = maj_cours(sb, tickers)
    if dernier_jour != aujourd_hui and not args.force:
        print("Pas de cotation aujourd'hui (jour férié de la Bourse) : pas de rapport.")
        sb.table("executions").upsert({"jour": aujourd_hui.isoformat(), "resume": "bourse fermée"}).execute()
        return

    maj_intraday(sb, tickers)
    maj_actualites(sb, actions)
    rapports_telegram(sb, actions, dernier_jour)

    sb.table("executions").upsert({"jour": aujourd_hui.isoformat(), "resume": "ok"}).execute()
    print("Terminé ✅")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # le workflow passe en rouge sur GitHub si ça plante
        print(f"ERREUR : {exc}")
        sys.exit(1)
