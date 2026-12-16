"""
Dashboard BI pour associations (version sécurisée).
Secrets requis : DB_URL et APP_PASSWORD
"""
import pandas as pd
import psycopg
import streamlit as st
from psycopg.conninfo import conninfo_to_dict

st.set_page_config(page_title="Dashboard Associations", page_icon="📊", layout="wide")


def verifier_acces():
    """Demande le mot de passe d'accès (une seule fois par session)."""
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
        return pd.DataFrame(cur.fetchall(), columns=cols)


# --- Choix de l'association ---
assos = query("SELECT id_association, nom FROM association ORDER BY nom")
if assos.empty:
    st.info("Aucune association pour l'instant. Va dans la page « Importer » pour ajouter tes données.")
    st.stop()

nom = st.sidebar.selectbox("Association", assos["nom"])
id_a = int(assos.loc[assos["nom"] == nom, "id_association"].iloc[0])

st.title(f"📊 {nom}")

# --- KPI ---
actifs = query("SELECT COUNT(*) AS n FROM membre WHERE id_association=%s AND statut='actif'", (id_a,)).iloc[0, 0]
total = query("SELECT COUNT(*) AS n FROM membre WHERE id_association=%s", (id_a,)).iloc[0, 0]
coti = query("""SELECT COALESCE(SUM(c.montant_paye),0) AS paye, COALESCE(SUM(c.montant_du),0) AS du
                FROM cotisation c JOIN membre m USING (id_membre)
                WHERE m.id_association=%s""", (id_a,)).iloc[0]
solde = query("""SELECT COALESCE(SUM(CASE WHEN type='recette' THEN montant ELSE -montant END),0) AS s
                 FROM transaction_financiere WHERE id_association=%s""", (id_a,)).iloc[0, 0]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Membres actifs", int(actifs), f"sur {int(total)} au total", delta_color="off")
c2.metric("Taux de cotisation", f"{100 * coti['paye'] / coti['du']:.0f} %" if coti["du"] else "—")
c3.metric("Cotisations encaissées", f"{float(coti['paye']):,.0f} DT")
c4.metric("Solde", f"{float(solde):,.0f} DT")

st.divider()

# --- Membres & cotisations ---
g1, g2 = st.columns(2)

with g1:
    st.subheader("Nouveaux membres par mois")
    df = query("""SELECT DATE_TRUNC('month', date_adhesion)::date AS mois, COUNT(*) AS nouveaux
                  FROM membre WHERE id_association=%s GROUP BY mois ORDER BY mois""", (id_a,))
    st.bar_chart(df, x="mois", y="nouveaux")

with g2:
    st.subheader("Cotisations payées vs dues (par année)")
    df = query("""SELECT c.annee::text AS annee,
                         SUM(c.montant_paye) AS payé, SUM(c.montant_du) AS dû
                  FROM cotisation c JOIN membre m USING (id_membre)
                  WHERE m.id_association=%s GROUP BY c.annee ORDER BY c.annee""", (id_a,))
    df[["payé", "dû"]] = df[["payé", "dû"]].astype(float)
    st.bar_chart(df.set_index("annee"))

# --- Événements & finances ---
g3, g4 = st.columns(2)

with g3:
    st.subheader("Participation par événement")
    df = query("""SELECT e.titre, COUNT(*) FILTER (WHERE p.present) AS présents
                  FROM evenement e LEFT JOIN participation p USING (id_evenement)
                  WHERE e.id_association=%s GROUP BY e.titre, e.date_evenement
                  ORDER BY e.date_evenement""", (id_a,))
    if df.empty:
        st.caption("Aucun événement enregistré.")
    else:
        st.bar_chart(df, x="titre", y="présents")

with g4:
    st.subheader("Solde mensuel (recettes - dépenses)")
    df = query("""SELECT DATE_TRUNC('month', date_transaction)::date AS mois,
                         SUM(CASE WHEN type='recette' THEN montant ELSE -montant END) AS solde
                  FROM transaction_financiere WHERE id_association=%s
                  GROUP BY mois ORDER BY mois""", (id_a,))
    if df.empty:
        st.caption("Aucune transaction enregistrée.")
    else:
        df["solde"] = df["solde"].astype(float)
        st.line_chart(df, x="mois", y="solde")

# --- Impayés ---
st.subheader("⚠️ Cotisations impayées")
df = query("""SELECT m.nom, m.prenom, m.email, c.annee,
                     c.montant_du - c.montant_paye AS reste_à_payer
              FROM cotisation c JOIN membre m USING (id_membre)
              WHERE m.id_association=%s AND c.montant_paye < c.montant_du AND m.statut='actif'
              ORDER BY c.annee DESC, reste_à_payer DESC""", (id_a,))
st.dataframe(df, hide_index=True, width="stretch")
