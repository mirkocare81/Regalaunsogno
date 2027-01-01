import base64
import html
import io
import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime, time as dt_time
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

APP_TITLE = "Regaliamo un sogno!"
DB_FILE = "database_ordini.json"
PHOTOS_DIR = "product_photos"
LOGO_CANDIDATES = [
    "Logo.jpeg",
    "logo.jpeg",
    "Logo.jpg",
    "logo.jpg",
    "Logo.png",
    "logo.png",
    os.path.join(PHOTOS_DIR, "Logo.jpeg"),
    os.path.join(PHOTOS_DIR, "logo.jpeg"),
]
DEFAULT_PIN = "1234"
AUTO_SYNC_INTERVAL_SEC = 60  # 1 minuto
STATI_ORDINE = ["Da preparare", "Pronto", "Consegnato"]
NAV_OPTIONS = ["🏡 Home", "🧺 Ordina", "🔐 Pannello Admin"]
CATEGORIE_PRODOTTI = ["Biscotti", "Giardiniere", "Marmellate", "Altro"]
TIPI_CAMPO_INTESTAZIONE = ["text", "tel", "email", "textarea"]

DEFAULT_CAMPI_INTESTAZIONE: List[Dict[str, Any]] = [
    {
        "id": "cliente",
        "etichetta": "Nome e cognome",
        "tipo": "text",
        "obbligatorio": True,
        "attivo": True,
        "placeholder": "Es. Giulia Rossi",
        "fisso": True,
    },
    {
        "id": "telefono",
        "etichetta": "Telefono",
        "tipo": "tel",
        "obbligatorio": True,
        "attivo": True,
        "placeholder": "Es. 333 1234567",
        "fisso": False,
    },
    {
        "id": "indirizzo",
        "etichetta": "Indirizzo di consegna",
        "tipo": "text",
        "obbligatorio": True,
        "attivo": True,
        "placeholder": "Via, numero civico, città",
        "fisso": False,
    },
    {
        "id": "note",
        "etichetta": "Note",
        "tipo": "textarea",
        "obbligatorio": False,
        "attivo": True,
        "placeholder": "Preferenze di consegna, citofono, dedica...",
        "fisso": False,
    },
]

DEFAULT_PRODOTTI = [
    {
        "id": "p1",
        "nome": "Frollini al burro",
        "categoria": "Biscotti",
        "prezzo": 6.0,
        "peso_netto_g": 250,
        "ingredienti": "Farina di grano tenero tipo 0, burro, zucchero, uova, lievito. Allergeni: glutine, latte, uova.",
        "scorte": 30,
        "attivo": True,
        "su_richiesta": False,
        "senza_lattosio": False,
        "senza_glutine": False,
        "foto_path": "",
    },
    {
        "id": "p2",
        "nome": "Cantucci alle mandorle",
        "categoria": "Biscotti",
        "prezzo": 7.0,
        "peso_netto_g": 250,
        "ingredienti": "Farina di grano tenero, mandorle (22%), zucchero, uova. Allergeni: glutine, frutta a guscio (mandorle), uova.",
        "scorte": 25,
        "attivo": True,
        "su_richiesta": False,
        "senza_lattosio": True,
        "senza_glutine": False,
        "foto_path": "",
    },
    {
        "id": "p3",
        "nome": "Giardiniera della casa",
        "categoria": "Giardiniere",
        "prezzo": 8.0,
        "peso_netto_g": 310,
        "ingredienti": "Carote, sedano, peperoni, cavolfiore, aceto di vino, olio EVO, sale. Allergeni: sedano.",
        "scorte": 20,
        "attivo": True,
        "su_richiesta": False,
        "senza_lattosio": True,
        "senza_glutine": True,
        "foto_path": "",
    },
    {
        "id": "p4",
        "nome": "Marmellata di arance",
        "categoria": "Marmellate",
        "prezzo": 6.5,
        "peso_netto_g": 240,
        "ingredienti": "Arance biologiche, zucchero, succo di limone. Allergeni: nessuno dichiarato.",
        "scorte": 24,
        "attivo": True,
        "su_richiesta": False,
        "senza_lattosio": True,
        "senza_glutine": True,
        "foto_path": "",
    },
    {
        "id": "p5",
        "nome": "Confettura di fragole",
        "categoria": "Marmellate",
        "prezzo": 6.5,
        "peso_netto_g": 240,
        "ingredienti": "Fragole, zucchero, succo di limone. Allergeni: nessuno dichiarato.",
        "scorte": 20,
        "attivo": True,
        "su_richiesta": False,
        "senza_lattosio": True,
        "senza_glutine": True,
        "foto_path": "",
    },
]

DEFAULT_BENEFICENZA = {
    "occhiello": "Cucina di una volta · Progetto solidale",
    "titolo_landing": "Regala un sogno",
    "sottotitolo": "Piccole preparazioni di casa — biscotti, giardiniera e marmellate — trasformate in aiuto concreto.",
    "destinatario": "Associazione / Progetto solidale locale",
    "quota_devoluta_pct": 100,
    "contatti_modifiche": "Da configurare in Admin (es. telefono/WhatsApp o referente del banco)",
    "modalita_pagamento": "Da configurare in Admin (es. contanti alla consegna o bonifico indicato dal referente)",
    "descrizione_causa": (
        "Ogni vasetto e ogni scatola nascono dalla dispensa di famiglia con ingredienti semplici e tempo dedicato. "
        "Il ricavato sostiene direttamente le attività benefiche indicate qui sotto, con trasparenza e rendicontazione."
    ),
    "dati_impatto": [
        {"etichetta": "Quota devoluta", "valore": "100%", "dettaglio": "Sul ricavato degli ordini solidali"},
        {"etichetta": "Ambito di sostegno", "valore": "Famiglie & Scuola", "dettaglio": "Spese alimentari e materiali"},
        {"etichetta": "Trasparenza", "valore": "PDF & JSON", "dettaglio": "Registro ordini tracciato e sincronizzato"},
    ],
}


@st.cache_resource(show_spinner=False)
def risorse_condivise() -> Dict[str, Any]:
    """Oggetti unici per tutto il server: sopravvivono ai rerun di Streamlit."""
    return {
        "db_lock": threading.RLock(),
        "sync_lock": threading.Lock(),
        "sync_state": {"last_sync": None, "last_status": None, "last_push_ts": 0.0},
    }


_RISORSE = risorse_condivise()
_DB_LOCK = _RISORSE["db_lock"]
_SYNC_LOCK = _RISORSE["sync_lock"]
_SYNC_STATE: Dict[str, Any] = _RISORSE["sync_state"]


class DatabaseDanneggiato(Exception):
    pass


def risolvi_logo_path() -> Optional[str]:
    for cand in LOGO_CANDIDATES:
        if cand and os.path.exists(cand):
            return cand
    return None


def logo_to_data_uri(path: Optional[str]) -> Optional[str]:
    if not path or not os.path.exists(path):
        return None
    ext = os.path.splitext(path)[1].lower()
    mime = {
        ".png": "image/png",
        ".webp": "image/webp",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }.get(ext, "image/jpeg")
    try:
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except Exception:
        return None


def applica_stile_cucina_antica() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

        :root {
            --carta: #F6F1EA;
            --nocciola: #EFE6DA;
            --nocciola-scuro: #E3D4C0;
            --tortora: #6F5E53;
            --tortora-chiaro: #8E7A6B;
            --testo: #3B312B;
            --cannella: #9C5A3C;
            --bordo: #D4C3AE;
        }

        .stApp {
            background: linear-gradient(180deg, #F8F4EE 0%, #F2EAE0 100%);
            color: var(--testo);
            font-family: 'Plus Jakarta Sans', sans-serif;
        }

        [data-testid="stSidebar"] {
            background-color: #ECE2D5;
            border-right: 1px solid var(--bordo);
        }

        h1, h2, h3, .font-dispensa {
            font-family: 'Fraunces', Georgia, serif !important;
            color: var(--tortora) !important;
            letter-spacing: -0.01em;
        }

        .hero-dispensa {
            background: linear-gradient(135deg, #EFE6DA 0%, #E6D7C3 100%);
            border: 1px solid var(--bordo);
            border-left: 6px solid var(--cannella);
            border-radius: 16px;
            padding: 26px 30px;
            margin-bottom: 18px;
            box-shadow: 0 6px 20px rgba(86, 68, 55, 0.06);
        }

        .hero-flex {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 24px;
        }

        .hero-testo {
            flex: 1 1 auto;
            min-width: 0;
        }

        .logo-hero-wrap {
            flex: 0 0 auto;
            width: 132px;
            height: 132px;
            border-radius: 50%;
            overflow: hidden;
            border: 3px solid var(--bordo);
            background-color: #F6F1EA;
            box-shadow: 0 6px 16px rgba(86, 68, 55, 0.12);
            display: flex;
            align-items: center;
            justify-content: center;
        }

        .logo-hero-wrap img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            display: block;
        }

        .occhiello-dispensa {
            text-transform: uppercase;
            letter-spacing: 0.12em;
            font-size: 0.78rem;
            font-weight: 700;
            color: var(--cannella);
            margin-bottom: 8px;
        }

        .titolo-dispensa {
            font-family: 'Fraunces', Georgia, serif;
            font-size: 2.3rem;
            line-height: 1.15;
            color: var(--tortora);
            margin: 0 0 10px 0;
        }

        .sottotitolo-dispensa {
            font-size: 1.04rem;
            color: #54463D;
            margin: 0;
            max-width: 72ch;
        }

        .box-causa {
            background-color: #FAF6F0;
            border: 1px solid var(--bordo);
            border-radius: 14px;
            padding: 20px 22px;
            margin-top: 8px;
            margin-bottom: 16px;
        }

        .card-impatto {
            background-color: var(--nocciola);
            border: 1px solid var(--bordo);
            border-radius: 12px;
            padding: 16px 18px;
            height: 100%;
        }

        .card-impatto .valore {
            font-family: 'Fraunces', Georgia, serif;
            font-size: 1.5rem;
            font-weight: 700;
            color: var(--cannella);
            margin: 4px 0;
        }

        .card-impatto .etichetta {
            font-size: 0.8rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: var(--tortora-chiaro);
            font-weight: 600;
        }

        .card-impatto .dettaglio {
            font-size: 0.9rem;
            color: #5A4B42;
        }

        [data-testid="stMetric"] {
            background-color: #FAF6F0;
            border: 1px solid var(--bordo);
            border-radius: 12px;
            padding: 14px 16px;
            min-height: 108px;
            height: 100%;
        }

        [data-testid="stMetricLabel"] {
            color: var(--tortora-chiaro) !important;
            white-space: normal !important;
        }

        [data-testid="stMetricValue"] {
            color: var(--tortora) !important;
            font-family: 'Fraunces', Georgia, serif !important;
            font-size: clamp(1.35rem, 2.2vw, 1.85rem) !important;
        }

        [data-testid="stMetricDelta"],
        [data-testid="stMetricDelta"] > div {
            white-space: normal !important;
            overflow: visible !important;
            text-overflow: clip !important;
            line-height: 1.25 !important;
            word-break: break-word;
            font-size: 0.84rem !important;
        }

        .stButton > button[kind="primary"] {
            background-color: var(--cannella) !important;
            border-color: var(--cannella) !important;
            color: #FFF9F2 !important;
            border-radius: 10px;
            min-height: 44px;
        }

        .stButton > button {
            border-radius: 10px;
            border-color: var(--bordo);
            min-height: 42px;
        }

        @media (max-width: 768px) {
            .block-container {
                padding-left: 0.9rem !important;
                padding-right: 0.9rem !important;
                padding-top: 1.1rem !important;
            }
            .hero-dispensa {
                padding: 18px 18px;
                border-radius: 12px;
            }
            .hero-flex {
                flex-direction: column-reverse;
                align-items: center;
                text-align: center;
                gap: 14px;
            }
            .logo-hero-wrap {
                width: 108px;
                height: 108px;
            }
            .titolo-dispensa {
                font-size: 1.75rem;
            }
            .box-causa, .card-impatto {
                padding: 14px 16px;
                margin-bottom: 10px;
            }
            [data-testid="stMetric"] {
                padding: 11px 12px;
                min-height: auto;
                margin-bottom: 8px;
            }
            [data-testid="stHorizontalBlock"] {
                gap: 0.65rem !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def stato_iniziale() -> Dict[str, Any]:
    return {
        "admin_pin": DEFAULT_PIN,
        "prodotti": [dict(p) for p in DEFAULT_PRODOTTI],
        "ordini": [],
        "campi_intestazione": json.loads(json.dumps(DEFAULT_CAMPI_INTESTAZIONE)),
        "beneficenza": json.loads(json.dumps(DEFAULT_BENEFICENZA)),
        "blocco_ordini": {
            "attivo": False,
            "inizio": "",
            "fine": "",
            "messaggio": "Gli ordini sono temporaneamente sospesi per il periodo indicato.",
        },
        "github": {
            "enabled_auto": True,
            "token": "",
            "owner": "",
            "repo": "",
            "path": DB_FILE,
            "branch": "main",
        },
    }


def slugify_campo_id(etichetta: str, esistenti: List[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (etichetta or "").strip().lower()).strip("_")
    if not base:
        base = "campo"
    if base not in esistenti:
        return base
    i = 2
    while f"{base}_{i}" in esistenti:
        i += 1
    return f"{base}_{i}"


def normalizza_campi_intestazione(raw_campi: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_campi, list) or not raw_campi:
        return json.loads(json.dumps(DEFAULT_CAMPI_INTESTAZIONE))
    puliti: List[Dict[str, Any]] = []
    visti: set[str] = set()
    for c in raw_campi:
        if not isinstance(c, dict):
            continue
        cid = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(c.get("id") or "").strip().lower()).strip("_")
        if not cid or cid in visti:
            continue
        visti.add(cid)
        tipo = str(c.get("tipo") or "text").strip().lower()
        if tipo not in TIPI_CAMPO_INTESTAZIONE:
            tipo = "text"
        puliti.append({
            "id": cid,
            "etichetta": str(c.get("etichetta") or cid).strip(),
            "tipo": tipo,
            "obbligatorio": bool(c.get("obbligatorio", False)),
            "attivo": True if cid == "cliente" else bool(c.get("attivo", True)),
            "placeholder": str(c.get("placeholder") or "").strip(),
            "fisso": cid == "cliente" or bool(c.get("fisso", False)),
        })
    if not any(c["id"] == "cliente" for c in puliti):
        puliti.insert(0, json.loads(json.dumps(DEFAULT_CAMPI_INTESTAZIONE[0])))
    return puliti


def leggi_quota_pct(benef: Dict[str, Any]) -> float:
    valore = benef.get("quota_devoluta_pct")
    return 100.0 if valore is None or valore == "" else float(valore)


def normalizza_stato_ordine(stato: Any) -> str:
    s = str(stato or "").strip()
    return s if s in STATI_ORDINE else "Da preparare"


def formatta_tag_dietetici(senza_lattosio: bool, senza_glutine: bool) -> str:
    tags: List[str] = []
    if senza_lattosio:
        tags.append("senza lattosio")
    if senza_glutine:
        tags.append("senza glutine")
    return f" [{', '.join(tags)}]" if tags else ""


def estrai_voci_ordine(ordine: Dict[str, Any]) -> List[str]:
    articoli = ordine.get("articoli") or []
    if articoli:
        voci = []
        for a in articoli:
            qta = a.get("quantita", 0)
            nome = str(a.get("nome", ""))
            tag_sr = " (su richiesta)" if a.get("su_richiesta") else ""
            tag_diet = formatta_tag_dietetici(
                bool(a.get("senza_lattosio", False)),
                bool(a.get("senza_glutine", False)),
            )
            peso_g = int(a.get("peso_netto_g", 0) or 0)
            tag_peso = f" · {peso_g}g" if peso_g > 0 else ""
            voci.append(f"{qta}× {nome}{tag_peso}{tag_sr}{tag_diet}")
        return voci
    prodotto = str(ordine.get("prodotto", "") or "").strip()
    if prodotto:
        qta = ordine.get("quantita", 1)
        return [f"{qta}× {prodotto}"]
    return []


def formatta_extra_anagrafica(ordine: Dict[str, Any], campi_cfg: List[Dict[str, Any]]) -> str:
    dati = ordine.get("dati_anagrafici") or {}
    if not isinstance(dati, dict) or not dati:
        return ""
    etichette = {c["id"]: c["etichetta"] for c in campi_cfg}
    esclusi = {"cliente", "telefono", "indirizzo", "note"}
    parti: List[str] = []
    for k, v in dati.items():
        if k in esclusi:
            continue
        val_s = str(v or "").strip()
        if val_s:
            parti.append(f"{etichette.get(k, k)}: {val_s}")
    return " · ".join(parti)


def parse_dt_safe(val: str) -> Optional[datetime]:
    val = (val or "").strip()
    if not val:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(val, fmt)
        except ValueError:
            continue
    return None


def verifica_blocco_ordini(db: Dict[str, Any], ora: Optional[datetime] = None) -> Tuple[bool, str]:
    cfg = db.get("blocco_ordini") or {}
    if not bool(cfg.get("attivo", False)):
        return False, ""
    now = ora or datetime.now()
    dt_inizio = parse_dt_safe(str(cfg.get("inizio", "")))
    dt_fine = parse_dt_safe(str(cfg.get("fine", "")))
    msg = str(cfg.get("messaggio") or "Gli ordini sono temporaneamente sospesi.").strip()

    if dt_inizio and now < dt_inizio:
        return False, ""
    if dt_fine and now > dt_fine:
        return False, ""

    fmt = "%d/%m/%Y %H:%M"
    if dt_inizio and dt_fine:
        return True, f"{msg} (dal {dt_inizio.strftime(fmt)} al {dt_fine.strftime(fmt)})"
    if dt_inizio:
        return True, f"{msg} (attivo dal {dt_inizio.strftime(fmt)})"
    if dt_fine:
        return True, f"{msg} (attivo fino al {dt_fine.strftime(fmt)})"
    return True, msg


def normalizza_db(raw: Any) -> Dict[str, Any]:
    base = stato_iniziale()
    if not isinstance(raw, dict):
        return base
    base["admin_pin"] = str(raw.get("admin_pin") or DEFAULT_PIN)
    base["campi_intestazione"] = normalizza_campi_intestazione(raw.get("campi_intestazione"))

    if isinstance(raw.get("prodotti"), list):
        prods = []
        for p in raw["prodotti"]:
            if isinstance(p, dict):
                item = dict(p)
                item.setdefault("foto_path", "")
                item.setdefault("attivo", True)
                item.setdefault("su_richiesta", False)
                item.setdefault("senza_lattosio", False)
                item.setdefault("senza_glutine", False)
                item.setdefault("ingredienti", "")
                item["prezzo"] = float(item.get("prezzo", 0.0) or 0.0)
                item["peso_netto_g"] = int(item.get("peso_netto_g", 0) or 0)
                item["scorte"] = int(item.get("scorte", 0) or 0)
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
                item.setdefault("dati_anagrafici", {})
                ordini_puliti.append(item)
        base["ordini"] = ordini_puliti

    if isinstance(raw.get("beneficenza"), dict):
        base["beneficenza"].update(raw["beneficenza"])
        imp = raw["beneficenza"].get("dati_impatto")
        if isinstance(imp, list) and len(imp) == 3:
            base["beneficenza"]["dati_impatto"] = imp

    if isinstance(raw.get("blocco_ordini"), dict):
        base["blocco_ordini"].update(raw["blocco_ordini"])

    if isinstance(raw.get("github"), dict):
        gh_clean = dict(raw["github"])
        gh_clean.pop("token", None)
        base["github"].update(gh_clean)
    base["github"]["token"] = ""
    return base


def carica_db_locale() -> Dict[str, Any]:
    with _DB_LOCK:
        if not os.path.exists(DB_FILE):
            return stato_iniziale()
        try:
            with open(DB_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                raise ValueError("il contenuto non è un oggetto JSON")
            return normalizza_db(raw)
        except Exception as e:
            raise DatabaseDanneggiato(f"Impossibile leggere {DB_FILE}: {e}") from e


def salva_db_locale(db: Dict[str, Any]) -> None:
    """Scrittura atomica: file temporaneo e poi sostituzione."""
    with _DB_LOCK:
        cartella = os.path.dirname(os.path.abspath(DB_FILE))
        fd, tmp = tempfile.mkstemp(dir=cartella, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(normalizza_db(db), f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, DB_FILE)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def modifica_db(modifica: Callable[[Dict[str, Any]], None]) -> None:
    """Rilegge i dati aggiornati, applica la modifica e salva, una sessione alla volta."""
    with _DB_LOCK:
        db = carica_db_locale()
        modifica(db)
        salva_db_locale(db)
        st.session_state["db"] = db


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

    try:
        session_token = str(st.session_state.get("github_token_runtime", "") or "").strip()
    except Exception:
        session_token = ""

    token = (
        session_token
        or str(secrets_gh.get("token") or "").strip()
        or os.environ.get("GITHUB_TOKEN", "").strip()
    )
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

    t = threading.Thread(target=_loop, name="github-autosync-1m", daemon=True)
    t.start()
    return True


def calcola_rendicontazione_prodotti(db: Dict[str, Any]) -> List[Dict[str, Any]]:
    prodotti = db.get("prodotti") or []
    ordini = db.get("ordini") or []
    benef = db.get("beneficenza") or DEFAULT_BENEFICENZA
    quota_pct = leggi_quota_pct(benef)

    by_id: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, str] = {}

    for p in prodotti:
        pid = str(p.get("id", ""))
        nome = str(p.get("nome", ""))
        by_id[pid] = {
            "id": pid,
            "nome": nome,
            "categoria": str(p.get("categoria", "Altro")),
            "peso_netto_g": int(p.get("peso_netto_g", 0) or 0),
            "prezzo_unitario": float(p.get("prezzo", 0.0) or 0.0),
            "ingredienti": str(p.get("ingredienti", "") or ""),
            "pezzi_venduti": 0,
            "kg_venduti": 0.0,
            "ricavato": 0.0,
            "devoluto_stimato": 0.0,
        }
        if nome:
            by_name[nome.strip().lower()] = pid

    for o in ordini:
        articoli = o.get("articoli") or []
        for a in articoli:
            qta = int(a.get("quantita", 0) or 0)
            if qta <= 0:
                continue
            pid = str(a.get("prodotto_id", "") or "")
            nome = str(a.get("nome", "") or "")
            prezzo = float(a.get("prezzo", 0.0) or 0.0)
            peso_g = int(a.get("peso_netto_g", 0) or 0)

            target_key = pid if pid in by_id else by_name.get(nome.strip().lower(), "")
            if not target_key:
                target_key = pid or f"legacy_{nome.strip().lower()}"
                by_id[target_key] = {
                    "id": target_key,
                    "nome": nome or "Articolo",
                    "categoria": str(a.get("categoria", "Altro")),
                    "peso_netto_g": peso_g,
                    "prezzo_unitario": prezzo,
                    "ingredienti": "",
                    "pezzi_venduti": 0,
                    "kg_venduti": 0.0,
                    "ricavato": 0.0,
                    "devoluto_stimato": 0.0,
                }

            entry = by_id[target_key]
            if entry["peso_netto_g"] <= 0 and peso_g > 0:
                entry["peso_netto_g"] = peso_g
            peso_eff_g = entry["peso_netto_g"] if entry["peso_netto_g"] > 0 else peso_g

            ric_riga = prezzo * qta
            entry["pezzi_venduti"] += qta
            entry["kg_venduti"] += (qta * peso_eff_g) / 1000.0
            entry["ricavato"] += ric_riga

    righe = list(by_id.values())
    for r in righe:
        r["devoluto_stimato"] = r["ricavato"] * (quota_pct / 100.0)

    righe.sort(key=lambda x: (-x["ricavato"], x["nome"].lower()))
    return righe


def genera_pdf_rendicontazione(db: Dict[str, Any], righe: List[Dict[str, Any]]) -> bytes:
    benef = db.get("beneficenza") or DEFAULT_BENEFICENZA
    titolo = str(benef.get("titolo_landing") or APP_TITLE)
    destinatario = str(benef.get("destinatario") or "Associazione / Progetto solidale")
    quota_pct = leggi_quota_pct(benef)
    descrizione = str(benef.get("descrizione_causa") or "")

    tot_pezzi = sum(int(r["pezzi_venduti"]) for r in righe)
    tot_kg = sum(float(r["kg_venduti"]) for r in righe)
    tot_ricavato = sum(float(r["ricavato"]) for r in righe)
    tot_devoluto = sum(float(r["devoluto_stimato"]) for r in righe)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=28, leftMargin=28, topMargin=30, bottomMargin=28)
    styles = getSampleStyleSheet()

    cell = styles["BodyText"].clone("RendCell")
    cell.fontName = "Helvetica"
    cell.fontSize = 8
    cell.leading = 10

    header = cell.clone("RendHeader")
    header.fontName = "Helvetica-Bold"
    header.textColor = colors.white

    story = [
        Paragraph(f"<b>{html.escape(titolo)}</b> — Rendicontazione Solidale", styles["Title"]),
        Paragraph(
            f"Data emissione: {datetime.now().strftime('%d/%m/%Y %H:%M')} · "
            f"Destinatario: <b>{html.escape(destinatario)}</b> · Quota devoluta: <b>{quota_pct:.0f}%</b>",
            styles["Normal"],
        ),
        Spacer(1, 8),
    ]

    if descrizione:
        story.append(Paragraph(html.escape(descrizione), styles["Normal"]))
        story.append(Spacer(1, 10))

    summary_data = [
        [
            Paragraph("Articoli venduti", header),
            Paragraph("Peso totale venduto", header),
            Paragraph("Ricavato lordo", header),
            Paragraph(f"Stimato devoluto ({quota_pct:.0f}%)", header),
        ],
        [
            Paragraph(f"<b>{tot_pezzi}</b> pz", cell),
            Paragraph(f"<b>{tot_kg:.3f} kg</b>", cell),
            Paragraph(f"<b>€ {tot_ricavato:.2f}</b>", cell),
            Paragraph(f"<b>€ {tot_devoluto:.2f}</b>", cell),
        ],
    ]
    sum_tab = Table(summary_data, colWidths=[115, 125, 130, 168])
    sum_tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#9C5A3C")),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#FAF6F0")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#C7B5A1")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(sum_tab)
    story.append(Spacer(1, 14))

    story.append(Paragraph("<b>Dettaglio per articolo</b>", styles["Heading3"]))
    story.append(Spacer(1, 4))

    rows = [[
        Paragraph("Articolo", header),
        Paragraph("Peso netto", header),
        Paragraph("Pezzi", header),
        Paragraph("Kg venduti", header),
        Paragraph("Ricavato", header),
        Paragraph("Devoluto", header),
    ]]
    for r in righe:
        rows.append([
            Paragraph(html.escape(r["nome"]), cell),
            Paragraph(f"{int(r['peso_netto_g'])} g", cell),
            Paragraph(str(int(r["pezzi_venduti"])), cell),
            Paragraph(f"{float(r['kg_venduti']):.3f} kg", cell),
            Paragraph(f"€ {float(r['ricavato']):.2f}", cell),
            Paragraph(f"€ {float(r['devoluto_stimato']):.2f}", cell),
        ])

    tab = Table(rows, repeatRows=1, colWidths=[198, 68, 52, 74, 72, 74])
    tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#6F5E53")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F6F1EA")]),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tab)

    ing_rows = [r for r in righe if str(r.get("ingredienti", "")).strip()]
    if ing_rows:
        story.append(Spacer(1, 14))
        story.append(Paragraph("<b>Ingredienti e indicazioni allergeni</b>", styles["Heading3"]))
        story.append(Spacer(1, 4))
        for r in ing_rows:
            story.append(
                Paragraph(
                    f"<b>{html.escape(r['nome'])}</b> ({int(r['peso_netto_g'])} g): {html.escape(r['ingredienti'])}",
                    cell,
                )
            )
            story.append(Spacer(1, 3))

    doc.build(story)
    return buf.getvalue()


def genera_pdf_ordini(
    ordini: List[Dict[str, Any]],
    titolo_filtro: str,
    campi_cfg: Optional[List[Dict[str, Any]]] = None,
) -> bytes:
    campi_cfg = campi_cfg or DEFAULT_CAMPI_INTESTAZIONE
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=24, leftMargin=24, topMargin=30, bottomMargin=24)
    styles = getSampleStyleSheet()
    cell_style = styles["BodyText"].clone("CellBullet")
    cell_style.fontName = "Helvetica"
    cell_style.fontSize = 7.5
    cell_style.leading = 9.5

    header_style = cell_style.clone("CellHeader")
    header_style.fontName = "Helvetica-Bold"
    header_style.textColor = colors.white

    story = [
        Paragraph(f"<b>{html.escape(APP_TITLE)}</b> — Lista Ordini ({html.escape(titolo_filtro)})", styles["Title"]),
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

    righe = [[
        Paragraph("Data", header_style),
        Paragraph("Cliente", header_style),
        Paragraph("Telefono", header_style),
        Paragraph("Indirizzo & Dati", header_style),
        Paragraph("Articoli", header_style),
        Paragraph("Totale", header_style),
        Paragraph("Stato", header_style),
    ]]

    for o in ordini:
        voci = estrai_voci_ordine(o)
        articoli_html = "<br/>".join(f"• {html.escape(v)}" for v in voci) if voci else "-"
        extra = formatta_extra_anagrafica(o, campi_cfg)
        ind_txt = str(o.get("indirizzo", ""))
        ind_html = html.escape(ind_txt) + (f"<br/><i>{html.escape(extra)}</i>" if extra else "")
        righe.append([
            Paragraph(html.escape(str(o.get("data", ""))[:16]), cell_style),
            Paragraph(html.escape(str(o.get("cliente", ""))), cell_style),
            Paragraph(html.escape(str(o.get("telefono", ""))), cell_style),
            Paragraph(ind_html, cell_style),
            Paragraph(articoli_html, cell_style),
            Paragraph(f"€ {float(o.get('totale', 0.0)):.2f}", cell_style),
            Paragraph(html.escape(normalizza_stato_ordine(o.get("stato"))), cell_style),
        ])

    tab = Table(righe, repeatRows=1, colWidths=[64, 68, 58, 86, 145, 50, 56])
    tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#6F5E53")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F6F1EA")]),
        ("ALIGN", (5, 1), (5, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tab)
    doc.build(story)
    return buf.getvalue()


def genera_pdf_conferma_ordine(db: Dict[str, Any], ordine: Dict[str, Any]) -> bytes:
    """Genera il PDF di riepilogo/conferma d'ordine da conservare per il cliente."""
    benef = db.get("beneficenza") or DEFAULT_BENEFICENZA
    titolo = str(benef.get("titolo_landing") or APP_TITLE)
    destinatario = str(benef.get("destinatario") or "Associazione / Progetto solidale locale")
    quota_pct = leggi_quota_pct(benef)
    contatti_mod = str(benef.get("contatti_modifiche") or DEFAULT_BENEFICENZA["contatti_modifiche"])
    pagamento_txt = str(benef.get("modalita_pagamento") or DEFAULT_BENEFICENZA["modalita_pagamento"])
    campi_cfg = normalizza_campi_intestazione(db.get("campi_intestazione"))

    prodotti_by_id = {str(p.get("id", "")): p for p in (db.get("prodotti") or [])}
    prodotti_by_name = {
        str(p.get("nome", "")).strip().lower(): p
        for p in (db.get("prodotti") or [])
        if str(p.get("nome", "")).strip()
    }

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=28, leftMargin=28, topMargin=28, bottomMargin=28)
    styles = getSampleStyleSheet()

    cell = styles["BodyText"].clone("ConfCell")
    cell.fontName = "Helvetica"
    cell.fontSize = 8.5
    cell.leading = 11

    small = styles["BodyText"].clone("ConfSmall")
    small.fontName = "Helvetica"
    small.fontSize = 7.8
    small.leading = 10

    header = cell.clone("ConfHeader")
    header.fontName = "Helvetica-Bold"
    header.textColor = colors.white

    logo_path = risolvi_logo_path()
    logo_rl: Any = ""
    if logo_path:
        try:
            logo_rl = RLImage(logo_path, width=54, height=54)
        except Exception:
            logo_rl = ""

    testata_dx = Paragraph(
        f"<font size='15' color='#6F5E53'><b>{html.escape(titolo)}</b></font><br/>"
        f"<font size='9.5' color='#9C5A3C'>Conferma e riepilogo d'ordine da conservare</font><br/>"
        f"<font size='8' color='#5A4B42'>Ordine n. <b>{html.escape(str(ordine.get('id', '')))}</b> · "
        f"Data: <b>{html.escape(str(ordine.get('data', '')))}</b></font>",
        styles["Normal"],
    )
    if logo_rl:
        top_tab = Table([[logo_rl, testata_dx]], colWidths=[68, 470])
        top_tab.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]))
        story: List[Any] = [top_tab]
    else:
        story = [testata_dx]

    story.append(Spacer(1, 10))

    # Avviso non fiscale / non attestazione donazione
    avviso = Table(
        [[Paragraph(
            "<b>Nota importante:</b> Questo documento è un <b>riepilogo/conferma d'ordine</b> a scopo informativo "
            "e non costituisce ricevuta fiscale, scontrino né attestazione di donazione deducibile/detraibile.",
            small,
        )]],
        colWidths=[538],
    )
    avviso.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FAF6F0")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#9C5A3C")),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(avviso)
    story.append(Spacer(1, 12))

    # Dati cliente e consegna
    dati_ana = ordine.get("dati_anagrafici") if isinstance(ordine.get("dati_anagrafici"), dict) else {}
    righe_ana: List[List[Any]] = []
    etichette_cfg = {c["id"]: c["etichetta"] for c in campi_cfg}
    chiavi_viste: set[str] = set()

    for campo in campi_cfg:
        if not campo.get("attivo", True):
            continue
        cid = campo["id"]
        val = str(dati_ana.get(cid) if cid in dati_ana else ordine.get(cid, "") or "").strip()
        if val:
            righe_ana.append([Paragraph(f"<b>{html.escape(campo['etichetta'])}</b>", cell), Paragraph(html.escape(val), cell)])
            chiavi_viste.add(cid)

    for k, v in dati_ana.items():
        if k in chiavi_viste:
            continue
        val = str(v or "").strip()
        if val:
            righe_ana.append([Paragraph(f"<b>{html.escape(etichette_cfg.get(k, k))}</b>", cell), Paragraph(html.escape(val), cell)])

    if not righe_ana:
        righe_ana.append([Paragraph("<b>Cliente</b>", cell), Paragraph(html.escape(str(ordine.get("cliente", ""))), cell)])
        if ordine.get("indirizzo"):
            righe_ana.append([Paragraph("<b>Indirizzo</b>", cell), Paragraph(html.escape(str(ordine.get("indirizzo", ""))), cell)])

    story.append(Paragraph("<b>Dati del cliente e consegna</b>", styles["Heading4"]))
    ana_tab = Table(righe_ana, colWidths=[150, 388])
    ana_tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFE6DA")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D4C3AE")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(ana_tab)
    story.append(Spacer(1, 12))

    # Articoli, opzioni, prezzi e totale
    story.append(Paragraph("<b>Articoli ordinati</b>", styles["Heading4"]))
    rows_art: List[List[Any]] = [[
        Paragraph("Articolo", header),
        Paragraph("Opzioni scelte", header),
        Paragraph("Qtà", header),
        Paragraph("Prezzo", header),
        Paragraph("Subtotale", header),
    ]]

    articoli = ordine.get("articoli") or []
    ingredienti_raccolti: List[Tuple[str, str]] = []
    visti_ing: set[str] = set()

    for a in articoli:
        pid = str(a.get("prodotto_id", "") or "")
        nome = str(a.get("nome", "") or "Articolo")
        qta = int(a.get("quantita", 0) or 0)
        prezzo = float(a.get("prezzo", 0.0) or 0.0)
        sub = prezzo * qta
        peso_g = int(a.get("peso_netto_g", 0) or 0)
        peso_txt = f" ({peso_g} g)" if peso_g > 0 else ""

        opzioni: List[str] = []
        if a.get("su_richiesta"):
            opzioni.append("su richiesta")
        if a.get("senza_lattosio"):
            opzioni.append("senza lattosio")
        if a.get("senza_glutine"):
            opzioni.append("senza glutine")
        opz_txt = ", ".join(opzioni) if opzioni else "standard"

        rows_art.append([
            Paragraph(html.escape(nome + peso_txt), cell),
            Paragraph(html.escape(opz_txt), small),
            Paragraph(str(qta), cell),
            Paragraph(f"€ {prezzo:.2f}", cell),
            Paragraph(f"€ {sub:.2f}", cell),
        ])

        prod_ref = prodotti_by_id.get(pid) or prodotti_by_name.get(nome.strip().lower())
        ing_txt = str((prod_ref or {}).get("ingredienti") or a.get("ingredienti") or "").strip()
        chiave_ing = nome.strip().lower()
        if ing_txt and chiave_ing not in visti_ing:
            visti_ing.add(chiave_ing)
            ingredienti_raccolti.append((nome, ing_txt))

    totale = float(ordine.get("totale", 0.0) or 0.0)
    pezzi = int(ordine.get("quantita_totale", ordine.get("quantita", 0)) or 0)
    rows_art.append([
        Paragraph("<b>TOTALE ORDINE</b>", cell),
        Paragraph("", cell),
        Paragraph(f"<b>{pezzi}</b>", cell),
        Paragraph("", cell),
        Paragraph(f"<b>€ {totale:.2f}</b>", cell),
    ])

    art_tab = Table(rows_art, repeatRows=1, colWidths=[198, 125, 48, 77, 90])
    art_tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#6F5E53")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EFE6DA")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C7B5A1")),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(art_tab)
    story.append(Spacer(1, 12))

    # Ingredienti e allergeni
    if ingredienti_raccolti:
        story.append(Paragraph("<b>Ingredienti e allergeni</b>", styles["Heading4"]))
        for nome_p, ing_p in ingredienti_raccolti:
            story.append(Paragraph(f"• <b>{html.escape(nome_p)}:</b> {html.escape(ing_p)}", small))
        story.append(Spacer(1, 10))

    # Beneficenza, contatti e pagamento
    stimato_dev = totale * (quota_pct / 100.0)
    info_box = Table(
        [
            [Paragraph("<b>Destinatario beneficenza</b>", cell), Paragraph(html.escape(destinatario), cell)],
            [Paragraph("<b>Quota devoluta stimata</b>", cell), Paragraph(f"{quota_pct:.0f}% (€ {stimato_dev:.2f})", cell)],
            [Paragraph("<b>Contatti per modifiche</b>", cell), Paragraph(html.escape(contatti_mod), cell)],
            [Paragraph("<b>Modalità di pagamento</b>", cell), Paragraph(html.escape(pagamento_txt), cell)],
        ],
        colWidths=[165, 373],
    )
    info_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#FAF6F0")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D4C3AE")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(info_box)

    doc.build(story)
    return buf.getvalue()


@st.dialog("✅ Ordine confermato!")
def popup_ordine_confermato(info: Dict[str, Any], db: Dict[str, Any]) -> None:
    ordine_id = str(info.get("ordine_id") or "ordine")
    st.markdown(
        f"Grazie **{html.escape(str(info.get('cliente', '')))}**, il tuo ordine "
        f"**{html.escape(ordine_id)}** è stato registrato."
    )
    voci = info.get("voci") or []
    if voci:
        st.markdown("**Articoli ordinati:**")
        st.markdown("\n".join(f"- {v}" for v in voci))
    st.markdown(
        f"**Totale:** € {float(info.get('totale', 0.0)):.2f} · **Articoli:** {int(info.get('pezzi', 0))}"
    )
    st.caption(
        "Riepilogo d'ordine da conservare: non è una ricevuta fiscale né un'attestazione di donazione."
    )
    pdf_bytes = info.get("pdf_bytes")
    if not pdf_bytes and isinstance(info.get("ordine"), dict):
        pdf_bytes = genera_pdf_conferma_ordine(db, info["ordine"])
    if pdf_bytes:
        st.download_button(
            "📄 Scarica conferma d'ordine (PDF)",
            data=pdf_bytes,
            file_name=f"conferma_{ordine_id}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
            key=f"dl_popup_conf_{ordine_id}",
        )
    if st.button("Chiudi", use_container_width=True):
        st.rerun()


def reset_carrello_e_spunte(reset_seq: int) -> None:
    st.session_state["carrello"] = {}
    st.session_state["spunte_ordine"] = {}
    st.session_state["cart_reset_seq"] = reset_seq + 1
    st.session_state["ordine_reset_seq"] = int(st.session_state.get("ordine_reset_seq", 0)) + 1


def main() -> None:
    st.set_page_config(page_title=APP_TITLE, page_icon="🫙", layout="wide")
    applica_stile_cucina_antica()
    avvia_worker_sync_automatico()

    try:
        st.session_state["db"] = carica_db_locale()
    except DatabaseDanneggiato as e:
        st.error(f"{e}. Nessun dato è stato sovrascritto: ripristina il file da un backup.")
        st.stop()
    if "admin_auth" not in st.session_state:
        st.session_state["admin_auth"] = False
    if "carrello" not in st.session_state:
        st.session_state["carrello"] = {}
    if "spunte_ordine" not in st.session_state:
        st.session_state["spunte_ordine"] = {}
    if "cart_reset_seq" not in st.session_state:
        st.session_state["cart_reset_seq"] = 0
    if "ordine_reset_seq" not in st.session_state:
        st.session_state["ordine_reset_seq"] = 0
    if "popup_ordine" not in st.session_state:
        st.session_state["popup_ordine"] = None
    if "ultima_conferma_ordine" not in st.session_state:
        st.session_state["ultima_conferma_ordine"] = None
    if "pagina_nav" not in st.session_state:
        st.session_state["pagina_nav"] = "🏡 Home"
    if "github_token_runtime" not in st.session_state:
        st.session_state["github_token_runtime"] = ""

    pending_nav = st.session_state.pop("pending_nav", None)
    if pending_nav in NAV_OPTIONS:
        st.session_state["pagina_nav"] = pending_nav

    pagina = st.sidebar.radio(
        "Dispensa & Menu",
        NAV_OPTIONS,
        key="pagina_nav",
    )

    db: Dict[str, Any] = st.session_state["db"]

    info_popup = st.session_state.pop("popup_ordine", None)
    if info_popup:
        popup_ordine_confermato(info_popup, db)
    campi_intestazione: List[Dict[str, Any]] = normalizza_campi_intestazione(db.get("campi_intestazione"))
    ordini_all = db.get("ordini", [])
    totale_raccolto = sum(float(o.get("totale", 0.0)) for o in ordini_all)
    pezzi_totali = sum(int(o.get("quantita_totale", o.get("quantita", 0))) for o in ordini_all)
    benef = db.get("beneficenza") or DEFAULT_BENEFICENZA
    quota_pct = leggi_quota_pct(benef)
    stimato_beneficenza = totale_raccolto * (quota_pct / 100.0)

    c1, c2, c3 = st.columns(3)
    c1.metric(
        "🫙 Valore raccolto",
        f"€ {totale_raccolto:.2f}",
        f"Devoluto ({quota_pct:.0f}%): € {stimato_beneficenza:.2f}",
    )
    c2.metric("🌾 Articoli ordinati", pezzi_totali)
    c3.metric("📜 Ordini ricevuti", len(ordini_all))

    if pagina == "🏡 Home":
        logo_uri = logo_to_data_uri(risolvi_logo_path())
        logo_html = (
            f'<div class="logo-hero-wrap"><img src="{logo_uri}" alt="Logo Regala un sogno - La cucina di Rita" /></div>'
            if logo_uri
            else ""
        )

        st.markdown(
            f"""
            <div class="hero-dispensa">
                <div class="hero-flex">
                    <div class="hero-testo">
                        <div class="occhiello-dispensa">{html.escape(str(benef.get("occhiello", DEFAULT_BENEFICENZA["occhiello"])))}</div>
                        <h1 class="titolo-dispensa">{html.escape(str(benef.get("titolo_landing", DEFAULT_BENEFICENZA["titolo_landing"])))}</h1>
                        <p class="sottotitolo-dispensa">{html.escape(str(benef.get("sottotitolo", DEFAULT_BENEFICENZA["sottotitolo"])))}</p>
                    </div>
                    {logo_html}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if not logo_uri:
            st.caption("💡 Suggerimento: inserisci `Logo.jpeg` nella cartella principale del progetto per mostrare il logo accanto al titolo.")

        ordini_bloccati, msg_blocco = verifica_blocco_ordini(db)
        if ordini_bloccati:
            st.warning(f"⛔ {msg_blocco}")

        if st.button("🧺 Vai al banco degli ordini", type="primary"):
            st.session_state["pending_nav"] = "🧺 Ordina"
            st.rerun()

        st.markdown(
            f"""
            <div class="box-causa">
                <h3 style="margin-top:0;">A chi va il sostegno</h3>
                <p><strong>Destinatario:</strong> {html.escape(str(benef.get("destinatario", "")))}</p>
                <p style="margin-bottom:0;">{html.escape(str(benef.get("descrizione_causa", "")))}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        dati_impatto = benef.get("dati_impatto") or DEFAULT_BENEFICENZA["dati_impatto"]
        ic = st.columns(3)
        for idx, item in enumerate(dati_impatto[:3]):
            with ic[idx]:
                st.markdown(
                    f"""
                    <div class="card-impatto">
                        <div class="etichetta">{html.escape(str(item.get("etichetta", "")))}</div>
                        <div class="valore">{html.escape(str(item.get("valore", "")))}</div>
                        <div class="dettaglio">{html.escape(str(item.get("dettaglio", "")))}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    elif pagina == "🧺 Ordina":
        st.title(f"🧺 {benef.get('titolo_landing', APP_TITLE)} — Ordini")
        st.caption("Biscotti, giardiniera e marmellate come nella dispensa di una volta")

        ultima_conf = st.session_state.get("ultima_conferma_ordine")
        if isinstance(ultima_conf, dict) and isinstance(ultima_conf.get("ordine"), dict):
            ord_conf = ultima_conf["ordine"]
            pdf_conf = ultima_conf.get("pdf_bytes") or genera_pdf_conferma_ordine(db, ord_conf)
            with st.container(border=True):
                c_txt, c_dl = st.columns([3, 1.4])
                c_txt.markdown(
                    f"**📄 Conferma d'ordine disponibile per questa sessione** — "
                    f"n. `{html.escape(str(ord_conf.get('id', '')))}` · "
                    f"{html.escape(str(ord_conf.get('cliente', '')))} · "
                    f"**€ {float(ord_conf.get('totale', 0.0)):.2f}**\n\n"
                    "*Riepilogo d'ordine: non è una ricevuta fiscale né un'attestazione di donazione.*"
                )
                c_dl.download_button(
                    "📥 Scarica PDF conferma",
                    data=pdf_conf,
                    file_name=f"conferma_{ord_conf.get('id', 'ordine')}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                    key=f"dl_session_conf_{ord_conf.get('id', 'ordine')}",
                )

        ordini_bloccati, msg_blocco = verifica_blocco_ordini(db)
        if ordini_bloccati:
            st.warning(f"⛔ {msg_blocco}")

        ord_seq = int(st.session_state["ordine_reset_seq"])
        campi_attivi = [c for c in campi_intestazione if bool(c.get("attivo", True))]
        valori_anagrafica: Dict[str, str] = {}

        with st.container(border=True):
            st.subheader("📝 Dati per la consegna (una sola volta per l'ordine)")
            inline_campi = [c for c in campi_attivi if c["tipo"] != "textarea"]
            area_campi = [c for c in campi_attivi if c["tipo"] == "textarea"]

            for i in range(0, len(inline_campi), 2):
                row_cols = st.columns(2)
                for j, campo in enumerate(inline_campi[i:i + 2]):
                    req_star = " *" if campo.get("obbligatorio") else ""
                    label = f"{campo['etichetta']}{req_star}"
                    key = f"ord_campo_{ord_seq}_{campo['id']}"
                    valori_anagrafica[campo["id"]] = row_cols[j].text_input(
                        label,
                        placeholder=campo.get("placeholder", ""),
                        key=key,
                        disabled=ordini_bloccati,
                    )

            for campo in area_campi:
                req_star = " *" if campo.get("obbligatorio") else ""
                label = f"{campo['etichetta']}{req_star}"
                key = f"ord_campo_{ord_seq}_{campo['id']}"
                valori_anagrafica[campo["id"]] = st.text_area(
                    label,
                    height=68,
                    placeholder=campo.get("placeholder", ""),
                    key=key,
                    disabled=ordini_bloccati,
                )

        st.divider()

        prodotti_attivi = [p for p in db["prodotti"] if p.get("attivo", True)]
        categorie = ["Tutte"] + sorted({p.get("categoria", "Altro") for p in prodotti_attivi})
        cat_scelta = st.selectbox("Filtra per categoria", categorie)

        filtrati = (
            prodotti_attivi
            if cat_scelta == "Tutte"
            else [p for p in prodotti_attivi if p.get("categoria") == cat_scelta]
        )

        reset_seq = int(st.session_state["cart_reset_seq"])
        spunte_ordine: Dict[str, Dict[str, bool]] = st.session_state["spunte_ordine"]

        if not filtrati:
            st.info("Nessun articolo disponibile in questa categoria al momento.")
        else:
            cols = st.columns(3)
            for idx, prod in enumerate(filtrati):
                with cols[idx % 3]:
                    with st.container(border=True):
                        foto = prod.get("foto_path", "")
                        if foto and os.path.exists(foto):
                            st.image(foto, use_container_width=True)
                        else:
                            st.caption("📷 Foto non ancora caricata")

                        su_richiesta = bool(prod.get("su_richiesta", False))
                        disp_txt = "Su richiesta" if su_richiesta else f"Disponibili: {prod['scorte']}"
                        peso_g = int(prod.get("peso_netto_g", 0) or 0)
                        peso_txt = f" · {peso_g} g" if peso_g > 0 else ""

                        st.subheader(prod["nome"])
                        st.caption(f"Categoria: {prod['categoria']}{peso_txt} · {disp_txt}")
                        st.markdown(f"**€ {float(prod['prezzo']):.2f}**")

                        ingredienti_txt = str(prod.get("ingredienti", "") or "").strip()
                        if ingredienti_txt:
                            with st.expander("Ingredienti & allergeni"):
                                st.write(ingredienti_txt)

                        max_q = 999 if su_richiesta else int(prod.get("scorte", 0))
                        if not su_richiesta and max_q <= 0:
                            st.warning("Esaurito")
                            st.session_state["carrello"].pop(prod["id"], None)
                            continue

                        qty_attuale = int(st.session_state["carrello"].get(prod["id"], 0))
                        qty_attuale = min(qty_attuale, max_q)
                        if int(st.session_state["carrello"].get(prod["id"], 0)) > max_q:
                            st.warning(f"La disponibilità è scesa a {max_q}: aggiorna la quantità.")
                        nuova_qty = st.number_input(
                            "Quantità nell'ordine",
                            min_value=0,
                            max_value=max_q,
                            value=qty_attuale,
                            key=f"cart_{reset_seq}_{prod['id']}",
                            disabled=ordini_bloccati,
                        )
                        if nuova_qty != qty_attuale:
                            if nuova_qty == 0:
                                st.session_state["carrello"].pop(prod["id"], None)
                            else:
                                st.session_state["carrello"][prod["id"]] = int(nuova_qty)
                            st.rerun()

                        mostra_sl = bool(prod.get("senza_lattosio", False))
                        mostra_sg = bool(prod.get("senza_glutine", False))

                        spunta_curr = spunte_ordine.get(prod["id"], {})
                        sl_val = False
                        sg_val = False

                        if mostra_sl or mostra_sg:
                            cols_diet = st.columns(2 if (mostra_sl and mostra_sg) else 1)
                            col_idx = 0
                            if mostra_sl:
                                sl_val = cols_diet[col_idx].checkbox(
                                    "Senza lattosio",
                                    value=bool(spunta_curr.get("senza_lattosio", False)),
                                    key=f"sl_{reset_seq}_{prod['id']}",
                                    disabled=ordini_bloccati,
                                )
                                col_idx += 1
                            if mostra_sg:
                                sg_val = cols_diet[col_idx].checkbox(
                                    "Senza glutine",
                                    value=bool(spunta_curr.get("senza_glutine", False)),
                                    key=f"sg_{reset_seq}_{prod['id']}",
                                    disabled=ordini_bloccati,
                                )

                        spunte_ordine[prod["id"]] = {
                            "senza_lattosio": bool(sl_val) if mostra_sl else False,
                            "senza_glutine": bool(sg_val) if mostra_sg else False,
                        }

        st.divider()
        with st.container(border=True):
            st.subheader("🧾 Riepilogo e conferma ordine")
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
                spunta_p = spunte_ordine.get(pid, {})
                sl_p = bool(spunta_p.get("senza_lattosio", False)) if bool(prod.get("senza_lattosio", False)) else False
                sg_p = bool(spunta_p.get("senza_glutine", False)) if bool(prod.get("senza_glutine", False)) else False
                righe_carrello.append({
                    "id": pid,
                    "nome": prod["nome"],
                    "categoria": prod["categoria"],
                    "prezzo": float(prod["prezzo"]),
                    "peso_netto_g": int(prod.get("peso_netto_g", 0) or 0),
                    "ingredienti": str(prod.get("ingredienti", "") or ""),
                    "quantita": int(qty),
                    "su_richiesta": bool(prod.get("su_richiesta", False)),
                    "senza_lattosio": sl_p,
                    "senza_glutine": sg_p,
                    "subtotale": sub,
                })

            if righe_carrello:
                st.markdown("**Articoli selezionati:**")
                for r in righe_carrello:
                    tag_sr = " *(su richiesta)*" if r["su_richiesta"] else ""
                    tag_diet = formatta_tag_dietetici(r["senza_lattosio"], r["senza_glutine"])
                    tag_diet_md = f" — *{tag_diet.strip()}*" if tag_diet else ""
                    tag_peso = f" · {r['peso_netto_g']}g" if r["peso_netto_g"] > 0 else ""
                    st.markdown(f"- {r['quantita']}× {r['nome']} ({r['categoria']}{tag_peso}){tag_sr}{tag_diet_md} — € {r['subtotale']:.2f}")
                st.markdown(f"**Totale ordine: € {totale_carrello:.2f}** ({pezzi_carrello} articoli)")
            else:
                st.info("Seleziona le quantità nei box prodotti qui sopra per comporre l'ordine.")

            col_inv, col_svuota = st.columns([2, 1])
            if col_inv.button(
                "✅ Conferma ordine completo",
                type="primary",
                use_container_width=True,
                disabled=ordini_bloccati,
            ):
                campi_mancanti = [
                    c["etichetta"]
                    for c in campi_attivi
                    if bool(c.get("obbligatorio")) and not str(valori_anagrafica.get(c["id"], "")).strip()
                ]
                if campi_mancanti:
                    st.error("Compila i campi obbligatori: " + ", ".join(campi_mancanti) + ".")
                elif not righe_carrello:
                    st.error("Aggiungi almeno un articolo all'ordine.")
                else:
                    dati_puliti = {k: str(v or "").strip() for k, v in valori_anagrafica.items()}
                    articoli_salvati = [
                        {
                            "prodotto_id": r["id"],
                            "nome": r["nome"],
                            "categoria": r["categoria"],
                            "prezzo": r["prezzo"],
                            "peso_netto_g": r["peso_netto_g"],
                            "ingredienti": r["ingredienti"],
                            "quantita": r["quantita"],
                            "su_richiesta": r["su_richiesta"],
                            "senza_lattosio": r["senza_lattosio"],
                            "senza_glutine": r["senza_glutine"],
                        }
                        for r in righe_carrello
                    ]
                    cliente_val = dati_puliti.get("cliente", "")
                    ordine_id = f"ord_{int(time.time() * 1000)}"
                    nuovo_ordine = {
                        "id": ordine_id,
                        "data": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "cliente": cliente_val,
                        "telefono": dati_puliti.get("telefono", ""),
                        "indirizzo": dati_puliti.get("indirizzo", ""),
                        "note": dati_puliti.get("note", ""),
                        "dati_anagrafici": dati_puliti,
                        "categorie": sorted({r["categoria"] for r in righe_carrello}),
                        "articoli": articoli_salvati,
                        "quantita_totale": pezzi_carrello,
                        "totale": totale_carrello,
                        "stato": "Da preparare",
                    }

                    def registra(dati: Dict[str, Any]) -> None:
                        bloccati, msg = verifica_blocco_ordini(dati)
                        if bloccati:
                            raise ValueError(msg)
                        per_id = {p["id"]: p for p in dati["prodotti"]}
                        for r in righe_carrello:
                            p = per_id.get(r["id"])
                            if not p or not p.get("attivo", True):
                                raise ValueError(f"{r['nome']} non è più disponibile.")
                            if not p.get("su_richiesta", False):
                                if r["quantita"] > int(p.get("scorte", 0)):
                                    raise ValueError(f"Scorte insufficienti per {p['nome']}.")
                                p["scorte"] = int(p["scorte"]) - r["quantita"]
                        dati["ordini"].insert(0, nuovo_ordine)

                    try:
                        modifica_db(registra)
                    except ValueError as e:
                        st.error(str(e))
                    else:
                        voci_popup = [
                            f"{a['quantita']}× {a['nome']}"
                            + (f" · {int(a['peso_netto_g'])}g" if int(a.get("peso_netto_g", 0) or 0) > 0 else "")
                            + (" (su richiesta)" if a.get("su_richiesta") else "")
                            + formatta_tag_dietetici(
                                bool(a.get("senza_lattosio", False)),
                                bool(a.get("senza_glutine", False)),
                            )
                            for a in articoli_salvati
                        ]
                        pdf_conferma = genera_pdf_conferma_ordine(st.session_state["db"], nuovo_ordine)
                        payload_conf = {
                            "ordine_id": ordine_id,
                            "cliente": cliente_val,
                            "voci": voci_popup,
                            "totale": totale_carrello,
                            "pezzi": pezzi_carrello,
                            "ordine": nuovo_ordine,
                            "pdf_bytes": pdf_conferma,
                        }
                        st.session_state["ultima_conferma_ordine"] = payload_conf
                        st.session_state["popup_ordine"] = payload_conf
                        reset_carrello_e_spunte(reset_seq)
                        st.rerun()

            if col_svuota.button("🗑️ Svuota selezione", use_container_width=True, disabled=ordini_bloccati):
                reset_carrello_e_spunte(reset_seq)
                st.rerun()

    else:
        st.title("🔐 Pannello Amministratore")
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

        tab_prod, tab_ord, tab_rend, tab_campi, tab_landing, tab_blocco, tab_sync = st.tabs([
            "🧺 Prodotti, Foto & Scorte",
            "📋 Lista Ordini & PDF",
            "📊 Rendicontazione",
            "📝 Campi Ordine",
            "🏡 Landing & Beneficenza",
            "⛔ Blocco Ordini",
            "☁️ JSON & GitHub Sync",
        ])

        with tab_prod:
            st.markdown("### Aggiungi nuovo prodotto")
            with st.form("form_add_prod", clear_on_submit=True):
                c_n, c_cat, c_pre, c_peso, c_sc = st.columns([2.6, 1.5, 1.2, 1.2, 1.2])
                nome = c_n.text_input("Nome articolo")
                categoria = c_cat.selectbox("Categoria", CATEGORIE_PRODOTTI)
                prezzo = c_pre.number_input("Prezzo (€)", min_value=0.0, step=0.5, value=5.0)
                peso_netto_g = c_peso.number_input("Peso netto (g)", min_value=0, step=10, value=250)
                scorte = c_sc.number_input("Scorte iniziali", min_value=0, step=1, value=15)

                ingredienti_new = st.text_area(
                    "Ingredienti e indicazioni allergeni",
                    height=75,
                    placeholder="Es. Farina di grano tenero, burro, zucchero. Allergeni: glutine, latte.",
                )

                o1, o2, o3 = st.columns(3)
                su_richiesta_new = o1.checkbox("Su richiesta", value=False)
                senza_lattosio_new = o2.checkbox("Abilita spunta Senza lattosio", value=False)
                senza_glutine_new = o3.checkbox("Abilita spunta Senza glutine", value=False)

                foto_up = st.file_uploader("Foto prodotto (alta risoluzione)", type=["png", "jpg", "jpeg", "webp"])
                if st.form_submit_button("Aggiungi articolo"):
                    if nome.strip():
                        pid = f"p_{int(time.time() * 1000)}"
                        foto_path = salva_foto_prodotto(pid, foto_up) or ""
                        nuovo_prod = {
                            "id": pid,
                            "nome": nome.strip(),
                            "categoria": categoria,
                            "prezzo": float(prezzo),
                            "peso_netto_g": int(peso_netto_g),
                            "ingredienti": ingredienti_new.strip(),
                            "scorte": int(scorte),
                            "attivo": True,
                            "su_richiesta": bool(su_richiesta_new),
                            "senza_lattosio": bool(senza_lattosio_new),
                            "senza_glutine": bool(senza_glutine_new),
                            "foto_path": foto_path,
                        }
                        modifica_db(lambda d: d["prodotti"].append(nuovo_prod))
                        st.success("Articolo aggiunto.")
                        st.rerun()
                    else:
                        st.error("Inserisci il nome dell'articolo.")

            st.markdown("### Modifica articoli già creati, peso netto, ingredienti, foto e scorte")
            p_cols = st.columns(2)
            for idx, prod in enumerate(list(db["prodotti"])):
                with p_cols[idx % 2]:
                    with st.container(border=True):
                        foto_curr = prod.get("foto_path", "")
                        if foto_curr and os.path.exists(foto_curr):
                            st.image(foto_curr, use_container_width=True)
                        st.write(f"**{prod['nome']}** ({prod['categoria']} · {int(prod.get('peso_netto_g', 0) or 0)} g)")

                        with st.form(f"form_edit_prod_{prod['id']}"):
                            e_nome = st.text_input("Nome articolo", value=str(prod.get("nome", "")))
                            cat_curr = str(prod.get("categoria", "Altro"))
                            cat_opts = CATEGORIE_PRODOTTI if cat_curr in CATEGORIE_PRODOTTI else [cat_curr] + CATEGORIE_PRODOTTI
                            e_cat = st.selectbox("Categoria", cat_opts, index=cat_opts.index(cat_curr))

                            e_p, e_g, e_s = st.columns(3)
                            e_prezzo = e_p.number_input("Prezzo (€)", min_value=0.0, step=0.5, value=float(prod.get("prezzo", 0.0)))
                            e_peso = e_g.number_input("Peso netto (g)", min_value=0, step=10, value=int(prod.get("peso_netto_g", 0) or 0))
                            e_scorte = e_s.number_input("Scorte", min_value=0, step=1, value=int(prod.get("scorte", 0)))

                            e_ing = st.text_area(
                                "Ingredienti e allergeni",
                                value=str(prod.get("ingredienti", "") or ""),
                                height=72,
                            )

                            e_c1, e_c2 = st.columns(2)
                            e_attivo = e_c1.checkbox("Attivo", value=bool(prod.get("attivo", True)))
                            e_sr = e_c2.checkbox("Su richiesta", value=bool(prod.get("su_richiesta", False)))

                            e_c3, e_c4 = st.columns(2)
                            e_sl = e_c3.checkbox("Senza lattosio", value=bool(prod.get("senza_lattosio", False)))
                            e_sg = e_c4.checkbox("Senza glutine", value=bool(prod.get("senza_glutine", False)))

                            e_foto = st.file_uploader(
                                "Sostituisci foto (alta ris.)",
                                type=["png", "jpg", "jpeg", "webp"],
                                key=f"adm_foto_{prod['id']}",
                            )
                            salva_edit = st.form_submit_button("💾 Salva modifiche articolo", type="primary")
                            if salva_edit:
                                if not e_nome.strip():
                                    st.error("Il nome dell'articolo non può essere vuoto.")
                                else:
                                    modifiche = {
                                        "nome": e_nome.strip(),
                                        "categoria": e_cat,
                                        "prezzo": float(e_prezzo),
                                        "peso_netto_g": int(e_peso),
                                        "ingredienti": e_ing.strip(),
                                        "scorte": int(e_scorte),
                                        "attivo": bool(e_attivo),
                                        "su_richiesta": bool(e_sr),
                                        "senza_lattosio": bool(e_sl),
                                        "senza_glutine": bool(e_sg),
                                    }
                                    if e_foto is not None:
                                        salvato = salva_foto_prodotto(prod["id"], e_foto)
                                        if salvato:
                                            modifiche["foto_path"] = salvato

                                    def aggiorna(d: Dict[str, Any]) -> None:
                                        for p in d["prodotti"]:
                                            if p["id"] == prod["id"]:
                                                p.update(modifiche)

                                    modifica_db(aggiorna)
                                    st.success("Articolo aggiornato.")
                                    st.rerun()

                        if st.button("🗑️ Elimina articolo", key=f"adm_del_{prod['id']}", use_container_width=True):
                            modifica_db(lambda d: d.update(
                                prodotti=[p for p in d["prodotti"] if p["id"] != prod["id"]]
                            ))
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
                        "Altri dati": formatta_extra_anagrafica(o, campi_intestazione),
                        "Articoli": "\n".join(f"• {v}" for v in estrai_voci_ordine(o)),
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
                    data=genera_pdf_ordini(filtrati_ord, "Filtrata", campi_intestazione),
                    file_name=f"ordini_filtrati_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
                d2.download_button(
                    "📑 Esporta PDF (completa)",
                    data=genera_pdf_ordini(ordini_all, "Completa", campi_intestazione),
                    file_name=f"ordini_completi_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )

                st.divider()
                st.markdown("### Riepilogo dettagliato, stati ed eliminazione ordini")
                for ord_item in filtrati_ord:
                    with st.container(border=True):
                        c1, c2, c3 = st.columns([4, 2, 1])
                        voci_md = "\n".join(f"- {v}" for v in estrai_voci_ordine(ord_item))
                        extra_txt = formatta_extra_anagrafica(ord_item, campi_intestazione)
                        extra_md = f"\n- *Dati aggiuntivi:* {extra_txt}" if extra_txt else ""
                        c1.markdown(
                            f"**{ord_item.get('cliente', '')}** ({ord_item.get('telefono', '')}) — "
                            f"**€ {float(ord_item.get('totale', 0.0)):.2f}** · *{ord_item.get('indirizzo', '')}*\n"
                            f"{voci_md}{extra_md}"
                        )
                        stato_corrente = normalizza_stato_ordine(ord_item.get("stato"))
                        nuovo_stato = c2.selectbox(
                            "Stato",
                            STATI_ORDINE,
                            index=STATI_ORDINE.index(stato_corrente),
                            key=f"st_{ord_item['id']}_{stato_corrente}",
                            label_visibility="collapsed",
                        )
                        if nuovo_stato != stato_corrente:
                            def cambia_stato(d: Dict[str, Any]) -> None:
                                for o in d["ordini"]:
                                    if o.get("id") == ord_item["id"]:
                                        o["stato"] = nuovo_stato

                            modifica_db(cambia_stato)
                            st.rerun()
                        if c3.button("🗑️", key=f"del_ord_{ord_item['id']}"):
                            modifica_db(lambda d: d.update(
                                ordini=[o for o in d["ordini"] if o.get("id") != ord_item["id"]]
                            ))
                            st.rerun()

        with tab_rend:
            st.markdown("### Rendicontazione per articolo")
            righe_rend = calcola_rendicontazione_prodotti(db)
            tot_kg_rend = sum(float(r["kg_venduti"]) for r in righe_rend)
            tot_ric_rend = sum(float(r["ricavato"]) for r in righe_rend)
            tot_dev_rend = sum(float(r["devoluto_stimato"]) for r in righe_rend)

            r1, r2, r3 = st.columns(3)
            r1.metric("⚖️ Kg totali venduti", f"{tot_kg_rend:.3f} kg")
            r2.metric("💶 Ricavato totale", f"€ {tot_ric_rend:.2f}")
            r3.metric(f"💛 Devoluto ({quota_pct:.0f}%)", f"€ {tot_dev_rend:.2f}")

            st.download_button(
                "📥 Scarica PDF Rendicontazione (per clienti / sostenitori)",
                data=genera_pdf_rendicontazione(db, righe_rend),
                file_name=f"rendicontazione_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                mime="application/pdf",
                type="primary",
                use_container_width=True,
            )

            st.dataframe(
                [
                    {
                        "Articolo": r["nome"],
                        "Categoria": r["categoria"],
                        "Peso netto (g)": int(r["peso_netto_g"]),
                        "Pezzi venduti": int(r["pezzi_venduti"]),
                        "Kg venduti": round(float(r["kg_venduti"]), 3),
                        "Prezzo unit. (€)": round(float(r["prezzo_unitario"]), 2),
                        "Ricavato (€)": round(float(r["ricavato"]), 2),
                        f"Devoluto {quota_pct:.0f}% (€)": round(float(r["devoluto_stimato"]), 2),
                    }
                    for r in righe_rend
                ],
                use_container_width=True,
                hide_index=True,
            )

        with tab_campi:
            st.markdown("### Campi dell'intestazione / dati anagrafici ordine")
            st.caption("Aggiungi nuovi campi, modifica le etichette, abilita/disabilita o imposta quali sono obbligatori.")

            with st.form("form_add_campo_int", clear_on_submit=True):
                ac1, ac2, ac3, ac4 = st.columns([2.4, 1.3, 1.1, 1.2])
                nuova_et = ac1.text_input("Nuovo campo (es. Email, Citofono)")
                nuovo_tipo = ac2.selectbox("Tipo", TIPI_CAMPO_INTESTAZIONE)
                nuovo_req = ac3.checkbox("Obbligatorio", value=False)
                nuovo_att = ac4.checkbox("Attivo", value=True)
                nuovo_ph = st.text_input("Testo di aiuto / placeholder (opzionale)")
                if st.form_submit_button("➕ Aggiungi campo"):
                    if not nuova_et.strip():
                        st.error("Inserisci l'etichetta del campo.")
                    else:
                        def aggiungi_campo(d: Dict[str, Any]) -> None:
                            campi = d["campi_intestazione"]
                            campi.append({
                                "id": slugify_campo_id(nuova_et, [c["id"] for c in campi]),
                                "etichetta": nuova_et.strip(),
                                "tipo": nuovo_tipo,
                                "obbligatorio": bool(nuovo_req),
                                "attivo": bool(nuovo_att),
                                "placeholder": nuovo_ph.strip(),
                                "fisso": False,
                            })

                        modifica_db(aggiungi_campo)
                        st.success(f"Campo '{nuova_et.strip()}' aggiunto.")
                        st.rerun()

            st.divider()
            for campo in list(campi_intestazione):
                firma = f"{campo['id']}_{hash(json.dumps(campo, sort_keys=True))}"
                with st.container(border=True):
                    c_et, c_tp, c_att, c_req, c_del = st.columns([2.5, 1.2, 1.0, 1.1, 0.8])
                    et_val = c_et.text_input(
                        f"Etichetta (`{campo['id']}`)",
                        value=campo["etichetta"],
                        key=f"cfg_et_{firma}",
                    )
                    tp_val = c_tp.selectbox(
                        "Tipo",
                        TIPI_CAMPO_INTESTAZIONE,
                        index=TIPI_CAMPO_INTESTAZIONE.index(campo.get("tipo", "text")),
                        key=f"cfg_tp_{firma}",
                    )
                    att_val = c_att.checkbox(
                        "Attivo",
                        value=bool(campo.get("attivo", True)),
                        disabled=campo["id"] == "cliente",
                        key=f"cfg_att_{firma}",
                    )
                    req_val = c_req.checkbox(
                        "Obblig.",
                        value=bool(campo.get("obbligatorio", False)),
                        key=f"cfg_req_{firma}",
                    )
                    if campo["id"] == "cliente":
                        c_del.caption("Base")
                    elif c_del.button("🗑️", key=f"cfg_del_{firma}", help="Rimuovi campo"):
                        modifica_db(lambda d: d.update(campi_intestazione=[
                            c for c in d["campi_intestazione"] if c["id"] != campo["id"]
                        ]))
                        st.rerun()

                    ph_val = st.text_input(
                        "Placeholder",
                        value=campo.get("placeholder", ""),
                        key=f"cfg_ph_{firma}",
                    )

                    if (
                        et_val.strip() != campo["etichetta"]
                        or tp_val != campo["tipo"]
                        or bool(att_val) != bool(campo["attivo"])
                        or bool(req_val) != bool(campo["obbligatorio"])
                        or ph_val.strip() != campo.get("placeholder", "")
                    ):
                        modifiche_campo = {
                            "etichetta": et_val.strip() or campo["id"],
                            "tipo": tp_val,
                            "attivo": True if campo["id"] == "cliente" else bool(att_val),
                            "obbligatorio": bool(req_val),
                            "placeholder": ph_val.strip(),
                        }

                        def aggiorna_campo(d: Dict[str, Any]) -> None:
                            for c in d["campi_intestazione"]:
                                if c["id"] == campo["id"]:
                                    c.update(modifiche_campo)

                        modifica_db(aggiorna_campo)
                        st.rerun()

            if st.button("↩️ Ripristina campi predefiniti"):
                modifica_db(lambda d: d.update(
                    campi_intestazione=json.loads(json.dumps(DEFAULT_CAMPI_INTESTAZIONE))
                ))
                st.success("Campi predefiniti ripristinati.")
                st.rerun()

        with tab_landing:
            st.markdown("### Testi e dati della Landing Page")
            b_cfg = db.setdefault("beneficenza", json.loads(json.dumps(DEFAULT_BENEFICENZA)))
            occhiello = st.text_input("Occhiello", value=str(b_cfg.get("occhiello", "")))
            titolo_l = st.text_input("Titolo Home", value=str(b_cfg.get("titolo_landing", APP_TITLE)))
            sottotitolo_l = st.text_input("Sottotitolo", value=str(b_cfg.get("sottotitolo", "")))
            destinatario_l = st.text_input("Destinatario della beneficenza", value=str(b_cfg.get("destinatario", "")))
            quota_l = st.number_input(
                "Quota devoluta stimata (%)",
                min_value=0,
                max_value=100,
                value=int(b_cfg.get("quota_devoluta_pct", 100)),
            )
            contatti_l = st.text_input(
                "Contatti per modifiche ordine (PDF conferma)",
                value=str(b_cfg.get("contatti_modifiche", DEFAULT_BENEFICENZA["contatti_modifiche"])),
            )
            pagamento_l = st.text_area(
                "Modalità di pagamento (PDF conferma)",
                value=str(b_cfg.get("modalita_pagamento", DEFAULT_BENEFICENZA["modalita_pagamento"])),
                height=72,
            )
            causa_l = st.text_area("Descrizione della causa", value=str(b_cfg.get("descrizione_causa", "")), height=95)

            impatto_curr = list(b_cfg.get("dati_impatto") or DEFAULT_BENEFICENZA["dati_impatto"])
            while len(impatto_curr) < 3:
                impatto_curr.append({"etichetta": "", "valore": "", "dettaglio": ""})

            nuovi_imp = []
            st.markdown("#### 3 riquadri dati d'impatto")
            for i in range(3):
                r1, r2, r3 = st.columns(3)
                et = r1.text_input(f"Etichetta {i+1}", value=str(impatto_curr[i].get("etichetta", "")))
                va = r2.text_input(f"Valore {i+1}", value=str(impatto_curr[i].get("valore", "")))
                de = r3.text_input(f"Dettaglio {i+1}", value=str(impatto_curr[i].get("dettaglio", "")))
                nuovi_imp.append({"etichetta": et.strip(), "valore": va.strip(), "dettaglio": de.strip()})

            if st.button("💾 Salva Landing Page", type="primary"):
                nuovi_testi = {
                    "occhiello": occhiello.strip(),
                    "titolo_landing": titolo_l.strip() or APP_TITLE,
                    "sottotitolo": sottotitolo_l.strip(),
                    "destinatario": destinatario_l.strip(),
                    "quota_devoluta_pct": int(quota_l),
                    "contatti_modifiche": contatti_l.strip(),
                    "modalita_pagamento": pagamento_l.strip(),
                    "descrizione_causa": causa_l.strip(),
                    "dati_impatto": nuovi_imp,
                }
                modifica_db(lambda d: d["beneficenza"].update(nuovi_testi))
                st.success("Landing Page aggiornata.")
                st.rerun()

        with tab_blocco:
            st.markdown("### Blocco ordini per periodo")
            blocco = db.setdefault("blocco_ordini", {})
            attivo_blocco = st.checkbox(
                "Attiva blocco ordini",
                value=bool(blocco.get("attivo", False)),
            )

            dt_ini_curr = parse_dt_safe(str(blocco.get("inizio", ""))) or datetime.now()
            dt_fine_curr = parse_dt_safe(str(blocco.get("fine", ""))) or datetime.now()

            b1, b2, b3, b4 = st.columns(4)
            d_ini = b1.date_input("Data inizio", value=dt_ini_curr.date())
            t_ini = b2.time_input("Ora inizio", value=dt_ini_curr.time().replace(second=0, microsecond=0))
            d_fine = b3.date_input("Data fine", value=dt_fine_curr.date())
            t_fine = b4.time_input("Ora fine", value=dt_fine_curr.time().replace(second=0, microsecond=0))

            msg_blocco_cfg = st.text_input(
                "Messaggio mostrato agli utenti",
                value=str(blocco.get("messaggio") or "Gli ordini sono temporaneamente sospesi per il periodo indicato."),
            )

            if st.button("💾 Salva impostazioni blocco", type="primary"):
                dt_i = datetime.combine(d_ini, t_ini or dt_time(0, 0))
                dt_f = datetime.combine(d_fine, t_fine or dt_time(23, 59))
                if dt_f < dt_i:
                    st.error("La data/ora di fine non può essere precedente all'inizio.")
                else:
                    nuovo_blocco = {
                        "attivo": bool(attivo_blocco),
                        "inizio": dt_i.strftime("%Y-%m-%d %H:%M"),
                        "fine": dt_f.strftime("%Y-%m-%d %H:%M"),
                        "messaggio": msg_blocco_cfg.strip(),
                    }
                    modifica_db(lambda d: d["blocco_ordini"].update(nuovo_blocco))
                    st.success("Impostazioni di blocco salvate.")
                    st.rerun()

            stato_att, txt_att = verifica_blocco_ordini(db)
            if stato_att:
                st.info(f"Stato attuale: **BLOCCATO** — {txt_att}")
            else:
                st.info("Stato attuale: **APERTO** (ordini attivi).")

        with tab_sync:
            gh = db.setdefault("github", {})
            gh["enabled_auto"] = st.checkbox(
                "Sincronizzazione automatica in background ogni 1 minuto",
                value=bool(gh.get("enabled_auto", True)),
            )
            g1, g2 = st.columns(2)
            gh["owner"] = g1.text_input("GitHub Owner", value=gh.get("owner", ""))
            gh["repo"] = g2.text_input("GitHub Repo", value=gh.get("repo", ""))
            g3, g4 = st.columns(2)
            gh["path"] = g3.text_input("Percorso file JSON", value=gh.get("path", DB_FILE))
            gh["branch"] = g4.text_input("Branch", value=gh.get("branch", "main"))
            impostazioni_gh = {k: gh[k] for k in ("enabled_auto", "owner", "repo", "path", "branch")}
            salvate = carica_db_locale()["github"]
            if any(salvate.get(k) != v for k, v in impostazioni_gh.items()):
                modifica_db(lambda d: d["github"].update(impostazioni_gh))
            st.session_state["github_token_runtime"] = st.text_input(
                "GitHub Token (solo in memoria per la sessione; consigliato st.secrets)",
                value=st.session_state.get("github_token_runtime", ""),
                type="password",
            )

            col_btn, col_info = st.columns([1.4, 2.6])
            if col_btn.button("🔄 Sincronizza JSON su GitHub", use_container_width=True):
                ok, msg = push_json_github(carica_db_locale(), modalita="manuale")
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
            seq_import = st.session_state.get("import_seq", 0)
            uploaded = st.file_uploader("📤 Ripristina da file JSON", type=["json"], key=f"import_json_{seq_import}")
            if uploaded is not None and st.button("♻️ Sostituisci il database con questo file"):
                try:
                    raw = json.loads(uploaded.getvalue().decode("utf-8"))
                    if not (isinstance(raw, dict)
                            and isinstance(raw.get("prodotti"), list)
                            and isinstance(raw.get("ordini"), list)):
                        raise ValueError("mancano le liste 'prodotti' e 'ordini'")
                    salva_db_locale(normalizza_db(raw))
                except Exception as e:
                    st.error(f"File JSON non valido: {e}")
                else:
                    st.session_state["import_seq"] = seq_import + 1
                    st.success("Database ripristinato da JSON.")
                    st.rerun()

            st.divider()
            nuovo_pin = st.text_input("Cambia PIN Admin", type="password")
            if st.button("Aggiorna PIN"):
                if len(nuovo_pin.strip()) >= 4:
                    modifica_db(lambda d: d.update(admin_pin=nuovo_pin.strip()))
                    st.success("PIN aggiornato.")
                else:
                    st.error("Usa almeno 4 caratteri.")


if __name__ == "__main__":
    main()
