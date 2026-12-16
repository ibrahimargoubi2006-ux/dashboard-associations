"""
Page d'import Excel (version sécurisée).
Secrets requis : DB_URL et APP_PASSWORD
"""
import pandas as pd
import psycopg
import streamlit as st
from psycopg.conninfo import conninfo_to_dict

st.set_page_config(page_title="Importer · App de Barhoum", page_icon="📥", layout="wide")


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

DB = conninfo_to_dict(st.secrets["DB_URL"])

COL_MEMBRES = ["nom", "prenom", "email", "telephone", "role", "date_adhesion", "statut"]
COL_COTIS = ["email", "annee", "montant_du", "montant_paye", "date_paiement"]

st.title("📥 Importer les données d'une association")


def val(x):
    return None if pd.isna(x) else x


def to_date(x):
    d = pd.to_datetime(x, errors="coerce")
    return None if pd.isna(d) else d.date()


def lire(feuilles, nom, colonnes):
    """Retourne le DataFrame nettoyé d'une feuille, ou None si absente."""
    if nom not in feuilles:
        return None
    df = feuilles[nom].copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    manquantes = [c for c in colonnes if c not in df.columns]
    if manquantes:
        st.error(f"Feuille « {nom} » : colonnes manquantes : {', '.join(manquantes)}")
        st.stop()
    return df[colonnes].dropna(how="all")


# --- Choix de l'association ---
with psycopg.connect(**DB) as conn, conn.cursor() as cur:
    cur.execute("SELECT id_association, nom FROM association ORDER BY nom")
    existantes = {nom: id_a for id_a, nom in cur.fetchall()}

NOUVELLE = "➕ Nouvelle association"
choix = st.selectbox("Association", [NOUVELLE] + list(existantes))
nom_asso = st.text_input("Nom de la nouvelle association").strip() if choix == NOUVELLE else choix

fichier = st.file_uploader("Fichier Excel (.xlsx) rempli avec le modèle", type=["xlsx"])
if not fichier or not nom_asso:
    st.info("Choisis une association et dépose ton fichier Excel pour commencer.")
    st.stop()

feuilles = pd.read_excel(fichier, sheet_name=None)
membres = lire(feuilles, "Membres", COL_MEMBRES)
cotis = lire(feuilles, "Cotisations", COL_COTIS)
if membres is None:
    st.error("La feuille « Membres » est introuvable. Utilise le modèle fourni.")
    st.stop()

# --- Validation des membres ---
membres["email"] = membres["email"].astype(str).str.strip().str.lower()
membres["date_adhesion"] = membres["date_adhesion"].apply(to_date)
valide = (membres["nom"].notna() & membres["prenom"].notna()
          & membres["date_adhesion"].notna() & (membres["email"] != "nan"))
rejetes = membres[~valide]
membres = membres[valide]

st.subheader(f"Aperçu : {len(membres)} membres valides")
st.dataframe(membres, hide_index=True, width="stretch")
if len(rejetes):
    st.warning(f"{len(rejetes)} ligne(s) ignorée(s) : nom, prénom, email ou date d'adhésion manquant/invalide.")
    st.dataframe(rejetes, hide_index=True, width="stretch")

if cotis is not None:
    cotis["email"] = cotis["email"].astype(str).str.strip().str.lower()
    st.subheader(f"Aperçu : {len(cotis)} cotisations")
    st.dataframe(cotis, hide_index=True, width="stretch")

# --- Import ---
if st.button("✅ Importer dans la base", type="primary"):
    nb_m = nb_doublons = nb_c = nb_c_ignorees = 0
    with psycopg.connect(**DB) as conn, conn.cursor() as cur:
        if choix == NOUVELLE:
            cur.execute("INSERT INTO association (nom, date_creation) VALUES (%s, CURRENT_DATE) "
                        "RETURNING id_association", (nom_asso,))
            id_a = cur.fetchone()[0]
        else:
            id_a = existantes[choix]

        cur.execute("SELECT lower(email), id_membre FROM membre "
                    "WHERE id_association=%s AND email IS NOT NULL", (id_a,))
        ids = dict(cur.fetchall())

        for r in membres.itertuples(index=False):
            if r.email in ids:
                nb_doublons += 1
                continue
            statut = str(r.statut).strip().lower()
            statut = statut if statut in ("actif", "inactif") else "actif"
            cur.execute(
                """INSERT INTO membre (id_association, nom, prenom, email, telephone,
                   role, date_adhesion, statut)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id_membre""",
                (id_a, str(r.nom).strip(), str(r.prenom).strip(), r.email,
                 None if pd.isna(r.telephone) else str(r.telephone),
                 val(r.role) or "membre", r.date_adhesion, statut))
            ids[r.email] = cur.fetchone()[0]
            nb_m += 1

        if cotis is not None:
            for r in cotis.itertuples(index=False):
                id_m = ids.get(r.email)
                if id_m is None or pd.isna(r.annee) or pd.isna(r.montant_du):
                    nb_c_ignorees += 1
                    continue
                cur.execute(
                    """INSERT INTO cotisation (id_membre, annee, montant_du, montant_paye, date_paiement)
                       VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT (id_membre, annee) DO UPDATE SET
                         montant_du = EXCLUDED.montant_du,
                         montant_paye = EXCLUDED.montant_paye,
                         date_paiement = EXCLUDED.date_paiement""",
                    (id_m, int(r.annee), float(r.montant_du),
                     0 if pd.isna(r.montant_paye) else float(r.montant_paye),
                     to_date(r.date_paiement)))
                nb_c += 1

    st.cache_data.clear()
    st.success(f"Import terminé : {nb_m} membres ajoutés, {nb_doublons} déjà existants (ignorés), "
               f"{nb_c} cotisations enregistrées, {nb_c_ignorees} ignorées (email inconnu ou données manquantes).")
    st.balloons()
