"""
Page d'import Excel flexible (App de Barhoum).
Accepte n'importe quel fichier Excel : seules les colonnes trouvées sont utilisées.
Secrets requis : DB_URL et APP_PASSWORD
"""
import re
import unicodedata
from datetime import date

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

# --- HELPERS START ---
CHAMPS = ["nom", "prenom", "email", "telephone", "role", "date_adhesion", "statut"]
LIBELLES = {
    "nom": "Nom (obligatoire)", "prenom": "Prénom", "email": "Email",
    "telephone": "Téléphone", "role": "Rôle",
    "date_adhesion": "Date d'adhésion", "statut": "Statut",
}
ALIAS = {
    "nom": ["nom", "nomdefamille", "nomfamille", "lastname", "surname", "name", "famille"],
    "prenom": ["prenom", "prenoms", "firstname", "givenname"],
    "email": ["email", "mail", "courriel", "adressemail", "adresseemail", "emailadresse"],
    "telephone": ["telephone", "tel", "phone", "mobile", "gsm", "numtel", "numerotelephone", "numero"],
    "role": ["role", "poste", "fonction", "titre"],
    "date_adhesion": ["dateadhesion", "datedadhesion", "adhesion", "dateinscription", "inscription", "date"],
    "statut": ["statut", "status", "etat"],
}
COL_COTIS_OBLIGATOIRES = ["email", "annee", "montant_du"]
COL_COTIS = ["email", "annee", "montant_du", "montant_paye", "date_paiement"]


def norm(s):
    """Minuscules, sans accents, sans espaces ni ponctuation."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def deviner(colonnes):
    """Associe chaque champ à la colonne du fichier qui lui ressemble."""
    choix, utilisees = {}, set()
    for champ in CHAMPS:
        choix[champ] = None
        for c in colonnes:
            if c not in utilisees and norm(c) in ALIAS[champ]:
                choix[champ] = c
                utilisees.add(c)
                break
    return choix


def txt(x):
    if pd.isna(x):
        return None
    s = str(x).strip()
    return s or None


def tel(x):
    if pd.isna(x):
        return None
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    s = str(x).strip()
    return s or None


def to_date(x):
    if pd.isna(x):
        return None
    if isinstance(x, str):
        x = x.strip()
        iso = re.match(r"^\d{4}-\d{2}-\d{2}", x) is not None
        d = pd.to_datetime(x, errors="coerce", dayfirst=not iso)
    else:
        d = pd.to_datetime(x, errors="coerce")
    return None if pd.isna(d) else d.date()


def statut_norm(x):
    s = norm(x) if not pd.isna(x) else ""
    return "inactif" if s in ("inactif", "inactive", "non", "ancien", "parti", "demissionnaire") else "actif"


def minuscule(e):
    return e.lower() if isinstance(e, str) and e else None


def cle_nom(nom, prenom):
    return norm(nom or "") + "|" + norm(prenom or "")


def nettoyer_membres(df, mapping):
    """Retourne (membres propres, nb lignes rejetées, nb dates remplacées par aujourd'hui)."""
    m = pd.DataFrame({c: (df[mapping[c]] if mapping.get(c) else None) for c in CHAMPS}, index=df.index)
    m["nom"] = m["nom"].map(txt)
    m["prenom"] = m["prenom"].map(txt)
    m["email"] = m["email"].map(txt).map(minuscule)
    m["telephone"] = m["telephone"].map(tel)
    m["role"] = m["role"].map(txt).map(lambda r: "membre" if pd.isna(r) else r)
    m["statut"] = m["statut"].map(statut_norm)
    dates = m["date_adhesion"].map(to_date)
    nb_dates_defaut = int(dates.isna().sum())
    m["date_adhesion"] = dates.map(lambda d: date.today() if pd.isna(d) else d)
    sans_nom = m["nom"].isna() & m["prenom"].notna()
    m.loc[sans_nom, "nom"] = m.loc[sans_nom, "prenom"]
    m.loc[sans_nom, "prenom"] = None
    valide = m["nom"].notna()
    m = m.astype(object).where(m.notna(), None)  # les cases vides deviennent None
    return m[valide], int((~valide).sum()), nb_dates_defaut
# --- HELPERS END ---


st.title("📥 Importer les données d'une association")
st.caption("Dépose n'importe quel fichier Excel : l'app reconnaît les colonnes toute seule. "
           "Seul le nom est obligatoire.")

# --- Choix de l'association ---
with psycopg.connect(**DB) as conn, conn.cursor() as cur:
    cur.execute("SELECT id_association, nom FROM association ORDER BY nom")
    existantes = {nom: id_a for id_a, nom in cur.fetchall()}

NOUVELLE = "➕ Nouvelle association"
choix = st.selectbox("Association", [NOUVELLE] + list(existantes))
nom_asso = st.text_input("Nom de la nouvelle association").strip() if choix == NOUVELLE else choix

fichier = st.file_uploader("Fichier Excel (.xlsx)", type=["xlsx"])
if not fichier or not nom_asso:
    st.info("Choisis une association et dépose ton fichier Excel pour commencer.")
    st.stop()

try:
    feuilles = pd.read_excel(fichier, sheet_name=None)
except Exception:
    st.error("Impossible de lire ce fichier. Vérifie que c'est bien un fichier Excel (.xlsx).")
    st.stop()

# --- Choix de la feuille des membres ---
noms_feuilles = list(feuilles)
defaut = noms_feuilles.index("Membres") if "Membres" in noms_feuilles else 0
if len(noms_feuilles) > 1:
    feuille = st.selectbox("Feuille contenant les membres", noms_feuilles, index=defaut)
else:
    feuille = noms_feuilles[0]

df = feuilles[feuille].dropna(how="all").dropna(axis=1, how="all")
if df.empty:
    st.error("Cette feuille est vide.")
    st.stop()
df.columns = [str(c).strip() for c in df.columns]
colonnes = list(df.columns)

# --- Association des colonnes ---
devine = deviner(colonnes)
AUCUNE = "(aucune)"
with st.expander("🔗 Associer les colonnes de ton fichier", expanded=not devine["nom"]):
    st.caption("L'app a deviné les colonnes. Corrige si besoin.")
    cols = st.columns(4)
    mapping = {}
    for i, champ in enumerate(CHAMPS):
        options = [AUCUNE] + colonnes
        idx = options.index(devine[champ]) if devine[champ] else 0
        c = cols[i % 4].selectbox(LIBELLES[champ], options, index=idx,
                                  key=f"map_{champ}_{fichier.name}_{feuille}")
        mapping[champ] = None if c == AUCUNE else c

if not mapping["nom"]:
    st.error("Choisis au moins la colonne qui contient les noms (dans « Associer les colonnes »).")
    st.stop()

manquants = [LIBELLES[c].replace(" (obligatoire)", "") for c in CHAMPS if not mapping[c]]
if manquants:
    st.info("Colonnes non trouvées : " + ", ".join(manquants) + ". "
            "Valeurs par défaut : rôle « membre », statut « actif », date d'adhésion = aujourd'hui.")

membres, nb_rejetes, nb_dates_defaut = nettoyer_membres(df, mapping)
if membres.empty:
    st.error("Aucun membre trouvé : la colonne des noms est vide.")
    st.stop()

st.subheader(f"Aperçu : {len(membres)} membres")
st.dataframe(membres, hide_index=True, width="stretch")
if nb_rejetes:
    st.warning(f"{nb_rejetes} ligne(s) ignorée(s) car sans nom.")
if nb_dates_defaut and mapping["date_adhesion"]:
    st.warning(f"{nb_dates_defaut} date(s) d'adhésion illisible(s) ou vide(s) : remplacée(s) par aujourd'hui.")

# --- Cotisations (facultatif) ---
cotis = None
if "Cotisations" in feuilles and feuille != "Cotisations":
    c = feuilles["Cotisations"].dropna(how="all").copy()
    c.columns = [str(x).strip().lower() for x in c.columns]
    absentes = [x for x in COL_COTIS_OBLIGATOIRES if x not in c.columns]
    if absentes:
        st.warning("Feuille « Cotisations » ignorée : colonnes manquantes → " + ", ".join(absentes))
    else:
        for x in COL_COTIS:
            if x not in c.columns:
                c[x] = None
        cotis = c[COL_COTIS].copy()
        cotis["email"] = cotis["email"].map(txt).map(minuscule)
        cotis = cotis.astype(object).where(cotis.notna(), None)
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

        cur.execute("SELECT id_membre, lower(email), nom, prenom FROM membre WHERE id_association=%s", (id_a,))
        ids_email, ids_nom = {}, set()
        for id_m, email, nom_m, prenom_m in cur.fetchall():
            if email:
                ids_email[email] = id_m
            ids_nom.add(cle_nom(nom_m, prenom_m))

        for r in membres.itertuples(index=False):
            doublon = (r.email in ids_email) if r.email else (cle_nom(r.nom, r.prenom) in ids_nom)
            if doublon:
                nb_doublons += 1
                continue
            cur.execute(
                """INSERT INTO membre (id_association, nom, prenom, email, telephone,
                   role, date_adhesion, statut)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id_membre""",
                (id_a, r.nom, r.prenom or "", r.email, r.telephone, r.role, r.date_adhesion, r.statut))
            id_m = cur.fetchone()[0]
            if r.email:
                ids_email[r.email] = id_m
            ids_nom.add(cle_nom(r.nom, r.prenom))
            nb_m += 1

        if cotis is not None:
            for r in cotis.itertuples(index=False):
                id_m = ids_email.get(r.email) if r.email else None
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
    msg = f"Import terminé : {nb_m} membres ajoutés, {nb_doublons} déjà existants (ignorés)"
    if cotis is not None:
        msg += f", {nb_c} cotisations enregistrées, {nb_c_ignorees} ignorées (email inconnu ou données manquantes)"
    st.success(msg + ".")
    st.balloons()
