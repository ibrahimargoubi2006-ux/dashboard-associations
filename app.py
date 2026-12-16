"""
Dashboard BI pour associations - version décorée.
Secrets requis : DB_URL et APP_PASSWORD
"""
import html
from datetime import date
from decimal import Decimal

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import psycopg
import streamlit as st
from psycopg.conninfo import conninfo_to_dict

st.set_page_config(page_title="Dashboard Associations", page_icon="📊", layout="wide")

# --- Palette ---
BLEU, VERT, ORANGE, ROUGE, GRIS = "#4F46E5", "#10B981", "#F59E0B", "#EF4444", "#94A3B8"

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

.kpi {
    background: #fff; border-radius: 16px; padding: 18px 20px;
    box-shadow: 0 2px 14px rgba(15, 23, 42, 0.07); height: 100%;
}
.kpi-ico {
    width: 40px; height: 40px; border-radius: 12px; display: flex;
    align-items: center; justify-content: center; font-size: 1.3rem; margin-bottom: 10px;
}
.kpi-titre { color: #64748B; font-size: 0.82rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; }
.kpi-val   { color: #0F172A; font-size: 2rem; font-weight: 800; line-height: 1.2; }
.kpi-sous  { color: #94A3B8; font-size: 0.82rem; margin-top: 2px; }

.titre-section { color: #1E293B; font-weight: 700; font-size: 1.05rem; margin: 4px 0 6px 0; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# --- Accès protégé ---
def verifier_acces():
    if st.session_state.get("acces"):
        return
    st.title("🔒 Accès protégé")
    mdp = st.text_input("Mot de passe d'accès", type="password")
    if mdp and mdp == st.secrets["APP_PASSWORD"]:
        st.session_state["acces"] = True
        st.rerun()
    elif mdp:
        st.error("Mot de passe incorrect")
    st.stop()


verifier_acces()

DB = conninfo_to_dict(st.secrets["DB_URL"])


@st.cache_data(ttl=60)
def query(sql, params=()):
    with psycopg.connect(**DB) as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        cols = [c.name for c in cur.description]
        rows = cur.fetchall()
    df = pd.DataFrame(rows, columns=cols)
    for c in df.columns:
        if df[c].map(lambda v: isinstance(v, Decimal)).any():
            df[c] = df[c].astype(float)
    return df


# --- Outils d'affichage ---
def kpi(col, icone, titre, valeur, sous, couleur):
    col.markdown(
        f'<div class="kpi" style="border-top:4px solid {couleur}">'
        f'<div class="kpi-ico" style="background:{couleur}1A;color:{couleur}">{icone}</div>'
        f'<div class="kpi-titre">{titre}</div>'
        f'<div class="kpi-val">{valeur}</div>'
        f'<div class="kpi-sous">{sous}</div></div>',
        unsafe_allow_html=True,
    )


def style(fig, hauteur=320):
    fig.update_layout(
        height=hauteur, margin=dict(l=10, r=10, t=10, b=10),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter", color="#334155"),
        legend=dict(orientation="h", y=-0.15, x=0.5, xanchor="center"),
    )
    fig.update_xaxes(showgrid=False, title=None)
    fig.update_yaxes(gridcolor="#E2E8F0", title=None)
    return fig


def afficher(fig):
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def section(titre):
    st.markdown(f'<div class="titre-section">{titre}</div>', unsafe_allow_html=True)


def vide(message):
    st.caption(f"ℹ️ {message}")


# --- Choix de l'association ---
assos = query("SELECT id_association, nom FROM association ORDER BY nom")
if assos.empty:
    st.info("Aucune association pour l'instant. Va dans la page « Importer » pour ajouter tes données.")
    st.stop()

st.sidebar.markdown("### 📊 Associations BI")
nom = st.sidebar.selectbox("Association", assos["nom"])
id_a = int(assos.loc[assos["nom"] == nom, "id_association"].iloc[0])
st.sidebar.caption("Les données se rafraîchissent toutes les minutes.")

st.markdown(
    f'<div class="banniere"><div class="b-titre">📊 {html.escape(nom)}</div>'
    f'<div class="b-sous">Tableau de bord · mis à jour le {date.today():%d/%m/%Y}</div></div>',
    unsafe_allow_html=True,
)

# --- Données de base ---
actifs = int(query("SELECT COUNT(*) AS n FROM membre WHERE id_association=%s AND statut='actif'", (id_a,)).iloc[0, 0])
total = int(query("SELECT COUNT(*) AS n FROM membre WHERE id_association=%s", (id_a,)).iloc[0, 0])
coti = query("""SELECT COALESCE(SUM(c.montant_paye),0) AS paye, COALESCE(SUM(c.montant_du),0) AS du
                FROM cotisation c JOIN membre m USING (id_membre)
                WHERE m.id_association=%s""", (id_a,)).iloc[0]
solde = float(query("""SELECT COALESCE(SUM(CASE WHEN type='recette' THEN montant ELSE -montant END),0) AS s
                       FROM transaction_financiere WHERE id_association=%s""", (id_a,)).iloc[0, 0])

paye, du = float(coti["paye"]), float(coti["du"])
taux = 100 * paye / du if du else 0
couleur_taux = VERT if taux >= 75 else ORANGE if taux >= 50 else ROUGE

# --- Onglets ---
tab1, tab2, tab3 = st.tabs(["📈 Vue d'ensemble", "👥 Membres", "💰 Finances & événements"])

# ============ Vue d'ensemble ============
with tab1:
    c1, c2, c3, c4 = st.columns(4)
    kpi(c1, "👥", "Membres actifs", actifs, f"sur {total} membres au total", BLEU)
    kpi(c2, "🎯", "Taux de cotisation", f"{taux:.0f} %" if du else "—", "payé / dû", couleur_taux)
    kpi(c3, "💵", "Cotisations encaissées", f"{paye:,.0f} DT", f"reste {max(du - paye, 0):,.0f} DT à encaisser", VERT)
    kpi(c4, "🏦", "Solde", f"{solde:,.0f} DT", "recettes - dépenses", VERT if solde >= 0 else ROUGE)

    st.write("")
    g1, g2 = st.columns([3, 2])

    with g1:
        with st.container(border=True):
            section("Nouveaux membres par mois")
            df = query("""SELECT DATE_TRUNC('month', date_adhesion)::date AS mois, COUNT(*) AS nouveaux
                          FROM membre WHERE id_association=%s GROUP BY mois ORDER BY mois""", (id_a,))
            if df.empty:
                vide("Aucun membre enregistré.")
            else:
                fig = px.bar(df, x="mois", y="nouveaux", color_discrete_sequence=[BLEU])
                afficher(style(fig))

    with g2:
        with st.container(border=True):
            section("État des cotisations")
            df = query("""SELECT CASE WHEN c.montant_paye >= c.montant_du THEN 'Payée'
                                      WHEN c.montant_paye > 0 THEN 'Partielle'
                                      ELSE 'Impayée' END AS etat, COUNT(*) AS n
                          FROM cotisation c JOIN membre m USING (id_membre)
                          WHERE m.id_association=%s GROUP BY etat""", (id_a,))
            if df.empty:
                vide("Aucune cotisation enregistrée.")
            else:
                fig = px.pie(df, names="etat", values="n", hole=0.6, color="etat",
                             color_discrete_map={"Payée": VERT, "Partielle": ORANGE, "Impayée": ROUGE})
                fig.update_traces(textinfo="percent+value")
                afficher(style(fig))

    with st.container(border=True):
        section("Cotisations payées vs dues (par année)")
        df = query("""SELECT c.annee::text AS annee, SUM(c.montant_paye) AS payé, SUM(c.montant_du) AS dû
                      FROM cotisation c JOIN membre m USING (id_membre)
                      WHERE m.id_association=%s GROUP BY c.annee ORDER BY c.annee""", (id_a,))
        if df.empty:
            vide("Aucune cotisation enregistrée.")
        else:
            fig = go.Figure()
            fig.add_bar(x=df["annee"], y=df["dû"], name="Dû", marker_color=GRIS)
            fig.add_bar(x=df["annee"], y=df["payé"], name="Payé", marker_color=VERT)
            fig.update_layout(barmode="group")
            afficher(style(fig, 280))

# ============ Membres ============
with tab2:
    m1, m2 = st.columns([2, 3])

    with m1:
        with st.container(border=True):
            section("Actifs vs inactifs")
            df = query("""SELECT statut, COUNT(*) AS n FROM membre
                          WHERE id_association=%s GROUP BY statut""", (id_a,))
            if df.empty:
                vide("Aucun membre enregistré.")
            else:
                fig = px.pie(df, names="statut", values="n", hole=0.6, color="statut",
                             color_discrete_map={"actif": VERT, "inactif": GRIS})
                fig.update_traces(textinfo="percent+value")
                afficher(style(fig))

    with m2:
        with st.container(border=True):
            section("⚠️ Cotisations impayées (membres actifs)")
            df = query("""SELECT m.nom, m.prenom, m.email, c.annee,
                                 c.montant_du - c.montant_paye AS reste
                          FROM cotisation c JOIN membre m USING (id_membre)
                          WHERE m.id_association=%s AND c.montant_paye < c.montant_du AND m.statut='actif'
                          ORDER BY c.annee DESC, reste DESC""", (id_a,))
            if df.empty:
                st.success("Aucune cotisation impayée 🎉")
            else:
                df = df.rename(columns={"nom": "Nom", "prenom": "Prénom", "email": "Email",
                                        "annee": "Année", "reste": "Reste à payer"})
                st.dataframe(df, hide_index=True, width="stretch", height=280,
                             column_config={"Reste à payer": st.column_config.NumberColumn(format="%.0f DT"),
                                            "Année": st.column_config.NumberColumn(format="%d")})

    with st.container(border=True):
        section("Liste des membres")
        recherche = st.text_input("🔍 Rechercher un membre", placeholder="Nom, prénom, email, rôle...")
        df = query("""SELECT nom, prenom, email, role, date_adhesion, statut
                      FROM membre WHERE id_association=%s ORDER BY nom, prenom""", (id_a,))
        if recherche:
            masque = df.astype(str).apply(lambda c: c.str.contains(recherche, case=False, na=False)).any(axis=1)
            df = df[masque]
        df = df.rename(columns={"nom": "Nom", "prenom": "Prénom", "email": "Email", "role": "Rôle",
                                "date_adhesion": "Adhésion", "statut": "Statut"})
        st.dataframe(df, hide_index=True, width="stretch", height=320)
        st.caption(f"{len(df)} membre(s) affiché(s)")

# ============ Finances & événements ============
with tab3:
    f1, f2 = st.columns([3, 2])

    with f1:
        with st.container(border=True):
            section("Recettes et dépenses par mois")
            df = query("""SELECT DATE_TRUNC('month', date_transaction)::date AS mois,
                                 COALESCE(SUM(montant) FILTER (WHERE type='recette'), 0) AS recettes,
                                 COALESCE(SUM(montant) FILTER (WHERE type='depense'), 0) AS depenses
                          FROM transaction_financiere WHERE id_association=%s
                          GROUP BY mois ORDER BY mois""", (id_a,))
            if df.empty:
                vide("Aucune transaction enregistrée.")
            else:
                fig = go.Figure()
                fig.add_bar(x=df["mois"], y=df["recettes"], name="Recettes", marker_color=VERT)
                fig.add_bar(x=df["mois"], y=df["depenses"], name="Dépenses", marker_color=ROUGE)
                fig.update_layout(barmode="group")
                afficher(style(fig))

    with f2:
        with st.container(border=True):
            section("Dépenses par catégorie")
            df = query("""SELECT COALESCE(categorie, 'Autre') AS categorie, SUM(montant) AS total
                          FROM transaction_financiere
                          WHERE id_association=%s AND type='depense'
                          GROUP BY 1 ORDER BY total DESC""", (id_a,))
            if df.empty:
                vide("Aucune dépense enregistrée.")
            else:
                fig = px.pie(df, names="categorie", values="total", hole=0.6,
                             color_discrete_sequence=[BLEU, "#06B6D4", ORANGE, ROUGE, VERT, GRIS])
                afficher(style(fig))

    with st.container(border=True):
        section("Participation par événement")
        df = query("""SELECT e.titre, COUNT(*) FILTER (WHERE p.present) AS presents
                      FROM evenement e LEFT JOIN participation p USING (id_evenement)
                      WHERE e.id_association=%s GROUP BY e.id_evenement, e.titre, e.date_evenement
                      ORDER BY e.date_evenement""", (id_a,))
        if df.empty:
            vide("Aucun événement enregistré.")
        else:
            fig = px.bar(df, x="presents", y="titre", orientation="h", color_discrete_sequence=[BLEU])
            fig.update_yaxes(autorange="reversed")
            afficher(style(fig, max(260, 40 * len(df))))
