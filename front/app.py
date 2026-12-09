"""Front mínimo do template (Aula 6): formulário que chama o agente publicado pela esteira.

Não duplica lógica: só envia o texto para `POST {AGENTE_URL}/api/atender` (contrato atender()) e mostra o
resultado. O atendimento completo, com cliente, operador e HITL, continua em {AGENTE_URL}/help e /operador.

    pip install -r front/requirements.txt
    AGENTE_URL=https://<cloudfront-do-ambiente> AGENTE_TOKEN=<API_ATENDER_TOKEN> streamlit run front/app.py

AGENTE_TOKEN também pode vir de .streamlit/secrets.toml (fora do Git). Nunca é exibido na tela.
"""
import os

import httpx
import streamlit as st

CATEGORIAS = ["(não informar)", "entrega", "divergente_defeito", "fraude_vendedor", "falsificado",
              "artigo_proibido", "devolucao_ressarcimento", "outros"]


def configuracao(nome: str) -> str:
    valor = os.environ.get(nome, "")
    if not valor:
        try:
            valor = st.secrets.get(nome, "")
        except FileNotFoundError:            # sem .streamlit/secrets.toml
            valor = ""
    return valor.strip()


def chamar_agente(url: str, token: str, texto: str, categoria: str | None) -> httpx.Response:
    # o fluxo com LLM real leva de 15 a 40 s
    return httpx.post(f"{url.rstrip('/')}/api/atender", json={"texto": texto, "categoria": categoria},
                      headers={"Authorization": f"Bearer {token}"}, timeout=120)


def main() -> None:
    st.set_page_config(page_title="Quantum Commerce · agente", page_icon="🛒")
    st.title("Quantum Commerce · análise de chamado")
    url, token = configuracao("AGENTE_URL"), configuracao("AGENTE_TOKEN")
    if not url or not token:
        st.error("Defina AGENTE_URL e AGENTE_TOKEN (ambiente ou .streamlit/secrets.toml).")
        st.stop()
    st.caption(f"Agente em {url}. O atendimento com operador (HITL) fica em {url.rstrip('/')}/help.")

    with st.form("chamado"):
        texto = st.text_area("Descreva o problema", max_chars=4000, height=150)
        escolha = st.selectbox("Categoria informada pelo cliente (opcional)", CATEGORIAS)
        enviado = st.form_submit_button("Analisar")
    if not enviado:
        return
    if not texto.strip():
        st.warning("Escreva o chamado antes de enviar.")
        return
    with st.spinner("Analisando (classificador → subagentes com RAG → compositor)..."):
        try:
            r = chamar_agente(url, token, texto, None if escolha == CATEGORIAS[0] else escolha)
        except httpx.HTTPError as e:
            st.error(f"Não foi possível falar com o agente: {e.__class__.__name__}")
            return
    if r.status_code != 200:
        st.error(f"O agente recusou o pedido (HTTP {r.status_code}): {r.json().get('detail', '')}")
        return
    d = r.json()
    st.subheader(f"Status: {d['status']}")
    st.write(d["resposta"])
    for passo in d["proximos_passos"]:
        st.markdown(f"- {passo}")
    for aviso in d["avisos"]:
        st.info(aviso)
    col1, col2 = st.columns(2)
    col1.metric("Categoria decidida", d["categoria"])
    col2.metric("Áreas acionadas", ", ".join(d["areas"]) or "nenhuma")
    with st.expander("Rastreabilidade"):
        st.json({"chamado_id": d["chamado_id"], "execucao": d["execucao"], "versoes": d["versoes"],
                 "fontes": d["fontes"]})


if __name__ == "__main__":
    main()
