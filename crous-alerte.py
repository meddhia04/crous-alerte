import json, os, smtplib, ssl, time, urllib.request
from email.message import EmailMessage
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = os.environ["URL"]
EMAIL = os.environ.get("EMAIL")
APP_PASSWORD = os.environ.get("APP_PASSWORD")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC")
BASE = "https://trouverunlogement.lescrous.fr"
STATE = Path("state.json")


def full(href):
    return href if href.startswith("http") else BASE + href


def ntfy(titre, corps, click=None, prio="default"):
    if not NTFY_TOPIC:
        return
    headers = {"Title": titre, "Priority": prio}
    if click:
        headers["Click"] = click
    try:
        req = urllib.request.Request(f"https://ntfy.sh/{NTFY_TOPIC}",
                                     data=corps.encode("utf-8"), headers=headers)
        urllib.request.urlopen(req, timeout=20)
    except Exception as e:
        print("ntfy a échoué :", e)


def mail(sujet, corps):
    if not (EMAIL and APP_PASSWORD):
        return
    try:
        msg = EmailMessage()
        msg["Subject"] = sujet
        msg["From"] = msg["To"] = EMAIL
        msg.set_content(corps)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465,
                              context=ssl.create_default_context()) as s:
            s.login(EMAIL, APP_PASSWORD)
            s.send_message(msg)
    except Exception as e:
        print("mail a échoué :", e)


def lire_logements():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(locale="fr-FR", viewport={"width": 1366, "height": 900})
        page.set_default_timeout(60000)
        page.route("**/*", lambda r: r.abort()
                   if r.request.resource_type in ("image", "media", "font")
                   else r.continue_())
        page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)
        liens = page.locator("a[href*='accommodation']")
        res = {}
        for i in range(liens.count()):
            href = liens.nth(i).get_attribute("href")
            res[href] = liens.nth(i).inner_text().strip() or href
        browser.close()
        return res


def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    seen = set(state.get("seen", []))
    fails = state.get("fails", 0)
    last_beat = state.get("last_beat", 0)

    try:
        actuels = lire_logements()
    except Exception as e:
        fails += 1
        print(f"Échec n°{fails} : {str(e)[:150]}")
        if fails == 6:   # environ 30 minutes d'échecs
            ntfy("CROUS : site inaccessible",
                 "6 échecs de suite depuis GitHub. Le script continue d'essayer.")
        state["fails"] = fails
        STATE.write_text(json.dumps(state))
        return

    print(f"{len(actuels)} logement(s) détecté(s)")
    if fails >= 6:
        ntfy("CROUS : site de nouveau accessible", "La surveillance a repris.")

    nouveaux = {h: t for h, t in actuels.items() if h not in seen}
    if nouveaux:
        corps = "\n\n".join(f"{t}\n{full(h)}" for h, t in nouveaux.items())
        ntfy("CROUS Nice - logement dispo", corps,
             click=full(next(iter(nouveaux))), prio="urgent")
        mail(f"🏠 {len(nouveaux)} logement(s) CROUS à Nice !", corps)

    if time.time() - last_beat > 86400:
        ntfy("CROUS : surveillance active", "Le script tourne toujours.")
        last_beat = time.time()

    STATE.write_text(json.dumps({"seen": list(actuels), "fails": 0, "last_beat": last_beat}))


if __name__ == "__main__":
    main()
