# Amicale des Sapeurs-Pompiers de Gerzat
# Lancé par GitHub (.github/workflows/boutique.yml), toutes les heures en journée ou à la main.
# Lit les boutiques HelloAsso de l'amicale (API, secrets HELLOASSO_ID et HELLOASSO_SECRET)
# et écrit leurs articles dans boutique/helloasso.json : seulement ce qui est déjà public
# sur HelloAsso (nom, description, prix, photo, lien, dates). L'appli lit ce fichier (page Boutique)
# et le complète avec l'onglet « Boutique » du Google Sheets « Gestion affichage ».
import json, os, pathlib, sys, urllib.error, urllib.parse, urllib.request

API = "https://api.helloasso.com"
ORGA = "amicale-des-sapeurs-pompiers-de-gerzat"
ID = os.environ.get("HELLOASSO_ID", "").strip()
SECRET = os.environ.get("HELLOASSO_SECRET", "").strip()
if not (ID and SECRET):
    print("Secrets manquants (HELLOASSO_ID, HELLOASSO_SECRET) : rien n'est fait.")
    sys.exit(0)


def demande(url, donnees=None, jeton=None):
    entetes = {"Accept": "application/json", "User-Agent": "AmicaleSPGerzat/1.0"}
    if jeton:
        entetes["Authorization"] = "Bearer " + jeton
    if donnees is not None:
        donnees = urllib.parse.urlencode(donnees).encode()
        entetes["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=donnees, headers=entetes), timeout=30) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as err:
        print("HelloAsso a refusé :", err.code, url.split("?")[0], (err.read() or b"").decode("utf-8", "replace")[:300])
        return None


jeton = demande(API + "/oauth2/token", {"grant_type": "client_credentials", "client_id": ID, "client_secret": SECRET})["access_token"]

formulaires, page_ = [], 1
while True:
    q = urllib.parse.urlencode({"formTypes": "Shop", "pageSize": 100, "pageIndex": page_})
    rep = demande(f"{API}/v5/organizations/{ORGA}/forms?{q}", jeton=jeton) or {}
    formulaires += rep.get("data") or []
    if page_ >= ((rep.get("pagination") or {}).get("totalPages") or 1) or not rep.get("data"):
        break
    page_ += 1

euros = lambda c: None if c is None else round(c / 100, 2)
photo = lambda p: (p or {}).get("publicUrl") or ""
sortie = []
for f in formulaires:
    slug = f.get("formSlug")
    d = demande(f"{API}/v5/organizations/{ORGA}/forms/Shop/{slug}/public", jeton=jeton) or {}
    sortie.append({
        "titre": d.get("title") or f.get("title"),
        "lien": d.get("url") or f.get("url"),
        "etat": d.get("state") or f.get("state"),
        "debut": d.get("startDate") or f.get("startDate"),
        "fin": d.get("endDate") or f.get("endDate"),
        "description": d.get("description") or f.get("description") or "",
        "photo": photo(d.get("banner")) or photo(d.get("logo")),
        "articles": [{
            "nom": t.get("label"),
            "description": t.get("description") or "",
            "prix": euros(t.get("price")),
            "prix_mini": euros(t.get("minAmount")),
            "photo": photo(t.get("picture")),
            "debut_vente": t.get("saleStartDate"),
            "fin_vente": t.get("saleEndDate"),
            "max_par_personne": t.get("maxPerUser"),
            "questions": [{"question": c.get("label"), "type": c.get("type"), "choix": c.get("values")} for c in t.get("customFields") or []],
            "options": [{"nom": o.get("label"), "prix": euros(o.get("price"))} for o in t.get("extraOptions") or []],
        } for t in d.get("tiers") or []],
    })
    print(sortie[-1]["titre"], ":", len(sortie[-1]["articles"]), "article(s)")

pathlib.Path("boutique").mkdir(exist_ok=True)
if not formulaires and pathlib.Path("boutique/helloasso.json").exists():
    print("Aucune boutique lue : fichier gardé tel quel.")
    sys.exit(0)
pathlib.Path("boutique/helloasso.json").write_text(json.dumps(sortie, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(len(sortie), "boutique(s) HelloAsso.")
