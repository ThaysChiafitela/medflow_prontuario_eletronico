from flask_login import UserMixin
from datetime import datetime, date
from database import db

class Usuario(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    senha_hash = db.Column(db.String(255), nullable=False)
    cargo = db.Column(db.String(20), default='doutora')

class Paciente(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False)
    cpf = db.Column(db.String(14), unique=True, nullable=False)
    rg = db.Column(db.String(20))
    nascimento = db.Column(db.Date)
    sexo = db.Column(db.String(10))
    estado_civil = db.Column(db.String(20))
    profissao = db.Column(db.String(100))
    celular = db.Column(db.String(20))
    email = db.Column(db.String(100))
    cep = db.Column(db.String(10))
    endereco = db.Column(db.String(200))
    numero = db.Column(db.String(10))
    tipo_atendimento = db.Column(db.String(20))
    valor_consulta = db.Column(db.Float, default=0.0)
    convenio_nome = db.Column(db.String(50))
    carteirinha = db.Column(db.String(30))
    validade_carteirinha = db.Column(db.Date)
    alergias = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), default='Ativo')
    observacoes = db.Column(db.Text)
    consultas = db.relationship('Consulta', backref='paciente', lazy=True, cascade="all, delete-orphan")

    def __init__(self, **kwargs):
        super(Paciente, self).__init__(**kwargs)
        if self.nome:
            self.nome = self.nome.upper()

    @property
    def idade(self):
        if self.nascimento:
            today = date.today()
            return today.year - self.nascimento.year - ((today.month, today.day) < (self.nascimento.month, self.nascimento.day))
        return "N/D"
    
    @property
    def cpf_formatado(self):
        if not self.cpf:
            return '--'
        cpf_limpo = ''.join(filter(str.isdigit, str(self.cpf)))
        
        if len(cpf_limpo) == 11:
            return f"{cpf_limpo[:3]}.{cpf_limpo[3:6]}.{cpf_limpo[6:9]}-{cpf_limpo[9:]}"
            
        return self.cpf

class Consulta(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.DateTime, default=datetime.utcnow)
    queixa = db.Column(db.Text)
    exame_neuro = db.Column(db.Text)
    prescricao = db.Column(db.Text)
    laudo_texto = db.Column(db.Text)
    pedidos_exames = db.Column(db.Text)
    atestado_texto = db.Column(db.Text)
    atestado_dias = db.Column(db.Integer, default=0)
    cid = db.Column(db.String(10))
    retorno_meses = db.Column(db.Integer)
    paciente_id = db.Column(db.Integer, db.ForeignKey('paciente.id'), nullable=True)
    status = db.Column(db.String(20), default='Agendado')

    arquivos = db.relationship('ArquivoExame', backref='consulta', lazy=True, cascade="all, delete-orphan")
    valor_cobrado = db.Column(db.Float, default=0.0)
    convenio_utilizado = db.Column(db.String(50))
    data_contato_retorno = db.Column(db.Date) 

class ArquivoExame(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome_arquivo = db.Column(db.String(100))
    consulta_id = db.Column(db.Integer, db.ForeignKey('consulta.id'))

class FilaEspera(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    paciente_id = db.Column(db.Integer, db.ForeignKey('paciente.id'), nullable=False)
    data_desejada = db.Column(db.Date, nullable=False)
    data_solicitacao = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='Aguardando')

    paciente = db.relationship('Paciente', backref='filas_espera')

class Configuracao(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome_clinica = db.Column(db.String(100), default='MedFlow')
    nome_medico = db.Column(db.String(100), default='Dr(a). Nome do Médico')
    especialidade = db.Column(db.String(100), default='Especialidade')
    telefone_contato = db.Column(db.String(20), default='(00) 00000-0000')
    endereco_clinica = db.Column(db.String(200), default='Rua Padrão, 123 - Cidade/UF')
    email_contato = db.Column(db.String(100), default='email@clinica.com')
    crm = db.Column(db.String(20), default='CRM 000.000-UF')