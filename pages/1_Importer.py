"""
Page d'import (App de Barhoum) : accepte les fichiers tels quels.
Formats : .xlsx, .xlsm, .xls, .csv. Colonnes reconnues automatiquement.
Secrets requis : DB_URL et APP_PASSWORD
"""
import io
import numbers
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
    "nom": "Nom", "prenom": "Prénom", "email": "Email",
    "telephone": "Téléphone", "role": "Rôle",
    "date_adhesion": "Date d'adhésion", "statut": "Statut",
}
ALIAS = {
    "nom": ["nom", "nomdefamille", "nomfamille", "lastname", "surname", "name", "famille",
            "nomprenom", "nometprenom", "nomcomplet", "fullname", "membre", "adherent",
            "participant", "etudiant"],
    "prenom": ["prenom", "prenoms", "firstname", "givenname"],
    "email": ["email", "emailaddress", "mail", "courriel", "adressemail", "adresseemail", "emailadresse"],
    "telephone": ["telephone", "tel", "phone", "mobile", "gsm", "portable", "numtel",
                  "numerotelephone", "numerodetelephone", "numero", "contact"],
    "role": ["role", "poste", "fonction", "titre"],
    "date_adhesion": ["dateadhesion", "datedadhesion", "adhesion", "dateinscription",
                      "datedinscription", "inscription", "datedentree", "date"],
    "statut": ["statut", "status", "etat", "situation"],
}
TOUS_ALIAS = {a for liste in ALIAS.values() for a in liste}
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
    if isinstance(x, numbers.Real) and not isinstance(x, bool):
        # numéro de série Excel (ex. 46000)
        if not 20000 < x < 80000:
            return None
        d = pd.Timestamp("1899-12-30") + pd.to_timedelta(float(x), unit="D")
    elif isinstance(x, str):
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


def lire_fichier(fichier):
    """Lit un fichier Excel ou CSV : retourne {nom de feuille: tableau brut sans en-tête}."""
    nom = fichier.name.lower()
    if nom.endswith(".csv"):
        brut = fichier.getvalue()
        texte = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texte = brut.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        df = pd.read_csv(io.StringIO(texte), sep=None, engine="python", header=None, dtype=object)
        return {"Feuille 1": df}
    return pd.read_excel(fichier, sheet_name=None, header=None, dtype=object)


def trouver_entete(brut):
    """Cherche la ligne d'en-têtes (parmi les 15 premières lignes) : celle qui contient le plus de colonnes connues."""
    meilleur, score_max = 0, -1
    for i in range(min(15, len(brut))):
        score = sum(1 for v in brut.iloc[i] if not pd.isna(v) and norm(v) in TOUS_ALIAS)
        if score > score_max:
            meilleur, score_max = i, score
    return meilleur, max(score_max, 0)


def preparer(brut):
    """Retourne (tableau avec en-têtes, score) ou (None, 0) si la feuille est vide."""
    brut = brut.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    if brut.empty:
        return None, 0
    i, score = trouver_entete(brut)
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
    return df.dropna(how="all"), score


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
st.caption("Dépose ton fichier tel quel (Excel ou CSV) : l'app reconnaît les colonnes toute seule.")

# --- Choix de l'association ---
with psycopg.connect(**DB) as conn, conn.cursor() as cur:
    cur.execute("SELECT id_association, nom FROM association ORDER BY nom")
    existantes = {nom: id_a for id_a, nom in cur.fetchall()}

NOUVELLE = "➕ Nouvelle association"
choix = st.selectbox("Association", [NOUVELLE] + list(existantes))
nom_asso = st.text_input("Nom de la nouvelle association").strip() if choix == NOUVELLE else choix

fichier = st.file_uploader("Fichier Excel ou CSV", type=["xlsx", "xlsm", "xls", "csv"])
if not fichier or not nom_asso:
    st.info("Choisis une association et dépose ton fichier pour commencer.")
    st.stop()

try:
    feuilles = lire_fichier(fichier)
except ImportError:
    st.error("Ce format ancien (.xls) n'est pas disponible ici. "
             "Ouvre le fichier dans Excel et enregistre-le en .xlsx, puis réessaie.")
    st.stop()
except Exception:
    st.error("Impossible de lire ce fichier. Vérifie que c'est bien un fichier Excel ou CSV.")
    st.stop()

# --- Choix automatique de la feuille des membres ---
candidats = {}
for nom_f, brut in feuilles.items():
    if norm(nom_f) in ("cotisations", "lisezmoi"):
        continue
    df_f, score = preparer(brut)
    if df_f is not None and len(df_f):
        candidats[nom_f] = (df_f, score)

if not candidats:
    st.error("Ce fichier est vide.")
    st.stop()

feuille = max(candidats, key=lambda k: (candidats[k][1], len(candidats[k][0])))
df = candidats[feuille][0]
if len(feuilles) > 1:
    st.caption(f"📄 Feuille utilisée : {feuille}")

# --- Détection automatique des colonnes ---
colonnes = list(df.columns)
mapping = deviner(colonnes)
if not mapping["nom"]:
    # aucune colonne « nom » reconnue : on prend la première colonne libre du fichier
    utilisees = {c for c in mapping.values() if c}
    libres = [c for c in colonnes if c not in utilisees]
    mapping["nom"] = libres[0] if libres else colonnes[0]

manquants = [LIBELLES[c] for c in CHAMPS if not mapping[c]]
if manquants:
    st.caption("ℹ️ Colonnes non trouvées : " + ", ".join(manquants) + ". "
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
cle_cotis = next((k for k in feuilles if norm(k) == "cotisations"), None)
if cle_cotis and cle_cotis != feuille:
    c, _ = preparer(feuilles[cle_cotis])
    if c is not None:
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
