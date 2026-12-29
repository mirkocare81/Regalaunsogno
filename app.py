import base64
import io
import json
import os
import re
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
PHOTOS_DIR = "product_photos"
DEFAULT_PIN = "1234"
AUTO_SYNC_INTERVAL_SEC = 600  # 10 minuti
STATI_ORDINE = ["Da preparare", "Pronto", "Consegnato"]

DEFAULT_PRODOTTI = [
    {"id": "p1", "nome": "Frollini al burro", "categoria": "Biscotti", "prezzo": 6.0, "scorte": 30, "attivo": True, "foto_path": ""},
    {"id": "p2", "nome": "Cantucci alle mandorle", "categoria": "Biscotti", "prezzo": 7.0, "scorte": 25, "attivo": True, "foto_path": ""},
    {"id": "p3", "nome": "Giardiniera della casa", "categoria": "Giardiniere", "prezzo": 8.0, "scorte": 20, "attivo": True, "foto_path": ""},
    {"id": "p4", "nome": "Marmellata di arance", "categoria": "Marmellate", "prezzo": 6.5, "scorte": 24, "attivo": True, "foto_path": ""},
    {"id": "p5", "nome": "Confettura di fragole", "categoria": "Marmellate", "prezzo": 6.5, "scorte": 20, "attivo": True, "foto_path": ""},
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
    return s if s in STATI_ORDINE else "Da preparare"


def normalizza_db(raw: Any) -> Dict[str, Any]:
    base = stato_iniziale()
    if not isinstance(raw, dict):
        return base
    base["admin_pin"] = str(raw.get("admin_pin") or DEFAULT_PIN)

    if isinstance(raw.get("prodotti"), list):
        prods = []
        for p in raw["prodotti"]:
            if isinstance(p, dict):
                item = dict(p)
                item.setdefault("foto_path", "")
                item.setdefault("attivo", True)
                prods.append(item)
        base["prodotti"] = prods

    if isinstance(raw.get("ordini"), list):
        ordini_puliti = []
        for o in raw["ordini"]:
            if isinstance(o, dict):
                item = dict(o)
                item["stato"] = normalizza_stato_ordine(item.get("stato"))
                item.setdefault("telefono", "")
                item.setdefault("indirizzo", "")
                item.setdefault("note", "")
                item.setdefault("articoli", [])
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


def salva_foto_prodotto(prod_id: str, uploaded_file: Any) -> Optional[str]:
    if uploaded_file is None:
        return None
    os.makedirs(PHOTOS_DIR, exist_ok=True)
    ext = os.path.splitext(uploaded_file.name or "")[1].lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        ext = ".jpg"
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", prod_id)
    dest_path = os.path.join(PHOTOS_DIR, f"{safe_id}{ext}")
    uploaded_file.seek(0)
    with open(dest_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return dest_path


def get_github_cfg(db: Dict[str, Any]) -> Dict[str, Any]:
    gh = dict(db.get("github", {}))
    secrets_gh: Dict[str, Any] = {}
    try:
        if "github_sync" in st.secrets:
            secrets_gh = dict(st.secrets["github_sync"])
    except Exception:
        secrets_gh = {}

    token = (gh.get("token") or secrets_gh.get("token") or os.environ.get("GITHUB_TOKEN", "")).strip()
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
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=24, leftMargin=24, topMargin=30, bottomMargin=24)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"<b>{APP_TITLE}</b> — Lista Ordini ({titolo_filtro})", styles["Title"]),
        Paragraph(f"Generato il: {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles["Normal"]),
        Spacer(1, 10),
    ]

    totale_euro = sum(float(o.get("totale", 0.0)) for o in ordini)
    totale_pezzi = sum(int(o.get("quantita_totale", o.get("quantita", 0))) for o in ordini)
    story.append(
        Paragraph(
            f"<b>Riepilogo:</b> {len(ordini)} ordini · {totale_pezzi} articoli · <b>Totale: € {totale_euro:.2f}</b>",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 10))

    righe = [["Data", "Cliente", "Telefono", "Indirizzo", "Articoli", "Totale", "Stato"]]
    for o in ordini:
        articoli_txt = ", ".join(
            f"{a.get('quantita', 0)}× {a.get('nome', '')}" for a in o.get("articoli", [])
        ) or str(o.get("prodotto", ""))
        righe.append([
            str(o.get("data", ""))[:16],
            str(o.get("cliente", "")),
            str(o.get("telefono", "")),
            str(o.get("indirizzo", "")),
            articoli_txt,
            f"€ {float(o.get('totale', 0.0)):.2f}",
            normalizza_stato_ordine(o.get("stato")),
        ])

    tab = Table(righe, repeatRows=1, colWidths=[68, 72, 62, 92, 115, 52, 58])
    tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e5f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7f8")]),
        ("ALIGN", (5, 1), (5, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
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
    if "carrello" not in st.session_state:
        st.session_state["carrello"] = {}  # {prod_id: qty}

    db: Dict[str, Any] = st.session_state["db"]
    ordini_all = db.get("ordini", [])
    totale_raccolto = sum(float(o.get("totale", 0.0)) for o in ordini_all)
    pezzi_totali = sum(int(o.get("quantita_totale", o.get("quantita", 0))) for o in ordini_all)

    st.title(f"🎁 {APP_TITLE}")
    st.caption("Biscotti, giardiniera e marmellate fatte in casa per beneficenza")

    c1, c2, c3 = st.columns(3)
    c1.metric("💛 Valore raccolto per beneficenza", f"€ {totale_raccolto:.2f}")
    c2.metric("📦 Articoli ordinati", pezzi_totali)
    c3.metric("🧾 Ordini ricevuti", len(ordini_all))

    st.divider()

    pagina = st.sidebar.radio(
        "Navigazione",
        ["🏠 Home & Ordina", "🔐 Pannello Admin"],
    )

    if pagina == "🏠 Home & Ordina":
        # Dati personali inseriti una sola volta in testa all'ordine
        with st.container(border=True):
            st.subheader("📝 Dati per la consegna (una sola volta per l'ordine)")
            d1, d2 = st.columns(2)
            cliente = d1.text_input("Nome e cognome *", key="ordine_cliente")
            telefono = d2.text_input("Telefono *", key="ordine_telefono")
            indirizzo = st.text_input("Indirizzo di consegna *", key="ordine_indirizzo")
            note = st.text_area("Note (opzionale)", height=68, key="ordine_note")

            carrello: Dict[str, int] = st.session_state["carrello"]
            prodotti_by_id = {p["id"]: p for p in db["prodotti"]}
            righe_carrello = []
            totale_carrello = 0.0
            pezzi_carrello = 0

            for pid, qty in list(carrello.items()):
                prod = prodotti_by_id.get(pid)
                if not prod or qty <= 0:
                    continue
                sub = float(prod["prezzo"]) * int(qty)
                totale_carrello += sub
                pezzi_carrello += int(qty)
                righe_carrello.append({
                    "id": pid,
                    "nome": prod["nome"],
                    "categoria": prod["categoria"],
                    "prezzo": float(prod["prezzo"]),
                    "quantita": int(qty),
                    "subtotale": sub,
                })

            if righe_carrello:
                st.markdown("**Riepilogo articoli nel tuo ordine:**")
                for r in righe_carrello:
                    st.write(f"• {r['quantita']}× {r['nome']} ({r['categoria']}) — € {r['subtotale']:.2f}")
                st.markdown(f"**Totale ordine: € {totale_carrello:.2f}** ({pezzi_carrello} articoli)")
            else:
                st.info("Seleziona le quantità nei box prodotti qui sotto per comporre l'ordine.")

            col_inv, col_svuota = st.columns([2, 1])
            if col_inv.button("✅ Conferma ordine completo", type="primary", use_container_width=True):
                if not cliente.strip() or not telefono.strip() or not indirizzo.strip():
                    st.error("Compila Nome, Telefono e Indirizzo di consegna.")
                elif not righe_carrello:
                    st.error("Aggiungi almeno un articolo all'ordine.")
                else:
                    # Verifica scorte residue prima di confermare
                    scorte_ok = True
                    for r in righe_carrello:
                        prod = prodotti_by_id[r["id"]]
                        if r["quantita"] > int(prod.get("scorte", 0)):
                            st.error(f"Scorte insufficienti per {prod['nome']}.")
                            scorte_ok = False
                    if scorte_ok:
                        for r in righe_carrello:
                            prod = prodotti_by_id[r["id"]]
                            prod["scorte"] = int(prod["scorte"]) - r["quantita"]

                        nuovo_ordine = {
                            "id": f"ord_{int(time.time() * 1000)}",
                            "data": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "cliente": cliente.strip(),
                            "telefono": telefono.strip(),
                            "indirizzo": indirizzo.strip(),
                            "note": note.strip(),
                            "categorie": sorted({r["categoria"] for r in righe_carrello}),
                            "articoli": [
                                {
                                    "prodotto_id": r["id"],
                                    "nome": r["nome"],
                                    "categoria": r["categoria"],
                                    "prezzo": r["prezzo"],
                                    "quantita": r["quantita"],
                                }
                                for r in righe_carrello
                            ],
                            "quantita_totale": pezzi_carrello,
                            "totale": totale_carrello,
                            "stato": "Da preparare",
                        }
                        db["ordini"].insert(0, nuovo_ordine)
                        salva_db_locale(db)
                        st.session_state["carrello"] = {}
                        st.success(f"Grazie {cliente.strip()}! Ordine registrato per € {totale_carrello:.2f}.")
                        st.rerun()

            if col_svuota.button("🗑️ Svuota selezione", use_container_width=True):
                st.session_state["carrello"] = {}
                st.rerun()

        st.divider()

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
                    foto = prod.get("foto_path", "")
                    if foto and os.path.exists(foto):
                        st.image(foto, use_container_width=True)
                    else:
                        st.caption("📷 Foto non ancora caricata")

                    st.subheader(prod["nome"])
                    st.caption(f"Categoria: {prod['categoria']} · Disponibili: {prod['scorte']}")
                    st.markdown(f"**€ {float(prod['prezzo']):.2f}**")

                    max_q = int(prod.get("scorte", 0))
                    if max_q <= 0:
                        st.warning("Esaurito")
                        continue

                    qty_attuale = int(st.session_state["carrello"].get(prod["id"], 0))
                    qty_attuale = min(qty_attuale, max_q)
                    nuova_qty = st.number_input(
                        "Quantità nell'ordine",
                        min_value=0,
                        max_value=max_q,
                        value=qty_attuale,
                        key=f"cart_{prod['id']}",
                    )
                    if nuova_qty != qty_attuale:
                        if nuova_qty == 0:
                            st.session_state["carrello"].pop(prod["id"], None)
                        else:
                            st.session_state["carrello"][prod["id"]] = int(nuova_qty)
                        st.rerun()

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

        tab_prod, tab_ord, tab_sync = st.tabs([
            "🧺 Prodotti, Foto & Scorte",
            "📋 Lista Ordini & PDF",
            "☁️ JSON & GitHub Sync",
        ])

        with tab_prod:
            st.markdown("### Aggiungi nuovo prodotto")
            with st.form("form_add_prod", clear_on_submit=True):
                c_n, c_cat, c_pre, c_sc = st.columns(4)
                nome = c_n.text_input("Nome articolo")
                categoria = c_cat.selectbox("Categoria", ["Biscotti", "Giardiniere", "Marmellate", "Altro"])
                prezzo = c_pre.number_input("Prezzo (€)", min_value=0.5, step=0.5, value=5.0)
                scorte = c_sc.number_input("Scorte iniziali", min_value=0, step=1, value=15)
                foto_up = st.file_uploader("Foto prodotto (alta risoluzione)", type=["png", "jpg", "jpeg", "webp"])
                if st.form_submit_button("Aggiungi articolo"):
                    if nome.strip():
                        pid = f"p_{int(time.time() * 1000)}"
                        foto_path = salva_foto_prodotto(pid, foto_up) or ""
                        db["prodotti"].append({
                            "id": pid,
                            "nome": nome.strip(),
                            "categoria": categoria,
                            "prezzo": float(prezzo),
                            "scorte": int(scorte),
                            "attivo": True,
                            "foto_path": foto_path,
                        })
                        salva_db_locale(db)
                        st.success("Articolo aggiunto.")
                        st.rerun()
                    else:
                        st.error("Inserisci il nome dell'articolo.")

            st.markdown("### Catalogo, foto e scorte")
            p_cols = st.columns(3)
            for idx, prod in enumerate(list(db["prodotti"])):
                with p_cols[idx % 3]:
                    with st.container(border=True):
                        foto_curr = prod.get("foto_path", "")
                        if foto_curr and os.path.exists(foto_curr):
                            st.image(foto_curr, use_container_width=True)
                        st.write(f"**{prod['nome']}** ({prod['categoria']}) — € {float(prod['prezzo']):.2f}")

                        nuova_foto = st.file_uploader(
                            "Aggiorna foto (alta ris.)",
                            type=["png", "jpg", "jpeg", "webp"],
                            key=f"adm_foto_{prod['id']}",
                        )
                        if nuova_foto is not None:
                            salvato = salva_foto_prodotto(prod["id"], nuova_foto)
                            if salvato:
                                prod["foto_path"] = salvato
                                salva_db_locale(db)
                                st.success("Foto aggiornata.")
                                st.rerun()

                        nuove_scorte = st.number_input(
                            "Scorte",
                            min_value=0,
                            value=int(prod.get("scorte", 0)),
                            key=f"adm_sc_{prod['id']}",
                        )
                        if nuove_scorte != prod.get("scorte", 0):
                            prod["scorte"] = int(nuove_scorte)
                            salva_db_locale(db)

                        attivo = st.checkbox("Attivo", value=bool(prod.get("attivo", True)), key=f"adm_act_{prod['id']}")
                        if attivo != prod.get("attivo", True):
                            prod["attivo"] = attivo
                            salva_db_locale(db)

                        if st.button("Elimina", key=f"adm_del_{prod['id']}", use_container_width=True):
                            db["prodotti"] = [p for p in db["prodotti"] if p["id"] != prod["id"]]
                            salva_db_locale(db)
                            st.rerun()

        with tab_ord:
            st.markdown("### Ordini ricevuti")
            if not ordini_all:
                st.info("Non ci sono ancora ordini registrati.")
            else:
                categorie_ord = ["Tutte"] + sorted({
                    cat
                    for o in ordini_all
                    for cat in (o.get("categorie") or ([o.get("categoria")] if o.get("categoria") else []))
                    if cat
                })
                stati_ord = ["Tutti"] + STATI_ORDINE

                f1, f2, f3 = st.columns(3)
                f_cat = f1.selectbox("Categoria", categorie_ord, key="adm_f_cat")
                f_stato = f2.selectbox("Stato", stati_ord, key="adm_f_stato")
                f_cli = f3.text_input("Cerca cliente", key="adm_f_cli").strip().lower()

                filtrati_ord = [
                    o for o in ordini_all
                    if (
                        f_cat == "Tutte"
                        or f_cat in (o.get("categorie") or [])
                        or o.get("categoria") == f_cat
                    )
                    and (f_stato == "Tutti" or normalizza_stato_ordine(o.get("stato")) == f_stato)
                    and (not f_cli or f_cli in str(o.get("cliente", "")).lower())
                ]

                tabella_view = [
                    {
                        "Data": o.get("data", ""),
                        "Cliente": o.get("cliente", ""),
                        "Telefono": o.get("telefono", ""),
                        "Indirizzo": o.get("indirizzo", ""),
                        "Articoli": ", ".join(
                            f"{a.get('quantita', 0)}× {a.get('nome', '')}" for a in o.get("articoli", [])
                        ) or o.get("prodotto", ""),
                        "Totale (€)": float(o.get("totale", 0.0)),
                        "Stato": normalizza_stato_ordine(o.get("stato")),
                        "Note": o.get("note", ""),
                    }
                    for o in filtrati_ord
                ]
                st.dataframe(tabella_view, use_container_width=True, hide_index=True)

                d1, d2 = st.columns(2)
                d1.download_button(
                    "📄 Esporta PDF (filtrata)",
                    data=genera_pdf_ordini(filtrati_ord, "Filtrata"),
                    file_name=f"ordini_filtrati_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
                d2.download_button(
                    "📑 Esporta PDF (completa)",
                    data=genera_pdf_ordini(ordini_all, "Completa"),
                    file_name=f"ordini_completi_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )

                st.divider()
                st.markdown("### Gestione stati ed eliminazione ordini")
                for ord_item in filtrati_ord:
                    c1, c2, c3 = st.columns([4, 2, 1])
                    dettaglio_art = ", ".join(
                        f"{a.get('quantita', 0)}× {a.get('nome', '')}" for a in ord_item.get("articoli", [])
                    ) or ord_item.get("prodotto", "")
                    c1.write(
                        f"**{ord_item.get('cliente', '')}** ({ord_item.get('telefono', '')}) — {dettaglio_art} "
                        f"— **€ {float(ord_item.get('totale', 0.0)):.2f}** · *{ord_item.get('indirizzo', '')}*"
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
