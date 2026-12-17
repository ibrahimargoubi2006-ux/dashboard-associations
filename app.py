"""
App de Barhoum - analyse automatique de n'importe quel fichier Excel ou CSV.
Secret requis : APP_PASSWORD
Les fichiers ne sont pas enregistrés : ils sont analysés en mémoire.
"""
import io
import numbers
import re
import unicodedata
from datetime import date, datetime

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="App de Barhoum", page_icon="📊", layout="wide")

BLEU, VERT, ORANGE, ROUGE, GRIS, CYAN, VIOLET = (
    "#4F46E5", "#10B981", "#F59E0B", "#EF4444", "#94A3B8", "#06B6D4", "#7C3AED")
PALETTE = [BLEU, CYAN, VERT, ORANGE, ROUGE, VIOLET, GRIS, "#EC4899"]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
JOURS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&display=swap');
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
.block-container { padding-top: 1.5rem; max-width: 1250px; }
.banniere {
    background: linear-gradient(135deg, #4F46E5 0%, #7C3AED 55%, #06B6D4 100%);
    border-radius: 20px; padding: 28px 34px; margin-bottom: 22px;
    box-shadow: 0 10px 30px rgba(79, 70, 229, 0.25);
}
.b-titre { color: #fff; font-size: 2rem; font-weight: 800; letter-spacing: -0.5px; }
.b-sous  { color: rgba(255,255,255,0.85); font-size: 0.95rem; margin-top: 4px; }
.kpi { background: #fff; border-radius: 16px; padding: 18px 20px;
       box-shadow: 0 2px 14px rgba(15, 23, 42, 0.07); height: 100%; }
.kpi-ico { width: 40px; height: 40px; border-radius: 12px; display: flex;
           align-items: center; justify-content: center; font-size: 1.3rem; margin-bottom: 10px; }
.kpi-titre { color: #64748B; font-size: 0.8rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; }
.kpi-val   { color: #0F172A; font-size: 1.8rem; font-weight: 800; line-height: 1.25; word-break: break-word; }
.kpi-sous  { color: #94A3B8; font-size: 0.82rem; margin-top: 2px; }
.titre-section { color: #1E293B; font-weight: 700; font-size: 1.05rem; margin: 4px 0 6px 0; }
.etape { background: #fff; border-radius: 16px; padding: 22px; box-shadow: 0 2px 14px rgba(15,23,42,0.07); height: 100%; }
.etape h4 { margin: 0 0 6px 0; color: #4F46E5; }
.etape p { margin: 0; color: #475569; font-size: 0.95rem; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def verifier_acces():
    """Demande le mot de passe d'accès (une seule fois par session)."""
    if st.session_state.get("acces"):
        return
    st.title("🔒 App de Barhoum")
    mdp = st.text_input("Mot de passe d'accès", type="password")
    if mdp and mdp == st.secrets["APP_PASSWORD"]:
        st.session_state["acces"] = True
        st.rerun()
    elif mdp:
        st.error("Mot de passe incorrect")
    st.stop()


verifier_acces()

# --- HELPERS START ---
HINT_ID = {"id", "n", "no", "num", "numero", "code", "tel", "telephone", "phone", "cin",
           "matricule", "ref", "reference", "gsm", "mobile", "cp", "postal", "dossier"}
HINT_MESURE = {"montant", "prix", "total", "ca", "revenu", "recette", "depense", "cout", "tarif",
               "paye", "solde", "amount", "price", "revenue", "cost", "salaire", "vente", "ventes",
               "somme", "honoraires", "facture", "benefice", "marge", "chiffre", "tnd", "dt"}
TYPES_LIBELLES = {"nombre": "Nombre", "date": "Date", "categorie": "Catégorie",
                  "texte": "Texte libre", "identifiant": "Identifiant", "vide": "Vide"}
MOTIF_DATE = re.compile(r"^\d{1,4}[/\-.]\d{1,2}[/\-.]\d{1,4}")
MOTIF_NOMBRE = re.compile(r"([+-]?\d[\d.,]*)\s*(dt|tnd|eur|€|\$|usd|dinars?|%)?", re.I)


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def jetons(nom):
    s = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode().lower()
    return {t for t in re.split(r"[^a-z0-9]+", s) if t}


def fmt(x):
    """Nombre lisible : 12 450 / 3,5 / 1,2 M."""
    if pd.isna(x):
        return "—"
    if abs(x) >= 1e6:
        return f"{x / 1e6:.1f} M".replace(".", ",")
    if float(x).is_integer() or abs(x) >= 1000:
        return f"{x:,.0f}".replace(",", " ")
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


def vers_nombre(v):
    if isinstance(v, bool) or v is None:
        return np.nan
    if isinstance(v, numbers.Real):
        return float(v)
    if isinstance(v, str):
        t = v.replace("\u00a0", "").replace(" ", "")
        m = MOTIF_NOMBRE.fullmatch(t)
        if not m:
            return np.nan
        n = m.group(1)
        n = n.replace(",", "") if ("," in n and "." in n) else n.replace(",", ".")
        try:
            return float(n)
        except ValueError:
            return np.nan
    return np.nan


def vers_date(v):
    if isinstance(v, (datetime, date, pd.Timestamp)):
        return pd.Timestamp(v)
    if isinstance(v, str) and MOTIF_DATE.match(v.strip()):
        t = v.strip()
        iso = re.match(r"^\d{4}-\d{2}-\d{2}", t) is not None
        return pd.to_datetime(t, errors="coerce", dayfirst=not iso)
    return pd.NaT


def est_identifiant(nom, v, entier):
    if not entier:
        return False
    if jetons(nom) & HINT_ID:
        return True
    if v.abs().max() >= 1e7:
        return True
    n = len(v)
    return n >= 10 and v.nunique() == n and v.min() in (0, 1) and (v.max() - v.min() + 1) == n


def typer(nom, s):
    """Devine le type d'une colonne. Retourne (type, colonne convertie)."""
    nn = s.dropna()
    n = len(nn)
    if n == 0:
        return "vide", s

    # dates
    dates = nn.map(vers_date)
    if dates.notna().mean() >= 0.85:
        return "date", s.map(vers_date)

    # nombres
    nombres = nn.map(vers_nombre)
    if nombres.notna().mean() >= 0.85:
        valeurs = s.map(vers_nombre)
        v = valeurs.dropna()
        entier = bool((v % 1 == 0).all())
        if est_identifiant(nom, v, entier):
            return "identifiant", valeurs
        if entier and v.nunique() <= 6:
            return "categorie", valeurs.map(lambda x: None if pd.isna(x) else str(int(x)))
        return "nombre", valeurs

    # texte ou catégorie
    texte = s.map(lambda x: None if pd.isna(x) else str(x))
    nu = texte.nunique()
    if nu <= max(2, n * 0.5) and nu <= 40:
        return "categorie", texte
    return "texte", texte


def lire_fichier(nom, octets):
    """Retourne {feuille: tableau brut sans en-tête}."""
    if nom.lower().endswith(".csv"):
        texte = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texte = octets.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        df = pd.read_csv(io.StringIO(texte), sep=None, engine="python", header=None, dtype=object)
        return {"Feuille 1": df}
    return pd.read_excel(io.BytesIO(octets), sheet_name=None, header=None, dtype=object)


def trouver_entete(brut):
    """Première ligne (parmi 15) presque pleine et faite uniquement de texte."""
    n = min(15, len(brut))
    remplis = [int(brut.iloc[i].notna().sum()) for i in range(n)]
    maxi = max(remplis)
    for i in range(n):
        ligne = brut.iloc[i].dropna()
        if remplis[i] >= 0.7 * maxi and len(ligne) >= 1 and all(isinstance(v, str) for v in ligne):
            return i
    return 0


def preparer(brut):
    brut = brut.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    if len(brut) < 2:
        return None
    i = trouver_entete(brut)
    cols, vus = [], {}
    for j, v in enumerate(brut.iloc[i]):
        c = f"Colonne {j + 1}" if pd.isna(v) else str(v).strip()
        if c in vus:
            vus[c] += 1
            c = f"{c} ({vus[c]})"
        else:
            vus[c] = 0
        cols.append(c)
    df = brut.iloc[i + 1:].copy()
    df.columns = cols
    df = df.dropna(how="all").reset_index(drop=True)
    return df if len(df) else None


def analyser(df):
    """Nettoie et type chaque colonne. Retourne (tableau propre, {colonne: type})."""
    propre, types = pd.DataFrame(index=df.index), {}
    for col in df.columns:
        s = df[col].map(lambda v: (v.strip() or None) if isinstance(v, str) else v)
        s = s.where(s.notna(), None)
        t, s2 = typer(col, s)
        types[col] = t
        propre[col] = s2
    return propre, types


def agreger_temps(df, datecol, mesure):
    """Valeurs par période (jour, mois ou année selon la durée). Retourne (tableau, libellé)."""
    d = df.dropna(subset=[datecol]).copy()
    if d.empty:
        return pd.DataFrame(columns=["periode", "valeur"]), ""
    jours = (d[datecol].max() - d[datecol].min()).days
    if jours <= 62:
        d["_p"] = d[datecol].dt.normalize()
        lib = lambda x: x.strftime("%d/%m")
        nom = "par jour"
    elif jours <= 365 * 3:
        d["_p"] = d[datecol].dt.to_period("M").dt.to_timestamp()
        lib = lambda x: f"{MOIS[x.month - 1]} {x.year}"
        nom = "par mois"
    else:
        d["_p"] = d[datecol].dt.to_period("Y").dt.to_timestamp()
        lib = lambda x: str(x.year)
        nom = "par année"
    g = d.groupby("_p")[mesure].sum() if mesure else d.groupby("_p").size()
    g = g.sort_index()
    return pd.DataFrame({"periode": [lib(x) for x in g.index], "valeur": g.values}), nom
# --- HELPERS END ---


@st.cache_data(show_spinner="Lecture du fichier...")
def charger(nom, octets):
    """Lit le fichier et prépare toutes les feuilles utilisables."""
    feuilles = {}
    for nom_f, brut in lire_fichier(nom, octets).items():
        df = preparer(brut)
        if df is not None:
            feuilles[nom_f] = df
    return feuilles


@st.cache_data(show_spinner="Analyse des colonnes...")
def typer_feuille(df):
    return analyser(df)


# --- Outils d'affichage ---
def kpi(col, icone, titre, valeur, sous, couleur):
    col.markdown(
        f'<div class="kpi" style="border-top:4px solid {couleur}">'
        f'<div class="kpi-ico" style="background:{couleur}1A;color:{couleur}">{icone}</div>'
        f'<div class="kpi-titre">{titre}</div><div class="kpi-val">{valeur}</div>'
        f'<div class="kpi-sous">{sous}</div></div>', unsafe_allow_html=True)


def style(fig, hauteur=320):
    fig.update_layout(
        height=hauteur, margin=dict(l=10, r=10, t=10, b=10),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter", color="#334155"),
        legend=dict(orientation="h", y=-0.15, x=0.5, xanchor="center"))
    fig.update_xaxes(showgrid=False, title=None)
    fig.update_yaxes(gridcolor="#E2E8F0", title=None)
    return fig


def afficher(fig):
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def section(titre):
    st.markdown(f'<div class="titre-section">{titre}</div>', unsafe_allow_html=True)


def banniere(sous):
    st.markdown(f'<div class="banniere"><div class="b-titre">📊 App de Barhoum</div>'
                f'<div class="b-sous">{sous}</div></div>', unsafe_allow_html=True)


def barres_h(serie, couleur=BLEU, hauteur=None):
    s = serie.sort_values(ascending=True)
    fig = go.Figure(go.Bar(x=s.values, y=[str(i) for i in s.index], orientation="h", marker_color=couleur))
    return style(fig, hauteur or max(240, 34 * len(s) + 40))


def donut(serie):
    fig = px.pie(names=[str(i) for i in serie.index], values=serie.values, hole=0.6,
                 color_discrete_sequence=PALETTE)
    fig.update_traces(textinfo="percent")
    return style(fig)


# --- Page d'accueil / dépôt du fichier ---
fichier = st.file_uploader("📂 Dépose ton fichier Excel ou CSV", type=["xlsx", "xlsm", "xls", "csv"],
                           help="N'importe quel domaine : cabinet, magasin, école, association...")

if not fichier:
    banniere("Dépose un fichier : le tableau de bord se construit tout seul")
    c1, c2, c3 = st.columns(3)
    c1.markdown('<div class="etape"><h4>1. Dépose ton fichier</h4><p>Excel ou CSV, de n\'importe quel '
                'domaine : patients, ventes, stock, élèves, adhérents...</p></div>', unsafe_allow_html=True)
    c2.markdown('<div class="etape"><h4>2. L\'app comprend</h4><p>Elle reconnaît toute seule les dates, '
                'montants, catégories et colonnes importantes.</p></div>', unsafe_allow_html=True)
    c3.markdown('<div class="etape"><h4>3. Dashboard prêt</h4><p>Indicateurs, graphiques, relations entre '
                'colonnes et contrôle de la qualité des données.</p></div>', unsafe_allow_html=True)
    st.write("")
    st.caption("🔒 Ton fichier n'est pas enregistré : il est analysé en mémoire puis oublié.")
    st.stop()

try:
    feuilles = charger(fichier.name, fichier.getvalue())
except ImportError:
    st.error("Ce format ancien (.xls) n'est pas disponible ici. "
             "Ouvre le fichier dans Excel et enregistre-le en .xlsx, puis réessaie.")
    st.stop()
except Exception:
    st.error("Impossible de lire ce fichier. Vérifie que c'est bien un fichier Excel ou CSV.")
    st.stop()

if not feuilles:
    st.error("Ce fichier ne contient pas de tableau exploitable (il faut un en-tête et au moins une ligne).")
    st.stop()

# --- Feuille (choisie automatiquement : la plus grande) ---
grande = max(feuilles, key=lambda k: feuilles[k].shape[0] * feuilles[k].shape[1])
st.sidebar.markdown("### 📊 App de Barhoum")
if len(feuilles) > 1:
    noms = list(feuilles)
    feuille = st.sidebar.selectbox("Feuille", noms, index=noms.index(grande))
else:
    feuille = grande

df_all, types = typer_feuille(feuilles[feuille])
utiles = [c for c, t in types.items() if t != "vide"]
df_all = df_all[utiles]
types = {c: types[c] for c in utiles}

nums = [c for c, t in types.items() if t == "nombre"]
cats = [c for c, t in types.items() if t == "categorie"]
dates = [c for c, t in types.items() if t == "date"]

# --- Filtres facultatifs ---
df = df_all
with st.sidebar.expander("🔎 Filtres (facultatif)"):
    if dates:
        dcol = dates[0]
        valides = df_all[dcol].dropna()
        if len(valides) and valides.min() < valides.max():
            plage = st.date_input(f"Période ({dcol})", value=(valides.min().date(), valides.max().date()),
                                  min_value=valides.min().date(), max_value=valides.max().date())
            if isinstance(plage, (tuple, list)) and len(plage) == 2:
                d1, d2 = pd.Timestamp(plage[0]), pd.Timestamp(plage[1]) + pd.Timedelta(days=1)
                df = df[df[dcol].isna() | ((df[dcol] >= d1) & (df[dcol] < d2))]
    for c in [c for c in cats if 2 <= df_all[c].nunique() <= 15][:4]:
        choix = st.multiselect(c, sorted(df_all[c].dropna().unique()))
        if choix:
            df = df[df[c].isin(choix)]

if df.empty:
    st.warning("Aucune ligne ne correspond aux filtres choisis.")
    st.stop()

# --- Choix automatique des colonnes importantes ---
mesures = [c for c in nums if jetons(c) & HINT_MESURE] or nums
mesure = mesures[0] if mesures else None
datecol = dates[0] if dates else None
cat_barres = sorted([c for c in cats if 3 <= df_all[c].nunique() <= 15], key=lambda c: -df_all[c].nunique())
cat1 = cat_barres[0] if cat_barres else next((c for c in cats if df_all[c].nunique() >= 2), None)
cat_donuts = sorted([c for c in cats if c != cat1 and 2 <= df_all[c].nunique() <= 8],
                    key=lambda c: df_all[c].nunique())
cat2 = cat_donuts[0] if cat_donuts else None

banniere(f"Analyse automatique · {fichier.name} · {len(df):,} lignes · {len(utiles)} colonnes".replace(",", " "))

tab1, tab2, tab3, tab4, tab5 = st.tabs(
    ["📈 Vue d'ensemble", "🔍 Détail par colonne", "🔗 Relations", "🧹 Qualité des données", "📋 Données"])

# ============ Vue d'ensemble ============
with tab1:
    c1, c2, c3, c4 = st.columns(4)
    kpi(c1, "🧾", "Lignes", fmt(len(df)), f"{len(utiles)} colonnes analysées", BLEU)
    if mesure:
        total = df[mesure].sum()
        kpi(c2, "💰", f"Total · {mesure}", fmt(total), f"sur {fmt(df[mesure].notna().sum())} valeurs", VERT)
        kpi(c3, "📐", f"Moyenne · {mesure}", fmt(df[mesure].mean()),
            f"min {fmt(df[mesure].min())} · max {fmt(df[mesure].max())}", CYAN)
    else:
        kpi(c2, "🔢", "Colonnes numériques", str(len(nums)), "aucune mesure détectée", GRIS)
        kpi(c3, "🏷️", "Colonnes catégories", str(len(cats)), "pour les regroupements", GRIS)
    if datecol:
        d = df[datecol].dropna()
        kpi(c4, "📅", "Période", f"{d.min():%d/%m/%y} → {d.max():%d/%m/%y}",
            f"{(d.max() - d.min()).days + 1} jours · {datecol}", ORANGE)
    elif cat1:
        vc = df[cat1].value_counts()
        kpi(c4, "🏆", f"N°1 · {cat1}", str(vc.index[0]), f"{100 * vc.iloc[0] / vc.sum():.0f} % des lignes", ORANGE)
    else:
        manq = 100 * df.isna().mean().mean()
        kpi(c4, "🧩", "Valeurs manquantes", f"{manq:.0f} %", "dans l'ensemble du fichier", ORANGE)

    # Constats automatiques
    constats = []
    if mesure and datecol:
        t, nom_t = agreger_temps(df, datecol, mesure)
        if len(t) >= 2:
            i = int(t["valeur"].idxmax())
            constats.append(f"📅 Période la plus forte : **{t.loc[i, 'periode']}** ({fmt(t.loc[i, 'valeur'])} de {mesure}).")
    if mesure and cat1:
        g = df.groupby(cat1)[mesure].sum().sort_values(ascending=False)
        if len(g) and g.sum() > 0:
            constats.append(f"🏆 **{g.index[0]}** représente {100 * g.iloc[0] / g.sum():.0f} % du total de {mesure} (par {cat1}).")
    elif cat1:
        vc = df[cat1].value_counts()
        constats.append(f"🏆 **{vc.index[0]}** est la valeur la plus fréquente de {cat1} ({100 * vc.iloc[0] / vc.sum():.0f} %).")
    manq = df.isna().mean().sort_values(ascending=False)
    if len(manq) and manq.iloc[0] >= 0.2:
        constats.append(f"⚠️ La colonne **{manq.index[0]}** est vide à {100 * manq.iloc[0]:.0f} %.")
    doublons = int(df.duplicated().sum())
    if doublons:
        constats.append(f"🧹 {doublons} ligne(s) en double dans le fichier.")
    if constats:
        with st.container(border=True):
            section("💡 Ce que montrent tes données")
            for c in constats:
                st.markdown(f"- {c}")

    st.write("")
    g1, g2 = st.columns([3, 2])
    with g1:
        with st.container(border=True):
            if datecol:
                t, nom_t = agreger_temps(df, datecol, mesure)
                section(f"Évolution {nom_t} · {mesure if mesure else 'nombre de lignes'}")
                fig = px.bar(t, x="periode", y="valeur", color_discrete_sequence=[BLEU])
                fig.update_xaxes(type="category")
                afficher(style(fig))
            elif cat1:
                section(f"Répartition par {cat1}")
                s = df.groupby(cat1)[mesure].sum() if mesure else df[cat1].value_counts()
                afficher(barres_h(s.sort_values(ascending=False).head(10)))
            elif mesure:
                section(f"Distribution · {mesure}")
                afficher(style(px.histogram(df, x=mesure, nbins=20, color_discrete_sequence=[BLEU])))
            else:
                st.caption("ℹ️ Pas assez de colonnes exploitables pour ce graphique.")
    with g2:
        with st.container(border=True):
            src = cat2 or (cat1 if cat1 and datecol else None)
            if src:
                section(f"Répartition · {src}" + (f" ({mesure})" if mesure else ""))
                s = df.groupby(src)[mesure].sum() if mesure else df[src].value_counts()
                s = s[s > 0].sort_values(ascending=False)
                afficher(donut(s.head(8)))
            elif datecol:
                section("Activité par jour de la semaine")
                s = df[datecol].dropna().dt.dayofweek.value_counts().reindex(range(7), fill_value=0)
                s.index = JOURS
                afficher(style(px.bar(x=s.index, y=s.values, color_discrete_sequence=[VIOLET])))
            else:
                st.caption("ℹ️ Pas de colonne catégorie pour ce graphique.")

    g3, g4 = st.columns(2)
    with g3:
        with st.container(border=True):
            if cat1 and datecol:
                section(f"Top 10 · {cat1}" + (f" ({mesure})" if mesure else " (nombre de lignes)"))
                s = df.groupby(cat1)[mesure].sum() if mesure else df[cat1].value_counts()
                afficher(barres_h(s.sort_values(ascending=False).head(10), VERT))
            elif len(nums) >= 2:
                a = nums[1] if nums[0] == mesure else nums[0]
                section(f"Distribution · {a}")
                afficher(style(px.histogram(df, x=a, nbins=20, color_discrete_sequence=[VERT])))
            else:
                st.caption("ℹ️ Ajoute une colonne date ou catégorie pour voir plus de graphiques.")
    with g4:
        with st.container(border=True):
            if datecol and len(df[datecol].dropna()) >= 20:
                section("Activité par jour de la semaine")
                s = df[datecol].dropna().dt.dayofweek.value_counts().reindex(range(7), fill_value=0)
                s.index = JOURS
                afficher(style(px.bar(x=s.index, y=s.values, color_discrete_sequence=[VIOLET])))
            elif mesure:
                section(f"Distribution · {mesure}")
                fig = px.histogram(df, x=mesure, nbins=20, color_discrete_sequence=[VIOLET])
                fig.add_vline(x=df[mesure].mean(), line_dash="dash", line_color=ORANGE, annotation_text="moyenne")
                afficher(style(fig))
            else:
                st.caption("ℹ️ Pas assez de données pour ce graphique.")

# ============ Détail par colonne ============
with tab2:
    if cats:
        st.markdown("#### 🏷️ Colonnes catégories")
        for i in range(0, min(len(cats), 8), 2):
            cols = st.columns(2)
            for col, c in zip(cols, cats[i:i + 2]):
                with col, st.container(border=True):
                    section(f"{c} · {df[c].nunique()} valeurs")
                    afficher(barres_h(df[c].value_counts().head(10)))
    if nums:
        st.markdown("#### 🔢 Colonnes numériques")
        for i in range(0, min(len(nums), 8), 2):
            cols = st.columns(2)
            for col, c in zip(cols, nums[i:i + 2]):
                with col, st.container(border=True):
                    section(f"{c} · moyenne {fmt(df[c].mean())}")
                    fig = px.histogram(df, x=c, nbins=20, color_discrete_sequence=[BLEU])
                    if df[c].notna().any():
                        fig.add_vline(x=df[c].mean(), line_dash="dash", line_color=ORANGE, annotation_text="moyenne")
                    afficher(style(fig, 280))
    if not cats and not nums:
        st.info("Aucune colonne de type catégorie ou nombre détectée dans ce fichier.")

# ============ Relations ============
with tab3:
    valides = [c for c in nums if df[c].nunique() > 1]
    if len(valides) >= 2:
        with st.container(border=True):
            section("Corrélations entre colonnes numériques")
            corr = df[valides].corr()
            fig = px.imshow(corr, text_auto=".2f", color_continuous_scale="RdBu_r", zmin=-1, zmax=1, aspect="auto")
            afficher(style(fig, max(320, 60 * len(valides))))
            st.caption("Proche de 1 : les deux colonnes augmentent ensemble. Proche de -1 : l'une monte quand l'autre baisse.")
        paires = [(a, b, corr.loc[a, b]) for i, a in enumerate(valides) for b in valides[i + 1:]]
        a, b, r = max(paires, key=lambda p: abs(p[2]))
        with st.container(border=True):
            section(f"Lien le plus fort : {a} et {b} (corrélation {r:.2f})")
            afficher(style(px.scatter(df, x=a, y=b, color_discrete_sequence=[VIOLET], opacity=0.7)))
    if mesure and cats:
        for c in [c for c in cats if 2 <= df[c].nunique() <= 15][:3]:
            with st.container(border=True):
                section(f"Moyenne de {mesure} par {c}")
                g = df.groupby(c)[mesure].mean().sort_values(ascending=False)
                afficher(barres_h(g.head(12), CYAN))
    if len(valides) < 2 and not (mesure and cats):
        st.info("Il faut au moins deux colonnes numériques, ou un nombre et une catégorie, pour voir des relations.")

# ============ Qualité ============
with tab4:
    q1, q2, q3 = st.columns(3)
    kpi(q1, "🧾", "Lignes × colonnes", f"{len(df_all)} × {len(utiles)}", "après nettoyage", BLEU)
    kpi(q2, "🧩", "Cases vides", f"{100 * df_all.isna().mean().mean():.1f} %", "moyenne sur toutes les colonnes", ORANGE)
    kpi(q3, "🧹", "Lignes en double", str(int(df_all.duplicated().sum())), "à vérifier", ROUGE)
    st.write("")
    resume = pd.DataFrame({
        "Colonne": utiles,
        "Type détecté": [TYPES_LIBELLES[types[c]] for c in utiles],
        "Valeurs manquantes": [int(df_all[c].isna().sum()) for c in utiles],
        "% manquant": [round(100 * df_all[c].isna().mean(), 1) for c in utiles],
        "Valeurs uniques": [int(df_all[c].nunique()) for c in utiles],
    })
    with st.container(border=True):
        section("Colonnes détectées")
        st.dataframe(resume, hide_index=True, width="stretch")
    manquantes = resume[resume["% manquant"] > 0].sort_values("% manquant", ascending=True)
    if len(manquantes):
        with st.container(border=True):
            section("Valeurs manquantes par colonne (%)")
            afficher(barres_h(manquantes.set_index("Colonne")["% manquant"], ROUGE))

# ============ Données ============
with tab5:
    recherche = st.text_input("🔍 Rechercher dans les données", placeholder="Un nom, une valeur...")
    aff = df.copy()
    if recherche:
        masque = aff.astype(str).apply(lambda c: c.str.contains(recherche, case=False, na=False)).any(axis=1)
        aff = aff[masque]
    for c in [c for c, t in types.items() if t == "date"]:
        aff[c] = aff[c].dt.date
    st.dataframe(aff, hide_index=True, width="stretch", height=420)
    st.caption(f"{len(aff)} ligne(s) affichée(s)")
    st.download_button("⬇️ Télécharger les données nettoyées (CSV)",
                       aff.to_csv(index=False).encode("utf-8-sig"), "donnees_nettoyees.csv", "text/csv")
