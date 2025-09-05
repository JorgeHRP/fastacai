import os
import bcrypt
import base64
from flask import Flask, render_template, request, redirect, url_for, session
from supabase import create_client
from dotenv import load_dotenv
import unicodedata
import re
import requests
import time

# === Configurações ===
load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "segredo_teste")

# helper para normalizar nomes de arquivos
def slugify(text):
    # remover acentos
    text = unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("utf-8")
    # substituir não alfanumérico por _
    text = re.sub(r'[^a-zA-Z0-9_-]', '_', text)
    return text.lower()


# === Filtro Jinja para exibir imagens do banco ===
@app.template_filter("b64encode")
def b64encode_filter(data):
    if data:
        return base64.b64encode(data).decode("utf-8")
    return ""


# === LOGIN ===
@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        nome = request.form["nome"]
        senha_digitada = request.form["senha"]

        try:
            result = supabase.table("usuarios_fastacai").select("*").eq("usuario", nome).execute()
        except Exception:
            return render_template("login.html", erro="Erro ao conectar ao banco")

        if result.data:
            usuario = result.data[0]
            senha_hash = usuario.get("senha", "")
            is_admin = usuario.get("admin", False)
            unidade = usuario.get("unidade")

            if senha_hash and bcrypt.checkpw(senha_digitada.encode("utf-8"), senha_hash.encode("utf-8")):
                session["usuario"] = usuario["usuario"]
                session["admin"] = is_admin
                session["unidade"] = unidade
                return redirect(url_for("home"))

        return render_template("login.html", erro="Usuário ou senha inválidos")

    return render_template("login.html")


# === HOME ===
@app.route("/home")
def home():
    if "usuario" not in session:
        return redirect(url_for("login"))
    return render_template("home.html", usuario=session["usuario"], admin=session["admin"])


# === ESTOQUE (listar produtos) ===
@app.route("/estoque")
def estoque():
    if "usuario" not in session:
        return redirect(url_for("login"))

    try:
        # pegar todos os produtos
        produtos = supabase.table("produtos_fastacai").select("*").execute().data
    except Exception:
        produtos = []

    # buscar fornecedores
    fornecedores = {}
    if produtos:
        fornecedores_ids = [p["fornecedor_id"] for p in produtos if p.get("fornecedor_id")]
        if fornecedores_ids:
            fornecedores_data = (
                supabase.table("fornecedores_fastacai")
                .select("id, nome, telefone")
                .in_("id", fornecedores_ids)
                .execute()
            )
            fornecedores = {f["id"]: f for f in fornecedores_data.data}

    # buscar categorias
    categorias_data = supabase.table("categorias_fastacai").select("id, nome").execute().data
    categorias = {c["id"]: c["nome"] for c in categorias_data}

    # buscar unidades
    unidades_data = supabase.table("unidades_fastacai").select("id, nome").execute().data
    unidades = {u["id"]: u["nome"] for u in unidades_data}

    return render_template(
        "estoque.html",
        produtos=produtos,
        fornecedores=fornecedores,
        categorias=categorias,
        unidades=unidades
    )


# === CADASTRO DE PRODUTO (ADMIN) ===
@app.route("/cadastro-estoque", methods=["GET", "POST"])
def cadastro_estoque():
    if "usuario" not in session:
        return redirect(url_for("login"))

    if not session.get("admin"):
        return redirect(url_for("estoque"))

    # --- Fornecedores ---
    fornecedores_data = supabase.table("fornecedores_fastacai").select("id, nome").execute().data
    fornecedores = {f["id"]: f["nome"] for f in fornecedores_data}

    # --- Categorias ---
    categorias_data = supabase.table("categorias_fastacai").select("id, nome").execute().data

    # --- Unidades ---
    unidades_data = supabase.table("unidades_fastacai").select("id, nome").execute().data

    mensagem = None
    erro = None

    if request.method == "POST":
        if "delete_id" in request.form:  # Exclusão
            delete_id = int(request.form["delete_id"])
            try:
                supabase.table("produtos_fastacai").delete().eq("id", delete_id).execute()
                mensagem = "Produto excluído com sucesso!"
            except Exception as e:
                erro = f"Erro ao excluir: {e}"

        else:  # Cadastro
            nome_item = request.form["nome_item"]
            quantidade_minima = int(request.form["quantidade_minima"])
            quantidade_pedido = int(request.form["quantidade_pedido"])
            fornecedor_id = int(request.form["fornecedor_id"])
            categoria_id = int(request.form["categoria_id"])
            unidade_id = int(request.form["unidade_id"])

            # Upload da foto
            foto_url = None
            foto = request.files.get("foto")
            if foto:
                file_bytes = foto.read()
                safe_name = slugify(nome_item)
                path = f"produtos/{safe_name}.png"

                try:
                    supabase.storage.from_("fast_acai").upload(
                        path=path,
                        file=file_bytes,
                        file_options={"content-type": "image/png", "upsert": "true"}
                    )
                    foto_url = supabase.storage.from_("fast_acai").get_public_url(path)
                except Exception as e:
                    erro = f"Erro ao subir imagem: {e}"

            if not erro:
                try:
                    supabase.table("produtos_fastacai").insert({
                        "nome": nome_item,
                        "quantidade_minima": quantidade_minima,
                        "quantidade_pedido": quantidade_pedido,
                        "fornecedor_id": fornecedor_id,
                        "categoria_id": categoria_id,
                        "unidade_id": unidade_id,
                        "foto": foto_url
                    }).execute()
                    mensagem = "Produto cadastrado com sucesso!"
                except Exception as e:
                    erro = f"Erro: {e}"

    # --- Buscar produtos ---
    produtos_data = supabase.table("produtos_fastacai").select("*").execute().data

    # Organizar produtos por categoria
    produtos_por_categoria = {}
    for cat in categorias_data:
        cat_id = cat["id"]
        produtos_por_categoria[cat_id] = {
            "categoria": cat["nome"],
            "produtos": [p for p in produtos_data if p.get("categoria_id") == cat_id]
        }

    return render_template(
        "cadastro_estoque.html",
        fornecedores=fornecedores_data,
        categorias=categorias_data,
        unidades=unidades_data,
        produtos_por_categoria=produtos_por_categoria,
        fornecedores_dict=fornecedores,
        mensagem=mensagem,
        erro=erro
    )

    
@app.route("/cadastro-unidade", methods=["GET", "POST"])
def cadastro_unidade():
    if "usuario" not in session:
        return redirect(url_for("login"))

    if not session.get("admin"):
        return redirect(url_for("estoque"))

    mensagem = None
    erro = None

    if request.method == "POST":
        if "nome" in request.form:  # Cadastro
            nome = request.form["nome"]

            try:
                supabase.table("unidades_fastacai").insert({"nome": nome}).execute()
                mensagem = "Unidade cadastrada com sucesso!"
            except Exception as e:
                erro = f"Erro: {e}"

        elif "delete_id" in request.form:  # Exclusão
            delete_id = request.form["delete_id"]
            try:
                supabase.table("unidades_fastacai").delete().eq("id", delete_id).execute()
                mensagem = "Unidade excluída com sucesso!"
            except Exception as e:
                erro = f"Erro ao excluir: {e}"

    # Buscar todas as unidades
    unidades = supabase.table("unidades_fastacai").select("id, nome").execute().data

    return render_template(
        "cadastro_unidade.html",
        unidades=unidades,
        mensagem=mensagem,
        erro=erro
    )


# === CADASTRO DE FORNECEDOR (ADMIN) ===
@app.route("/cadastro-fornecedor", methods=["GET", "POST"])
def cadastro_fornecedor():
    if "usuario" not in session:
        return redirect(url_for("login"))

    if not session.get("admin"):
        return redirect(url_for("estoque"))

    mensagem = None
    erro = None

    if request.method == "POST":
        if "nome" in request.form:  # Cadastro
            nome = request.form["nome"]
            telefone = request.form["telefone"]

            try:
                supabase.table("fornecedores_fastacai").insert({
                    "nome": nome,
                    "telefone": telefone
                }).execute()
                mensagem = "Fornecedor cadastrado com sucesso!"
            except Exception as e:
                erro = f"Erro: {e}"

        elif "delete_id" in request.form:  # Exclusão
            delete_id = request.form["delete_id"]
            try:
                supabase.table("fornecedores_fastacai").delete().eq("id", delete_id).execute()
                mensagem = "Fornecedor excluído com sucesso!"
            except Exception as e:
                erro = f"Erro ao excluir: {e}"

    # Buscar todos os fornecedores
    fornecedores = supabase.table("fornecedores_fastacai").select("id, nome, telefone").execute().data

    return render_template(
        "cadastro_fornecedor.html",
        fornecedores=fornecedores,
        mensagem=mensagem,
        erro=erro
    )


@app.route("/cadastro-categoria", methods=["GET", "POST"])
def cadastro_categoria():
    if "usuario" not in session:
        return redirect(url_for("login"))

    if not session.get("admin"):
        return redirect(url_for("estoque"))

    mensagem = None
    erro = None

    if request.method == "POST":
        if "nome" in request.form:  # Cadastro
            nome = request.form["nome"]

            try:
                supabase.table("categorias_fastacai").insert({"nome": nome}).execute()
                mensagem = "Categoria cadastrada com sucesso!"
            except Exception as e:
                erro = f"Erro: {e}"

        elif "delete_id" in request.form:  # Exclusão
            delete_id = request.form["delete_id"]
            try:
                supabase.table("categorias_fastacai").delete().eq("id", delete_id).execute()
                mensagem = "Categoria excluída com sucesso!"
            except Exception as e:
                erro = f"Erro ao excluir: {e}"

    # Buscar todas as categorias
    categorias = supabase.table("categorias_fastacai").select("id, nome").execute().data

    return render_template(
        "cadastro_categoria.html",
        categorias=categorias,
        mensagem=mensagem,
        erro=erro
    )

# === REGISTRAR ESTOQUE (USUÁRIO) ===
import requests

@app.route("/registrar-estoque", methods=["GET", "POST"])
def registrar_estoque():
    if "usuario" not in session:
        return redirect(url_for("login"))

    # Buscar produtos
    result = supabase.table("produtos_fastacai").select(
        "id, nome, quantidade_minima, quantidade_pedido, fornecedor_id, categoria_id, unidade_id, foto"
    ).execute()
    produtos = result.data or []

    # Buscar categorias
    categorias_data = supabase.table("categorias_fastacai").select("id, nome").execute().data
    categorias = {c["id"]: c["nome"] for c in categorias_data}

    # Buscar unidades
    unidades_data = supabase.table("unidades_fastacai").select("id, nome").execute().data
    unidades = {u["id"]: u["nome"] for u in unidades_data}

    if request.method == "POST":
        pedidos_por_fornecedor = {}

        # Montar lista de pedidos
        for produto in produtos:
            qtd_atual = int(request.form.get(f"produto_{produto['id']}", 0))
            if qtd_atual < produto["quantidade_minima"]:
                fornecedor_id = produto["fornecedor_id"]
                if fornecedor_id not in pedidos_por_fornecedor:
                    pedidos_por_fornecedor[fornecedor_id] = []

                pedidos_por_fornecedor[fornecedor_id].append(
                    f"{produto['nome']} - {produto['quantidade_pedido']} {unidades.get(produto['unidade_id'], '')}"
                )

        fornecedores = {}
        if pedidos_por_fornecedor:
            fornecedores_ids = list(pedidos_por_fornecedor.keys())
            fornecedores_data = supabase.table("fornecedores_fastacai").select(
                "id, nome, telefone"
            ).in_("id", fornecedores_ids).execute()
            fornecedores = {f["id"]: f for f in fornecedores_data.data}

        registros = []

        # Registrar cada pedido no Supabase
        for fornecedor_id, itens in pedidos_por_fornecedor.items():
            fornecedor = fornecedores.get(fornecedor_id, {})
            pedido_str = "\n".join([f"{i+1} - {item}" for i, item in enumerate(itens)])

            registro = {
                "nome": fornecedor.get("nome"),
                "telefone": fornecedor.get("telefone"),
                "pedido": pedido_str,
                "status": "pendente",
                "unidade": session.get("unidade")
            }

            try:
                supabase.table("pedidos_fastacai").insert(registro).execute()
                registros.append({"fornecedor": fornecedor.get("nome"), "status": "Registrado"})
            except Exception as e:
                registros.append({"fornecedor": fornecedor.get("nome"), "status": f"Erro: {e}"})

        # 🚀 Acionar webhook apenas uma vez
        webhook_status = None
        if pedidos_por_fornecedor:
            try:
                webhook_url = os.getenv("WEBHOOK_URL")
                resp = requests.post(webhook_url, json={"acao": "processar_pedidos"}, timeout=10)
                if resp.status_code == 200:
                    webhook_status = "Webhook acionado com sucesso"
                else:
                    webhook_status = f"Webhook retornou erro {resp.status_code}"
            except Exception as e:
                webhook_status = f"Erro ao acionar webhook: {e}"

        return render_template(
            "lista_pedidos.html",
            respostas=registros,
            pedidos=pedidos_por_fornecedor,
            fornecedores=fornecedores,
            webhook_status=webhook_status
        )

    return render_template("registrar_estoque.html", produtos=produtos, categorias=categorias, unidades=unidades)



# === LOGOUT ===
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(debug=True)
