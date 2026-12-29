import base64
import io
import json
import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

APP_TITLE = "Regaliamo un sogno!"
DB_FILE = "database_ordini.json"
DEFAULT_PIN = "1234"
AUTO_SYNC_INTERVAL_SEC = 600  # 10 minuti
STATI_ORDINE = ["Da preparare", "Pronto", "Consegnato"]

DEFAULT_PRODOTTI = [
    {"id": "p1", "nome": "Frollini al burro", "categoria": "Biscotti", "prezzo": 6.0, "scorte": 30, "attivo": True},
    {"id": "p2", "nome": "Cantucci alle mandorle", "categoria": "Biscotti", "prezzo": 7.0, "scorte": 25, "attivo": True},
    {"id": "p3", "nome": "Giardiniera della casa", "categoria": "Giardiniere", "prezzo": 8.0, "scorte": 20, "attivo": True},
    {"id": "p4", "nome": "Marmellata di arance", "categoria": "Marmellate", "prezzo": 6.5, "scorte": 24, "attivo": True},
    {"id": "p5", "nome": "Confettura di fragole", "categoria": "Marmellate", "prezzo": 6.5, "scorte": 20, "attivo": True},
]

_SYNC_LOCK = threading.Lock()
_SYNC_STATE: Dict[str, Any] = {
    "last_sync": None,
    "last_status": None,
    "last_push_ts": 0.0,
}


def stato_iniziale() -> Dict[str, Any]:
    return {
        "admin_pin": DEFAULT_PIN,
        "prodotti": [dict(p) for p in DEFAULT_PRODOTTI],
        "ordini": [],
        "github": {
            "enabled_auto": True,
            "token": "",
            "owner": "",
            "repo": "",
            "path": DB_FILE,
            "branch": "main",
        },
    }


def normalizza_stato_ordine(stato: Any) -> str:
    s = str(stato or "").strip()
    if s in STATI_ORDINE:
        return s
    return "Da preparare"


def normalizza_db(raw: Any) -> Dict[str, Any]:
    base = stato_iniziale()
    if not isinstance(raw, dict):
        return base
    base["admin_pin"] = str(raw.get("admin_pin") or DEFAULT_PIN)
    if isinstance(raw.get("prodotti"), list):
        base["prodotti"] = raw["prodotti"]
    if isinstance(raw.get("ordini"), list):
        ordini_puliti = []
        for o in raw["ordini"]:
            if isinstance(o, dict):
                item = dict(o)
                item["stato"] = normalizza_stato_ordine(item.get("stato"))
                ordini_puliti.append(item)
        base["ordini"] = ordini_puliti
    if isinstance(raw.get("github"), dict):
        base["github"].update(raw["github"])
    return base


def carica_db_locale() -> Dict[str, Any]:
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r", encoding="utf-8") as f:
                return normalizza_db(json.load(f))
        except Exception:
            pass
    return stato_iniziale()


def salva_db_locale(db: Dict[str, Any]) -> None:
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(normalizza_db(db), f, ensure_ascii=False, indent=2)


def get_github_cfg(db: Dict[str, Any]) -> Dict[str, Any]:
    gh = dict(db.get("github", {}))
    secrets_gh = {}
    try:
        if "github_sync" in st.secrets:
            secrets_gh = dict(st.secrets["github_sync"])
    except Exception:
        secrets_gh = {}

    token = (
        gh.get("token")
        or secrets_gh.get("token")
        or os.environ.get("GITHUB_TOKEN", "")
    ).strip()
    owner = (gh.get("owner") or secrets_gh.get("owner") or "").strip()
    repo = (gh.get("repo") or secrets_gh.get("repo") or "").strip()
    path = (gh.get("path") or secrets_gh.get("path") or DB_FILE).strip()
    branch = (gh.get("branch") or secrets_gh.get("branch") or "main").strip()
    enabled_auto = bool(gh.get("enabled_auto", True))

    return {
        "enabled_auto": enabled_auto,
        "token": token,
        "owner": owner,
        "repo": repo,
        "path": path,
        "branch": branch,
        "configured": bool(token and owner and repo),
    }


def push_json_github(db: Dict[str, Any], modalita: str = "manuale") -> Tuple[bool, str]:
    salva_db_locale(db)
    cfg = get_github_cfg(db)
    if not cfg["configured"]:
        msg = "Configura Token, Owner e Repo GitHub (oppure st.secrets['github_sync'])."
        with _SYNC_LOCK:
            _SYNC_STATE["last_status"] = ("error", msg)
        return False, msg

    url = f"https://api.github.com/repos/{cfg['owner']}/{cfg['repo']}/contents/{cfg['path']}"
    headers = {
        "Authorization": f"Bearer {cfg['token']}",
        "Accept": "application/vnd.github+json",
    }

    sha: Optional[str] = None
    try:
        r_get = requests.get(url, headers=headers, params={"ref": cfg["branch"]}, timeout=15)
        if r_get.status_code == 200:
            sha = r_get.json().get("sha")
    except Exception as e:
        msg = f"Errore lettura file su GitHub: {e}"
        with _SYNC_LOCK:
            _SYNC_STATE["last_status"] = ("error", msg)
        return False, msg

    payload_bytes = json.dumps(normalizza_db(db), ensure_ascii=False, indent=2).encode("utf-8")
    body: Dict[str, Any] = {
        "message": f"Sync {modalita} {cfg['path']} ({datetime.now().strftime('%Y-%m-%d %H:%M')})",
        "content": base64.b64encode(payload_bytes).decode("ascii"),
        "branch": cfg["branch"],
    }
    if sha:
        body["sha"] = sha

    try:
        r_put = requests.put(url, headers=headers, json=body, timeout=20)
        if r_put.status_code in (200, 201):
            ora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            msg = f"Sincronizzazione {modalita} completata su {cfg['owner']}/{cfg['repo']} ({cfg['path']})."
            with _SYNC_LOCK:
                _SYNC_STATE["last_sync"] = f"{ora} ({modalita})"
                _SYNC_STATE["last_status"] = ("success", msg)
                _SYNC_STATE["last_push_ts"] = time.time()
            return True, msg
        msg = f"GitHub API {r_put.status_code}: {r_put.text[:250]}"
        with _SYNC_LOCK:
            _SYNC_STATE["last_status"] = ("error", msg)
        return False, msg
    except Exception as e:
        msg = f"Errore invio su GitHub: {e}"
        with _SYNC_LOCK:
            _SYNC_STATE["last_status"] = ("error", msg)
        return False, msg


@st.cache_resource
def avvia_worker_sync_automatico() -> bool:
    def _loop() -> None:
        while True:
            time.sleep(AUTO_SYNC_INTERVAL_SEC)
            try:
                db_disk = carica_db_locale()
                cfg = get_github_cfg(db_disk)
                if cfg["enabled_auto"] and cfg["configured"]:
                    push_json_github(db_disk, modalita="automatica")
            except Exception:
                pass

    t = threading.Thread(target=_loop, name="github-autosync-10m", daemon=True)
    t.start()
    return True


def genera_pdf_ordini(ordini: List[Dict[str, Any]], titolo_filtro: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=28, leftMargin=28, topMargin=32, bottomMargin=28)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"<b>{APP_TITLE}</b> — Lista Ordini ({titolo_filtro})", styles["Title"]),
        Paragraph(f"Generato il: {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles["Normal"]),
        Spacer(1, 12),
    ]

    totale_euro = sum(float(o.get("totale", 0.0)) for o in ordini)
    totale_pezzi = sum(int(o.get("quantita", 0)) for o in ordini)
    story.append(
        Paragraph(
            f"<b>Riepilogo:</b> {len(ordini)} ordini · {totale_pezzi} articoli · <b>Totale: € {totale_euro:.2f}</b>",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 12))

    righe = [["Data", "Cliente", "Prodotto", "Cat.", "Qtà", "Totale", "Stato"]]
    for o in ordini:
        righe.append([
            str(o.get("data", ""))[:16],
            str(o.get("cliente", "")),
            str(o.get("prodotto", "")),
            str(o.get("categoria", "")),
            str(o.get("quantita", 0)),
            f"€ {float(o.get('totale', 0.0)):.2f}",
            normalizza_stato_ordine(o.get("stato")),
        ])

    tab = Table(righe, repeatRows=1)
    tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e5f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7f8")]),
        ("ALIGN", (4, 1), (5, -1), "RIGHT"),
    ]))
    story.append(tab)
    doc.build(story)
    return buf.getvalue()


def main() -> None:
    st.set_page_config(page_title=APP_TITLE, page_icon="🎁", layout="wide")
    avvia_worker_sync_automatico()

    if "db" not in st.session_state:
        st.session_state["db"] = carica_db_locale()
    if "admin_auth" not in st.session_state:
        st.session_state["admin_auth"] = False

    db: Dict[str, Any] = st.session_state["db"]

    ordini_all = db.get("ordini", [])
    totale_raccolto = sum(float(o.get("totale", 0.0)) for o in ordini_all)
    pezzi_totali = sum(int(o.get("quantita", 0)) for o in ordini_all)

    st.title(f"🎁 {APP_TITLE}")
    st.caption("Biscotti, giardiniera e marmellate fatte in casa per beneficenza")

    c1, c2, c3 = st.columns(3)
    c1.metric("💛 Valore raccolto per beneficenza", f"€ {totale_raccolto:.2f}")
    c2.metric("📦 Articoli ordinati", pezzi_totali)
    c3.metric("🧾 Ordini ricevuti", len(ordini_all))

    st.divider()

    pagina = st.sidebar.radio(
        "Navigazione",
        ["🏠 Home & Ordina", "📋 Lista Ordini & PDF", "🔐 Pannello Admin"],
    )

    if pagina == "🏠 Home & Ordina":
        prodotti_attivi = [p for p in db["prodotti"] if p.get("attivo", True)]
        categorie = ["Tutte"] + sorted({p.get("categoria", "Altro") for p in prodotti_attivi})
        cat_scelta = st.selectbox("Filtra per categoria", categorie)

        filtrati = (
            prodotti_attivi
            if cat_scelta == "Tutte"
            else [p for p in prodotti_attivi if p.get("categoria") == cat_scelta]
        )

        if not filtrati:
            st.info("Nessun articolo disponibile in questa categoria al momento.")
            return

        cols = st.columns(3)
        for idx, prod in enumerate(filtrati):
            with cols[idx % 3]:
                with st.container(border=True):
                    st.subheader(prod["nome"])
                    st.caption(f"Categoria: {prod['categoria']} · Disponibili: {prod['scorte']}")
                    st.markdown(f"**€ {float(prod['prezzo']):.2f}**")

                    max_q = int(prod.get("scorte", 0))
                    if max_q <= 0:
                        st.warning("Esaurito")
                        continue

                    qta = st.number_input(
                        "Quantità",
                        min_value=1,
                        max_value=max_q,
                        value=1,
                        key=f"qta_{prod['id']}",
                    )
                    cliente = st.text_input("Tuo nome", key=f"cli_{prod['id']}")
                    contatto = st.text_input("Telefono o nota (opzionale)", key=f"note_{prod['id']}")

                    if st.button("Conferma ordine", key=f"btn_{prod['id']}", use_container_width=True):
                        if not cliente.strip():
                            st.error("Inserisci il tuo nome per confermare l'ordine.")
                        else:
                            totale = float(prod["prezzo"]) * int(qta)
                            nuovo_ordine = {
                                "id": f"ord_{int(time.time() * 1000)}",
                                "data": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "cliente": cliente.strip(),
                                "contatto": contatto.strip(),
                                "prodotto_id": prod["id"],
                                "prodotto": prod["nome"],
                                "categoria": prod["categoria"],
                                "quantita": int(qta),
                                "totale": totale,
                                "stato": "Da preparare",
                            }
                            prod["scorte"] = max_q - int(qta)
                            db["ordini"].insert(0, nuovo_ordine)
                            salva_db_locale(db)
                            st.success(f"Grazie {cliente.strip()}! Ordine registrato (€ {totale:.2f}).")
                            st.rerun()

    elif pagina == "📋 Lista Ordini & PDF":
        st.subheader("Ordini ricevuti")
        if not ordini_all:
            st.info("Non ci sono ancora ordini registrati.")
            return

        categorie_ord = ["Tutte"] + sorted({o.get("categoria", "") for o in ordini_all if o.get("categoria")})
        stati_ord = ["Tutti"] + STATI_ORDINE

        f1, f2, f3 = st.columns(3)
        f_cat = f1.selectbox("Categoria", categorie_ord)
        f_stato = f2.selectbox("Stato", stati_ord)
        f_cli = f3.text_input("Cerca cliente").strip().lower()

        filtrati_ord = [
            o for o in ordini_all
            if (f_cat == "Tutte" or o.get("categoria") == f_cat)
            and (f_stato == "Tutti" or normalizza_stato_ordine(o.get("stato")) == f_stato)
            and (not f_cli or f_cli in str(o.get("cliente", "")).lower())
        ]

        st.dataframe(filtrati_ord, use_container_width=True, hide_index=True)

        d1, d2 = st.columns(2)
        pdf_filtrato = genera_pdf_ordini(filtrati_ord, "Filtrata")
        pdf_completo = genera_pdf_ordini(ordini_all, "Completa")

        d1.download_button(
            "📄 Esporta PDF (filtrata)",
            data=pdf_filtrato,
            file_name=f"ordini_filtrati_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
        d2.download_button(
            "📑 Esporta PDF (completa)",
            data=pdf_completo,
            file_name=f"ordini_completi_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

    else:
        st.subheader("Pannello Amministratore")
        if not st.session_state["admin_auth"]:
            pin = st.text_input("PIN Admin", type="password")
            if st.button("Accedi"):
                if pin == db.get("admin_pin", DEFAULT_PIN):
                    st.session_state["admin_auth"] = True
                    st.rerun()
                else:
                    st.error("PIN non valido.")
            return

        if st.button("Esci da Admin"):
            st.session_state["admin_auth"] = False
            st.rerun()

        tab_prod, tab_ord, tab_sync = st.tabs(["🧺 Prodotti & Scorte", "📦 Gestione Ordini", "☁️ JSON & GitHub Sync"])

        with tab_prod:
            st.markdown("### Aggiungi nuovo prodotto")
            with st.form("form_add_prod", clear_on_submit=True):
                c_n, c_cat, c_pre, c_sc = st.columns(4)
                nome = c_n.text_input("Nome articolo")
                categoria = c_cat.selectbox("Categoria", ["Biscotti", "Giardiniere", "Marmellate", "Altro"])
                prezzo = c_pre.number_input("Prezzo (€)", min_value=0.5, step=0.5, value=5.0)
                scorte = c_sc.number_input("Scorte iniziali", min_value=0, step=1, value=15)
                if st.form_submit_button("Aggiungi articolo"):
                    if nome.strip():
                        db["prodotti"].append({
                            "id": f"p_{int(time.time() * 1000)}",
                            "nome": nome.strip(),
                            "categoria": categoria,
                            "prezzo": float(prezzo),
                            "scorte": int(scorte),
                            "attivo": True,
                        })
                        salva_db_locale(db)
                        st.success("Articolo aggiunto.")
                        st.rerun()
                    else:
                        st.error("Inserisci il nome dell'articolo.")

            st.markdown("### Catalogo e scorte attuali")
            for prod in list(db["prodotti"]):
                col_a, col_b, col_c, col_d = st.columns([3, 1.5, 1.5, 1])
                col_a.write(f"**{prod['nome']}** ({prod['categoria']}) — € {float(prod['prezzo']):.2f}")
                nuove_scorte = col_b.number_input(
                    "Scorte",
                    min_value=0,
                    value=int(prod.get("scorte", 0)),
                    key=f"adm_sc_{prod['id']}",
                    label_visibility="collapsed",
                )
                if nuove_scorte != prod.get("scorte", 0):
                    prod["scorte"] = int(nuove_scorte)
                    salva_db_locale(db)
                attivo = col_c.checkbox("Attivo", value=bool(prod.get("attivo", True)), key=f"adm_act_{prod['id']}")
                if attivo != prod.get("attivo", True):
                    prod["attivo"] = attivo
                    salva_db_locale(db)
                if col_d.button("Elimina", key=f"adm_del_{prod['id']}"):
                    db["prodotti"] = [p for p in db["prodotti"] if p["id"] != prod["id"]]
                    salva_db_locale(db)
                    st.rerun()

        with tab_ord:
            for ord_item in db["ordini"]:
                c1, c2, c3 = st.columns([4, 2, 1])
                c1.write(
                    f"**{ord_item['cliente']}** — {ord_item['quantita']}× {ord_item['prodotto']} "
                    f"(€ {float(ord_item['totale']):.2f}) · *{ord_item['data']}*"
                )
                stato_corrente = normalizza_stato_ordine(ord_item.get("stato"))
                nuovo_stato = c2.selectbox(
                    "Stato",
                    STATI_ORDINE,
                    index=STATI_ORDINE.index(stato_corrente),
                    key=f"st_{ord_item['id']}",
                    label_visibility="collapsed",
                )
                if nuovo_stato != ord_item.get("stato"):
                    ord_item["stato"] = nuovo_stato
                    salva_db_locale(db)
                if c3.button("🗑️", key=f"del_ord_{ord_item['id']}"):
                    db["ordini"] = [o for o in db["ordini"] if o["id"] != ord_item["id"]]
                    salva_db_locale(db)
                    st.rerun()

        with tab_sync:
            gh = db.setdefault("github", {})
            gh["enabled_auto"] = st.checkbox(
                "Sincronizzazione automatica in background ogni 10 minuti",
                value=bool(gh.get("enabled_auto", True)),
            )
            g1, g2 = st.columns(2)
            gh["owner"] = g1.text_input("GitHub Owner", value=gh.get("owner", ""))
            gh["repo"] = g2.text_input("GitHub Repo", value=gh.get("repo", ""))
            g3, g4 = st.columns(2)
            gh["path"] = g3.text_input("Percorso file JSON", value=gh.get("path", DB_FILE))
            gh["branch"] = g4.text_input("Branch", value=gh.get("branch", "main"))
            gh["token"] = st.text_input(
                "GitHub Token (opzionale se già in st.secrets)",
                value=gh.get("token", ""),
                type="password",
            )

            col_btn, col_info = st.columns([1.4, 2.6])
            if col_btn.button("🔄 Sincronizza JSON su GitHub", use_container_width=True):
                salva_db_locale(db)
                ok, msg = push_json_github(db, modalita="manuale")
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)

            with _SYNC_LOCK:
                last_sync = _SYNC_STATE.get("last_sync")
                last_status = _SYNC_STATE.get("last_status")

            col_info.caption(f"Ultima sincronizzazione: **{last_sync or 'Mai effettuata'}**")
            if last_status:
                tipo, testo = last_status
                if tipo == "success":
                    st.success(testo)
                else:
                    st.error(testo)

            st.divider()
            st.download_button(
                f"📥 Scarica {DB_FILE}",
                data=json.dumps(normalizza_db(db), ensure_ascii=False, indent=2).encode("utf-8"),
                file_name=DB_FILE,
                mime="application/json",
            )
            uploaded = st.file_uploader("📤 Ripristina da file JSON", type=["json"])
            if uploaded is not None:
                try:
                    dati_imp = normalizza_db(json.loads(uploaded.read().decode("utf-8")))
                    st.session_state["db"] = dati_imp
                    salva_db_locale(dati_imp)
                    st.success("Database ripristinato da JSON.")
                    st.rerun()
                except Exception as e:
                    st.error(f"File JSON non valido: {e}")

            st.divider()
            nuovo_pin = st.text_input("Cambia PIN Admin", type="password")
            if st.button("Aggiorna PIN"):
                if len(nuovo_pin.strip()) >= 4:
                    db["admin_pin"] = nuovo_pin.strip()
                    salva_db_locale(db)
                    st.success("PIN aggiornato.")
                else:
                    st.error("Usa almeno 4 caratteri.")


if __name__ == "__main__":
    main()
