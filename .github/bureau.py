# Amicale des Sapeurs-Pompiers de Gerzat : espace bureau de l'appli.
# Lancé par GitHub (.github/workflows/bureau.yml) chaque nuit, ou à la main (Run workflow).
# Lit les totaux de la compta auprès du script Google du fichier « Comptabilité Amicale SP Gerzat V3 »
# (secret COMPTA_URL, adresse avec jeton), ajoute les tuiles de .github/bureau_tuiles.json,
# chiffre le tout avec le code du bureau (secret CODE_BUREAU) et l'écrit dans bureau/bureau.json.
# Le dépôt est public : rien n'y est en clair. Le fichier ne change que si les chiffres changent.
# Depuis la version 111 (icônes de l'espace bureau), en plus, si les secrets existent :
#   BUREAU_URL : script Google « Bureau de l'amicale » (appli/bureau/Code.gs, adresse avec ?jeton=...) :
#                adhésions de l'année, événements sportifs, boîte à idées, naissance et mariage, locations de matériel,
#                boutique à distribuer (on lui envoie les commandes HelloAsso) ;
#   HELLOASSO_ID, HELLOASSO_SECRET : inscriptions et montants encaissés sur HelloAsso, par formulaire ;
#   ONESIGNAL_CLE : nombre de téléphones qui reçoivent les notifications.
# Chaque partie qui échoue est simplement absente : les comptes restent publiés.
import base64, datetime, json, os, pathlib, re, sys, urllib.parse, urllib.request
from zoneinfo import ZoneInfo
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

URL = os.environ.get("COMPTA_URL", "").strip()
CODE = os.environ.get("CODE_BUREAU", "").strip()
TOURS = 600000
SORTIE = pathlib.Path("bureau/bureau.json")
if not URL or not CODE:
    sys.exit("Secrets COMPTA_URL ou CODE_BUREAU manquants.")


def cle(sel):
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sel, iterations=TOURS).derive(CODE.encode())


# 1. Les totaux de la compta
try:
    with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "amicale-bureau"}), timeout=60) as r:
        comptes = json.loads(r.read().decode("utf-8"))
except Exception as e:
    sys.exit("Script Google injoignable ou réponse illisible (" + type(e).__name__ + ").")
if not isinstance(comptes, dict) or comptes.get("erreur") or "enveloppes" not in comptes or "resultat" not in comptes:
    sys.exit("Le script Google n'a pas renvoyé les comptes (jeton refusé ou format inattendu).")
for e in comptes.get("enveloppes", []):
    if not isinstance(e, dict) or "nom" not in e:
        sys.exit("Format des enveloppes inattendu.")

tuiles = json.loads(pathlib.Path(".github/bureau_tuiles.json").read_text(encoding="utf-8"))


def lire_json(url, donnees=None, entetes=None):
    h = {"User-Agent": "amicale-bureau", "Accept": "application/json"}
    h.update(entetes or {})
    if donnees is not None:
        donnees = urllib.parse.urlencode(donnees).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    with urllib.request.urlopen(urllib.request.Request(url, data=donnees, headers=h), timeout=60) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


extra = {}
commandes_boutique = None

# 1 ter. HelloAsso : pour chaque formulaire HelloAsso de l'agenda (12 derniers mois et à venir) et de l'onglet Adhésion,
# nombre de commandes, de places et montant encaissé.
HA_ID, HA_SECRET = os.environ.get("HELLOASSO_ID", "").strip(), os.environ.get("HELLOASSO_SECRET", "").strip()
TYPES = {"evenements": "Event", "adhesions": "Membership", "boutiques": "Shop", "formulaires": "PaymentForm", "collectes": "CrowdFunding", "paiements": "PaymentForm"}
if HA_ID and HA_SECRET:
    try:
        sys.path.insert(0, ".github")
        import agenda_sheet
        limite = (datetime.date.today() - datetime.timedelta(days=365)).isoformat()
        formulaires = []
        f = agenda_sheet.lire_agenda()
        for e in (f[1] if f else []):
            if (e.get("date") or "") >= limite:
                formulaires.append((e.get("titre", ""), e.get("date", ""), e.get("lien", "")))
        for e in (agenda_sheet.lire_adhesion() or []):
            if not e.get("fin") or e["fin"] >= limite:
                formulaires.append((e.get("titre", ""), e.get("fin", ""), e.get("lien", "")))
        API = "https://api.helloasso.com"
        jeton = lire_json(API + "/oauth2/token", {"grant_type": "client_credentials", "client_id": HA_ID, "client_secret": HA_SECRET})["access_token"]
        vus, liste = set(), []
        for titre, date, lien in formulaires:
            m = re.search(r"helloasso\.com/associations/([^/]+)/([^/]+)/([^/?#]+)", lien or "")
            if not m or m.group(3) in vus:
                continue
            vus.add(m.group(3))
            commandes, places, total, page = set(), 0, 0, 1
            while True:
                q = urllib.parse.urlencode({"pageSize": 100, "pageIndex": page})
                rep = lire_json(f"{API}/v5/organizations/{m.group(1)}/forms/{TYPES.get(m.group(2), 'Event')}/{m.group(3)}/items?{q}", entetes={"Authorization": "Bearer " + jeton})
                for it in rep.get("data") or []:
                    if it.get("state") in ("Canceled", "Refunded", "Refused", "Abandoned", "Deleted", "Contested"):
                        continue
                    commandes.add((it.get("order") or {}).get("id") or it.get("id"))
                    places += 1
                    total += it.get("amount") or 0
                pag = rep.get("pagination") or {}
                if page >= (pag.get("totalPages") or 1) or not rep.get("data"):
                    break
                page += 1
            liste.append({"titre": titre, "date": date, "commandes": len(commandes), "places": places, "montant": round(total / 100, 2)})
        extra["helloasso"] = sorted(liste, key=lambda x: x["date"], reverse=True)
        # Boutiques HelloAsso de l'amicale : une ligne par article commandé (pour la distribution)
        ORGA = "amicale-des-sapeurs-pompiers-de-gerzat"
        nom = lambda p: " ".join(x for x in [((p or {}).get("lastName") or "").strip().upper(), ((p or {}).get("firstName") or "").strip().title()] if x)
        commandes_boutique = []
        q = urllib.parse.urlencode({"formTypes": "Shop", "pageSize": 100})
        for f in lire_json(f"{API}/v5/organizations/{ORGA}/forms?{q}", entetes={"Authorization": "Bearer " + jeton}).get("data") or []:
            page = 1
            while True:
                q2 = urllib.parse.urlencode({"pageSize": 100, "pageIndex": page, "withDetails": "true"})
                rep = lire_json(f"{API}/v5/organizations/{ORGA}/forms/Shop/{f.get('formSlug')}/items?{q2}", entetes={"Authorization": "Bearer " + jeton})
                for it in rep.get("data") or []:
                    if it.get("state") in ("Canceled", "Refunded", "Refused", "Abandoned", "Deleted", "Contested"):
                        continue
                    detail = [str(c.get("name", "")) + " : " + str(c.get("answer", "")) for c in it.get("customFields") or [] if c.get("answer")]
                    detail += [str(o.get("name", "")) for o in it.get("options") or [] if o.get("name")]
                    date = ((it.get("order") or {}).get("date") or "")[:10]
                    commandes_boutique.append({"id": it.get("id"), "date": "/".join(reversed(date.split("-"))) if date else "",
                                               "nom": nom(it.get("payer")) or nom(it.get("user")), "article": it.get("name") or "",
                                               "detail": ", ".join(detail), "montant": round((it.get("amount") or 0) / 100, 2), "boutique": f.get("title") or ""})
                pag = rep.get("pagination") or {}
                if page >= (pag.get("totalPages") or 1) or not rep.get("data"):
                    break
                page += 1
        # Articles pris avec l'adhésion (options du formulaire d'adhésion, comme l'écusson) : à distribuer aussi
        # (version 117, demande de Thomas). Numéro « A » + numéro de l'adhésion + « - » + rang de l'option.
        q = urllib.parse.urlencode({"formTypes": "Membership", "pageSize": 100})
        for f in lire_json(f"{API}/v5/organizations/{ORGA}/forms?{q}", entetes={"Authorization": "Bearer " + jeton}).get("data") or []:
            page = 1
            while True:
                q2 = urllib.parse.urlencode({"pageSize": 100, "pageIndex": page, "withDetails": "true"})
                rep = lire_json(f"{API}/v5/organizations/{ORGA}/forms/Membership/{f.get('formSlug')}/items?{q2}", entetes={"Authorization": "Bearer " + jeton})
                for it in rep.get("data") or []:
                    if it.get("state") in ("Canceled", "Refunded", "Refused", "Abandoned", "Deleted", "Contested"):
                        continue
                    date = ((it.get("order") or {}).get("date") or "")[:10]
                    for k, o in enumerate(it.get("options") or []):
                        if not o.get("name"):
                            continue
                        commandes_boutique.append({"id": f"A{it.get('id')}-{k}", "date": "/".join(reversed(date.split("-"))) if date else "",
                                                   "nom": nom(it.get("user")) or nom(it.get("payer")), "article": o.get("name") or "",
                                                   "detail": "", "montant": round((o.get("amount") or 0) / 100, 2), "boutique": f.get("title") or "Adhésion"})
                pag = rep.get("pagination") or {}
                if page >= (pag.get("totalPages") or 1) or not rep.get("data"):
                    break
                page += 1
    except Exception as e:
        print("HelloAsso : lecture impossible (" + type(e).__name__ + ").")

# Articles permanents de la boutique (pour séparer la boutique des commandes ponctuelles, comme les t-shirts) :
# articles HelloAsso sans dates de vente et lignes de l'onglet Boutique de « Gestion affichage » sans dates.
# Une ligne de l'onglet avec des dates rend l'article ponctuel. Si l'onglet a des articles, un article HelloAsso
# qui n'y est pas est ponctuel (version 118).
try:
    import csv, io
    perm, ponct = set(), set()
    cle_art = lambda s: re.sub(r"\s+", " ", (s or "").strip().lower())
    ha = pathlib.Path(__file__).resolve().parent.parent / "boutique" / "helloasso.json"
    if ha.exists():
        for b in json.loads(ha.read_text(encoding="utf-8")) or []:
            for a in b.get("articles") or []:
                (ponct if a.get("debut_vente") or a.get("fin_vente") else perm).add(cle_art(a.get("nom")))
    u = "https://docs.google.com/spreadsheets/d/1-ANd1ryleo8jOcjUr5rnV2J7HfhO6sL6G3bcjBg8ZNg/gviz/tq?tqx=out:csv&headers=1&sheet=Boutique"
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "amicale-bureau"}), timeout=60) as rep:
        lignes = list(csv.reader(io.StringIO(rep.read().decode("utf-8"))))
    if len(lignes) > 1:
        # Version 118 (demande de Thomas) : quand l'onglet a des articles, lui seul dit ce qui est permanent.
        # Un article HelloAsso absent de l'onglet (t-shirts...) est une commande ponctuelle.
        perm = set()
        tt = [cle_art(x) for x in lignes[0]]
        col = lambda m: next((i for i, x in enumerate(tt) if x.startswith(m)), -1)
        ca, cd, cf = col("article"), col("début"), col("fin")
        for l in lignes[1:]:
            n = cle_art(l[ca]) if 0 <= ca < len(l) else ""
            if not n: continue
            dates = any(0 <= c < len(l) and l[c].strip() for c in (cd, cf))
            if dates: ponct.add(n); perm.discard(n)
            elif n not in ponct: perm.add(n)
    if perm:
        extra["boutique_permanents"] = sorted(perm)
except Exception as e:
    print("Articles de la boutique : lecture impossible (" + type(e).__name__ + ").")

# 1 bis. Script Google « Bureau de l'amicale » : listing, sport, idées, naissance, matériel,
# et boutique (on lui envoie les commandes HelloAsso, il les range dans son tableau à cocher)
# Adresse nettoyée : espaces ou retours à la ligne collés par erreur, « Jeton : » copié avec le jeton
B_URL = re.sub(r"\s+", "", os.environ.get("BUREAU_URL", ""))
B_URL = re.sub(r"(?i)jeton=jeton:?", "jeton=", B_URL)
B_URL = re.sub(r"(?i)[?&]\s*jeton\s*[=:]\s*", "?jeton=", B_URL)
# Jeton collé juste après /exec, sans « ?jeton= »
B_URL = re.sub(r"/exec[?&=:]?(?:jeton[=:]?)?([A-Za-z0-9]{64})$", r"/exec?jeton=\1", B_URL, flags=re.I)
if B_URL:
    # Contrôle sans rien afficher du secret
    pb = []
    if not B_URL.startswith("https://script.google.com/macros/s/"): pb.append("ne commence pas par https://script.google.com/macros/s/")
    if "/exec?jeton=" not in B_URL:
        pb.append("ne contient pas /exec?jeton=")
        pb.append("finit par /exec" if B_URL.endswith("/exec") else "finit par /dev" if "/dev" in B_URL else "contient jeton=" if "jeton=" in B_URL else "pas de jeton=")
        pb.append(str(len(B_URL)) + " caractères en tout")
        i = B_URL.find("/exec")
        if i < 0: pb.append("pas de /exec")
        else:
            suite = B_URL[i + 5:i + 12]
            pb.append("après /exec : " + "".join(ch if not ch.isalnum() else "x" for ch in suite) + " (x = lettre ou chiffre)")
    elif len(B_URL.split("?jeton=", 1)[1]) != 64: pb.append("jeton de " + str(len(B_URL.split("?jeton=", 1)[1])) + " caractères au lieu de 64")
    if B_URL.count("http") > 1: pb.append("contient deux adresses")
    if pb: print("Secret BUREAU_URL à vérifier : " + ", ".join(pb) + ".")
    try:
        if commandes_boutique is not None:
            req = urllib.request.Request(B_URL, data=json.dumps({"commandes": commandes_boutique}).encode("utf-8"),
                                         headers={"User-Agent": "amicale-bureau", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as rep:
                b = json.loads(rep.read().decode("utf-8") or "{}")
        else:
            b = lire_json(B_URL)
        if b.get("ok"):
            # L'adresse du script (avec son jeton) va dans le fichier chiffré : l'appli s'en sert pour lire et cocher en direct
            extra["script"] = B_URL
            for k in ("amicalistes", "sportifs", "idees", "naissance", "materiel", "listes", "tournees"):
                if isinstance(b.get(k), dict) and not b[k].get("erreur"):
                    extra[k] = b[k]
                elif isinstance(b.get(k), dict):
                    print("Script Bureau,", k, ":", b[k]["erreur"])
        else:
            print("Script Bureau : jeton refusé ou réponse inattendue.")
    except Exception as e:
        print("Script Bureau injoignable (" + type(e).__name__ + ").")

# 1 quater. OneSignal : téléphones abonnés aux notifications
OS_CLE = os.environ.get("ONESIGNAL_CLE", "").strip()
if OS_CLE:
    try:
        a = lire_json("https://api.onesignal.com/apps/ff8f17cb-65d5-4a47-8825-8860c79a6e52", entetes={"Authorization": "Key " + OS_CLE})
        extra["notifications"] = {"abonnes": a.get("messageable_players"), "total": a.get("players")}
    except Exception as e:
        print("OneSignal : lecture impossible (" + type(e).__name__ + ").")

# 2. Comparer avec la version en ligne (sans la date) pour ne pas changer le fichier pour rien
ancien = None
try:
    c = json.loads(SORTIE.read_text(encoding="utf-8"))
    b = lambda x: base64.b64decode(c[x])
    ancien = json.loads(AESGCM(cle(b("s"))).decrypt(b("i"), b("d"), None).decode("utf-8"))
except Exception:
    pass
sans_date = lambda d: {k: v for k, v in (d or {}).items() if k != "maj"}
if ancien and ancien.get("tuiles") == tuiles and sans_date(ancien.get("comptes")) == sans_date(comptes) and ancien.get("extra", {}) == extra:
    print("Comptes inchangés.")
    sys.exit(0)

comptes["maj"] = datetime.datetime.now(ZoneInfo("Europe/Paris")).strftime("%d/%m/%Y")
contenu = {"tuiles": tuiles, "comptes": comptes, "extra": extra}

# 3. Chiffrer et écrire
sel, iv = os.urandom(16), os.urandom(12)
d = AESGCM(cle(sel)).encrypt(iv, json.dumps(contenu, ensure_ascii=False).encode("utf-8"), None)
b64 = lambda x: base64.b64encode(x).decode()
SORTIE.parent.mkdir(exist_ok=True)
SORTIE.write_text(json.dumps({"s": b64(sel), "i": b64(iv), "n": TOURS, "d": b64(d)}) + "\n", encoding="utf-8")
print("Comptes mis à jour :", len(comptes.get("enveloppes", [])), "enveloppes.")
