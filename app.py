from flask import Flask, render_template, url_for, flash, redirect, request, make_response, send_file, jsonify, send_from_directory, session
from flask_login import LoginManager, login_user, logout_user, current_user, login_required
from models import Usuario, Paciente, Consulta, ArquivoExame, FilaEspera, Configuracao
from forms import FormLogin, FormPaciente, FormAgenda, FormAtendimento
from database import db
from datetime import datetime, date, time, timedelta
from collections import defaultdict
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from sqlalchemy import func, extract, or_
from dateutil.relativedelta import relativedelta
from fpdf import FPDF
from dotenv import load_dotenv
from functools import wraps
import io
import os
import re
import requests 
import base64

load_dotenv()

app = Flask(__name__)

@app.after_request
def adicionar_cabecalhos_seguranca(resposta):
    # 1. Proteção contra Clickjacking
    resposta.headers['X-Frame-Options'] = 'SAMEORIGIN'
    
    # 2. Guarda-Costas contra injeção de arquivos e farejadores
    resposta.headers['X-Content-Type-Options'] = 'nosniff'
    
    # 3. CSP Básico (permite seu site, bibliotecas externas comuns e scripts inline que já usa)
    resposta.headers['Content-Security-Policy'] = "default-src 'self' 'unsafe-inline' 'unsafe-eval' https: http: data:;"
    
    return resposta

app.config['SECRET_KEY'] = os.getenv('SECRET_KEY')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SESSION_COOKIE_SECURE'] = True      # Só trafega cookie se a conexão for HTTPS (cadeado fechado)
app.config['SESSION_COOKIE_HTTPONLY'] = True    # Impede que scripts de hackers roubem o cookie
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'   # Impede o roubo de sessão através de abas falsas

# CONFIGURAÇÃO DE CAMINHOS SEGUROS (EASYPANEL E VS CODE) 
os.makedirs(app.instance_path, exist_ok=True)
pasta_uploads = os.path.join(app.instance_path, 'uploads')
os.makedirs(pasta_uploads, exist_ok=True)
app.config['UPLOAD_FOLDER'] = pasta_uploads

url_banco = os.getenv('DATABASE_URL')

if not url_banco:
    raise ValueError("ERRO FATAL: A variável de ambiente DATABASE_URL não foi encontrada!")

app.config['SQLALCHEMY_DATABASE_URI'] = url_banco

# Inicialização do Banco
db.init_app(app)

# Configuração do Login
login_manager = LoginManager(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(usuario_id):
    return db.session.get(Usuario, int(usuario_id)) 

# --- FUNÇÕES AUXILIARES ---

# cabeçalho com a logo padronizada
def adicionar_logo_padrao(pdf):
    try:
        logo_path = os.path.join(app.static_folder, 'logo_receita.png')
        pdf.image(logo_path, x=77, y=10, w=55)
    except Exception as e:
        
        print(f"Aviso: Não foi possível carregar a logo no PDF. Erro: {e}")
    pdf.ln(35)

# padroniza o rodapé em todos os documentos com dados dinâmicos do banco
def adicionar_rodape_padrao(pdf):
    config = Configuracao.query.first()
    
    # Cria fallbacks (textos de segurança) caso a tabela esteja vazia
    medico = config.nome_medico if config and config.nome_medico else "Dr(a). Padrão"
    especialidade = config.especialidade if config and config.especialidade else "Especialidade"
    crm = config.crm if config and config.crm else "000.000-UF"
    clinica = config.nome_clinica if config and config.nome_clinica else "Clínica Padrão"
    
    # Corrigido para .endereco_clinica
    endereco = config.endereco_clinica if config and config.endereco_clinica else "Endereço não configurado"

    pdf.set_y(-40)
    
    # 1. Nome do Médico(a)
    pdf.set_font("helvetica", "B", 10)
    pdf.set_text_color(0, 0, 0) 
    pdf.cell(0, 5, medico, ln=True, align="C")
    
    # 2. Especialidade e CRM
    pdf.set_font("helvetica", "", 9)
    pdf.cell(0, 5, f"{especialidade} - CRM {crm}", ln=True, align="C")
    
    # 3. Nome da Clínica (Cinza)
    pdf.set_font("helvetica", "I", 8)
    pdf.set_text_color(100, 100, 100) 
    pdf.cell(0, 4, clinica, ln=True, align="C")
    
    # 4. Endereço (Cinza)
    pdf.cell(0, 4, endereco, ln=True, align="C")

def enviar_documento_n8n(paciente, pdf_bytes, nome_documento, meio_envio):  
    try:
        # 1. Transforma o PDF em Base64
        pdf_base64 = base64.b64encode(pdf_bytes).decode('utf-8')
        
        # 2. Limpa o telefone para o padrão Evolution API (Ex: (41) 99999-9999 -> 5541999999999)
        telefone_limpo = re.sub(r'\D', '', paciente.celular) if paciente.celular else ""
        # Adiciona o 55 do Brasil se o número for apenas o DDD + Celular (10 ou 11 dígitos)
        if len(telefone_limpo) == 10 or len(telefone_limpo) == 11:
            telefone_limpo = f"55{telefone_limpo}"
        
        # 3. Prepara o pacote inteligente
        dados = {
            "acao": meio_envio, 
            "nome_paciente": paciente.nome,
            "telefone": telefone_limpo,
            "email": paciente.email,
            "arquivo_base64": pdf_base64,
            "nome_arquivo": f"{nome_documento}_{paciente.nome.replace(' ', '_')}.pdf",
            "mensagem": f"Olá, {paciente.nome}! Aqui está o seu documento: {nome_documento}, enviado pela Clínica NeuroLumen."
        }
        
        # --- ATENÇÃO: COLE A SUA URL DE PRODUÇÃO AQUI ---
        url_n8n = os.getenv('URL_N8N')
        
        # 4. Dispara para o n8n
        resposta = requests.post(url_n8n, json=dados, timeout=10)
        
        # 5. O Dedo-Duro (Se der erro, avisa no Log)
        if resposta.status_code != 200:
            print(f"ERRO NO N8N - Status: {resposta.status_code} | Resposta: {resposta.text}", flush=True)
            
        return resposta.status_code == 200
        
    except Exception as e:
        print(f"FALHA GERAL AO ENVIAR PARA O N8N: {e}", flush=True)
        return False

def gerar_pdf_core(tipo, paciente, data_doc, conteudo, dias=0, cid='', acompanhante='', obs=''):
    """
    Motor central de geração de PDFs do NeuroLumen.
    Centraliza a lógica de Receita, Exame, Atestado, Laudo e Declaração.
    """
    pdf = FPDF()
    pdf.add_page()
    pdf.set_margins(15, 15, 15)
    adicionar_logo_padrao(pdf)

    # 1. Título do Documento
    pdf.set_font("helvetica", "B", 18)
    titulos = {
        'receita': 'RECEITUÁRIO',
        'exame': 'SOLICITAÇÃO DE EXAMES',
        'atestado': 'ATESTADO MÉDICO',
        'laudo': 'LAUDO MÉDICO',
        'declaracao': 'DECLARAÇÃO DE ACOMPANHAMENTO'
    }
    pdf.cell(0, 10, titulos.get(tipo, 'DOCUMENTO MÉDICO'), ln=True, align="C")
    pdf.ln(10)

    # 2. Cabeçalho Padrão do Paciente
    pdf.set_fill_color(245, 245, 245)
    pdf.set_font("helvetica", "B", 11)
    nome_p = paciente.nome.upper().encode('latin-1', 'ignore').decode('latin-1')
    pdf.cell(0, 10, f" PACIENTE: {nome_p}", ln=True, fill=True)

    pdf.set_font("helvetica", "", 10)
    cpf_p = paciente.cpf
    # Mantém a formatação correta do CPF
    cpf_formatado = f"{cpf_p[:3]}.{cpf_p[3:6]}.{cpf_p[6:9]}-{cpf_p[9:]}" if cpf_p and len(cpf_p) == 11 else (cpf_p or "Não informado")
    data_str = data_doc.strftime('%d/%m/%Y') if hasattr(data_doc, 'strftime') else data_doc
    pdf.cell(0, 7, f" CPF: {cpf_formatado} | Data: {data_str}", ln=True)
    pdf.ln(5)

    # 3. Lógica Específica de Conteúdo
    pdf.set_font("helvetica", "", 12)
    
    if tipo == 'receita':
        pdf.set_font("helvetica", "BU", 12)
        pdf.cell(0, 10, "USO: Interno", ln=True)
        pdf.ln(2)
        texto_limpo = (conteudo or "").encode('latin-1', 'ignore').decode('latin-1')
        blocos = texto_limpo.replace('\r', '').split('\n\n')
        for bloco in blocos:
            linhas = bloco.strip().split('\n')
            if not linhas or linhas[0].strip() == '': continue
            linha_remedio, instrucoes = linhas[0], linhas[1:]
            
            nome_rem, qtd = linha_remedio.rsplit('-', 1) if '-' in linha_remedio else (linha_remedio, "")
            
            pdf.set_font("helvetica", "I", 12)
            pdf.cell(pdf.get_string_width(nome_rem.strip()) + 2, 8, nome_rem.strip())
            if qtd:
                pdf.set_font("helvetica", "", 11)
                x_start, x_end = pdf.get_x() + 2, 195 - pdf.get_string_width(qtd.strip()) - 2
                pdf.line(x_start, pdf.get_y() + 6, x_end, pdf.get_y() + 6)
                pdf.set_x(x_end + 2)
                pdf.cell(0, 8, qtd.strip(), ln=True)
            else: pdf.ln(8)
            
            pdf.set_font("courier", "", 10)
            for inst in instrucoes:
                pdf.set_x(15)
                pdf.multi_cell(0, 5, inst)
            pdf.ln(5)

    elif tipo == 'exame':
        pdf.set_font("helvetica", "B", 12)
        pdf.cell(0, 10, "Exames solicitados:", ln=True)
        pdf.set_font("helvetica", "", 12)
        pdf.multi_cell(0, 8, (conteudo or "Nenhum exame solicitado.").encode('latin-1', 'ignore').decode('latin-1'))

    elif tipo == 'atestado':
        texto_dias = f"por um período de {dias} dia(s) a partir desta data." if str(dias) != '0' else "nesta data."
        texto_base = (f"Atesto, para os devidos fins, que o(a) Sr(a). {paciente.nome}, portador(a) do CPF {paciente.cpf}, "
                      f"foi atendido(a) em consulta médica e necessita de afastamento {texto_dias} {obs}")
        pdf.multi_cell(0, 10, texto_base.encode('latin-1', 'ignore').decode('latin-1'), align="J")
        if cid:
            pdf.ln(10)
            pdf.set_font("helvetica", "B", 12)
            pdf.cell(0, 10, f"CID: {cid.upper()}", ln=True)

    elif tipo == 'laudo':
        pdf.multi_cell(0, 7, (conteudo or "").encode('latin-1', 'ignore').decode('latin-1'), align="J")
        if cid:
            pdf.ln(5)
            pdf.set_font("helvetica", "B", 11)
            pdf.cell(0, 10, f"CID Referência: {cid.upper()}", ln=True)

    elif tipo == 'declaracao':
        texto_base = (f"Declaro que o(a) Sr(a). {acompanhante}, esteve presente nesta clínica atuando como acompanhante "
                      f"do(a) paciente {paciente.nome}, portador(a) do CPF {paciente.cpf}, em consulta realizada nesta data. {obs}")
        pdf.multi_cell(0, 10, texto_base.encode('latin-1', 'ignore').decode('latin-1'), align="J")

    # 4. Rodapé e Data (Comum a todos)
    if tipo != 'receita' and tipo != 'exame': # Atestado, Laudo e Declaração levam data por extenso no fim
        hoje = date.today()
        meses = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]
        pdf.ln(15)
        pdf.set_font("helvetica", "", 11)
        pdf.cell(0, 10, f"Curitiba, {hoje.day} de {meses[hoje.month-1]} de {hoje.year}", ln=True, align="C")

    adicionar_rodape_padrao(pdf)
    return bytes(pdf.output())

# --- O DISTRIBUIDOR DE VARIÁVEIS ---
@app.context_processor
def injetar_configuracoes():
    try:
        # Pega a configuração do banco
        config = Configuracao.query.first()
        # Se for a primeira vez rodando, cria uma configuração padrão
        if not config:
            config = Configuracao()
            db.session.add(config)
            db.session.commit()
        return dict(config_clinica=config)
    except:
        # Previne erros caso a tabela ainda não tenha sido criada
        return dict(config_clinica=None)
    
# ------ ROTAS PRINCIPAIS ---------
@app.route('/configuracoes', methods=['GET', 'POST'])
@login_required
def configuracoes():
    config = Configuracao.query.first()
    if not config:
        config = Configuracao()
        db.session.add(config)
        db.session.commit()

    if request.method == 'POST':
        config.nome_clinica = request.form.get('nome_clinica')
        config.nome_medico = request.form.get('nome_medico')
        config.especialidade = request.form.get('especialidade')
        config.telefone_contato = request.form.get('telefone_contato')
        config.endereco_clinica = request.form.get('endereco_clinica')
        config.email_contato = request.form.get('email_contato')
        config.crm = request.form.get('crm')
        
        db.session.commit()
        flash('Configurações atualizadas com sucesso!', 'success')
        return redirect(url_for('index'))

    return render_template('configuracoes.html', config=config)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
        
    form = FormLogin() 
    
    if form.validate_on_submit():
        usuario = Usuario.query.filter_by(email=form.email.data).first()
        
        if usuario and check_password_hash(usuario.senha_hash, form.senha.data): 
            login_user(usuario)
            return redirect(url_for('index'))
        else:
            flash('E-mail ou senha incorretos. Tente novamente.', 'danger')
            
    return render_template('login.html', form=form)

@app.route('/')
@login_required
def index():
    # Total estático de pacientes cadastrados no sistema
    total_pacientes = Paciente.query.count()
    
    # DADOS DO GRÁFICO (Baseado nos Atendimentos/Consultas)
    total_particular = Consulta.query.filter_by(convenio_utilizado='Particular').count()
    
    # Conta quantas consultas foram por Convênio (excluindo os particulares e os que não informaram)
    total_convenio = Consulta.query.filter(
        Consulta.convenio_utilizado != 'Particular',
        Consulta.convenio_utilizado != None
    ).count()

    data_atual = date.today()
    
    # Calcula a segunda-feira da semana atual
    inicio_semana = data_atual - timedelta(days=data_atual.weekday())
    # Calcula o domingo da semana atual
    fim_semana = inicio_semana + timedelta(days=6)

    # busca no bd TODAS as consultas da semana
    consultas_query = Consulta.query.filter(
        db.func.date(Consulta.data) >= inicio_semana,
        db.func.date(Consulta.data) <= fim_semana
    ).order_by(Consulta.data).all()

    # Agrupar os pacientes por dia
    agenda_agrupada = defaultdict(list)
    for consulta in consultas_query:
        agenda_agrupada[consulta.data.date()].append(consulta)
    
    # Converte para uma lista ordenada pelas datas: [(data, [consultas]), ...]
    agenda_semana = sorted(agenda_agrupada.items())

    return render_template('dashboard.html', 
                           total_pacientes=total_pacientes,
                           total_particular=total_particular,
                           total_convenio=total_convenio,
                           agenda_semana=agenda_semana,
                           inicio_semana=inicio_semana,
                           fim_semana=fim_semana)

@app.route('/logout')
@login_required
def logout():
    logout_user()

    session.clear() 
    
    flash('Você saiu do sistema com segurança.', 'info') 
    
    return redirect(url_for('login'))

@app.route('/paciente/novo', methods=['GET', 'POST'])
@login_required
def novo_paciente():
    form = FormPaciente()

    if form.validate_on_submit():
        # LIMPEZA DO CPF
        cpf_digitado = form.cpf.data
        cpf_limpo = re.sub(r'\D', '', cpf_digitado)

        # Verifica se o CPF já existe 
        cpf_existente = Paciente.query.filter_by(cpf=cpf_limpo).first() or Paciente.query.filter_by(cpf=cpf_digitado).first()
        
        if cpf_existente:
            flash(f'O CPF {cpf_digitado} já está cadastrado. Verifique os dados abaixo.', 'info')
            return redirect(url_for('conferir_paciente', id=cpf_existente.id))

        # Cria o objeto Paciente
        novo = Paciente(
            nome=form.nome.data.upper(),
            cpf=cpf_limpo, 
            rg=form.rg.data,
            nascimento=form.nascimento.data,
            sexo=form.sexo.data,
            estado_civil=form.estado_civil.data,
            profissao=form.profissao.data,
            celular=form.celular.data,
            email=form.email.data,
            cep=form.cep.data,
            endereco=form.endereco.data,
            numero=form.numero.data,
            alergias=request.form.get('alergias'),
            observacoes=form.observacoes.data,
            status='Ativo'
        )

        try:
            db.session.add(novo)
            db.session.commit()
            flash(f'Paciente {novo.nome} cadastrado com sucesso!', 'success')
            return redirect(url_for('novo_agendamento', paciente_id=novo.id))
        except Exception as e:
            db.session.rollback()
            flash(f'Erro ao salvar no banco de dados: {e}', 'danger')

    elif request.method == 'POST':
        for campo, erros in form.errors.items():
            for erro in erros:
                flash(f'{erro}', 'warning')

    return render_template('cadastro_paciente.html', form=form)

@app.route('/consulta/<int:id_consulta>/iniciar')
@login_required
def iniciar_consulta(id_consulta):

    consulta = Consulta.query.get_or_404(id_consulta)
    paciente = consulta.paciente
    cadastro_incompleto = not paciente.alergias or not paciente.sexo or not paciente.rg

    if cadastro_incompleto:
        flash("Atenção: Finalize o acolhimento e confirme alergias antes de iniciar o prontuário.", "warning")
        return redirect(url_for('acolhimento_consulta', id_consulta=consulta.id))
    else:
        return redirect(url_for('atender', consulta_id=consulta.id))
    
@app.route('/consulta/<int:id_consulta>/acolhimento', methods=['GET', 'POST'])
@login_required
def acolhimento_consulta(id_consulta):
    consulta = Consulta.query.get_or_404(id_consulta)
    paciente = consulta.paciente

    if request.method == 'POST':
        # Lógica do Titular vs Dependente
        novo_nome = request.form.get('nome')
        
        if novo_nome and novo_nome.strip().upper() != paciente.nome.strip().upper():
            # Se o nome mudou, guarda o antigo nas observações e atualiza o principal
            observacao_antiga = paciente.observacoes or ""
            nota_responsavel = f"Responsável pelo agendamento original: {paciente.nome}"
            
            # Se já tiver alguma observação, pula uma linha e adiciona a nota
            if observacao_antiga:
                paciente.observacoes = f"{observacao_antiga}\n{nota_responsavel}"
            else:
                paciente.observacoes = nota_responsavel
                
            # Atualiza o nome oficial do paciente
            paciente.nome = novo_nome.strip().upper()

        # Atualiza os dados cadastrais e clínicos
        paciente.alergias = request.form.get('alergias', 'Nega alergias')
        paciente.sexo = request.form.get('sexo')
        paciente.endereco = request.form.get('endereco')
        paciente.rg = request.form.get('rg')
        paciente.celular = request.form.get('celular')
        paciente.email = request.form.get('email')
        paciente.cep = request.form.get('cep')
        paciente.numero = request.form.get('numero')
        paciente.estado_civil = request.form.get('estado_civil')
        paciente.profissao = request.form.get('profissao')
        
        # Atualiza os dados transacionais (Financeiro exclusivo Desta Consulta)
        consulta.convenio_utilizado = request.form.get('convenio_utilizado')
        consulta.valor_cobrado = float(request.form.get('valor_cobrado', 0.0))
        consulta.status = 'Em Atendimento' 
        
        db.session.commit()
        
        flash("Acolhimento finalizado. Pode iniciar o atendimento.", "success")
        return redirect(url_for('atender', consulta_id=consulta.id))

    ultima_consulta = Consulta.query.filter(
        Consulta.paciente_id == paciente.id,
        Consulta.id != consulta.id,
        Consulta.status == 'Concluído'
    ).order_by(Consulta.data.desc()).first()

    # Define os valores sugeridos baseados no histórico
    if ultima_consulta:
        convenio_sugerido = ultima_consulta.convenio_utilizado
        valor_sugerido = ultima_consulta.valor_cobrado
    else:
        # Padrão para pacientes que estão vindo pela primeira vez
        convenio_sugerido = 'Particular'
        valor_sugerido = 300.00

    return render_template('acolhimento.html', 
                           consulta=consulta, 
                           paciente=paciente,
                           convenio_sugerido=convenio_sugerido,
                           valor_sugerido=valor_sugerido)

@app.route('/api/eventos')
@login_required
def api_eventos():
    consultas = Consulta.query.all()
    eventos = []
    
    for c in consultas:
        status_real = c.status if c.status else 'Agendado'
        
        # Checa o título primeiro, para evitar o erro do "NoneType"
        if status_real == 'Bloqueado':
            titulo = c.queixa if c.queixa else "Horário Bloqueado"
        else:
            titulo = c.paciente.nome.title() if c.paciente else "Paciente Removido"
        
        eventos.append({
            'id': c.id,
            'title': titulo,
            'start': c.data.isoformat(),
            'extendedProps': {
                'status': status_real 
            }
        })
        
    return jsonify(eventos)

@app.route('/agendamento/novo', methods=['GET', 'POST'])
@login_required
def novo_agendamento():
    # Pega o ID do paciente se ele vier pela URL
    paciente_id = request.args.get('paciente_id', type=int)

    # Instancia o formulário 
    form = FormAgenda()

    pacientes = Paciente.query.order_by(Paciente.nome).all()
        
    # Cria a lista com o visual limpo e o CPF formatado
    opcoes = []
    for p in pacientes:
        if p.cpf and len(p.cpf) == 11:
            cpf_formatado = f"{p.cpf[:3]}.{p.cpf[3:6]}.{p.cpf[6:9]}-{p.cpf[9:]}"
            texto_exibicao = f"{p.nome.upper()} - {cpf_formatado}"
        elif p.cpf:
            texto_exibicao = f"{p.nome.upper()} - {p.cpf}"
        else:
            texto_exibicao = p.nome.upper()
            
        opcoes.append((p.id, texto_exibicao))
        
    form.paciente_id.choices = opcoes

    # Processamento do formulário
    if form.validate_on_submit():
        try:
            hora_escolhida = form.hora.data
            hora_abertura = time(8, 0) 
            hora_fechamento = time(19, 0) 
            
            if hora_escolhida < hora_abertura or hora_escolhida > hora_fechamento:
                flash('Horário inválido! A clínica funciona apenas das 08:00 às 19:00.', 'warning')
                return render_template('novo_agendamento.html', form=form)

            data_hora = datetime.combine(form.data.data, form.hora.data)

            # Trava do Passado
            if data_hora < datetime.now():
                flash('Não é possível agendar uma consulta em uma data/hora que já passou.', 'warning')
                return render_template('novo_agendamento.html', form=form)

            # Busca qualquer registro no mesmo horário que não esteja cancelado ou marcado como falta
            conflito = Consulta.query.filter(
                Consulta.data == data_hora,
                Consulta.status.notin_(['Cancelado', 'Faltou', 'Falta'])
            ).first()

            if conflito:
                if conflito.status == 'Bloqueado':
                    flash(f'ERRO: O horário das {data_hora.strftime("%H:%M")} está BLOQUEADO na agenda (Período bloqueado pelo médico).', 'danger')
                else:
                    flash(f'ERRO: Já existe um atendimento marcado para as {data_hora.strftime("%H:%M")}.', 'warning')
                
                return render_template('novo_agendamento.html', form=form)

            nova_consulta = Consulta(
                data=data_hora,
                paciente_id=form.paciente_id.data,
                status='Agendado'
            )

            db.session.add(nova_consulta)
            db.session.commit()

            flash('Consulta agendada com sucesso!', 'success')
            return redirect(url_for('agenda'))

        except Exception as e:
            db.session.rollback()
            print(f"Erro ao agendar: {e}")
            flash('Erro ao salvar agendamento.', 'danger')
            
    elif request.method == 'POST':
        for campo, erros in form.errors.items():
            for erro in erros:
                flash(f'Erro no campo {campo}: {erro}', 'warning')

    return render_template('novo_agendamento.html', form=form)

@app.route('/agenda')
@login_required
def agenda():
    if not current_user.is_authenticated:
        return redirect(url_for('login'))

    data_filtro = request.args.get('data_filtro', '')

    if data_filtro:
        # filtra data
        data_obj = datetime.strptime(data_filtro, '%Y-%m-%d').date()
        consultas = Consulta.query.filter(db.func.date(Consulta.data) == data_obj).order_by(Consulta.data.asc()).all()
        titulo = f"Consultas do dia {data_obj.strftime('%d/%m/%Y')}"
    else:
        # Mostra tudo de hoje em diante
        hoje = date.today()
        consultas = Consulta.query.filter(db.func.date(Consulta.data) >= hoje).order_by(Consulta.data.asc()).all()
        titulo = "Próximos Agendamentos"

    return render_template('agenda.html', consultas=consultas, titulo=titulo, data_hoje=date.today())

@app.route('/agenda/excluir/<int:id>', methods=['POST'])
@login_required
def excluir_agendamento(id):
    consulta = Consulta.query.get_or_404(id)
    
    try:
        if consulta.paciente:
            mensagem = f"Agendamento de {consulta.paciente.nome} excluído."
        else:
            mensagem = "Horário da agenda liberado com sucesso."

        db.session.delete(consulta)
        db.session.commit()
        
        flash(mensagem, 'success')
        
    except Exception as e:
        db.session.rollback() 
        flash(f'Erro ao tentar excluir: {str(e)}', 'danger')
        
    return redirect(url_for('agenda'))

@app.route('/agenda/liberar', methods=['POST'])
@login_required
def liberar_agenda():
    data_str = request.form.get('data_liberar')
    
    if not data_str:
        flash('Selecione uma data para liberar.', 'danger')
        return redirect(url_for('agenda'))
    
    data_obj = datetime.strptime(data_str, '%Y-%m-%d').date()
    
    # Busca TODOS os bloqueios desse dia específico
    bloqueios = Consulta.query.filter(
        db.func.date(Consulta.data) == data_obj,
        Consulta.status == 'Bloqueado'
    ).all()
    
    if not bloqueios:
        flash(f'Nenhum bloqueio encontrado no dia {data_obj.strftime("%d/%m/%Y")}.', 'info')
        return redirect(url_for('agenda'))
        
    for b in bloqueios:
        db.session.delete(b)
        
    db.session.commit()
    flash(f'Sucesso! {len(bloqueios)} horários de bloqueio foram removidos no dia {data_obj.strftime("%d/%m/%Y")}.', 'success')
    
    return redirect(url_for('agenda'))

@app.route('/agendamento/editar/<int:id>', methods=['GET', 'POST'])
@login_required
def editar_agendamento(id):

    consulta = Consulta.query.get_or_404(id)
    # Busca todos os pacientes para preencher a lista
    pacientes = Paciente.query.order_by(Paciente.nome).all()

    if request.method == 'POST':
        # Pega os novos dados do formulário
        data_str = request.form.get('data')
        from datetime import datetime
        consulta.data = datetime.strptime(data_str, '%Y-%m-%dT%H:%M')

        db.session.commit()
        flash('Horário alterado com sucesso!', 'success')
        return redirect(url_for('index'))

    return render_template('editar_agendamento.html', consulta=consulta, pacientes=pacientes)

@app.route('/agenda/bloquear', methods=['POST'])
@login_required
def bloquear_agenda():
    data_inicio_str = request.form.get('data_inicio')
    data_fim_str = request.form.get('data_fim')
    hora_inicio_str = request.form.get('hora_inicio')
    hora_fim_str = request.form.get('hora_fim')
    motivo = request.form.get('motivo', 'Bloqueio administrativo')

    if not data_inicio_str or not data_fim_str:
        flash('As datas de início e fim são obrigatórias.', 'danger')
        return redirect(url_for('agenda'))

    data_inicio = datetime.strptime(data_inicio_str, '%Y-%m-%d').date()
    data_fim = datetime.strptime(data_fim_str, '%Y-%m-%d').date()
    
    inicio_t = datetime.strptime(hora_inicio_str, '%H:%M').time()
    fim_t = datetime.strptime(hora_fim_str, '%H:%M').time()

    dia_atual = data_inicio
    intervalo_minutos = 60

    # Loop para percorrer cada dia do intervalo
    while dia_atual <= data_fim:
        if dia_atual.weekday() < 5: 
            momento_vaga = datetime.combine(dia_atual, inicio_t)
            momento_limite = datetime.combine(dia_atual, fim_t)

            # Loop para criar os slots de hora em hora dentro do dia
            while momento_vaga < momento_limite:
                conflito = Consulta.query.filter_by(data=momento_vaga).first()
                
                if not conflito:
                    novo_bloqueio = Consulta(
                        data=momento_vaga,
                        status='Bloqueado',
                        queixa=f"BLOQUEIO: {motivo}",
                        paciente_id=None
                    )
                    db.session.add(novo_bloqueio)
                
                momento_vaga += timedelta(minutes=intervalo_minutos)
        
        dia_atual += timedelta(days=1)

    db.session.commit()
    flash('Período bloqueado com sucesso na agenda.', 'success')
    return redirect(url_for('agenda'))

@app.route('/atender/<int:consulta_id>', methods=['GET', 'POST'])
@login_required
def atender(consulta_id):
    consulta = Consulta.query.get_or_404(consulta_id)
    paciente = consulta.paciente

    # Vincula o formulário ao objeto 'consulta'
    form = FormAtendimento(obj=consulta)

    if form.validate_on_submit():
        try:
            consulta.queixa = form.queixa.data
            consulta.exame_neuro = form.exame_neuro.data
            consulta.retorno_meses = form.retorno_meses.data
            consulta.status = 'Concluído'

            if form.retorno_meses.data and form.retorno_meses.data > 0:
                # Calcula a data exata do contato: Hoje + X meses
                data_alvo = date.today() + relativedelta(months=form.retorno_meses.data)
                consulta.data_contato_retorno = data_alvo
                consulta.retorno_meses = form.retorno_meses.data

            # Lógica de arquivos (Upload)
            if 'arquivos_exames' in request.files:
                files = request.files.getlist('arquivos_exames')
                
                # Garante que a pasta de uploads existe antes de tentar salvar
                pasta_uploads = app.config['UPLOAD_FOLDER']
                if not os.path.exists(pasta_uploads):
                    os.makedirs(pasta_uploads)

                for file in files:
                    if file and file.filename != '':                     
                        filename = secure_filename(f"{consulta.id}_{file.filename}")
                        upload_path = os.path.join(pasta_uploads, filename)
                        file.save(upload_path)

                        novo_arq = ArquivoExame(nome_arquivo=filename, consulta_id=consulta.id)
                        db.session.add(novo_arq)

            db.session.commit()
            flash('Evolução clínica salva! Agora você pode gerar os documentos.', 'success')
            return redirect(url_for('impressos', consulta_id=consulta.id))

        except Exception as e:
            db.session.rollback()
            print(f"ERRO CRÍTICO NO ATENDIMENTO: {str(e)}")
            flash(f'Erro ao salvar no banco de dados: {e}', 'danger')

    elif request.method == 'POST':
        print("=== WTFORMS RECUSOU O SALVAMENTO! MOTIVOS: ===")
        print(form.errors)
        flash('Não foi possível salvar. Verifique se preencheu os campos obrigatórios corretamente.', 'warning')

    num_atendimento = Consulta.query.filter(
        Consulta.paciente_id == paciente.id,
        Consulta.id <= consulta_id
    ).count()

    return render_template('atendimento.html',
                           consulta=consulta,
                           paciente=paciente,
                           form=form,
                           num_atendimento=num_atendimento)

@app.route('/impressos/<int:consulta_id>', methods=['GET', 'POST'])
@login_required
def impressos(consulta_id):
    consulta = Consulta.query.get_or_404(consulta_id)
    paciente = consulta.paciente
    form = FormAtendimento(obj=consulta)

    if request.method == 'POST':
        try:
            # 1. ATUALIZA OS DADOS DO BANCO (Apenas o que existe no banco)
            consulta.prescricao = request.form.get('prescricao')
            consulta.pedidos_exames = request.form.get('pedidos_exames')
            consulta.laudo_texto = request.form.get('laudo_texto')
            consulta.cid = request.form.get('cid')
            consulta.atestado_texto = request.form.get('atestado_texto')

            dias = request.form.get('atestado_dias')
            consulta.atestado_dias = int(dias) if dias and str(dias).isdigit() else 0

            db.session.commit()

            # Captura os campos voláteis (que não vão pro banco) direto do formulário
            nome_acompanhante_form = request.form.get('nome_acompanhante', '')
            declaracao_texto_form = request.form.get('declaracao_texto', '')

            # 2. CAPTURA A AÇÃO DOS BOTÕES
            acao_completa = request.form.get('acao', 'salvar_tudo')
            
            if acao_completa == 'salvar_tudo':
                flash('Prontuário atualizado com sucesso!', 'success')
                return redirect(url_for('historico_paciente', paciente_id=paciente.id))

            if '_' in acao_completa:
                meio, tipo = acao_completa.split('_', 1)
            else:
                meio, tipo = 'imprimir', 'receita'

            # 3. ROTEAMENTO PARA A TELA (NOVA ABA) - APENAS INDIVIDUAL
            if meio == 'imprimir':
                rotas_impressao = {
                    'receita': 'gerar_receita',
                    'exames': 'gerar_pedido_exame', 
                    'atestado': 'gerar_atestado',
                    'laudo': 'gerar_laudo', 
                    'declaracao': 'gerar_declaracao' 
                }
                rota = rotas_impressao.get(tipo)
                if rota:
                    # Passamos os dados voláteis via URL para a rota que gera o PDF
                    return redirect(url_for(rota, consulta_id=consulta.id, acompanhante=nome_acompanhante_form, obs=declaracao_texto_form))
                else:
                    flash('Tipo de documento inválido.', 'warning')
                    return redirect(url_for('impressos', consulta_id=consulta.id))

            # 4. ROTEAMENTO EM MASSA (ENVIAR TUDO) PARA WHATSAPP / E-MAIL
            elif tipo == 'todos' and meio in ['whatsapp', 'email']:
                documentos_preenchidos = []
                
                if consulta.prescricao: documentos_preenchidos.append(('receita', consulta.prescricao))
                if consulta.pedidos_exames: documentos_preenchidos.append(('exame', consulta.pedidos_exames))
                if consulta.laudo_texto: documentos_preenchidos.append(('laudo', consulta.laudo_texto))
                if consulta.atestado_dias > 0 or consulta.atestado_texto: documentos_preenchidos.append(('atestado', consulta.atestado_texto))
                if nome_acompanhante_form: documentos_preenchidos.append(('declaracao', declaracao_texto_form))

                if not documentos_preenchidos:
                    flash('Não há nenhum documento preenchido para enviar.', 'warning')
                else:
                    sucesso_geral = True
                    for doc_tipo, doc_conteudo in documentos_preenchidos:
                        pdf_bytes = gerar_pdf_core(
                            tipo=doc_tipo,
                            paciente=paciente,
                            data_doc=consulta.data,
                            conteudo=doc_conteudo,
                            dias=consulta.atestado_dias,
                            cid=consulta.cid,
                            acompanhante=nome_acompanhante_form,
                            obs=consulta.atestado_texto if doc_tipo == 'atestado' else declaracao_texto_form
                        )
                        sucesso = enviar_documento_n8n(paciente, pdf_bytes, doc_tipo.capitalize(), meio)
                        if not sucesso: sucesso_geral = False
                    
                    if sucesso_geral:
                        flash(f'{len(documentos_preenchidos)} documento(s) enviados via {meio.capitalize()} com sucesso!', 'success')
                    else:
                        flash(f'Alguns documentos falharam no envio via {meio.capitalize()}. Verifique a conexão.', 'warning')
                        
                return redirect(url_for('impressos', consulta_id=consulta.id))

            # 5. ROTEAMENTO INDIVIDUAL (WHATSAPP / E-MAIL)
            elif meio in ['whatsapp', 'email']:
                tipo_mapeado = 'exame' if tipo == 'exames' else tipo
                
                conteudo_doc = ''
                if tipo_mapeado == 'receita': conteudo_doc = consulta.prescricao
                elif tipo_mapeado == 'exame': conteudo_doc = consulta.pedidos_exames
                elif tipo_mapeado == 'laudo': conteudo_doc = consulta.laudo_texto

                pdf_bytes = gerar_pdf_core(
                    tipo=tipo_mapeado,
                    paciente=paciente,
                    data_doc=consulta.data,
                    conteudo=conteudo_doc,
                    dias=consulta.atestado_dias,
                    cid=consulta.cid,
                    acompanhante=nome_acompanhante_form,
                    obs=consulta.atestado_texto if tipo_mapeado == 'atestado' else declaracao_texto_form
                )
                
                sucesso = enviar_documento_n8n(paciente, pdf_bytes, tipo.capitalize(), meio)
                
                if sucesso:
                    flash(f'{tipo.capitalize()} enviado via {meio.capitalize()} com sucesso!', 'success')
                else:
                    flash(f'Erro de conexão com o servidor ao tentar enviar via {meio.capitalize()}.', 'danger')
                    
                return redirect(url_for('impressos', consulta_id=consulta.id))

        except Exception as e:
            db.session.rollback()
            flash(f'Erro ao processar: {e}', 'danger')

    return render_template('impressos.html', consulta=consulta, paciente=paciente, form=form)

@app.route('/marcar_falta/<int:id>', methods=['POST', 'GET'])
@login_required
def marcar_falta(id):
    consulta = Consulta.query.get_or_404(id)
    consulta.status = 'Faltou'
    db.session.commit()
    flash(f'Falta registrada para o paciente {consulta.paciente.nome}.', 'warning')
    return redirect(url_for('index'))

@app.route('/paciente/<int:paciente_id>')
@login_required
def historico_paciente(paciente_id):
    paciente = Paciente.query.get_or_404(paciente_id)
    # Todas as consultas do paciente, da mais nova para a mais antiga
    consultas = Consulta.query.filter_by(paciente_id=paciente_id).order_by(Consulta.data.desc()).all()

    return render_template('historico.html', paciente=paciente, consultas=consultas)

@app.route('/pacientes')
@login_required
def lista_pacientes():
    if not current_user.is_authenticated:
        return redirect(url_for('login'))

    busca = request.args.get('q', '')

    if busca:
        pacientes = Paciente.query.filter(
            or_(
                Paciente.nome.ilike(f"%{busca}%"),
                Paciente.cpf.contains(busca)
            )
        ).order_by(Paciente.nome.asc()).all()
    else:
        pacientes = Paciente.query.order_by(Paciente.nome.asc()).all()

    return render_template('pacientes.html', pacientes=pacientes, busca=busca)

@app.route('/paciente/editar/<int:id>', methods=['GET', 'POST'])
@login_required
def editar_paciente(id):
    paciente = Paciente.query.get_or_404(id)
    form = FormPaciente(obj=paciente)

    if form.validate_on_submit():
        paciente.nome = form.nome.data
        paciente.cpf = form.cpf.data
        paciente.rg = form.rg.data
        paciente.nascimento = form.nascimento.data
        paciente.sexo = form.sexo.data
        paciente.estado_civil = form.estado_civil.data
        paciente.profissao = form.profissao.data
        paciente.celular = form.celular.data
        paciente.email = form.email.data
        paciente.cep = form.cep.data
        paciente.endereco = form.endereco.data
        paciente.numero = form.numero.data
        paciente.alergias = request.form.get('alergias')
        paciente.observacoes = form.observacoes.data

        db.session.commit()
        flash(f'Dados de {paciente.nome} atualizados!', 'success')
        return redirect(url_for('lista_pacientes'))

    elif request.method == 'GET':
        form.process(obj=paciente)

    return render_template('cadastro_paciente.html', form=form, editando=True)

@app.route('/financeiro')
@login_required
def financeiro():
    hoje = date.today()
    
    # Captura os novos filtros de intervalo
    data_inicio = request.args.get('data_inicio')
    data_fim = request.args.get('data_fim')
    
    # Filtros antigos mantidos para compatibilidade
    data_exata = request.args.get('data_exata')
    mes_atual = request.args.get('mes', hoje.month, type=int)
    ano_atual = request.args.get('ano', hoje.year, type=int)

    query = Consulta.query.filter(Consulta.status == 'Concluído')

    # NOVA HIERARQUIA DE FILTROS:
    if data_inicio and data_fim:
        # Filtro por Intervalo (Ex: Semestre)
        query = query.filter(func.date(Consulta.data) >= data_inicio, 
                             func.date(Consulta.data) <= data_fim)
    elif data_exata:
        # Filtro por Dia Específico
        query = query.filter(func.date(Consulta.data) == data_exata)
    else:
        # Filtro por Mês/Ano (Padrão)
        query = query.filter(
            extract('month', Consulta.data) == mes_atual,
            extract('year', Consulta.data) == ano_atual
        )

    consultas = query.all()

    total_faturado = 0.0
    resumo_convenios = {}
    total_atendimentos = len(consultas)

    for c in consultas:
        valor = float(c.valor_cobrado or 0.0)
        conv = c.convenio_utilizado or 'Não Informado'
        total_faturado += valor
        
        # Aqui já resolve sua dúvida: ele conta +1 para cada tipo encontrado
        # Se for 'Particular', vai somando. Se for 'Unimed', vai somando.
        resumo_convenios[conv] = resumo_convenios.get(conv, 0) + 1

    return render_template('financeiro.html',
                           total=total_faturado,
                           atendimentos=total_atendimentos,
                           resumo=resumo_convenios,
                           mes=mes_atual,
                           ano=ano_atual,
                           data_exata=data_exata,
                           data_inicio=data_inicio,
                           data_fim=data_fim,
                           date_today=hoje.strftime('%Y-%m-%d'))

@app.route('/gerar_recibo_avulso', methods=['POST'])
@login_required
def gerar_recibo_avulso():
    nome = request.form.get('nome_paciente')
    cpf = request.form.get('cpf_paciente')
    valor = request.form.get('valor')
    descricao = request.form.get('descricao')
    data_bruta = request.form.get('data_recibo')
    data_formatada = datetime.strptime(data_bruta, '%Y-%m-%d').strftime('%d/%m/%Y')
    valor_formatado = f"{float(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    return render_template('recibo.html', 
                           nome=nome, 
                           cpf=cpf, 
                           valor=valor_formatado, 
                           descricao=descricao, 
                           data=data_formatada)

@app.route('/paciente/excluir/<int:id>', methods=['POST'])
@login_required
def excluir_paciente(id):

    if current_user.cargo != 'doutora':
        flash('Você não tem permissão para excluir pacientes.', 'danger')
        return redirect(url_for('lista_pacientes'))

    paciente = Paciente.query.get_or_404(id)
    nome_excluido = paciente.nome

    try:
        db.session.delete(paciente)
        db.session.commit()
        flash(f'Paciente {nome_excluido} removido com sucesso.', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Não foi possível excluir: este paciente possui consultas registradas.', 'warning')

    return redirect(url_for('lista_pacientes'))

@app.route('/uploads/<nome_arquivo>')
@login_required
def baixar_exame(nome_arquivo):
    return send_from_directory(app.config['UPLOAD_FOLDER'], nome_arquivo)

@app.route('/gerar_receita/<int:consulta_id>')
@login_required
def gerar_receita(consulta_id):
    c = Consulta.query.get_or_404(consulta_id)
    pdf_bytes = gerar_pdf_core('receita', c.paciente, c.data, c.prescricao)
    return send_file(io.BytesIO(pdf_bytes), mimetype='application/pdf')

@app.route('/gerar_pedido_exame/<int:consulta_id>')
@login_required
def gerar_pedido_exame(consulta_id):
    c = Consulta.query.get_or_404(consulta_id)
    pdf_bytes = gerar_pdf_core('exame', c.paciente, c.data, c.pedidos_exames)
    return send_file(io.BytesIO(pdf_bytes), mimetype='application/pdf')

@app.route('/gerar_atestado/<int:consulta_id>')
@login_required
def gerar_atestado(consulta_id):
    c = Consulta.query.get_or_404(consulta_id)
    dias = request.args.get('dias', c.atestado_dias or '0')
    pdf_bytes = gerar_pdf_core('atestado', c.paciente, c.data, '', dias=dias, cid=c.cid, obs=c.atestado_texto)
    return send_file(io.BytesIO(pdf_bytes), mimetype='application/pdf')

@app.route('/gerar_laudo/<int:consulta_id>')
@login_required
def gerar_laudo(consulta_id):
    c = Consulta.query.get_or_404(consulta_id)
    pdf_bytes = gerar_pdf_core('laudo', c.paciente, c.data, c.laudo_texto, cid=c.cid)
    return send_file(io.BytesIO(pdf_bytes), mimetype='application/pdf')

@app.route('/gerar_declaracao/<int:consulta_id>')
@login_required
def gerar_declaracao(consulta_id):
    c = Consulta.query.get_or_404(consulta_id)
    
    # 1. Captura os dados que vieram pela URL (sem tentar buscar na tabela do banco)
    nome_acomp = request.args.get('acompanhante', '')
    texto_obs = request.args.get('obs', '')
    
    # 2. Passa as variáveis capturadas para o gerador de PDF
    pdf_bytes = gerar_pdf_core('declaracao', c.paciente, c.data, '', acompanhante=nome_acomp, obs=texto_obs)
    
    # 3. Retorna o arquivo na tela
    return send_file(io.BytesIO(pdf_bytes), mimetype='application/pdf')

@app.route('/gerar_documento_avulso', methods=['POST'])
@login_required
def gerar_documento_avulso():
    paciente = Paciente.query.get_or_404(request.form.get('paciente_id'))
    tipo_doc = request.form.get('tipo_doc')
    acao = request.form.get('acao', 'imprimir') # Pega a ação, padrão é imprimir
    
    # 1. Gera o PDF usando o Motor Central
    pdf_bytes = gerar_pdf_core(
        tipo=tipo_doc,
        paciente=paciente,
        data_doc=date.today(),
        conteudo=request.form.get('conteudo', ''),
        dias=request.form.get('dias', '0'),
        cid=request.form.get('cid', ''),
        acompanhante=request.form.get('nome_acompanhante', ''),
        obs=request.form.get('declaracao_texto', '')
    )
    
    # 2. Roteamento da Ação
    if acao == 'imprimir':
        # Retorna o arquivo direto para o navegador abrir
        return send_file(io.BytesIO(pdf_bytes), mimetype='application/pdf')
        
    elif acao == 'whatsapp':
        sucesso = enviar_documento_n8n(paciente, pdf_bytes, tipo_doc.capitalize(), 'whatsapp')
        if sucesso:
            flash(f'{tipo_doc.capitalize()} enviado via WhatsApp com sucesso!', 'success')
        else:
            flash('Erro ao conectar com o serviço de WhatsApp.', 'danger')
        return redirect(url_for('documentos_avulsos'))
        
    elif acao == 'email':
        sucesso = enviar_documento_n8n(paciente, pdf_bytes, tipo_doc.capitalize(), 'email')
        if sucesso:
            flash(f'{tipo_doc.capitalize()} enviado via E-mail com sucesso!', 'success')
        else:
            flash('Erro ao conectar com o serviço de E-mail.', 'danger')
        return redirect(url_for('documentos_avulsos'))

    # Redirecionamento de segurança caso a ação não seja reconhecida
    return redirect(url_for('documentos_avulsos'))

@app.route('/documentos_avulsos')
@login_required
def documentos_avulsos():
    # Busca todos os pacientes em ordem alfabética para preencher o select
    pacientes = Paciente.query.order_by(Paciente.nome).all()
    return render_template('documentos_avulsos.html', pacientes=pacientes)

# proteção das rotas de API
def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.headers.get('X-API-Key')
        api_key_env = os.getenv('API_KEY')
        
        if not token or token != api_key_env:
            return jsonify({'message': 'Acesso negado. Token inválido ou ausente.'}), 403
            
        return f(*args, **kwargs)
    return decorated

# --- ROTA WEB DE CONFERÊNCIA ---
@app.route('/paciente/conferir/<int:id>')
@login_required
def conferir_paciente(id):
    paciente = Paciente.query.get_or_404(id)
    return render_template('conferir_paciente.html', paciente=paciente)

# --- ROTAS DE API PARA n8n / WHATSAPP ---
@app.route('/agendar', methods=['GET', 'POST'])
def agendar():
    # Buscamos as configurações logo no início para usar em toda a rota
    from models import Configuracao
    config = Configuracao.query.first()
    
    # Fallback caso a configuração ainda não exista
    medico_nome = config.nome_medico if config and config.nome_medico else "o(a) profissional"

    if request.method == 'POST':
        dados = request.form

        cpf_raw = dados.get('cpf')
        cpf_limpo = re.sub(r'\D', '', cpf_raw)
        paciente = Paciente.query.filter_by(cpf=cpf_limpo).first()
        
        # Cria cadastro novo
        if not paciente:
            data_nasc_str = dados.get('data_nasc')
            data_nasc_obj = None
            
            if data_nasc_str:
                data_nasc_obj = datetime.strptime(data_nasc_str, '%Y-%m-%d').date()
                hoje = date.today()
                
                # Cálculo de Idade exato
                idade = hoje.year - data_nasc_obj.year - ((hoje.month, hoje.day) < (data_nasc_obj.month, data_nasc_obj.day))
                
                # Regras de Negócio da Clínica
                if data_nasc_obj.year < 1920:
                    flash("Verifique a data de nascimento.", "danger")
                    return render_template('agendar.html', dados_anteriores=request.form)
                    
                if idade < 7:
                    flash("Atendimento a partir de 7 anos de idade.", "warning")
                    return render_template('agendar.html', dados_anteriores=request.form)

            paciente = Paciente(
                nome=dados.get('nome'),
                cpf=cpf_limpo,
                celular=dados.get('telefone'),
                nascimento=data_nasc_obj
            )
            db.session.add(paciente)
            db.session.flush()

        # Prepara a data e hora da consulta
        data_hora_str = dados.get('data_hora')

        if not data_hora_str:
            flash("Por favor, clique em Continuar e selecione um horário na agenda.", "warning")
            return render_template('agendar.html', dados_anteriores=request.form)

        data_hora_obj = datetime.strptime(data_hora_str, '%Y-%m-%d %H:%M')

        conflito = Consulta.query.filter(
            Consulta.data == data_hora_obj,
            Consulta.status != 'Cancelado',
            Consulta.status != 'Faltou'
        ).first()

        if conflito:
            flash("Este horário acabou de ser ocupado. Por favor, selecione outro.", "danger")
            return render_template('agendar.html', dados_anteriores=request.form)

        # Cria a Consulta
        nova_consulta = Consulta(
            paciente_id=paciente.id,
            data=data_hora_obj,
            status='Agendado',
            convenio_utilizado=dados.get('convenio')
        )
        
        db.session.add(nova_consulta)
        db.session.commit()
        
        # --- INÍCIO DO DISPARO DO WHATSAPP (ISABELA) ---
        data_formatada = data_hora_obj.strftime('%d/%m/%Y')
        hora_formatada = data_hora_obj.strftime('%H:%M')
        primeiro_nome = paciente.nome.split()[0].title()

        # A mensagem agora usa o nome dinâmico do médico
        mensagem_confirmacao = (
            f"Olá, {primeiro_nome}!\n\n"
            f"✅ Você agendou consulta com {medico_nome} para o dia *{data_formatada}* às *{hora_formatada}hrs*.\n\n"
            f"Caso precise cancelar, solicito que me avise respondendo esta mensagem."
        )

        try:
            url_whats = os.getenv('EVOLUTION_API_URL')
            api_key_whats = os.getenv('EVOLUTION_API_KEY')

            if url_whats and api_key_whats:
                headers_whats = {
                    "apikey": api_key_whats,
                    "Content-Type": "application/json"
                }
                celular_limpo = re.sub(r'\D', '', paciente.celular)
                if not celular_limpo.startswith('55'):
                    celular_limpo = f"55{celular_limpo}"

                payload_whats = {
                    "number": celular_limpo,
                    "text": mensagem_confirmacao
                }
                
                requests.post(url_whats, json=payload_whats, headers=headers_whats, timeout=5)
                
        except Exception as e:
            print(f"Erro ao conectar com a Evolution API: {e}")
        # --- FIM DO DISPARO DO WHATSAPP ---

        return render_template('agendamento_sucesso.html', 
                               nome=paciente.nome, 
                               data=f"{data_formatada} às {hora_formatada}")

    return render_template('agendar.html')

@app.route('/api/paciente/verificar', methods=['GET'])
@token_required
def api_verificar_paciente():
    cpf_raw = request.args.get('cpf', '')
    cpf_limpo = re.sub(r'\D', '', cpf_raw)
    
    paciente = Paciente.query.filter_by(cpf=cpf_limpo).first()
    
    if not paciente:
        return jsonify({'message': 'Paciente não encontrado'}), 404
    
    # Busca a última consulta
    ultima_consulta = Consulta.query.filter_by(paciente_id=paciente.id, status='Concluído')\
                            .order_by(Consulta.data.desc()).first()
    
    # PROTEÇÃO LGPD: Mascara os dados para segurança na web
    primeiro_nome = paciente.nome.split()[0].title()
    celular_mascarado = f"*****{paciente.celular[-4:]}" if paciente.celular and len(paciente.celular) > 4 else ""
    
    return jsonify({
        'id': paciente.id,
        'nome': primeiro_nome, 
        'celular': celular_mascarado, 
        'ultima_consulta': ultima_consulta.data.strftime('%d/%m/%Y') if ultima_consulta else None
    }), 200

@app.route('/api/agenda/disponibilidade', methods=['GET'])
@token_required
def api_disponibilidade():
    return horarios_livres_json()

# Rota PÚBLICA do portal: só devolve horários livres, sem dados de pacientes
@app.route('/agendar/horarios', methods=['GET'])
def horarios_publicos():
    return horarios_livres_json()

def horarios_livres_json():
    data_str = request.args.get('data') 
    if not data_str:
        return jsonify({'error': 'Data é obrigatória'}), 400
    
    try:
        data_obj = datetime.strptime(data_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'error': 'Data inválida'}), 400

    # Configurações de slots
    inicio_hora = 8
    fim_hora = 19
    intervalo_minutos = 60
    
    # Gera todos os slots possíveis
    slots_possiveis = []
    atual = datetime.combine(data_obj, time(inicio_hora, 0))
    limite = datetime.combine(data_obj, time(fim_hora, 0))
    
    while atual < limite:
        slots_possiveis.append(atual)
        atual += timedelta(minutes=intervalo_minutos)
    
    # Busca horários ocupados (exceto cancelados/faltas)
    ocupados = Consulta.query.filter(
        db.func.date(Consulta.data) == data_obj,
        Consulta.status.in_(['Agendado', 'Confirmado', 'Bloqueado'])
    ).all()
    
    horarios_ocupados = [c.data.strftime('%H:%M') for c in ocupados]
    
    # Filtra apenas os livres (garante que não está na lista de ocupados)
    # Força o horário oficial de Brasília (UTC-3)
    agora = datetime.utcnow() - timedelta(hours=3)
        
    disponiveis = [s.strftime('%H:%M') for s in slots_possiveis 
        if s.strftime('%H:%M') not in horarios_ocupados and s > agora]
    
    return jsonify({'data': data_str, 'horarios_livres': disponiveis})


@app.route('/api/agenda/confirmar/<int:id>', methods=['PUT'])
@token_required
def api_confirmar_consulta(id):
    consulta = Consulta.query.get_or_404(id)
    consulta.status = 'Confirmado'
    db.session.commit()
    return jsonify({'message': 'Status atualizado para Confirmado'}), 200

@app.route('/api/agenda/cancelar/<int:id>', methods=['PUT'])
@token_required
def api_cancelar_consulta(id):
    consulta = Consulta.query.get_or_404(id)
    consulta.status = 'Cancelado'
    db.session.commit()
    return jsonify({'message': 'Consulta cancelada e horário liberado'}), 200

@app.route('/api/fila_espera/adicionar', methods=['POST'])
@token_required
def api_add_fila():
    dados = request.json
    try:
        nova_fila = FilaEspera(
            paciente_id=dados.get('paciente_id'),
            data_desejada=datetime.strptime(dados.get('data_desejada'), '%Y-%m-%d').date()
        )
        db.session.add(nova_fila)
        db.session.commit()
        return jsonify({'message': 'Adicionado à fila de espera'}), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400
    
@app.route('/api/retornos/pendentes-hoje', methods=['GET'])
@token_required 
def retornos_hoje():
    hoje = date.today()
    
    # Busca pacientes que deveriam ser contatados hoje
    consultas_para_retorno = Consulta.query.filter_by(data_contato_retorno=hoje).all()
    
    lista_retorno = []
    for c in consultas_para_retorno:
        lista_retorno.append({
            "nome_paciente": c.paciente.nome,
            "whatsapp": c.paciente.celular,
            "meses_desde_ultima": c.retorno_meses,
            "id_consulta_origem": c.id
        })
    
    return jsonify(lista_retorno)

@app.route('/api/consultas/amanha', methods=['GET'])
@token_required
def api_consultas_amanha():
    # Calcula a data de amanhã
    amanha = date.today() + timedelta(days=1)
    
    # Busca consultas de amanhã que ainda estão apenas "Agendadas"
    consultas = Consulta.query.filter(
        db.func.date(Consulta.data) == amanha,
        Consulta.status == 'Agendado'
    ).all()
    
    # Monta a lista com os dados que IA precisa para mandar a mensagem
    lista_lembretes = []
    for c in consultas:
        lista_lembretes.append({
            'id_consulta': c.id,
            'nome_paciente': c.paciente.nome,
            'celular': c.paciente.celular,
            'horario': c.data.strftime('%H:%M')
        })
        
    return jsonify(lista_lembretes), 200

@app.route('/api/agenda/cancelar_via_ia', methods=['POST'])
@token_required
def api_cancelar_ia():
        
    print("\n--- NOVO PEDIDO DE CANCELAMENTO (IA) ---")
    print("O que a IA tentou mandar:", request.get_data(as_text=True))
    
    # silent=True evita que o Flask quebre se a IA mandar um JSON inválido
    dados = request.get_json(silent=True) or {} 
    cpf_raw = dados.get('cpf', '')
    print("CPF extraído do envelope:", cpf_raw)
    print("----------------------------------------\n")

    # Força a transformação em texto (str) antes de limpar
    cpf_limpo = re.sub(r'\D', '', str(cpf_raw))
    
    if not cpf_limpo:
        return jsonify({'error': 'CPF é obrigatório para cancelar'}), 400

    # coloca o zero de volta até completar 11 dígitos
    cpf_limpo = cpf_limpo.zfill(11)

    # Acha o paciente pelo CPF
    paciente = Paciente.query.filter_by(cpf=cpf_limpo).first()
    if not paciente:
        return jsonify({'error': 'Paciente não encontrado'}), 404

    # Busca a consulta futura mais próxima que está agendada
    agora = datetime.now()
    consulta_pendente = Consulta.query.filter(
        Consulta.paciente_id == paciente.id,
        Consulta.status == 'Agendado',
        Consulta.data > agora
    ).order_by(Consulta.data.asc()).first()

    if not consulta_pendente:
        return jsonify({'error': 'Não encontramos nenhuma consulta futura agendada para este CPF.'}), 404

    # Guarda os dados para avisar a IA o que foi cancelado
    data_canc = consulta_pendente.data.strftime('%d/%m/%Y')
    hora_canc = consulta_pendente.data.strftime('%H:%M')

    # Efetua o cancelamento
    consulta_pendente.status = 'Cancelado'
    db.session.commit()

    return jsonify({
        'message': f'A consulta do dia {data_canc} às {hora_canc} foi cancelada com sucesso.',
        'data_liberada': data_canc
    }), 200

with app.app_context():
    # db.drop_all()
    db.create_all()
    
    admin_email = os.getenv('ADMIN_EMAIL')
    admin_senha = os.getenv('ADMIN_PASSWORD')
    
    if admin_email and admin_senha:
        if not Usuario.query.first():
            senha_segura = generate_password_hash(admin_senha)
            
            # Mudamos o nome fixo para um título genérico de administrador
            admin = Usuario(
                nome='Médico(a) Titular', 
                email=admin_email, 
                senha_hash=senha_segura,
                cargo='doutora'
            )
            
            db.session.add(admin)
            db.session.commit()
            print("Conta titular criada com segurança via Variáveis de Ambiente!")
    else:
        print("Aviso: ADMIN_EMAIL ou ADMIN_PASSWORD não configurados no servidor.")

if __name__ == '__main__':
    modo_debug = os.getenv('FLASK_DEBUG', 'False').lower() in ['true', '1', 't']
    app.run(debug=modo_debug)