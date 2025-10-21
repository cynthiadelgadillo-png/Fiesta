# app_streamlit.py
# CRUD de invitados con confirmación por enlace, check-in, cupo y reportes.
# Requiere: streamlit, pandas
#
# Instalación rápida:
#   pip install streamlit pandas
# Ejecución:
#   streamlit run app_streamlit.py

import re
import uuid
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

import pandas as pd
import streamlit as st

DB_PATH = Path("invitados.db")
ESTADOS = ["si", "no", "no ha confirmado"]

# ------------------------ DB ------------------------
def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_if_needed():
    """Crea la tabla (y columnas nuevas) si no existen."""
    with get_conn() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS invitados (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            apellidos TEXT NOT NULL,
            telefono TEXT,
            correo TEXT,
            asistira TEXT NOT NULL DEFAULT 'no ha confirmado' CHECK (asistira IN ('si','no','no ha confirmado')),
            acompanantes INTEGER NOT NULL DEFAULT 0 CHECK (acompanantes >= 0),
            confirm_token TEXT UNIQUE,
            confirmed_at TIMESTAMP,
            checkin_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP
        );
        """)
        # Asegurar columnas si la DB venía de una versión previa
        cols = {r[1] for r in conn.execute("PRAGMA table_info(invitados)").fetchall()}
        if "confirm_token" not in cols:
            conn.execute("ALTER TABLE invitados ADD COLUMN confirm_token TEXT UNIQUE")
        if "confirmed_at" not in cols:
            conn.execute("ALTER TABLE invitados ADD COLUMN confirmed_at TIMESTAMP")
        if "checkin_at" not in cols:
            conn.execute("ALTER TABLE invitados ADD COLUMN checkin_at TIMESTAMP")

        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_invitados_correo ON invitados (correo);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_invitados_asistira ON invitados (asistira);")
        conn.execute("""
        CREATE TRIGGER IF NOT EXISTS invitados_updated_at
        AFTER UPDATE ON invitados
        FOR EACH ROW
        BEGIN
          UPDATE invitados SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
        END;
        """)

def insert_invitado(nombre, apellidos, telefono, correo, asistira, acompanantes) -> int:
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO invitados (nombre, apellidos, telefono, correo, asistira, acompanantes)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (nombre.strip(), apellidos.strip(), telefono or None, correo or None, asistira, int(acompanantes)))
        conn.commit()
        return cur.lastrowid

def update_invitado(id_, nombre, apellidos, telefono, correo, asistira, acompanantes):
    with get_conn() as conn:
        conn.execute("""
            UPDATE invitados
               SET nombre=?, apellidos=?, telefono=?, correo=?, asistira=?, acompanantes=?
             WHERE id=?
        """, (nombre.strip(), apellidos.strip(), telefono or None, correo or None, asistira, int(acompanantes), int(id_)))
        conn.commit()

def delete_invitado(id_):
    with get_conn() as conn:
        conn.execute("DELETE FROM invitados WHERE id=?", (int(id_),))
        conn.commit()

def fetch_invitados(filtro_estado: Optional[str], q: str) -> pd.DataFrame:
    base = """SELECT id, nombre, apellidos, telefono, correo, asistira,
                     acompanantes, confirm_token, confirmed_at, checkin_at,
                     created_at, IFNULL(updated_at,'') AS updated_at
              FROM invitados"""
    params, clauses = [], []
    if filtro_estado and filtro_estado != "Todos":
        clauses.append("asistira = ?"); params.append(filtro_estado)
    if q:
        clauses.append("(LOWER(nombre) LIKE ? OR LOWER(apellidos) LIKE ? OR LOWER(correo) LIKE ? OR telefono LIKE ?)")
        qlike = f"%{q.lower()}%"
        params.extend([qlike, qlike, qlike, f"%{q}%"])
    if clauses:
        base += " WHERE " + " AND ".join(clauses)
    base += " ORDER BY apellidos, nombre"
    with get_conn() as conn:
        return pd.read_sql_query(base, conn, params=params)

def get_invitado(id_) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute("SELECT * FROM invitados WHERE id=?", (int(id_),)).fetchone()

def ensure_token_for(id_) -> str:
    with get_conn() as conn:
        row = conn.execute("SELECT confirm_token FROM invitados WHERE id=?", (int(id_),)).fetchone()
        token = row["confirm_token"] if row else None
        if not token:
            token = uuid.uuid4().hex
            conn.execute("UPDATE invitados SET confirm_token=? WHERE id=?", (token, int(id_)))
            conn.commit()
        return token

def confirm_by_token(token: str, accion: str) -> Optional[int]:
    if accion not in ("si", "no"):
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM invitados WHERE confirm_token=?", (token,)).fetchone()
        if not row:
            return None
        conn.execute("""
            UPDATE invitados
               SET asistira=?, confirmed_at=?
             WHERE id=?
        """, (accion, datetime.utcnow().isoformat(timespec="seconds"), int(row["id"])))
        conn.commit()
        return int(row["id"])

def checkin_by_token(token: str) -> Optional[int]:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM invitados WHERE confirm_token=?", (token,)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE invitados SET checkin_at=? WHERE id=?",
                     (datetime.utcnow().isoformat(timespec="seconds"), int(row["id"])))
        conn.commit()
        return int(row["id"])

# ------------------------ Validaciones ------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+\-()\s]{6,20}$")

def validar(nombre, apellidos, telefono, correo, acompanantes) -> Tuple[bool, str]:
    if not nombre.strip():
        return False, "El nombre es obligatorio."
    if not apellidos.strip():
        return False, "Los apellidos son obligatorios."
    if correo and not EMAIL_RE.match(correo.strip()):
        return False, "Correo inválido."
    if telefono and not PHONE_RE.match(telefono.strip()):
        return False, "Teléfono inválido (usa dígitos y símbolos + - ( ))."
    try:
        acomp = int(acompanantes)
        if acomp < 0:
            return False, "El número de acompañantes no puede ser negativo."
    except ValueError:
        return False, "El número de acompañantes debe ser entero."
    return True, ""

# ------------------------ UI ------------------------
st.set_page_config(page_title="Invitados — Aniversario", layout="wide")
st.title("🎉 Lista de invitados — Aniversario")
init_if_needed()

# --- Procesar enlaces con la API nueva
params = st.query_params

tok_confirm = params.get("confirm", None)
accion = params.get("accion", None)
tok_checkin = params.get("checkin", None)

if tok_confirm and accion:
    updated_id = confirm_by_token(str(tok_confirm), str(accion))
    if updated_id:
        st.success(f"Respuesta registrada: {accion.upper()} (ID {updated_id}).")
    else:
        st.error("Enlace de confirmación inválido.")

if tok_checkin:
    chk_id = checkin_by_token(str(tok_checkin))
    if chk_id:
        st.success(f"Check-in registrado (ID {chk_id}).")
    else:
        st.error("Enlace de check-in inválido.")

# --- Sidebar: Cupo y resumen
with st.sidebar:
    st.header("🎯 Cupo")
    cupo_total = st.number_input("Cupo total", min_value=1, value=100, step=1)
    df_all_sidebar = fetch_invitados(None, "")
    if len(df_all_sidebar):
        df_si_sb = df_all_sidebar[df_all_sidebar["asistira"] == "si"]
        ocupados = len(df_si_sb) + int(df_si_sb["acompanantes"].fillna(0).astype(int).sum())
    else:
        ocupados = 0
    disponibles = max(cupo_total - ocupados, 0)
    st.metric("Ocupados", f"{ocupados}")
    st.metric("Disponibles", f"{disponibles} de {cupo_total}")
    st.progress(min(ocupados / cupo_total, 1.0))

tabs = st.tabs([
    "➕ Alta",
    "📋 Lista / Editar",
    "🔗 Enlaces",
    "🟢 Check-in",
    "📊 Reporte",
    "⬇️ Exportar",
    "⬆️ Importar"
])

# ---------- Alta ----------
with tabs[0]:
    st.subheader("Agregar invitado")
    with st.form("form_alta", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            nombre = st.text_input("Nombre*", placeholder="Cynthia")
            telefono = st.text_input("Teléfono", placeholder="+52 55 1234 5678")
            asistira = st.selectbox("Asistirá", ESTADOS, index=2)
        with col2:
            apellidos = st.text_input("Apellidos*", placeholder="Delgadillo Torres")
            correo = st.text_input("Correo", placeholder="nombre@correo.com")
            acompanantes = st.number_input("Acompañantes", min_value=0, step=1, value=0)
        submitted = st.form_submit_button("Guardar")
        if submitted:
            ok, msg = validar(nombre, apellidos, telefono, correo, acompanantes)
            if not ok:
                st.error(msg)
            else:
                try:
                    new_id = insert_invitado(nombre, apellidos, telefono, correo, asistira, acompanantes)
                    st.success(f"Invitado agregado (ID {new_id}).")
                except sqlite3.IntegrityError as e:
                    st.error("Correo duplicado." if "UNIQUE" in str(e) else f"Error: {e}")

# ---------- Lista / Editar ----------
with tabs[1]:
    st.subheader("Listado, filtros y edición")
    colf1, colf2 = st.columns([1, 2])
    with colf1:
        filtro_estado = st.selectbox("Estado", ["Todos"] + ESTADOS, index=0)
    with colf2:
        q = st.text_input("Buscar (nombre, apellidos, correo, teléfono)", placeholder="Ej. 'Ana' o 'gmail.com'")

    df_list = fetch_invitados(None if filtro_estado == "Todos" else filtro_estado, q)
    st.write(f"Total: **{len(df_list)}** invitad@s")
    if len(df_list):
        st.dataframe(df_list.drop(columns=["confirm_token"]), use_container_width=True, hide_index=True)
        st.divider()
        st.markdown("### ✏️ Editar o 🗑️ Borrar")
        id_sel = st.selectbox("Selecciona ID", df_list["id"].tolist(), key="edit_id")
        if id_sel:
            row = get_invitado(id_sel)
            if row:
                with st.form("form_editar"):
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        nombre_e = st.text_input("Nombre*", value=row["nombre"])
                        telefono_e = st.text_input("Teléfono", value=row["telefono"] or "")
                    with col2:
                        apellidos_e = st.text_input("Apellidos*", value=row["apellidos"])
                        correo_e = st.text_input("Correo", value=row["correo"] or "")
                    with col3:
                        asistira_e = st.selectbox("Asistirá", ESTADOS, index=ESTADOS.index(row["asistira"]))
                        acompanantes_e = st.number_input("Acompañantes", min_value=0, step=1, value=int(row["acompanantes"]))
                    c1, c2, _ = st.columns([1,1,3])
                    if c1.form_submit_button("Guardar cambios"):
                        ok, msg = validar(nombre_e, apellidos_e, telefono_e, correo_e, acompanantes_e)
                        if not ok:
                            st.error(msg)
                        else:
                            try:
                                update_invitado(id_sel, nombre_e, apellidos_e, telefono_e, correo_e, asistira_e, acompanantes_e)
                                st.success("Registro actualizado.")
                            except sqlite3.IntegrityError as e:
                                st.error("Correo duplicado." if "UNIQUE" in str(e) else f"Error: {e}")
                    if c2.form_submit_button("Borrar", type="secondary"):
                        delete_invitado(row["id"])
                        st.success("Registro borrado.")

# ---------- Enlaces ----------
with tabs[2]:
    st.subheader("Enlaces de confirmación y check-in")
    df_all = fetch_invitados(None, "")
    if len(df_all) == 0:
        st.info("No hay invitados aún.")
    else:
        colA, colB = st.columns([1,2])
        id_sel_link = colA.selectbox("Selecciona ID", df_all["id"].tolist())
        base_url = colB.text_input(
            "Base URL de la app (opcional)",
            value="",
            placeholder="https://tudominio.com",
            help="Si hospedas la app, ingresa tu dominio. Si lo dejas vacío, se usarán solo los query params."
        )
        if id_sel_link:
            tok = ensure_token_for(id_sel_link)
            q_si  = f"?confirm={tok}&accion=si"
            q_no  = f"?confirm={tok}&accion=no"
            q_in  = f"?checkin={tok}"
            url_si = (base_url.rstrip("/") if base_url else "") + q_si
            url_no = (base_url.rstrip("/") if base_url else "") + q_no
            url_in = (base_url.rstrip("/") if base_url else "") + q_in

            st.code(f"Confirmar (SI): {url_si}")
            st.code(f"Confirmar (NO): {url_no}")
            st.code(f"Check-in: {url_in}")

# ---------- Check-in ----------
with tabs[3]:
    st.subheader("Check-in manual")
    df_all_chk = fetch_invitados(None, "")
    if len(df_all_chk):
        left, right = st.columns(2)
        id_sel_chk = left.selectbox("Selecciona ID", df_all_chk["id"].tolist(), key="chk_id")
        if id_sel_chk and left.button("Marcar llegada"):
            token = ensure_token_for(id_sel_chk)
            checkin_by_token(token)
            st.success("Check-in registrado.")
        st.markdown("#### Entradas registradas")
        st.dataframe(
            df_all_chk[df_all_chk["checkin_at"].notna()].drop(columns=["confirm_token"]),
            use_container_width=True, hide_index=True
        )
    else:
        st.info("Aún no hay invitados.")

# ---------- Reporte ----------
with tabs[4]:
    st.subheader("Resumen del evento")
    df_all_rep = fetch_invitados(None, "")
    if len(df_all_rep) == 0:
        st.info("No hay datos para el reporte.")
    else:
        estado_counts = df_all_rep.groupby("asistira").size().rename("invitados").reset_index()
        df_si = df_all_rep[df_all_rep["asistira"] == "si"].copy()
        asistentes_proy = len(df_si) + int(df_si["acompanantes"].fillna(0).astype(int).sum())

        col1, col2, col3 = st.columns(3)
        col1.metric("Invitados totales", len(df_all_rep))
        col2.metric("Confirmados (proyectados)", asistentes_proy)
        sin_conf = int(estado_counts.loc[estado_counts["asistira"]=="no ha confirmado","invitados"].sum()) \
                   if "no ha confirmado" in estado_counts["asistira"].values else 0
        col3.metric("Sin confirmar", sin_conf)

        st.markdown("#### Totales por estado")
        st.dataframe(estado_counts, use_container_width=True, hide_index=True)

        st.markdown("#### Confirmados (detalle)")
        st.dataframe(
            df_si[["id","nombre","apellidos","acompanantes","confirmed_at","checkin_at"]],
            use_container_width=True, hide_index=True
        )

        csv_rep = df_all_rep.to_csv(index=False).encode("utf-8")
        st.download_button("Descargar reporte (CSV)", data=csv_rep,
                           file_name="reporte_invitados.csv", mime="text/csv")

# ---------- Exportar ----------
with tabs[5]:
    st.subheader("Exportar CSV")
    df_all_exp = fetch_invitados(None, "")
    if len(df_all_exp):
        st.download_button(
            "Descargar CSV",
            data=df_all_exp.drop(columns=["confirm_token"]).to_csv(index=False).encode("utf-8"),
            file_name="invitados_export.csv",
            mime="text/csv"
        )
    else:
        st.info("No hay registros para exportar.")

# ---------- Importar ----------
with tabs[6]:
    st.subheader("Importar desde CSV")
    st.caption("Columnas esperadas: nombre, apellidos, telefono, correo, asistira, acompanantes")
    file = st.file_uploader("Selecciona un CSV", type=["csv"])
    if file is not None:
        try:
            df_up = pd.read_csv(file).fillna("")
        except Exception as e:
            st.error(f"No se pudo leer el CSV: {e}")
            st.stop()

        cols_req = {"nombre","apellidos","telefono","correo","asistira","acompanantes"}
        if not cols_req.issubset({c.lower() for c in df_up.columns}):
            faltan = cols_req - {c.lower() for c in df_up.columns}
            st.error(f"Faltan columnas: {', '.join(sorted(faltan))}")
            st.stop()

        # Normalizar nombres a minúsculas por si vienen con mayúsculas
        df_up.columns = [c.lower() for c in df_up.columns]

        st.write("Vista previa:")
        st.dataframe(df_up.head(20), use_container_width=True, hide_index=True)

        if st.button("Importar"):
            insertados, errores = 0, 0
            for _, r in df_up.iterrows():
                nombre = str(r.get("nombre","")).strip()
                apellidos = str(r.get("apellidos","")).strip()
                telefono = str(r.get("telefono","")).strip() or ""
                correo = str(r.get("correo","")).strip() or ""
                asistira = (str(r.get("asistira","")).strip().lower() or "no ha confirmado")
                if asistira not in ESTADOS:
                    asistira = "no ha confirmado"
                try:
                    acompanantes = int(r.get("acompanantes", 0))
                except Exception:
                    acompanantes = 0

                ok, msg = validar(nombre, apellidos, telefono, correo, acompanantes)
                if not ok:
                    errores += 1
                    continue
                try:
                    insert_invitado(nombre, apellidos, telefono, correo, asistira, acompanantes)
                    insertados += 1
                except sqlite3.IntegrityError:
                    errores += 1
            st.success(f"Importación finalizada. Insertados: {insertados}. Errores: {errores}.")
