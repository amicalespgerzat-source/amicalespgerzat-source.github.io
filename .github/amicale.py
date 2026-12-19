# Amicale des Sapeurs-Pompiers de Gerzat
# Lancé par GitHub (.github/workflows/agenda.yml). Deux travaux :
# 1. refaire agenda/amicale.ics, l'agenda auquel les téléphones sont abonnés ;
# 2. envoyer les notifications automatiques de chaque date :
#    à l'ajout, 15 jours avant (vers 18 h), la veille (vers 18 h),
#    et pour une inscription, une semaine avant la fin (vers 18 h).
# Pas de notification le samedi ni le dimanche, sauf celle de la veille :
# un rappel qui tomberait le week-end part le vendredi d'avant,
# une nouvelle date ajoutée le week-end est annoncée le lundi.
# Ce qui a déjà été envoyé est noté dans agenda/notifications.json.
# Aussi : les messages de l'onglet « À la une » marqués « oui » dans la colonne notifier,
# et les photos ajoutées à une date passée (colonne Photos).
# Les dates viennent des tableaux AGENDA et INSCRIPTIONS de index.html.
import datetime, json, os, pathlib, re, sys, unicodedata, urllib.request
from zoneinfo import ZoneInfo

APP_ID = "ff8f17cb-65d5-4a47-8825-8860c79a6e52"
LIEN = "https://amicalespgerzat-source.github.io/#agenda"
ESSAI = os.environ.get("ESSAI") == "1"          # 1 : affiche sans rien envoyer
CLE = os.environ.get("ONESIGNAL_CLE", "").strip()
EVENEMENT = os.environ.get("GITHUB_EVENT_NAME", "")
maintenant = datetime.datetime.now(ZoneInfo("Europe/Paris"))
if os.environ.get("MAINTENANT"):                 # pour les essais
    maintenant = datetime.datetime.fromisoformat(os.environ["MAINTENANT"]).replace(tzinfo=ZoneInfo("Europe/Paris"))
aujourdhui = maintenant.date()

page = pathlib.Path("index.html").read_text(encoding="utf-8")


def tableau(nom):
    m = re.search(r"const " + nom + r" = \[(.*?)\n\];", page, re.S)
    if not m:
        return []
    return [{k: v.replace("\\n", "\n") for k, v in re.findall(r'(\w+):\s*"((?:[^"\\]|\\.)*)"', o)} for o in re.findall(r"\{(.*?)\}", m.group(1), re.S)]


def slug(e):
    t = unicodedata.normalize("NFD", e["date"] + "-" + e["titre"])
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()


def lire(d):
    return datetime.date(*map(int, d.split("-")))


# Les dates viennent du Google Sheets « Agenda de l'amicale » ; s'il est illisible, de index.html
import agenda_sheet
_feuille = agenda_sheet.lire_agenda()
if _feuille is not None:
    print("Agenda lu dans le Google Sheets :", len(_feuille[0]) + len(_feuille[1]), "dates.")
_toutes = (_feuille[0] + _feuille[1]) if _feuille is not None else tableau("AGENDA") + tableau("INSCRIPTIONS")

evenements = {}
for e in _toutes:
    try:
        e["_date"] = lire(e["date"])
        evenements[slug(e)] = e
    except Exception as err:
        print("Date ignorée, mal écrite :", e.get("titre"), e.get("date"), err)


# ---------- 1. Agenda abonné ----------

def echap(t):
    return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def plier(l):
    b = l.encode("utf-8"); morceaux = []
    while len(b) > 74:
        k = 74
        while (b[k] & 0xC0) == 0x80:
            k -= 1
        morceaux.append(b[:k].decode("utf-8")); b = b[k:]
    morceaux.append(b.decode("utf-8"))
    return "\r\n ".join(morceaux)


tampon = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def vevent(e):
    d = e["_date"]
    h = re.search(r"(\d{1,2})\s*h\s*(\d{2})?", e.get("heure", ""))
    f = "%Y%m%dT%H%M%S"
    if h:
        t = datetime.datetime(d.year, d.month, d.day, int(h.group(1)), int(h.group(2) or 0))
        quand = ["DTSTART:" + t.strftime(f), "DTEND:" + (t + datetime.timedelta(hours=2)).strftime(f)]
    else:
        quand = ["DTSTART;VALUE=DATE:" + d.strftime("%Y%m%d"), "DTEND;VALUE=DATE:" + (d + datetime.timedelta(days=1)).strftime("%Y%m%d")]
    desc = "\n".join(x for x in [e.get("heure", ""), e.get("detail", ""), ("Affiche : " + e["affiche"]) if e.get("affiche") else ""] if x)
    return ["BEGIN:VEVENT", "UID:" + slug(e) + "@amicalespgerzat-source.github.io", "DTSTAMP:" + tampon] + quand + [
            "SUMMARY:" + echap(e["titre"]), "LOCATION:" + echap(e.get("lieu", "")),
            "DESCRIPTION:" + echap(desc), "END:VEVENT"]


lignes = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Amicale SP Gerzat//Appli//FR", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
          "X-WR-CALNAME:Amicale SP Gerzat", "X-WR-TIMEZONE:Europe/Paris",
          "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H"]
for k in sorted(evenements):
    lignes += vevent(evenements[k])
lignes.append("END:VCALENDAR")
nouveau = "\r\n".join(plier(l) for l in lignes) + "\r\n"
ics = pathlib.Path("agenda/amicale.ics")
sans_tampon = lambda t: re.sub(r"DTSTAMP:\S+", "", t)
ancien = ics.read_bytes().decode("utf-8") if ics.exists() else ""
if sans_tampon(ancien) == sans_tampon(nouveau):
    print("Agenda déjà à jour.")
else:
    ics.parent.mkdir(exist_ok=True)
    ics.write_bytes(nouveau.encode("utf-8"))
    print("Agenda mis à jour :", len(evenements), "dates.")

# Un fichier par date (bouton « Ajouter à mon agenda » de l'appli sur iPhone)
entete = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Amicale SP Gerzat//Appli//FR", "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
gardes = set()
for k, e in evenements.items():
    f = pathlib.Path("agenda/" + k + ".ics")
    gardes.add(f.name)
    contenu = "\r\n".join(plier(l) for l in entete + vevent(e) + ["END:VCALENDAR"]) + "\r\n"
    vieux = f.read_bytes().decode("utf-8") if f.exists() else ""
    if sans_tampon(vieux) != sans_tampon(contenu):
        f.write_bytes(contenu.encode("utf-8"))
for f in pathlib.Path("agenda").glob("[0-9][0-9][0-9][0-9]-*.ics"):
    if f.name not in gardes:
        f.unlink()


# ---------- 2. Notifications ----------

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]


def jour(d):
    return f"{JOURS[d.weekday()]} {d.day}{'er' if d.day == 1 else ''} {MOIS[d.month - 1]}"


def phrase(*morceaux):
    t = ", ".join(m.strip() for m in morceaux if m and m.strip())
    return t[0].upper() + t[1:] + "." if t else ""


def inscription(e):
    if e.get("dernierJour"):
        try:
            fin = lire(e["dernierJour"])
        except Exception:
            return ""
        if fin >= aujourdhui:
            return " Inscription dans l'appli avant le " + jour(fin + datetime.timedelta(days=1)) + "."
    return ""


fichier_suivi = pathlib.Path("agenda/notifications.json")
suivi = json.loads(fichier_suivi.read_text(encoding="utf-8")) if fichier_suivi.exists() else {}


def envoyer(cle_suivi, titre, texte, url=LIEN):
    # Une notification liée à une date ouvre la page de cet événement dans l'appli
    if url == LIEN and ":" in cle_suivi:
        url = "https://amicalespgerzat-source.github.io/#evt-" + cle_suivi.rsplit(":", 1)[0]
    print(("[essai] " if ESSAI else "") + "Notification :", titre, "|", texte, "|", url)
    if ESSAI:
        suivi[cle_suivi] = aujourdhui.isoformat()
        return True
    if not CLE:
        print("Clé OneSignal absente : rien n'est envoyé. Ajouter le secret ONESIGNAL_CLE dans GitHub.")
        return False
    corps = {"app_id": APP_ID, "target_channel": "push", "included_segments": ["Total Subscriptions"],
             "headings": {"en": titre, "fr": titre}, "contents": {"en": texte, "fr": texte}, "url": url}
    req = urllib.request.Request("https://api.onesignal.com/notifications", data=json.dumps(corps).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Authorization": "Key " + CLE})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            reponse = json.loads(r.read().decode("utf-8") or "{}")
    except Exception as err:
        print("Envoi refusé :", err)
        return False
    if reponse.get("errors"):
        print("OneSignal a répondu :", reponse["errors"])
    suivi[cle_suivi] = aujourdhui.isoformat()
    return True


if os.environ.get("TEST_ENVOI") == "true":    # bouton Run workflow, case cochée
    probleme_test = not envoyer("test", "Test de l'amicale", "Les notifications automatiques marchent.")
    suivi.pop("test", None)
    if probleme_test:
        sys.exit(1)

journee = 8 <= maintenant.hour < 21          # pas de notification la nuit
week_end = aujourdhui.weekday() >= 5          # samedi ou dimanche


def avancer(d):
    """Un rappel prévu le samedi ou le dimanche part le vendredi d'avant."""
    return d - datetime.timedelta(days=max(0, d.weekday() - 4))

soir = maintenant.hour >= 18 and EVENEMENT != "push"
probleme = False

for k in sorted(evenements, key=lambda k: evenements[k]["_date"]):
    e = evenements[k]
    n = (e["_date"] - aujourdhui).days
    if n < 0:
        continue
    deja_aujourdhui = any(suivi.get(k + ":" + q) == aujourdhui.isoformat() for q in ("nouveau", "j15", "relance", "veille"))

    # A l'ajout
    if (k + ":nouveau") not in suivi and n >= 1:
        if journee and not week_end:
            ok = envoyer(k + ":nouveau", "Nouvelle date : " + e["titre"],
                         phrase(jour(e["_date"]), e.get("heure", ""), e.get("lieu", "")) + inscription(e))
            probleme |= not ok
        continue

    if deja_aujourdhui or not soir:
        continue

    # La veille, même le week-end
    if (k + ":veille") not in suivi and n == 1:
        ok = envoyer(k + ":veille", e["titre"],
                     "N'oublie pas, c'est demain ! " + phrase(e.get("heure", ""), e.get("lieu", "")) + (" " + e["detail"] if e.get("detail") else ""))
        probleme |= not ok
        continue

    if week_end:
        continue

    # 15 jours avant, sauf si la date vient d'être annoncée
    annonce = suivi.get(k + ":nouveau", "2000-01-01")
    recente = (e["_date"] - lire(annonce)).days <= 15
    if (k + ":j15") not in suivi and n >= 2 and aujourdhui >= avancer(e["_date"] - datetime.timedelta(days=15)) and not recente:
        quand = "deux semaines" if n >= 14 else f"{n} jours"
        ok = envoyer(k + ":j15", e["titre"],
                     f"C'est dans {quand} ! " + phrase(jour(e["_date"]), e.get("heure", ""), e.get("lieu", "")) + inscription(e))
        probleme |= not ok
        continue

    # Inscription : une semaine avant la fin, sauf si elle vient d'être annoncée
    if e.get("dernierJour") and e.get("lien") and (k + ":relance") not in suivi:
        try:
            fermeture = lire(e["dernierJour"]) + datetime.timedelta(days=1)
        except Exception:
            fermeture = None
        if fermeture:
            reste = (fermeture - aujourdhui).days
            if reste >= 2 and aujourdhui >= avancer(fermeture - datetime.timedelta(days=7)) and (fermeture - lire(annonce)).days > 7:
                debut = "Plus qu'une semaine pour t'inscrire ! " if reste >= 7 else f"Plus que {reste} jours pour t'inscrire ! "
                ok = envoyer(k + ":relance", e["titre"],
                             debut + phrase(jour(e["_date"]), e.get("heure", "")) +
                             " Inscription dans l'appli avant le " + jour(fermeture) + ".")
                probleme |= not ok
                continue

# Photos : quand un lien est ajouté dans la colonne Photos d'une date passée (moins d'un an),
# une notification « Photos : titre », « Les photos du (jour) sont en ligne... », une seule fois par date, en semaine entre 8 h et 21 h.
for k in sorted(evenements, key=lambda k: evenements[k]["_date"]):
    e = evenements[k]
    age = (aujourdhui - e["_date"]).days
    if age < 1 or age > 366 or not e.get("photos", "").startswith("https://") or (k + ":photos") in suivi:
        continue
    if journee and not week_end:
        ok = envoyer(k + ":photos", "Photos : " + e["titre"],
                     "Les photos du " + jour(e["_date"]) + " sont en ligne. Elles sont dans l'agenda de l'appli.")
        probleme |= not ok

# À la une : notification quand un message marqué « oui » dans la colonne notifier commence.
# En semaine dès le passage de 7 h 41 (vers 7 h 45), jusqu'à 21 h ; le week-end, le lundi.
# Seulement dans les 7 jours après le début, pour ne jamais renvoyer un vieux message.
une = agenda_sheet.lire_une() if _feuille is not None else None
for m in une or []:
    if m.get("notifier", "").lower() != "oui" or not m.get("titre"):
        continue
    try:
        debut = lire(m["debut"]) if m.get("debut") else None
        fin = lire(m["fin"]) if m.get("fin") else None
    except Exception:
        print("À la une ignoré, date mal écrite :", m.get("titre"))
        continue
    if not debut or debut > aujourdhui or (aujourdhui - debut).days > 7 or (fin and fin < aujourdhui):
        continue
    cle_une = "une-" + slug({"date": m["debut"], "titre": m["titre"]}) + ":une"
    if cle_une in suivi or not (7 <= maintenant.hour < 21) or week_end:
        continue
    texte_une = m.get("texte", "").replace("\n", " ")
    if len(texte_une) > 160:
        texte_une = texte_une[:157].rsplit(" ", 1)[0] + "..."
    ok = envoyer(cle_une, "À la une : " + m["titre"], texte_une or "Nouveau message de l'amicale.",
                 "https://amicalespgerzat-source.github.io/#accueil")
    probleme |= not ok

# On oublie les dates passées depuis plus de 30 jours
garder = {}
for cle_suivi, quand in suivi.items():
    s = cle_suivi.rsplit(":", 1)[0]
    e = evenements.get(s)
    if e and (aujourdhui - e["_date"]).days > (400 if cle_suivi.endswith(":photos") else 30):
        continue
    if not e and (aujourdhui - lire(quand)).days > 60:
        continue
    garder[cle_suivi] = quand
fichier_suivi.write_text(json.dumps(garder, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")

if probleme:
    sys.exit(1)
