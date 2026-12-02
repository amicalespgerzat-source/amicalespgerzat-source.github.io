"""Calendrier des tournées : bilan PDF envoyé par mail (demande de Thomas, 02/12/2026).

Ouvre le tableau de suivi en ligne (calendrier/suivi.html) dans un navigateur sans écran, attend que les
coches soient lues, touche « Bilan PDF » comme on le ferait à la main, puis envoie ce PDF par mail.
Le PDF est donc exactement celui du bouton du suivi.

Mail par Gmail (SMTP), avec les secrets du dépôt :
  MAIL_EXPEDITEUR    adresse Gmail qui envoie (compte de l'amicale)
  MAIL_MOT_DE_PASSE  mot de passe d'application Google de ce compte (pas le mot de passe du compte)
  MAIL_DESTINATAIRE  une ou plusieurs adresses, séparées par des virgules
Aucune adresse n'est écrite dans le dépôt, qui est public.
Sans ces secrets, le PDF est fait et gardé dans les fichiers de la tâche, mais pas envoyé.
Lancé par .github/workflows/calendrier-bilan.yml (fin janvier, ou à la main)."""
import datetime, os, re, smtplib, sys
from email.message import EmailMessage
from playwright.sync_api import sync_playwright

URL = os.environ.get("SUIVI_URL", "https://amicalespgerzat-source.github.io/calendrier/suivi.html")
SORTIE = os.environ.get("SORTIE", "bilan")


def fabriquer():
    os.makedirs(SORTIE, exist_ok=True)
    with sync_playwright() as p:
        exe = os.environ.get("CHROME_PATH")   # tests seulement
        b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = b.new_page(accept_downloads=True)
        libs = os.environ.get("TEST_LIBS")   # tests seulement : bibliothèques locales à la place de cdnjs
        if libs:
            page.route(re.compile(r"cdnjs\.cloudflare\.com"), lambda r: r.fulfill(path=os.path.join(libs, r.request.url.rsplit("/", 1)[1])))
        page.goto(URL + ("&" if "?" in URL else "?") + "t=" + datetime.datetime.now().strftime("%Y%m%d%H%M"))
        page.wait_for_selector("#bilanBox:not([hidden])", timeout=90000)
        resume = page.inner_text("#info")
        with page.expect_download(timeout=90000) as dl:
            page.click("#bilanPdf")
        d = dl.value
        chemin = os.path.join(SORTIE, d.suggested_filename or "Bilan calendriers.pdf")
        d.save_as(chemin)
        b.close()
    return chemin, re.sub(r"\s*Mis à jour.*$", "", resume.strip(), flags=re.S)


def envoyer(chemin, resume):
    exp, mdp, dest = (os.environ.get(k, "").strip() for k in ("MAIL_EXPEDITEUR", "MAIL_MOT_DE_PASSE", "MAIL_DESTINATAIRE"))
    if not (exp and mdp and dest):
        print("Secrets du mail absents : PDF fait, gardé dans les fichiers de la tâche, mais pas envoyé.")
        return
    jour = datetime.date.today()
    m = EmailMessage()
    m["Subject"] = f"Bilan de la tournée des calendriers au {jour:%d/%m/%Y}"
    m["From"] = f"Calendrier Gerzat <{exp}>"
    m["To"] = dest
    m.set_content(f"Bonjour,\n\nVoici le bilan de la tournée des calendriers au {jour:%d/%m/%Y}.\n\n{resume}\n\n"
                  "Le détail par tournée est dans le PDF joint (le même que le bouton « Bilan PDF » du suivi).\n\n"
                  "Message envoyé automatiquement par le calendrier des tournées.\n")
    m.add_attachment(open(chemin, "rb").read(), maintype="application", subtype="pdf", filename=os.path.basename(chemin))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(exp, mdp.replace(" ", ""))
        s.send_message(m)
    print("Bilan envoyé par mail.")


if __name__ == "__main__":
    chemin, resume = fabriquer()
    print("PDF :", chemin, "|", resume)
    envoyer(chemin, resume)
