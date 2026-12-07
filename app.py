import io
import re
import shutil
import time
import unicodedata
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st

BASE = Path(__file__).parent / "data"
XLSX = BASE / "Atualizacao_MOS.xlsx"
WORK = BASE / "mos_dados.csv"  # cópia de trabalho com as suas edições

COLS = ["Site", "ID Sharing", "Categoria", "Detentora", "Status", "MOS Plan", "Data Previsão",
        "Data Conclusão", "Ofensor", "Ação", "Obs. data (original)", "Aba"]
STATUS_PADRAO = ["Em andamento", "Cobrado", "Ninho habitado", "Concluído"]
ABA_2026 = "Base 2026"
DATAS = ["MOS Plan", "Data Previsão", "Data Conclusão"]

st.set_page_config(page_title="MOS", page_icon="🗂️", layout="wide")


def norm_status(v):
    s = " ".join(str(v).replace("\xa0", " ").split()) if pd.notna(v) else ""
    low = s.lower()
    if not s:
        return ""
    if "ninho habitado" in low:
        return "Ninho habitado"
    if low.startswith(("concluído", "concluido", "resolvido", "zeladoria feita")):
        return "Concluído"
    if low.startswith("cobrado"):
        return "Cobrado"
    if low.startswith(("chamado aberto", "em andamento", "andamento", "pendente")):
        return "Em andamento"
    return s


def to_date(v):
    return pd.to_datetime(v, errors="coerce", dayfirst=True) if pd.notna(v) and str(v).strip() not in ("", "\xa0") else pd.NaT


def parse(src):
    abas = pd.read_excel(src, sheet_name=None, dtype=object)
    out = []
    for nome, df in abas.items():
        df = df.copy()
        df["Aba"] = nome
        out.append(df)
    d = pd.concat(out, ignore_index=True)
    for c in COLS:
        if c not in d:
            d[c] = None
    obs = []
    for _, r in d.iterrows():
        o = []
        for c in ("Data Previsão", "Data Conclusão"):
            v = r[c]
            if pd.notna(v) and str(v).strip() not in ("", "\xa0") and pd.isna(to_date(v)):
                o.append(f"{c}: {str(v).strip()}")
        obs.append(" | ".join(o))
    d["Obs. data (original)"] = obs
    for c in DATAS:
        d[c] = d[c].map(to_date)
    d["Status"] = d["Status"].map(norm_status)
    for c in ["Aba", "Site", "ID Sharing", "Categoria", "Ofensor", "Detentora", "Ação"]:
        d[c] = d[c].fillna("").astype(str).str.replace("\xa0", " ").str.strip()
    d = d[COLS].copy()
    d.insert(0, "_id", range(len(d)))
    return d


@st.cache_data
def carregar_xlsx():
    return parse(XLSX)


def chave(df):
    def n(x):
        x = unicodedata.normalize("NFKD", str(x)).encode("ascii", "ignore").decode().lower()
        return " ".join(re.sub(r"[^a-z0-9]+", " ", x).split())
    return df["Site"].map(n) + "|" + df["Categoria"].map(n) + "|" + df["Ofensor"].map(n)


def mesclar(atual, novo):
    """Sobrepõe 'novo' em 'atual'. Retorna (resultado, relatório). Campos vazios no novo não apagam nada."""
    atual, novo = atual.copy(), novo.copy()
    atual["_k"], novo["_k"] = chave(atual), chave(novo)
    # alternativa: Site+Categoria quando for único dos dois lados
    sc = lambda df: df["Site"].str.lower() + "|" + df["Categoria"].str.lower()
    atual["_sc"], novo["_sc"] = sc(atual), sc(novo)
    unico_a = atual["_sc"].map(atual["_sc"].value_counts()) == 1
    unico_n = novo["_sc"].map(novo["_sc"].value_counts()) == 1
    mapa = {}
    for i, r in novo.iterrows():
        alvo = atual.index[atual["_k"] == r["_k"]]
        if len(alvo) == 0 and unico_n[i]:
            alvo = atual.index[(atual["_sc"] == r["_sc"]) & unico_a]
        if len(alvo) and alvo[0] not in mapa.values():
            mapa[i] = alvo[0]
    campos = [c for c in COLS if c != "Aba"]
    rel, novos = [], []
    for i, r in novo.iterrows():
        if i in mapa:
            a = mapa[i]
            for c in campos:
                v = r[c]
                if pd.isna(v) or str(v).strip() == "":
                    continue
                old = atual.at[a, c]
                if str(old) != str(v):
                    rel.append({"Site": atual.at[a, "Site"], "Categoria": atual.at[a, "Categoria"],
                                "Campo": c, "Antes": "" if pd.isna(old) else old, "Depois": v})
                    atual.at[a, c] = v
        else:
            novos.append(r[["_id"] + COLS])
    res = atual[["_id"] + COLS]
    if novos:
        nv = pd.DataFrame(novos)
        nv["_id"] = range(res["_id"].max() + 1, res["_id"].max() + 1 + len(nv))
        res = pd.concat([res, nv], ignore_index=True)
    return res, pd.DataFrame(rel), len(mapa), len(novos)


def carregar():
    if WORK.exists():
        d = pd.read_csv(WORK, dtype=str, keep_default_na=False)
        d["_id"] = d["_id"].astype(int)
        for c in DATAS:
            d[c] = pd.to_datetime(d[c].replace("", None), errors="coerce")
        d["Status"] = d["Status"].map(norm_status)
        return d
    return carregar_xlsx().copy()


def salvar(d):
    d.to_csv(WORK, index=False)


if "dados" not in st.session_state:
    st.session_state.dados = carregar()
dados = st.session_state.dados

# ------------------------------------------------------------------ filtros
st.title("🗂️ Organização do MOS")


def multi(label, col, df=dados):
    ops = sorted(x for x in df[col].dropna().unique() if str(x).strip() != "")
    return st.sidebar.multiselect(label, ops)


st.sidebar.header("Filtros")
f_site = multi("Site", "Site")
f_id = multi("ID Sharing", "ID Sharing")
f_cat = multi("Categoria", "Categoria")
f_det = multi("Detentora", "Detentora")
f_sta = st.sidebar.multiselect(
    "Status", sorted(set(STATUS_PADRAO) | set(dados["Status"].unique()) - {""}) + ["(sem status)"])
mp = dados["MOS Plan"].dropna()
f_mos = None
if len(mp):
    f_mos = st.sidebar.date_input("MOS Plan (período)", value=(mp.min().date(), mp.max().date()))

m = pd.Series(True, index=dados.index)
for col, sel in [("Site", f_site), ("ID Sharing", f_id), ("Categoria", f_cat), ("Detentora", f_det)]:
    if sel:
        m &= dados[col].isin(sel)
if f_sta:
    m &= dados["Status"].replace("", "(sem status)").isin(f_sta)
if f_mos and len(f_mos) == 2:
    ini, fim = map(pd.Timestamp, f_mos)
    m &= dados["MOS Plan"].between(ini, fim) | dados["MOS Plan"].isna()
filtrado = dados[m]
f26 = filtrado[filtrado["Aba"] == ABA_2026]
fed = filtrado[filtrado["Aba"] != ABA_2026]


def metricas(df):
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Itens filtrados", len(df))
    c2.metric("Sites", df["Site"].nunique())
    c3.metric("Concluídos", int((df["Status"] == "Concluído").sum()))
    c4.metric("Em aberto", int((df["Status"] != "Concluído").sum()))


def downloads(df, k):
    saida = df.drop(columns="_id").copy()
    for c in DATAS:
        saida[c] = saida[c].dt.strftime("%d/%m/%Y")
    saida["ID Sharing"] = saida["ID Sharing"].replace("", "SEM_ID")

    def csv_bytes(x):
        return x.to_csv(index=False, sep=";").encode("utf-8-sig")

    d1, d2, d3 = st.columns(3)
    d1.download_button("⬇️ Tudo que está filtrado (1 CSV)", csv_bytes(saida), f"mos_filtrado_{k}.csv", "text/csv", key=f"d1{k}")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for sid, g in saida.groupby("ID Sharing"):
            z.writestr(f"{sid}.csv", csv_bytes(g))
    d2.download_button(f"⬇️ Um CSV por sharing (.zip, {saida['ID Sharing'].nunique()} arquivos)",
                       buf.getvalue(), f"mos_por_sharing_{k}.zip", "application/zip", key=f"d2{k}")
    ids = sorted(saida["ID Sharing"].unique())
    if ids:
        esc = d3.selectbox("Ou escolha um sharing", ids, label_visibility="collapsed", key=f"sb{k}")
        d3.download_button(f"⬇️ CSV de {esc}", csv_bytes(saida[saida["ID Sharing"] == esc]), f"{esc}.csv", "text/csv", key=f"d3{k}")


tab1, tab2, tab3 = st.tabs(["✏️ Pendências (editável)", "📅 Casos 2026", "📥 Atualizar planilha"])

with tab1:
    metricas(fed)
    st.caption("Edite **Status**, **Data Previsão** e **Data Conclusão** direto na tabela e clique em *Salvar alterações*.")
    status_ops = sorted(set(STATUS_PADRAO) | set(dados["Status"].unique()) - {""})
    cfg = {
        "_id": None,
        "Status": st.column_config.SelectboxColumn("Status", options=status_ops),
        "MOS Plan": st.column_config.DateColumn("MOS Plan", format="DD/MM/YYYY"),
        "Data Previsão": st.column_config.DateColumn("Data Previsão", format="DD/MM/YYYY"),
        "Data Conclusão": st.column_config.DateColumn("Data Conclusão", format="DD/MM/YYYY"),
        "Ação": st.column_config.TextColumn("Ação", width="large"),
        "Ofensor": st.column_config.TextColumn("Ofensor", width="medium"),
    }
    livres = ["Status", "Data Previsão", "Data Conclusão"]
    editado = st.data_editor(
        fed, column_config=cfg, hide_index=True, use_container_width=True, height=420,
        disabled=[c for c in fed.columns if c not in livres], key="editor",
    )
    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button("💾 Salvar alterações", type="primary"):
        d = dados.set_index("_id")
        e = editado.set_index("_id")
        for c in livres:
            d.loc[e.index, c] = e[c]
        st.session_state.dados = d.reset_index()[dados.columns]
        salvar(st.session_state.dados)
        st.success("Alterações salvas.")
        st.rerun()
    if b2.button("↩️ Restaurar planilha original"):
        WORK.unlink(missing_ok=True)
        del st.session_state["dados"]
        st.rerun()
    st.subheader("Baixar CSV")
    downloads(fed, "pend")

with tab2:
    metricas(f26)
    st.caption("Somente consulta.")
    v = f26.drop(columns=["_id", "Aba"])
    st.dataframe(v, hide_index=True, use_container_width=True, height=420, column_config={
        c: st.column_config.DateColumn(c, format="DD/MM/YYYY") for c in DATAS})
    st.subheader("Baixar CSV")
    downloads(f26, "2026")

with tab3:
    st.markdown("Envie uma planilha nova (.xlsx, mesmas colunas). Itens que **já existem** (mesmo Site + Categoria + Ofensor) "
                "são **sobrescritos** com os valores da nova planilha, inclusive a nova data de **MOS Plan**; "
                "células vazias na nova planilha **não apagam** o que já existe. Itens que não existiam são **adicionados**, "
                "e o que não vier na nova planilha é **mantido**.")
    up = st.file_uploader("Nova planilha", type=["xlsx"])
    if up is not None:
        novo = parse(up)
        res, rel, n_att, n_new = mesclar(dados, novo)
        k1, k2, k3 = st.columns(3)
        k1.metric("Itens atualizados", n_att)
        k2.metric("Itens novos", n_new)
        k3.metric("Mantidos sem mudança", len(dados) - n_att)
        mp_alt = rel[rel["Campo"] == "MOS Plan"] if len(rel) else rel
        st.write(f"**{len(mp_alt)} item(ns) com data de MOS Plan alterada** | {len(rel)} alterações de campo no total")
        if len(rel):
            st.dataframe(rel.astype(str), hide_index=True, use_container_width=True, height=300)
        if st.button("✅ Aplicar na base", type="primary"):
            if WORK.exists():
                shutil.copy(WORK, BASE / f"backup_{time.strftime('%Y%m%d_%H%M%S')}.csv")
            st.session_state.dados = res
            salvar(res)
            st.success("Planilha aplicada. Backup da versão anterior salvo em data/.")
            st.rerun()

# ------------------------------------------------------------------ e-mail de cobrança
st.subheader("E-mail de cobrança")
st.caption("Os itens seguem anexos no CSV. Use o ícone de copiar no canto do bloco.")
st.code("""Prezados,
Solicitamos, por gentileza, atualização sobre as pendências anexadas.

Pedimos que nos informem a data prevista de conclusão de cada item e, para os que já foram executados, que enviem a evidência (fotos) para o fechamento.
Ficamos à disposição e aguardamos retorno.
Atenciosamente,""", language=None, wrap_lines=True)
