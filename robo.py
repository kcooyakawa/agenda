#!/usr/bin/env python3
"""
Robô da Agenda PUMP THE JAM — festas flashback e dance music (SP capital + interior).

Fontes automáticas: Sympla, Eventbrite, Shotgun, Ticket360, Clube do Ingresso (dados JSON-LD das páginas de busca).
Fonte manual: extras.csv (Toco, kaikans, Energia 97, shows como Double You...).
Saída: docs/index.html (calendário visual), docs/agenda.json, docs/agenda.ics
"""
import csv, json, os, re, time, html, unicodedata, datetime as dt
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse, urlunparse, parse_qsl
import requests
from bs4 import BeautifulSoup

TERMOS = ["flashback", "anos 90", "anos 80", "anos 2000", "eurodance", "eletrohits", "remember", "kaikan", "double you", "energia 97", "toco"]
CIDADES = {  # sympla : eventbrite
    "sao-paulo-sp": "sao-paulo", "campinas-sp": "campinas", "santos-sp": "santos",
    "sao-jose-dos-campos-sp": "sao-jose-dos-campos", "ribeirao-preto-sp": "ribeirao-preto",
    "sorocaba-sp": "sorocaba", "jundiai-sp": "jundiai", "piracicaba-sp": "piracicaba",
    "bauru-sp": "bauru", "sao-jose-do-rio-preto-sp": "sao-jose-do-rio-preto",
    "sao-carlos-sp": "sao-carlos", "santo-andre-sp": "santo-andre",
    "sao-bernardo-do-campo-sp": "sao-bernardo-do-campo", "guarulhos-sp": "guarulhos",
}
TEMA = re.compile(r"cl[uo]be dos 30|kombuca|flash ?back|anos ?(70|80|90|2000)|\b(80|90|00)'?s\b|ploc|eurodance|poper[ôo]|"
                  r"dance music|\btoco\b|kaikan|energia ?97|double you|remember|nostalgi|"
                  r"eletro ?hits|new wave|disco|cringe|passinho|freestyle", re.I)
FORA = re.compile(r"pagode|sertanej|gospel|infantil|curso|workshop|palestra", re.I)
UA = {"User-Agent": "Mozilla/5.0 (compatible; PUMPTHEJAM-agenda/1.0; pumpthejamwear@gmail.com)"}
UTM = {"utm_source": "pumpthejam", "utm_medium": "agenda", "utm_campaign": "agenda_flashback"}
OUT = Path("docs"); OUT.mkdir(exist_ok=True)


def slug(txt, n=40):
    t = unicodedata.normalize("NFKD", txt or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:n]


def com_utm(url, content, term=""):
    if not url: return ""
    p = urlparse(url); q = dict(parse_qsl(p.query)); q.update(UTM); q["utm_content"] = content
    if term: q["utm_term"] = term
    return urlunparse(p._replace(query=urlencode(q)))


def jsonld(html_txt):
    out = []
    for s in BeautifulSoup(html_txt, "html.parser").find_all("script", type="application/ld+json"):
        try: data = json.loads(s.string or "")
        except Exception: continue
        pilha = data if isinstance(data, list) else [data]
        while pilha:
            d = pilha.pop()
            if not isinstance(d, dict): continue
            t = d.get("@type", ""); t = t if isinstance(t, str) else " ".join(t)
            if "Event" in t: out.append(d)
            for k in ("itemListElement", "@graph", "item"):
                v = d.get(k)
                if isinstance(v, list): pilha += v
                elif isinstance(v, dict): pilha.append(v)
    return out


def norm(ev, fonte):
    loc = ev.get("location") or {}
    if isinstance(loc, list): loc = loc[0] if loc else {}
    end = loc.get("address") or {}
    img = ev.get("image") or ""
    if isinstance(img, list): img = img[0] if img else ""
    if isinstance(img, dict): img = img.get("url", "")
    return {"nome": (ev.get("name") or "").strip(), "inicio": ev.get("startDate", ""),
            "local": loc.get("name", ""),
            "cidade": end.get("addressLocality", "") if isinstance(end, dict) else str(end),
            "url": ev.get("url", ""), "imagem": img, "fonte": fonte, "tipo": "festa"}


def get(url, fonte):
    try:
        r = requests.get(url, headers=UA, timeout=25); r.raise_for_status()
        return [norm(e, fonte) for e in jsonld(r.text)]
    except Exception as e:
        print(f"  ! {fonte} {url[:70]}: {e}"); return []


PLANILHA = "https://docs.google.com/spreadsheets/d/1bUdPBfMe9ZJufkDr8IeF9y_nkGOJFAbgWeyVDygfHhI/export?format=csv&gid=0"


def planilha():
    """Festas manuais (kaikans, Toco, Energia 97...) da planilha do Google."""
    try:
        r = requests.get(PLANILHA, headers=UA, timeout=25); r.raise_for_status()
        r.encoding = "utf-8"
        linhas = r.text.splitlines()
        if not linhas or not linhas[0].lower().startswith("nome"): return []
    except Exception as e:
        print("  ! planilha:", e); return []
    evs = []
    for row in csv.DictReader(linhas):
        nome = (row.get("nome") or "").strip(); data = (row.get("data") or "").strip()
        if not nome or not data or nome.lower().startswith("exemplo"): continue
        m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", data)
        if m: data = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
        hora = (row.get("hora") or "22:00").strip()[:5] or "22:00"
        evs.append({"nome": nome, "inicio": f"{data}T{hora}", "local": (row.get("local") or "").strip(),
                    "cidade": (row.get("cidade") or "").strip(), "url": (row.get("url") or "").strip(),
                    "imagem": (row.get("imagem") or "").strip(), "fonte": "planilha",
                    "tipo": (row.get("tipo") or "festa").strip().lower(), "manual": True})
    print(f"- planilha: {len(evs)}")
    return evs


def shotgun(page):
    """Shotgun: lê a lista de eventos de SP, filtra pelo tema e só abre os que combinam."""
    out = []
    try:
        page.goto("https://shotgun.live/pt-br/cities/sao-paulo", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(4000)
        for _ in range(8):
            page.mouse.wheel(0, 4000); page.wait_for_timeout(1500)
        cards = page.eval_on_selector_all('a[href*="/events/"]', "els=>els.map(a=>({h:a.href.split('?')[0],t:a.innerText}))")
    except Exception as e:
        print("  ! shotgun lista:", e); return out
    vistos = set()
    alvo = [c["h"] for c in cards if TEMA.search(c["t"] + " " + c["h"].replace("-", " ")) and not (c["h"] in vistos or vistos.add(c["h"]))]
    for href in alvo[:15]:
        time.sleep(4)
        try:
            page.goto(href, wait_until="domcontentloaded", timeout=45000)
            for e in jsonld(page.content()):
                ev = norm(e, "shotgun"); ev["url"] = ev["url"] or href; out.append(ev)
        except Exception as e:
            print("  ! shotgun evento:", e)
    print(f"- shotgun: {len(cards)} na lista, {len(alvo)} no tema, {len(out)} lidos")
    return out


def extras():
    evs = []
    f = Path("extras.csv")
    if not f.exists(): return evs
    linhas = [l for l in f.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    for r in csv.DictReader(linhas):
        hora = (r.get("hora") or "22:00").strip()
        evs.append({"nome": r["nome"], "inicio": f'{r["data"]}T{hora}', "local": r.get("local", ""),
                    "cidade": r.get("cidade", ""), "url": r.get("url", ""), "imagem": r.get("imagem", ""),
                    "fonte": "manual", "tipo": r.get("tipo") or "festa", "manual": True})
    return evs


MES = {"jan":1,"fev":2,"mar":3,"abr":4,"mai":5,"jun":6,"jul":7,"ago":8,"set":9,"out":10,"nov":11,"dez":12}


def data_sympla(txt):
    """'Sexta, 04 de Dez às 18:00' -> '2026-12-04T18:00'"""
    m = re.search(r"(\d{1,2}) de (\w{3})\w*(?:.*?(\d{1,2}:\d{2}))?", txt, re.I)
    if not m: return ""
    d, mes = int(m.group(1)), MES.get(m.group(2).lower()[:3])
    if not mes: return ""
    hoje = dt.date.today(); ano = hoje.year + (1 if mes < hoje.month else 0)
    return f"{ano}-{mes:02d}-{d:02d}T{m.group(3) or '22:00'}"


def sympla(page, cidade, termo):
    """Sympla monta a lista no navegador: usa Chromium (Playwright) e lê os cards."""
    url = f"https://www.sympla.com.br/eventos/{cidade}?s={quote(termo)}"
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector('a[href*="/evento/"]', timeout=12000)
    except Exception:
        return []
    cards = page.eval_on_selector_all('a[href*="/evento/"]', """els => els.map(a => ({
        href: a.href.split('?')[0], txt: a.innerText,
        img: (a.querySelector('img')||{}).src || ''}))""")
    out = []
    for c in cards:
        linhas = [l.strip() for l in c["txt"].split("\n") if l.strip()]
        if len(linhas) < 2: continue
        quando = next((l for l in linhas if re.search(r"\d{1,2} de \w{3}", l)), "")
        onde = next((l for l in linhas if re.search(r", [A-Z]{2}$", l)), "")
        if onde and not onde.endswith("SP"): continue
        out.append({"nome": linhas[0], "inicio": data_sympla(quando), "local": "",
                    "cidade": onde.split(",")[0], "url": c["href"], "imagem": c["img"],
                    "fonte": "sympla", "tipo": "show" if re.search(r"show|turn[êe]|tour", linhas[0], re.I) else "festa"})
    return out


BILHETERIAS = {  # fonte: (páginas de lista/busca, trecho do link de evento)
    "ticket360": ([f"https://www.ticket360.com.br/busca?q={quote(t)}" for t in ("toco", "flashback", "anos 90", "anos 80", "anos 2000")]
                  + ["https://www.ticket360.com.br/"], "/evento/"),
    "clubedoingresso": ([f"https://www.clubedoingresso.com/busca?q={quote(t)}" for t in ("toco", "flashback", "anos 90", "anos 80")]
                        + ["https://www.clubedoingresso.com/"], "/evento/"),
}


def bilheteria(page, fonte):
    """Ticket360 / Clube do Ingresso: varre buscas, filtra links pelo tema e lê o JSON-LD de cada evento."""
    listas, trecho = BILHETERIAS[fonte]
    alvo, out = [], []
    for url in listas:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000); page.wait_for_timeout(3000)
            page.mouse.wheel(0, 6000); page.wait_for_timeout(1500)
            cards = page.eval_on_selector_all(f'a[href*="{trecho}"]', "els=>els.map(a=>({h:a.href.split('?')[0],t:a.innerText}))")
        except Exception as e:
            print(f"  ! {fonte} lista:", e); continue
        for c in cards:
            if c["h"] not in alvo and TEMA.search(c["t"] + " " + c["h"].replace("-", " ")):
                alvo.append(c["h"])
        time.sleep(2)
    for href in alvo[:20]:
        time.sleep(3)
        try:
            page.goto(href, wait_until="domcontentloaded", timeout=45000)
            achou = [norm(e, fonte) for e in jsonld(page.content())]
            if not achou:  # sem JSON-LD: usa título da página + data no texto
                txt = page.inner_text("body"); m = re.search(r"(\d{2})/(\d{2})/(\d{4})", txt)
                if m: achou = [{"nome": page.title().split("|")[0].strip(), "inicio": f"{m[3]}-{m[2]}-{m[1]}T22:00",
                                "local": "", "cidade": "", "url": href, "imagem": "", "fonte": fonte, "tipo": "festa"}]
            for ev in achou: ev["url"] = ev["url"] or href; out.append(ev)
        except Exception as e:
            print(f"  ! {fonte} evento:", e)
    print(f"- {fonte}: {len(alvo)} no tema, {len(out)} lidos")
    return out


def coleta():
    evs = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        nav = p.chromium.launch()
        page = nav.new_page(user_agent=UA["User-Agent"], locale="pt-BR")
        for sym in CIDADES:
            for t in TERMOS:
                achou = sympla(page, sym, t)
                print(f"- sympla {sym} · {t}: {len(achou)}")
                evs += achou
                time.sleep(1)
        evs += shotgun(page)
        for f in BILHETERIAS: evs += bilheteria(page, f)
        nav.close()
    for sym, eb in CIDADES.items():
        for t in TERMOS[:6]:
            evs += get(f"https://www.eventbrite.com.br/d/brazil--{eb}/{quote(t.replace(' ', '-'))}/", "eventbrite")
            time.sleep(1)
    hoje = dt.date.today().isoformat()
    vistos, final = set(), []
    urls = set()
    for e in extras() + planilha() + evs:  # manuais primeiro: têm local preenchido
        k = (re.sub(r"\W", "", e["nome"].lower())[:40], e["inicio"][:10])
        u = (e.get("url") or "").split("?")[0].rstrip("/")
        if u and u in urls: continue
        txt = e["nome"] + " " + e["local"]
        ok = e.get("manual") or (TEMA.search(txt) and not FORA.search(txt))
        if e["nome"] and e["inicio"][:10] >= hoje and k not in vistos and ok:
            vistos.add(k); final.append(e)
            if u: urls.add(u)
    final.sort(key=lambda e: e["inicio"])
    for e in final:
        e["link"] = com_utm(e["url"], slug(e["nome"]), slug(e.get("cidade", "")))
    return final


def ics(evs):
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//PUMP THE JAM//Agenda//PT",
         "X-WR-CALNAME:Agenda Flashback PUMP THE JAM", "X-WR-TIMEZONE:America/Sao_Paulo"]
    for i, e in enumerate(evs):
        d = re.sub(r"[-:]", "", e["inicio"])[:13].ljust(13, "0")
        L += ["BEGIN:VEVENT", f"UID:ptj-{i}-{d}@pumpthejam.com.br", f"DTSTART;TZID=America/Sao_Paulo:{d}00",
              f"SUMMARY:{e['nome']}", f"LOCATION:{e['local']} - {e['cidade']}", f"URL:{e['link']}", "END:VEVENT"]
    L.append("END:VCALENDAR")
    (OUT / "agenda.ics").write_text("\r\n".join(L), encoding="utf-8")


def pagina(evs):
    tpl = Path("template.html").read_text(encoding="utf-8")
    dados = json.dumps(evs, ensure_ascii=False).replace("</", "<\\/")
    agora = dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    (OUT / "index.html").write_text((tpl.replace("__DADOS__", dados).replace("__ATUALIZADO__", agora)
                                     .replace("__GA4_ID__", os.environ.get("GA4_ID", ""))
                                     .replace("__META_PIXEL_ID__", os.environ.get("META_PIXEL_ID", ""))),
                                    encoding="utf-8")


if __name__ == "__main__":
    evs = coleta()
    (OUT / "agenda.json").write_text(json.dumps(evs, ensure_ascii=False, indent=2), encoding="utf-8")
    ics(evs); pagina(evs)
    print(f"\n{len(evs)} eventos → docs/index.html, agenda.json, agenda.ics")
