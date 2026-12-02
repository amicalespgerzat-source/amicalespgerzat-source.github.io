"""Calendrier des tournées : bilan et remise à zéro de fin de campagne (demande de Thomas, 02/12/2026).

  python3 .github/calendrier_raz.py bilan     écrit le bilan de la campagne dans calendrier/bilans/ (CSV)
  python3 .github/calendrier_raz.py effacer   efface les coches et les notes dans Firebase

Bilan : par tournée, adresses, faites, à repasser, pas faites (comptes seulement, aucune note).
Effacer : nœuds « coches » et « notes » des trois communes. Le nœud « rappels » n'est JAMAIS touché
(les rappels gardés pour l'an prochain s'effacent seuls au bout de 16 mois, dans la page).
L'adresse de la base est lue dans calendrier/config.js. Lancé par .github/workflows/calendrier-raz.yml.
Le bilan PDF par mail (fin janvier) est fait par calendrier_mail.py."""
import csv, datetime, json, os, re, sys, urllib.request

ICI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # racine du site
CAL = os.path.join(ICI, "calendrier")
COMMUNES = [("gerzat", "Gerzat"), ("aulnat", "Aulnat"), ("malintrat", "Malintrat")]
PALETTE = ["#d1495b", "#2e86ab", "#e09f3e", "#3a9a68", "#8e5ec7", "#e0662f", "#1c9a9a", "#c4508e",
           "#6f8f22", "#4f6bd8", "#a8743a", "#c9b81f", "#5aa9d8", "#9b3d3d", "#55b88a", "#7d6aa8"]


def base():
    m = re.search(r'COCHES_FB\s*=\s*"([^"]+)"', open(os.path.join(CAL, "config.js")).read())
    if not m:
        sys.exit("Pas d'adresse Firebase dans calendrier/config.js : rien n'est fait.")
    return m.group(1).rstrip("/")


def lire(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read().decode() or "null") or {}


def compter():
    """[commune, tournée, adresses, faites, à repasser, couleur, total ?] par tournée, puis totaux. Et le nombre de coches."""
    fb, snap = base(), json.load(open(os.path.join(CAL, "snapshot.json")))
    lignes, total_coches = [], 0
    for c, nom in COMMUNES:
        d = json.load(open(os.path.join(CAL, c + ".json")))
        assign = snap[c]["assign"] if isinstance(snap[c]["assign"], str) else "".join(snap[c]["assign"])
        coches = lire(f"{fb}/coches/{c}.json")
        total_coches += len(coches)
        tot, fait, rep = {}, {}, {}
        for i, p in enumerate(d["pts"]):
            s = assign[i] if i < len(assign) else "."
            if s == ".":
                continue
            tot[s] = tot.get(s, 0) + 1
            v = coches.get(f"k{p[2]}:{p[3]}:{p[4] or ''}")
            if v is True:
                fait[s] = fait.get(s, 0) + 1
            elif v == "r":
                rep[s] = rep.get(s, 0) + 1
        cT = cF = cR = 0
        for sec in snap[c]["sectors"]:
            n, f, r = tot.get(sec["c"], 0), fait.get(sec["c"], 0), rep.get(sec["c"], 0)
            cT += n; cF += f; cR += r
            lignes.append([nom, sec["name"], n, f, r, PALETTE[(sec.get("color") or 0) % 16], False])
        lignes.append([nom, "Total " + nom, cT, cF, cR, None, True])
    g = [sum(x[k] for x in lignes if x[6]) for k in (2, 3, 4)]
    lignes.append(["Toutes communes", "Total", *g, None, True])
    return lignes, total_coches


def pc(a, n):
    return f"{100 * a / n:.1f}".replace(".", ",") if n else "0"


def bilan():
    lignes, total_coches = compter()
    if not total_coches:
        print("Aucune coche dans la base : pas de bilan à écrire.")
        return
    jour = datetime.date.today().isoformat()
    os.makedirs(os.path.join(CAL, "bilans"), exist_ok=True)
    chemin = os.path.join(CAL, "bilans", f"bilan-{jour}.csv")
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Commune", "Tournée", "Adresses", "Faites", "À repasser", "Pas faites", "% faites", "% à repasser"])
        for c, t, n, fa, r, _, _ in lignes:
            w.writerow([c, t, n, fa, r, max(0, n - fa - r), pc(fa, n), pc(r, n)])
        w.writerow([])
        w.writerow([f"Bilan de la tournée des calendriers, gardé automatiquement le {datetime.date.today():%d/%m/%Y} avant la remise à zéro."])
    for x in lignes:
        print(";".join(map(str, x[:5])))
    print("Bilan écrit :", os.path.relpath(chemin, ICI))


def effacer():
    fb = base()
    for noeud in ("coches", "notes"):          # jamais « rappels »
        for c, _ in COMMUNES:
            req = urllib.request.Request(f"{fb}/{noeud}/{c}.json", method="DELETE")
            with urllib.request.urlopen(req, timeout=30) as r:
                print(f"{noeud}/{c} effacé ({r.status})")
    print("Rappels non touchés.")


if __name__ == "__main__":
    {"bilan": bilan, "effacer": effacer}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
