import io
import json
import os

import anthropic
import pandas as pd
import streamlit as st

MODEL = "claude-sonnet-5-5"
LOTE = 40  # movimientos por llamada a la API

CATEGORIAS = [
    "Ventas", "Otros ingresos", "Nómina", "Alquiler", "Servicios públicos",
    "Marketing", "Software", "Transporte", "Impuestos", "Proveedores",
    "Comisiones bancarias", "Otros gastos",
]

PROMPT = f"""Eres un asistente contable. Recibes movimientos bancarios en JSON.
Para cada uno devuelve su categoría, usando SOLO una de: {", ".join(CATEGORIAS)}.
Responde únicamente con un JSON array, un objeto por movimiento, en el mismo orden:
[{{"id": <id>, "categoria": "<categoría>"}}]"""

st.set_page_config(page_title="Contador IA", page_icon="📊", layout="wide")
st.title("📊 Contador IA")
st.caption("Sube tu extracto, la IA categoriza y te entrega el resumen. "
           "Es una ayuda, no reemplaza a un contador.")

api_key = os.getenv("ANTHROPIC_API_KEY") or st.sidebar.text_input(
    "API key de Anthropic", type="password")
archivo = st.file_uploader("Extracto (CSV o Excel)", type=["csv", "xlsx"])

if archivo is None:
    st.info("Sube un archivo con columnas de fecha, descripción y monto.")
    st.stop()

df = pd.read_csv(archivo) if archivo.name.endswith(".csv") else pd.read_excel(archivo)
st.subheader("1. Mapea tus columnas")
c1, c2, c3 = st.columns(3)
col_fecha = c1.selectbox("Fecha", df.columns)
col_desc = c2.selectbox("Descripción", df.columns, index=min(1, len(df.columns) - 1))
col_monto = c3.selectbox("Monto (ingresos +, gastos −)", df.columns,
                         index=min(2, len(df.columns) - 1))

datos = pd.DataFrame({
    "fecha": df[col_fecha],
    "descripcion": df[col_desc].astype(str),
    "monto": pd.to_numeric(df[col_monto], errors="coerce"),
}).dropna(subset=["monto"]).reset_index(drop=True)
st.dataframe(datos.head(10), use_container_width=True)


def categorizar(movs: pd.DataFrame, key: str) -> list[str]:
    client = anthropic.Anthropic(api_key=key)
    resultado = ["Otros gastos"] * len(movs)
    barra = st.progress(0.0)
    for i in range(0, len(movs), LOTE):
        lote = movs.iloc[i:i + LOTE]
        payload = [{"id": int(idx), "descripcion": r.descripcion, "monto": float(r.monto)}
                   for idx, r in lote.iterrows()]
        resp = client.messages.create(
            model=MODEL, max_tokens=2000, system=PROMPT,
            messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        )
        texto = resp.content[0].text.strip()
        texto = texto[texto.find("["): texto.rfind("]") + 1]
        try:
            for item in json.loads(texto):
                cat = item.get("categoria")
                resultado[int(item["id"])] = cat if cat in CATEGORIAS else "Otros gastos"
        except (json.JSONDecodeError, KeyError, ValueError, IndexError):
            st.warning(f"No pude leer la respuesta del lote {i // LOTE + 1}; quedó sin categorizar.")
        barra.progress(min((i + LOTE) / len(movs), 1.0))
    return resultado


st.subheader("2. Categorizar")
if st.button("Categorizar con IA", type="primary"):
    if not api_key:
        st.error("Falta la API key.")
        st.stop()
    with st.spinner("Analizando movimientos..."):
        datos["categoria"] = categorizar(datos, api_key)
    st.session_state["datos"] = datos

if "datos" in st.session_state:
    datos = st.session_state["datos"]
    st.caption("Puedes corregir categorías a mano antes de exportar.")
    datos = st.data_editor(
        datos, use_container_width=True,
        column_config={"categoria": st.column_config.SelectboxColumn(options=CATEGORIAS)},
    )

    ingresos = datos.loc[datos.monto > 0, "monto"].sum()
    gastos = datos.loc[datos.monto < 0, "monto"].sum()
    m1, m2, m3 = st.columns(3)
    m1.metric("Ingresos", f"{ingresos:,.2f}")
    m2.metric("Gastos", f"{abs(gastos):,.2f}")
    m3.metric("Balance", f"{ingresos + gastos:,.2f}")

    resumen = datos.groupby("categoria")["monto"].sum().sort_values().reset_index()
    st.bar_chart(resumen, x="categoria", y="monto")

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        datos.to_excel(w, sheet_name="Movimientos", index=False)
        resumen.to_excel(w, sheet_name="Resumen", index=False)
    st.download_button("Descargar Excel", buf.getvalue(), "contabilidad.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
