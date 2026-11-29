"""Mise à jour du soir de LePourcent (lundi → vendredi, vers 17h45).

1. cours de clôture du jour des 40 actions
2. cours toutes les 5 minutes de la journée (courbe 24 h)
3. actualités (Google News, titre + source + lien)
4. bilan de la semaine (calculé chaque soir, envoyé le vendredi)
5. notification du soir sur chaque appareil abonné (téléphone, ordinateur)

Lancement manuel pour tester : python maj_soir.py --force
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, time as heure, timedelta, timezone
from urllib.parse import quote_plus

import feedparser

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


# ---------------------------------------------------------------- notifications de l'appli
# Clés VAPID : la privée est dans le secret GitHub VAPID_PRIVATE_KEY, la publique dans index.html.
CONTACT_VAPID = os.environ.get("VAPID_CONTACT", "contact.lepourcent@gmail.com")
DUREE_VIE = 12 * 3600  # une notification non délivrée en 12 h est abandonnée (le rapport serait périmé)
MAX_LIGNES = 4         # au-delà, une notification de téléphone coupe le texte


def puce(pct) -> str:
    return "🟢" if (pct or 0) >= 0 else "🔴"


def corps_liste(noms_pcts: list) -> str:
    """« 🟢 LVMH +2,15 % » par ligne ; les plus fortes variations d'abord si la liste est longue."""
    tri = sorted(noms_pcts, key=lambda np: abs(np[1] or 0), reverse=True)
    lignes = [f"{puce(p)} {n} {fmt_pct(p)}" for n, p in tri[:MAX_LIGNES]]
    if len(tri) > MAX_LIGNES:
        lignes[-1] = f"… et {len(tri) - MAX_LIGNES + 1} autres actions"
    return "\n".join(lignes)


def messages_pour(liste, actions, pct_jour, pct_semaine, jour) -> list:
    """Le ou les messages d'un utilisateur : le rapport du jour, plus le bilan le vendredi."""
    if not liste:
        return [{"titre": f"LePourcent · clôture du {jour:%d/%m}", "corps": "Ta liste est vide : ajoute des actions pour recevoir leur % chaque soir.",
                 "url": "./#accueil", "tag": "rapport"}]
    du_jour = [(actions[t]["nom"], pct_jour.get(t)) for t in liste]
    valeurs = [p for _, p in du_jour if p is not None]
    moyenne = sum(valeurs) / len(valeurs) if valeurs else None
    msgs = [{"titre": f"{puce(moyenne)} Ta liste : {fmt_pct(moyenne)} le {jour:%d/%m}", "corps": corps_liste(du_jour),
             "url": "./#liste", "tag": "rapport"}]
    if pct_semaine:
        sem = [(actions[t]["nom"], pct_semaine.get(t)) for t in liste]
        vals = [p for _, p in sem if p is not None]
        moy_sem = sum(vals) / len(vals) if vals else None
        classement = sorted(pct_semaine.items(), key=lambda kv: kv[1], reverse=True)
        top, flop = classement[0], classement[-1]
        msgs.append({
            "titre": f"🗓 Ta semaine : {fmt_pct(moy_sem)}",
            "corps": f"🏆 Top CAC 40 : {actions[top[0]]['nom']} {fmt_pct(top[1])}\n"
                     f"📉 Flop : {actions[flop[0]]['nom']} {fmt_pct(flop[1])}\n"
                     f"Touche pour voir le Top & Flop de la semaine",
            "url": "./#hebdo", "tag": "hebdo"})
    return msgs


def envoyer_notifications(sb, actions, jour):
    cle_privee = os.environ.get("VAPID_PRIVATE_KEY")
    if not cle_privee:
        print("Notifications : pas de VAPID_PRIVATE_KEY, aucun envoi.")
        return
    from pywebpush import WebPushException, webpush

    abos = sb.table("push_abonnements").select("id,user_id,endpoint,p256dh,auth").execute().data
    if not abos:
        print("Notifications : aucun appareil abonné pour l'instant.")
        return

    du_jour = sb.table("cours_jour").select("ticker,variation_pct").eq("jour", jour.isoformat()).execute().data
    pct_jour = {r["ticker"]: nombre(r["variation_pct"], 2) for r in du_jour}
    pct_semaine = {}
    if jour.weekday() == 4:  # vendredi : on ajoute le bilan de la semaine
        sem = sb.table("bilans_hebdo").select("ticker,variation_pct").eq("semaine_debut", lundi(jour).isoformat()).execute().data
        pct_semaine = {r["ticker"]: nombre(r["variation_pct"], 2) for r in sem if r["variation_pct"] is not None}

    par_user = {}
    for a in abos:
        par_user.setdefault(a["user_id"], []).append(a)

    envoyes, echecs, expires = 0, 0, []
    for user_id, appareils in par_user.items():
        liste = [r["ticker"] for r in sb.table("watchlist").select("ticker").eq("user_id", user_id).execute().data if r["ticker"] in actions]
        liste.sort(key=lambda t: actions[t]["nom"])
        for msg in messages_pour(liste, actions, pct_jour, pct_semaine, jour):
            donnees = json.dumps(msg, ensure_ascii=False)
            for a in appareils:
                if a["id"] in expires:
                    continue
                try:
                    webpush(
                        subscription_info={"endpoint": a["endpoint"], "keys": {"p256dh": a["p256dh"], "auth": a["auth"]}},
                        data=donnees,
                        vapid_private_key=cle_privee,
                        vapid_claims={"sub": f"mailto:{CONTACT_VAPID}"},  # nouveau dict à chaque envoi : pywebpush le modifie
                        ttl=DUREE_VIE,
                        timeout=20,
                    )
                    envoyes += 1
                except WebPushException as e:
                    code = getattr(e.response, "status_code", None)
                    if code in (404, 410):  # appareil désabonné ou appli désinstallée : on l'oublie
                        expires.append(a["id"])
                    else:
                        echecs += 1
                        print(f"  ! envoi refusé ({code}) : {str(e)[:160]}")
    for i in expires:
        sb.table("push_abonnements").delete().eq("id", i).execute()
    print(f"Notifications : {envoyes} envoyée(s), {echecs} échec(s), {len(expires)} appareil(s) expiré(s) retiré(s) "
          f"— {len(par_user)} utilisateur(s), {len(abos)} appareil(s)")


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
    envoyer_notifications(sb, actions, dernier_jour)

    sb.table("executions").upsert({"jour": aujourd_hui.isoformat(), "resume": "ok"}).execute()
    print("Terminé ✅")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # le workflow passe en rouge sur GitHub si ça plante
        print(f"ERREUR : {exc}")
        sys.exit(1)
