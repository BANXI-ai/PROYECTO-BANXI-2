import io
import json
import os

import pandas as pd
import streamlit as st
from google import genai

MODEL = "gemini-2.5-flash"
LOTE = 40

CATEGORIAS = [
    "Ventas", "Otros ingresos", "Nómina", "Alquiler", "Servicios públicos",
    "Marketing", "Software", "Transporte", "Impuestos", "Proveedores",
    "Comisiones bancarias", "Otros gastos",
]

PROMPT = f"""Eres un asistente que ayuda a organizar movimientos bancarios.
Clasifica cada movimiento usando SOLO estas categorías: {", ".join(CATEGORIAS)}.
Responde únicamente con un array JSON válido, sin Markdown.
Cada objeto debe tener la forma: {{"id": número, "categoria": "categoría"}}.
Mantén el mismo orden y devuelve un objeto por movimiento.
Si no puedes identificarlo, usa "Otros gastos".
"""


def obtener_api_key():
    try:
        return st.secrets.get("GEMINI_API_KEY", "") or os.getenv("GEMINI_API_KEY", "")
    except Exception:
        return os.getenv("GEMINI_API_KEY", "")


def categorizar(movs, key):
    client = genai.Client(api_key=key)
    resultado = ["Otros gastos"] * len(movs)
    barra = st.progress(0.0)

    for i in range(0, len(movs), LOTE):
        lote = movs.iloc[i:i + LOTE]
        payload = [
            {"id": int(idx), "descripcion": str(r.descripcion), "monto": float(r.monto)}
            for idx, r in lote.iterrows()
        ]
        response = client.models.generate_content(
            model=MODEL,
            contents=PROMPT + "\nMovimientos:\n" + json.dumps(payload, ensure_ascii=False),
            config={"response_mime_type": "application/json"},
        )
        items = json.loads(response.text)
        for item in items:
            idx = int(item["id"])
            categoria = item.get("categoria")
            if 0 <= idx < len(resultado):
                resultado[idx] = categoria if categoria in CATEGORIAS else "Otros gastos"
        barra.progress(min((i + len(lote)) / len(movs), 1.0))
    return resultado


st.set_page_config(page_title="BANXI | Contador IA", page_icon="📊", layout="wide")
st.title("📊 BANXI — Contador IA")
st.caption("Organiza movimientos bancarios y genera un resumen. Es una ayuda y no reemplaza a un contador.")

archivo = st.file_uploader("Sube un extracto bancario (CSV o Excel)", type=["csv", "xlsx"])
if archivo is None:
    st.info("Sube un archivo con columnas de fecha, descripción y monto.")
    st.stop()

try:
    df = pd.read_csv(archivo) if archivo.name.lower().endswith(".csv") else pd.read_excel(archivo)
except Exception as exc:
    st.error(f"No se pudo leer el archivo: {exc}")
    st.stop()

if df.empty or len(df.columns) < 3:
    st.error("El archivo debe tener al menos tres columnas.")
    st.stop()

st.subheader("1. Identifica las columnas")
c1, c2, c3 = st.columns(3)
col_fecha = c1.selectbox("Fecha", df.columns)
col_desc = c2.selectbox("Descripción", df.columns, index=min(1, len(df.columns) - 1))
col_monto = c3.selectbox("Monto (ingresos positivos y gastos negativos)", df.columns,
                         index=min(2, len(df.columns) - 1))

datos = pd.DataFrame({
    "fecha": df[col_fecha],
    "descripcion": df[col_desc].astype(str),
    "monto": pd.to_numeric(df[col_monto], errors="coerce"),
}).dropna(subset=["monto"]).reset_index(drop=True)

if datos.empty:
    st.error("No encontré montos numéricos en la columna seleccionada.")
    st.stop()

st.dataframe(datos.head(10), use_container_width=True)

if st.button("Categorizar con Gemini", type="primary"):
    api_key = obtener_api_key()
    if not api_key:
        st.error("Falta configurar GEMINI_API_KEY en los Secrets de Streamlit.")
        st.stop()
    try:
        with st.spinner("Analizando movimientos..."):
            datos["categoria"] = categorizar(datos, api_key)
        st.session_state["datos_banxi"] = datos
        st.success("Categorización terminada. Revisa los resultados.")
    except Exception as exc:
        st.error(f"Error al consultar Gemini: {exc}")

if "datos_banxi" in st.session_state:
    editados = st.data_editor(
        st.session_state["datos_banxi"],
        use_container_width=True,
        column_config={"categoria": st.column_config.SelectboxColumn("Categoría", options=CATEGORIAS)},
        disabled=["fecha", "descripcion", "monto"],
    )
    st.session_state["datos_banxi"] = editados

    ingresos = editados.loc[editados.monto > 0, "monto"].sum()
    gastos = editados.loc[editados.monto < 0, "monto"].sum()
    a, b, c = st.columns(3)
    a.metric("Ingresos", f"${ingresos:,.2f}")
    b.metric("Gastos", f"${abs(gastos):,.2f}")
    c.metric("Balance", f"${ingresos + gastos:,.2f}")

    resumen = editados.groupby("categoria", as_index=False)["monto"].sum()
    st.subheader("Resumen por categoría")
    st.bar_chart(resumen, x="categoria", y="monto")

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        editados.to_excel(writer, sheet_name="Movimientos", index=False)
        resumen.to_excel(writer, sheet_name="Resumen", index=False)
    st.download_button(
        "Descargar informe en Excel",
        data=buffer.getvalue(),
        file_name="BANXI_contabilidad.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
